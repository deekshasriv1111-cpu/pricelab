"""pricelab CLI: simulate, sweep, sensitivity, compare, export."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pricelab.archetypes import load_archetypes
from pricelab.model import (
    PerRequest,
    Workload,
    cost_per_request_usd,
    evaluate,
    log_volumes,
    matched_plans,
    sweep,
)
from pricelab.pricing import PRICES_AS_OF, PRICING
from pricelab.scenarios import get_scenario, load_scenarios
from pricelab.sensitivity import tornado


def _usd(x: float, places: int = 2) -> str:
    return f"${x:,.{places}f}"


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x * 100:.1f}%"


def _rule(char: str = "─", width: int = 72) -> str:
    return char * width


def cmd_simulate(args: argparse.Namespace) -> int:
    scenario = get_scenario(args.scenario)
    econ = scenario.economics()
    cust = scenario.customer()
    w = scenario.workload

    print(_rule("═"))
    print(f"{scenario.name}")
    print(_rule("═"))
    print(f"  {scenario.question}\n")

    print("ASSUMPTIONS")
    for a in scenario.assumptions:
        print(f"  · {a}")
    print(f"  · Fixed cost {_usd(w.fixed_monthly_usd, 0)}/mo: {scenario.fixed_cost_note}")
    print(f"  · Provider list prices as published {PRICES_AS_OF}; they drift.\n")

    print("COST")
    print(f"  {'tokens in / out':<28}{w.input_tokens:,.0f} / {w.output_tokens:,.0f}")
    print(
        f"  {'cacheable / hit rate':<28}{w.cacheable_share:.0%} of input, "
        f"{w.cache_hit_rate:.0%} hits"
    )
    print(f"  {'retry rate':<28}{w.retry_rate:.1%}")
    print(f"  {'routing':<28}{w.routing}")
    for model, share in sorted(w.model_mix.items()):
        print(f"  {'  model mix':<28}{model} {share:.0%}")
    print(f"  {'cost per request':<28}{_usd(econ.cost.cost_per_request_usd, 6)}")
    print(f"  {'  of which retries':<28}{_usd(econ.cost.retry_overhead_usd, 6)}")
    print(f"  {'  saved by cache':<28}{_usd(econ.cost.cache_savings_usd, 6)}")
    print(f"  {'cost per 1K requests':<28}{_usd(econ.cost.cost_per_1k_requests_usd, 2)}")
    print(f"  {'monthly tokens':<28}{_usd(econ.cost.variable_monthly_usd)}")
    print(f"  {'monthly fixed':<28}{_usd(econ.cost.fixed_monthly_usd)}")
    print(f"  {'monthly total':<28}{_usd(econ.cost.total_monthly_usd)}\n")

    print("REVENUE & MARGIN")
    print(f"  {'plan':<28}{econ.plan.name}")
    print(f"  {'monthly volume':<28}{w.monthly_requests:,.0f} requests")
    print(f"  {'monthly revenue':<28}{_usd(econ.monthly_revenue_usd)}")
    print(f"  {'gross profit':<28}{_usd(econ.gross_profit_usd)}")
    print(f"  {'gross margin (incl. fixed)':<28}{_pct(econ.gross_margin)}")
    print(f"  {'contribution margin':<28}{_pct(econ.contribution_margin)}\n")

    print("BREAK-EVEN")
    be = econ.break_even
    if be.reachable:
        print(f"  {'volume needed':<28}{be.monthly_requests:,.0f} requests/mo")
        headroom = w.monthly_requests / be.monthly_requests if be.monthly_requests else None
        if headroom:
            print(f"  {'today vs break-even':<28}{headroom:.2f}x")
    else:
        print(f"  {'volume needed':<28}NEVER BREAKS EVEN")
    print(f"  {'contribution / request':<28}{_usd(be.contribution_per_request_usd, 6)}")
    print(f"  {be.reason}\n")

    print("PER CUSTOMER")
    print(f"  {'requests / month':<28}{cust.requests_per_customer_month:,.0f}")
    print(f"  {'revenue':<28}{_usd(cust.revenue_per_customer_month_usd, 2)}")
    print(f"  {'cost':<28}{_usd(cust.cost_per_customer_month_usd, 2)}")
    print(f"  {'contribution':<28}{_usd(cust.contribution_per_customer_month_usd, 2)}")
    print(f"  {'contribution margin':<28}{_pct(cust.contribution_margin)}")
    print(f"  {cust.payback_note}\n")

    print(_rule())
    print(f"VERDICT  {econ.verdict}")
    print(_rule())
    return 0


def cmd_sweep(args: argparse.Namespace) -> int:
    scenario = get_scenario(args.scenario)
    base = scenario.workload.monthly_requests
    volumes = log_volumes(max(1, base / args.span), base * args.span, args.points)
    rows = sweep(scenario.workload, scenario.plan, volumes)
    be = scenario.economics().break_even

    print(f"{scenario.name} — cost and margin across volume")
    print(f"plan: {scenario.plan.name}\n")
    print(f"{'REQUESTS/MO':>13}{'COST':>13}{'REVENUE':>13}{'PROFIT':>13}{'MARGIN':>10}")
    for row in rows:
        print(
            f"{row['monthly_requests']:>13,.0f}"
            f"{_usd(row['total_cost_usd'], 0):>13}"
            f"{_usd(row['revenue_usd'], 0):>13}"
            f"{_usd(row['gross_profit_usd'], 0):>13}"
            f"{_pct(row['gross_margin']):>10}"
        )
    print()
    if be.reachable and be.monthly_requests:
        print(f"break-even at {be.monthly_requests:,.0f} requests/mo")
    else:
        print(f"break-even: {be.reason}")
    # Margin that barely moves across three orders of magnitude is the finding,
    # not a bug: under usage pricing, volume buys you fixed-cost amortisation
    # and nothing else.
    margins = [r["gross_margin"] for r in rows if r["gross_margin"] is not None]
    if margins:
        print(
            f"margin range across this sweep: {_pct(min(margins))} to {_pct(max(margins))}"
        )
    return 0


def cmd_sensitivity(args: argparse.Namespace) -> int:
    scenario = get_scenario(args.scenario)
    t = tornado(scenario.workload, scenario.plan, delta=args.delta)

    print(f"{scenario.name} — gross-margin sensitivity, ±{args.delta:.0%} on each input")
    print(f"base margin: {_pct(t.base_margin)}\n")
    print(f"{'LEVER':<24}{'−':>9}{'+':>9}{'SWING':>9}  TORNADO")
    widest = max((i.swing for i in t.impacts), default=0.0) or 1.0
    for impact in t.impacts:
        bar = "█" * max(0, round(impact.swing / widest * 28))
        print(
            f"{impact.label:<24}"
            f"{_pct(impact.margin_low):>9}"
            f"{_pct(impact.margin_high):>9}"
            f"{impact.swing * 100:>8.1f}pp  {bar}"
        )
    print()
    if t.dominant:
        print(f"dominant lever: {t.dominant.label} ({t.dominant.swing * 100:.1f}pp swing)")
    print(
        "Equal percentage moves are not equally achievable: ±20% on a volume\n"
        "forecast is a normal planning error, while the realistic range on\n"
        "blended token price is closer to −90% (switch tier, or route)."
    )
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    scenario = get_scenario(args.scenario)
    w = scenario.workload
    base_revenue = scenario.plan.monthly_revenue_usd(w.monthly_requests)
    rpu = scenario.requests_per_customer_month
    plans = matched_plans(w, base_revenue, rpu)

    print(f"{scenario.name} — pricing models at matched revenue")
    print(
        f"all four calibrated to earn {_usd(base_revenue)}/mo at "
        f"{w.monthly_requests:,.0f} requests\n"
    )

    # Same customers, working the feature harder — NOT more customers. Under
    # per-seat and freemium that means revenue stays put while cost triples.
    heavy = w.replace(monthly_requests=w.monthly_requests * args.usage_growth)
    print(
        f"{'PLAN':<22}{'MARGIN':>9}{'BREAK-EVEN':>14}"
        f"{f'MARGIN @{args.usage_growth:g}x USE':>18}{'REVENUE @':>13}"
    )
    for plan in plans:
        econ = evaluate(w, plan)
        grown = evaluate(heavy, plan.with_usage_growth(args.usage_growth))
        be = econ.break_even
        be_txt = f"{be.monthly_requests:,.0f}" if be.monthly_requests is not None else "never"
        print(
            f"{plan.name:<22}{_pct(econ.gross_margin):>9}{be_txt:>14}"
            f"{_pct(grown.gross_margin):>18}{_usd(grown.monthly_revenue_usd, 0):>13}"
        )

    print(
        f"\nThe last two columns are the whole argument: the SAME customers use the\n"
        f"feature {args.usage_growth:g}x harder — what happens when a feature succeeds. Per-usage\n"
        f"revenue follows the cost up. Per-seat and freemium revenue does not move\n"
        f"at all, because nobody bought another seat.\n"
    )
    for plan in plans:
        print(f"{plan.name}")
        print(f"  fails when: {plan.failure_mode}\n")
    return 0


def _bundle(args: argparse.Namespace) -> dict[str, Any]:
    archetypes = load_archetypes()
    scenarios = load_scenarios()

    scenario_blocks = []
    for scenario in scenarios.values():
        w = scenario.workload
        base_revenue = scenario.plan.monthly_revenue_usd(w.monthly_requests)
        rpu = scenario.requests_per_customer_month
        heavy = w.replace(monthly_requests=w.monthly_requests * 3)
        block = scenario.to_dict()
        block["sensitivity"] = tornado(w, scenario.plan, delta=args.delta).to_dict()
        block["sweep"] = sweep(
            w,
            scenario.plan,
            log_volumes(max(1, w.monthly_requests / 100), w.monthly_requests * 100, 13),
        )
        block["plan_comparison"] = [
            {
                "plan": p.to_dict(),
                "margin": evaluate(w, p).gross_margin,
                "margin_at_3x_usage": evaluate(heavy, p.with_usage_growth(3)).gross_margin,
                "revenue_at_3x_usage": evaluate(
                    heavy, p.with_usage_growth(3)
                ).monthly_revenue_usd,
                "break_even": evaluate(w, p).break_even.to_dict(),
            }
            for p in matched_plans(w, base_revenue, rpu)
        ]
        scenario_blocks.append(block)

    return {
        "generated_by": "pricelab export",
        "prices_as_of": PRICES_AS_OF,
        "pricing": {m: {"input_per_1m": p[0], "output_per_1m": p[1]} for m, p in PRICING.items()},
        "archetypes": [a.to_dict() for a in archetypes.values()],
        "scenarios": scenario_blocks,
    }


def _parity_fixture() -> dict[str, Any]:
    """Inputs and exact Python outputs the TypeScript engine must reproduce.

    The web calculator is a port, and a port drifts. This fixture is the
    contract: `tests/test_parity.py` asserts Python still produces these
    numbers, and `web/scripts/parity.ts` asserts TypeScript produces them too.
    """
    cases = []
    fixtures = [
        ("chatbot-4o-cached", Workload(
            monthly_requests=500_000,
            input_tokens=1800,
            output_tokens=350,
            model_mix={"gpt-4o": 1.0},
            cacheable_share=0.55,
            cache_hit_rate=0.8,
            retry_rate=0.02,
            fixed_monthly_usd=600,
        )),
        ("rag-sonnet-always-best", Workload(
            monthly_requests=12_000,
            input_tokens=6500,
            output_tokens=500,
            model_mix={"claude-sonnet-5": 1.0},
            cacheable_share=0.25,
            cache_hit_rate=0.3,
            retry_rate=0.03,
            routing="always_best",
            fixed_monthly_usd=900,
        )),
        ("grader-mixed-routed", Workload(
            monthly_requests=100_000,
            input_tokens=3200,
            output_tokens=700,
            model_mix={"claude-haiku-4-5": 0.85, "claude-sonnet-5": 0.15},
            cacheable_share=0.35,
            cache_hit_rate=0.85,
            retry_rate=0.05,
            fixed_monthly_usd=2500,
        )),
        ("grader-mix-forced-to-best", Workload(
            monthly_requests=100_000,
            input_tokens=3200,
            output_tokens=700,
            model_mix={"claude-haiku-4-5": 0.85, "claude-sonnet-5": 0.15},
            cacheable_share=0.35,
            cache_hit_rate=0.85,
            retry_rate=0.05,
            routing="always_best",
            fixed_monthly_usd=2500,
        )),
        ("no-cache-no-retry-mini", Workload(
            monthly_requests=10_000,
            input_tokens=900,
            output_tokens=60,
            model_mix={"gpt-4o-mini": 1.0},
            cacheable_share=0.70,
            cache_hit_rate=0.0,
            retry_rate=0.0,
        )),
    ]
    for name, w in fixtures:
        # Priced at 3x cost so every fixture exercises a real, non-zero margin.
        plan = PerRequest(price_per_request_usd=round(cost_per_request_usd(w) * 3, 8))
        econ = evaluate(w, plan)
        cases.append(
            {
                "name": name,
                "workload": {
                    "monthly_requests": w.monthly_requests,
                    "input_tokens": w.input_tokens,
                    "output_tokens": w.output_tokens,
                    "model_mix": w.model_mix,
                    "cacheable_share": w.cacheable_share,
                    "cache_hit_rate": w.cache_hit_rate,
                    "retry_rate": w.retry_rate,
                    "routing": w.routing,
                    "fixed_monthly_usd": w.fixed_monthly_usd,
                    "price_multiplier": w.price_multiplier,
                },
                "price_per_request_usd": plan.price_per_request_usd,
                "expected": {
                    "cost_per_request_usd": econ.cost.cost_per_request_usd,
                    "variable_monthly_usd": econ.cost.variable_monthly_usd,
                    "total_monthly_usd": econ.cost.total_monthly_usd,
                    "monthly_revenue_usd": econ.monthly_revenue_usd,
                    "gross_profit_usd": econ.gross_profit_usd,
                    "gross_margin": econ.gross_margin,
                    "contribution_margin": econ.contribution_margin,
                    "break_even_reachable": econ.break_even.reachable,
                    "break_even_monthly_requests": econ.break_even.monthly_requests,
                },
            }
        )
    return {"note": "Python is the source of truth; web/lib/economics.ts must match.", "cases": cases}


def cmd_export(args: argparse.Namespace) -> int:
    bundle = _bundle(args)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(bundle, indent=2))
    print(f"exported {len(bundle['scenarios'])} scenarios -> {out}")

    parity = Path(args.parity_out)
    parity.parent.mkdir(parents=True, exist_ok=True)
    parity.write_text(json.dumps(_parity_fixture(), indent=2))
    print(f"exported {len(_parity_fixture()['cases'])} parity cases -> {parity}")
    return 0


def cmd_archetypes(args: argparse.Namespace) -> int:
    for a in load_archetypes().values():
        print(f"{a.id:<18}{a.name}")
        print(
            f"{'':<18}{a.input_tokens:,.0f} in / {a.output_tokens:,.0f} out · "
            f"{a.cacheable_share:.0%} cacheable · {a.retry_rate:.1%} retries"
        )
        print(f"{'':<18}{a.assumption.strip()}\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pricelab", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_sim = sub.add_parser("simulate", help="full economics for one worked scenario")
    p_sim.add_argument("scenario")
    p_sim.set_defaults(func=cmd_simulate)

    p_sweep = sub.add_parser("sweep", help="cost, revenue and margin across volumes")
    p_sweep.add_argument("scenario")
    p_sweep.add_argument("--span", type=float, default=100, help="factor above and below base volume")
    p_sweep.add_argument("--points", type=int, default=11)
    p_sweep.set_defaults(func=cmd_sweep)

    p_sens = sub.add_parser("sensitivity", help="which input moves gross margin most")
    p_sens.add_argument("scenario")
    p_sens.add_argument("--delta", type=float, default=0.20)
    p_sens.set_defaults(func=cmd_sensitivity)

    p_cmp = sub.add_parser("compare", help="pricing models side by side at matched revenue")
    p_cmp.add_argument("scenario")
    p_cmp.add_argument("--usage-growth", type=float, default=3.0)
    p_cmp.set_defaults(func=cmd_compare)

    p_arch = sub.add_parser("archetypes", help="list feature archetypes and their assumptions")
    p_arch.set_defaults(func=cmd_archetypes)

    p_exp = sub.add_parser("export", help="bundle everything for the web simulator")
    p_exp.add_argument("--out", default="web/public/data/bundle.json")
    p_exp.add_argument("--parity-out", default="web/public/data/parity.json")
    p_exp.add_argument("--delta", type=float, default=0.20)
    p_exp.set_defaults(func=cmd_export)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

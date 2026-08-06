"""Tests for the economics engine.

The fixtures below are hand-computed from the published price table. If a test
here fails after a price change, the test is right and the assertion needs a new
hand-computation — do not relax the tolerance to make it pass.
"""

from __future__ import annotations

import pytest

from pricelab.archetypes import load_archetypes
from pricelab.model import (
    PerRequest,
    PerSeat,
    Tiered,
    Workload,
    break_even_volume,
    cost_breakdown,
    cost_per_request_usd,
    customer_economics,
    evaluate,
    log_volumes,
    matched_plans,
)
from pricelab.pricing import PRICING, effective_input_multiplier, request_cost_usd
from pricelab.scenarios import load_scenarios
from pricelab.sensitivity import tornado


def simple_workload(**overrides) -> Workload:
    base = dict(
        monthly_requests=100_000,
        input_tokens=1000,
        output_tokens=500,
        model_mix={"gpt-4o-mini": 1.0},
    )
    return Workload(**{**base, **overrides})


# --------------------------------------------------------------------------
# Cost math
# --------------------------------------------------------------------------


def test_cost_matches_hand_computed_fixture():
    """gpt-4o-mini at $0.15/$0.60 per 1M: 1000 in + 500 out = $0.00045 exactly."""
    assert PRICING["gpt-4o-mini"] == (0.15, 0.60)
    cost = request_cost_usd("gpt-4o-mini", 1000, 500)
    assert cost == pytest.approx(0.00015 + 0.00030, abs=1e-12)
    assert cost == pytest.approx(0.00045, abs=1e-12)


def test_blended_mix_is_the_weighted_average_of_its_models():
    """A 50/50 mix costs exactly the mean of its two members, no more."""
    w = simple_workload(model_mix={"gpt-4o-mini": 0.5, "gpt-4o": 0.5})
    solo_mini = request_cost_usd("gpt-4o-mini", 1000, 500)
    solo_4o = request_cost_usd("gpt-4o", 1000, 500)
    assert cost_per_request_usd(w) == pytest.approx((solo_mini + solo_4o) / 2, abs=1e-12)


def test_mix_weights_are_normalised_not_taken_literally():
    """{a: 3, b: 1} must mean the same thing as {a: 0.75, b: 0.25}."""
    ratio = simple_workload(model_mix={"gpt-4o-mini": 3, "gpt-4o": 1})
    shares = simple_workload(model_mix={"gpt-4o-mini": 0.75, "gpt-4o": 0.25})
    assert cost_per_request_usd(ratio) == pytest.approx(cost_per_request_usd(shares), abs=1e-15)


# --------------------------------------------------------------------------
# Caching
# --------------------------------------------------------------------------


def test_cache_hits_discount_input_tokens_proportionally():
    """A fully cacheable prompt at a 100% hit rate bills input at the 0.10 read rate."""
    full_hit = request_cost_usd("claude-haiku-4-5", 1000, 100, cacheable_share=1.0, cache_hit_rate=1.0)
    # 1000 in at $1.00/1M x 0.10 read multiplier, plus 100 out at $5.00/1M.
    assert full_hit == pytest.approx(0.0001 + 0.0005, abs=1e-12)

    no_cache_at_all = request_cost_usd("claude-haiku-4-5", 1000, 100)
    assert no_cache_at_all == pytest.approx(0.001 + 0.0005, abs=1e-12)

    # Only the input side moved, and it moved by exactly the read multiplier.
    assert (full_hit - 0.0005) == pytest.approx((no_cache_at_all - 0.0005) * 0.10, abs=1e-12)


def test_raising_cache_hit_rate_monotonically_lowers_cost():
    costs = [
        cost_per_request_usd(simple_workload(cacheable_share=0.6, cache_hit_rate=h, model_mix={"claude-sonnet-5": 1.0}))
        for h in (0.0, 0.25, 0.5, 0.75, 1.0)
    ]
    assert costs == sorted(costs, reverse=True)
    assert costs[-1] < costs[0]


def test_a_cache_that_never_hits_costs_more_than_no_cache():
    """The write premium is real: 0% hit rate on Anthropic is worse than not caching."""
    never_hits = effective_input_multiplier("claude-sonnet-5", cacheable_share=1.0, cache_hit_rate=0.0)
    assert never_hits == pytest.approx(1.25)
    assert never_hits > 1.0


def test_cache_is_bounded_to_the_cacheable_share():
    """A 100% hit rate on a 0% cacheable prompt must save exactly nothing."""
    w = simple_workload(cacheable_share=0.0, cache_hit_rate=1.0)
    assert cost_per_request_usd(w) == pytest.approx(cost_per_request_usd(simple_workload()), abs=1e-15)


def test_impossible_cache_inputs_are_rejected():
    with pytest.raises(ValueError):
        effective_input_multiplier("gpt-4o", cacheable_share=1.5, cache_hit_rate=0.5)
    with pytest.raises(ValueError):
        effective_input_multiplier("gpt-4o", cacheable_share=0.5, cache_hit_rate=1.5)


# --------------------------------------------------------------------------
# Retries
# --------------------------------------------------------------------------


def test_retries_increase_cost_by_exactly_their_rate():
    """A 50% retry rate is 1.5 calls, not 1.5x of some fraction of a call."""
    base = cost_per_request_usd(simple_workload())
    retried = cost_per_request_usd(simple_workload(retry_rate=0.5))
    assert retried == pytest.approx(base * 1.5, abs=1e-15)


def test_breakdown_attributes_retry_overhead_correctly():
    b = cost_breakdown(simple_workload(retry_rate=0.10))
    base = cost_per_request_usd(simple_workload())
    assert b.retry_overhead_usd == pytest.approx(base * 0.10, abs=1e-12)


# --------------------------------------------------------------------------
# Routing
# --------------------------------------------------------------------------


def test_routing_to_cheaper_models_reduces_blended_cost():
    """quality_bar routing must beat the always-best baseline it is measured against."""
    mix = {"claude-haiku-4-5": 0.8, "claude-sonnet-5": 0.2}
    routed = simple_workload(model_mix=mix, routing="quality_bar")
    always_best = simple_workload(model_mix=mix, routing="always_best")

    assert cost_per_request_usd(routed) < cost_per_request_usd(always_best)
    # always_best collapses the mix onto the dearest model, so it must equal it.
    assert cost_per_request_usd(always_best) == pytest.approx(
        cost_per_request_usd(simple_workload(model_mix={"claude-sonnet-5": 1.0})), abs=1e-15
    )
    assert always_best.effective_mix() == {"claude-sonnet-5": 1.0}


def test_routing_saves_nothing_when_the_mix_is_a_single_model():
    w = simple_workload(model_mix={"gpt-4o": 1.0})
    assert cost_per_request_usd(w) == pytest.approx(
        cost_per_request_usd(w.replace(routing="always_best")), abs=1e-15
    )


# --------------------------------------------------------------------------
# Break-even
# --------------------------------------------------------------------------


def test_break_even_volume_solves_correctly():
    """$1,000 fixed / $0.001 contribution = 1,000,000 requests. No rounding games."""
    w = simple_workload(fixed_monthly_usd=1000.0)
    cpr = cost_per_request_usd(w)
    plan = PerRequest(price_per_request_usd=cpr + 0.001)

    be = break_even_volume(w, plan)
    assert be.reachable
    assert be.contribution_per_request_usd == pytest.approx(0.001, abs=1e-12)
    assert be.monthly_requests == pytest.approx(1_000_000, rel=1e-9)

    # And the solved volume really is the zero-profit point.
    at_be = evaluate(w.replace(monthly_requests=be.monthly_requests), plan)
    assert at_be.gross_profit_usd == pytest.approx(0.0, abs=1e-6)


def test_break_even_says_never_rather_than_returning_a_nonsense_number():
    """Price below cost has no break-even volume, and the model must say so."""
    w = simple_workload(fixed_monthly_usd=1000.0)
    cpr = cost_per_request_usd(w)
    plan = PerRequest(price_per_request_usd=cpr * 0.5)

    be = break_even_volume(w, plan)
    assert be.reachable is False
    assert be.monthly_requests is None
    assert be.contribution_per_request_usd < 0
    assert "never breaks even" in be.reason.lower()
    assert "volume makes this worse" in be.reason.lower()


def test_break_even_is_zero_when_there_is_no_fixed_cost_to_recover():
    w = simple_workload(fixed_monthly_usd=0.0)
    plan = PerRequest(price_per_request_usd=cost_per_request_usd(w) * 2)
    be = break_even_volume(w, plan)
    assert be.reachable
    assert be.monthly_requests == 0.0


def test_break_even_for_a_tiered_plan_is_found_numerically():
    """Stepped revenue has no closed form; the solver must still land on the crossing."""
    w = simple_workload(monthly_requests=10_000, fixed_monthly_usd=500.0)
    cpr = cost_per_request_usd(w)
    plan = Tiered(tiers=((5_000, 100.0), (50_000, 2_000.0)), overage_per_request_usd=cpr * 2)

    be = break_even_volume(w, plan)
    assert be.reachable
    below = evaluate(w.replace(monthly_requests=be.monthly_requests * 0.99), plan)
    at = evaluate(w.replace(monthly_requests=be.monthly_requests), plan)
    assert below.gross_profit_usd < 0
    assert at.gross_profit_usd >= -1e-6


def test_tiered_plan_that_never_covers_its_own_traffic_reports_never():
    w = simple_workload(monthly_requests=10_000, fixed_monthly_usd=500.0)
    cpr = cost_per_request_usd(w)
    # Every tier is priced below the cost of the traffic it includes, and the
    # overage rate does not rescue it either.
    plan = Tiered(tiers=((1e9, 1.0),), overage_per_request_usd=cpr * 0.1)
    be = break_even_volume(w, plan)
    assert be.reachable is False
    assert be.monthly_requests is None
    assert "never breaks even" in be.reason.lower()


# --------------------------------------------------------------------------
# Margin
# --------------------------------------------------------------------------


def test_margin_goes_negative_when_price_is_below_cost_and_says_so_plainly():
    w = simple_workload(monthly_requests=100_000)
    cpr = cost_per_request_usd(w)
    econ = evaluate(w, PerRequest(price_per_request_usd=cpr * 0.8))

    assert econ.gross_margin is not None and econ.gross_margin < 0
    assert econ.gross_profit_usd < 0
    assert "losing" in econ.verdict.lower()
    assert "growth will not fix it" in econ.verdict.lower()


def test_gross_margin_includes_fixed_cost_and_contribution_margin_does_not():
    w = simple_workload(monthly_requests=100_000, fixed_monthly_usd=5000.0)
    plan = PerRequest(price_per_request_usd=cost_per_request_usd(w) * 4)
    econ = evaluate(w, plan)

    assert econ.contribution_margin > econ.gross_margin
    expected_gross = (
        econ.monthly_revenue_usd - econ.cost.total_monthly_usd
    ) / econ.monthly_revenue_usd
    assert econ.gross_margin == pytest.approx(expected_gross, abs=1e-12)


def test_per_seat_margin_collapses_when_usage_grows_but_seats_do_not():
    """The per-seat trap, asserted: same seats, 5x the usage, revenue unmoved."""
    w = simple_workload(monthly_requests=100_000, model_mix={"claude-sonnet-5": 1.0})
    plan = PerSeat(price_per_seat_month_usd=20.0, requests_per_seat_month=100)

    base = evaluate(w, plan)
    heavier = evaluate(w.replace(monthly_requests=500_000), plan.with_usage_growth(5))

    assert heavier.monthly_revenue_usd == pytest.approx(base.monthly_revenue_usd, abs=1e-9)
    assert heavier.cost.total_monthly_usd == pytest.approx(base.cost.total_monthly_usd * 5, rel=1e-9)
    assert heavier.gross_margin < base.gross_margin


def test_usage_pricing_revenue_tracks_usage_where_seat_pricing_does_not():
    w = simple_workload(monthly_requests=100_000)
    usage = PerRequest(price_per_request_usd=0.01)
    seat = PerSeat(price_per_seat_month_usd=10.0, requests_per_seat_month=100)
    heavy = w.replace(monthly_requests=300_000)

    usage_rev = evaluate(heavy, usage.with_usage_growth(3)).monthly_revenue_usd
    seat_rev = evaluate(heavy, seat.with_usage_growth(3)).monthly_revenue_usd
    assert usage_rev == pytest.approx(evaluate(w, usage).monthly_revenue_usd * 3)
    assert seat_rev == pytest.approx(evaluate(w, seat).monthly_revenue_usd)


# --------------------------------------------------------------------------
# Customer economics
# --------------------------------------------------------------------------


def test_cac_payback_and_the_refusal_to_pay_back():
    w = simple_workload(model_mix={"gpt-4o-mini": 1.0})
    good = customer_economics(w, PerRequest(price_per_request_usd=0.01), 100, cac_usd=100.0)
    assert good.contribution_per_customer_month_usd == pytest.approx(
        1.0 - cost_per_request_usd(w) * 100, abs=1e-12
    )
    assert good.payback_months == pytest.approx(100.0 / good.contribution_per_customer_month_usd)

    bad = customer_economics(w, PerRequest(price_per_request_usd=0.0001), 100, cac_usd=100.0)
    assert bad.contribution_per_customer_month_usd < 0
    assert bad.payback_months is None
    assert "never pays back" in bad.payback_note.lower()


# --------------------------------------------------------------------------
# Sensitivity
# --------------------------------------------------------------------------


def test_sensitivity_ranking_is_correct_on_a_fixture_with_a_known_answer():
    """Output-heavy, cache-free, retry-free: price dominates, output beats input,
    and the two inert levers must register exactly zero."""
    w = simple_workload(
        input_tokens=100,
        output_tokens=10_000,
        cacheable_share=0.0,
        cache_hit_rate=0.0,
        retry_rate=0.0,
        model_mix={"gpt-4o": 1.0},
    )
    plan = PerRequest(price_per_request_usd=cost_per_request_usd(w) * 2)
    t = tornado(w, plan, delta=0.2)
    order = [i.lever for i in t.impacts]

    # Scaling the whole price moves margin more than any single token stream.
    assert order[0] == "price_multiplier"
    # Output tokens are 100x the volume and 4x the unit price of input here.
    assert order.index("output_tokens") < order.index("input_tokens")
    # A lever pinned at zero cannot move anything, and must not be ranked as if it could.
    by_lever = {i.lever: i for i in t.impacts}
    assert by_lever["cache_hit_rate"].swing == pytest.approx(0.0, abs=1e-15)
    assert by_lever["retry_rate"].swing == pytest.approx(0.0, abs=1e-15)


def test_sensitivity_ranking_is_stable_across_runs():
    w = simple_workload(cacheable_share=0.5, cache_hit_rate=0.5, retry_rate=0.05)
    plan = PerRequest(price_per_request_usd=cost_per_request_usd(w) * 3)
    first = [i.lever for i in tornado(w, plan).impacts]
    second = [i.lever for i in tornado(w, plan).impacts]
    assert first == second


def test_cache_hit_rate_lever_cannot_exceed_a_hit_rate_of_one():
    w = simple_workload(cacheable_share=0.8, cache_hit_rate=0.95)
    plan = PerRequest(price_per_request_usd=cost_per_request_usd(w) * 3)
    impacts = {i.lever: i for i in tornado(w, plan, delta=0.5).impacts}
    assert impacts["cache_hit_rate"].high_value <= 1.0


def test_volume_stops_mattering_as_fixed_cost_amortises_but_model_price_never_does():
    """The central claim, pinned.

    Volume looks like the dominant lever only while fixed cost is a large share
    of total cost. As volume grows, that share shrinks and volume's power over
    margin decays toward zero — while the model-price lever holds completely
    steady, because it changes the unit rather than how the overhead is spread.
    """
    base = simple_workload(monthly_requests=100_000, fixed_monthly_usd=2500.0)
    plan = PerRequest(price_per_request_usd=cost_per_request_usd(base) * 3)

    swings = []
    for mult in (1, 5, 20, 100):
        impacts = {
            i.lever: i.swing
            for i in tornado(base.replace(monthly_requests=100_000 * mult), plan).impacts
        }
        swings.append((impacts["monthly_requests"], impacts["price_multiplier"]))

    volume_swings = [s[0] for s in swings]
    price_swings = [s[1] for s in swings]

    assert volume_swings == sorted(volume_swings, reverse=True), "volume's power must decay"
    assert volume_swings[0] > volume_swings[-1] * 5
    # Model price is invariant to volume: same swing at every scale.
    assert max(price_swings) - min(price_swings) == pytest.approx(0.0, abs=1e-12)
    # And at the largest volume, price has overtaken volume outright.
    assert price_swings[-1] > volume_swings[-1]


def test_under_usage_pricing_volume_only_buys_fixed_cost_amortisation():
    """With no fixed cost, per-request margin is invariant to volume — the
    finding that volume is not the lever people think it is."""
    w = simple_workload(fixed_monthly_usd=0.0)
    plan = PerRequest(price_per_request_usd=cost_per_request_usd(w) * 3)
    impacts = {i.lever: i for i in tornado(w, plan).impacts}
    assert impacts["monthly_requests"].swing == pytest.approx(0.0, abs=1e-12)
    assert impacts["price_multiplier"].swing > 0.05


# --------------------------------------------------------------------------
# Archetypes, plans and scenarios
# --------------------------------------------------------------------------


def test_archetypes_load_with_documented_assumptions():
    archetypes = load_archetypes()
    assert set(archetypes) == {"chatbot", "doc_grader", "rag_assistant", "batch_classifier"}
    for a in archetypes.values():
        assert 0 <= a.cacheable_share <= 1
        assert a.input_tokens > 0 and a.output_tokens > 0
        assert len(a.assumption.split()) > 20, f"{a.id} needs its assumption written down"


def test_matched_plans_all_earn_the_same_revenue_at_the_calibration_volume():
    w = simple_workload(monthly_requests=100_000)
    plans = matched_plans(w, target_monthly_revenue_usd=20_000.0, requests_per_user_month=100)
    for plan in plans:
        assert plan.monthly_revenue_usd(100_000) == pytest.approx(20_000.0, rel=1e-9)


def test_every_plan_states_its_failure_mode():
    w = simple_workload()
    for plan in matched_plans(w, 10_000.0, 100):
        assert len(plan.failure_mode.split()) > 15


def test_scenarios_load_and_produce_stable_numbers():
    scenarios = load_scenarios()
    assert set(scenarios) == {
        "essay-feedback-5k",
        "internal-rag-200",
        "batch-grading-100k",
        "study-chatbot-freemium",
    }
    for s in scenarios.values():
        assert s.assumptions, f"{s.id} ships without assumptions"
        assert s.question

    # Hand-checked against the price table; these are the numbers the README quotes.
    econ = scenarios["batch-grading-100k"].economics()
    assert econ.cost.cost_per_request_usd == pytest.approx(0.008033, abs=5e-7)
    assert econ.gross_margin == pytest.approx(0.339, abs=5e-4)


def test_the_freemium_scenario_loses_money_and_publishes_it():
    """A negative result is the most useful thing this tool can produce."""
    econ = load_scenarios()["study-chatbot-freemium"].economics()
    assert econ.gross_profit_usd < 0
    assert econ.gross_margin < 0
    assert econ.break_even.reachable is False
    assert "never breaks even" in econ.break_even.reason.lower()
    cust = load_scenarios()["study-chatbot-freemium"].customer()
    assert cust.contribution_per_customer_month_usd < 0
    assert cust.payback_months is None


def test_the_internal_rag_scenario_is_underwater_on_its_chargeback():
    econ = load_scenarios()["internal-rag-200"].economics()
    assert econ.gross_profit_usd < 0
    # It is close: contribution is positive, so volume alone can rescue it.
    assert econ.contribution_margin > 0
    assert econ.break_even.reachable
    assert econ.break_even.monthly_requests > econ.workload.monthly_requests


def test_routing_would_rescue_the_freemium_scenario():
    """The fix the tool should make obvious: the model, not the conversion rate."""
    scenario = load_scenarios()["study-chatbot-freemium"]
    econ = scenario.economics()
    cheaper = scenario.workload.replace(model_mix={"gpt-4o-mini": 1.0}, routing="quality_bar")
    fixed = evaluate(cheaper, scenario.plan)

    assert econ.gross_profit_usd < 0 < fixed.gross_profit_usd
    assert fixed.gross_margin > 0.5


def test_log_volumes_spans_the_requested_range():
    volumes = log_volumes(100, 100_000, 7)
    assert len(volumes) == 7
    assert volumes[0] == 100
    assert volumes[-1] == 100_000
    assert volumes == sorted(volumes)


def test_log_volumes_rejects_impossible_ranges():
    with pytest.raises(ValueError):
        log_volumes(1000, 10, 5)
    with pytest.raises(ValueError):
        log_volumes(0, 100, 5)


def test_unknown_model_is_refused_rather_than_priced_at_zero():
    with pytest.raises(KeyError):
        request_cost_usd("gpt-9-imaginary", 1000, 100)

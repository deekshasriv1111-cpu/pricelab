"""The economics engine: what a request costs, what it earns, and where it turns.

Everything here is deterministic arithmetic on stated assumptions. Nothing is
measured. The value is not in the precision of any single number — it is in
being able to ask "what would have to be true for this to make money" and get
an answer you can defend line by line.

Cost model, stated plainly:

    variable cost = monthly_requests x cost_per_request
    cost_per_request = (1 + retry_rate) x SUM_over_mix( weight x token_cost )
    fixed cost = a flat monthly figure for everything that is not tokens
                 (serving, vector DB, observability, on-call)
    total cost = variable + fixed

What is EXCLUDED, deliberately: engineering salaries, sales and marketing,
support headcount, and any per-token rate you negotiated off list. Those are
real and often larger than inference. They are excluded because they are not
what changes when you turn the knobs this tool exposes, and mixing them in
would let a good token decision hide inside a big fixed number.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any, Literal

from pricelab.archetypes import Archetype
from pricelab.pricing import blended_price_per_1m, most_expensive, request_cost_usd

RoutingPolicy = Literal["quality_bar", "always_best"]


@dataclass(frozen=True)
class Workload:
    """One feature's traffic and the models it runs on.

    `model_mix` maps model name to share of requests; shares are normalised, so
    {"a": 3, "b": 1} and {"a": 0.75, "b": 0.25} mean the same thing.

    `routing` reuses EvalKit's router idea. "quality_bar" means the mix is what
    a quality-bar router produced — cheap models take the traffic they can
    handle. "always_best" is the honest baseline: everything goes to the
    priciest model in the mix. The gap between the two is what routing is worth.
    """

    monthly_requests: float
    input_tokens: float
    output_tokens: float
    model_mix: dict[str, float]
    cacheable_share: float = 0.0
    cache_hit_rate: float = 0.0
    retry_rate: float = 0.0
    routing: RoutingPolicy = "quality_bar"
    fixed_monthly_usd: float = 0.0
    archetype_id: str | None = None
    # Scales every token price. Two honest uses: a negotiated rate off list, and
    # a comparable lever for sensitivity analysis — "model choice" has to be
    # expressible as a percentage move if it is to be ranked against the others.
    price_multiplier: float = 1.0

    @classmethod
    def from_archetype(
        cls,
        archetype: Archetype,
        monthly_requests: float,
        model_mix: dict[str, float],
        cache_hit_rate: float = 0.0,
        **overrides: Any,
    ) -> Workload:
        base = {
            "monthly_requests": monthly_requests,
            "input_tokens": archetype.input_tokens,
            "output_tokens": archetype.output_tokens,
            "model_mix": model_mix,
            "cacheable_share": archetype.cacheable_share,
            "cache_hit_rate": cache_hit_rate,
            "retry_rate": archetype.retry_rate,
            "archetype_id": archetype.id,
        }
        return cls(**{**base, **overrides})

    def effective_mix(self) -> dict[str, float]:
        """The mix after the routing policy is applied, normalised to sum to 1."""
        if self.routing == "always_best":
            return {most_expensive(self.model_mix): 1.0}
        total = sum(self.model_mix.values())
        if total <= 0:
            raise ValueError("model mix weights must sum to something positive")
        return {m: w / total for m, w in self.model_mix.items()}

    def replace(self, **changes: Any) -> Workload:
        merged = {**self.__dict__, **changes}
        return Workload(**merged)


@dataclass
class CostBreakdown:
    cost_per_request_usd: float
    cost_per_1k_requests_usd: float
    variable_monthly_usd: float
    fixed_monthly_usd: float
    total_monthly_usd: float
    by_model: dict[str, float]  # per-request USD contributed by each model
    retry_overhead_usd: float  # per-request USD attributable to retries
    cache_savings_usd: float  # per-request USD saved vs. a zero-hit-rate cache
    blended_input_per_1m: float
    blended_output_per_1m: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "cost_per_request_usd": self.cost_per_request_usd,
            "cost_per_1k_requests_usd": self.cost_per_1k_requests_usd,
            "variable_monthly_usd": self.variable_monthly_usd,
            "fixed_monthly_usd": self.fixed_monthly_usd,
            "total_monthly_usd": self.total_monthly_usd,
            "by_model": self.by_model,
            "retry_overhead_usd": self.retry_overhead_usd,
            "cache_savings_usd": self.cache_savings_usd,
            "blended_input_per_1m": self.blended_input_per_1m,
            "blended_output_per_1m": self.blended_output_per_1m,
        }


def cost_per_request_usd(workload: Workload) -> float:
    mix = workload.effective_mix()
    per_call = sum(
        weight
        * request_cost_usd(
            model,
            workload.input_tokens,
            workload.output_tokens,
            workload.cacheable_share,
            workload.cache_hit_rate,
        )
        for model, weight in mix.items()
    )
    # A retry is a whole second call: same prompt, same output budget. Modelling
    # it as a fraction of a call would understate the cost of a flaky schema.
    return per_call * (1.0 + workload.retry_rate) * workload.price_multiplier


def cost_breakdown(workload: Workload) -> CostBreakdown:
    mix = workload.effective_mix()
    retry_multiplier = 1.0 + workload.retry_rate
    by_model = {
        model: weight
        * request_cost_usd(
            model,
            workload.input_tokens,
            workload.output_tokens,
            workload.cacheable_share,
            workload.cache_hit_rate,
        )
        * retry_multiplier
        * workload.price_multiplier
        for model, weight in mix.items()
    }
    per_request = sum(by_model.values())

    no_cache = workload.replace(cache_hit_rate=0.0)
    no_retry = workload.replace(retry_rate=0.0)
    variable = per_request * workload.monthly_requests
    inp_1m, out_1m = blended_price_per_1m(mix)

    return CostBreakdown(
        cost_per_request_usd=per_request,
        cost_per_1k_requests_usd=per_request * 1000,
        variable_monthly_usd=variable,
        fixed_monthly_usd=workload.fixed_monthly_usd,
        total_monthly_usd=variable + workload.fixed_monthly_usd,
        by_model={m: round(v, 8) for m, v in by_model.items()},
        retry_overhead_usd=per_request - cost_per_request_usd(no_retry),
        cache_savings_usd=cost_per_request_usd(no_cache) - per_request,
        blended_input_per_1m=inp_1m,
        blended_output_per_1m=out_1m,
    )


def monthly_cost_usd(workload: Workload) -> float:
    return cost_per_request_usd(workload) * workload.monthly_requests + workload.fixed_monthly_usd


# --------------------------------------------------------------------------
# Price plans
# --------------------------------------------------------------------------
#
# Each plan turns a monthly request volume into monthly revenue. Every plan also
# states its failure mode, because a pricing model is a bet about how usage is
# distributed and each of these loses a different way.


@dataclass(frozen=True)
class PricePlan:
    kind: Literal["per_request", "per_seat", "tiered", "freemium"]
    name: str

    def monthly_revenue_usd(self, monthly_requests: float) -> float:
        raise NotImplementedError

    def marginal_revenue_per_request(self, monthly_requests: float) -> float:
        """Revenue earned by one more request at the current volume.

        This is the number that decides whether growth helps or hurts. When it
        is below cost per request, every additional request destroys value —
        which is the whole per-seat trap in one line.
        """
        raise NotImplementedError

    @property
    def failure_mode(self) -> str:
        raise NotImplementedError

    @property
    def constant_marginal_revenue(self) -> bool:
        """True when one more request earns the same at any volume.

        Break-even can be solved in closed form only for these. A plan with
        step changes in revenue needs a numeric search.
        """
        return True

    def with_usage_growth(self, factor: float) -> PricePlan:
        """The same plan when each customer uses the feature `factor` times more.

        This is the distinction the whole comparison turns on. Tripling monthly
        requests can mean three times as many customers or the same customers
        using it three times as hard, and the two have opposite consequences
        under per-seat pricing. Growing volume alone models the first; plans
        that price per customer must also stretch their usage assumption to
        model the second.
        """
        return self

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "name": self.name,
            "failure_mode": self.failure_mode,
            **{k: v for k, v in self.__dict__.items() if k not in ("kind", "name")},
        }


@dataclass(frozen=True)
class PerRequest(PricePlan):
    price_per_request_usd: float = 0.0
    kind: Literal["per_request"] = "per_request"
    name: str = "Per usage"

    def monthly_revenue_usd(self, monthly_requests: float) -> float:
        return self.price_per_request_usd * monthly_requests

    def marginal_revenue_per_request(self, monthly_requests: float) -> float:
        return self.price_per_request_usd

    @property
    def failure_mode(self) -> str:
        return (
            "Revenue is unforecastable and buyers hate it. Procurement cannot approve "
            "an unbounded line item, so enterprise deals stall; and because margin is "
            "constant, you have no incentive to make the feature efficient."
        )


@dataclass(frozen=True)
class PerSeat(PricePlan):
    price_per_seat_month_usd: float = 0.0
    requests_per_seat_month: float = 1.0
    kind: Literal["per_seat"] = "per_seat"
    name: str = "Per seat"

    def _seats(self, monthly_requests: float) -> float:
        return monthly_requests / self.requests_per_seat_month

    def monthly_revenue_usd(self, monthly_requests: float) -> float:
        return self._seats(monthly_requests) * self.price_per_seat_month_usd

    def marginal_revenue_per_request(self, monthly_requests: float) -> float:
        # An extra request from an existing seat earns nothing. This is only the
        # per-seat price amortised over ASSUMED usage; the moment real usage
        # exceeds that assumption, the true marginal revenue is zero.
        return self.price_per_seat_month_usd / self.requests_per_seat_month

    def with_usage_growth(self, factor: float) -> PricePlan:
        return replace(self, requests_per_seat_month=self.requests_per_seat_month * factor)

    @property
    def failure_mode(self) -> str:
        return (
            "Your best customers lose you the most money. Revenue is flat per seat "
            "while cost scales with usage, so the power users who prove the product "
            "works are the ones destroying the margin — and you cannot see it in "
            "aggregate because light users subsidise them until they don't."
        )


@dataclass(frozen=True)
class Tiered(PricePlan):
    # (included requests, monthly price) ascending; overage bills past the top tier.
    tiers: tuple[tuple[float, float], ...] = ()
    overage_per_request_usd: float = 0.0
    kind: Literal["tiered"] = "tiered"
    name: str = "Tiered with overage"

    def monthly_revenue_usd(self, monthly_requests: float) -> float:
        for included, price in self.tiers:
            if monthly_requests <= included:
                return price
        top_included, top_price = self.tiers[-1]
        return top_price + (monthly_requests - top_included) * self.overage_per_request_usd

    def marginal_revenue_per_request(self, monthly_requests: float) -> float:
        for included, _ in self.tiers:
            if monthly_requests <= included:
                return 0.0  # inside a tier, the next request is free to the customer
        return self.overage_per_request_usd

    @property
    def constant_marginal_revenue(self) -> bool:
        return False

    @property
    def failure_mode(self) -> str:
        return (
            "Inside a tier the marginal request earns nothing, so a customer parked "
            "just under a tier ceiling has the same economics as a per-seat customer. "
            "Tiers only work if the overage rate is real and you are willing to "
            "enforce it — a tier ceiling nobody is ever billed past is a flat fee."
        )


@dataclass(frozen=True)
class Freemium(PricePlan):
    free_requests_per_user_month: float = 0.0
    requests_per_user_month: float = 1.0
    paid_price_per_user_month_usd: float = 0.0
    conversion_rate: float = 0.0
    kind: Literal["freemium"] = "freemium"
    name: str = "Freemium"

    def monthly_revenue_usd(self, monthly_requests: float) -> float:
        users = monthly_requests / self.requests_per_user_month
        return users * self.conversion_rate * self.paid_price_per_user_month_usd

    def with_usage_growth(self, factor: float) -> PricePlan:
        return replace(self, requests_per_user_month=self.requests_per_user_month * factor)

    def marginal_revenue_per_request(self, monthly_requests: float) -> float:
        return (
            self.conversion_rate
            * self.paid_price_per_user_month_usd
            / self.requests_per_user_month
        )

    @property
    def failure_mode(self) -> str:
        return (
            "The free tier is a variable cost with no revenue attached, and unlike "
            "storage or bandwidth it does not get cheaper at scale. At a 3% "
            "conversion rate, 97 users' worth of inference is funded by three "
            "subscriptions — which only works if the free tier is capped hard "
            "enough that a free user cannot cost more than a paid one earns."
        )


# --------------------------------------------------------------------------
# Margin, break-even, contribution
# --------------------------------------------------------------------------


@dataclass
class BreakEven:
    reachable: bool
    monthly_requests: float | None
    contribution_per_request_usd: float
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "reachable": self.reachable,
            "monthly_requests": self.monthly_requests,
            "contribution_per_request_usd": self.contribution_per_request_usd,
            "reason": self.reason,
        }


BREAK_EVEN_SEARCH_CEILING = 1e10  # requests/mo; past this the answer is "no"


def _break_even_numeric(
    workload: Workload, plan: PricePlan, cpr: float, contribution: float
) -> BreakEven:
    """Smallest volume where revenue covers cost, for plans with stepped revenue.

    A tiered plan's profit is not monotonic — inside a tier, revenue is flat
    while cost keeps climbing — so there is no closed form and no guarantee
    that a single crossing exists. This scans a geometric grid for the first
    profitable volume and refines it by bisection.
    """

    def profit(v: float) -> float:
        return plan.monthly_revenue_usd(v) - (cpr * v + workload.fixed_monthly_usd)

    if profit(0.0) >= 0:
        return BreakEven(
            reachable=True,
            monthly_requests=0.0,
            contribution_per_request_usd=contribution,
            reason="Profitable at any volume: the plan's base fee already covers fixed cost.",
        )

    lo = 1.0
    steps = 600
    ratio = (BREAK_EVEN_SEARCH_CEILING / lo) ** (1 / steps)
    prev = lo
    for i in range(1, steps + 1):
        v = lo * ratio**i
        if profit(v) >= 0:
            for _ in range(80):  # bisect to a tight bound on the crossing
                mid = (prev + v) / 2
                if profit(mid) >= 0:
                    v = mid
                else:
                    prev = mid
            return BreakEven(
                reachable=True,
                monthly_requests=v,
                contribution_per_request_usd=contribution,
                reason=(
                    f"First volume at which revenue covers ${workload.fixed_monthly_usd:,.0f}/mo "
                    "of fixed cost plus tokens. Revenue is stepped, so profit is not "
                    "monotonic — above a tier ceiling it can fall again until overage "
                    "billing catches up."
                ),
            )
        prev = v

    return BreakEven(
        reachable=False,
        monthly_requests=None,
        contribution_per_request_usd=contribution,
        reason=(
            "Never breaks even at any plausible volume. Tier prices do not cover the "
            f"cost of the traffic they include (${cpr:.6f} per request), so more usage "
            "inside a tier only deepens the loss."
        ),
    )


def break_even_volume(workload: Workload, plan: PricePlan) -> BreakEven:
    """Monthly volume at which revenue covers total cost.

    Solved analytically on the contribution margin per request: fixed cost
    divided by (marginal revenue - cost per request). When contribution is zero
    or negative, there is no such volume and this says so rather than returning
    a large number that looks like an answer.
    """
    cpr = cost_per_request_usd(workload)
    marginal = plan.marginal_revenue_per_request(workload.monthly_requests)
    contribution = marginal - cpr

    if not plan.constant_marginal_revenue:
        return _break_even_numeric(workload, plan, cpr, contribution)

    if contribution <= 0:
        return BreakEven(
            reachable=False,
            monthly_requests=None,
            contribution_per_request_usd=contribution,
            reason=(
                f"Never breaks even. Each request earns ${marginal:.6f} and costs "
                f"${cpr:.6f}, so every additional request loses ${-contribution:.6f}. "
                "Volume makes this worse, not better — the price or the cost has to move."
            ),
        )

    if workload.fixed_monthly_usd <= 0:
        return BreakEven(
            reachable=True,
            monthly_requests=0.0,
            contribution_per_request_usd=contribution,
            reason=(
                "Profitable from the first request: contribution is positive and there "
                "is no fixed cost to recover."
            ),
        )

    volume = workload.fixed_monthly_usd / contribution
    return BreakEven(
        reachable=True,
        monthly_requests=volume,
        contribution_per_request_usd=contribution,
        reason=(
            f"${workload.fixed_monthly_usd:,.0f}/mo of fixed cost divided by "
            f"${contribution:.6f} of contribution per request."
        ),
    )


@dataclass
class Economics:
    workload: Workload
    plan: PricePlan
    cost: CostBreakdown
    monthly_revenue_usd: float
    gross_profit_usd: float
    gross_margin: float | None  # after tokens AND fixed infrastructure
    contribution_margin: float | None  # after tokens only
    break_even: BreakEven
    verdict: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "monthly_requests": self.workload.monthly_requests,
            "routing": self.workload.routing,
            "plan": self.plan.to_dict(),
            "cost": self.cost.to_dict(),
            "monthly_revenue_usd": self.monthly_revenue_usd,
            "gross_profit_usd": self.gross_profit_usd,
            "gross_margin": self.gross_margin,
            "contribution_margin": self.contribution_margin,
            "break_even": self.break_even.to_dict(),
            "verdict": self.verdict,
        }


def evaluate(workload: Workload, plan: PricePlan) -> Economics:
    cost = cost_breakdown(workload)
    revenue = plan.monthly_revenue_usd(workload.monthly_requests)
    profit = revenue - cost.total_monthly_usd
    gross_margin = profit / revenue if revenue > 0 else None
    contribution = (
        (revenue - cost.variable_monthly_usd) / revenue if revenue > 0 else None
    )
    be = break_even_volume(workload, plan)

    if revenue <= 0:
        verdict = "No revenue at this volume — there is nothing to take a margin on."
    elif profit < 0:
        head = (
            f"Losing ${-profit:,.0f}/mo. Revenue of ${revenue:,.0f} does not cover "
            f"${cost.total_monthly_usd:,.0f} of cost. "
        )
        if not be.reachable:
            verdict = head + "Growth will not fix it: " + be.reason
        elif be.monthly_requests and be.monthly_requests > workload.monthly_requests:
            # Reachable means scale is the answer, so say how far away it is
            # rather than restating the arithmetic that produced the number.
            shortfall = be.monthly_requests - workload.monthly_requests
            verdict = head + (
                f"It clears at {be.monthly_requests:,.0f} requests/mo — "
                f"{shortfall:,.0f} more than today, or "
                f"{be.monthly_requests / workload.monthly_requests:.2f}x the current volume."
            )
        else:
            verdict = head + be.reason
    else:
        verdict = (
            f"Making ${profit:,.0f}/mo at a {gross_margin:.0%} gross margin "
            f"(${cost.cost_per_request_usd:.5f} cost per request)."
        )

    return Economics(
        workload=workload,
        plan=plan,
        cost=cost,
        monthly_revenue_usd=revenue,
        gross_profit_usd=profit,
        gross_margin=gross_margin,
        contribution_margin=contribution,
        break_even=be,
        verdict=verdict,
    )


@dataclass
class CustomerEconomics:
    requests_per_customer_month: float
    revenue_per_customer_month_usd: float
    cost_per_customer_month_usd: float
    contribution_per_customer_month_usd: float
    contribution_margin: float | None
    cac_usd: float | None
    payback_months: float | None
    payback_note: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "requests_per_customer_month": self.requests_per_customer_month,
            "revenue_per_customer_month_usd": self.revenue_per_customer_month_usd,
            "cost_per_customer_month_usd": self.cost_per_customer_month_usd,
            "contribution_per_customer_month_usd": self.contribution_per_customer_month_usd,
            "contribution_margin": self.contribution_margin,
            "cac_usd": self.cac_usd,
            "payback_months": self.payback_months,
            "payback_note": self.payback_note,
        }


def customer_economics(
    workload: Workload,
    plan: PricePlan,
    requests_per_customer_month: float,
    cac_usd: float | None = None,
) -> CustomerEconomics:
    """Per-customer contribution and CAC payback.

    Fixed monthly cost is deliberately NOT allocated per customer: it is a
    platform cost that does not move when one customer signs, and spreading it
    across an assumed customer count is how a spreadsheet talks itself into a
    margin it does not have.
    """
    cpr = cost_per_request_usd(workload)
    marginal = plan.marginal_revenue_per_request(workload.monthly_requests)
    revenue = marginal * requests_per_customer_month
    cost = cpr * requests_per_customer_month
    contribution = revenue - cost

    if cac_usd is None:
        payback, note = None, "No CAC supplied."
    elif contribution <= 0:
        payback = None
        note = (
            "CAC never pays back: this customer's contribution is negative, so "
            "acquiring more of them increases the loss."
        )
    else:
        payback = cac_usd / contribution
        note = f"${cac_usd:,.0f} CAC recovered after {payback:.1f} months of contribution."

    return CustomerEconomics(
        requests_per_customer_month=requests_per_customer_month,
        revenue_per_customer_month_usd=revenue,
        cost_per_customer_month_usd=cost,
        contribution_per_customer_month_usd=contribution,
        contribution_margin=contribution / revenue if revenue > 0 else None,
        cac_usd=cac_usd,
        payback_months=payback,
        payback_note=note,
    )


def sweep(
    workload: Workload,
    plan: PricePlan,
    volumes: list[float],
) -> list[dict[str, Any]]:
    """Cost, revenue and margin across a range of monthly volumes."""
    rows = []
    for v in volumes:
        econ = evaluate(workload.replace(monthly_requests=v), plan)
        rows.append(
            {
                "monthly_requests": v,
                "total_cost_usd": econ.cost.total_monthly_usd,
                "variable_cost_usd": econ.cost.variable_monthly_usd,
                "revenue_usd": econ.monthly_revenue_usd,
                "gross_profit_usd": econ.gross_profit_usd,
                "gross_margin": econ.gross_margin,
            }
        )
    return rows


def matched_plans(
    workload: Workload,
    target_monthly_revenue_usd: float,
    requests_per_user_month: float,
    conversion_rate: float = 0.03,
) -> list[PricePlan]:
    """Four price plans calibrated to earn the same revenue at today's volume.

    Holding revenue constant is what makes the comparison honest: any margin
    difference between the plans is then a property of the plan's SHAPE, not of
    someone having picked a higher number. The plans diverge the moment usage
    stops matching the assumption they were calibrated against — which is the
    only thing worth knowing about a pricing model.
    """
    volume = workload.monthly_requests
    users = volume / requests_per_user_month
    per_request_price = target_monthly_revenue_usd / volume
    seat_price = target_monthly_revenue_usd / users

    return [
        PerRequest(price_per_request_usd=per_request_price),
        PerSeat(
            price_per_seat_month_usd=seat_price,
            requests_per_seat_month=requests_per_user_month,
        ),
        Tiered(
            # Tier ceilings at 0.5x, 1x and 2x today's volume, each priced on the
            # matched per-request rate, so the middle tier is revenue-neutral.
            tiers=(
                (volume * 0.5, target_monthly_revenue_usd * 0.6),
                (volume, target_monthly_revenue_usd),
                (volume * 2, target_monthly_revenue_usd * 1.8),
            ),
            overage_per_request_usd=per_request_price,
        ),
        Freemium(
            free_requests_per_user_month=requests_per_user_month,
            requests_per_user_month=requests_per_user_month,
            paid_price_per_user_month_usd=seat_price / conversion_rate,
            conversion_rate=conversion_rate,
        ),
    ]


def log_volumes(low: float, high: float, points: int = 9) -> list[float]:
    """Volumes spaced logarithmically — cost curves span orders of magnitude."""
    if points < 2 or low <= 0 or high <= low:
        raise ValueError("need 0 < low < high and points >= 2")
    step = (math.log10(high) - math.log10(low)) / (points - 1)
    return [round(10 ** (math.log10(low) + step * i)) for i in range(points)]

"""One-at-a-time sensitivity: which input actually moves the margin.

Every lever is nudged by the same relative amount and the resulting swing in
gross margin is recorded. Ranking by swing produces a tornado: the levers worth
arguing about at the top, the ones people usually argue about at the bottom.

Two honest caveats on reading the ranking:

1. One-at-a-time analysis ignores interactions. Cache rate and cacheable share
   are not independent, and a model switch usually changes the retry rate too.
   The ranking tells you where to look first, not what the combined effect is.

2. Equal percentage moves are not equally achievable. A +/-20% move in forecast
   volume is a normal planning error; a -20% move in blended token price is a
   modest model or routing change, and the realistic range there is closer to
   -90%. The ranking measures elasticity; achievability is your judgement to add.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from pricelab.model import Economics, PricePlan, Workload, evaluate

# Each lever: how to apply a relative nudge, and why it belongs on the list.
LEVERS: dict[str, tuple[str, Callable[[Workload, float], Workload]]] = {
    "monthly_requests": (
        "Traffic forecast",
        lambda w, f: w.replace(monthly_requests=w.monthly_requests * f),
    ),
    "input_tokens": (
        "Prompt size",
        lambda w, f: w.replace(input_tokens=w.input_tokens * f),
    ),
    "output_tokens": (
        "Response length",
        lambda w, f: w.replace(output_tokens=w.output_tokens * f),
    ),
    "price_multiplier": (
        "Model price tier",
        lambda w, f: w.replace(price_multiplier=w.price_multiplier * f),
    ),
    "cache_hit_rate": (
        "Prompt-cache hit rate",
        # Clamped: a hit rate cannot exceed 1, and a lever that silently produces
        # an impossible input would report a saving nobody can actually bank.
        lambda w, f: w.replace(cache_hit_rate=min(1.0, max(0.0, w.cache_hit_rate * f))),
    ),
    "retry_rate": (
        "Retry rate",
        lambda w, f: w.replace(retry_rate=max(0.0, w.retry_rate * f)),
    ),
}


@dataclass
class LeverImpact:
    lever: str
    label: str
    base_value: float
    low_value: float
    high_value: float
    margin_low: float | None  # margin when the lever moves DOWN
    margin_high: float | None  # margin when the lever moves UP
    swing: float  # absolute margin points between the two ends

    def to_dict(self) -> dict[str, Any]:
        return {
            "lever": self.lever,
            "label": self.label,
            "base_value": self.base_value,
            "low_value": self.low_value,
            "high_value": self.high_value,
            "margin_low": self.margin_low,
            "margin_high": self.margin_high,
            "swing": self.swing,
        }


@dataclass
class Tornado:
    delta: float
    base_margin: float | None
    impacts: list[LeverImpact]

    @property
    def dominant(self) -> LeverImpact | None:
        return self.impacts[0] if self.impacts else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "delta": self.delta,
            "base_margin": self.base_margin,
            "dominant": self.dominant.lever if self.dominant else None,
            "impacts": [i.to_dict() for i in self.impacts],
        }


def _margin(econ: Economics) -> float | None:
    return econ.gross_margin


def _lever_value(workload: Workload, lever: str) -> float:
    return float(getattr(workload, lever))


def tornado(
    workload: Workload,
    plan: PricePlan,
    delta: float = 0.20,
    levers: list[str] | None = None,
) -> Tornado:
    """Rank levers by the gross-margin swing a +/-delta move produces."""
    if not 0 < delta < 1:
        raise ValueError(f"delta must be in (0, 1), got {delta}")

    base = _margin(evaluate(workload, plan))
    names = levers or list(LEVERS)
    impacts: list[LeverImpact] = []

    for name in names:
        label, apply = LEVERS[name]
        low_w = apply(workload, 1.0 - delta)
        high_w = apply(workload, 1.0 + delta)
        m_low = _margin(evaluate(low_w, plan))
        m_high = _margin(evaluate(high_w, plan))
        swing = abs((m_high or 0.0) - (m_low or 0.0))
        impacts.append(
            LeverImpact(
                lever=name,
                label=label,
                base_value=_lever_value(workload, name),
                low_value=_lever_value(low_w, name),
                high_value=_lever_value(high_w, name),
                margin_low=m_low,
                margin_high=m_high,
                swing=swing,
            )
        )

    # Ties broken by name so the ranking is stable across runs — a tornado that
    # reshuffles between identical runs is not evidence of anything.
    impacts.sort(key=lambda i: (-round(i.swing, 12), i.lever))
    return Tornado(delta=delta, base_margin=base, impacts=impacts)

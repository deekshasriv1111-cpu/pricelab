"""Worked scenarios: a workload, a price plan, and the assumptions behind both."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from pricelab.archetypes import Archetype, load_archetypes
from pricelab.model import (
    CustomerEconomics,
    Economics,
    Freemium,
    PerRequest,
    PerSeat,
    PricePlan,
    Tiered,
    Workload,
    customer_economics,
    evaluate,
)

DEFAULT_SCENARIOS_PATH = Path(__file__).resolve().parent.parent / "data" / "scenarios.yaml"

PLAN_TYPES: dict[str, type[PricePlan]] = {
    "per_request": PerRequest,
    "per_seat": PerSeat,
    "tiered": Tiered,
    "freemium": Freemium,
}


def build_plan(spec: dict[str, Any]) -> PricePlan:
    spec = dict(spec)
    kind = spec.pop("kind")
    if kind not in PLAN_TYPES:
        raise ValueError(f"unknown plan kind '{kind}' (known: {', '.join(PLAN_TYPES)})")
    if kind == "tiered":
        spec["tiers"] = tuple(tuple(t) for t in spec["tiers"])
    return PLAN_TYPES[kind](**spec)


def _tidy(text: str) -> str:
    return " ".join(text.split())


@dataclass(frozen=True)
class Scenario:
    id: str
    name: str
    industry: str
    question: str
    assumptions: list[str]
    fixed_cost_note: str
    archetype: Archetype
    workload: Workload
    plan: PricePlan
    requests_per_customer_month: float
    cac_usd: float | None

    def economics(self) -> Economics:
        return evaluate(self.workload, self.plan)

    def customer(self) -> CustomerEconomics:
        return customer_economics(
            self.workload,
            self.plan,
            self.requests_per_customer_month,
            self.cac_usd,
        )

    def to_dict(self) -> dict[str, Any]:
        econ = self.economics()
        return {
            "id": self.id,
            "name": self.name,
            "industry": self.industry,
            "question": self.question,
            "assumptions": self.assumptions,
            "fixed_cost_note": self.fixed_cost_note,
            "archetype": self.archetype.to_dict(),
            "workload": {
                "monthly_requests": self.workload.monthly_requests,
                "input_tokens": self.workload.input_tokens,
                "output_tokens": self.workload.output_tokens,
                "cacheable_share": self.workload.cacheable_share,
                "cache_hit_rate": self.workload.cache_hit_rate,
                "retry_rate": self.workload.retry_rate,
                "model_mix": self.workload.model_mix,
                "routing": self.workload.routing,
                "fixed_monthly_usd": self.workload.fixed_monthly_usd,
            },
            "economics": econ.to_dict(),
            "customer": self.customer().to_dict(),
        }


def load_scenarios(
    path: str | Path | None = None,
    archetypes_path: str | Path | None = None,
) -> dict[str, Scenario]:
    raw = yaml.safe_load(Path(path or DEFAULT_SCENARIOS_PATH).read_text())
    archetypes = load_archetypes(archetypes_path)
    out: dict[str, Scenario] = {}

    for entry in raw["scenarios"]:
        archetype = archetypes[entry["archetype"]]
        # An archetype is the generic shape of a feature; an industry bends it.
        # A clinical note and an essay score are both "document in, structured
        # output out", but they are not the same number of tokens — so a
        # scenario may override the profile, provided it says why.
        overrides = {
            field: entry[field]
            for field in ("input_tokens", "output_tokens", "cacheable_share", "retry_rate")
            if field in entry
        }
        workload = Workload.from_archetype(
            archetype,
            monthly_requests=entry["monthly_requests"],
            model_mix=entry["model_mix"],
            cache_hit_rate=entry.get("cache_hit_rate", 0.0),
            routing=entry.get("routing", "quality_bar"),
            fixed_monthly_usd=entry.get("fixed_monthly_usd", 0.0),
            **overrides,
        )
        cac = entry.get("cac_usd")
        out[entry["id"]] = Scenario(
            id=entry["id"],
            name=entry["name"],
            industry=entry["industry"],
            question=_tidy(entry["question"]),
            assumptions=[_tidy(a) for a in entry["assumptions"]],
            fixed_cost_note=_tidy(entry.get("fixed_cost_note", "")),
            archetype=archetype,
            workload=workload,
            plan=build_plan(entry["plan"]),
            requests_per_customer_month=entry["requests_per_customer_month"],
            cac_usd=cac if cac else None,
        )
    return out


def get_scenario(scenario_id: str, path: str | Path | None = None) -> Scenario:
    scenarios = load_scenarios(path)
    if scenario_id not in scenarios:
        raise SystemExit(
            f"unknown scenario '{scenario_id}' (known: {', '.join(scenarios)})"
        )
    return scenarios[scenario_id]

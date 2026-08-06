"""The Python side of the Python<->TypeScript parity contract.

The web simulator runs entirely in the browser, which means the economics
engine exists twice: once in `pricelab/model.py` and once in
`web/lib/economics.ts`. Two implementations of the same arithmetic drift, and
a pricing tool that quotes two different numbers for the same inputs is worth
less than no tool at all.

`web/public/data/parity.json` is the contract. This module asserts Python still
produces those numbers; `web/scripts/parity.ts` asserts TypeScript does too.
Regenerate the fixture with `pricelab export` only when the change to the
engine is deliberate.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pricelab.model import PerRequest, Workload, evaluate

PARITY_PATH = Path(__file__).resolve().parent.parent / "web" / "public" / "data" / "parity.json"


def load_cases() -> list[dict]:
    if not PARITY_PATH.exists():
        pytest.skip(f"{PARITY_PATH} missing — run `pricelab export` to generate it")
    return json.loads(PARITY_PATH.read_text())["cases"]


def test_fixture_covers_the_features_that_can_drift():
    names = {c["name"] for c in load_cases()}
    assert len(names) >= 5
    routings = {c["workload"]["routing"] for c in load_cases()}
    assert routings == {"quality_bar", "always_best"}
    # A multi-model mix and a zero-cache case must both be pinned, because both
    # are places a port silently diverges.
    assert any(len(c["workload"]["model_mix"]) > 1 for c in load_cases())
    assert any(c["workload"]["cache_hit_rate"] == 0.0 for c in load_cases())


@pytest.mark.parametrize("case", load_cases(), ids=lambda c: c["name"])
def test_python_reproduces_the_parity_fixture(case: dict):
    workload = Workload(**case["workload"])
    plan = PerRequest(price_per_request_usd=case["price_per_request_usd"])
    econ = evaluate(workload, plan)
    expected = case["expected"]

    assert econ.cost.cost_per_request_usd == pytest.approx(expected["cost_per_request_usd"], rel=1e-12)
    assert econ.cost.variable_monthly_usd == pytest.approx(expected["variable_monthly_usd"], rel=1e-12)
    assert econ.cost.total_monthly_usd == pytest.approx(expected["total_monthly_usd"], rel=1e-12)
    assert econ.monthly_revenue_usd == pytest.approx(expected["monthly_revenue_usd"], rel=1e-12)
    assert econ.gross_profit_usd == pytest.approx(expected["gross_profit_usd"], rel=1e-9)
    assert econ.gross_margin == pytest.approx(expected["gross_margin"], rel=1e-9)
    assert econ.contribution_margin == pytest.approx(expected["contribution_margin"], rel=1e-9)
    assert econ.break_even.reachable is expected["break_even_reachable"]
    if expected["break_even_monthly_requests"] is None:
        assert econ.break_even.monthly_requests is None
    else:
        assert econ.break_even.monthly_requests == pytest.approx(
            expected["break_even_monthly_requests"], rel=1e-9
        )

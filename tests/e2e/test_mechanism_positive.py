"""M8: положительная цепочка механизма — verified-правило + modality + права → DEVELOP.

Шаг decide настоящий (config/decide_rules.yml, company_profile, molecules.csv),
входы — минимальный слепок того, что производят предыдущие шаги.
"""

from __future__ import annotations

import json
from decimal import Decimal

from contracts.calc import DemandResult, DemandViewKind, ScenarioKind
from radar.pipeline_steps import StepContext, step_decide

REFERENCE = "data/fixtures/reference"
RULES = "config/calc_defaults.yml"


def _demand() -> DemandResult:
    return DemandResult(
        cohort_key="c-1",
        scenario=ScenarioKind.BASE,
        view=DemandViewKind.COHORT,
        eligible=1000,
        access_share=Decimal("0.6"),
        prescribing_share=Decimal("0.2"),
        treated=120,
        patient_months=Decimal("720"),
        packs=Decimal("720"),
        net_price_per_pack=Decimal("40000"),
        revenue=Decimal("28800000"),
        assumption_keys=["price_per_pack"],
        launch_year=2028,
        horizon_start=2028,
        horizon_end=2030,
        revenue_by_year={2028: Decimal("28800000"), 2029: Decimal("28800000"), 2030: Decimal("28800000")},
        revenue_horizon_total=Decimal("86400000"),
        view_note="",
    )


def _deps(*, verified: bool = True, mechanism_status: str = "ok") -> dict[str, object]:
    base = _demand().model_dump(mode="json")
    scenarios = {
        name: {**base, "revenue": str(Decimal(base["revenue"]) * factor)}
        for name, factor in (("pessimistic", Decimal("0.5")), ("base", Decimal("1")), ("optimistic", Decimal("2")))
    }
    rule = {
        "rule_id": "PRAD-AR",
        "escat_tier": "1",
        "verified_by": "Иванов И.И. (2026-12-01)" if verified else None,
        "kr_ref": "KR12",
        "source_doc": "minzdrav_ru_onco",
    }
    return {
        "calc": {"demands": {"p-1": {"scenarios": scenarios}}},
        "cohort": {
            "cohorts": {
                "p-1": {
                    "cohort_key": "c-1",
                    "cohort_features": ["mcrpc"],
                    "cohort": {
                        "biomarkers": {
                            "hrr": {"status": "known", "value": "required_positive"},
                        }
                    },
                }
            }
        },
        "resolve": {
            "program_key": {"r1": "p-1"},
            "mol_id": {"r1": "mol-zx1042"},
            "mol_labels": {"mol-zx1042": "ZX-1042"},
            "rights_status": {"mol-zx1042": "known"},
            "rights_owner_available": {"mol-zx1042": False},
        },
        "evidence": {"programs": {"p-1": {"comparable": "yes", "grade": "A"}}},
        "competitors": {"by_program": {"p-1": {"count": 0}}},
        "mechanism": {
            "programs": {
                "p-1": {
                    "status": mechanism_status,
                    "rules": [rule] if mechanism_status == "ok" else [],
                    "rf_practice": [rule] if mechanism_status == "ok" else [],
                    "resistance": [],
                    "resistance_coverage": 0,
                    "crowding": {"level": "low", "count": 0},
                }
            }
        },
        "diff": {"reg_events": [], "changed": []},
        "normalize": {"to": {}},
    }


def _decide(deps: dict[str, object]) -> dict[str, object]:
    ctx = StepContext("", "", RULES, REFERENCE, {})
    payload = json.loads(step_decide(deps, ctx))
    return payload["decisions"]["p-1"]


def test_verified_mechanism_positive_chain_develops() -> None:
    decision = _decide(_deps())
    assert decision["action"] == "develop"
    assert "R-develop" in decision["triggered_rule_ids"]


def test_unverified_mechanism_caps_watch() -> None:
    decision = _decide(_deps(verified=False))
    assert decision["action"] == "watch"
    assert "R-mechanism-unverified" in decision["triggered_rule_ids"]


def test_no_targets_caps_watch() -> None:
    decision = _decide(_deps(mechanism_status="no_targets"))
    assert decision["action"] == "watch"
    assert "R-mechanism-unavailable" in decision["triggered_rule_ids"]

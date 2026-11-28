"""Красные тесты контрактов v2, часть calc (FIX F0.7 PR-1, ADR-0007).

До перехода контрактов на v2 тесты помечены contract_v2 и падают.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from contracts.calc import Assumption, DemandResult, DemandViewKind, ScenarioKind
from pydantic import ValidationError

v2 = pytest.mark.contract_v2  # остаётся как маркер принадлежности к v2-контракту


def _assumption(**kw: object) -> Assumption:
    base: dict[str, object] = {
        "key": "price_per_pack",
        "unit": "₽",
        "kind": "assumption",
        "low": Decimal("32000"),
        "base": Decimal("40000"),
        "high": Decimal("48000"),
        "favorable": "up",
        "note": "учебный пример",
    }
    base.update(kw)
    return Assumption(**base)  # type: ignore[arg-type]


@v2
def test_assumption_has_favorable_direction() -> None:
    """F3.1: у допущения есть направление благоприятности up/down/neutral."""
    a = _assumption(favorable="up")
    assert a.favorable == "up"
    down = _assumption(favorable="down")
    assert down.favorable == "down"
    # НДС: рост ставки уменьшает выручку → favorable="down"
    vat = _assumption(key="vat_rate", favorable="down", low=Decimal("0"), base=Decimal("0"), high=Decimal("0.2"))
    assert vat.favorable == "down"
    # favorable отсутствует → ошибка (поле обязательное в v2)
    with pytest.raises(ValidationError, match="favorable"):
        Assumption(
            key="x",
            unit="₽",
            kind="assumption",
            low=Decimal(1),
            base=Decimal(2),
            high=Decimal(3),
            note="",
        )


@v2
def test_assumption_override_log_not_note_accumulation() -> None:
    """F3.6: история переопределений — отдельное поле override_log, note не мутируется."""
    a = _assumption(override_log=[])
    assert a.override_log == []
    b = _assumption(override_log=["price_per_pack: 40000 → 50000"])
    assert b.note == "учебный пример"  # note не тронут
    assert len(b.override_log) == 1


@v2
def test_price_basis_field() -> None:
    """F3.5: основание цены (с НДС / без НДС) — явное поле модели цены."""
    from contracts.calc import PriceAssumption

    pa = PriceAssumption(
        key="price_per_pack",
        unit="₽",
        kind="assumption",
        low=Decimal("32000"),
        base=Decimal("40000"),
        high=Decimal("48000"),
        favorable="up",
        price_basis="incl_vat",
        note="",
    )
    assert pa.price_basis == "incl_vat"
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        PriceAssumption(
            key="x",
            unit="₽",
            kind="assumption",
            low=Decimal(1),
            base=Decimal(2),
            high=Decimal(3),
            favorable="up",
            price_basis="net_of_vat",  # неверное значение
            note="",
        )


@v2
def test_demand_result_horizon_fields() -> None:
    """F3.3: DemandResult несёт временную ось и годовую таблицу выручки."""
    dr = DemandResult(
        cohort_key="c1",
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
        view_note="fixed survival: CALENDAR==COHORT при старте 1 января",
    )
    assert dr.launch_year == 2028
    assert dr.revenue_horizon_total == sum(dr.revenue_by_year.values())
    assert dr.view_note
    # поля обязательны в v2
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        DemandResult(
            cohort_key="c",
            scenario=ScenarioKind.BASE,
            view=DemandViewKind.COHORT,
            eligible=0,
            access_share=Decimal(0),
            prescribing_share=Decimal(0),
            treated=0,
            patient_months=Decimal(0),
            packs=Decimal(0),
            net_price_per_pack=Decimal(0),
            revenue=Decimal(0),
            assumption_keys=[],
        )

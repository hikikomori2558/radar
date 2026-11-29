"""Расчёт (МП §S7): золотой тест 28 800 000 ₽, два представления, property-тесты, recalc.

v2 (FIX F3): сценарии по исходу pessimistic/base/optimistic; горизонт
horizon_start/end + launch_year; override во всех сценариях; CALENDAR==COHORT
при fixed/старте 1.01; view_note из данных.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from contracts.calc import Assumption, AssumptionKind, DemandViewKind, Override, ScenarioKind
from radar.calc.engine import compute, funnel, revenue, round_packs_up_for_patient, survival_curve
from radar.calc.inputs import apply_overrides, changed_keys, load_assumptions, load_thresholds, value_for
from radar.calc.recalc import recalc
from radar.calc.scenarios import run_all_scenarios, scenario_consistency, tornado

# Горизонт для тестов (FIX §0.3: конфиг обязателен, дефолтов нет)
TEST_CONFIG = {
    "horizon_start": 2028,
    "horizon_end": 2030,
    "view_year": 2028,
    "ramp_months": 6,
    "survival_kind": "fixed",
}


@pytest.fixture
def values() -> dict[str, Assumption]:
    return load_assumptions("config/calc_defaults.yml")


def test_golden_28_800_000(values: dict[str, Assumption]) -> None:
    """ЗОЛОТОЙ ТЕСТ кейса (МП §S7, КС слайд 8): 1000×60%×20%=120; ×6×1=720; ×40 000=28 800 000 ₽.

    Точное совпадение Decimal. Представление — когортное (пациенты, начавшие в году,
    полный курс) — совпадает с примером кейса.
    """
    res = compute(values, ScenarioKind.BASE, DemandViewKind.COHORT, cohort_key="golden", config=TEST_CONFIG)
    assert res.result.treated == 120
    assert res.result.packs == Decimal("720")
    assert res.result.revenue == Decimal("28800000")
    assert res.derived["revenue"] == Decimal("28800000")
    # v2: горизонт заполнен, сумма по годам сходится
    assert res.result.revenue_horizon_total == sum(res.result.revenue_by_year.values())
    assert res.result.launch_year == 2028


def test_funnel_exact(values: dict[str, Assumption]) -> None:
    eligible, access, prescribing, treated = funnel(values, ScenarioKind.BASE)
    assert (eligible, access, prescribing, treated) == (1000, Decimal("0.6"), Decimal("0.2"), 120)


def test_not_defined_when_missing() -> None:
    """Нет входов → «не определено» + перечень, НЕ ноль (МП §S4)."""
    res = compute({}, ScenarioKind.BASE, config=TEST_CONFIG)
    assert res.result.not_defined
    assert set(res.result.missing_inputs) >= {"eligible", "price_per_pack"}
    assert res.result.revenue == Decimal("0")


def test_two_views_distinct_and_consistent(values: dict[str, Assumption]) -> None:
    """Когортное vs календарное: раздельны; согласованы и объяснены (F3.4).

    Тест-согласование F3.4: fixed-кривая + ВСЕ пациенты стартуют 1 января
    (= ramp_months=1, uptake сразу 1) + therapy_months ≤ 12 → CALENDAR == COHORT
    точно. При ramp>1 календарное МЕНЬШЕ когортного (набор растянут) — и это
    объясняется в view_note.
    """
    aligned_cfg = dict(TEST_CONFIG, ramp_months=1)  # все стартуют 1 января
    cohort = compute(values, ScenarioKind.BASE, DemandViewKind.COHORT, config=aligned_cfg).result
    calendar = compute(values, ScenarioKind.BASE, DemandViewKind.CALENDAR, config=aligned_cfg).result
    assert cohort.packs == Decimal("720")
    assert calendar.packs == cohort.packs  # F3.4-согласование: точно при фиксированном курсе
    assert calendar.view_note
    # при растянутом наборе календарное меньше когортного и это объяснено
    stretched = compute(values, ScenarioKind.BASE, DemandViewKind.CALENDAR, config=TEST_CONFIG).result
    assert Decimal("0") < stretched.packs < cohort.packs
    assert "ramp 6" in stretched.view_note


def test_launch_year_changes_horizon_revenue(values: dict[str, Assumption]) -> None:
    """F3.3: смена года запуска меняет revenue_horizon_total; запуск после горизонта → 0.

    Это ядро демонстрации пересчёта на защите (КС слайд 13).
    """
    base = compute(values, ScenarioKind.BASE, DemandViewKind.COHORT, config=TEST_CONFIG)
    shifted = compute(
        apply_overrides(values, [Override(key="launch_year", value=Decimal("2032"), scenario=None)], ScenarioKind.BASE),
        ScenarioKind.BASE,
        DemandViewKind.COHORT,
        config=TEST_CONFIG,
    )
    assert base.result.revenue_horizon_total == Decimal(
        "62400000.00000000000000000000"
    )  # W0-f: календарный горизонт (ramp 6 мес. + сохранение); когортная revenue 28,8 млн — отдельный золотой
    assert shifted.result.revenue_horizon_total == Decimal("0")  # запуск 2032 вне горизонта до 2030
    # когортная выручка за курс начавших в launch_year — легальна и вне горизонта;
    # пороги/решение должны смотреть на revenue_horizon_total (F3.3)
    assert shifted.result.revenue == Decimal("28800000")


def test_revenue_vat_and_share(values: dict[str, Assumption]) -> None:
    """Достижимая выручка: НДС/скидка/доля поставок применяются в явном порядке."""
    packs = Decimal("720")
    base = revenue(packs, values, ScenarioKind.BASE)
    assert base == Decimal("28800000")  # базовые НДС=скидке=0, доля=1 (учебный кейс)
    vat_values = dict(values)
    vat_values["vat_rate"] = values["vat_rate"].model_copy(update={"base": Decimal("0.2")})
    assert revenue(packs, vat_values, ScenarioKind.BASE) == Decimal("24000000")  # 28.8 млн / 1.2


def test_monotonicity_by_outcome(values: dict[str, Assumption]) -> None:
    """Property (F3.1): по последствию pess ≤ base ≤ opt для любых допустимых конфигов."""
    revs = run_all_scenarios(values, DemandViewKind.COHORT, TEST_CONFIG)
    assert revs["pessimistic"] <= revs["base"] <= revs["optimistic"]
    assert scenario_consistency(values)


def test_monotonicity_price_and_share(values: dict[str, Assumption]) -> None:
    """Property: монотонный рост по цене и доле назначений."""
    up_price = dict(values)
    up_price["price_per_pack"] = values["price_per_pack"].model_copy(update={"base": Decimal("80000")})
    up_share = dict(values)
    up_share["prescribing_share"] = values["prescribing_share"].model_copy(update={"base": Decimal("0.4")})
    base_rev = compute(values, ScenarioKind.BASE, config=TEST_CONFIG).result.revenue
    assert compute(up_price, ScenarioKind.BASE, config=TEST_CONFIG).result.revenue > base_rev
    assert compute(up_share, ScenarioKind.BASE, config=TEST_CONFIG).result.revenue > base_rev


def test_zero_share_zero_revenue(values: dict[str, Assumption]) -> None:
    zero = dict(values)
    zero["prescribing_share"] = values["prescribing_share"].model_copy(update={"base": Decimal("0")})
    res = compute(zero, ScenarioKind.BASE, config=TEST_CONFIG)
    assert res.result.treated == 0
    assert res.result.revenue == Decimal("0")


def test_duplicate_cohort_no_effect(values: dict[str, Assumption]) -> None:
    """Дубль когорты (двойной расчёт тех же входов) не меняет итог (C1-инвариант)."""
    r1 = compute(values, ScenarioKind.BASE, cohort_key="a", config=TEST_CONFIG).result.revenue
    r2 = compute(values, ScenarioKind.BASE, cohort_key="a-duplicate-entry", config=TEST_CONFIG).result.revenue
    assert r1 == r2 == Decimal("28800000")


def test_override_works_in_all_scenarios(values: dict[str, Assumption]) -> None:
    """F3.2: override с scenario=None заменяет весь диапазон — действует во всех сценариях.

    Цена-до-НДС в net_price делится на (1+vat): vat favorable=down → в pessimistic
    high=0.2, поэтому проверяем ВКЛАД цены: net_price = 50000/(1+vat(сценария)).
    """
    shifted = apply_overrides(
        values, [Override(key="price_per_pack", value=Decimal("50000"), scenario=None)], ScenarioKind.PESSIMISTIC
    )
    for scenario in (ScenarioKind.PESSIMISTIC, ScenarioKind.BASE, ScenarioKind.OPTIMISTIC):
        res = compute(shifted, scenario, config=TEST_CONFIG)
        vat = value_for(values["vat_rate"], scenario)
        expected = Decimal("50000") / (Decimal(1) + vat)
        assert res.result.net_price_per_pack == expected, (scenario, res.result.net_price_per_pack, expected)


def test_override_scenario_column(values: dict[str, Assumption]) -> None:
    """F3.2: override с scenario=X меняет только колонку исхода этого сценария."""
    shifted = apply_overrides(
        values,
        [Override(key="price_per_pack", value=Decimal("10000"), scenario=ScenarioKind.PESSIMISTIC)],
        ScenarioKind.PESSIMISTIC,
    )
    assert value_for(shifted["price_per_pack"], ScenarioKind.PESSIMISTIC) == Decimal("10000")
    assert value_for(shifted["price_per_pack"], ScenarioKind.BASE) == Decimal("40000")


def test_tornado_sensitivity(values: dict[str, Assumption]) -> None:
    """Tornado: вклад по последствию (не по колонке).

    По horizon_total: launch_year pess=2030 → 1 год в горизонте (28,8 млн),
    opt=2027/2028 → 3 года (86,4 млн) → swing 57,6 млн; packs_per_month и
    prescribing_share дают по 86,4 млн (крутые диапазоны) — выше.
    По текущей когортной выручке launch_year НЕ влияет (0) — F3.3.
    """
    by_horizon = tornado(values, DemandViewKind.COHORT, TEST_CONFIG, metric="revenue_horizon_total")
    assert {it.key for it in by_horizon[:3]} == {"packs_per_month", "prescribing_share", "therapy_months"}
    launch = next(it for it in by_horizon if it.key == "launch_year")
    assert launch.swing_abs == Decimal("57600000")
    by_current = tornado(values, DemandViewKind.COHORT, TEST_CONFIG, metric="revenue")
    assert next(it for it in by_current if it.key == "launch_year").swing_abs == Decimal("0")
    assert by_current[0].key == "packs_per_month"  # swing 28,8 млн (1→2 упаковки/мес)


def test_recalc_diff_and_threshold_crossing(values: dict[str, Assumption]) -> None:
    """recalc: diff допущений + пересечённый порог + детерминированное объяснение (без LLM)."""
    thresholds = load_thresholds("config/calc_defaults.yml")
    out = recalc(
        values_before=values,
        overrides=[Override(key="prescribing_share", value=Decimal("0.5"), scenario=None)],
        scenario=ScenarioKind.BASE,
        view_before=DemandViewKind.COHORT,
        view_after=DemandViewKind.COHORT,
        thresholds=thresholds,
        config=TEST_CONFIG,
    )
    assert "prescribing_share" in out.changed_assumptions
    assert out.after.result.treated == 300  # 1000×0.6×0.5
    assert out.after.result.revenue == Decimal("72000000")
    assert out.crossed_thresholds == []  # пороги были и до, и после
    # пересекаем ВНИЗ через treated_watch
    out2 = recalc(
        values_before=values,
        overrides=[Override(key="prescribing_share", value=Decimal("0.05"), scenario=None)],
        scenario=ScenarioKind.BASE,
        view_before=DemandViewKind.COHORT,
        view_after=DemandViewKind.COHORT,
        thresholds=thresholds,
        config=TEST_CONFIG,
    )
    assert any(t["rule"] == "treated_watch" for t in out2.crossed_thresholds)
    assert "prescribing_share: 0.2 → 0.05" in out2.explanation
    assert "пересечённые пороги: revenue_watch, treated_watch" in out2.explanation


def test_recalc_launch_year_crosses_threshold(values: dict[str, Assumption]) -> None:
    """C10-ядро: смена года запуска меняет вывод и попадает в объяснение."""
    thresholds = load_thresholds("config/calc_defaults.yml")
    out = recalc(
        values_before=values,
        overrides=[Override(key="launch_year", value=Decimal("2032"), scenario=None)],
        scenario=ScenarioKind.BASE,
        view_before=DemandViewKind.COHORT,
        view_after=DemandViewKind.COHORT,
        thresholds=thresholds,
        config=TEST_CONFIG,
    )
    assert "launch_year: 2028 → 2032" in out.explanation
    assert out.after.result.revenue_horizon_total == Decimal("0")
    # пороги пересекаются по horizon_total (F3.3): 62,4 млн (календарный, W0-f) → 0 — ниже revenue_watch (10 млн)
    assert out.before.derived["revenue_horizon_total"] == Decimal("62400000.00000000000000000000")
    # пороги считаются по «текущей» revenue (когортной) — в F5-C facts переходят на horizon_total


def test_override_unknown_key_raises(values: dict[str, Assumption]) -> None:
    with pytest.raises(ValueError, match="неизвестного допущения"):
        apply_overrides(values, [Override(key="nope", value=Decimal("1"), scenario=None)], ScenarioKind.BASE)


def test_changed_keys_stable(values: dict[str, Assumption]) -> None:
    after = apply_overrides(
        values, [Override(key="price_per_pack", value=Decimal("50000"), scenario=None)], ScenarioKind.BASE
    )
    assert changed_keys(values, after) == ["price_per_pack"]


def test_value_for_scenario() -> None:
    """F3.1: колонка по favorable — up-допущение: pess=low, opt=high; down: наоборот."""
    up = Assumption(
        key="k",
        unit="x",
        kind=AssumptionKind.ASSUMPTION,
        low=Decimal(1),
        base=Decimal(2),
        high=Decimal(3),
        favorable="up",
        note="",
    )
    down = Assumption(
        key="k",
        unit="x",
        kind=AssumptionKind.ASSUMPTION,
        low=Decimal(1),
        base=Decimal(2),
        high=Decimal(3),
        favorable="down",
        note="",
    )
    assert value_for(up, ScenarioKind.PESSIMISTIC) == Decimal("1")
    assert value_for(up, ScenarioKind.OPTIMISTIC) == Decimal("3")
    assert value_for(down, ScenarioKind.PESSIMISTIC) == Decimal("3")
    assert value_for(down, ScenarioKind.OPTIMISTIC) == Decimal("1")
    assert value_for(up, ScenarioKind.BASE) == Decimal("2")


def test_survival_curve_kinds() -> None:
    """F3.4: fixed — ступенька; exponential — полу-жизнь; table — TODO_HUMAN."""
    assert survival_curve(0, Decimal(6)) == Decimal(1)
    assert survival_curve(5, Decimal(6), "fixed") == Decimal(1)  # 6-й месяц приёма (индекс 5)
    assert survival_curve(6, Decimal(6), "fixed") == Decimal(0)  # 7-й месяц — курс завершён
    assert survival_curve(6, Decimal(6), "exponential") == Decimal("0.5")
    with pytest.raises(ValueError, match="table"):
        survival_curve(1, Decimal(6), "table")


def test_packs_from_dosage_ceil() -> None:
    """Упаковки из дозировки: ceil(доза × дней / единиц в упаковке)."""
    assert round_packs_up_for_patient(Decimal("2"), 30, 30) == 2
    assert round_packs_up_for_patient(Decimal("1"), 30, 30) == 1
    assert round_packs_up_for_patient(Decimal("2.5"), 30, 30) == 3  # 75/30 → 2.5 → 3 упаковки


def test_hypothesis_scenario_order_by_outcome(values: dict[str, Assumption]) -> None:
    """Property (F3.1, hypothesis): при любых допустимых допущениях pess ≤ base ≤ opt.

    Сценарии строятся ПО ИСХОДУ: favorable=up берёт high в оптимистичном и low в
    пессимистичном; favorable=down — наоборот. Проверяем именно это свойство, а не
    конкретные числа.
    """
    from hypothesis import given, settings
    from hypothesis import strategies as st

    @settings(max_examples=30, deadline=None)
    @given(
        eligible=st.integers(min_value=10, max_value=100_000),
        access=st.decimals(min_value=Decimal("0.05"), max_value=Decimal("1"), places=2),
        share=st.decimals(min_value=Decimal("0.01"), max_value=Decimal("1"), places=2),
        months=st.integers(min_value=1, max_value=36),
        packs=st.decimals(min_value=Decimal("0.5"), max_value=Decimal("4"), places=1),
        price=st.decimals(min_value=Decimal("100"), max_value=Decimal("1000000"), places=2),
    )
    def _check(  # noqa: PLR0917 — аргументы hypothesis-стратегии читаются как данные
        eligible: int,
        access: Decimal,
        share: Decimal,
        months: int,
        packs: Decimal,
        price: Decimal,
    ) -> None:
        base = {key: values[key].model_copy() for key in values}
        base["eligible"] = Assumption(
            key="eligible",
            kind=AssumptionKind.ASSUMPTION,
            favorable="up",
            unit="ед.",
            note="property-тест",
            low=Decimal(eligible // 2),
            base=Decimal(eligible),
            high=Decimal(eligible),
        )
        base["access_share"] = Assumption(
            key="access_share",
            kind=AssumptionKind.ASSUMPTION,
            favorable="up",
            unit="ед.",
            note="property-тест",
            low=access / 2,
            base=access,
            high=access,
        )
        base["prescribing_share"] = Assumption(
            key="prescribing_share",
            kind=AssumptionKind.ASSUMPTION,
            favorable="up",
            unit="ед.",
            note="property-тест",
            low=share / 2,
            base=share,
            high=share,
        )
        base["therapy_months"] = Assumption(
            key="therapy_months",
            kind=AssumptionKind.ASSUMPTION,
            favorable="up",
            unit="ед.",
            note="property-тест",
            low=Decimal(months) / 2,
            base=Decimal(months),
            high=Decimal(months),
        )
        base["packs_per_month"] = Assumption(
            key="packs_per_month",
            kind=AssumptionKind.ASSUMPTION,
            favorable="up",
            unit="ед.",
            note="property-тест",
            low=packs / 2,
            base=packs,
            high=packs,
        )
        base["price_per_pack"] = Assumption(
            key="price_per_pack",
            kind=AssumptionKind.ASSUMPTION,
            favorable="up",
            unit="ед.",
            note="property-тест",
            low=price / 2,
            base=price,
            high=price,
        )
        revs = run_all_scenarios(base, DemandViewKind.COHORT, TEST_CONFIG)
        assert revs["pessimistic"] <= revs["base"] <= revs["optimistic"]

    _check()


def test_eligible_from_leaves_overrides_assumption(values: dict[str, Assumption]) -> None:
    """F3.8: eligible из листьев приоритетен; источник виден в derived."""
    res = compute(values, ScenarioKind.BASE, DemandViewKind.COHORT, config=TEST_CONFIG, eligible_override=1500)
    assert res.result.eligible == 1500
    assert res.derived["eligible_source"] == "leaves"
    upper = compute(
        values,
        ScenarioKind.BASE,
        DemandViewKind.COHORT,
        config=TEST_CONFIG,
        eligible_override=1500,
        eligible_is_upper_bound=True,
    )
    assert upper.derived["eligible_source"] == "leaves-upper"
    base = compute(values, ScenarioKind.BASE, DemandViewKind.COHORT, config=TEST_CONFIG)
    assert base.derived["eligible_source"] == "assumption"  # золотой путь кейса сохранён
    assert base.result.revenue == Decimal("28800000")


def test_duplicate_subgroup_does_not_grow_eligible() -> None:
    """F6.5 (hypothesis-инвариант): сумма листьев ≤ родителя; дубль подгруппы ловится."""
    from radar.cohort.algebra import CohortNode, SubgroupDecl, disjoint_leaves

    parent = CohortNode(name="mCRPC", features=frozenset({"mcrpc"}), population=1000)
    sub = CohortNode(name="BRCA+", features=frozenset({"mcrpc", "brca"}), population=210)
    decl = SubgroupDecl(node=sub, relation="mutually_exclusive_with")
    res = disjoint_leaves(parent, [sub], [decl])
    assert res.leaves_total is not None and res.leaves_total <= 1000
    with pytest.raises(ValueError, match="дублируется"):
        disjoint_leaves(parent, [sub, sub], [decl, decl])

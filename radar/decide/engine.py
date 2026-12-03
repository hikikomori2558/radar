"""S8 Decision Rules (FIX F5-C): F5.13 таблица действий — данные (action_table);
F5.14 приоритетный блок (негативные события, BLOCKED) — код; F5.15 тексты и
includes_* — из структурных фактов; F5.16 revisit — числа решателя; F5.17 enum.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from contracts.calc import DemandResult
from contracts.decision import Decision, DecisionFacts
from contracts.entities import RightsStatus
from contracts.enums import Comparable, RecommendationAction

from radar.decide.output import build_justification
from radar.format import format_money, format_share

SIGNED_SCENARIOS = ("pessimistic", "base", "optimistic")
STRONG_GRADES = ("A", "B")


class DecisionRulesError(ValueError):
    """Конфиг правил не валиден."""


@dataclass(frozen=True)
class CompanyProfile:
    """Профиль возможностей компании (F5.13): что компания умеет и что передаёт.

    W2-4 заполняет из записи открытия (FACT/ASSUMPTION + таймкоды); до того — unknown.
    """

    known: bool
    modalities_develop: tuple[str, ...] = ()
    modalities_manufacture: tuple[str, ...] = ()
    tech_transfer: bool = False


UNKNOWN_PROFILE = CompanyProfile(known=False)


@dataclass
class DecisionInput:
    program_key: str
    cohort_key: str
    demand: DemandResult
    evidence_comparable: Comparable  # F5.17: enum из S5
    evidence_grade: str | None  # A–D
    rights_status: RightsStatus  # F5.17: обязателен, None недопустим
    scenario_revenues: dict[str, Decimal]  # pessimistic | base | optimistic
    competitor_count: int | None = None  # из карты конкурентов F5-B
    reg_event_negative: str | None = None  # refused | withdrawal | terminated | None
    molecule_label: str = ""
    modality: str | None = None  # модальность молекулы (small_molecule | cell_therapy | ...)
    rights_owner_available: bool | None = None  # права у третьей стороны, доступны к переговорам
    company_profile: CompanyProfile = UNKNOWN_PROFILE
    # База решателя break-even (F5.16): значения base-сценария
    price_per_pack_base: Decimal | None = None
    prescribing_share_base: Decimal | None = None
    # M6: механизм как вход решения (только GUIDELINE/KB; unverified → WATCH)
    guideline_alternatives_count: int | None = None
    guideline_best_tier: str | None = None
    target_crowding: str | None = None
    resistance_flag: bool | None = None  # None = нет покрытия правил M5 (не «нет резистентности»)
    biomarker_share_known: bool | None = None  # все извлечённые биомаркеры KNOWN
    rules_verified: bool | None = None
    mechanism_status: str | None = None  # ok | no_snapshot | no_targets | unknown_cancer_type | no_rules


def load_rules_config(path: str | Path | None = None) -> dict[str, Any]:
    """Правила из config/decide_rules.yml от корня проекта (F0.3: не от cwd)."""
    from radar.paths import config_dir

    target = Path(path) if path else config_dir() / "decide_rules.yml"
    data: dict[str, Any] = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    required = ("rules", "action_table", "evidence_strong_grades", "pressure_thresholds")
    missing = [key for key in required if key not in data]
    if missing:
        raise DecisionRulesError(f"decide_rules: нет обязательных секций {missing}: {target}")
    if "revenue_watch_floor" not in data["rules"] or "treated_watch_floor" not in data["rules"]:
        raise DecisionRulesError(f"decide_rules: rules без порогов (F0.3: без дефолтов): {target}")
    return data


@dataclass
class _Basis:
    """Буферы основания: сработавшие правила, основание, риски, условия пересмотра."""

    triggered: list[str] = field(default_factory=list)
    basis: list[str] = field(default_factory=list)
    risk: list[str] = field(default_factory=list)
    revisit: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _Predicates:
    """Предикаты контекста решения (F5.13) — имена совпадают с ключами when в таблице."""

    rights: str  # known | unknown | blocked
    floors: str  # met | below | not_defined
    evidence: str  # strong | weak
    profile: str  # developable | not_developable | modality_fit_only | unknown
    pressure: str  # low | medium | high
    owner_available: str | None  # "true"/"false" — только когда известны
    tech_transfer: str | None
    mechanism: str  # verified | unverified | unknown
    mechanism_status: str  # ok | no_snapshot | no_targets | unknown_cancer_type | no_rules | unknown
    guideline_alternatives: str  # zero | positive | unknown
    guideline_tier: str | None
    target_crowding: str  # low | medium | high | unknown
    resistance: str  # true | false | unknown
    biomarker_share_known: str  # true | false | unknown


def _pressure(count: int | None, thresholds: dict[str, Any]) -> str:
    high = int(thresholds["high_gt"])
    medium = int(thresholds["medium_gt"])
    if count is None:
        return "low"  # конкурентов не посчитали — давление не утверждаем (без выдумок)
    if count > high:
        return "high"
    if count > medium:
        return "medium"
    return "low"


def _profile_state(inp: DecisionInput) -> str:
    """Предикат профиля: без модальности молекулы утверждений не делаем (→ unknown)."""
    profile = inp.company_profile
    if not profile.known or inp.modality is None:
        return "unknown"
    if inp.modality in profile.modalities_develop:
        return "developable"
    if inp.modality in profile.modalities_manufacture:
        return "modality_fit_only"
    return "not_developable"


def _floors_state(inp: DecisionInput, rules: dict[str, Any]) -> str:
    """met | below | not_defined — по порогам конфига.

    C10 (МП §12): порог — по ВЫРУЧКЕ ГОРИЗОНТА (revenue_horizon_total): год
    запуска за горизонтом обнуляет её и обязан менять действие (канарейка C10).
    Когортная revenue от года запуска не зависит — стратегический вывод
    считает горизонт.
    """
    demand = inp.demand
    if demand.not_defined:
        return "not_defined"
    revenue_floor = Decimal(str(rules["rules"]["revenue_watch_floor"]["value"]))
    treated_floor = int(rules["rules"]["treated_watch_floor"]["value"])
    met = demand.revenue_horizon_total >= revenue_floor and demand.treated >= treated_floor
    return "met" if met else "below"


def _predicates(inp: DecisionInput, rules: dict[str, Any]) -> _Predicates:
    strong_grades = tuple(str(grade) for grade in rules["evidence_strong_grades"])
    evidence = (
        "strong"
        if inp.evidence_comparable in (Comparable.YES, Comparable.PARTIAL) and inp.evidence_grade in strong_grades
        else "weak"
    )
    return _Predicates(
        rights=inp.rights_status.value,
        floors=_floors_state(inp, rules),
        evidence=evidence,
        profile=_profile_state(inp),
        pressure=_pressure(inp.competitor_count, rules["pressure_thresholds"]),
        owner_available=None if inp.rights_owner_available is None else str(inp.rights_owner_available).lower(),
        tech_transfer=str(inp.company_profile.tech_transfer).lower(),
        mechanism=(
            "verified" if inp.rules_verified is True else "unverified" if inp.rules_verified is False else "unknown"
        ),
        mechanism_status=inp.mechanism_status or "unknown",
        guideline_alternatives=(
            "unknown"
            if inp.guideline_alternatives_count is None
            else "zero"
            if inp.guideline_alternatives_count == 0
            else "positive"
        ),
        guideline_tier=inp.guideline_best_tier,
        target_crowding=inp.target_crowding or "unknown",
        resistance="unknown" if inp.resistance_flag is None else str(inp.resistance_flag).lower(),
        biomarker_share_known=(
            "unknown" if inp.biomarker_share_known is None else str(inp.biomarker_share_known).lower()
        ),
    )


def _match_row(when: dict[str, Any], pred: _Predicates) -> bool:
    """Совпала ли строка таблицы: каждое указанное условие должно выполниться."""
    mapping: dict[str, str | None] = {
        "rights": pred.rights,
        "floors": pred.floors,
        "evidence": pred.evidence,
        "profile": pred.profile,
        "pressure": pred.pressure,
        "owner_available": pred.owner_available,
        "tech_transfer": pred.tech_transfer,
        "mechanism": pred.mechanism,
        "mechanism_status": pred.mechanism_status,
        "guideline_alternatives_count": pred.guideline_alternatives,
        "guideline_best_tier": pred.guideline_tier,
        "target_crowding": pred.target_crowding,
        "resistance_flag": pred.resistance,
        "biomarker_share_known": pred.biomarker_share_known,
    }
    for key, expected in when.items():
        actual = mapping.get(key)
        if actual is None:
            return False  # условие по неизвестному предикату не считается совпадением
        allowed = expected if isinstance(expected, list) else [expected]
        if str(actual).lower() not in [str(a).lower() for a in allowed]:
            return False  # true/True унифицируются; значение None уже отсечено выше
    return True


def _match_action(rules: dict[str, Any], pred: _Predicates) -> tuple[RecommendationAction, str]:
    """Первая совпавшая строка action_table (данные, не код)."""
    for row in rules["action_table"]:
        when: dict[str, Any] = row["when"]
        if _match_row(when, pred):
            return RecommendationAction(str(row["action"])), str(row["rule_id"])
    # нет совпадений → безопасный дефолт с ЯВНЫМ правилом (не тихий)
    return RecommendationAction.WATCH, "R-table-no-match"


def _thresholds_text(inp: DecisionInput, rules: dict[str, Any], buf: _Basis) -> None:
    """Числа порогов в основании ВСЕГДА — и при unknown-правах тоже (дефект 3 аудита).

    W0-c (D-04): формат — format_money/format_count, без Decimal-шума; те же
    функции в _grounding_facts досье (П7: факт и текст совпадают).
    """
    demand = inp.demand
    if not demand.not_defined:
        # F5.15: три значения выручки — числа основания (приёмка F5-C)
        buf.basis.append(
            f"выручка по исходу: пессимистичный {format_money(inp.scenario_revenues['pessimistic'])}, "
            f"базовый {format_money(inp.scenario_revenues['base'])}, "
            f"оптимистичный {format_money(inp.scenario_revenues['optimistic'])} ₽"
        )
    revenue_floor = Decimal(str(rules["rules"]["revenue_watch_floor"]["value"]))
    treated_floor = int(rules["rules"]["treated_watch_floor"]["value"])
    floors = _floors_state(inp, rules)
    if floors == "met":
        buf.triggered.extend(["R-revenue-watch-floor", "R-treated-watch-floor"])
        buf.basis.append(
            f"пороги пройдены: выручка {format_money(demand.revenue)} ≥ {format_money(revenue_floor)}, "
            f"когорта {demand.treated} ≥ {treated_floor}"
        )
    elif floors == "below":
        buf.triggered.append("R-below-floors")
        buf.basis.append(
            f"ниже порогов: выручка {format_money(demand.revenue)} < {format_money(revenue_floor)} "
            f"или когорта {demand.treated} < {treated_floor}"
        )
    else:
        buf.basis.append("входы расчёта не определены (not_defined) — пороги не оцениваются")


def _priority_block(inp: DecisionInput, buf: _Basis) -> RecommendationAction | None:
    """F5.14: правила в КОДЕ — негативные события и BLOCKED-права (до таблицы)."""
    if inp.reg_event_negative:
        buf.triggered.append("R-negative-outcome")
        buf.basis.append(f"отрицательное событие: {inp.reg_event_negative}")
        buf.risk.append("риск остановки программы подтверждён источником")
        buf.revisit.append(f"пересмотр при возобновлении/опровержении события «{inp.reg_event_negative}»")
        return RecommendationAction.DEPRIORITIZE
    if inp.rights_status is RightsStatus.BLOCKED and inp.rights_owner_available is not True:
        buf.triggered.append("R-rights-blocked")
        buf.basis.append("права BLOCKED без доступного обхода — программа не развивается")
        buf.risk.append("риск правовой блокировки подтверждён")
        buf.revisit.append("пересмотр при изменении правового статуса (истечение/оспаривание патента)")
        return RecommendationAction.DEPRIORITIZE
    return None


def _revisit_lines(facts: DecisionFacts, buf: _Basis, floors: str) -> None:
    """Конкретные числа пересмотра из решателя (F5.16); W0-c: формат без Decimal-шума.

    W0-f (D-11): текст связен с состоянием — пороги УЖЕ пройдены (floors=met)
    не обещают «порог достигается при цена ≥ …» (ниже текущей).
    """
    if floors == "met":
        buf.revisit.append("пересмотр при новых клинических данных/событиях или смене прав (recalc: было → стало)")
        return
    if facts.break_even_price is None and facts.break_even_share is None and facts.break_even_launch_year is None:
        buf.revisit.append("пересмотр при росте когорты/цены или появлении данных (recalc)")
        return
    parts = [f"цена ≥ {format_money(facts.break_even_price)} ₽"] if facts.break_even_price else []
    if facts.break_even_share:
        parts.append(f"доля назначений ≥ {format_share(facts.break_even_share)}")
    launch = facts.break_even_launch_year
    tail = f", либо запуск не позже {launch}" if launch else ""
    head = "пересмотр: порог достигается при " if parts else f"пересмотр: запуск не позже {launch or '—'}"
    buf.revisit.append(f"{head}{' и '.join(parts)}{tail}".rstrip())


def decide(inp: DecisionInput, rules: dict[str, Any]) -> Decision:
    """Порядок: приоритетный блок (код, F5.14) → таблица из конфига (F5.13)."""
    demand = inp.demand
    buf = _Basis()

    missing = [s for s in SIGNED_SCENARIOS if s not in inp.scenario_revenues]
    if missing:
        raise DecisionRulesError(f"scenario_revenues без сценариев: {missing} (facts не подменяются)")

    priority = _priority_block(inp, buf)
    pred = _predicates(inp, rules)

    # Числа в основании — ВСЕГДА (и при негативных событиях, и при unknown-правах)
    _thresholds_text(inp, rules, buf)
    if not demand.not_defined:
        weak = "слабые: " if pred.evidence == "weak" else ""
        buf.basis.append(
            f"доказательства {weak}grade {inp.evidence_grade or 'нет'}, сопоставимость {inp.evidence_comparable.value}"
        )
    competitors_text = (
        "число конкурентов неизвестно (карта неполна)"
        if inp.competitor_count is None
        else f"конкурентов (II/III фазы): {inp.competitor_count} — давление {pred.pressure}"
    )
    buf.basis.append(competitors_text)
    if demand.launch_year:
        buf.basis.append(f"год запуска: {demand.launch_year} (Assumption launch_year)")

    if priority is not None:
        action = priority
    else:
        action, rule_id = _match_action(rules, pred)
        buf.triggered.append(rule_id)
        if inp.rights_status is RightsStatus.UNKNOWN:
            buf.triggered.append("R-rights-unknown")
            buf.risk.append("риск блокировки прав до выяснения владельца/территории")
            buf.revisit.append("пересмотр после подтверждения прав (Роспатент/ЕАПВ/лицензиар)")
        if inp.company_profile.known is False:
            buf.risk.append("профиль возможностей компании неизвестен — действие не выше WATCH")

    facts = _build_facts(inp, demand, rules)
    _revisit_lines(facts, buf, pred.floors)

    return _assemble(inp, action, facts, pred, buf)


def _build_facts(inp: DecisionInput, demand: DemandResult, rules: dict[str, Any]) -> DecisionFacts:
    """Структурные факты: числа основания + точки пересмотра решателя (F5.16)."""
    from radar.decide.solver import break_even_launch_year, break_even_price, break_even_share

    revenue_floor = Decimal(str(rules["rules"]["revenue_watch_floor"]["value"]))
    price_star = (
        break_even_price(inp.price_per_pack_base, inp.scenario_revenues["base"], revenue_floor)
        if inp.price_per_pack_base is not None
        else None
    )
    share_star = (
        break_even_share(
            eligible=demand.eligible,
            access_share=demand.access_share,
            prescribing_base=inp.prescribing_share_base or Decimal("0"),
            revenue_base=inp.scenario_revenues["base"],
            threshold=revenue_floor,
        )
        if inp.prescribing_share_base is not None and not demand.not_defined
        else None
    )
    launch_star = (
        break_even_launch_year(
            horizon_start=demand.horizon_start,
            horizon_end=demand.horizon_end,
            annual_revenue=inp.scenario_revenues["base"],
            threshold=revenue_floor,
        )
        if demand.horizon_start is not None and demand.horizon_end is not None
        else None
    )
    return DecisionFacts(
        launch_year=int(demand.launch_year) if demand.launch_year else None,
        revenue_pessimistic=inp.scenario_revenues["pessimistic"],
        revenue_base=inp.scenario_revenues["base"],
        revenue_optimistic=inp.scenario_revenues["optimistic"],
        revenue_horizon_total=demand.revenue_horizon_total,
        thresholds={
            "revenue_watch": revenue_floor,
            "treated_watch": Decimal(str(rules["rules"]["treated_watch_floor"]["value"])),
        },
        break_even_price=price_star,
        break_even_share=share_star,
        break_even_launch_year=launch_star,
        competitor_count=inp.competitor_count,
        evidence_grade=inp.evidence_grade,
        comparable=inp.evidence_comparable,
    )


def _assemble(
    inp: DecisionInput, action: RecommendationAction, facts: DecisionFacts, pred: _Predicates, buf: _Basis
) -> Decision:
    """Сборка Decision: тексты из фактов, includes_* из ПОЛЕЙ (F5.15).

    Клиническая неопределённость — из ПОЛЕЙ доказательств: слабые grade/сопоставимость
    → флаг и явный риск; сильные → флаг False (неопределённость покрывается пересмотром).
    """
    includes_rights = inp.rights_status in (RightsStatus.UNKNOWN, RightsStatus.BLOCKED)
    strong = (
        facts.evidence_grade is not None
        and facts.evidence_grade in STRONG_GRADES
        and inp.evidence_comparable in (Comparable.YES, Comparable.PARTIAL)
    )
    weak_clinical = not strong
    risk_text = "; ".join(buf.risk)
    if weak_clinical:
        risk_text = (risk_text + "; " if risk_text else "") + "клиническая неопределённость (grade/сопоставимость)"
    return Decision(
        program_key=inp.program_key,
        cohort_key=inp.cohort_key,
        action=action,
        primary_basis="; ".join(buf.basis) or "нет оснований",
        primary_risk=risk_text or "ограниченные данные (см. факты)",
        revisit_condition="; ".join(buf.revisit) or "пересмотр при новых данных",
        triggered_rule_ids=list(dict.fromkeys(buf.triggered)),
        justification=build_justification(action, inp.molecule_label),
        includes_launch_year=facts.launch_year is not None,
        includes_clinical_uncertainty=weak_clinical,
        includes_rights_limits=includes_rights,
        limited_by_unknown_profile=not inp.company_profile.known,
        facts=facts,
    )


def load_company_profile(path: str | Path | None = None) -> CompanyProfile:
    """Профиль компании из config/company_profile.yml (W2-4): FACT/ASSUMPTION + таймкоды."""
    from radar.paths import config_dir

    target = Path(path) if path else config_dir() / "company_profile.yml"
    data: dict[str, Any] = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    profile = data.get("profile")
    if not isinstance(profile, dict):
        raise DecisionRulesError(f"company_profile: нет секции profile: {target}")
    claims = data.get("claims", [])
    if not isinstance(claims, list) or not claims:
        raise DecisionRulesError(f"company_profile: claims пусты — профиль нечем подтвердить: {target}")
    for claim in claims:
        for key in ("kind", "statement", "source", "timecode"):
            if key not in claim:
                raise DecisionRulesError(f"company_profile: в утверждении нет {key}: {claim.get('claim_id')}")
        if str(claim["kind"]) not in ("FACT", "ASSUMPTION"):
            raise DecisionRulesError(f"company_profile: kind обязан быть FACT|ASSUMPTION: {claim['claim_id']}")
        if str(claim["kind"]) == "FACT" and not claim.get("verbatim_quote"):
            # FACT без дословной цитаты — не FACT (правило FIX)
            raise DecisionRulesError(f"company_profile: FACT без verbatim_quote: {claim['claim_id']}")
    return CompanyProfile(
        known=bool(profile.get("known", False)),
        modalities_develop=tuple(str(m) for m in profile.get("modalities_develop", [])),
        modalities_manufacture=tuple(str(m) for m in profile.get("modalities_manufacture", [])),
        tech_transfer=bool(profile.get("tech_transfer", False)),
    )

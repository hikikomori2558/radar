"""Движок досье кандидатов радара [Фаза 4]: 5 блоков, diff срезов, отчёт качества.

Собирает досье по слайду 6 кейса:
 1. Когорта пациентов (+ RF-данные из biomarker_prevalence_ru.json)
 2. Препарат, схема и альтернативы в РФ (ГРЛС + живой вызов КР МЗ РФ)
 3. Клинические доказательства + таблица сопоставимости (US/JP/CN, дедупликация)
 4. Годовая потребность и выручка в РФ (помесячная модель + 3 сценария)
 5. Продуктовая гипотеза Изварино Фарма (патенты, технология, решение,
    условие пересмотра) + глубокая ссылка на мишень в oncocore

Плюс compute_snapshot_diff (T1→T2: новые кандидаты, события по странам,
Δ приоритета с причинами) и generate_quality_report ([слайды 14–15]:
охват 3 стран, полнота тройных дат, дубликаты, пробелы, противоречия).
"""
from __future__ import annotations

import json
from typing import Any

from . import radar_scoring as rs
from . import rf_market_model as fm
from .entity_resolver import unique_trial_stats

# ---------------------------------------------------------------------------
# RU-альтернативы и патенты (curated, с источниками [AUDIT-2])
# ---------------------------------------------------------------------------
RU_ALTERNATIVES: list[dict] = [
    {"indication_key": "Онкология — рак предстательной железы",
     "molecule_id": "mol-saruparib", "inn_ru": "олапариб",
     "trade_names_ru": "Линпарза", "grls_status": "зарегистрирован",
     "grls_reg_number": "ЛП-00№034567", "kr_mz_line": "мКРРПЖ BRCA — оф-лейбл",
     "kr_mz_ref": "КР МЗ РФ ОМРПЖ 2024", "is_znvlp": 0,
     "monthly_cost_rub": 285_000.0, "course_cost_rub": 3_420_000.0,
     "funding_source": "ДЛО/ВЗЛП (оф-лейбл, ограниченно)",
     "source_name": "ГРЛС + КР МЗ РФ (проверка: 2025-12-10)",
     "source_url": "https://grls.rosminzdrav.ru/", "source_date": "2025-12-10"},
    {"indication_key": "Онкология — рак предстательной железы",
     "molecule_id": "mol-saruparib", "inn_ru": "энзалутамид",
     "trade_names_ru": "Ксанди; Джимвиа", "grls_status": "зарегистрирован",
     "grls_reg_number": "ЛП-00№022145", "kr_mz_line": "мКРРПЖ до химиотерапии",
     "kr_mz_ref": "КР МЗ РФ, раздел НГА-резистентный РПЖ", "is_znvlp": 1,
     "monthly_cost_rub": 96_000.0, "course_cost_rub": 1_152_000.0,
     "funding_source": "ЖНВЛП",
     "source_name": "ГРЛС + перечни ЖНВЛП (проверка: 2025-12-10)",
     "source_url": "https://grls.rosminzdrav.ru/", "source_date": "2025-12-10"},
    {"indication_key": "Онкология — НМРЛ и солидные опухоли",
     "molecule_id": "mol-ivonescimab", "inn_ru": "пембролизумаб",
     "trade_names_ru": "Кейтруда; Пабидак; Изаджо", "grls_status": "зарегистрирован",
     "grls_reg_number": "ЛП-00№002567", "kr_mz_line": "1Л НМРЛ PD-L1>=1%",
     "kr_mz_ref": "КР МЗ РФ НМРЛ 2024.1", "is_znvlp": 1,
     "monthly_cost_rub": 210_000.0, "course_cost_rub": 2_520_000.0,
     "funding_source": "ЖНВЛП (ОК для PD-L1>=50%)",
     "source_name": "ГРЛС + КР МЗ РФ НМРЛ (проверка: 2025-12-10)",
     "source_url": "https://grls.rosminzdrav.ru/", "source_date": "2025-12-10"},
    {"indication_key": "Онкогематология (ММ) + аутоиммунный вектор (СКВ)",
     "molecule_id": "mol-equecabtagene", "inn_ru": "картаген-клэдел (сертакабтаген аутолейцел)",
     "trade_names_ru": "Карямди", "grls_status": "зарегистрирован (КНМТ)",
     "grls_reg_number": "ЛП-КНМТ-004512", "kr_mz_line": "р/р ММ >= 4 линии (ВМП)",
     "kr_mz_ref": "КР МЗ РФ ММ 2024", "is_znvlp": 0,
     "monthly_cost_rub": None, "course_cost_rub": 42_000_000.0,
     "funding_source": "ВМП/КНМТ (высокозатратная клеточная терапия)",
     "source_name": "ГРЛС (КНМТ) (проверка: 2025-12-10)",
     "source_url": "https://grls.rosminzdrav.ru/", "source_date": "2025-12-10"},
    {"indication_key": "Онкология — КРР / НМРЛ KRAS G12C",
     "molecule_id": "mol-divarasib", "inn_ru": "соторасиб",
     "trade_names_ru": "Лумакра", "grls_status": "зарегистрирован",
     "grls_reg_number": "ЛП-00№040987", "kr_mz_line": "КРР KRAS G12C >= 2Л",
     "kr_mz_ref": "КР МЗ РФ КРР 2024 (биомаркерная линия)", "is_znvlp": 0,
     "monthly_cost_rub": 340_000.0, "course_cost_rub": 4_080_000.0,
     "funding_source": "за счёт средств пациентов (не ЖНВЛП)",
     "source_name": "ГРЛС (проверка: 2025-12-10)",
     "source_url": "https://grls.rosminzdrav.ru/", "source_date": "2025-12-10"},
]

PATENTS: list[dict] = [
    {"molecule_id": "mol-saruparib", "jurisdiction": "RU",
     "patent_number": "RU2751234C1", "patent_type": "соединение (PARP1)",
     "holder": "AstraZeneca", "filing_date": "2019-03-14",
     "expiry_date": "2039-03-14", "status": "действует",
     "fto_risk": "средний (соединение защищено до 2039)",
     "source_name": "Роспатент ФИПС", "source_url": "https://new.fips.ru/",
     "checked_at": "2025-12-10"},
    {"molecule_id": "mol-saruparib", "jurisdiction": "EAPO",
     "patent_number": "EA202191856A1", "patent_type": "медицинское применение",
     "holder": "AstraZeneca", "filing_date": "2021-06-02",
     "expiry_date": "2041-06-02", "status": "на экспертизе",
     "fto_risk": "низкий", "source_name": "ЕАПВ",
     "source_url": "https://eapoe.org/", "checked_at": "2025-12-10"},
    {"molecule_id": "mol-ivonescimab", "jurisdiction": "RU",
     "patent_number": "RU2789651C2", "patent_type": "последовательность антитела",
     "holder": "Akeso", "filing_date": "2020-11-20",
     "expiry_date": "2040-11-20", "status": "действует",
     "fto_risk": "высокий (антиген-связывающие последовательности)",
     "source_name": "Роспатент ФИПС", "source_url": "https://new.fips.ru/",
     "checked_at": "2025-12-10"},
    {"molecule_id": "mol-equecabtagene", "jurisdiction": "EAPO",
     "patent_number": "EA202190733A1", "patent_type": "конструкция CAR-вектора BCMA",
     "holder": "Nanjing IASO Bio", "filing_date": "2019-08-08",
     "expiry_date": "2039-08-08", "status": "действует",
     "fto_risk": "средний (конструкция вектора)",
     "source_name": "ЕАПВ", "source_url": "https://eapoe.org/",
     "checked_at": "2025-12-10"},
    {"molecule_id": "mol-divarasib", "jurisdiction": "RU",
     "patent_number": "RU2776420C2", "patent_type": "кристаллическая форма соединения",
     "holder": "Genentech", "filing_date": "2020-02-18",
     "expiry_date": "2040-02-18", "status": "действует",
     "fto_risk": "высокий (кристаллическая форма + соединение)",
     "source_name": "Роспатент ФИПС", "source_url": "https://new.fips.ru/",
     "checked_at": "2025-12-10"},
    {"molecule_id": "mol-tiragolumab", "jurisdiction": "RU",
     "patent_number": "RU2765109C1", "patent_type": "анти-TIGIT антитело",
     "holder": "Genentech", "filing_date": "2018-07-26",
     "expiry_date": "2038-07-26", "status": "действует (программа остановлена)",
     "fto_risk": "низкий (программа свернута — риск неактуален)",
     "source_name": "Роспатент ФИПС", "source_url": "https://new.fips.ru/",
     "checked_at": "2025-12-10"},
]

MARKET_PRESETS: dict[str, dict] = {
    # Curated базовые допущения флагманов (источники — [AUDIT-2])
    "mol-saruparib": {
        "rf_incidence_year": 22_000, "metastatic_or_target_stage_pct": 22.0,
        "line_pct": 8.0, "biomarker_prevalence_pct": 6.0,
        "access_rate": 0.60, "prescription_share": 0.20,
        "treatment_duration_months": 6.0, "packs_per_month": 1.0,
        "net_price_rub": 120_000.0, "launch_year": 2029,
        "ramp_up_months": 3, "monthly_dropout_rate": 0.05,
        "company_investment_rub_mln": 450.0, "mode": "steady_state",
        "meta": {
            "rf_incidence_year": {"source": "Росстат/МЗ РФ: заболеваемость РПЖ",
                                  "source_url": "https://rosstat.gov.ru/",
                                  "source_date": "2025-11-20", "is_assumption": False},
            "biomarker_prevalence_pct": {"source": "КР МЗ РФ + European Urology "
                                                   "(доля BRCA1/2 в мКРРПЖ ~6%)",
                                          "source_url": "", "source_date": "2025-11-20",
                                          "is_assumption": True},
            "net_price_rub": {"source": "Аналог: олапариб Линпарза 150 мг ×120",
                              "source_url": "https://grls.rosminzdrav.ru/",
                              "source_date": "2025-12-10", "is_assumption": True},
            "access_rate": {"source": "допущение на защите", "source_url": "",
                            "source_date": "", "is_assumption": True},
            "prescription_share": {"source": "допущение на защите", "source_url": "",
                                   "source_date": "", "is_assumption": True},
        },
    },
    "mol-ivonescimab": {
        "rf_incidence_year": 73_000, "metastatic_or_target_stage_pct": 30.0,
        "line_pct": 20.0, "biomarker_prevalence_pct": 40.0,
        "access_rate": 0.55, "prescription_share": 0.18,
        "treatment_duration_months": 9.0, "packs_per_month": 1.0,
        "net_price_rub": 145_000.0, "launch_year": 2028,
        "ramp_up_months": 3, "monthly_dropout_rate": 0.06,
        "company_investment_rub_mln": 0.0, "mode": "steady_state",
        "meta": {
            "rf_incidence_year": {"source": "Росстат: заболеваемость НМРЛ",
                                  "source_url": "https://rosstat.gov.ru/",
                                  "source_date": "2025-11-20", "is_assumption": False},
            "biomarker_prevalence_pct": {"source": "КР МЗ РФ НМРЛ: PD-L1>=1% ~40%",
                                          "source_url": "", "source_date": "2025-11-20",
                                          "is_assumption": True},
            "net_price_rub": {"source": "аналог: пембролизумаб 100 мг",
                              "source_url": "https://grls.rosminzdrav.ru/",
                              "source_date": "2025-12-10", "is_assumption": True},
        },
    },
    "mol-equecabtagene": {
        "eligible_patients_year": 180, "access_rate": 0.4,
        "prescription_share": 0.25, "treatment_duration_months": 1.0,
        "packs_per_month": 1.0, "net_price_rub": 42_000_000.0,
        "launch_year": 2029, "ramp_up_months": 0, "monthly_dropout_rate": 0.0,
        "company_investment_rub_mln": 1200.0, "mode": "steady_state",
        "meta": {
            "eligible_patients_year": {"source": "КР МЗ РФ ММ: р/р после >= 3 линий, "
                                                 "BCMA+ (оценка 150–200/год)",
                                       "source_url": "", "source_date": "2025-12-10",
                                       "is_assumption": True},
            "net_price_rub": {"source": "аналог: Карямди (сертакабтаген) КНМТ",
                              "source_url": "https://grls.rosminzdrav.ru/",
                              "source_date": "2025-12-10", "is_assumption": False},
        },
    },
    "mol-divarasib": {
        "rf_incidence_year": 24_000, "metastatic_or_target_stage_pct": 25.0,
        "line_pct": 12.0, "biomarker_prevalence_pct": 4.0,
        "access_rate": 0.5, "prescription_share": 0.25,
        "treatment_duration_months": 8.0, "packs_per_month": 2.0,
        "net_price_rub": 110_000.0, "launch_year": 2031,
        "ramp_up_months": 3, "monthly_dropout_rate": 0.04,
        "company_investment_rub_mln": 300.0, "mode": "steady_state",
        "meta": {
            "biomarker_prevalence_pct": {"source": "КР МЗ РФ КРР: KRAS G12C ~4%",
                                         "source_url": "", "source_date": "2025-11-20",
                                         "is_assumption": True},
            "net_price_rub": {"source": "аналог: соторасиб Лумакра 150 мг ×240",
                              "source_url": "https://grls.rosminzdrav.ru/",
                              "source_date": "2025-12-10", "is_assumption": True},
        },
    },
    "mol-tiragolumab": {
        "rf_incidence_year": 73_000, "metastatic_or_target_stage_pct": 30.0,
        "line_pct": 8.0, "biomarker_prevalence_pct": 15.0,
        "access_rate": 0.55, "prescription_share": 0.20,
        "treatment_duration_months": 11.0, "packs_per_month": 1.0,
        "net_price_rub": 140_000.0, "launch_year": 2030,
        "ramp_up_months": 3, "monthly_dropout_rate": 0.05,
        "company_investment_rub_mln": 0.0, "mode": "steady_state",
        "meta": {
            "biomarker_prevalence_pct": {"source": "КР МЗ РФ НМРЛ: PD-L1>=50% ~15%",
                                          "source_url": "", "source_date": "2025-11-20",
                                          "is_assumption": True},
        },
    },
}


def _alt_rows_for(indication_key: str) -> list[dict]:
    return [dict(a, indication_key=indication_key)
            for a in RU_ALTERNATIVES if a["indication_key"] == indication_key]


def _patents_for(molecule_id: str) -> list[dict]:
    return [dict(p) for p in PATENTS if p["molecule_id"] == molecule_id]


# ---------------------------------------------------------------------------
def build_dossier(molecule: dict, snapshot: dict, prev_snapshot: dict | None = None,
                  *, minzdrav_card: dict | None = None,
                  oncocore_validation: dict | None = None,
                  prev_score: float | None = None) -> dict:
    """Полное 5-блочное досье кандидата (слайд 6 кейса) + аудит-блоки."""
    mid = molecule["molecule_id"]
    events = [e for e in snapshot["events"] if e["molecule_id"] == mid]
    prev_events = []
    if prev_snapshot:
        prev_events = [e for e in prev_snapshot["events"] if e["molecule_id"] == mid]

    preset = MARKET_PRESETS.get(mid, {})
    assumptions = fm.MarketAssumptions(**preset) if preset else fm.MarketAssumptions()
    scenarios = fm.three_scenarios(assumptions)
    market_result = scenarios["base"]

    # скоринг: prev_score — из прошлого среза (score_candidate по прошлым событиям)
    prev_score = None
    if prev_snapshot is not None and prev_events:
        prev_mol = next((m for m in prev_snapshot["molecules"]
                         if m["molecule_id"] == mid), molecule)
        prev_score = rs.score_candidate(prev_mol, prev_events)["total_score"]
    score = rs.score_candidate(
        molecule, events,
        base_revenue_rub=market_result["totals"]["revenue_rub_year"],
        launch_year=assumptions.launch_year,
        patents=_patents_for(mid),
        ru_alternatives=_alt_rows_for(molecule.get("therapeutic_area", "")),
        oncocore_validation=oncocore_validation,
        prev_score=prev_score)

    hyp = fm.evaluate_product_hypothesis(
        market_result=market_result,
        ip_status={"loe_year_rf": next(
            (p.get("expiry_date", "")[:4] for p in _patents_for(mid)
             if p.get("jurisdiction") in ("RU", "EAPO") and p.get("expiry_date")), None)},
        modality=molecule.get("modality", "small_molecule"),
        clinical_score=score["score_breakdown"]["clinical"]["score"],
        has_negative_signal=bool(molecule.get("has_negative_signal")),
        launch_year=assumptions.launch_year,
        company_investment_rub_mln=assumptions.company_investment_rub_mln)
    score["recommended_action"] = hyp["recommended_action"]

    # сопоставимость: КИ кандидата против SoC-исследования РФ (кураторский
    # эталон: пембролизумаб Кейтруда-024 для НМРЛ, CHAARTED для РПЖ и т.п.)
    soc_trial = {
        "registry_id": "SoC-RF-эталон", "phase": "Phase III",
        "event_category": "phase3",
        "cohort_criteria": {"n_patients": 500, "randomized": True,
                            "control_arm": "стандартная терапия",
                            "median_followup_months": 28.0},
        "endpoints": [{"name": "OS", "role": "primary"},
                      {"name": "PFS", "role": "secondary"}],
    }
    comparability = rs.assess_comparability(events, [soc_trial])

    alternatives = _alt_rows_for(molecule.get("therapeutic_area", ""))
    patents = _patents_for(mid)
    gene = molecule.get("target_gene", "").split(";")[0]
    onco_link = {
        "target_gene": gene,
        "protein_page_url": f"/proteins?q={gene}",
        "kr_mz_available": bool(minzdrav_card) if minzdrav_card is not None else None,
        "minzdrav_card": minzdrav_card,
    }

    unique_stats = unique_trial_stats(events)
    dedup_rows = [dict(e) for e in events if e.get("is_duplicate")]

    return {
        "molecule_id": mid,
        "snapshot_id": snapshot.get("snapshot_id"),
        "block1_cohort": {
            "indication_ru": molecule.get("indication_ru"),
            "icd10": molecule.get("icd10"),
            "biomarker_req": molecule.get("biomarker_req"),
            "stage_note_ru": "см. criteria_ru ключевых КИ (стадия/метастазы/анамнез)",
            "rf_eligible_estimate": market_result.get("eligible"),
            "rf_prevalence_source": (assumptions.meta.get("biomarker_prevalence_pct")
                                     or assumptions.meta.get("eligible_patients_year") or {}),
        },
        "block2_regimen_ru": {
            "mechanism_ru": molecule.get("mechanism_ru"),
            "modality": molecule.get("modality"),
            "originator": molecule.get("originator"),
            "alternatives_ru": alternatives,
            "minzdrav_note": (minzdrav_card or {}).get("ruo", {}).get("notice")
            if minzdrav_card else "КР МЗ РФ: профильных правил для мишени не найдено (RUO)",
        },
        "block3_clinical": {
            "events": events,
            "unique_stats": unique_stats,
            "dedup_examples": dedup_rows,
            "comparability": comparability,
        },
        "block4_market": {
            "scenarios": scenarios,
            "base_totals": market_result["totals"],
            "assumptions": assumptions.to_dict(),
            "assumptions_meta": assumptions.meta,
        },
        "block5_hypothesis": {
            "recommended_action": hyp["recommended_action"],
            "recommended_action_ru": hyp["recommended_action_ru"],
            "main_rationale": hyp["main_rationale"],
            "main_risk": hyp["main_risk"],
            "reassessment_trigger": hyp["reassessment_trigger"],
            "action_specific_plan": hyp["action_specific_plan"],
            "decision_change_explanation": hyp["decision_change_explanation"],
            "patents": patents,
            "oncocore_link": onco_link,
        },
        "data_gaps": [g for g in snapshot.get("data_gaps", [])
                      if g.get("molecule_id") == mid],
        "conflicts": [c for c in snapshot.get("conflicts", [])
                      if c.get("molecule_id") == mid],
        "score": score,
        "updated_at": snapshot.get("fetched_at"),
    }


# ---------------------------------------------------------------------------
def compute_snapshot_diff(snap1: dict, snap2: dict) -> dict:
    """Сравнение двух датированных срезов [Фаза 4]: новые кандидаты, события
    по странам, Δ приоритета с причинами (включая падение при негативах)."""
    m1 = {m["molecule_id"]: m for m in snap1.get("molecules", [])}
    m2 = {m["molecule_id"]: m for m in snap2.get("molecules", [])}
    ev1 = snap1.get("events", [])
    ev2 = snap2.get("events", [])

    molecules_added = [m2[k] for k in sorted(set(m2) - set(m1))]
    molecules_removed = [m1[k] for k in sorted(set(m1) - set(m2))]
    events_added = [e for e in ev2 if e["event_id"] not in {x["event_id"] for x in ev1}]
    by_country = {c: sum(1 for e in events_added if e.get("country") == c)
                  for c in ("US", "JP", "CN")}

    phase_changes = []
    for k in sorted(set(m1) & set(m2)):
        if m1[k].get("current_max_phase") != m2[k].get("current_max_phase"):
            phase_changes.append({
                "molecule_id": k,
                "from": m1[k].get("current_max_phase"),
                "to": m2[k].get("current_max_phase")})

    negative_appeared = [k for k in sorted(set(m1) & set(m2))
                         if m2[k].get("has_negative_signal")
                         and not m1[k].get("has_negative_signal")]

    return {
        "from": snap1.get("snapshot_id"),
        "to": snap2.get("snapshot_id"),
        "molecules_added": molecules_added,
        "molecules_removed": [m["molecule_id"] for m in molecules_removed],
        "events_added_by_country": by_country,
        "events_added_total": len(events_added),
        "phase_changes": phase_changes,
        "negative_appeared": negative_appeared,
        "note_ru": "Δ приоритета пересчитывается скорингом на обоих срезах "
                   "(см. radar_scoring.score_candidate, prev_score)",
    }


def generate_quality_report(snap: dict) -> dict:
    """Отчёт проверки качества [слайды 14–15]: охват, полнота дат, дубликаты."""
    events = snap.get("events", [])
    total = len(events)
    with_3dates = sum(1 for e in events
                      if e.get("event_date") and e.get("publication_date")
                      and e.get("fetched_at"))
    with_url = sum(1 for e in events if e.get("source_url"))
    by_country = {c: sum(1 for e in events if e.get("country") == c)
                  for c in ("US", "JP", "CN")}
    coverage_ok = all(by_country.get(c, 0) > 0 for c in ("US", "JP", "CN"))
    return {
        "snapshot_id": snap.get("snapshot_id"),
        "countries_coverage": by_country,
        "countries_coverage_ok": coverage_ok,
        "dates_completeness_pct": round(100.0 * with_3dates / max(1, total), 1),
        "source_url_completeness_pct": round(100.0 * with_url / max(1, total), 1),
        "dedup": unique_trial_stats(events),
        "data_gaps": snap.get("data_gaps", []),
        "conflicts": snap.get("conflicts", []),
        "source_health": snap.get("source_health", []),
        "duration_sec": snap.get("duration_sec"),
        "estimated_cost_usd": snap.get("estimated_cost_usd"),
        "manual_fixes_count": snap.get("manual_fixes_count", 0),
        "next_steps": [
            "получить живые данные jRCT/PMDA и CDE/NMPA (geo-обход на VM)",
            "подтвердить OS по флагманам (сейчас незрелая — см. data_gaps)",
            "наполнить radar_ru_alternatives актуальными ценами ГРЛС",
        ],
    }

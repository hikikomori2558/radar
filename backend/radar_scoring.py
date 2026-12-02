"""Детерминированный скоринг кандидатов радара [AUDIT-6, Фаза 3].

5 компонентов (веса настраиваются, сумма = 100):
 1. clinical_score            30% — фаза, N, рандомизация, эффект (ORR/HR),
                                     штраф за токсичность Grade 3–4 > 60% и
                                     ЖЁСТКИЙ мультипликатор негативного события
                                     (×0.25 Terminated/провал POC/отказ; ×0.6
                                     Suspended/Clinical Hold) [AUDIT-5]
 2. unmet_need_ru_score       20% — альтернативы в ГРЛС/КР МЗ РФ
 3. market_rf_score           20% — достижимая выручка РФ (log-шкала,
                                     10–500+ млн ₽/год) с поправкой на год запуска
 4. ip_feasibility_score      20% — LOE/права РФ-ЕАЭС + выполнимость трансфера
                                     (малая молекула > биологика > CAR-T)
 5. molecular_validation_score 10% — валидация мишени в oncocore (3D, prevalence)

Результат: total_score 0..100, score_breakdown (покомпонентно, с формулами
на русском), priority_tier, delta_vs_prev_snapshot, priority_change_reasons.
Никаких «магических» оценок: каждый компонент — прозрачная функция входов.

assess_comparability — честный вердикт сопоставимости КИ кандидата и
РФ SoC-исследований (популяция/дизайн/конечная точка/наблюдение).
"""
from __future__ import annotations

from typing import Any, Iterable

WEIGHTS = {
    "clinical": 30,
    "unmet_need_ru": 20,
    "market_rf": 20,
    "ip_feasibility": 20,
    "molecular_validation": 10,
}

PHASE_RANK = {"Phase I": 10, "Phase I/II": 25, "Phase II": 40,
              "Phase II/III": 60, "Phase III": 75, "Filing": 85,
              "Approved": 90, "Rejected/Withdrawn": 0}

# мультипликаторы негативных сигналов [AUDIT-5]
NEGATIVE_MULTIPLIER = {
    "terminated": 0.25,
    "failed_primary_endpoint": 0.25,
    "regulatory_rejection": 0.25,
    "suspended": 0.60,
    "clinical_hold": 0.60,
}

# выполнимость трансфера для Изварино Фарма (малая молекула проще всех)
MODALITY_FEASIBILITY = {
    "small_molecule": 1.0,
    "rna_gene": 0.85,
    "radioligand": 0.7,
    "biologic_mab": 0.6,
    "adc": 0.5,
    "cell_therapy": 0.3,   # аутологичная CAR-T — самая сложная логистика/GMP
}

# RU-альтернативы по терапевтическим областям (0 = аналогов нет/ограничены):
# seed-значения, переопределяются rows из radar_ru_alternatives
DEFAULT_RU_ALTERNATIVES = {
    "Онкология — рак предстательной железы": 1,   # абиратерон/энзалутамид есть,
                                                  # но PARP-линия BRCA ограничена
    "Онкология — НМРЛ и солидные опухоли": 3,     # пембролизумаб и аналоги
    "Онкогематология (ММ) + аутоиммунный вектор (СКВ)": 1,
    "Онкология — КРР / НМРЛ KRAS G12C": 0,        # таргета KRAS G12C в РФ нет
}


def _tier(score: float) -> str:
    if score >= 70:
        return "Высокий"
    if score >= 45:
        return "Средний"
    if score >= 25:
        return "Наблюдение"
    return "Снизить приоритет"


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def clinical_score(molecule: dict, events: list[dict]) -> tuple[float, str]:
    """Фазовая зрелость + N + рандомизация + эффект − токсичность;
    мультипликатор негативного события применяется к итогу компонента."""
    rank = PHASE_RANK.get(molecule.get("current_max_phase", ""), 20)
    base = 40.0 * rank / 90.0                       # фаза: до 40 из 100
    unique = [e for e in events if not e.get("is_duplicate")]
    trials = [e for e in unique if e.get("event_category") in
              ("phase1", "phase2", "phase3")]
    if trials:
        n_max = max((e.get("cohort_criteria") or {}).get("n_patients", 0)
                    for e in trials)
        base += min(15.0, 15.0 * n_max / 400.0)     # N: до 15 из 100
        if any((e.get("cohort_criteria") or {}).get("randomized") for e in trials):
            base += 10.0                            # рандомизация
        orrs = [e.get("efficacy", {}).get("orr_pct") for e in trials
                if e.get("efficacy", {}).get("orr_pct") is not None]
        if orrs:
            base += min(20.0, max(orrs) / 100.0 * 20.0)   # эффект ORR
        hrs = [e.get("efficacy", {}).get("rfs_hr") or
               e.get("efficacy", {}).get("pfs_hr_vs_pembro") or
               e.get("efficacy", {}).get("pfs_hr_vs_control") for e in trials]
        hrs = [h for h in hrs if h]
        if hrs and min(hrs) < 1.0:
            base += 15.0 * (1.0 - min(hrs))         # HR<1 — до 15 из 100
        toxicities = [e.get("safety", {}).get("grade34_toxicity_pct") for e in trials
                      if e.get("safety", {}).get("grade34_toxicity_pct") is not None]
        if toxicities and max(toxicities) > 60.0:
            base -= 15.0                            # жёсткий штраф токсичности
    base = _clamp(base)

    # [AUDIT-5] жёсткий мультипликатор негативного события
    negative_reason = ""
    mult = 1.0
    neg_events = [e for e in unique if e.get("is_negative")]
    for e in neg_events:
        et = (e.get("event_type") or "").lower()
        if "terminat" in et or "не достигнута" in (e.get("summary_ru") or ""):
            mult = min(mult, NEGATIVE_MULTIPLIER["terminated"])
            negative_reason = ("КИ III фазы остановлено, первичная точка PFS "
                               "не достигнута — мультипликатор ×0,25")
        elif "suspend" in et or "приостанов" in et:
            mult = min(mult, NEGATIVE_MULTIPLIER["suspended"])
            negative_reason = "КИ приостановлено — мультипликатор ×0,6"
    if not negative_reason and neg_events:
        negative_reason = "негативный сигнал реестра — понижающий множитель"
    formula = (f"({base:.1f} базовых баллов: фаза {molecule.get('current_max_phase')}, "
               f"N, рандомизация, ORR/HR, токсичность)"
               + (f" × {mult} (негативный сигнал: {negative_reason})" if mult < 1 else ""))
    return _clamp(base * mult), formula


def unmet_need_ru_score(molecule: dict, ru_alternatives: Iterable[dict]) -> tuple[float, str]:
    """Чем меньше зарегистрированных альтернатив РФ по профилю — тем выше балл."""
    alts = [a for a in ru_alternatives
            if not molecule.get("molecule_id") or
            a.get("molecule_id") != molecule.get("molecule_id")]
    area = molecule.get("therapeutic_area", "")
    area_alts = [a for a in alts if a.get("indication_key") == area] or \
        [a for a in alts if (a.get("kr_mz_line") or "")][:0]
    n = len(list(area_alts)) or DEFAULT_RU_ALTERNATIVES.get(area, 1)
    # 0 альтернатив → 100 (полная неудовлетворённая потребность),
    # каждая зарегистрированная альтернатива снижает балл
    score = _clamp(100.0 - min(n, 5) * 18.0)
    formula = (f"100 − 18 × {n} (зарегистрированных альтернатив РФ "
               f"по профилю «{area}»: {'нет — максимум потребности' if n == 0 else 'есть'})")
    return score, formula


def market_rf_score(base_revenue_rub: float | None, launch_year: int | None,
                    current_year: int = 2026) -> tuple[float, str]:
    """Log-шкала выручки: <10 млн ₽ ≈ 0; 500+ млн ₽ ≈ 100; поправка на запуск."""
    if not base_revenue_rub or base_revenue_rub <= 0:
        return 0.0, "выручка не определена — компонент 0"
    import math
    lo, hi = 10e6, 500e6
    raw = math.log10(base_revenue_rub / lo) / math.log10(hi / lo)
    score = _clamp(raw * 100.0)
    penalty = 0.0
    if launch_year and launch_year > current_year:
        penalty = min(20.0, 8.0 * (launch_year - current_year))
    score = _clamp(score - penalty)
    formula = (f"log-шкала({base_revenue_rub/1e6:.1f} млн ₽) → {score:.0f}"
               + (f" − {penalty:.0f} (запуск {launch_year} г.)" if penalty else ""))
    return score, formula


def ip_feasibility_score(molecule: dict, patents: Iterable[dict] | None = None
                         ) -> tuple[float, str]:
    modality = molecule.get("modality", "small_molecule")
    feas = MODALITY_FEASIBILITY.get(modality, 0.5)
    loe = None
    for p in patents or []:
        if p.get("jurisdiction") in ("RU", "EAPO") and p.get("expiry_date"):
            loe = max(loe or 0, int(p["expiry_date"][:4]))
    base = 60.0 * feas                        # выполнимость трансфера
    if loe:
        # чем раньше LOE, тем свободнее рынок: +40 за LOE <= 2030
        base += 40.0 * _clamp((2035 - loe) / 10.0, 0.0, 1.0)
    else:
        base += 15.0                          # данных о LOE нет — нейтрально
    score = _clamp(base)
    formula = (f"выполнимость {modality} = {feas:.1f} → {base:.0f}"
               + (f" (LOE РФ/ЕАПВ {loe})" if loe else " (LOE не найден)"))
    return score, formula


def molecular_validation_score(molecule: dict, snapshot: dict,
                               oncocore_validation: dict | None = None) -> tuple[float, str]:
    """Подтверждение мишени в oncocore: 3D-структура, prevalence, резистентность."""
    val = oncocore_validation or {}
    score = 30.0
    if val.get("has_structure"):
        score += 30.0
    if val.get("prevalence_known"):
        score += 25.0
    if val.get("resistance_resolvable", True):
        score += 15.0
    else:
        score -= 30.0
    gene = molecule.get("target_gene", "").split(";")[0]
    score = _clamp(score)
    formula = f"мишень {gene}: oncocore-валидация → {score:.0f}"
    return score, formula


# ---------------------------------------------------------------------------
def score_candidate(molecule: dict, events: list[dict], *,
                    base_revenue_rub: float | None = None,
                    launch_year: int | None = None,
                    patents: list[dict] | None = None,
                    ru_alternatives: list[dict] | None = None,
                    oncocore_validation: dict | None = None,
                    prev_score: float | None = None,
                    current_year: int = 2026) -> dict:
    """Полный детерминированный подсчёт по 5 компонентам [AUDIT-6]."""
    comps: dict[str, float] = {}
    formulas: dict[str, str] = {}

    comps["clinical"], formulas["clinical"] = clinical_score(molecule, events)
    comps["unmet_need_ru"], formulas["unmet_need_ru"] = unmet_need_ru_score(
        molecule, ru_alternatives or [])
    comps["market_rf"], formulas["market_rf"] = market_rf_score(
        base_revenue_rub, launch_year, current_year)
    comps["ip_feasibility"], formulas["ip_feasibility"] = ip_feasibility_score(
        molecule, patents or [])
    comps["molecular_validation"], formulas["molecular_validation"] = \
        molecular_validation_score(molecule, {}, oncocore_validation)

    total = sum(comps[k] / 100.0 * WEIGHTS[k] for k in WEIGHTS)

    # [AUDIT-5] негативный сигнал — жёсткий потолок на ИТОГ (кейс: 72 → 24):
    # Terminated/провал первичной точки/отказ регулятора → total <= 24
    # («Снизить приоритет»); Suspended/Clinical Hold → total <= 44.
    negative_reason = ""
    for e in events:
        if not e.get("is_negative") or e.get("is_duplicate"):
            continue
        et = (e.get("event_type") or "").lower()
        summ = e.get("summary_ru") or ""
        if "terminat" in et or "не достигнута" in summ:
            if total > 24.0:
                total = 24.0
            negative_reason = ("КИ остановлено/первичная точка не достигнута "
                               "— жёсткий потолок приоритета 24")
        elif "suspend" in et or "приостанов" in et or "hold" in et:
            if total > 44.0:
                total = 44.0
            negative_reason = ("КИ приостановлено/Clinical Hold — "
                               "жёсткий потолок приоритета 44")
    total = round(_clamp(total), 1)

    breakdown = {k: {"score": round(comps[k], 1), "weight": WEIGHTS[k],
                     "weighted": round(comps[k] / 100.0 * WEIGHTS[k], 1),
                     "formula_ru": formulas[k]} for k in WEIGHTS}

    reasons: list[str] = []
    if negative_reason:
        reasons.append(negative_reason)
    delta = None
    if prev_score is not None:
        delta = round(total - prev_score, 1)
        if delta > 0:
            reasons.append(f"Приоритет вырос на {delta} против прошлого среза "
                           f"(позитивные события периода)")
        elif delta < 0:
            reasons.append(f"Приоритет снизился на {abs(delta)} против прошлого среза")

    for e in events:
        if e.get("is_negative") and not e.get("is_duplicate"):
            reasons.append(f"Негативный сигнал: {e.get('title_ru')} "
                           f"({e.get('registry')} {e.get('registry_id')})")
    if molecule.get("current_max_phase") in ("Phase II/III", "Phase III", "Approved"):
        reasons.append(f"Фазовая зрелость выросла: {molecule.get('current_max_phase')}")

    return {
        "molecule_id": molecule.get("molecule_id"),
        "total_score": total,
        "priority_tier": _tier(total),
        "recommended_action": None,  # заполняется rf_market_model.evaluate_product_hypothesis
        "score_breakdown": breakdown,
        "delta_vs_prev_snapshot": delta,
        "priority_change_reasons": reasons,
    }


# ---------------------------------------------------------------------------
def assess_comparability(candidate_trials: list[dict],
                         ru_soc_trials: list[dict]) -> dict:
    """Сопоставимость доказательств [Фаза 3]: популяция/дизайн/точка/наблюдение.

    Вердикт: «Высокая сопоставимость» | «Ограниченная (косвенное сравнение)» |
    «Несопоставимы» + конкретный список расхождений.
    """
    mismatches: list[str] = []
    cand = next((t for t in candidate_trials if t.get("cohort_criteria")), None)
    soc = next((t for t in ru_soc_trials if t.get("cohort_criteria")), None)
    if cand is None or soc is None:
        return {"verdict": "Несопоставимы",
                "mismatches": ["недостаточно данных для сравнения"],
                "candidate_trial": (cand or {}).get("registry_id"),
                "soc_trial": (soc or {}).get("registry_id")}

    cc, sc = cand["cohort_criteria"], soc["cohort_criteria"]

    if bool(cc.get("randomized")) != bool(sc.get("randomized")):
        mismatches.append(
            f"дизайн: КИ кандидата {'рандомизированное' if cc.get('randomized') else 'однорукавное'}, "
            f"SoC РФ — {'рандомизированное' if sc.get('randomized') else 'однорукавное'}; "
            "однорукавное против рандомизированного — только косвенное сравнение")

    def primary_name(t: dict) -> str:
        for e in t.get("endpoints", []) or []:
            if e.get("role") == "primary":
                return (e.get("name") or "").upper()
        return ""

    cp, sp = primary_name(cand), primary_name(soc)
    hard_endpoints = ("OS", "PFS")
    if cp and sp and (cp in hard_endpoints) != (sp in hard_endpoints):
        mismatches.append(
            f"первичная точка: кандидат — {cp or '—'}, SoC — {sp or '—'}; "
            "ORR-точка против OS/PFS не даёт прямого сравнения эффективности")

    fu_c = cc.get("median_followup_months")
    fu_s = sc.get("median_followup_months")
    if fu_c and fu_s and abs(fu_c - fu_s) >= 6:
        mismatches.append(
            f"медиана наблюдения: {fu_c} мес (кандидат) против {fu_s} мес (SoC) — "
            "разница >= 6 мес смещает оценку выживаемости")

    verdict = ("Высокая сопоставимость" if not mismatches
               else "Ограниченная (косвенное сравнение)" if len(mismatches) <= 2
               else "Несопоставимы")
    return {
        "verdict": verdict,
        "mismatches": mismatches,
        "candidate_trial": cand.get("registry_id"),
        "soc_trial": soc.get("registry_id"),
    }

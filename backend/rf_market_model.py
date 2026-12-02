"""Помесячная модель спроса и выручки в РФ [Фаза 3] — сердце шага 3 защиты.

Расширяет учебный пример кейса: 1000 пациентов → 60% доступ → 20% доля →
120 пациентов → 6 мес × 1 уп/мес → 720 уп × 40 000 ₽ = 28 800 000 ₽.

Детерминизм [AUDIT-6]: вся цепочка — прозрачные формулы, ноль случайностей.
Все допущения несут метаданные (source, is_assumption) [AUDIT-2].

Режимы потока:
* ``steady_state`` — установившийся год: в каждом месяце уже есть «хвост»
  продолжающих пациентов; контрольный пример кейса считается здесь.
* ``launch_year`` — год запуска с нуля + ramp_up_months (поле заполняется
  по мере набора пациентов).

Сценарии:
* low : цена −20%, доля назначений ×0.65, запуск +1 год
* base: как задано
* high: цена +10%, доля назначений ×1.35
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from typing import Any


@dataclass
class MarketAssumptions:
    # --- когорта ----------------------------------------------------------
    eligible_patients_year: int | None = None      # прямое значение (если задано)
    rf_incidence_year: int | None = None           # воронка: заболеваемость РФ/год
    metastatic_or_target_stage_pct: float | None = None  # доля стадии (0..100)
    line_pct: float | None = None                  # доля линии (0..100)
    biomarker_prevalence_pct: float | None = None  # доля биомаркера (0..100)
    # --- воронка ----------------------------------------------------------
    access_rate: float = 0.60                      # доля с доступом к терапии
    prescription_share: float = 0.20               # доля назначений препарата
    treatment_duration_months: float = 6.0         # длительность курса
    packs_per_month: float = 1.0                   # упаковок на пациента/мес
    net_price_rub: float = 40_000.0                # чистая цена упаковки, ₽
    launch_year: int = 2028                        # год выхода в РФ
    ramp_up_months: int = 3                        # выход на целевую долю
    monthly_dropout_rate: float = 0.0              # выбывание 0..0.3
    company_investment_rub_mln: float = 0.0        # инвестиции, млн ₽
    mode: str = "steady_state"                     # steady_state | launch_year
    # --- метаданные [AUDIT-2] ---------------------------------------------
    meta: dict[str, dict] = field(default_factory=dict)

    def derived_eligible(self) -> float | None:
        """Когорта по воронке: заболеваемость × стадия × линия × биомаркер."""
        a = self
        if a.eligible_patients_year:
            return float(a.eligible_patients_year)
        if None in (a.rf_incidence_year, a.metastatic_or_target_stage_pct,
                    a.line_pct, a.biomarker_prevalence_pct):
            return None
        return (a.rf_incidence_year
                * a.metastatic_or_target_stage_pct / 100.0
                * a.line_pct / 100.0
                * a.biomarker_prevalence_pct / 100.0)

    def annual_treated(self) -> float:
        eligible = self.derived_eligible()
        if eligible is None:
            return 0.0
        return eligible * self.access_rate * self.prescription_share

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
def monthly_model(a: MarketAssumptions) -> dict:
    """Помесячный расчёт (12 месяцев) — детерминированный, прозрачный.

    Возвращает {new_patients[12], continuing[12], active[12], packs[12],
    revenue_rub[12], totals, annual_treated, eligible}.
    """
    annual = a.annual_treated()
    eligible = a.derived_eligible()
    new_per_month = annual / 12.0 if annual else 0.0
    D = float(a.treatment_duration_months)
    ppm = a.packs_per_month
    price = a.net_price_rub
    dropout = max(0.0, min(0.3, a.monthly_dropout_rate))

    new: list[float] = []
    for m in range(1, 13):
        share = 1.0
        if a.mode == "launch_year" and a.ramp_up_months > 0 and m <= a.ramp_up_months:
            share = m / a.ramp_up_months
        new.append(new_per_month * share)

    continuing: list[float] = []
    active: list[float] = []
    packs: list[float] = []
    revenue: list[float] = []

    if a.mode == "steady_state":
        # установившийся год: до начала года терапию уже получают (хвост есть
        # в каждом месяце). Пациент остаётся на терапии D месяцев, поэтому
        # continuing[m] = сумма новых пациентов предыдущих (D-1) месяцев
        # (в установившемся режиме они равны new_per_month) с учётом dropout.
        tail_per_month = sum(new_per_month * (1.0 - dropout) ** k
                             for k in range(1, int(D) if D >= 1 else 0))
        for m in range(1, 13):
            continuing.append(tail_per_month)
            act = new[m - 1] + tail_per_month
            active.append(act)
            packs.append(act * ppm)
            revenue.append(act * ppm * price)
    else:
        # год запуска: месяц 1 начинается с нуля
        history: list[float] = []
        for m in range(1, 13):
            tail = sum(h * (1.0 - dropout) ** (i + 1)
                       for i, h in enumerate(reversed(history[-int(D) - 1:])))
            continuing.append(tail)
            act = new[m - 1] + tail
            active.append(act)
            packs.append(act * ppm)
            revenue.append(act * ppm * price)
            history.append(new[m - 1])

    totals = {
        "new_patients_year": round(sum(new), 1),
        "packs_year": round(sum(packs), 1),
        "revenue_rub_year": round(sum(revenue), 0),
        "active_peak": round(max(active), 1) if active else 0.0,
    }
    return {
        "mode": a.mode,
        "eligible": round(eligible, 1) if eligible is not None else None,
        "annual_treated": round(annual, 1),
        "new_patients": [round(v, 2) for v in new],
        "continuing_patients": [round(v, 2) for v in continuing],
        "active_patients": [round(v, 2) for v in active],
        "packs": [round(v, 1) for v in packs],
        "revenue_rub": [round(v, 0) for v in revenue],
        "totals": totals,
        "assumptions": a.to_dict(),
    }


def _scenario(a: MarketAssumptions, name: str, *, price_mult: float,
              share_mult: float, launch_shift: int) -> dict:
    b = replace(a,
                net_price_rub=round(a.net_price_rub * price_mult),
                prescription_share=round(min(1.0, a.prescription_share * share_mult), 4),
                launch_year=a.launch_year + launch_shift)
    res = monthly_model(b)
    res["scenario"] = name
    res["assumptions"] = b.to_dict()
    return res


def three_scenarios(a: MarketAssumptions) -> dict[str, dict]:
    """low / base / high по правилам кейса (строго low < base < high)."""
    low = _scenario(a, "low", price_mult=0.80, share_mult=0.65, launch_shift=1)
    base = monthly_model(a)
    base["scenario"] = "base"
    high = _scenario(a, "high", price_mult=1.10, share_mult=1.35, launch_shift=0)
    return {"low": low, "base": base, "high": high}


# ---------------------------------------------------------------------------
def evaluate_product_hypothesis(*, market_result: dict, ip_status: dict | None,
                                modality: str, clinical_score: float,
                                has_negative_signal: bool,
                                launch_year: int | None,
                                prev_recommendation: str | None = None,
                                prev_revenue: float | None = None,
                                company_investment_rub_mln: float = 0.0) -> dict:
    """Детерминированная продуктовая гипотеза + объяснение изменения [Шаг 3 защиты].

    Правила (прозрачные пороги):
    * has_negative_signal → deprioritize (с негативным мультипликатором скоринга);
    * revenue_base >= 300 млн ₽ и clinical >= 55 и not negative:
        own_rd для small_molecule, иначе licensing (био/CAR-T);
    * 150..300 млн ₽: licensing для био/ADC/CAR-T, manufacturing/own_rd для
        малой молекулы (субстанция + ГЛФ), если выполнимость >= 0.7;
    * < 150 млн ₽: watch (наблюдать);
    * investment > 0: если окупаемость > 5 лет → понижение до watch.
    """
    base = market_result.get("totals", {}).get("revenue_rub_year", 0.0)
    rev_mln = base / 1e6
    feas = {"small_molecule": 1.0, "rna_gene": 0.85, "radioligand": 0.7,
            "biologic_mab": 0.6, "adc": 0.5, "cell_therapy": 0.3}.get(modality, 0.5)

    loe = (ip_status or {}).get("loe_year_rf")
    action = "watch"
    rationale_parts: list[str] = []
    risk = ""

    if has_negative_signal:
        action = "deprioritize"
        rationale_parts.append("Негативный сигнал (остановка/провал первичной "
                               "точки) — мультипликатор скоринга ×0,25–0,6")
        risk = "Риск сохраняется: программа свернута разработчиком-лидером"
    elif rev_mln >= 300 and clinical_score >= 55:
        action = "own_rd" if modality == "small_molecule" else "licensing"
        rationale_parts.append(
            f"Выручка базы {rev_mln:.0f} млн ₽/год и клинический балл "
            f"{clinical_score:.0f} поддерживают "
            + ("собственную разработку (малая молекула)" if action == "own_rd"
               else "лицензирование прав РФ/ЕАЭС (биологический продукт)"))
        risk = ("Ключевой риск: LOE и приход дженериков" if action == "own_rd"
                else "Ключевой риск: переговорная позиция правообладателя и "
                     "валютные условия роялти")
    elif rev_mln >= 150:
        if modality in ("biologic_mab", "adc", "cell_therapy"):
            action = "licensing"
            rationale_parts.append(
                f"Выручка базы {rev_mln:.0f} млн ₽/год; для {modality} трансфер "
                "технологии тяжёлый — лицензирование предпочтительнее")
            risk = "Риск: зависимость от производителя, логистика/GMP"
        elif feas >= 0.7:
            action = "manufacturing"
            rationale_parts.append(
                f"Выручка базы {rev_mln:.0f} млн ₽/год; малая молекула — "
                "производство субстанции/ГЛФ выполнимо")
            risk = "Риск: капзатраты на площадку и загрузка мощностей"
        else:
            action = "licensing"
            rationale_parts.append(
                f"Выручка базы {rev_mln:.0f} млн ₽/год; выполнимость трансфера "
                f"{feas:.1f} — лицензирование")
            risk = "Риск: роялти и объёмы поставок"
    else:
        action = "watch"
        rationale_parts.append(
            f"Выручка базы {rev_mln:.0f} млн ₽/год ниже порога 150 млн — наблюдать")

    if company_investment_rub_mln > 0 and action in ("own_rd", "manufacturing"):
        yearly = rev_mln
        if yearly > 0 and company_investment_rub_mln / yearly > 5.0:
            rationale_parts.append(
                f"Окупаемость инвестиций > 5 лет ({company_investment_rub_mln:.0f} млн ₽ "
                f"инвестиций против {yearly:.0f} млн ₽/год) — понижение до «наблюдать»")
            action = "watch"

    trigger = (f"Пересмотр при: {loe and 'истечении LOE в ' + str(loe) + ' г.; '}"
               f"появлении новых данных III фазы; изменении цены/доли/доступа в РФ")

    if not rationale_parts:
        rationale_parts.append(f"Выручка базы {rev_mln:.0f} млн ₽/год")
    change_note = ""
    if prev_recommendation is not None:
        if prev_recommendation != action:
            change_note = (f"Рекомендация изменилась: {prev_recommendation} → {action}. ")
        if prev_revenue is not None:
            delta_rev = base - prev_revenue
            change_note += (f"Выручка базы: {prev_revenue/1e6:.0f} → {rev_mln:.0f} млн ₽ "
                            f"({delta_rev/1e6:+.0f} млн ₽). ")
        change_note += rationale_parts[0] if rationale_parts else ""
    else:
        # первый пересчёт (нет предыдущего) — даём описание текущего результата
        change_note = (f"Текущий расчёт: выручка базы {rev_mln:.0f} млн ₽/год, "
                       f"рекомендация «{action}». " + rationale_parts[0])

    plan = {
        "own_rd": ("Создать программу: собственная субстанция/ГЛФ, доклиника → "
                   "КИ I, права на молекулу и технологию"),
        "licensing": ("Переговоры с правообладателем: права на территорию РФ/ЕАЭС, "
                      "роялти/аванс, обязательства по поставкам, передача техдосье"),
        "manufacturing": ("Трансфер: API/субстанция или ГЛФ, GMP-площадка, "
                          "регистрация по собственному досье"),
        "watch": ("Наблюдать: мониторинг событий реестров US/JP/CN, пересмотр "
                  "при новых данных или смене цены"),
        "deprioritize": ("Снизить приоритет: зафиксировать негатив в выпуске, "
                         "пересмотр только при возобновлении программы"),
    }[action]

    return {
        "recommended_action": action,
        "recommended_action_ru": {
            "own_rd": "Собственная разработка", "licensing": "Лицензирование",
            "manufacturing": "Производство", "watch": "Наблюдать",
            "deprioritize": "Снизить приоритет"}[action],
        "main_rationale": "; ".join(rationale_parts),
        "main_risk": risk,
        "reassessment_trigger": trigger,
        "action_specific_plan": plan,
        "decision_change_explanation": change_note,
        "revenue_base_rub": round(base),
    }


# ---------------------------------------------------------------------------
def textbook_check() -> dict:
    """Контрольный пример кейса: 1000 → 60% → 20% → 6 мес × 1 уп → 40 000 ₽
    в режиме steady_state: ровно 120 пациентов / 720 упаковок / 28 800 000 ₽."""
    a = MarketAssumptions(
        eligible_patients_year=1000, access_rate=0.60, prescription_share=0.20,
        treatment_duration_months=6.0, packs_per_month=1.0, net_price_rub=40_000.0,
        mode="steady_state", ramp_up_months=0)
    res = monthly_model(a)
    totals = res["totals"]
    ok = (totals["new_patients_year"] == 120.0
          and totals["packs_year"] == 720.0
          and totals["revenue_rub_year"] == 28_800_000.0)
    return {"ok": ok, "totals": totals}


if __name__ == "__main__":
    import json
    print(json.dumps(textbook_check(), ensure_ascii=False))

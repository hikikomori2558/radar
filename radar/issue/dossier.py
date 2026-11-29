"""S10 Dossier Generator (МП §S10, КС слайды 6, 12): досье JSON/MD.

Пять разделов по кейсу: Когорта → Препарат и схема → Клинические доказательства →
Годовая потребность РФ → Продуктовая гипотеза. Блоки: пробелы, противоречия,
недоступные источники, допущения. Для КАЖДОЙ связи — source_ids и три даты.
Проза шаблонная; КАЖДОЕ число проходит number-grounding (П7).
Дисклеймер: аналитический инструмент бизнес-разведки, не клиническая рекомендация.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from contracts.calc import DemandResult
from contracts.dossier import ComputedFactsBlock, Dossier
from contracts.enums import RecommendationAction

from radar.issue.grounding import assert_grounded
from radar.provenance.atomic import atomic_write_text

ACTION_LABELS: dict[RecommendationAction, str] = {
    RecommendationAction.DEVELOP: "разработка",
    RecommendationAction.LICENSE: "лицензирование",
    RecommendationAction.MANUFACTURE: "производство",
    RecommendationAction.WATCH: "наблюдение",
    RecommendationAction.DEPRIORITIZE: "снизить приоритет",
}

DISCLAIMER = "Аналитический инструмент бизнес-разведки; не является клинической рекомендацией."


def _grounding_facts(dossier: Dossier, demand: DemandResult) -> list[str]:
    """Whitelist чисел полного MD: расчёт + решение (facts) + когорта + конкуренты."""
    decision = dossier.decision
    facts = dossier.decision.facts
    numbers: list[str] = [
        str(demand.treated),
        str(int(demand.packs)),
        str(int(demand.revenue)),
        str(demand.eligible),
        demand.net_price_per_pack.to_integral_value().to_eng_string(),
        *(str(year) for year in (demand.launch_year, demand.horizon_start, demand.horizon_end)),
        dossier.as_of,
        dossier.molecule,
        "1",
        "2",
        "3",
        "4",
        "5",  # нумерация разделов
        # решение (F5.15): три выручки, пороги, год, конкуренты, break-even
        str(int(facts.revenue_pessimistic)),
        str(int(facts.revenue_base)),
        str(int(facts.revenue_optimistic)),
        *(str(int(v)) for v in facts.thresholds.values()),
        *(str(int(facts.break_even_price)) if facts.break_even_price else []),
        *(str(facts.break_even_share) if facts.break_even_share else []),
        *(str(facts.break_even_launch_year) if facts.break_even_launch_year else []),
        *(str(facts.competitor_count) if facts.competitor_count is not None else []),
        *(str(facts.launch_year) if facts.launch_year else []),
        # строки-числа из текстов основания/пересмотра/риска (F5.15 — числа разрешены)
        *[
            token
            for token in (
                decision.primary_basis + " " + decision.primary_risk + " " + decision.revisit_condition
            ).split()
            if any(ch.isdigit() for ch in token)
        ],
        # когорта: known значения полей (числа в строках-статусах отсутствуют, но ECOG может быть числом)
        *(str(v) for v in (dossier.cohort.ecog.value or set()) if dossier.cohort.ecog.status is not None),
        # численности листьев алгебры (F6.5), если рендерится
    ]
    # COMPUTED-факты (W7-2): блок рендерит те же строки, что кладёт в whitelist —
    # ключ/значение/единица/метод/имя и версия плагина (в них бывают цифры)
    for block in dossier.computed_facts:
        for fact in block.facts:
            numbers.extend((fact["key"], fact["value"], fact["unit"], fact["method"]))
            numbers.extend((block.plugin_name, block.plugin_version, fact["tool_version"]))
    return numbers


def _computed_lines(blocks: list[ComputedFactsBlock]) -> list[str]:
    """Строки блока COMPUTED — те же выражения кладутся в whitelist grounding'а (П7).

    Блоки смешивать нельзя: у факта может быть несколько плагинов — каждый со
    своим блоком; отсутствие фактов — явная причина, не тишина (МП §8).
    """
    if not blocks:
        return ["COMPUTED-факты недоступны: enricher-плагины не дали данных для этой программы."]
    lines: list[str] = []
    for block in blocks:
        lines.append(f"### Плагин {block.plugin_name} {block.plugin_version}")
        lines.extend(
            f"- {fact['key']}: {fact['value']}"
            + (f" {fact['unit']}" if fact["unit"] else "")
            + f" — {fact['method']} [{block.plugin_name} {fact['tool_version']}]"
            for fact in block.facts
        )
    return lines


def render_markdown(dossier: Dossier, demand: DemandResult) -> str:
    """Шаблонная проза из СТРУКТУРНЫХ фактов; числа — только из фактов (grounding)."""
    ds = dossier.cohort.disease_state
    ds_text = ds.value if ds.status and ds.value else "данных нет"
    # факты = все числа, которые ШАБЛОН выпускает в текст (П7: числа текста ⊆ факты).
    # W4-3: grounding ПОЛНОГО MD — числа РЕШЕНИЯ (три выручки, пороги, год, конкуренты,
    # break_even) и когорты входят в whitelist автоматически из структурных фактов.
    facts = _grounding_facts(dossier, demand)
    lines: list[str] = [
        f"# Досье: {dossier.molecule} (срез {dossier.as_of})",
        "",
        f"> {DISCLAIMER}",
        "",
        "## 1. Когорта пациентов",
        f"Состояние болезни: {ds_text}. Биомаркеры и анамнез — см. JSON (поля Field со статусами).",
        "Разметка когорты — правила и авторская разметка команды, НЕ клиническая валидация (ADR про rule-only когорт).",
        "",
        "## 2. Препарат и схема",
        "Как применяют в этой когорте и с какой альтернативой сравнивают — раздел regimen JSON.",
        "",
        "## 3. Клинические доказательства",
        f"Сопоставимость: {dossier.evidence.comparable}.",
        *(f"- {r}" for r in dossier.evidence.comparability_reasons),
        "",
        "## 4. Годовая потребность РФ",
        "",
        *(
            [
                "Не определено: нет численности когорты (источник отсутствует) — расчёт невозможен.",
                "Пороги выручки и когорты НЕ оценивались.",
            ]
            if demand.not_defined
            else [
                f"- Подходящих пациентов: {demand.eligible}.",
                f"- Получат препарат: {demand.treated}.",
                f"- Упаковок за год (когортное представление): {int(demand.packs):,}.".replace(",", " "),
                f"- Достижимая выручка компании: {int(demand.revenue):,} ₽ (сценарий {demand.scenario.value}).".replace(
                    ",", " "
                ),
            ]
        ),
        "",
        "## 5. Продуктовая гипотеза",
        f"Действие: {ACTION_LABELS[dossier.decision.action]}.",
        f"Основание: {dossier.decision.primary_basis}.",
        f"Риск: {dossier.decision.primary_risk}.",
        f"Условие пересмотра: {dossier.decision.revisit_condition}.",
        "",
        "## Возможности компании / технологическая осуществимость (COMPUTED)",
        "> COMPUTED-факты поставлены внешним модулем (плагином), это НЕ клиническое доказательство",
        "> и НЕ расчёт радара; на решение рекомендации они не влияют.",
        *_computed_lines(dossier.computed_facts),
        "",
        "## Пробелы и противоречия",
        *(f"- пробел: {g.what} (влияет на: {g.affects})" for g in dossier.gaps),
        *(f"- противоречие: {c.field}: {', '.join(c.values)}" for c in dossier.contradictions),
        *(f"- недоступно: {s.source_id} ({s.status})" for s in dossier.unavailable),
        "",
        f"Допущения расчёта: {', '.join(dossier.assumption_keys)}.",
        "Три даты каждой связи — в JSON (event_date / publication_date / ingest_date).",
    ]
    text = "\n".join(lines)
    assert_grounded(text, facts)  # МП П7: числа текста ⊆ факты; иначе отклонить
    return text


def write_dossier(
    dossier: Dossier,
    demand: DemandResult,
    out_dir: str,
    assumptions_path: str | None = None,
) -> dict[str, str]:
    """JSON (машинный) + MD (чтение) + XLSX (модель, если заданы допущения). Атомарная запись."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / f"dossier-{dossier.dossier_id}.json"
    md_path = out / f"dossier-{dossier.dossier_id}.md"
    atomic_write_text(json_path, dossier.model_dump_json(indent=2))
    atomic_write_text(md_path, render_markdown(dossier, demand))
    files = {"json": str(json_path), "md": str(md_path)}
    if assumptions_path:
        from radar.calc.inputs import scenario_values
        from radar.calc.xlsx_export import build_model_xlsx

        xlsx_path = out / f"dossier-{dossier.dossier_id}.xlsx"
        build_model_xlsx(scenario_values(assumptions_path, demand.scenario), xlsx_path)
        files["xlsx"] = str(xlsx_path)
    return files


def materialize_dossiers(
    dossiers: dict[str, Any],
    calc_demands: dict[str, Any],
    out_dir: str,
    assumptions_path: str | None = None,
) -> dict[str, dict[str, str]]:
    """json/md/xlsx из артефактов прогона — КАЖДЫЙ прогон (кэш-hit не выполняет шаг).

    Шаги чистые (артефакт = только структура), файлы — производные артефактов:
    пайплайн материализует их детерминированно из того же содержимого.
    """
    files: dict[str, dict[str, str]] = {}
    for pk in sorted(dossiers):
        doc = Dossier.model_validate(dossiers[pk])
        demand = DemandResult.model_validate(calc_demands[pk]["scenarios"]["base"])
        files[pk] = write_dossier(doc, demand, out_dir, assumptions_path)
    return files

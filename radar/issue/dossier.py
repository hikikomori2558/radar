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
from contracts.dossier import ComputedFactsBlock, Dossier, MechanismBlock
from contracts.enums import RecommendationAction

from radar.format import format_money, format_share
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
        # решение (F5.15): три выручки, пороги, год, конкуренты, break-even.
        # W0-c: факты форматируются ТЕМИ ЖЕ функциями, что и текст решателя
        # (П7: «28 800 000» в тексте ↔ format_money в фактах)
        format_money(facts.revenue_pessimistic),
        format_money(facts.revenue_base),
        format_money(facts.revenue_optimistic),
        *(format_money(v) for v in facts.thresholds.values()),
        # НЕТ `*(str if cond else [])`: звёздочка по СТРОКЕ даёт ПОСИМВОЛЬНЫЙ
        # разбив («13 889» → '1','3',' ','8'…) — только списки!
        *([format_money(facts.break_even_price)] if facts.break_even_price else []),
        *([format_share(facts.break_even_share)] if facts.break_even_share else []),
        *([str(facts.break_even_launch_year)] if facts.break_even_launch_year else []),
        *([str(facts.competitor_count)] if facts.competitor_count is not None else []),
        *([str(facts.launch_year)] if facts.launch_year else []),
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
        # regimen (W0-c): схема — тоже источник чисел текста (дозы «200 мг»)
        *[
            token
            for token in f"{dossier.regimen.administration} {' '.join(dossier.regimen.comparator_regimens)}".split()
            if any(ch.isdigit() for ch in token)
        ],
        # trial_keys рендерятся в разделе 3 — их хэш-цифры тоже «текст» (П7)
        *list(dossier.evidence.trial_keys),
        # численности листьев алгебры (F6.5), если рендерится
    ]
    # COMPUTED-факты (W7-2): блок рендерит те же строки, что кладёт в whitelist —
    # ключ/значение/единица/метод/имя и версия плагина (в них бывают цифры)
    for block in dossier.computed_facts:
        for fact in block.facts:
            numbers.extend((fact["key"], fact["value"], fact["unit"], fact["method"]))
            numbers.extend((block.plugin_name, block.plugin_version, fact["tool_version"]))
    # W2: механизм (GUIDELINE/KB) — строки/числа блока рендерятся в MD, значит в whitelist
    mechanism = dossier.mechanism
    if mechanism is not None:
        numbers.extend(
            [
                mechanism.cancer_type or "",
                mechanism.icd10 or "",
                mechanism.snapshot_sha256,
                mechanism.snapshot_schema or "",
                *mechanism.genes,
            ]
        )
        for fact in mechanism.alteration_frequency:
            numbers.extend(
                [
                    str(fact.get("gene") or ""),
                    str(fact.get("cancer_type") or ""),
                    str(fact.get("value") or ""),
                    str(fact.get("unit") or ""),
                ]
            )
        for rule in mechanism.rules:
            numbers.extend(
                [
                    rule.rule_id,
                    rule.effect,
                    rule.alteration_class,
                    rule.source_doc,
                    rule.source_version,
                    rule.therapy_class or "",
                    rule.escat_tier or "",
                    rule.kr_ref or "",
                    rule.verified_by or "",
                    *rule.drugs_ru,
                    *rule.gene_set,
                ]
            )
    return numbers


def _cohort_lines(cohort: Any) -> list[str]:
    """Биомаркеры/анамнез когорты — только KNOWN поля; всё unknown — честный пробел."""
    lines: list[str] = []
    biomarkers = {
        key: field_.value
        for key, field_ in (cohort.biomarkers or {}).items()
        if field_.status is not None and field_.value is not None
    }
    if biomarkers:
        lines.append("Биомаркеры: " + "; ".join(f"{key}={value}" for key, value in sorted(biomarkers.items())) + ".")
    prior = cohort.prior_therapy
    if prior.status is not None and prior.value:
        lines.append("Предшествующая терапия: " + ", ".join(str(v) for v in prior.value) + ".")
    if cohort.line_of_therapy.status is not None and cohort.line_of_therapy.value:
        lines.append(f"Линия терапии: {cohort.line_of_therapy.value}.")
    if not lines:
        lines.append("Детали когорты (биомаркеры/анамнез) не распознаны — см. JSON (поля Field со статусами).")
    return lines


def _regimen_lines(regimen: Any) -> list[str]:
    """Схема применения — реальный факт или честный TODO_HUMAN, не стаб."""
    if regimen.administration:
        comparators = ", ".join(regimen.comparator_regimens) if regimen.comparator_regimens else ""
        line = f"Схема: {regimen.administration}."
        if comparators:
            line += f" Сравнение: {comparators}."
        return [line]
    return ["Схема не определена — нужен источник (инструкция/протокол, TODO_HUMAN)."]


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


def _mechanism_lines(block: MechanismBlock | None) -> list[str]:
    """Механизм/практика РФ (GUIDELINE/KB): справка с версией свода и честным статусом."""
    if block is None:
        return ["Механизм не рассчитан — данных нет."]
    if block.status != "ok" or not block.rules:
        reasons = {
            "no_snapshot": "снапшот знаний отсутствует — rule-only деградация",
            "no_targets": "мишени молекулы не заданы в справочнике",
            "unknown_cancer_type": "опухоль когорты не сопоставлена с OncoTree — не угадываем",
            "no_rules": "правил КР по (опухоль, гены) нет",
        }
        return [f"Статус: {block.status} — {reasons.get(block.status, 'нет применимых правил')}."]
    version = block.rules[0].source_version
    unverified = any(rule.verified_by is None for rule in block.rules)
    lines = [
        f"Опухоль (OncoTree): {block.cancer_type}; мишени: {', '.join(block.genes) or '—'}.",
        f"Версия свода: {version}; правила без экспертного ревью: {'да' if unverified else 'нет'}.",
    ]
    if block.alteration_frequency:
        lines.append("Глобальная частота альтераций (не РФ, не подменяет prevalence):")
        for fact in block.alteration_frequency:
            prov = (fact.get("provenance") or [{}])[0]
            lines.append(
                f"- {fact.get('gene')} / {fact.get('cancer_type')}: "
                f"{fact.get('value')} {fact.get('unit') or '%'} "
                f"(source={prov.get('source_id', '—')}, locator={prov.get('record_locator', '—')}, "
                f"date={prov.get('publication_date') or prov.get('ingest_date') or '—'})"
            )
    for rule in block.rules:
        parts = [f"- {rule.rule_id} ({rule.effect}, {rule.alteration_class})"]
        if rule.therapy_class:
            parts.append(f"класс терапии: {rule.therapy_class}")
        if rule.drugs_ru:
            parts.append("препараты: " + ", ".join(rule.drugs_ru))
        if rule.kr_ref:
            parts.append(f"источник: {rule.kr_ref}")
        lines.append("; ".join(parts) + ".")
    lines.append("Факты GUIDELINE/KB: справочный контекст (RUO), на решение радара пока не влияют.")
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
        f"Состояние болезни: {ds_text}.",
        # W0-c (D-04): биомаркеры/анамнез — из полей Field, не стаб «см. JSON»
        *_cohort_lines(dossier.cohort),
        "Разметка когорты — правила и авторская разметка команды, НЕ клиническая валидация (ADR про rule-only когорт).",
        "",
        "## 2. Препарат и схема",
        *_regimen_lines(dossier.regimen),
        "",
        "## 3. Клинические доказательства",
        f"Сопоставимость: {dossier.evidence.comparable}.",
        f"Грейд: {dossier.evidence.grade or 'не определён'} — {dossier.evidence.grade_basis or 'оснований нет'}.",
        *(f"- {r}" for r in dossier.evidence.comparability_reasons),
        *(f"- исследование: {k}" for k in dossier.evidence.trial_keys),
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
        "## Механизм и российская практика (GUIDELINE/KB)",
        "> Справочный контекст клинических рекомендаций/базы знаний (RUO);",
        "> правила без экспертного ревью на решение радара не влияют.",
        *_mechanism_lines(dossier.mechanism),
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

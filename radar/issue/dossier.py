"""S10 Dossier Generator (МП §S10, КС слайды 6, 12): досье JSON/MD.

Пять разделов по кейсу: Когорта → Препарат и схема → Клинические доказательства →
Годовая потребность РФ → Продуктовая гипотеза. Блоки: пробелы, противоречия,
недоступные источники, допущения. Для КАЖДОЙ связи — source_ids и три даты.
Проза шаблонная; КАЖДОЕ число проходит number-grounding (П7).
Дисклеймер: аналитический инструмент бизнес-разведки, не клиническая рекомендация.
"""

from __future__ import annotations

from pathlib import Path

from contracts.calc import DemandResult
from contracts.dossier import Dossier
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


def render_markdown(dossier: Dossier, demand: DemandResult) -> str:
    """Шаблонная проза из СТРУКТУРНЫХ фактов; числа — только из фактов (grounding)."""
    ds = dossier.cohort.disease_state
    ds_text = ds.value if ds.status and ds.value else "данных нет"
    # факты = все числа, которые ШАБЛОН выпускает в текст (П7: числа текста ⊆ факты)
    facts = [
        str(demand.treated),
        str(int(demand.packs)),
        str(int(demand.revenue)),
        str(demand.eligible),
        demand.net_price_per_pack.to_integral_value().to_eng_string(),
        *(str(year) for year in (demand.launch_year, demand.horizon_start, demand.horizon_end)),
        dossier.as_of,  # дата среза
        dossier.molecule,  # код разработки (напр. ZX-1042 → 1042)
        "1",
        "2",
        "3",
        "4",
        "5",  # нумерация разделов шаблона
    ]
    lines: list[str] = [
        f"# Досье: {dossier.molecule} (срез {dossier.as_of})",
        "",
        f"> {DISCLAIMER}",
        "",
        "## 1. Когорта пациентов",
        f"Состояние болезни: {ds_text}. Биомаркеры и анамнез — см. JSON (поля Field со статусами).",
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
        f"- Подходящих пациентов: {demand.eligible}.",
        f"- Получат препарат: {demand.treated}.",
        f"- Упаковок за год (когортное представление): {int(demand.packs):,}.".replace(",", " "),
        f"- Достижимая выручка компании: {int(demand.revenue):,} ₽ (сценарий {demand.scenario.value}).".replace(
            ",", " "
        ),
        "",
        "## 5. Продуктовая гипотеза",
        f"Действие: {ACTION_LABELS[dossier.decision.action]}.",
        f"Основание: {dossier.decision.primary_basis}.",
        f"Риск: {dossier.decision.primary_risk}.",
        f"Условие пересмотра: {dossier.decision.revisit_condition}.",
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


def write_dossier(dossier: Dossier, demand: DemandResult, out_dir: str) -> dict[str, str]:
    """JSON (машинный) + MD (чтение); HTML — Фаза 7. Пути — атомарная запись."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / f"dossier-{dossier.dossier_id}.json"
    md_path = out / f"dossier-{dossier.dossier_id}.md"
    atomic_write_text(json_path, dossier.model_dump_json(indent=2))
    atomic_write_text(md_path, render_markdown(dossier, demand))
    return {"json": str(json_path), "md": str(md_path)}

"""F7.1: описание графа — в ЕДИНСТВЕННОМ месте (radar/orchestrator/graph.py)."""

from __future__ import annotations

from pathlib import Path

RADAR_DIR = Path("radar")


def test_graph_described_once() -> None:
    """Литералы зависимостей шагов встречаются только в graph.py."""
    offenders: list[str] = []
    for path in RADAR_DIR.rglob("*.py"):
        if path.name == "graph.py":
            continue
        text = path.read_text(encoding="utf-8")
        # описание зависимостей шага = литерал с ключом "ingest"/"normalize" и кортежами имён шагов
        if ('"normalize": (' in text or '"ingest": ()' in text) and "orchestrator" not in path.parts:
            offenders.append(str(path))
    assert offenders == [], f"граф описан второй раз в: {offenders}"


def test_dag_module_is_shim_only() -> None:
    """dag.py — совместимая обёртка: ре-экспорт, без собственного описания шагов."""
    text = (RADAR_DIR / "orchestrator" / "dag.py").read_text(encoding="utf-8")
    assert "ingest" not in text.replace("ingest", "ingest", 1) or "StepSpec(" not in text
    assert "StepSpec(" not in text  # никакие шаги не описываются в обёртке


def test_every_step_has_input_classes() -> None:
    """У каждого шага заданы input_classes (F7.2 строит по ним ключ кэша)."""
    from radar.orchestrator.graph import STEPS

    for name, step_spec in STEPS.items():
        assert step_spec.input_classes, f"шаг {name} без input_classes"
    # шаги-источники читают снимки; решатель — конфиг правил и профиль
    assert "snapshots" in STEPS["ingest"].input_classes
    assert "config:decide_rules.yml" in STEPS["decide"].input_classes
    assert "reference" in STEPS["competitors"].input_classes
    assert "lexicon" in STEPS["cohort"].input_classes
    assert "models" in STEPS["resolve"].input_classes  # B4: смена сервисной модели → resolve


def test_enrich_is_not_an_input_of_decide() -> None:
    """W7-1 (МП §8): enrich стоит после resolve и НЕ входит в deps decide — решение не трогает."""
    from radar.orchestrator.graph import STEPS, invalidation_set

    assert STEPS["enrich"].deps == ("resolve",)
    assert "enrich" not in STEPS["decide"].deps
    assert "enrich" in STEPS["dossier"].deps
    assert STEPS["enrich"].input_classes == frozenset({"reference", "knowledge_snapshot", "plugins"})
    # ADR-0012: пересборка снапшота / смена плагинов → только enrichment-ветка (C7)
    assert invalidation_set("knowledge_snapshot") == {"enrich", "dossier"}
    assert invalidation_set("plugins") == {"enrich", "dossier"}
    assert invalidation_set("assumptions") == {"calc", "decide", "issue", "dossier"}

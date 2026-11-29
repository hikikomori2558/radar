"""События выпуска (F2.1–F2.3, F2.5): классификация разделов, типы, содержание."""

from __future__ import annotations

from radar.issue.events import (
    SECTION_PHASE1,
    SECTION_PHASE2,
    SECTION_REG,
    classify_section,
    event_kind_for,
    load_previous_actions,
    record_content,
)


def test_classify_phase1_phase2_combined() -> None:
    """F2.1: I/II фазы по коду; совмещённые 1/2 и 2/3 — в ОБОИХ разделах."""
    assert classify_section("trial", "phase1") == [SECTION_PHASE1]
    assert classify_section("trial", "phase2") == [SECTION_PHASE2]
    assert classify_section("trial", "phase2_3") == [SECTION_PHASE1, SECTION_PHASE2]
    assert classify_section("trial", "phase1_2") == [SECTION_PHASE1, SECTION_PHASE2]
    assert classify_section("reg_event", None) == [SECTION_REG]


def test_event_kinds_slide10() -> None:
    """F2.2: типы по слайду 10 — детерминированно."""
    assert event_kind_for("trial", "phase1", is_new=True, was=None, now=None) == "phase1_new_protocol"
    assert event_kind_for("trial", "phase2", is_new=True, was=None, now=None) == "phase2_start_in_target_group"
    assert (
        event_kind_for("trial", "phase1", is_new=False, was="planned", now="recruiting") == "phase1_recruitment_start"
    )
    # статус-переход фазы 2 (например, в completed) → финальные результаты;
    # промежуточные результаты — отдельная ветка results_appeared в builder
    assert event_kind_for("trial", "phase2", is_new=False, was="active", now="completed") == "phase2_final_results"
    assert event_kind_for("reg_event", None, is_new=True, was=None, now="approval") == "approval"


def test_record_content_three_dates_and_region() -> None:
    """F2.3: содержание — molecule, indication, region, source_ids, три даты."""
    record = {
        "source_id": "fda",
        "fields": {"indication": "mCRPC", "phase": "phase2"},
        "provenance": {
            "record_locator": "BLA-1",
            "event_date": "2026-10-05",
            "publication_date": "2026-10-10",
            "ingest_date": "2026-10-31",
        },
    }
    content = record_content(record, "ZX-1041", "mol-zx1041")
    assert content["molecule"] == {"label": "ZX-1041", "mol_id": "mol-zx1041"}
    assert content["indication"] == "mCRPC"
    assert content["region"] == "US"
    assert content["dates"]["event_date"] == "2026-10-05"
    assert content["source_ids"][0]["record_locator"] == "BLA-1"


def test_previous_actions_from_log(tmp_path) -> None:
    """F2.5: was читается из лога предыдущего прогона; нет файла/пути → пусто."""
    log = tmp_path / "prev.jsonl"
    log.write_text('{"program_key": "p-1", "action": "watch"}\n', encoding="utf-8")
    assert load_previous_actions(str(log)) == {"p-1": "watch"}
    assert load_previous_actions(None) == {}
    assert load_previous_actions(str(tmp_path / "nope.jsonl")) == {}

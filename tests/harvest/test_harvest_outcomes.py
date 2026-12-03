"""Outcomes-манифест: статусы из факта сбора, без дублей и OK-заглушек."""

from __future__ import annotations

from datetime import UTC, date, datetime

from contracts.snapshot import SourceStatus
from harvest.outcome import CollectorOutcome
from scripts.harvest_snapshot import build_manifest

AS_OF = date(2026, 12, 3)


def test_manifest_statuses_follow_outcomes_and_have_no_duplicates() -> None:
    outcomes = {
        "ctgov": CollectorOutcome("ctgov", SourceStatus.UNAVAILABLE, [], "all terms failed"),
        "chictr": CollectorOutcome("chictr", SourceStatus.PARTIAL, [], "waf partial"),
    }
    manifest = build_manifest(
        as_of=AS_OF, created_at=datetime(2026, 12, 3, tzinfo=UTC), backfilled=False, outcomes=outcomes
    )
    by_source = {source.source_id: source for source in manifest.sources}
    assert len(by_source) == len(manifest.sources)  # дублей нет
    assert by_source["ctgov"].status is SourceStatus.UNAVAILABLE
    assert by_source["chictr"].status is SourceStatus.PARTIAL
    assert by_source["jrct"].status is SourceStatus.UNAVAILABLE
    assert "not collected in this pass" in by_source["jrct"].how_obtained


def test_manifest_ok_only_when_collector_reports_ok() -> None:
    outcomes = {"ctgov": CollectorOutcome("ctgov", SourceStatus.OK, [], "collected")}
    manifest = build_manifest(
        as_of=AS_OF, created_at=datetime(2026, 12, 3, tzinfo=UTC), backfilled=True, outcomes=outcomes
    )
    ctgov = next(source for source in manifest.sources if source.source_id == "ctgov")
    assert ctgov.status is SourceStatus.OK and manifest.backfilled is True

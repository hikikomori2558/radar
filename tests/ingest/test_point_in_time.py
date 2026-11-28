"""Point-in-time (FIX F8.4, ADR-0010): три даты и исторические выгрузки.

Правило видимости: event ≤ as_of И publication ≤ as_of И (ingest ≤ as_of ИЛИ backfilled).
"""

from __future__ import annotations

from datetime import date

from contracts.snapshot import SourceRecord
from radar.ingest.loader import filter_as_of

AS_OF = date(2026, 9, 30)


def _rec(
    rid: str,
    *,
    event: date | None = AS_OF,
    publication: date | None = AS_OF,
    ingest: date = AS_OF,
) -> SourceRecord:
    return SourceRecord(
        record_id=rid,
        source_id="ctgov",
        kind="trial",
        payload={"NCTId": rid},
        provenance={
            "source_id": "ctgov",
            "record_locator": rid,
            "event_date": event.isoformat() if event else None,
            "publication_date": publication.isoformat() if publication else None,
            "ingest_date": ingest.isoformat(),
            "raw_sha256": "d" * 64,
            "snapshot_id": "2026-09-30",
        },
    )


def test_a_future_event_excluded() -> None:
    """(a) событие позже среза → запись не видна даже в backfilled-выгрузке.

    Обычный снимок такой записи не содержит по инварианту publication ≤ ingest;
    проверяем именно правило дат события на исторической выгрузке.
    """
    rec = _rec("E1", event=date(2026, 10, 5), publication=date(2026, 10, 5), ingest=date(2026, 11, 20))
    accepted, leaked = filter_as_of([rec], AS_OF, backfilled=True)
    assert accepted == [] and [r.record_id for r in leaked] == ["E1"]


def test_b_future_publication_excluded() -> None:
    """(b) публикация позже среза → запись не видна (backfilled-выгрузка)."""
    rec = _rec("P1", event=date(2026, 9, 1), publication=date(2026, 10, 1), ingest=date(2026, 11, 20))
    accepted, leaked = filter_as_of([rec], AS_OF, backfilled=True)
    assert accepted == [] and [r.record_id for r in leaked] == ["P1"]


def test_c_backfilled_ignores_ingest_but_not_event() -> None:
    """(c) backfilled: ingest > as_of допустим, дата события — по-прежнему ограничена."""
    ok = _rec("B1", ingest=date(2026, 11, 20))
    future_event = _rec(
        "B2", event=date(2026, 10, 5), publication=date(2026, 10, 5), ingest=date(2026, 11, 20)
    )
    accepted, leaked = filter_as_of([ok, future_event], AS_OF, backfilled=True)
    assert [r.record_id for r in accepted] == ["B1"]
    assert [r.record_id for r in leaked] == ["B2"]


def test_d_regular_snapshot_rejects_future_ingest() -> None:
    """(d) C3: обычный снимок с ingest > as_of → запись отброшена."""
    accepted, leaked = filter_as_of([_rec("F1", ingest=date(2026, 10, 5))], AS_OF)
    assert accepted == [] and [r.record_id for r in leaked] == ["F1"]


def test_missing_dates_do_not_block() -> None:
    """Неизвестная дата события/публикации не равна «будущему»."""
    accepted, leaked = filter_as_of([_rec("N1", event=None, publication=None)], AS_OF)
    assert [r.record_id for r in accepted] == ["N1"] and leaked == []

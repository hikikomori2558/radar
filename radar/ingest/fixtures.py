"""Генератор синтетических фикстур (МП §7): снимки A=2026-09-30 и B=2026-10-31.

Детерминирован (никакой случайности, кроме sha256 payload). Названия вымышленные
(ZX-####, NovaParma), synthetic=true. Покрывает ВСЕ 11 случаев §7:

 1. одна молекула: код разработки в США (ZX-1042), другое название в Японии (Zexenol)
 2. одно исследование в двух реестрах: с вторичным ID (T1) и без (T2, по тексту)
 3. совмещённые фазы 1/2 (T3a) и 2/3 (T3b)
 4. terminated с причиной (T4a) и withdrawn (T4b)
 5. результаты после даты среза: P-1 ingest_date 2026-10-05 > A.as_of → фильтр (C3)
 6. два исследования одной программы в когортах mHSPC (T6a) и mCRPC (T6b)
 7. пересекающиеся когорты: BRCA+ внутри mCRPC (T7 eligibility)
 8. недоступный источник: nmpa UNAVAILABLE в манифесте
 9. противоречие реестров: T9a enrollment 120 vs T9b enrollment 150
10. клеточный продукт: ZX-1044 CAR-T (T8)
11. рег-события US/JP/CN: approval (R-1), refusal (R-2), withdrawal (R-3); CN — unavailable

Изменения A→B (для теста diff): новый протокол Ф1 (T10), промежуточные результаты Ф2
(P-2 → results_appeared T2a), статус-переходы (T1a recruiting→active, T3a planned→recruiting,
T2a active→completed, T6b recruiting→terminated), новое одобрение (R-4), исчезнувшая
публикация (P-3 retracted), P-1 принят в B (уже не будущее).
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from contracts.snapshot import SnapshotManifest, SnapshotSource, SourceRecord, SourceStatus

from radar.ingest.loader import write_snapshot
from radar.provenance.chain import canonical_json, sha256_hex

SNAPSHOT_A = "2026-09-30"
SNAPSHOT_B = "2026-10-31"
SPONSOR = "NovaParma"  # вымышленный спонсор
FIXTURES_DIR = "data/fixtures/snapshots"


def _prov(
    source: str, locator: str, snapshot_id: str, event: date, publication: date, ingest: date, /
) -> dict[str, Any]:
    raw = sha256_hex(canonical_json({"source": source, "locator": locator}))
    return {
        "source_id": source,
        "source_url": None,
        "record_locator": locator,
        "event_date": event.isoformat(),
        "publication_date": publication.isoformat(),
        "ingest_date": ingest.isoformat(),
        "raw_sha256": raw,
        "snapshot_id": snapshot_id,
    }


def _trial(
    record_id: str,
    source: str,
    registry_code: str,
    title: str,
    phase: str,
    status: str,
    snapshot_id: str,
    ingest: date,
    event: date,
    publication: date,
    **extra: Any,
) -> SourceRecord:
    id_key = "NCTId" if source == "ctgov" else registry_code.split("-", maxsplit=1)[0] + "Id"
    codes = [code.upper() for code in re.findall(r"\b([A-Z]{2,4}-\d{2,4})\b", title)]
    payload: dict[str, Any] = {
        id_key: registry_code,
        "Title": title,
        "Interventions": [{"type": "DRUG", "name": code} for code in codes],
        "Phase": phase,
        "OverallStatus" if source == "ctgov" else "Status": status,
        "LeadSponsor" if source == "ctgov" else "Sponsor": SPONSOR,
        "Condition": extra.pop("conditions", ["metastatic castration-resistant prostate cancer"]),
        "EligibilityCriteria": extra.pop("eligibility", ""),
    }
    payload.update(extra)
    return SourceRecord(
        record_id=record_id,
        source_id=source,
        kind="trial",
        payload=payload,
        provenance=_prov(source, registry_code, snapshot_id, event, publication, ingest),  # type: ignore[arg-type]
    )


def _reg_event(
    record_id: str,
    source: str,
    event_id: str,
    action: str,
    molecule_code: str,
    indication: str,
    snapshot_id: str,
    action_date: date,
    ingest: date,
    pathway: str | None = None,
) -> SourceRecord:
    payload: dict[str, Any] = {
        "Action": action,
        "MoleculeCode": molecule_code,
        "Indication": indication,
        "ActionDate": action_date.isoformat(),
    }
    if pathway:
        payload["Pathway"] = pathway
    payload[{"fda": "BLANumber", "purple_book": "BLANumber", "pmda": "PMDAId", "nmpa": "NMPAId"}[source]] = event_id
    return SourceRecord(
        record_id=record_id,
        source_id=source,
        kind="reg_event",
        payload=payload,
        provenance=_prov(source, event_id, snapshot_id, action_date, action_date, ingest),  # type: ignore[arg-type]
    )


def _publication(
    record_id: str,
    title: str,
    trial_id: str,
    results_posted: str,
    snapshot_id: str,
    publication: date,
    ingest: date,
    event: date | None = None,
) -> SourceRecord:
    payload = {"Title": title, "TrialId": trial_id, "ResultsPosted": results_posted}
    return SourceRecord(
        record_id=record_id,
        source_id="publications",
        kind="publication",
        payload=payload,
        provenance=_prov("publications", record_id, snapshot_id, event or publication, publication, ingest),  # type: ignore[arg-type]
    )


def _manifest(snapshot_id: str, as_of: date, sources: list[SnapshotSource]) -> SnapshotManifest:
    return SnapshotManifest(
        snapshot_id=snapshot_id,
        as_of_date=as_of,
        created_at=datetime(as_of.year, as_of.month, as_of.day, tzinfo=UTC),
        sources=sources,
        schema_version="2.0",
        synthetic=True,
    )


def _sources(counts: dict[str, int], as_of: date) -> list[SnapshotSource]:
    ok_sources = ["ctgov", "jrct", "jprn", "cde", "chictr", "fda", "purple_book", "pmda", "publications"]
    srcs = [
        SnapshotSource(
            source_id=s,
            coverage_from=as_of.replace(day=1),
            coverage_to=as_of,
            status=SourceStatus.OK,
            record_count=counts.get(s, 0),
            file_sha256="0" * 64,  # пересчитывается write_snapshot
            how_obtained="синтетический фикстурный генератор (synthetic=true), вымышленные данные",
            tool_version="fixtures-1.0",
        )
        for s in ok_sources
    ]
    srcs.append(
        SnapshotSource(
            source_id="nmpa",
            coverage_from=None,
            coverage_to=None,
            status=SourceStatus.UNAVAILABLE,
            record_count=0,
            file_sha256="0" * 64,
            how_obtained="источник недоступен на дату среза (случай 8)",
            tool_version="fixtures-1.0",
        )
    )
    return srcs


def snapshot_a() -> tuple[SnapshotManifest, list[SourceRecord]]:
    sid, as_of, ing = SNAPSHOT_A, date(2026, 9, 30), date(2026, 9, 30)
    recs = [
        # 1+2a: одна молекула ZX-1042 (США) / Zexenol (Япония); T1 — с вторичным ID
        _trial(
            "T1a",
            "ctgov",
            "NCT-ZX1042-01",
            "ZX-1042 in mHSPC",
            "3",
            "recruiting",
            sid,
            ing,
            date(2026, 8, 15),
            date(2026, 9, 1),
            EnrollmentCount=600,
        ),
        _trial(
            "T1b",
            "jrct",
            "jRCT-ZX1042-01",
            "Zexenol in mHSPC (noval trial)",
            "3",
            "recruiting",
            sid,
            ing,
            date(2026, 8, 15),
            date(2026, 9, 2),
            SecondaryId="NCT-ZX1042-01",
        ),
        # 2b: то же исследование в двух реестрах БЕЗ вторичного ID (совпадение текста)
        _trial(
            "T2a",
            "ctgov",
            "NCT-ZX1043-01",
            "ZX-1043 phase 2 mCRPC BRCA",
            "2",
            "active",
            sid,
            ing,
            date(2026, 7, 1),
            date(2026, 7, 20),
        ),
        _trial(
            "T2b",
            "jrct",
            "jRCT-ZX1043-01",
            "ZX-1043 phase 2 mCRPC BRCA",
            "2",
            "active",
            sid,
            ing,
            date(2026, 7, 1),
            date(2026, 7, 21),
        ),
        # 3: совмещённые фазы
        _trial(
            "T3a",
            "ctgov",
            "NCT-ZX1046-01",
            "ZX-1046 phase 1/2",
            "1/2",
            "planned",
            sid,
            ing,
            date(2026, 9, 10),
            date(2026, 9, 12),
        ),
        _trial(
            "T3b",
            "ctgov",
            "NCT-ZX1046-02",
            "ZX-1047 phase 2/3",
            "2/3",
            "recruiting",
            sid,
            ing,
            date(2026, 9, 10),
            date(2026, 9, 12),
        ),
        # 4: terminated с причиной + withdrawn
        _trial(
            "T4a",
            "ctgov",
            "NCT-ZX1040-01",
            "ZX-1040 terminated",
            "2",
            "terminated",
            sid,
            ing,
            date(2026, 5, 1),
            date(2026, 5, 5),
            StatusReason="слабая эффективность",
        ),
        _trial(
            "T4b",
            "ctgov",
            "NCT-ZX1039-01",
            "ZX-1039 withdrawn",
            "1",
            "withdrawn",
            sid,
            ing,
            date(2026, 4, 1),
            date(2026, 4, 5),
        ),
        # 5: утечка будущего — публикация с ingest_date после as_of (в A отбрасывается)
        _publication(
            "P-1",
            "ZX-1043 interim results",
            "NCT-ZX1043-01",
            "2026-10-20",
            sid,
            date(2026, 10, 1),
            date(2026, 10, 5),
            event=date(2026, 10, 1),
        ),
        # 6: две когорты одной программы (mHSPC и mCRPC)
        _trial(
            "T6a",
            "ctgov",
            "NCT-ZX1041-01",
            "ZX-1041 mHSPC combo",
            "3",
            "recruiting",
            sid,
            ing,
            date(2026, 6, 1),
            date(2026, 6, 10),
            conditions=["mHSPC"],
        ),
        _trial(
            "T6b",
            "ctgov",
            "NCT-ZX1041-02",
            "ZX-1041 mCRPC after ARPI",
            "2",
            "recruiting",
            sid,
            ing,
            date(2026, 6, 1),
            date(2026, 6, 10),
            conditions=["mCRPC"],
        ),
        # 7: пересекающиеся когорты — BRCA+ внутри mCRPC
        _trial(
            "T7",
            "ctgov",
            "NCT-ZX1041-03",
            "ZX-1041 mCRPC BRCA+ subgroup",
            "2",
            "recruiting",
            sid,
            ing,
            date(2026, 6, 15),
            date(2026, 6, 20),
            eligibility="confirmed pathogenic BRCA1/2 variant; mCRPC after ARPI",
        ),
        # 10: клеточный продукт
        _trial(
            "T8",
            "ctgov",
            "NCT-ZX1044-01",
            "ZX-1044 CAR-T",
            "1/2",
            "recruiting",
            sid,
            ing,
            date(2026, 8, 1),
            date(2026, 8, 5),
        ),
        # 9: противоречие реестров (enrollment 120 vs 150)
        _trial(
            "T9a",
            "ctgov",
            "NCT-ZX1048-01",
            "ZX-1048 phase 2",
            "2",
            "recruiting",
            sid,
            ing,
            date(2026, 9, 1),
            date(2026, 9, 3),
            EnrollmentCount=120,
        ),
        _trial(
            "T9b",
            "jrct",
            "jRCT-ZX1048-01",
            "ZX-1048 phase 2",
            "2",
            "recruiting",
            sid,
            ing,
            date(2026, 9, 1),
            date(2026, 9, 4),
            SecondaryId="NCT-ZX1048-01",
            EnrollmentCount=150,
        ),
        # публикация, которая исчезнет в B (retracted)
        _publication(
            "P-3", "ZX-1041 safety notice", "NCT-ZX1041-01", "2026-09-05", sid, date(2026, 9, 5), date(2026, 9, 5)
        ),
        # 11: рег-события US/JP (CN недоступен)
        _reg_event("R-1", "fda", "BLA-ZX1042", "approval", "ZX-1042", "mCRPC", sid, date(2026, 9, 18), ing),
        _reg_event("R-2", "pmda", "PMDA-ZX1043", "refusal", "ZX-1043", "mCRPC", sid, date(2026, 9, 22), ing),
        _reg_event("R-3", "fda", "BLA-ZX1040", "withdrawal", "ZX-1040", "mCRPC", sid, date(2026, 9, 25), ing),
    ]
    counts: dict[str, int] = {}
    for r in recs:
        counts[r.source_id] = counts.get(r.source_id, 0) + 1
    return _manifest(sid, as_of, _sources(counts, as_of)), recs


def snapshot_b() -> tuple[SnapshotManifest, list[SourceRecord]]:
    sid, as_of, ing = SNAPSHOT_B, date(2026, 10, 31), date(2026, 10, 31)
    recs = [
        _trial(
            "T1a",
            "ctgov",
            "NCT-ZX1042-01",
            "ZX-1042 in mHSPC",
            "3",
            "active",
            sid,
            ing,
            date(2026, 10, 12),
            date(2026, 10, 14),
            EnrollmentCount=600,
        ),
        _trial(
            "T1b",
            "jrct",
            "jRCT-ZX1042-01",
            "Zexenol in mHSPC (noval trial)",
            "3",
            "active",
            sid,
            ing,
            date(2026, 10, 12),
            date(2026, 10, 14),
            SecondaryId="NCT-ZX1042-01",
        ),
        # T2a: актив→completed + впервые опубликован результат (results_appeared)
        _trial(
            "T2a",
            "ctgov",
            "NCT-ZX1043-01",
            "ZX-1043 phase 2 mCRPC BRCA",
            "2",
            "completed",
            sid,
            ing,
            date(2026, 10, 2),
            date(2026, 10, 3),
            ResultsPosted="2026-10-28",
        ),
        _trial(
            "T2b",
            "jrct",
            "jRCT-ZX1043-01",
            "ZX-1043 phase 2 mCRPC BRCA",
            "2",
            "completed",
            sid,
            ing,
            date(2026, 10, 2),
            date(2026, 10, 3),
        ),
        _trial(
            "T3a",
            "ctgov",
            "NCT-ZX1046-01",
            "ZX-1046 phase 1/2",
            "1/2",
            "recruiting",
            sid,
            ing,
            date(2026, 10, 5),
            date(2026, 10, 6),
        ),
        _trial(
            "T3b",
            "ctgov",
            "NCT-ZX1046-02",
            "ZX-1047 phase 2/3",
            "2/3",
            "recruiting",
            sid,
            ing,
            date(2026, 9, 10),
            date(2026, 9, 12),
        ),
        _trial(
            "T4a",
            "ctgov",
            "NCT-ZX1040-01",
            "ZX-1040 terminated",
            "2",
            "terminated",
            sid,
            ing,
            date(2026, 5, 1),
            date(2026, 5, 5),
            StatusReason="слабая эффективность",
        ),
        _trial(
            "T4b",
            "ctgov",
            "NCT-ZX1039-01",
            "ZX-1039 withdrawn",
            "1",
            "withdrawn",
            sid,
            ing,
            date(2026, 4, 1),
            date(2026, 4, 5),
        ),
        # P-1 теперь в пределах as_of — принимается (проверка деградации фильтра C3)
        _publication(
            "P-1",
            "ZX-1043 interim results",
            "NCT-ZX1043-01",
            "2026-10-20",
            sid,
            date(2026, 10, 1),
            date(2026, 10, 5),
            event=date(2026, 10, 1),
        ),
        _trial(
            "T6a",
            "ctgov",
            "NCT-ZX1041-01",
            "ZX-1041 mHSPC combo",
            "3",
            "recruiting",
            sid,
            ing,
            date(2026, 6, 1),
            date(2026, 6, 10),
            conditions=["mHSPC"],
        ),
        # C4-подготовка: негативный исход одной программы
        _trial(
            "T6b",
            "ctgov",
            "NCT-ZX1041-02",
            "ZX-1041 mCRPC after ARPI",
            "2",
            "terminated",
            sid,
            ing,
            date(2026, 10, 20),
            date(2026, 10, 21),
            conditions=["mCRPC"],
            StatusReason="слабая эффективность",
        ),
        _trial(
            "T7",
            "ctgov",
            "NCT-ZX1041-03",
            "ZX-1041 mCRPC BRCA+ subgroup",
            "2",
            "recruiting",
            sid,
            ing,
            date(2026, 6, 15),
            date(2026, 6, 20),
            eligibility="confirmed pathogenic BRCA1/2 variant; mCRPC after ARPI",
        ),
        _trial(
            "T8",
            "ctgov",
            "NCT-ZX1044-01",
            "ZX-1044 CAR-T",
            "1/2",
            "recruiting",
            sid,
            ing,
            date(2026, 8, 1),
            date(2026, 8, 5),
        ),
        _trial(
            "T9a",
            "ctgov",
            "NCT-ZX1048-01",
            "ZX-1048 phase 2",
            "2",
            "recruiting",
            sid,
            ing,
            date(2026, 9, 1),
            date(2026, 9, 3),
            EnrollmentCount=120,
        ),
        _trial(
            "T9b",
            "jrct",
            "jRCT-ZX1048-01",
            "ZX-1048 phase 2",
            "2",
            "recruiting",
            sid,
            ing,
            date(2026, 9, 1),
            date(2026, 9, 4),
            SecondaryId="NCT-ZX1048-01",
            EnrollmentCount=150,
        ),
        # НОВОЕ: I фаза — новый протокол (КС слайд 10)
        _trial(
            "T10",
            "ctgov",
            "NCT-ZX1045-01",
            "ZX-1045 first-in-human",
            "1",
            "recruiting",
            sid,
            ing,
            date(2026, 10, 25),
            date(2026, 10, 26),
        ),
        # W0-g (MECHANISM_PLAN): НАБОР ПОКРЫТИЯ дизайна — поля CT.gov v2
        # (designModule.designInfo.allocation / maskingInfo.masking);
        # рандомизированное / однорукавное / дизайн неизвестен
        _trial(
            "T11",
            "ctgov",
            "NCT-ZX1097-01",
            "ZX-1097 phase 2 randomized double-blind",
            "2",
            "recruiting",
            sid,
            ing,
            date(2026, 10, 20),
            date(2026, 10, 21),
            Allocation="RANDOMIZED",
            MaskingInfo="DOUBLE_BLINDED",
            InterventionModel="PARALLEL",
            eligibility="mCRPC",
        ),
        _trial(
            "T12",
            "ctgov",
            "NCT-ZX1098-01",
            "ZX-1098 phase 2 single arm open-label",
            "2",
            "recruiting",
            sid,
            ing,
            date(2026, 10, 22),
            date(2026, 10, 23),
            Allocation="SINGLE_GROUP",
            InterventionModel="SINGLE_GROUP",
            eligibility="mCRPC",
        ),
        _trial(
            "T13",
            "ctgov",
            "NCT-ZX1099-02",
            "ZX-1099 phase 2 observational cohort",
            "2",
            "recruiting",
            sid,
            ing,
            date(2026, 10, 24),
            date(2026, 10, 25),
            eligibility="mCRPC",
        ),
        # НОВОЕ: II фаза — промежуточные результаты (публикация)
        _publication(
            "P-2",
            "ZX-1043 final phase 2 results",
            "NCT-ZX1043-01",
            "2026-10-28",
            sid,
            date(2026, 10, 28),
            date(2026, 10, 29),
        ),
        # ИСЧЕЗЛО: публикация отозвана
        # (P-3 отсутствует в B)
        # НОВОЕ рег-событие: одобрение программы ZX-1041
        _reg_event(
            "R-4",
            "fda",
            "BLA-ZX1041",
            "approval",
            "ZX-1041",
            "mHSPC",
            sid,
            date(2026, 10, 27),
            ing,
            pathway="breakthrough",
        ),
        _reg_event("R-1", "fda", "BLA-ZX1042", "approval", "ZX-1042", "mCRPC", sid, date(2026, 9, 18), ing),
        _reg_event("R-2", "pmda", "PMDA-ZX1043", "refusal", "ZX-1043", "mCRPC", sid, date(2026, 9, 22), ing),
        _reg_event("R-3", "fda", "BLA-ZX1040", "withdrawal", "ZX-1040", "mCRPC", sid, date(2026, 9, 25), ing),
    ]
    counts: dict[str, int] = {}
    for r in recs:
        counts[r.source_id] = counts.get(r.source_id, 0) + 1
    return _manifest(sid, as_of, _sources(counts, as_of)), recs


def write_fixtures(root: str = FIXTURES_DIR) -> dict[str, str]:
    """Запись фикстур на диск (детерминированная); возвращает sha256 манифестов."""

    out: dict[str, str] = {}
    for name, builder in (("A", snapshot_a), ("B", snapshot_b)):
        manifest, recs = builder()
        write_snapshot(f"{root}/{name}", manifest, recs)
        out[name] = sha256_hex(Path(f"{root}/{name}/manifest.json").read_text(encoding="utf-8"))
    return out


if __name__ == "__main__":
    hashes = write_fixtures()
    for k, v in hashes.items():
        print(f"{k}: {v}")

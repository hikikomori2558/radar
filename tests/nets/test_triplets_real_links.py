"""Майнер пар: plural secondary_ids (ctgov), same-snapshot, отсутствие ID в тексте."""

from __future__ import annotations

from typing import Any, cast

from nets.triplets import build_triplets
from radar.ingest.loader import MappedSnapshot


def _snapshot(records: dict[str, dict[str, Any]]) -> MappedSnapshot:
    return MappedSnapshot(manifest=cast(Any, None), mapped=records)


def _trial(code: str, *, secondary: Any = None, plural: Any = None, molecule: str = "DrugX") -> dict[str, Any]:
    record: dict[str, Any] = {
        "kind": "trial",
        "registry_code": code,
        "title": f"Study of {molecule} in prostate cancer",
        "sponsor": "Example Sponsor",
        "conditions": ["Prostate Cancer"],
        "interventions": [{"name": molecule}],
        "eligibility": "Adults with mCRPC",
    }
    if secondary is not None:
        record["secondary_id"] = secondary
    if plural is not None:
        record["secondary_ids"] = plural
    return record


def test_ctgov_plural_secondary_ids_make_positive() -> None:
    a = _snapshot({"A1": _trial("jRCT2031250544")})
    b = _snapshot(
        {
            "B1": _trial("NCT07192614", plural=["jRCT2031250544"]),
            "B2": _trial("NCT09999999", molecule="DrugX"),
        }
    )
    triplets = build_triplets(a, b)
    assert [(t.anchor_id, t.positive_id) for t in triplets] == [("B1", "A1")]
    # утечка метки: коды реестров не должны попадать в текст эмбеддинга
    assert "NCT07192614" not in triplets[0].anchor_text
    assert "jRCT2031250544" not in triplets[0].anchor_text
    # hard negative — та же молекула, другой trial
    assert triplets[0].negative_id == "B2"


def test_same_snapshot_cross_registry() -> None:
    snapshot = _snapshot(
        {
            "J1": _trial("jRCT2031250544", molecule="DrugX"),
            "N1": _trial("NCT07192614", plural=["jRCT2031250544"], molecule="DrugX"),
            "N2": _trial("NCT09999999", molecule="DrugX"),
        }
    )
    triplets = build_triplets(snapshot, snapshot)
    assert [(t.anchor_id, t.positive_id) for t in triplets] == [("N1", "J1")]


def test_singular_secondary_id_still_supported() -> None:
    a = _snapshot({"A1": _trial("CTR20260001")})
    b = _snapshot(
        {
            "B1": _trial("NCT00000001", secondary="CTR20260001"),
            "B2": _trial("NCT00000002", molecule="OtherDrug"),
        }
    )
    assert len(build_triplets(a, b)) == 1


def test_same_trial_country_variants_never_negative() -> None:
    """EUCTR-варианты одной страны — одно исследование; негатив из другого (иначе утечка)."""
    snapshot = _snapshot(
        {
            "NCT1": _trial("NCT00000001"),
            "E1": _trial("EUCTR-1", plural=["NCT00000001"]),
            "E2": _trial("EUCTR-2", plural=["NCT00000001"]),
            "E3": _trial("EUCTR-3", molecule="OtherDrug"),
        }
    )
    triplets = build_triplets(snapshot, snapshot)
    by_anchor = {t.anchor_id: t for t in triplets}
    assert by_anchor["E1"].negative_id == "E3"
    assert by_anchor["E2"].negative_id == "E3"
    assert all(t.negative_id not in {"E1", "E2", "NCT1"} for t in triplets if t.anchor_id in {"E1", "E2"})

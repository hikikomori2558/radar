"""B2b: ranges, конвертация, cluster-split без утечки, resume-кэш, stop-gate поля."""

from __future__ import annotations

import asyncio
from datetime import date

from harvest.store import PageState, RawStore
from nets.triplets import Triplet
from scripts.mine_pairs import (
    _cached_bytes,
    _cluster_roots,
    _link_ids,
    ctgov_mapped,
    ictrp_mapped,
    pair_row,
    parse_ranges,
    split_pairs,
)


def _pair(anchor: str, positive: str) -> Triplet:
    return Triplet(anchor, "anchor", positive, "positive", "neg", "negative")


def test_parse_ranges() -> None:
    assert parse_ranges("3-6,26-27") == [3, 4, 5, 6, 26, 27]
    assert parse_ranges("5, 5, 7") == [5, 7]


def test_ctgov_mapped_fields() -> None:
    mapped = ctgov_mapped(
        {
            "protocolSection": {
                "identificationModule": {"nctId": "NCT1", "briefTitle": "Title"},
                "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Sponsor"}},
                "conditionsModule": {"conditions": ["Prostate Cancer"]},
                "armsInterventionsModule": {"interventions": [{"name": "DrugX"}]},
            }
        }
    )
    assert mapped["registry_code"] == "NCT1"
    assert mapped["interventions"] == [{"name": "DrugX"}]


def test_ictrp_mapped_adds_jprn_variant() -> None:
    assert _link_ids(["jRCT2031250544"]) == ["jRCT2031250544", "JPRN-jRCT2031250544"]
    mapped = ictrp_mapped({"TrialID": "JPRN-jRCT1", "SecondaryIds": ["jRCT1"]})
    assert "JPRN-jRCT1" in mapped["secondary_ids"]


def test_cluster_split_keeps_same_trial_together() -> None:
    first, second, other = _pair("A", "B"), _pair("A", "C"), _pair("X", "Y")
    pairs = [first, second, other]
    roots = _cluster_roots(pairs)
    assert roots["A"] == roots["B"] == roots["C"]
    buckets = split_pairs(pairs)
    location = {pair.pair_id: name for name, bucket in buckets.items() for pair in bucket}
    assert location[first.pair_id] == location[second.pair_id]  # один кластер — один split
    assert sum(len(bucket) for bucket in buckets.values()) == 3


def test_pair_row_has_cluster_and_texts() -> None:
    row = pair_row(_pair("A", "B"), {"A": "root"})
    assert row["cluster_id"] == "root"
    assert set(row) >= {"pair_id", "anchor_id", "positive_id", "negative_id", "anchor_text"}


class _NoNetworkClient:
    async def get(self, *args, **kwargs):  # pragma: no cover - не должен вызываться
        raise AssertionError("resume обязан вернуть кэш без сети")


def test_cached_bytes_resume_uses_store(tmp_path) -> None:
    store = RawStore(tmp_path / "raw")
    url = "https://trialsearch.who.int/Trial2.aspx?TrialID=X"
    digest = store.put("ictrp", b"<html>cached</html>")
    store.save_state(PageState(url=url, source="ictrp", content_sha256=digest, fetched_at=date.today().isoformat()))
    raw = asyncio.run(_cached_bytes(_NoNetworkClient(), store, url, source="ictrp", ext="html", resume=True))
    assert raw == b"<html>cached</html>"


def test_link_ids_adds_jprn_for_umin() -> None:
    from scripts.mine_pairs import _link_ids

    assert _link_ids(["UMIN000029280"]) == ["UMIN000029280", "JPRN-UMIN000029280"]


def test_ictrp_to_ictrp_jprn_umin_link() -> None:
    """ICTRP↔ICTRP: jRCT-карточка со secondary UMIN → пара с JPRN-UMIN записью."""
    from typing import Any, cast

    from nets.triplets import build_triplets
    from radar.ingest.loader import MappedSnapshot

    umin = {
        "kind": "trial",
        "registry_code": "JPRN-UMIN000029280",
        "title": "UMIN trial",
        "conditions": ["Prostate Cancer"],
    }
    jrct = {
        "kind": "trial",
        "registry_code": "JPRN-jRCTs042180116",
        "title": "jRCT trial",
        "conditions": ["Prostate Cancer"],
        "secondary_ids": ["UMIN000029280", "JPRN-UMIN000029280"],
    }
    other = {
        "kind": "trial",
        "registry_code": "JPRN-jRCT9999999999",
        "title": "Other trial",
        "conditions": ["Lung Cancer"],
    }
    snapshot = MappedSnapshot(manifest=cast(Any, None), mapped={"u": umin, "j": jrct, "o": other})
    triplets = build_triplets(snapshot, snapshot)
    assert [(t.anchor_id, t.positive_id) for t in triplets] == [("j", "u")]

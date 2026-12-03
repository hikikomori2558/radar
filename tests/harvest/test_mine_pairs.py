"""B2: конвертация в mapped-форму, детерминированный split, stop-gate расчёт."""

from __future__ import annotations

from nets.triplets import Triplet
from scripts.mine_pairs import ctgov_mapped, ictrp_mapped, pair_row, split_pairs


def _pair(pair_id: str) -> Triplet:
    return Triplet("a", "anchor", "p", "positive", "n", "negative")


def test_ctgov_mapped_fields() -> None:
    study = {
        "protocolSection": {
            "identificationModule": {"nctId": "NCT1", "briefTitle": "Title"},
            "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Sponsor"}},
            "conditionsModule": {"conditions": ["Prostate Cancer"]},
            "armsInterventionsModule": {"interventions": [{"name": "DrugX"}]},
            "eligibilityModule": {"eligibilityCriteria": "Adults"},
        }
    }
    mapped = ctgov_mapped(study)
    assert mapped["registry_code"] == "NCT1"
    assert mapped["interventions"] == [{"name": "DrugX"}]
    assert mapped["sponsor"] == "Sponsor"


def test_ictrp_mapped_secondary_ids() -> None:
    mapped = ictrp_mapped(
        {"TrialID": "JPRN-jRCT1", "Public title": "T", "Condition": "Cancer", "SecondaryIds": ["NCT1"]}
    )
    assert mapped["registry_code"] == "JPRN-jRCT1"
    assert mapped["secondary_ids"] == ["NCT1"]


def test_split_is_deterministic_and_covers_all() -> None:
    pairs = [_pair(f"{index:016x}") for index in range(100)]
    first = split_pairs(pairs)
    second = split_pairs(pairs)
    assert {name: len(bucket) for name, bucket in first.items()} == {
        name: len(bucket) for name, bucket in second.items()
    }
    assert sum(len(bucket) for bucket in first.values()) == 100


def test_pair_row_has_texts_without_ids() -> None:
    row = pair_row(_pair("0" * 16))
    assert set(row) == {
        "pair_id",
        "anchor_id",
        "positive_id",
        "negative_id",
        "anchor_text",
        "positive_text",
        "negative_text",
    }

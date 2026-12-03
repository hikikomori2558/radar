"""M1: профиль мишени — только target.* факты из KB, без выдумок."""

from __future__ import annotations

from radar.mechanism.profile import target_profile
from radar.mechanism.snapshot import SnapshotIndex


def test_role_pathway_domains() -> None:
    index = SnapshotIndex(
        available=True,
        targets={
            "BRCA1": {
                "facts": [
                    {"key": "target.role", "status": "known", "value": "TSG", "provenance": [{"source_id": "kb"}]},
                    {"key": "target.pathway", "status": "known", "value": "HR", "provenance": []},
                    {"key": "target.domains", "status": "unavailable", "value": None, "provenance": []},
                    {"key": "biomarker.other", "status": "known", "value": "x", "provenance": []},
                ]
            }
        },
    )
    profile = target_profile(index, ["BRCA1", "MISSING"])
    assert [fact["key"] for fact in profile["BRCA1"]] == ["target.role", "target.pathway", "target.domains"]
    assert profile["BRCA1"][0]["value"] == "TSG"
    assert profile["MISSING"] == []

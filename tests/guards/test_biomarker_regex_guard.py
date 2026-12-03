"""M2: regex биомаркеров живут ТОЛЬКО в снапшоте/эмиттере, не в коде радара."""

from __future__ import annotations

import re
from pathlib import Path

from radar.mechanism.snapshot import load_snapshot

SNAPSHOT = Path("data/artifacts/oncocore-snapshot-v2.json")


def test_vocab_regex_not_duplicated_in_radar() -> None:
    patterns = load_snapshot(SNAPSHOT)["biomarker_vocab"]["patterns"]
    radar_source = "\n".join(path.read_text(encoding="utf-8") for path in Path("radar").rglob("*.py"))
    for pattern in patterns:
        assert pattern["regex"] not in radar_source, f"regex продублирован в radar/: {pattern['token']}"
        assert re.compile(pattern["regex"])  # валидный regex


def test_patterns_cover_brca_wild_type() -> None:
    """D-12: negative-паттерн BRCA wild-type есть в снапшоте и матчит формулировку."""
    patterns = load_snapshot(SNAPSHOT)["biomarker_vocab"]["patterns"]
    negative = [p for p in patterns if p.get("token") == "hrr" and p.get("polarity") == "negative"]
    assert negative
    assert any(re.search(p["regex"], "Patients with BRCA wild-type tumors") for p in negative)

"""Harvest CLI: --check остаётся, collect делегирует scripts.harvest_snapshot."""

from __future__ import annotations

import harvest.__main__ as cli


def test_check_available(monkeypatch) -> None:
    class _Runner:
        available = True

        def probe(self) -> bool:
            return True

    monkeypatch.setattr(cli, "CamoufoxRunner", _Runner)
    assert cli.main(["--check"]) == 0


def test_collect_delegates(monkeypatch) -> None:
    import scripts.harvest_snapshot as hs

    seen: list[list[str]] = []
    monkeypatch.setattr(hs, "main", lambda argv: seen.append(argv) or 0)
    assert cli.main(["collect", "--as-of", "2026-12-03", "--terms", "x"]) == 0
    assert seen == [["--as-of", "2026-12-03", "--terms", "x"]]

"""jRCT detail HTML → поля (stdlib, без Camoufox) для server-rendered таблиц.

Используется как дешёвый fallback для native-карточек (B2b-2); контакты не
извлекаются, отсутствующие поля не выдумываются — их обрабатывает jrct_record.
"""

from __future__ import annotations

from datetime import date
from html.parser import HTMLParser

from contracts.snapshot import SourceRecord

from radar.ingest.parsers.jrct import jrct_record


class _TableRows(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: dict[str, str] = {}
        self._label_parts: list[str] | None = None
        self._cell_parts: list[str] | None = None
        self._current_label: str = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self._current_label = ""
        elif tag == "label":
            self._label_parts = []
        elif tag == "td" and self._current_label:
            self._cell_parts = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "label" and self._label_parts is not None:
            self._current_label = " ".join("".join(self._label_parts).split())
            self._label_parts = None
        elif tag == "td" and self._cell_parts is not None:
            label = self._current_label
            if label and label not in self.rows:
                self.rows[label] = " ".join("".join(self._cell_parts).split())
            self._cell_parts = None
            self._current_label = ""

    def handle_data(self, data: str) -> None:
        if self._label_parts is not None:
            self._label_parts.append(data)
        elif self._cell_parts is not None:
            self._cell_parts.append(data)


def parse_jrct_html(html: str) -> dict[str, str]:
    parser = _TableRows()
    parser.feed(html)
    return parser.rows


def jrct_html_record(
    html: str,
    *,
    source_url: str,
    as_of: date,
    ingest_date: date | None = None,
    snapshot_id: str | None = None,
) -> SourceRecord:
    return jrct_record(
        parse_jrct_html(html),
        source_url=source_url,
        as_of=as_of,
        ingest_date=ingest_date,
        snapshot_id=snapshot_id,
        raw=html.encode("utf-8"),
    )

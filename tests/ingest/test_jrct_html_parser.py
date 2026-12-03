"""Native jRCT HTML (server-rendered th/label→td): поля без Camoufox."""

from __future__ import annotations

import hashlib
from datetime import date

import pytest
from radar.ingest.adapters import AdapterError
from radar.ingest.parsers.jrct_html import jrct_html_record, parse_jrct_html

HTML = """<html><body><table>
<tr><th><label>Trial ID</label></th><td>jRCT2031250544</td></tr>
<tr><th><label>Public Title</label></th><td>Public title</td></tr>
<tr><th><label>Scientific Title</label></th><td>Scientific title</td></tr>
<tr><th><label>Recruitment status</label></th><td>Recruiting</td></tr>
<tr><th><label>Last modified on</label></th><td>Sept. 04, 2026</td></tr>
<tr><th><label>Target sample size</label></th><td>13</td></tr>
<tr><th><label>Health Condition(s) or Problem(s) Studied</label></th><td>Prostate Cancer</td></tr>
<tr><th><label>Source of Monetary Support / Secondary Sponsor</label></th><td>Example Org</td></tr>
<tr><th><label>Intervention(s)</label></th><td>AZD6621</td></tr>
</table></body></html>"""


def test_parse_rows_and_build_record() -> None:
    fields = parse_jrct_html(HTML)
    assert fields["Trial ID"] == "jRCT2031250544"
    record = jrct_html_record(HTML, source_url="https://jrct.mhlw.go.jp/x", as_of=date(2026, 12, 3))
    assert record.record_id == "jrct:jRCT2031250544"
    assert record.payload["BriefTitle"] == "Public title"
    assert record.payload["EnrollmentCount"] == 13
    assert record.provenance.raw_sha256 == hashlib.sha256(HTML.encode()).hexdigest()


def test_missing_date_is_rejected() -> None:
    with pytest.raises(AdapterError, match="даты"):
        jrct_html_record(
            "<table><tr><th><label>Trial ID</label></th><td>jRCT1</td></tr></table>",
            source_url="https://jrct.mhlw.go.jp/x",
            as_of=date(2026, 12, 3),
        )

"""ICTRP Trial2: поля, secondary IDs (JPRN-/CTIS), даты и провенанс — без сети."""

from __future__ import annotations

import hashlib
import json
from datetime import date

from radar.ingest.parsers.ictrp import (
    html_to_lines,
    ictrp_record,
    normalize_secondary_ids,
    parse_ictrp_date,
    parse_ictrp_fields,
    parse_ictrp_lines,
)

HTML = """<html><body>
<div>Register:</div><div>JPRN</div>
<div>Last refreshed on:</div><div>29 June 2026</div>
<div>Main ID:&nbsp;</div><div>JPRN-jRCT2031250544</div>
<div>Date of registration:</div><div>02/12/2025</div>
<div>Primary sponsor:</div><div>Example Org</div>
<div>Public title:</div><div>Public title</div>
<div>Scientific title:</div><div>Scientific title</div>
<div>Date of first enrolment:</div><div>08/01/2026</div>
<div>Target sample size:</div><div>13</div>
<div>Recruitment status:</div><div>Recruiting</div>
<div>Phase:&nbsp;</div><div>1-2</div>
<div>Health Condition(s)</div><div>or Problem(s) studied</div><div>Prostate Cancer</div>
<div>Intervention(s)</div><div>AZD6621</div>
<div>Key inclusion &amp; exclusion criteria</div>
<div>Inclusion criteria: Adults</div><div>Exclusion criteria: None</div>
<div>Secondary ID(s)</div><div>NCT07192614</div><div>CTIS2025-523725-17-00</div>
<div>Source(s) of Monetary Support</div><div>Sponsor</div>
<div>Age minimum:</div><div>18</div>
</body></html>"""


def test_dates_formats() -> None:
    assert parse_ictrp_date("02/12/2025") == date(2025, 12, 2)
    assert parse_ictrp_date("29 June 2026") == date(2026, 6, 29)
    assert parse_ictrp_date("bad") is None


def test_secondary_ids_normalize_prefixes() -> None:
    assert normalize_secondary_ids("NCT07192614 JPRN-jRCT2031250544 CTIS2025-523725-17-00") == [
        "NCT07192614",
        "JPRN-jRCT2031250544",
        "jRCT2031250544",
        "CTIS2025-523725-17-00",
        "2025-523725-17-00",
    ]


def test_secondary_ids_drop_non_id_tokens() -> None:
    """«Nil»/«None»/«known» из секции Secondary ID — не ID (иначе мнимые пары)."""
    assert normalize_secondary_ids("Nil\nknown\nNCT01104935; UMIN000029280") == [
        "NCT01104935",
        "UMIN000029280",
    ]


def test_parse_fields_sections() -> None:
    fields = parse_ictrp_lines(html_to_lines(HTML))
    assert fields["Main ID"] == "JPRN-jRCT2031250544"
    assert fields["condition"] == "Prostate Cancer"
    assert fields["intervention"] == "AZD6621"
    assert "Inclusion criteria: Adults" in fields["criteria"]
    assert fields["secondary"].splitlines() == ["NCT07192614", "CTIS2025-523725-17-00"]


def test_record_dates_and_payload() -> None:
    record = ictrp_record(
        HTML,
        source_url="https://trialsearch.who.int/Trial2.aspx?TrialID=JPRN-jRCT2031250544",
        as_of=date(2026, 12, 3),
    )
    assert record.record_id == "ictrp:JPRN-jRCT2031250544"
    assert record.payload["TrialID"] == "JPRN-jRCT2031250544"
    assert record.payload["Target size"] == 13
    assert record.payload["SecondaryIds"][:2] == ["NCT07192614", "CTIS2025-523725-17-00"]
    assert record.provenance.publication_date == date(2026, 6, 29)
    assert record.provenance.event_date == date(2026, 1, 8)
    assert record.provenance.raw_sha256 == hashlib.sha256(HTML.encode()).hexdigest()


def test_contacts_are_not_whitelisted_into_payload() -> None:
    """PII контактов не попадает в payload: секции contacts нет в белом списке."""
    html = HTML.replace(
        "<div>Age minimum:</div>",
        "<div>Contact:</div><div>Иван +7 999 a@b.c</div><div>Age minimum:</div>",
    )
    payload = parse_ictrp_fields(parse_ictrp_lines(html_to_lines(html)))
    text = json.dumps(payload, ensure_ascii=False)
    assert "Иван" not in text and "+7 999" not in text and "a@b.c" not in text

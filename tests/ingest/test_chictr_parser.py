"""ChiCTR XML-парсер: поля карточки, поиск ссылок, провенанс (без PII и сети)."""

from __future__ import annotations

import hashlib
from datetime import date

from radar.ingest.parsers.chictr import (
    chictr_record,
    parse_chictr_xml,
    parse_search_links,
    xml_url_from_detail,
)

XML = b"""<trials><trial>
<main>
<trial_id>ChiCTR2600000001</trial_id>
<date_registration>2026-10-01</date_registration>
<primary_sponsor>Test Hospital</primary_sponsor>
<public_title>Example trial in prostate cancer</public_title>
<scientific_title>Scientific title</scientific_title>
<target_size>control group:10;Intervention group:20;</target_size>
<recruitment_status>Recruiting</recruitment_status>
<study_type>Interventional study</study_type>
<study_design>Randomized</study_design>
<phase>Phase 2</phase>
<hc_freetext>Prostate cancer</hc_freetext>
<i_freetext>Drug X 100 mg</i_freetext>
<results_date_posted>1900-01-01</results_date_posted>
</main>
<criteria>
<inclusion_criteria>Adults with mCRPC</inclusion_criteria>
<exclusion_criteria>Prior PARP inhibitor</exclusion_criteria>
</criteria>
<countries><country2>China</country2></countries>
<secondary_ids><secondary_id><sec_id>NCT00000001</sec_id></secondary_id></secondary_ids>
<primary_outcome><prim_outcome>Overall survival</prim_outcome></primary_outcome>
</trial></trials>"""


def test_parse_xml_maps_to_chictr_payload() -> None:
    payload = parse_chictr_xml(XML)
    assert payload["ChiCTRId"] == "ChiCTR2600000001"
    assert payload["Title"] == "Example trial in prostate cancer"
    assert payload["OverallStatus"] == "Recruiting"
    assert payload["Phase"] == "Phase 2"
    assert payload["LeadSponsor"] == "Test Hospital"
    assert payload["Condition"] == "Prostate cancer"
    assert payload["EnrollmentCount"] == 30  # 10 + 20
    assert payload["SecondaryId"] == "NCT00000001"
    assert payload["ResultsPosted"] == ""  # 1900-01-01 = «результатов нет»
    assert payload["Interventions"] == [{"name": "Drug X 100 mg"}]
    assert "Prior PARP inhibitor" in payload["EligibilityCriteria"]


def test_record_provenance_and_raw_hash() -> None:
    record = chictr_record(
        XML,
        source_url="https://www.chictr.org.cn/showproj.html?proj=1",
        as_of=date(2026, 12, 3),
    )
    assert record.record_id == "chictr:ChiCTR2600000001"
    assert record.source_id == "chictr" and record.kind == "trial"
    assert record.provenance.publication_date == date(2026, 10, 1)
    assert record.provenance.event_date is None  # enrolment план — не событие
    assert record.provenance.raw_sha256 == hashlib.sha256(XML).hexdigest()
    assert record.provenance.snapshot_id == "2026-12-03"


def test_entity_expansion_is_rejected() -> None:
    malicious = (
        b'<!DOCTYPE x [<!ENTITY a "aaaa">]><trials><trial><main><trial_id>&a;</trial_id></main></trial></trials>'
    )
    import pytest
    from radar.ingest.adapters import AdapterError

    with pytest.raises(AdapterError, match="ENTITY"):
        parse_chictr_xml(malicious)


def test_parse_search_links_dedup() -> None:
    html = '<a href="showproj.html?proj=332761">a</a><a href="showproj.html?proj=348644">b</a>' * 2
    links = parse_search_links(html)
    assert links == [
        "https://www.chictr.org.cn/showproj.html?proj=332761",
        "https://www.chictr.org.cn/showproj.html?proj=348644",
    ]


def test_xml_url_from_detail() -> None:
    html = '<a href="./bin/chictr/DownloadXml?path=abc">下载XML文档</a>'
    assert xml_url_from_detail(html) == "https://www.chictr.org.cn/bin/chictr/DownloadXml?path=abc"
    assert xml_url_from_detail("<html>нет ссылки</html>") is None

"""CDE (chinadrugtrials.org.cn): поля карточки → payload cde.yml (stdlib).

DOM карточки — пары th/td; контакты (телефоны/email/адреса) не извлекаются.
Publication = 首次公示信息日期 (дата публикации карточки), event не выдумываем.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date
from typing import Any

from contracts.snapshot import SourceRecord

from radar.ingest.adapters import AdapterError, parse_date, provenance

CONTACT_PREFIXES = ("联系人", "联系人姓名", "联系人座机", "联系人手机号", "联系人Email", "联系人邮政地址", "联系人邮编")


def parse_cde_fields(fields: dict[str, str]) -> dict[str, Any]:
    """Поля карточки → payload в форме cde.yml; отсутствующие ключи не добавляются."""
    ctr = str(fields.get("登记号") or "").strip()
    if not ctr:
        raise AdapterError("cde: нет 登记号")
    status = str(fields.get("试验状态") or "").strip()
    payload: dict[str, Any] = {
        "CTRId": ctr,
        "Title": str(fields.get("试验专业题目") or "").strip(),
        "BriefTitle": str(fields.get("试验通俗题目") or "").strip(),
        "Phase": str(fields.get("试验分期") or "").strip(),
        "OverallStatus": status,
        "Status": status,
        "Condition": str(fields.get("适应症") or "").strip(),
        "LeadSponsor": str(fields.get("申请人名称") or "").strip(),
        "Sponsor": str(fields.get("申请人名称") or "").strip(),
    }
    included = str(fields.get("入选标准") or "").strip()
    excluded = str(fields.get("排除标准") or "").strip()
    criteria = "\n\n".join(
        part
        for part in (f"入选标准\n{included}" if included else "", f"排除标准\n{excluded}" if excluded else "")
        if part
    )
    if criteria:
        payload["EligibilityCriteria"] = criteria
    enrollment = sum(int(number) for number in re.findall(r"\d+", str(fields.get("目标入组人数") or "")))
    if enrollment:
        payload["EnrollmentCount"] = enrollment
    secondary = re.findall(r"CTR\d+", str(fields.get("相关登记号") or ""))
    if secondary:
        payload["SecondaryId"] = "; ".join(dict.fromkeys(secondary))
    drug = str(fields.get("药物名称") or "").strip()
    if drug:
        payload["Interventions"] = [{"name": drug}]
    return payload


def cde_record(
    fields: dict[str, str],
    *,
    source_url: str,
    as_of: date,
    ingest_date: date | None = None,
    snapshot_id: str | None = None,
    raw: bytes | None = None,
) -> SourceRecord:
    """Поля карточки → trial-запись; без даты публикации запись отклоняется (PIT)."""
    payload = parse_cde_fields(fields)
    publication = parse_date(str(fields.get("首次公示信息日期") or ""))
    if publication is None:
        raise AdapterError("cde: нет 首次公示信息日期 — PIT невозможен")
    raw_bytes = raw if raw is not None else repr(sorted(fields.items())).encode("utf-8")
    return SourceRecord(
        record_id=f"cde:{payload['CTRId']}",
        source_id="cde",
        kind="trial",
        payload=payload,
        provenance=provenance(
            source_id="cde",
            record_locator=payload["CTRId"],
            source_url=source_url,
            event_date=None,
            publication_date=publication,
            ingest_date=ingest_date or as_of,
            snapshot_id=snapshot_id or as_of.isoformat(),
            raw=raw_bytes,
            raw_sha256=hashlib.sha256(raw_bytes).hexdigest(),
        ),
    )

#!/usr/bin/env python3
"""Живой сбор данных с ClinicalTrials.gov по 5 кандидатам радара.
Проверяет реальную доступность и собирает события в live-срез.
"""
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

CANDIDATES = ["saruparib", "ivonescimab", "equecabtagene", "divarasib", "tiragolumab"]
OUT = Path(__file__).resolve().parent.parent / "data" / "live_harvest_ctgov.json"


async def harvest(name: str, client: httpx.AsyncClient) -> list[dict]:
    params = {"query.term": name, "pageSize": "10", "format": "json"}
    r = await client.get("https://clinicaltrials.gov/api/v2/studies",
                         params=params)
    data = r.json()
    out = []
    for study in data.get("studies", []):
        proto = study.get("protocolSection", {})
        ident = proto.get("identificationModule", {})
        status_mod = proto.get("statusModule", {})
        design = proto.get("designModule", {})
        nct = ident.get("nctId", "")
        if not nct:
            continue
        phases_raw = design.get("phases", [])
        phase_map = {"PHASE1": "Phase I", "PHASE2": "Phase II",
                     "PHASE3": "Phase III", "PHASE1/PHASE2": "Phase I/II",
                     "PHASE2/PHASE3": "Phase II/III"}
        phase = phase_map.get("/".join(phases_raw).upper(),
                              phases_raw[0] if phases_raw else "Phase II")
        overall = (status_mod.get("overallStatus") or "").upper()
        is_neg = any(s in overall for s in ("TERMINATED", "SUSPENDED", "WITHDRAWN"))
        conditions = (proto.get("conditionsModule") or {}).get("conditions", [])
        sponsor = ((proto.get("sponsorCollaboratorsModule") or {}).get("leadSponsor") or {}).get("name", "")
        arms = (proto.get("armsInterventionsModule") or {}).get("interventions", [])
        intervention = arms[0].get("label", "") if arms else name
        last_update = (status_mod.get("lastUpdatePostDateStruct") or {}).get("date") or ""
        fetched = datetime.now(timezone.utc).isoformat(timespec="seconds")
        out.append({
            "nct_id": nct, "name": name, "phase": phase,
            "overall_status": overall, "is_negative": is_neg,
            "n_patients": design.get("enrollmentInfo", {}).get("count", 0)
            if isinstance(design.get("enrollmentInfo"), dict) else design.get("enrollment", 0),
            "conditions": conditions[:3], "intervention": intervention,
            "sponsor": sponsor, "title": ident.get("briefTitle", ""),
            "last_update": last_update,
            "publication_date": (status_mod.get("primaryCompletionDateStruct") or {}).get("date") or "",
            "fetched_at": fetched,
            "source_url": f"https://clinicaltrials.gov/study/{nct}",
        })
    return out


async def main() -> None:
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True,
                                 headers={"User-Agent": "OncoCoreRadar/1.0"}) as client:
        results = {}
        for name in CANDIDATES:
            try:
                trials = await harvest(name, client)
                results[name] = trials
                print(f"  {name}: {len(trials)} КИ")
                for t in trials[:2]:
                    neg = " ⚠ НЕГАТИВ" if t["is_negative"] else ""
                    print(f"    {t['nct_id']} | {t['overall_status']} | "
                          f"{t['phase']} | N={t['n_patients']} | "
                          f"{t['conditions'][:1]}{neg}")
            except Exception as exc:
                print(f"  {name}: ERROR {exc}")
                results[name] = []

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    total = sum(len(v) for v in results.values())
    negative = sum(1 for v in results.values() for t in v if t.get("is_negative"))
    print(f"\nитого: {total} КИ | негативных: {negative} | файл: {OUT}")


if __name__ == "__main__":
    asyncio.run(main())

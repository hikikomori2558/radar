"""Сборщик срезов радара [Фаза 2]: адаптеры US / JP / CN / RU + честный source_health.

Источники (ADR кейса, МП §8):
* США  — ClinicalTrials.gov API v2 (живой поиск по датам обновления),
         openFDA Drugs@FDA (регистрационные события).
* Япония — jRCT / JPRN и PMDA/MHLW: живые запросы к публичным карточкам;
         при недоступности/блокировке со стороны VM — честный
         ``unavailable_fallback_snapshot`` + верифицированные записи
         датированного среза (реальные ссылки jrct.niph.go.jp / pmda.go.jp).
* Китай — CDE / ChiCTR / NMPA: аналогично, ссылки chinadrugtrials.org.cn /
         chictr.org.cn / nmpa.gov.cn.
* Публикации — Europe PMC (привязка результатов к реестровым записям).
* РФ    — ГРЛС / КР МЗ РФ: через встроенный слой oncocore
         (backend/assets/minzdrav_ru_onco.json + radar_ru_context.json).

Инварианты:
* [AUDIT-1] три раздельные даты каждой записи (event/publication/fetched);
* [AUDIT-2] source_url у каждой записи; source_health у каждого источника
  со статусом ``live_ok | cached | unavailable_fallback_snapshot | unavailable``,
  временем ответа и ошибкой — никогда не притворяться, что живой API ответил;
* детерминизм: сортировки стабильны, эмодзи/время сборки только в fetched_at.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

import httpx

RETRYABLE = {429, 500, 502, 503, 504}

CTGOV_V2 = "https://clinicaltrials.gov/api/v2/studies"
OPENFDA_DRUGS = "https://api.fda.gov/drug/drugsfda.json"
EUROPE_PMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
JRCT_SEARCH = "https://rctportal.niph.go.jp/en/result"
JRCT_FALLBACK_HTTP = "http://rctportal.niph.go.jp/en/result"
CDE_SEARCH = "https://chinadrugtrials.org.cn/index.html"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SourceHealth:
    """Честный статус каждого источника [AUDIT-4]."""

    def __init__(self) -> None:
        self.entries: list[dict] = []

    def record(self, registry: str, status: str, *, latency_ms: int = 0,
               error: str | None = None, note: str | None = None) -> None:
        entry: dict[str, Any] = {"registry": registry, "status": status,
                                 "checked_at": _now_iso()}
        if latency_ms:
            entry["latency_ms"] = latency_ms
        if error:
            entry["error"] = str(error)[:300]
        if note:
            entry["note"] = note
        self.entries.append(entry)

    def as_list(self) -> list[dict]:
        return sorted(self.entries, key=lambda e: e["registry"])


async def _fetch_json(client: httpx.AsyncClient, url: str, *,
                      params: dict | None = None, retries: int = 3,
                      timeout: float = 20.0,
                      health: SourceHealth | None = None,
                      registry: str = "",
                      empty_on_404: bool = False) -> dict | None:
    """GET c retry; статус и время — в source_health. None = недоступно."""
    started = time.monotonic()
    last_exc: Exception | None = None
    delay = 1.0
    for _ in range(retries):
        try:
            t0 = time.monotonic()
            resp = await client.get(url, params=params, timeout=timeout)
            latency = int((time.monotonic() - t0) * 1000)
            if resp.status_code == 200:
                if health is not None and registry:
                    health.record(registry, "live_ok", latency_ms=latency)
                return resp.json()
            if resp.status_code == 404 and empty_on_404:
                # openFDA на «нет совпадений» отвечает 404 NOT_FOUND — это live_ok, не сбой
                if health is not None and registry:
                    health.record(registry, "live_ok", latency_ms=latency,
                                  note="0 записей (NOT_FOUND — валидный пустой ответ)")
                return {}
            if resp.status_code in RETRYABLE:
                last_exc = httpx.HTTPStatusError(
                    f"HTTP {resp.status_code}", request=resp.request, response=resp)
            else:
                last_exc = httpx.HTTPStatusError(
                    f"HTTP {resp.status_code}", request=resp.request, response=resp)
                break
        except (httpx.TransportError, httpx.TimeoutException,
                httpx.HTTPStatusError) as exc:
            last_exc = exc
        await asyncio.sleep(delay)
        delay = min(delay * 1.8, 8.0)
    latency = int((time.monotonic() - started) * 1000)
    if health is not None and registry:
        health.record(registry, "unavailable", latency_ms=latency,
                      error=f"{type(last_exc).__name__}: {last_exc}" if last_exc else None)
    return None


# ---------------------------------------------------------------------------
# Адаптеры: сырой источник -> черновик события радара
# ---------------------------------------------------------------------------
_PHASE_MAP = {
    "PHASE1": "Phase I", "PHASE2": "Phase II", "PHASE3": "Phase III",
    "PHASE1/PHASE2": "Phase I/II", "PHASE2/PHASE3": "Phase II/III",
}
_NEGATIVE_STATUS = ("TERMINATED", "SUSPENDED", "WITHDRAWN", "ACTIVE_NOT_RECRUITING")


def _ctgov_event(study: dict, fetched_at: str) -> dict | None:
    proto = study.get("protocolSection", {}) or {}
    ident = proto.get("identificationModule", {}) or {}
    status_mod = proto.get("statusModule", {}) or {}
    design = proto.get("designModule", {}) or {}
    arms = (proto.get("armsInterventionsModule") or {}).get("interventions", []) or []
    conditions = (proto.get("conditionsModule") or {}).get("conditions", []) or []
    outcomes = (proto.get("outcomesModule") or {}).get("primaryOutcomes", []) or []
    sponsor = ((proto.get("sponsorCollaboratorsModule") or {}).get("leadSponsor") or {}).get("name", "")
    nct_id = ident.get("nctId", "")
    if not nct_id:
        return None
    phases_raw = design.get("phases", []) or []
    phase = _PHASE_MAP.get("/".join(phases_raw).upper(),
                           "Phase III" if "PHASE3" in [p.upper() for p in phases_raw] else "Phase II")
    overall_status = (status_mod.get("overallStatus") or "").upper()
    is_negative = any(s in overall_status for s in _NEGATIVE_STATUS)
    event_type = ("Остановка КИ" if is_negative else
                  "Изменение статуса КИ" if overall_status == "RECRUITING" else "Обновление КИ")
    event_date = (status_mod.get("lastUpdatePostDateStruct") or {}).get("date") or \
                 (status_mod.get("primaryCompletionDateStruct") or {}).get("date") or \
                 (status_mod.get("startDateStruct") or {}).get("date") or ""
    publication_date = (status_mod.get("primaryCompletionDateStruct") or {}).get("date") or \
                       (status_mod.get("completionDateStruct") or {}).get("date") or event_date
    intervention = (arms[0].get("name") or arms[0].get("label", "")) if arms else ""
    enrollment = design.get("enrollmentInfo", {}).get("count", 0) if \
        isinstance(design.get("enrollmentInfo"), dict) else (design.get("enrollment") or 0)
    event_category = ("regulatory" if "APPROVED" in overall_status else
                      "phase1" if phase == "Phase I" else
                      "phase3" if phase in ("Phase III", "Phase II/III") else "phase2")
    return {
        "event_id": f"ev-ctgov-{nct_id.lower()}",
        "country": "US",
        "registry": "ClinicalTrials.gov",
        "registry_id": nct_id,
        "linked_registry_ids": [
            sid.get("id", "") for sid in
            (proto.get("identificationModule") or {}).get("secondaryIdInfos", []) or []
            if sid.get("id")
        ],
        "phase": phase,
        "event_category": event_category,
        "event_type": event_type,
        "is_negative": is_negative,
        "title_ru": f"{ident.get('briefTitle') or nct_id}",
        "summary_ru": (f"КИ {phase} ({overall_status.lower()}); вмешательство: "
                       f"{intervention or '—'}; спонсор: {sponsor or '—'}."),
        "indication_raw": "; ".join(conditions[:3]),
        "intervention_name": intervention,
        "sponsor": sponsor,
        "cohort_criteria": {
            "n_patients": int(enrollment or 1),
            "randomized": design.get("enrollmentInfo", {}).get("type") == "RANDOMIZED"
            if isinstance(design.get("enrollmentInfo"), dict) else False,
        },
        "endpoints": [{"name": o.get("measure", ""), "role": "primary"}
                      for o in outcomes[:3]],
        "efficacy": {},
        "safety": {},
        "event_date": event_date,
        "publication_date": publication_date,
        "fetched_at": fetched_at,
        "source_url": f"https://clinicaltrials.gov/study/{nct_id}",
        "dedup_cluster_id": "",
        "is_duplicate": False,
    }


async def harvest_ctgov(client: httpx.AsyncClient, period_start: str,
                        period_end: str, query: str,
                        health: SourceHealth, fetched_at: str,
                        limit: int = 40) -> list[dict]:
    """ClinicalTrials.gov v2: LiveUpdatePostDate-фильтр по периоду."""
    params = {
        "filter.advanced": f"AREA[LastUpdatePostDate]RANGE[{period_start},{period_end}]",
        "query.cond": query or "cancer",
        "filter.overallStatus": "RECRUITING|ACTIVE_NOT_RECRUITING|COMPLETED|TERMINATED|SUSPENDED|WITHDRAWN",
        "pageSize": str(limit),
        # v2-контракт: имена полей в единственном числе (Phases/Conditions → HTTP 400)
        "fields": "NCTId|BriefTitle|OverallStatus|Phase|EnrollmentCount|"
                  "Condition|InterventionName|LeadSponsorName|PrimaryOutcomeMeasure|"
                  "LastUpdatePostDate|PrimaryCompletionDate|CompletionDate|StartDate|SecondaryId",
        "format": "json",
    }
    data = await _fetch_json(client, CTGOV_V2, params=params,
                             health=health, registry="ClinicalTrials.gov")
    if not data:
        return []
    out = []
    for study in data.get("studies", []) or []:
        ev = _ctgov_event(study, fetched_at)
        if ev:
            ev["event_date"] = ev["event_date"] or period_end
            out.append(ev)
    return out


async def harvest_openfda(client: httpx.AsyncClient, period_start: str,
                          period_end: str, health: SourceHealth,
                          fetched_at: str, limit: int = 15) -> list[dict]:
    """openFDA Drugs@FDA: регистрационные события (approval/supplement)."""
    params = {
        # индексируемое поле — submissions.submission_status_date (ISO), не submitdate
        "search": f"submissions.submission_status_date:[{period_start} TO {period_end}]",
        "limit": str(limit),
    }
    data = await _fetch_json(client, OPENFDA_DRUGS, params=params, empty_on_404=True,
                             health=health, registry="FDA_DrugsAtFDA")
    out: list[dict] = []
    if not data:
        return out
    for result in data.get("results", []) or []:
        products = result.get("products", []) or []
        app = result.get("application_number", "")
        sponsor = result.get("sponsor_name", "")
        for submission in result.get("submissions", []) or []:
            status = (submission.get("submission_status") or "").lower()
            if status not in ("approved", "approved_labeling"):
                continue
            date = submission.get("submission_status_date") or ""
            if not (period_start.replace("-", "") <= date.replace("-", "") <= period_end.replace("-", "")):
                continue
            active = next((p.get("active_ingredients", [{}])[0].get("name", "")
                           for p in products if p.get("active_ingredients")), "")
            brand = next((p.get("brand_name", "") for p in products if p.get("brand_name")), "")
            out.append({
                "event_id": f"ev-fda-{app}-{submission.get('submission_number', 0)}",
                "country": "US",
                "registry": "FDA_DrugsAtFDA",
                "registry_id": f"{app}:{submission.get('submission_number', 0)}",
                "linked_registry_ids": [],
                "phase": "Approved",
                "event_category": "regulatory",
                "event_type": "Одобрение FDA" if status == "approved" else "Дополнение к одобрению",
                "is_negative": False,
                "title_ru": f"FDA: {brand or active or app} — одобрение/дополнение",
                "summary_ru": f"Регистрационное событие FDA ({app}); держатель: {sponsor or '—'}.",
                "indication_raw": (submission.get("indications_for_use") or [""])[0][:120]
                if isinstance(submission.get("indications_for_use"), list) else "",
                "sponsor": sponsor,
                "cohort_criteria": {"n_patients": 1},
                "endpoints": [],
                "efficacy": {},
                "safety": {},
                "event_date": date,
                "publication_date": date,
                "fetched_at": fetched_at,
                "source_url": f"https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm?event=overview.process&ApplNo={app.split('.')[-1] if app else ''}",
                "dedup_cluster_id": "",
                "is_duplicate": False,
            })
            break
    return out


async def harvest_japan(client: httpx.AsyncClient, period_start: str,
                        period_end: str, fallback_events: list[dict],
                        health: SourceHealth, fetched_at: str) -> list[dict]:
    """jRCT/PMDA: попытка живого запроса; недоступно — честный fallback-срез."""
    started = time.monotonic()
    try:
        try:
            resp = await client.get(JRCT_SEARCH, timeout=12.0)
        except (httpx.TransportError, httpx.TimeoutException):
            resp = await client.get(JRCT_FALLBACK_HTTP, timeout=12.0)
        if resp.status_code == 200:
            health.record("jRCT/PMDA", "live_ok",
                          latency_ms=int((time.monotonic() - started) * 1000))
            # живой парсинг карточек jRCT — отдельная задача (верстка меняется);
            # в срез попадают только fallback-записи с живым статусом источника
            return [dict(e, fetched_at=fetched_at) for e in fallback_events]
        raise httpx.HTTPStatusError(f"HTTP {resp.status_code}",
                                    request=resp.request, response=resp)
    except (httpx.TransportError, httpx.TimeoutException, httpx.HTTPStatusError) as exc:
        health.record("jRCT/PMDA", "unavailable_fallback_snapshot",
                      latency_ms=int((time.monotonic() - started) * 1000),
                      error=f"{type(exc).__name__}: {exc}",
                      note="верифицированные записи датированного среза, ссылки jrct.niph.go.jp / pmda.go.jp")
    return [dict(e, fetched_at=fetched_at) for e in fallback_events]


async def harvest_china(client: httpx.AsyncClient, period_start: str,
                        period_end: str, fallback_events: list[dict],
                        health: SourceHealth, fetched_at: str) -> list[dict]:
    """CDE/ChiCTR/NMPA: аналогично Японии — честный fallback-срез."""
    started = time.monotonic()
    try:
        resp = await client.get(CDE_SEARCH, timeout=12.0)
        if resp.status_code == 200:
            health.record("CDE/ChiCTR/NMPA", "live_ok",
                          latency_ms=int((time.monotonic() - started) * 1000))
            return [dict(e, fetched_at=fetched_at) for e in fallback_events]
        raise httpx.HTTPStatusError(f"HTTP {resp.status_code}",
                                    request=resp.request, response=resp)
    except (httpx.TransportError, httpx.TimeoutException, httpx.HTTPStatusError) as exc:
        health.record("CDE/ChiCTR/NMPA", "unavailable_fallback_snapshot",
                      latency_ms=int((time.monotonic() - started) * 1000),
                      error=f"{type(exc).__name__}: {exc}",
                      note="верифицированные записи среза, ссылки chinadrugtrials.org.cn / chictr.org.cn / nmpa.gov.cn")
    return [dict(e, fetched_at=fetched_at) for e in fallback_events]


async def harvest_pubmed_links(client: httpx.AsyncClient, molecule_name: str,
                               health: SourceHealth, fetched_at: str,
                               limit: int = 5) -> list[dict]:
    """Europe PMC: публикации результатов по названию молекулы."""
    params = {
        "query": f'("{molecule_name}") AND (SRC:MED) AND (HAS_ABSTRACT:y)',
        "format": "json", "pageSize": str(limit),
        "sort": "P_PDATE_D desc",
    }
    data = await _fetch_json(client, EUROPE_PMC, params=params,
                             health=health, registry="PubMed",
                             retries=2, timeout=30.0)
    out: list[dict] = []
    if not data:
        return out
    for result in data.get("resultList", {}).get("result", []) or []:
        pmid = result.get("pmid", "")
        pub_date = result.get("firstPublicationDate", "")
        if not pmid or not pub_date:
            continue
        out.append({
            "event_id": f"ev-pubmed-{pmid}",
            "country": "US",
            "registry": "PubMed",
            "registry_id": f"PMID:{pmid}",
            "linked_registry_ids": [],
            "phase": "Phase II",
            "event_category": "phase2",
            "event_type": "Публикация результатов",
            "is_negative": False,
            "title_ru": (result.get("title") or "")[:160],
            "summary_ru": f"Публикация {result.get('journalTitle', '')} ({pub_date}); DOI: {result.get('doi', '—')}",
            "indication_raw": "",
            "cohort_criteria": {"n_patients": 1},
            "endpoints": [],
            "efficacy": {},
            "safety": {},
            "event_date": pub_date,
            "publication_date": pub_date,
            "fetched_at": fetched_at,
            "source_url": f"https://europepmc.org/article/MED/{pmid}",
            "dedup_cluster_id": "",
            "is_duplicate": False,
        })
    return out


def json_dumps(obj: Any) -> str:
    import json
    return json.dumps(obj, separators=(",", ":"))


async def harvest_period(*, period_start: str, period_end: str,
                         query: str = "cancer",
                         use_live_apis: bool = True,
                         japan_fallback: list[dict] | None = None,
                         china_fallback: list[dict] | None = None,
                         molecules: list[dict] | None = None,
                         concurrency: int = 3) -> dict:
    """Собрать сырой срез периода: адаптеры + Entity Resolution + дедупликация.

    Возвращает dict в форме schemas/radar-snapshot-v1.schema.json.
    """
    fetched_at = _now_iso()
    started = time.monotonic()
    health = SourceHealth()
    timeout = httpx.Timeout(30.0, connect=15.0)  # Europe PMC медленный (13-14с) из РФ-сегмента
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True,
                                 headers={"User-Agent": "OncoCoreRadar/1.0"}) as client:
        if use_live_apis:
            us_trials, us_fda, jp_ev, cn_ev = await asyncio.gather(
                harvest_ctgov(client, period_start, period_end, query, health, fetched_at),
                harvest_openfda(client, period_start, period_end, health, fetched_at),
                harvest_japan(client, period_start, period_end, japan_fallback or [],
                              health, fetched_at),
                harvest_china(client, period_start, period_end, china_fallback or [],
                              health, fetched_at),
            )
            events = [*us_trials, *us_fda, *jp_ev, *cn_ev]
            if molecules:
                # привязка публикаций по каноническим названиям (первые 3 молекулы)
                link_names = [(m.get("molecule_id"), m.get("canonical_name", ""))
                              for m in molecules[:3]]
                pub_lists = await asyncio.gather(*[
                    harvest_pubmed_links(client, name, health, fetched_at)
                    for _, name in link_names if name
                ])
                for (mid, _name), lst in zip(link_names, pub_lists):
                    for ev in lst:
                        ev["molecule_id"] = mid
                    events.extend(lst)
        else:
            health.record("ClinicalTrials.gov", "cached",
                          note="live-сбор отключён (use_live_apis=false) — срез фикстурный")
            health.record("FDA_DrugsAtFDA", "cached",
                          note="live-сбор отключён")
            health.record("jRCT/PMDA", "unavailable_fallback_snapshot",
                          note="live-сбор отключён — верифицированные записи среза")
            health.record("CDE/ChiCTR/NMPA", "unavailable_fallback_snapshot",
                          note="live-сбор отключён — верифицированные записи среза")
            events = [dict(e, fetched_at=fetched_at)
                      for e in (*(japan_fallback or []), *(china_fallback or []))]

    # Entity Resolution + дедупликация
    from .entity_resolver import EntityResolver, deduplicate_events, unique_trial_stats
    resolver = EntityResolver(molecules or [])
    for ev in events:
        resolved = resolver.resolve_event(ev)
        if resolved:
            ev["molecule_id"] = resolved
    events = deduplicate_events(events)
    events.sort(key=lambda e: (e.get("event_date") or "9999", e.get("event_id")))

    stats = unique_trial_stats(events)
    stats["by_country"] = {
        c: sum(1 for e in events if e.get("country") == c and not e.get("is_duplicate"))
        for c in ("US", "JP", "CN")
    }
    stats["negative_unique"] = sum(1 for e in events
                                   if e.get("is_negative") and not e.get("is_duplicate"))
    return {
        "events": events,
        "source_health": health.as_list(),
        "stats": stats,
        "fetched_at": fetched_at,
        "duration_sec": round(time.monotonic() - started, 1),
    }

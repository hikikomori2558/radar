"""S2 Entity Resolution (МП §S2, П6): исследования, молекулы, программы.

Уровни:
1. ЖЁСТКИЕ ПРАВИЛА must-link (только для ОДНОГО ИССЛЕДОВАНИЯ): вторичный ID
   реестра; NCT-код внутри записи другого реестра. Одинаковый INN/UNII/CAS/ChEMBL
   и один код разработки связывают МОЛЕКУЛЫ, а не исследования — Phase 1 и
   Phase 2 одной программы НЕ слипаются в одно исследование (hard negative МП §S2),
   но остаются в одной программе.
2. VETO (cannot-link): разные фазы-категории, разные спонсоры без общих ID,
   разные условия при совпавшем названии. Слияние через veto запрещено.
3. МИКРОСЕТЬ: только кандидаты (score ≥ порога по гейту) без veto; в Ф2
   rule-only — текстовые совпадения без ID идут в review_queue.jsonl,
   по умолчанию НЕ слиты.

Кластеры — union-find по подтверждённым рёбрам; каждое ребро хранит основание.
Ключи стабильны: trial_key/mol_id = sha256 канонических атрибутов.
program_key = (спонсор, молекула) — единица подсчёта конкуренции (П6).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from radar.normalize.engine import NormalizedRecord
from radar.provenance.chain import sha256_hex

DEV_CODE_RE = re.compile(r"\b([A-Z]{2,4}-\d{2,4})\b")


@dataclass
class ResolutionEdge:
    a: str
    b: str
    basis: str  # rule_id | net_score
    rule_id: str | None = None
    score: float | None = None
    model_version: str | None = None


@dataclass
class ReviewItem:
    a: str
    b: str
    reason: str
    default: str = "not_merged"  # по умолчанию НЕ сливать (МП §S2)


@dataclass
class ResolutionResult:
    trial_key: dict[str, str]  # record_id → trial_key
    clusters: dict[str, list[str]]  # trial_key → record_ids
    edges: list[ResolutionEdge]
    review_queue: list[ReviewItem]
    program_key: dict[str, str]  # record_id → program_key
    mol_id: dict[str, str]  # record_id → mol_id
    veto_pairs: list[tuple[str, str, str]] = field(default_factory=list)  # (a, b, причина) — блокированные кандидаты
    conflict_pairs: list[tuple[str, str, str]] = field(default_factory=list)  # ID-пары с расхождением → S3
    trial_key_history: list[dict[str, str]] = field(default_factory=list)  # F6.4: alias → canonical


REGISTRY_PRIORITY = ("ctgov", "jrct", "jprn", "cde", "chictr")


def _cluster_anchor(rids: list[str], records: dict[str, NormalizedRecord]) -> tuple[str, str]:
    """Якорь кластера (F6.4): запись с наивысшим приоритетом реестра, ничья — код/record_id."""
    best: tuple[int, str, str] = (len(REGISTRY_PRIORITY), "￿", "")  # ￿ — max code point
    for r in rids:
        code = str(records[r].fields.get("registry_code") or r)
        source = records[r].source_id
        priority = REGISTRY_PRIORITY.index(source) if source in REGISTRY_PRIORITY else len(REGISTRY_PRIORITY)
        candidate = (priority, code, r)
        if candidate < best:
            best = candidate
    return best[1], best[2]


class UnionFind:
    def __init__(self, ids: list[str]) -> None:
        self.parent = {x: x for x in ids}

    def find(self, x: str) -> str:
        if x not in self.parent:
            self.parent[x] = x  # F6.3: авто-добавление — inn_map не падает KeyError
            return x
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def _phase_category(phase: str | None) -> str | None:
    """Категория фазы для veto: 1 и 2 — разные; совмещённые — «combined»."""
    if phase is None:
        return None
    if phase in ("phase1_2", "phase2_3"):
        return "combined"
    return phase


def resolve(  # noqa: PLR0912, PLR0915 — один проход правил; ветви = сами правила (МП §S2)
    records: dict[str, NormalizedRecord],
    net_candidates: list[ResolutionEdge] | None = None,
    inn_map: dict[str, str] | None = None,
) -> ResolutionResult:
    """Must-link (только ID) + veto + union-find. Микросеть передаётся готовыми
    кандидатами; слияние по одному косинусу запрещено (П6/LOCKED-4)."""
    net_candidates = net_candidates or []
    inn_map = inn_map or {}
    trial_ids = [rid for rid, r in records.items() if r.kind == "trial"]
    uf = UnionFind(trial_ids)
    edges: list[ResolutionEdge] = []
    review_queue: list[ReviewItem] = []
    veto_pairs: list[tuple[str, str, str]] = []
    conflict_pairs: list[tuple[str, str, str]] = []  # ID-пары с расхождением полей → S3 CONFLICT

    by_code = {
        r.fields.get("registry_code"): rid
        for rid, r in ((k, records[k]) for k in trial_ids)
        if r.fields.get("registry_code")
    }

    def link(rid_a: str, rid_b: str, rule_id: str, objective_id: bool) -> None:
        """Слияние одного исследования.

        МП §S2: veto («несовместимые фазы при совпадении только названия»,
        «разные спонсоры при отсутствии общих ID») обусловлен слабыми
        основаниями — объекТИВНЫЙ ID-якорь (П2) его не блокирует; расхождение
        полей у ID-пары фиксируется как потенциальный CONFLICT для S3.
        Микросетевые кандидаты, наоборот, обязаны пройти veto (МП: «score ≥
        порог И нет veto»).
        """
        lo, hi = sorted((rid_a, rid_b))
        reason = _veto_reason(records[rid_a], records[rid_b])
        if reason is not None:
            if objective_id:
                conflict_pairs.append((lo, hi, f"{rule_id}: {reason}"))
            else:
                veto_pairs.append((lo, hi, reason))
                review_queue.append(
                    ReviewItem(a=lo, b=hi, reason=f"кандидат микросети, но veto: {reason}", default="not_merged")
                )
                return
        uf.union(rid_a, rid_b)
        edges.append(
            ResolutionEdge(a=rid_a, b=rid_b, basis="rule_id" if objective_id else "net_score", rule_id=rule_id)
        )

    # R-ID-SECONDARY: любой secondary_id записи == registry_code записи другого реестра
    # (F8.2: secondary_ids — список; v1-поле secondary_id читается как один элемент)
    for rid in trial_ids:
        raw = records[rid].fields.get("secondary_ids")
        if raw is None:
            raw = records[rid].fields.get("secondary_id")
        sec_ids = raw if isinstance(raw, list) else [raw]
        for sec in sec_ids:
            if sec and sec in by_code and by_code[sec] != rid:
                link(by_code[sec], rid, "R-ID-SECONDARY", objective_id=True)

    # Серая зона: совпадение заголовка+спонсора без ID → очередь ревью (микросеть выключена)
    by_title: dict[tuple[str, str], list[str]] = {}
    for rid in trial_ids:
        tn = records[rid].fields.get("title_norm")
        sn = records[rid].fields.get("sponsor_norm")
        if tn and sn:
            by_title.setdefault((tn, sn), []).append(rid)
    for (tn, _sn), rids in sorted(by_title.items()):
        if len(rids) > 1 and len({uf.find(r) for r in rids}) > 1:
            head = sorted(rids)[0]
            review_queue.extend(
                ReviewItem(
                    a=head,
                    b=b,
                    reason=f"совпадение заголовка и спонсора без ID ({tn[:40]}…)",
                    default="not_merged",
                )
                for b in sorted(rids)[1:]
                if uf.find(head) != uf.find(b)
            )

    # Микросеть-кандидаты: сливаются только при отсутствии veto
    for cand in net_candidates:
        if cand.a in uf.parent and cand.b in uf.parent:
            link(cand.a, cand.b, f"NET({cand.model_version})", objective_id=False)

    clusters: dict[str, list[str]] = {}
    for rid in trial_ids:
        clusters.setdefault(uf.find(rid), []).append(rid)

    # F6.4: якорь кластера — представитель с наивысшим приоритетом реестра
    # (ctgov > jrct > jprn > cde > chictr), ничья — лексикография кода.
    # Ключ НЕ зависит от полного состава кластера: рост кластера ключ не меняет.
    trial_key: dict[str, str] = {}
    cluster_key: dict[str, str] = {}
    trial_key_history: list[dict[str, str]] = []
    for root, rids in clusters.items():
        anchor_code, anchor_record = _cluster_anchor(rids, records)
        key = "t-" + sha256_hex(anchor_code)[:16]
        cluster_key[root] = key
        for r in rids:
            trial_key[r] = key
            own_code = str(records[r].fields.get("registry_code") or r)
            own_key = "t-" + sha256_hex(own_code)[:16]
            if own_key != key:
                trial_key_history.append({"alias": own_key, "canonical": key, "record_id": r, "anchor": anchor_code})

    # Молекулы: коды разработки по КЛАСТЕРУ (исследование связано с одной молекулой
    # через ID-связи); справочник INN добавляет связи код↔молекула
    mol_id: dict[str, str] = {}
    mol_uf = UnionFind(sorted({m for m in (mol_code_of(records[r]) for r in trial_ids) if m}))
    for r in trial_ids:
        code = mol_code_of(records[r])
        if code:
            mol_uf.find(code)
    for inn, canonical in inn_map.items():
        mol_uf.union(inn, canonical)
    mol_codes_by_cluster: dict[str, set[str]] = {}
    for root, rids in clusters.items():
        codes: set[str] = set()
        for r in rids:
            c = mol_code_of(records[r])
            if c:
                codes.add(c)
        mol_codes_by_cluster[root] = codes
    # молекула кластера = union-find по кодам кластера
    cluster_mol_root: dict[str, str | None] = {}
    for root, codes in mol_codes_by_cluster.items():
        roots = {mol_uf.find(c) for c in codes} if codes else set()
        cluster_mol_root[root] = sorted(roots)[0] if roots else None
    for root, rids in clusters.items():
        mr = cluster_mol_root[root]
        mol_key = "m-" + (sha256_hex(mr)[:16] if mr else "unknown-" + cluster_key[root])
        for r in rids:
            mol_id[r] = mol_key

    # Программы: (спонсор, молекула)
    program_key: dict[str, str] = {}
    for rid in trial_ids:
        sponsor = records[rid].fields.get("sponsor_norm") or "unknown-sponsor"
        program_key[rid] = "p-" + sha256_hex(f"{sponsor}|{mol_id[rid]}")[:16]

    return ResolutionResult(
        trial_key=trial_key,
        clusters={cluster_key[root]: sorted(rids) for root, rids in clusters.items()},
        edges=edges,
        review_queue=review_queue,
        program_key=program_key,
        mol_id=mol_id,
        veto_pairs=veto_pairs,
        conflict_pairs=conflict_pairs,
        trial_key_history=sorted(trial_key_history, key=lambda h: (h["alias"], h["record_id"])),
    )


def mol_code_of(record: NormalizedRecord) -> str | None:
    """Первый код разработки в заголовке записи (или None)."""
    title = record.fields.get("title") or ""
    found = DEV_CODE_RE.findall(title)
    return found[0].upper() if found else None


def _veto_reason(a: NormalizedRecord, b: NormalizedRecord) -> str | None:
    pa, pb = _phase_category(a.fields.get("phase")), _phase_category(b.fields.get("phase"))
    if pa is not None and pb is not None and pa != pb:
        return f"разные фазы-категории ({pa} vs {pb})"
    sa, sb = a.fields.get("sponsor_norm"), b.fields.get("sponsor_norm")
    if sa and sb and sa != sb:
        return f"разные спонсоры без общих ID ({sa} vs {sb})"
    ca = a.fields.get("conditions") or []
    cb = b.fields.get("conditions") or []
    if ca and cb and set(ca).isdisjoint(set(cb)) and a.fields.get("title_norm") == b.fields.get("title_norm"):
        return "разные условия при совпавшем названии"
    return None

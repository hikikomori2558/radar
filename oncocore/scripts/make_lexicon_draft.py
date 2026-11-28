#!/usr/bin/env python3
"""Черновик вертикального лексикона радара из базы OncoCore (фаза P3 / МП §S3).

Генерирует YML-черновик с review_status: TODO_HUMAN — НАСТОЯЩАЯ вертикаль
активируется только после ревью онкологом (≥150–200 текстов, МП §20).
Источник терминов-биомаркеров: правила КР МЗ РФ / RUSSCO (уровень 2) для
запрошенной нозологии + тканенезависимые (уровень 1).

Запуск: venv/bin/python scripts/make_lexicon_draft.py --cancer-type LUAD \
        [--out artifacts/lexicon-drafts/luad.lexicon.yml]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend import onco_knowledge as mk  # noqa: E402
from backend import minzdrav_onco_interpreter as mi  # noqa: E402

ASSET = PROJECT_ROOT / "backend" / "assets" / "minzdrav_ru_onco.json"


def slug(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")
    return s or "term"


def yq(v: str) -> str:  # безопасная YAML-строка (json-совместимое экранирование)
    return json.dumps(v, ensure_ascii=False)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cancer-type", required=True, help="код онко-нозологии (LUAD, BRCA, …)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    code = args.cancer_type.upper()
    guideline = mi.load_guideline()
    nosology_key = mi.NOSOLOGY_ALIASES.get(code)
    if nosology_key is None:
        print(f"нозология {code} не покрыта роутером — черновик только из уровня 1",
              file=sys.stderr)
        nosology_key = "OTHER"

    terms: dict[str, dict] = {}

    def add_term(tid: str, en: str, ru: str, rule_id: str) -> None:
        t = terms.setdefault(tid, {"terms_en": [], "terms_ru": [], "rules": []})
        if en not in t["terms_en"]:
            t["terms_en"].append(en)
        if ru and ru not in t["terms_ru"]:
            t["terms_ru"].append(ru)
        if rule_id not in t["rules"]:
            t["rules"].append(rule_id)

    for rule in guideline.get("tumor_agnostic", []):
        bm = rule.get("biomarker") or ""
        tid = slug(bm.replace(">= ", "").replace("/", "_").replace(" ", "_")[:40])
        add_term(tid, bm, bm, rule["id"])

    for block in guideline.get("nosology_rules", []):
        if block.get("cancer_type") != nosology_key:
            continue
        for rule in block.get("rules", []):
            gene = (rule.get("gene") or "").upper()
            explicit_bm = (rule.get("biomarker") or "").strip()
            base = explicit_bm or gene or rule["id"]
            tid = slug(explicit_bm.replace(" ", "_").replace("/", "_")[:40]) \
                if explicit_bm else slug(rule["id"])
            note = rule.get("note_ru") or rule.get("alternative_note_ru") or ""
            add_term(tid, base, f"{base}" + (f" — {note.split('.')[0][:60]}" if note else ""),
                     rule["id"])

    ct = mk.CANCER_TYPES_RU.get(code, {})
    lines = [
        f"# ЧЕРНОВИК лексикона вертикали «{ct.get('name_ru', code)}» (P3, ADR-0012).",
        f"# Источник: oncocore KB {mk.KB_VERSION} ({mk.KB_DATE}) +"
        f" minzdrav_ru_onco.json@{guideline.get('asset_version')}.",
        "# АКТИВАЦИЯ ВЕРТИКАЛИ — только после ревью онкологом (TODO_HUMAN, МП §20).",
        "meta:",
        f"  vertical: {slug(code)}",
        f"  tumor: {yq(ct.get('icd10', 'C80'))}",
        "  lexicon_version: 0.1-draft",
        "  review_status: TODO_HUMAN",
        f"  generated_from: {yq('oncocore KB ' + mk.KB_VERSION + ' / ' + guideline.get('asset_version', ''))}",
        "disease_state: {}   # TODO_HUMAN: термины стадий/состояний — заполняет онколог",
        "metastasis: {}      # TODO_HUMAN",
        "biomarkers:",
    ]
    for tid in sorted(terms):
        t = terms[tid]
        lines.append(f"  {tid}:")
        lines.append(f"    terms_en: {[yq(x) for x in t['terms_en']]}".replace("'", '"'))
        lines.append(f"    terms_ru: {[yq(x) for x in t['terms_ru']]}".replace("'", '"'))
        lines.append(f"    rules: {[yq(x) for x in t['rules']]}".replace("'", '"'))

    out = Path(args.out) if args.out \
        else PROJECT_ROOT / "artifacts" / "lexicon-drafts" / f"{slug(code)}.lexicon.yml"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"черновик лексикона: {out} | терминов-биомаркеров: {len(terms)}")


if __name__ == "__main__":
    main()

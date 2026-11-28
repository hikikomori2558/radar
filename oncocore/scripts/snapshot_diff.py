#!/usr/bin/env python3
"""Дифф-отчёт между двумя снапшотами знаний OncoCore (фаза P6).

Показывает: смену KB, добавленные/удалённые мишени, добавленные/изменённые/
удалённые факты (по key, сравнение status+value), изменение числа правил.
Выход: человекочитаемый текст (или JSON при --json). Exit code всегда 0 —
это отчётный инструмент, не гейт.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def load(p: str) -> dict:
    return json.loads(Path(p).read_text(encoding="utf-8"))


def fact_sig(f: dict) -> tuple:
    return (f.get("status"), json.dumps(f.get("value"), sort_keys=True,
                                        ensure_ascii=False, default=str))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", required=True)
    ap.add_argument("--new", required=True)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    a, b = load(args.old), load(args.new)
    report: dict = {"snapshot_id": [a.get("snapshot_id"), b.get("snapshot_id")],
                    "kb_version": [a.get("tool", {}).get("kb_version"),
                                   b.get("tool", {}).get("kb_version")],
                    "targets_added": [], "targets_removed": [],
                    "facts_added": [], "facts_removed": [], "facts_changed": [],
                    "resistance_rules": [len(a.get("resistance_rules", [])),
                                         len(b.get("resistance_rules", []))],
                    "biomarkers": [len(a.get("biomarkers", [])),
                                   len(b.get("biomarkers", []))]}

    ta, tb = a.get("targets", {}), b.get("targets", {})
    report["targets_added"] = sorted(set(tb) - set(ta))
    report["targets_removed"] = sorted(set(ta) - set(tb))
    for gene in report["targets_added"]:  # факты новой мишени — тоже «добавлено»
        for f in tb[gene]["facts"]:
            report["facts_added"].append(f"{gene}.{f['key']}")
    for gene in report["targets_removed"]:
        for f in ta[gene]["facts"]:
            report["facts_removed"].append(f"{gene}.{f['key']}")
    for gene in sorted(set(ta) & set(tb)):
        fa = {f["key"]: fact_sig(f) for f in ta[gene]["facts"]}
        fb = {f["key"]: fact_sig(f) for f in tb[gene]["facts"]}
        for k in sorted(set(fb) - set(fa)):
            report["facts_added"].append(f"{gene}.{k}")
        for k in sorted(set(fa) - set(fb)):
            report["facts_removed"].append(f"{gene}.{k}")
        for k in sorted(set(fa) & set(fb)):
            if fa[k] != fb[k]:
                report["facts_changed"].append(f"{gene}.{k}")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    print(f"snapshot: {report['snapshot_id'][0][:12]}… -> {report['snapshot_id'][1][:12]}…")
    print(f"KB: {report['kb_version'][0]} -> {report['kb_version'][1]}")
    print(f"мишени: +{len(report['targets_added'])} / -{len(report['targets_removed'])}"
          f" {report['targets_added'] or ''}{report['targets_removed'] or ''}")
    print(f"факты: добавлено {len(report['facts_added'])}, изменено "
          f"{len(report['facts_changed'])}, удалено {len(report['facts_removed'])}")
    for line in report["facts_changed"][:12]:
        print(f"  ~ {line}")
    if len(report["facts_changed"]) > 12:
        print(f"  … и ещё {len(report['facts_changed']) - 12}")
    print(f"правила КР: {report['resistance_rules'][0]} -> {report['resistance_rules'][1]}"
          f" | prevalence-записей: {report['biomarkers'][0]} -> {report['biomarkers'][1]}")


if __name__ == "__main__":
    main()

"""Проверка детерминизма (МП П9): одна и та же генерация дважды → одинаковые байты.

На Фазе 0 проверяется JSON Schema-экспорт (двойная генерация без записи на диск).
С Фазы 1 сюда входит прогон генератора фикстур и сравнение хэшей снимков.
"""

from __future__ import annotations

import hashlib
import json
import sys

from scripts.export_jsonschema import MODELS


def schema_fingerprint() -> dict[str, str]:
    out: dict[str, str] = {}
    for model in MODELS:
        schema = model.model_json_schema()
        schema["$id"] = f"https://radar.local/jsonschema/{model.__name__}.json"
        payload = json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True)
        out[model.__name__] = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return out


def main() -> int:
    first = schema_fingerprint()
    second = schema_fingerprint()  # та же генерация дважды, без seed — обязана совпасть
    if first != second:
        for k in sorted(first):
            if first[k] != second[k]:
                print(f"NONDETERMINISTIC: {k}")
        return 1
    print(f"determinism OK: {len(first)} schemas byte-identical across two runs")
    return 0


if __name__ == "__main__":
    sys.exit(main())

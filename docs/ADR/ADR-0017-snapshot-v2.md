# ADR-0017: Снапшот OncoCore v2 — контракт механизма и биомаркеров

Статус: принято · Дата: 2026-11-29 · Владелец: ARCHITECT · Основание: Волна W2 (MECHANISM_PLAN §4), N-1 (потеря match), issue #121

## Контекст

Снапшот v1 (ADR-0012) несёт `resistance_rules` как плоский дайджест: emitter
(`build_resistance_rules`) отбрасывает `match`-объекты — тип альтерации
(variant/fusion/CNV/flag), позиции, регекс — всё теряется (N-1). Для
биомаркерных листьев (M2), российской практики по когорте (M3) и флагов
резистентности (M5) нужны ПОЛНЫЕ нормализованные правила + словари
биомаркеров + распространённость. Читателей два (плагин enrich и будущий
шаг mechanism) — загрузчик обязан быть один.

## Решение

1. **`schema_version: "2.0"`**; эмиттер `--schema 2` (v1-путь байт-идентичен
   прежнему; дефолтный --out для v2 — отдельный файл
   `oncocore-snapshot-v2.json`; замена файлов не происходит).
2. **`rule_index[]`** — плоско, по правилу на запись, С match-объектом
   (глубокая копия, ключи не интерпретируются выборочно): `rule_id`, `scope`
   (agnostic|nosology), `cancer_type` (OncoTree или null), `icd10`,
   `gene_set[]` (из match.gene/genes/gene_in/partner_3p/5p/pair/any-ветвей;
   «BRCA1/2» → {BRCA1,BRCA2}; правило PRAD-HRD индексируется по genes),
   `alteration_class` (lof|variant|cnv|fusion|flag|**unknown** — неизвестный
   match.type НЕ коэрсится, ADR-0018; variant_or_cnv_lof → lof;
   hgvsp_regex/variant_or_flag/fusion_or_variant → ближайший смысл), `effect`
   (sensitivity|resistance), `therapy_class`, `drugs_ru[]` (МНН lower-case),
   `escat_tier`, `kr_ref`, `source_doc` (обязателен — иначе правило невалидно),
   `source_version`, `verified_by: {reviewer, date} | null`.
3. **`drug_index_ru{}`** — МНН lower/strip → {rule_ids, therapy_classes};
   ТОЛЬКО effect=sensitivity; комбинации «а + б» → составные МНН с
   note="combination"; «прогностический маркер» (sensitivity с пустыми
   drugs_ru, PRAD-ERG-fusion) — НЕ терапевтическая альтернатива
   (потребители M3 учитывают).
4. **`biomarker_vocab`** — KB-справочник (НЕ extractor-термины): genes
   (символ, aliases только «BRCA1/2» — не выдумывать; sets: HRD/MMR/POLE),
   alteration_classes, flags (msi_h/hrr/tmb_h — токены совпадают с ключами
   лексикона), patterns {lang, regex, token, polarity: positive|negative}
   — EN/RU («BRCA wild-type» — negative; «мутации BRCA1/2» — positive).
   Вторая копия regex'ов в radar/ запрещена (guard).
5. **`prevalence[]`** — только цитируемое: cancer_type, biomarker_token,
   population, value_low/value_high, kind (germline|somatic|any),
   source{citation,url,year}, status known|unknown; known без source —
   невалидно (ошибка схемы). В W2 — пусто.
6. **Один загрузчик** — `radar/mechanism/snapshot.py` (stdlib-only,
   принимает 1.0 и 2.0): И шаг mechanism, И плагин oncocore-facts (его
   собственный файл — шим; вендорированная копия — только для автономных
   тестов). Поправка к ADR-0012 §8 и ADR-0014 §8.
7. **Детерминизм** (П9): snapshot_id = sha256 канонического payload без
   generated_at (как v1); v2-ключи участвуют в хэше; `targets` v1 ≡ v2
   (байт-в-байт) — плагин не видит разницы.
8. **Лицензии** (D-16): в сдаваемый снапшот не попадает актив без ясной
   лицензии; COSMIC-вектора не эмиттируются (только hash-only запись с
   решением «excluded»).

## Последствия

- M2/M3/M5 получают различимые типы альтераций и словари; rule_index без
  match — невалиден схемой.
- Меньше потерь: rule_index НЕ выбрасывает None-поля (null сохраняется).
- Приёмка: `oncocore/tests/test_snapshot_v2.py` (детерминизм, схема,
  targets≡v1, match сохранён), `tests/mechanism/test_snapshot_loader.py`
  (v2 читается, индексы, паритет загрузчиков).

## Референсы

- `oncocore/schemas/oncocore-snapshot-v2.schema.json`, `oncocore/scripts/make_snapshot.py --schema 2`
- ADR-0012 (v1), ADR-0014 (enrich), ADR-0015 (классы фактов), MECHANISM_PLAN §4

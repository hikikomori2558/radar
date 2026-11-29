# Контракт enricher-плагинов (МП §8, issue #61)

Стык радара с внешним белковым/знаниевым модулем. Реализация плагинов — НЕ часть
радара (сейчас: `oncocore-facts`, автор — второй разработчик; см. ADR-0012/0014).

## Интерфейс

```python
# contracts/plugins.py — замороженный контракт
class EnrichmentFact(BaseModel):
    mol_id: str
    key: str                  # таксономия: "<ГЕН>.<факт>" от плагинов знаний
    value: Any; unit: str | None
    method: str; tool_version: str; computed_at: datetime
    provenance: list[Provenance]
    kind: Literal["COMPUTED", "EXTERNAL"]   # вычислено моделью ≠ факт из реестра

class CandidateEnricher(Protocol):
    name: str; version: str
    def applicable(self, mol) -> bool: ...   # duck-typed: mol.mol_id + mol.targets
    def enrich(self, mol) -> list[EnrichmentFact]: ...
```

## Правила (все — МП §8, проверены тестами)

1. **Загрузка** — entry-points группы `radar.plugins`; порядок детерминирован
   (сортировка по имени); встроенный `NoOpEnricher` всегда последний
   (`radar/plugins/loader.py::load_enrichers`).
2. **Деградация** — упавший entry-point или `enrich()` не валит пайплайн:
   `status=unavailable` + текст ошибки в артефакте шага; «данных нет» — легальный
   результат (`test_failing_plugin_is_unavailable_not_fatal`).
3. **COMPUTED отдельно** — факты не смешиваются с клиническими доказательствами:
   в досье отдельный блок «Возможности компании / технологическая
   осуществимость (COMPUTED)» с оговоркой о внешнем модуле.
4. **Решение не тронуто** — плагин структурно не может влиять на рекомендацию:
   шаг `enrich` не входит в deps `decide`; тест-гарантия — артефакт `decide`
   байт-идентичен с плагином и без (`tests/plugins/test_harness.py::
   test_decision_untouched_by_plugin`, сквозной — `test_oncocore_e2e.py`).
5. **Number-grounding (П7)** — каждое число факта в MD досье покрыто whitelist'ом
   (строки блока COMPUTED кладутся в факты как есть).
6. **Явные пути** — плагину передаются только аргументы, принятые его
   конструктором; путь снапшота знаний задаёт радар — от корня состояния
   (`RADAR_HOME`), не от текущего каталога.

## Сценарий интеграции нового плагина

1. Пакет с `[project.entry-points."radar.plugins"] <имя> = <module>:<Класс>`
   (пример: `oncocore-facts/pyproject.toml`); класс удовлетворяет Protocol.
2. Установка — extra `enrich` радара (`uv sync --extra enrich`).
3. Входы плагина попадают в ключ кэша шага `enrich`: состав (имя+версия+sha256
   исходников пакета) и снапшот знаний — см. ADR-0014; правка кода плагина без
   bump версии всё равно инвалидирует.
4. Факты с `value=None` (unavailable/unknown) в досье не рендерятся, но
   учитываются счётчиком `facts_unavailable`.
5. Права на состав/корректность/лицензии фактов — у владельца плагина; радар
   отвечает за корректное чтение и отображение (разделение обязанностей —
   ADR-0012).

"""Harvest-слой радара: сеть ТОЛЬКО здесь (ядро radar остаётся офлайн, LOCKED 1/3/10).

Пакет не входит в wheel ядра и не импортируется пайплайном. Содержит:
- ``store``   — content-addressed сырьё + состояние обхода (SQLite), без сети;
- ``config``  — YAML-конфиги с подстановкой ``${ENV}`` (секреты только из окружения);
- ``report``  — отчёт прогона: источники, страницы, ошибки, капчи, латентность;
- ``fetch``   — HTTP-клиент с rate-limit/retry/circuit breaker/прокси (следующий PR);
- ``proxy``   — ProxyPool с гео-маршрутизацией (следующий PR);
- ``captcha`` — интерфейс решателей CAPTCHA (следующий PR);
- ``browser`` — Camoufox-раннер для JS-страниц (PR H2).
"""

from __future__ import annotations

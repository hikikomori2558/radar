#!/usr/bin/env python3
"""Диагностика всех сломанных источников + попытки обхода."""
import asyncio
import ssl
import time

import httpx

SOURCES = [
    ("Europe PMC", "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
     {"query": "pembrolizumab", "format": "json", "pageSize": "1"}, 30.0),
    ("jRCT (Япония)", "https://rctportal.niph.go.jp/en/result", None, 15.0),
    ("jRCT (Япония, /detail)", "https://rctportal.niph.go.jp/en/detail?trial_id=jRCT2031220456", None, 15.0),
    ("ГРЛС (HTTP)", "http://grls.rosminzdrav.ru/", None, 15.0),
    ("ГРЛС (HTTPS)", "https://grls.rosminzdrav.ru/", None, 15.0),
    ("ГРЛС (old URL)", "http://grls.rosminzdrav.ru/GRLS.aspx", None, 15.0),
    ("CDE (Китай, IP)", "https://114.255.253.25/", None, 10.0),
    ("NMPA (Китай)", "https://www.nmpa.gov.cn/", None, 10.0),
]

async def try_source(name, url, params, timeout, client, ssl_ctx=None):
    t0 = time.monotonic()
    try:
        kwargs = {"timeout": timeout}
        if params:
            kwargs["params"] = params
        if ssl_ctx:
            kwargs["verify"] = ssl_ctx
        r = await client.get(url, follow_redirects=True, **kwargs)
        dt = int((time.monotonic() - t0) * 1000)
        body = r.text[:100] if r.text else "(empty)"
        print(f"  ✓ {name:35s} HTTP {r.status_code} ({dt}ms) {len(r.content)}b | {body[:60]}")
        return True
    except Exception as e:
        dt = int((time.monotonic() - t0) * 1000)
        print(f"  ✗ {name:35s} {type(e).__name__}: {str(e)[:80]} ({dt}ms)")
        return False

async def main():
    # Тест 1: обычный клиент
    print("=== Обычный httpx client ===")
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True,
                                 headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}) as c:
        for name, url, params, timeout in SOURCES[:4]:
            await try_source(name, url, params, timeout, c)

    # Тест 2: с ослабленным SSL (для jRCT)
    print("\n=== С ослабленным SSL ===")
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True,
                                 verify=ctx,
                                 headers={"User-Agent": "Mozilla/5.0"}) as c:
        for name, url, params, timeout in SOURCES[4:7]:
            await try_source(name, url, params, timeout, c, ssl_ctx=ctx)

    # Тест 3: с длинным таймаутом (Europe PMC)
    print("\n=== С таймаутом 30с (Europe PMC) ===")
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True,
                                 headers={"User-Agent": "OncoCoreRadar/1.0"}) as c:
        await try_source("Europe PMC (30s)", SOURCES[0][1], SOURCES[0][2], 30.0, c)

asyncio.run(main())

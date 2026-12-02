#!/usr/bin/env python3
"""Debug CT.gov query with term."""
import asyncio
import httpx

async def main():
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as c:
        # Тест 1: без query (работает)
        r1 = await c.get("https://clinicaltrials.gov/api/v2/studies",
                         params={"pageSize": "3", "format": "json"})
        print(f"без query: {r1.status_code} | {r1.text[:80]}")

        # Тест 2: с query.term
        r2 = await c.get("https://clinicaltrials.gov/api/v2/studies",
                         params={"query.term": "saruparib", "pageSize": "3",
                                 "format": "json"})
        print(f"query.term: {r2.status_code} | ct: {r2.headers.get('content-type','?')} | {r2.text[:80]}")

        # Тест 3: URL-encoded вручную
        r3 = await c.get("https://clinicaltrials.gov/api/v2/studies?query.term=saruparib&pageSize=3&format=json")
        print(f"manual URL: {r3.status_code} | {r3.text[:80]}")

        # Тест 4: query.cond
        r4 = await c.get("https://clinicaltrials.gov/api/v2/studies",
                         params={"query.cond": "prostate cancer", "pageSize": "3",
                                 "format": "json"})
        print(f"query.cond: {r4.status_code} | {r4.text[:80]}")

asyncio.run(main())

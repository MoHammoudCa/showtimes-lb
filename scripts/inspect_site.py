"""Open a JavaScript-rendered site in a normal headless browser and note where its data comes from.

For each page it saves the rendered text and a list of the JSON/API requests the page made,
so we can tell whether a scraper should read an API or the rendered HTML.

    python scripts/inspect_site.py metropolis https://metropoliscinema.net/page/showingNow/ ...
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

name, urls = sys.argv[1], sys.argv[2:]
out = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / name
out.mkdir(parents=True, exist_ok=True)
report = []

with sync_playwright() as p:
    browser = p.chromium.launch()
    for i, url in enumerate(urls, 1):
        page = browser.new_page()
        calls = []

        def on_response(resp, calls=calls):
            kind = resp.request.resource_type
            ctype = resp.headers.get("content-type", "")
            if kind in ("xhr", "fetch") or "json" in ctype:
                entry = {"url": resp.url, "status": resp.status, "type": kind, "content_type": ctype}
                try:
                    if "json" in ctype:
                        entry["sample"] = resp.text()[:4000]
                except Exception:
                    pass
                calls.append(entry)

        page.on("response", on_response)
        try:
            page.goto(url, wait_until="networkidle", timeout=45000)
        except Exception as e:
            report.append({"url": url, "error": str(e)[:300]})
            page.close()
            continue
        slug = f"page_{i}"
        (out / f"{slug}.html").write_text(page.content())
        # the same URL fetched without a browser: tells us if the server sends the data ready-made
        try:
            import urllib.request
            req = urllib.request.Request(url, headers={"User-Agent": "Showtimes.lb (personal showtimes guide)"})
            raw = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
            (out / f"{slug}.raw.html").write_text(raw)
        except Exception as e:
            print(f"   raw fetch failed: {e}")
        (out / f"{slug}.txt").write_text(page.inner_text("body"))
        report.append({"url": url, "final_url": page.url, "title": page.title(), "saved_as": slug, "api_calls": calls})
        print(f"{url} -> {len(calls)} data requests")
        for c in calls:
            print(f"   {c['status']} {c['type']:<6} {c['url'][:150]}")
        page.close()
    browser.close()

(out / "_inspect_report.json").write_text(json.dumps(report, indent=1))

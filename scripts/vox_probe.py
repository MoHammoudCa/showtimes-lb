"""Work out what VOX blocks when we come from a cloud server.

Tries, in order, and prints one line per test:
  1. DNS + raw TCP/TLS connect     -> does the network let us in at all?
  2. plain httpx (what the scraper uses)
  3. curl_cffi pretending to be Chrome (same TLS fingerprint as a real browser)
  4. a real headless Chromium via Playwright
"""

from __future__ import annotations

import json
import socket
import ssl
import sys
import time
from pathlib import Path

HOST = "lbn.voxcinemas.com"
URL = f"https://{HOST}/showtimes"
OUT = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "vox"
results = []


def log(test, ok, detail):
    results.append({"test": test, "ok": ok, "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {test:<22} {detail}", flush=True)


def timed(fn):
    t = time.monotonic()
    try:
        return fn(), round(time.monotonic() - t, 1), None
    except Exception as e:
        return None, round(time.monotonic() - t, 1), f"{type(e).__name__}: {e}"[:200]


# 1. network level
ips, secs, err = timed(lambda: sorted({a[4][0] for a in socket.getaddrinfo(HOST, 443)}))
log("dns", bool(ips), f"{ips} ({secs}s)" if ips else err)
if ips:
    def tls():
        with socket.create_connection((HOST, 443), timeout=15) as s:
            with ssl.create_default_context().wrap_socket(s, server_hostname=HOST) as t:
                return t.version()
    v, secs, err = timed(tls)
    log("tcp+tls handshake", bool(v), f"{v} in {secs}s" if v else f"{err} after {secs}s")

# 2. plain httpx
try:
    import httpx
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    r, secs, err = timed(lambda: httpx.get(URL, headers=headers, timeout=25, follow_redirects=True))
    log("httpx", bool(r and r.status_code == 200 and "showtime" in r.text.lower()),
        f"HTTP {r.status_code}, {len(r.text)} chars in {secs}s" if r else f"{err} after {secs}s")
except ImportError:
    log("httpx", False, "not installed")

# 3. browser TLS fingerprint without a browser
try:
    from curl_cffi import requests as cffi
    r, secs, err = timed(lambda: cffi.get(URL, impersonate="chrome", timeout=25))
    ok = bool(r and r.status_code == 200 and "showtime" in r.text.lower())
    log("curl_cffi (chrome)", ok, f"HTTP {r.status_code}, {len(r.text)} chars in {secs}s" if r else f"{err} after {secs}s")
    if ok:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "probe_cffi.html").write_text(r.text)
except ImportError:
    log("curl_cffi (chrome)", False, "not installed")

# 4. real headless Chromium
try:
    from playwright.sync_api import sync_playwright

    def browse():
        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page(locale="en-US", timezone_id="Asia/Beirut")
            resp = page.goto(URL, timeout=45000, wait_until="domcontentloaded")
            html = page.content()
            articles = page.locator("main article").count()
            b.close()
            return resp.status if resp else None, html, articles
    res, secs, err = timed(browse)
    if res:
        status, html, articles = res
        ok = articles > 0
        log("headless chromium", ok, f"HTTP {status}, {articles} films, {len(html)} chars in {secs}s")
        if ok:
            OUT.mkdir(parents=True, exist_ok=True)
            (OUT / "probe_chromium.html").write_text(html)
    else:
        log("headless chromium", False, f"{err} after {secs}s")
except ImportError:
    log("headless chromium", False, "not installed")

# where are we?
try:
    import httpx
    info = httpx.get("https://ipinfo.io/json", timeout=10).json()
    print(f"\nRunner: {info.get('ip')} {info.get('city')}, {info.get('country')} ({info.get('org')})")
except Exception:
    pass

OUT.mkdir(parents=True, exist_ok=True)
(OUT / "_probe_report.json").write_text(json.dumps(results, indent=1))
sys.exit(0)

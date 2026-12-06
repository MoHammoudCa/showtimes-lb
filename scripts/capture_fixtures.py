"""Download sample pages from every cinema site into tests/fixtures/.

Runs in GitHub Actions (or on your Mac) so the scrapers can be written and tested against
real pages. It also records the HTTP status of each request in tests/fixtures/_report.json,
which tells us quickly whether a site blocks cloud servers.

    python scripts/capture_fixtures.py
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin

import httpx

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "fixtures"

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

tomorrow = (date.today() + timedelta(days=1))

PAGES = {
    "vox": [
        ("showtimes_today", "https://lbn.voxcinemas.com/showtimes"),
        ("showtimes_tomorrow", f"https://lbn.voxcinemas.com/showtimes?d={tomorrow:%Y%m%d}"),
        ("coming_soon", "https://lbn.voxcinemas.com/movies/comingsoon"),
        ("whats_on", "https://lbn.voxcinemas.com/movies/whatson"),
    ],
    "grand": [
        ("home", "https://leb.grandcinemasme.com/en"),
        ("soon_1", "https://leb.grandcinemasme.com/movie/the-exorcist-martyrs/en"),
        ("soon_2", "https://leb.grandcinemasme.com/movie/dune-part-three/en"),
    ],
    "cinemacity": [
        ("schedules", "https://www.cinemacitybeirut.com/en/schedules-cinemacity"),
        ("upcoming", "https://www.cinemacitybeirut.com/en/upcoming"),
        ("now_showing", "https://www.cinemacitybeirut.com/en/now-showing"),
    ],
    "cinemall": [
        ("home", "https://cine-mall.com/"),
        ("movies", "https://cine-mall.com/movies"),
        ("coming_soon", "https://cine-mall.com/movies/coming-soon"),
        ("app_js", "https://cine-mall.com/js/app.js"),
        ("v_probe_id", "https://www.cine-mall.com/v.php?id=0010003275"),
        ("v_probe_film", "https://www.cine-mall.com/v.php?film=0010003275"),
        ("v_probe_bare", "https://www.cine-mall.com/v.php"),
    ],
    "empire": [
        ("home", "https://www.empire.com.lb/"),
        ("home_bare", "https://empire.com.lb/"),
    ],
}

# follow-up links worth saving: (chain, source page, regex for hrefs, how many)
FOLLOW = [
    ("grand", "home", r'href="(/movie/[^"]+)"', 4),
    ("cinemall", "home", r'href="(https?://cine-mall\.com/ticket/[^"]+)"', 3),
    ("empire", "home", r'href="([^"]*(?:movie|showtime|schedule|film)[^"]*)"', 4),
]


def save(client: httpx.Client, chain: str, name: str, url: str, report: list) -> str | None:
    entry = {"chain": chain, "name": name, "url": url}
    try:
        r = client.get(url)
        entry.update(status=r.status_code, final_url=str(r.url), bytes=len(r.content),
                     content_type=r.headers.get("content-type", ""))
        ext = "json" if "json" in entry["content_type"] else "html"
        path = OUT / chain / f"{name}.{ext}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(r.content)
        print(f"{r.status_code} {len(r.content):>9,} B  {chain}/{name}  {r.url}")
        report.append(entry)
        return r.text
    except Exception as e:
        entry["error"] = f"{type(e).__name__}: {e}"
        print(f"ERR  {chain}/{name}  {url}  {entry['error']}")
        report.append(entry)
        return None


def main() -> int:
    report: list[dict] = []
    bodies: dict[tuple[str, str], tuple[str, str]] = {}
    with httpx.Client(headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"},
                      timeout=40, follow_redirects=True) as client:
        for chain, pages in PAGES.items():
            for name, url in pages:
                body = save(client, chain, name, url, report)
                if body:
                    bodies[(chain, name)] = (url, body)

        for chain, source, pattern, limit in FOLLOW:
            if (chain, source) not in bodies:
                continue
            base, body = bodies[(chain, source)]
            seen = []
            for href in re.findall(pattern, body):
                full = urljoin(base, href)
                if full not in seen:
                    seen.append(full)
            for i, url in enumerate(seen[:limit], 1):
                save(client, chain, f"follow_{i}", url, report)

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "_report.json").write_text(json.dumps({
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "pages": report,
    }, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

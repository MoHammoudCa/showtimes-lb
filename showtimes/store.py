"""Reading and writing the JSON files under data/.

The one rule that matters: a chain's raw file is only replaced by a scrape that looks healthy.
A scrape that suddenly finds nothing (site redesign, block page, outage) keeps yesterday's data live
and gets logged as "suspicious" instead.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from . import BEIRUT, DATA_DIR, RAW_DIR
from .models import ScrapeResult

RUNS_FILE = DATA_DIR / "runs.json"
FILMS_FILE = DATA_DIR / "films.json"
MAX_RUNS_KEPT = 300

# a new scrape must find at least this share of the shows the previous one still had in the future
MIN_RATIO = 0.3
# below this many shows we don't apply the ratio check (small cinemas legitimately swing a lot)
RATIO_FLOOR = 10


def _read_json(path: Path, default):
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    tmp.replace(path)


def raw_path(chain: str) -> Path:
    return RAW_DIR / f"{chain}.json"


def load_raw(chain: str) -> ScrapeResult | None:
    data = _read_json(raw_path(chain), None)
    return ScrapeResult.from_dict(data) if data else None


def load_all_raw() -> dict[str, ScrapeResult]:
    out = {}
    for p in sorted(RAW_DIR.glob("*.json")):
        res = load_raw(p.stem)
        if res:
            out[p.stem] = res
    return out


def judge(new: ScrapeResult, old: ScrapeResult | None, now: datetime | None = None) -> tuple[str, str]:
    """Return (status, reason). status is "ok" or "suspicious"."""
    now = now or datetime.now(BEIRUT)
    found = len(new.showtimes)
    if found == 0 and not new.coming_soon:
        return "suspicious", "scrape returned nothing at all"
    if old is None:
        return ("ok", "first scrape") if found else ("suspicious", "no showtimes on first scrape")
    still_upcoming = sum(1 for s in old.showtimes if s.starts_at > now)
    if found == 0 and still_upcoming > 0:
        return "suspicious", f"0 showtimes, previous data still had {still_upcoming} upcoming"
    if still_upcoming >= RATIO_FLOOR and found < MIN_RATIO * still_upcoming:
        return "suspicious", f"only {found} showtimes vs {still_upcoming} still upcoming from last scrape"
    return "ok", ""


def save_result(result: ScrapeResult, force: bool = False) -> tuple[str, str]:
    """Write a chain's scrape if it passes the safety check. Returns (status, reason)."""
    old = load_raw(result.chain)
    status, reason = judge(result, old)
    if status == "ok" or force:
        _write_json(raw_path(result.chain), result.to_dict())
    log_run(result.chain, status if not force else "forced", len(result.showtimes),
            len(result.coming_soon), reason, result.ran_on, result.warnings)
    return status, reason


def log_run(chain: str, status: str, shows: int, coming: int, note: str, ran_on: str,
            warnings: list[str] | None = None) -> None:
    runs = _read_json(RUNS_FILE, [])
    runs.append({
        "chain": chain,
        "at": datetime.now(BEIRUT).isoformat(timespec="seconds"),
        "status": status,
        "showtimes": shows,
        "coming_soon": coming,
        "note": note,
        "ran_on": ran_on,
        "warnings": (warnings or [])[:10],
    })
    _write_json(RUNS_FILE, runs[-MAX_RUNS_KEPT:])


def load_runs() -> list[dict]:
    return _read_json(RUNS_FILE, [])


def last_good_run(chain: str) -> datetime | None:
    for r in reversed(load_runs()):
        if r["chain"] == chain and r["status"] in ("ok", "forced"):
            return datetime.fromisoformat(r["at"])
    return None


def stale_chains(chains: list[str], max_age_hours: float = 26) -> list[str]:
    now = datetime.now(BEIRUT)
    out = []
    for c in chains:
        last = last_good_run(c)
        if last is None or now - last > timedelta(hours=max_age_hours):
            out.append(c)
    return out


def load_films() -> dict[str, dict]:
    return _read_json(FILMS_FILE, {})


def save_films(films: dict[str, dict]) -> None:
    _write_json(FILMS_FILE, dict(sorted(films.items())))

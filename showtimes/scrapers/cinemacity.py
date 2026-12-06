"""Cinemacity Beirut Souks.

Their site is Next.js. The schedules page ships the whole schedule (about three weeks) as React
Server Component data inside `self.__next_f.push([1, "..."])` script tags. We decode those chunks,
find the row that holds the schedule, and read the movie/screen/show objects directly. That's much
sturdier than scraping their markup, which has one block per screen per film.

Coming soon comes from the rendered /en/upcoming page ("Releasing Thu Dec 10" cards).
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urljoin, urlparse

from selectolax.lexbor import LexborHTMLParser

from .. import BEIRUT
from ..config import cinema_by_source_name, cinemas_for_chain, normalise_format
from ..models import ComingSoon, ScrapeResult, Showtime
from .base import Scraper

BASE = "https://www.cinemacitybeirut.com"
API = "https://api.cinemacitybeirut.com"
PUSH = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
ROW_SPLIT = re.compile(r"\n(?=[0-9a-f]{1,5}:)")
RELEASING = re.compile(r"releasing\s+(?:\w{3}\s+)?([A-Za-z]{3})\s+(\d{1,2})", re.I)


def decode_rsc(html: str) -> str:
    return "".join(json.loads(chunk) for chunk in PUSH.findall(html))


def find_schedule(html: str) -> list[dict]:
    """Return the list of movie objects (each with screens -> shows) from the schedules page."""
    payload = decode_rsc(html)
    for row in ROW_SPLIT.split(payload):
        if "ss_start_date_time" not in row:
            continue
        _, _, body = row.partition(":")
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            continue
        stack = [data]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                movies = x.get("movies")
                if isinstance(movies, list) and movies and isinstance(movies[0], dict) and "screens" in movies[0]:
                    return movies
                stack.extend(x.values())
            elif isinstance(x, list):
                stack.extend(x)
    return []


def _poster(movie: dict, show: dict | None = None) -> str | None:
    candidates = []
    for p in movie.get("movie_poster") or []:
        if isinstance(p, dict):
            candidates += [p.get("mp_poster_url"), p.get("original_mp_poster_url")]
    if show:
        candidates += [show.get("md_thumbnail_url"), show.get("original_md_thumbnail_url")]
    for p in candidates:
        if isinstance(p, str) and p:
            return p if p.startswith("http") else API + p
    return None


def _genres(movie: dict) -> list[str]:
    out = []
    for g in movie.get("genres") or []:
        name = (g.get("g_name") or g.get("genre_name") or g.get("name")) if isinstance(g, dict) else g
        if isinstance(name, str) and name.strip():
            out.append(name.strip().title())
    return out


def _language(screen: dict, show: dict) -> str | None:
    iso = (show.get("movie_lang_iso_2") or screen.get("movie_lang_iso_2") or "").upper()
    return {"EN": "EN", "AR": "AR", "FR": "FR", "RU": "RU"}.get(iso, iso or None)


def parse_schedule(html: str) -> tuple[list[Showtime], list[str]]:
    warnings: list[str] = []
    movies = find_schedule(html)
    if not movies:
        return [], ["could not find schedule data in the Cinemacity page (site changed?)"]

    default_cinema = cinemas_for_chain("cinemacity")[0]
    shows: list[Showtime] = []
    seen = set()
    for movie in movies:
        title = " ".join((movie.get("original_movie_title") or movie.get("movie_title") or "").split())
        if not title:
            continue
        for screen in movie.get("screens") or []:
            screen_name = (screen.get("screen_name") or "").strip()
            screen_type = (screen.get("screen_type_name") or "").strip()
            raw_format = screen_name if "vip" in screen_name.lower() else (screen_type or "Standard")
            cinema = cinema_by_source_name("cinemacity", screen.get("cinema_name") or "") or default_cinema
            for day in screen.get("shows") or []:
                for show in day.get("shows") or []:
                    ts = show.get("ss_start_date_time") or show.get("ss_actual_start_date_time")
                    if not ts or show.get("ss_is_active", "Y") != "Y" or show.get("is_private_event") == "Y":
                        continue
                    starts = datetime.fromtimestamp(ts / 1000, tz=timezone.utc).astimezone(BEIRUT)
                    ss_id = show.get("ss_id")
                    key = (ss_id, starts)
                    if key in seen:
                        continue
                    seen.add(key)
                    total = show.get("screen_total_seats") or 0
                    booked = show.get("booked_seats") or 0
                    md_id = show.get("movie_details_id") or show.get("md_id")
                    shows.append(Showtime(
                        cinema=cinema.slug,
                        raw_title=title,
                        starts_at=starts,
                        raw_format=raw_format,
                        format=normalise_format(raw_format),
                        language=_language(screen, show),
                        booking_url=f"{BASE}/en/seats/{ss_id}/{md_id}/{show.get('screen_id')}" if ss_id and md_id else None,
                        sold_out=bool(total and booked >= total),
                        seats_left=max(total - booked, 0) if total else None,
                        runtime=movie.get("runtime") or None,
                        age_rating=movie.get("rating") or None,
                        poster_url=_poster(movie, show),
                        source_url=f"{BASE}/en/schedules-cinemacity",
                    ))
    return shows, warnings


def _release_date(text: str, today: date) -> date | None:
    m = RELEASING.search(text)
    if not m:
        return None
    month = datetime.strptime(m.group(1).title(), "%b").month
    day = int(m.group(2))
    for year in (today.year, today.year + 1):
        try:
            d = date(year, month, day)
        except ValueError:
            continue
        if d >= today - timedelta(days=60):
            return d
    return None


def _unwrap_image(src: str | None) -> str | None:
    """Their Next.js image proxy wraps the real URL: /_next/image?url=https%3A%2F%2Fapi...&w=1080"""
    if not src:
        return None
    if "/_next/image" in src:
        real = parse_qs(urlparse(src).query).get("url", [None])[0]
        return real if real and real.startswith("http") else None
    return urljoin(BASE, src)


def parse_upcoming(html: str, today: date | None = None) -> list[ComingSoon]:
    today = today or datetime.now(BEIRUT).date()
    tree = LexborHTMLParser(html)
    out, seen = [], set()
    for card in tree.css("a[href*='/movie-details/']"):
        img = card.css_first("img")
        title_node = card.css_first("p")
        title = " ".join((title_node.text() if title_node else (img.attributes.get("alt") if img else "") or "").split())
        title = re.sub(r"\s+lebanese film$", "", title, flags=re.I)
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        badge = card.css_first("div")
        genres = [p.text(strip=True).lstrip("•").strip() for p in card.css("p") if p.text(strip=True).startswith("•")]
        out.append(ComingSoon(
            chain="cinemacity",
            raw_title=title,
            release_date=_release_date(badge.text() if badge else "", today),
            poster_url=_unwrap_image(img.attributes.get("src")) if img else None,
            source_url=urljoin(BASE, card.attributes.get("href", "")),
            genres=[g for g in genres if g],
        ))
    return out


class CinemacityScraper(Scraper):
    chain = "cinemacity"

    def fetch(self) -> ScrapeResult:
        result = ScrapeResult(chain=self.chain)
        html = self.fetcher.get(f"{BASE}/en/schedules-cinemacity").text
        shows, warnings = parse_schedule(html)
        result.showtimes, result.warnings = shows, warnings
        try:
            upcoming = self.fetcher.get(f"{BASE}/en/upcoming").text
            showing = {s.raw_title.lower() for s in shows}
            result.coming_soon = [c for c in parse_upcoming(upcoming) if c.raw_title.lower() not in showing]
        except Exception as e:
            result.warnings.append(f"upcoming page failed: {e}")
        return result

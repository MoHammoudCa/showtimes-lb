"""CineMall Dbayeh.

The site lists films at /movies (now showing) and /movies/coming-soon (grouped under release-date
headings). Each /ticket/<slug> page carries the film's Vista id in `data-vista-id`, and their own
JavaScript then asks a small proxy for the sessions:

    https://www.cine-mall.com/v.php?function=sessionList&movieId=<vista id>
    -> {"Sun": [{"sessionId": "249902", "sessionTime": "2026-12-06T15:10:00+02:00",
                 "cinema": "Cinema 6", "seatsAvailable": "119"}, ...], "Mon": [...]}

We call the same proxy.
"""

from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser

from .. import BEIRUT
from ..config import cinemas_for_chain, normalise_format
from ..models import ComingSoon, ScrapeResult, Showtime
from .base import Scraper

BASE = "https://cine-mall.com"
SESSIONS = "https://www.cine-mall.com/v.php"
HOURS_MINS = re.compile(r"(?:(\d+)\s*h)?\s*(?:(\d+)\s*min)?", re.I)


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())


def ticket_links(html: str) -> list[str]:
    tree = LexborHTMLParser(html)
    out = []
    for a in tree.css("a[href*='/ticket/']"):
        href = a.attributes.get("href", "")
        if href and href not in out:
            out.append(href)
    return out


def parse_ticket_page(html: str, url: str) -> dict:
    tree = LexborHTMLParser(html)
    title_node = tree.css_first("h1")
    section = tree.css_first("[data-vista-id]")
    details = {}
    for row in tree.css("dl div"):
        dt, dd = row.css_first("dt"), row.css_first("dd")
        if dt and dd:
            details[_clean(dt.text()).lower()] = _clean(dd.text())
    runtime = None
    if details.get("runtime"):
        m = HOURS_MINS.search(details["runtime"])
        if m and (m.group(1) or m.group(2)):
            runtime = int(m.group(1) or 0) * 60 + int(m.group(2) or 0)
    release = None
    if details.get("release date"):
        try:
            release = datetime.strptime(details["release date"], "%d %b, %Y").date()
        except ValueError:
            pass
    rating = details.get("rating", "").replace(" ", "") or None
    poster = None
    for img in tree.css("img"):
        src = img.attributes.get("src") or ""
        if "/images/movies/" in src:
            poster = src
            break
    return {
        "url": url,
        "title": _clean(title_node.text()) if title_node else "",
        "vista_id": section.attributes.get("data-vista-id") if section else None,
        "runtime": runtime,
        "rating": rating,
        "release_date": release,
        "poster": urljoin(BASE, poster) if poster else None,
    }


def parse_sessions(data: dict | list, movie: dict, cinema_slug: str, now: datetime | None = None) -> list[Showtime]:
    now = now or datetime.now(BEIRUT)
    if not isinstance(data, dict):
        return []
    shows = []
    for sessions in data.values():
        for s in sessions if isinstance(sessions, list) else []:
            when = s.get("sessionTime")
            if not when:
                continue
            starts = datetime.fromisoformat(when).astimezone(BEIRUT)
            hall = _clean(s.get("cinema")) or "Standard"
            seats = str(s.get("seatsAvailable") or "").strip()
            seats_left = int(seats) if seats.isdigit() else None
            shows.append(Showtime(
                cinema=cinema_slug,
                raw_title=movie["title"],
                starts_at=starts,
                raw_format=hall,
                format=normalise_format(hall),
                booking_url=movie["url"],
                sold_out=seats_left == 0 and starts > now,
                seats_left=seats_left,
                runtime=movie.get("runtime"),
                age_rating=movie.get("rating"),
                poster_url=movie.get("poster"),
                source_url=movie["url"],
            ))
    return shows


def parse_coming_soon_listing(html: str) -> list[dict]:
    """Coming-soon page: films grouped under date headings like "Thursday, 17 December 2026"."""
    tree = LexborHTMLParser(html)
    out = []
    for group in tree.css(".movie-group"):
        heading = group.css_first(".movie-group__title")
        release = None
        if heading:
            try:
                release = datetime.strptime(_clean(heading.text()), "%A, %d %B %Y").date()
            except ValueError:
                release = None
        for card in group.css("a[href*='/ticket/']"):
            title = card.css_first(".movie-card__title")
            meta = card.css_first(".movie-card__meta")
            img = card.css_first("img")
            out.append({
                "url": card.attributes.get("href"),
                "title": _clean(title.text()) if title else "",
                "release_date": release,
                "genres": [g.strip() for g in _clean(meta.text()).split(",") if g.strip()] if meta else [],
                "poster": urljoin(BASE, img.attributes.get("src")) if img and img.attributes.get("src") else None,
            })
    return out


class CinemallScraper(Scraper):
    chain = "cinemall"

    def fetch(self) -> ScrapeResult:
        result = ScrapeResult(chain=self.chain)
        cinema = cinemas_for_chain(self.chain)[0]

        for url in ticket_links(self.fetcher.get(f"{BASE}/movies").text):
            try:
                movie = parse_ticket_page(self.fetcher.get(url).text, url)
            except Exception as e:
                result.warnings.append(f"{url}: {e}")
                continue
            if not movie["vista_id"]:
                continue
            try:
                data = self.fetcher.get_json(SESSIONS, params={"function": "sessionList", "movieId": movie["vista_id"]},
                                             headers={"Accept": "application/json"})
            except Exception as e:
                result.warnings.append(f"sessions for {movie['title']}: {e}")
                continue
            result.showtimes.extend(parse_sessions(data, movie, cinema.slug))

        try:
            showing = {s.raw_title.lower() for s in result.showtimes}
            for m in parse_coming_soon_listing(self.fetcher.get(f"{BASE}/movies/coming-soon").text):
                if m["title"] and m["title"].lower() not in showing:
                    result.coming_soon.append(ComingSoon(
                        chain=self.chain, raw_title=m["title"], release_date=m["release_date"],
                        poster_url=m["poster"], source_url=m["url"], genres=m["genres"],
                    ))
        except Exception as e:
            result.warnings.append(f"coming soon page failed: {e}")
        return result

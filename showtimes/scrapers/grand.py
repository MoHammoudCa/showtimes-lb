"""Grand Cinemas Lebanon (ABC Verdun, ABC Achrafieh, ABC Dbayeh, Las Salinas, The Spot Saida).

The home page lists Now Showing (#movies_1) and Coming Soon (#movies_2). Each movie page then has
one block per (date, branch, experience) with the times as buttons:

    <div class="row search-div">
      <div class="search-item"><div>Today</div></div>              <- or "2026-12-07"
      <div class="search-item ..."><div>Grand ABC Dbayeh</div></div>
      ...
      <a class="time-search-element" data-time="14:00" data-experience="STD"
         onclick="CheckUser(170749,'en','STD','0000000006')">

CheckUser(session, lang, experience, cinemaId) is what their site uses to build the booking link,
so we build the same link.

Seats left: the booking link lands on a public seat map where every seat is an image,
    <img id="1R4S8" src="/img/available_seat.png" ...>   or   src="/img/occupied_seat.png"
so we count the free ones, for sessions in the next SEATS_WINDOW only (one page per session).
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser

from .. import BEIRUT
from ..config import cinema_by_source_name, is_hidden_branch, normalise_format
from ..models import ComingSoon, ScrapeResult, Showtime
from .base import Scraper

BASE = "https://leb.grandcinemasme.com"
SEAT_IMG = re.compile(r'<img[^>]*\bid="\d+R\d+S\d+"[^>]*\bsrc="/img/(available|occupied)_seat\.png"', re.I)
SEATS_WINDOW = timedelta(hours=12)   # Grand is slow; shows further out rarely fill up
SESSION_IN_URL = re.compile(r"/(?:sponsor|select-seats|seats)/(\d+)/(\d+)/(\w+)")
CHECKUSER = re.compile(r"CheckUser\(\s*(\d+)\s*,\s*'(\w*)'\s*,\s*'([^']*)'\s*,\s*'(\d+)'")
TODAY_IN_PAGE = re.compile(r"date\s*=\s*'(\d{4}-\d{2}-\d{2})'")
RUNTIME = re.compile(r"(\d+)\s*mns?\b", re.I)


def _clean(text: str) -> str:
    return " ".join(text.split())


def parse_listing(html: str) -> tuple[list[dict], list[dict]]:
    """Home page -> (now_showing, coming_soon), each a list of {url, title, genres, runtime, rating, poster}."""
    tree = LexborHTMLParser(html)
    out = []
    for section in ("#movies_1", "#movies_2"):
        node = tree.css_first(section)
        movies = []
        seen = set()
        for card in node.css("div.movie") if node else []:
            link = card.css_first("a[href*='/movie/']")
            if not link:
                continue
            url = urljoin(BASE, link.attributes.get("href", ""))
            if url in seen:
                continue
            seen.add(url)
            title_node = card.css_first(".movie-hover-title")
            genre_node = card.css_first(".movie-hover-genre")
            rating_node = card.css_first(".overlaycircle")
            img = card.css_first("img")
            genre_text = _clean(genre_node.text()) if genre_node else ""
            rt = RUNTIME.search(genre_text)
            genres = [g.strip() for g in re.sub(RUNTIME, "", genre_text).split("|") if g.strip() and g.strip() != "mns"]
            poster = img.attributes.get("data-src") if img else None
            rating = _clean(rating_node.text()) if rating_node else None
            movies.append({
                "url": url,
                "title": _clean(title_node.text()) if title_node else "",
                "genres": genres,
                "runtime": int(rt.group(1)) if rt else None,
                "rating": None if rating in (None, "", "TBC") else rating,
                "poster": urljoin(BASE, poster) if poster else None,
            })
        out.append(movies)
    return out[0], out[1]


def parse_movie_page(html: str, movie: dict, today: date | None = None) -> tuple[list[Showtime], list[str]]:
    tree = LexborHTMLParser(html)
    warnings: list[str] = []
    m = TODAY_IN_PAGE.search(html)
    page_today = date.fromisoformat(m.group(1)) if m else (today or datetime.now(BEIRUT).date())

    title = movie["title"]
    is_gc = bool(re.search(r"\(\s*gc\s*\)", title, re.I))
    language = "AR" if re.search(r"\barabic\b", title, re.I) else None

    shows: list[Showtime] = []
    seen = set()
    for block in tree.css("div.search-div"):
        items = block.css(".search-item")
        if len(items) < 2:
            continue
        day_text = _clean(items[0].text())
        branch = _clean(items[1].text())
        try:
            day = page_today if day_text.lower() == "today" else date.fromisoformat(day_text)
        except ValueError:
            warnings.append(f"unreadable date {day_text!r} on {movie['url']}")
            continue
        cinema = cinema_by_source_name("grand", branch)
        if cinema is None:
            if not is_hidden_branch("grand", branch):
                warnings.append(f"unknown Grand branch {branch!r}")
            continue

        for a in block.css("a.time-search-element"):
            hhmm = a.attributes.get("data-time") or _clean(a.text())
            try:
                t = time.fromisoformat(hhmm)
            except ValueError:
                continue
            experience = (a.attributes.get("data-experience") or "").strip()
            booking = None
            cu = CHECKUSER.search(a.attributes.get("onclick") or "")
            if cu and experience.lower() != "offline":
                session, lang, attr, cinema_id = cu.groups()
                if attr:
                    booking = f"{BASE}/sponsor/{session}/{cinema_id}/{lang or 'en'}/{attr}/{day.isoformat()}"
                else:
                    booking = f"{BASE}/select-seats/{session}/{cinema_id}/{lang or 'en'}"   # as CheckUser() does
            raw_format = "Grand Class" if is_gc else (experience if experience and experience.lower() != "offline" else "STD")

            starts = datetime.combine(day, t, tzinfo=BEIRUT)
            # after-midnight shows are listed under the evening's date
            if t.hour < 5:
                starts += timedelta(days=1)
            key = (cinema.slug, starts, raw_format)
            if key in seen:
                continue
            seen.add(key)
            shows.append(Showtime(
                cinema=cinema.slug,
                raw_title=title,
                starts_at=starts,
                raw_format=raw_format,
                format=normalise_format(raw_format),
                language=language,
                booking_url=booking,
                runtime=movie.get("runtime"),
                age_rating=movie.get("rating"),
                poster_url=movie.get("poster"),
                source_url=movie["url"],
            ))
    return shows, warnings


def seat_map_url(booking_url: str) -> str | None:
    """The seat map itself. /sponsor/ links redirect there, sometimes taking seconds to do it."""
    m = SESSION_IN_URL.search(booking_url)
    return f"{BASE}/select-seats/{m.group(1)}/{m.group(2)}/{m.group(3)}" if m else None


def parse_seats_left(html: str) -> int | None:
    """Free seats on a Grand seat map, or None if the page has no seat map (session closed, error page)."""
    states = SEAT_IMG.findall(html)
    if not states:
        return None
    return sum(1 for s in states if s.lower() == "available")


class GrandScraper(Scraper):
    chain = "grand"

    def fetch(self) -> ScrapeResult:
        result = ScrapeResult(chain=self.chain)
        home = self.fetcher.get(f"{BASE}/en").text
        now_showing, coming = parse_listing(home)
        if not now_showing:
            result.warnings.append("no movies found on the Grand home page")

        for movie in now_showing:
            try:
                html = self.fetcher.get(movie["url"]).text
            except Exception as e:
                result.warnings.append(f"{movie['url']}: {e}")
                continue
            shows, warnings = parse_movie_page(html, movie)
            result.showtimes.extend(shows)
            result.warnings.extend(warnings)

        self.fill_seats(result)

        showing_titles = {m["title"].lower() for m in now_showing}
        for movie in coming:
            if movie["title"].lower() in showing_titles:
                continue
            result.coming_soon.append(ComingSoon(
                chain=self.chain,
                raw_title=movie["title"],
                poster_url=movie["poster"],
                source_url=movie["url"],
                runtime=movie["runtime"],
                genres=movie["genres"],
            ))
        return result

    def fill_seats(self, result: ScrapeResult, now: datetime | None = None) -> None:
        """Count free seats for sessions starting in the next SEATS_WINDOW. A map that fails to load just
        leaves that session without a count."""
        now = now or datetime.now(BEIRUT)
        soon = [s for s in result.showtimes
                if s.booking_url and seat_map_url(s.booking_url) and now < s.starts_at <= now + SEATS_WINDOW]
        failed = 0
        for s in soon:
            try:
                s.seats_left = parse_seats_left(self.fetcher.get(seat_map_url(s.booking_url)).text)
            except Exception:
                failed += 1
                continue
            if s.seats_left == 0:
                s.sold_out = True
        if failed:
            result.warnings.append(f"seat maps: {failed} of {len(soon)} didn't load")

"""VOX Cinemas, City Centre Beirut.

VOX hangs on plain HTTP clients coming from cloud servers, but answers a Chrome TLS fingerprint
(a GitHub runner probe got HTTP 200 that way, plain httpx timed out), so it is fetched through curl_cffi. The page is plain server-rendered HTML:

    /showtimes?d=YYYYMMDD     one page per day; the day picker lists every published date
    <article>
      <aside> <h2>Hexed</h2> <span>PG</span> <span>English</span> <span>110 min</span>
              <a href="/movies/hexed">Info</a> </aside>
      <div>   <h3>City Centre Beirut</h3>
              <ul><li><strong>Standard</strong>
                     <ul><li><a href="https://lbn.voxcinemas.com/booking/0008-411560">2:00pm</a></li>
                         <li><span>2:20pm</span></li>   <- no link: sold out / closed
              ...

Seats left: VOX only draws the seat map inside a booking, so for sessions in the next SEATS_WINDOW we
walk the guest flow the way a browser does, read the map, and abandon the booking:

    GET /booking/<session>             -> /booking/<id>/guest[/processing]   (poll ?json=1 until status 1)
    GET /booking/<id>/seats/fetch      -> /booking/<id>/seats/processing     (poll again)  -> /seats
         <td class="seat normal ..."><input type="checkbox" ...>             free
         <td class="seat sold ..."><input type="checkbox" disabled ...>      taken
    GET /booking/<id>/abandon          the site's own "Change Showtime"; nothing stays open

Seats are only held when the seat form is POSTed to /allocate, which we never do.
"""

from __future__ import annotations

import html as htmllib
import re
import time
from datetime import date, datetime, timedelta
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser

from .. import BEIRUT
from ..config import cinema_by_source_name, is_hidden_branch, normalise_format
from ..http import Fetcher
from ..models import ComingSoon, ScrapeResult, Showtime
from .base import Scraper

BASE = "https://lbn.voxcinemas.com"
TIME = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*([ap]m)\s*$", re.I)
DATE_PARAM = re.compile(r"[?&]d=(\d{8})")
RUNTIME = re.compile(r"(\d+)\s*min", re.I)
RATING = re.compile(r"^(G|PG|PG\d{1,2}|\d{1,2}\+|R\d*|TBC|E)$", re.I)
LANGS = {"english": "EN", "arabic": "AR", "french": "FR", "hindi": "HI", "turkish": "TR",
         "korean": "KO", "japanese": "JA", "spanish": "ES", "russian": "RU", "malayalam": "ML", "tamil": "TA"}
SEATS_WINDOW = timedelta(hours=12)
SEAT_CELL = re.compile(r'<td class="(seat\b[^"]*)"[^>]*>(.*?)</td>', re.S)
DATE_TEXT = re.compile(r"(\d{1,2})\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})")


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())


def parse_dates(html: str, today: date) -> list[date]:
    """Every date offered in the day picker, today included."""
    found = {today}
    for d in DATE_PARAM.findall(htmllib.unescape(html)):   # the live page writes ?d&#x3D;20261207
        try:
            found.add(datetime.strptime(d, "%Y%m%d").date())
        except ValueError:
            pass
    return sorted(x for x in found if x >= today)


def _parse_time(text: str, day: date) -> datetime | None:
    m = TIME.match(text)
    if not m:
        return None
    h, minute, ampm = int(m.group(1)), int(m.group(2)), m.group(3).lower()
    h = h % 12 + (12 if ampm == "pm" else 0)
    dt = datetime(day.year, day.month, day.day, h, minute, tzinfo=BEIRUT)
    if h < 5:   # 12:30am belongs to the night of `day`
        dt += timedelta(days=1)
    return dt


def parse_day(html: str, day: date, now: datetime | None = None) -> tuple[list[Showtime], list[str]]:
    now = now or datetime.now(BEIRUT)
    tree = LexborHTMLParser(html)
    shows: list[Showtime] = []
    warnings: list[str] = []

    for article in tree.css("main article"):
        title_node = article.css_first("h2")
        if not title_node:
            continue
        title = _clean(title_node.text())
        info = article.css_first("a[href*='/movies/']")
        movie_url = urljoin(BASE, info.attributes["href"]) if info else None

        meta_box = title_node.parent
        rating = language = None
        runtime = None
        for el in meta_box.css("span, div, p, small, li") if meta_box else []:
            if any(child.tag != "-text" for child in el.iter(include_text=True)):
                continue
            txt = _clean(el.text())
            if not txt:
                continue
            if RUNTIME.fullmatch(txt):
                runtime = int(RUNTIME.match(txt).group(1))
            elif txt.lower() in LANGS:
                language = LANGS[txt.lower()]
            elif RATING.match(txt) and rating is None:
                rating = txt.upper()

        # the showtimes page only has wide hero images; real posters come from TMDB or the coming-soon page
        poster = None
        img = article.css_first("img.poster")
        if img and img.attributes.get("src"):
            poster = urljoin(BASE, img.attributes["src"])

        for heading in article.css("h3"):
            branch = _clean(heading.text())
            cinema = cinema_by_source_name("vox", branch)
            if cinema is None:
                if not is_hidden_branch("vox", branch):
                    warnings.append(f"unknown VOX branch {branch!r}")
                continue
            listing = heading.next
            while listing is not None and listing.tag not in ("ol", "ul"):
                listing = listing.next
            if listing is None:
                continue
            seen = set()
            for strong in listing.css("li > strong"):
                fmt_item = strong.parent
                raw_format = _clean(strong.text()) or "Standard"
                for slot in fmt_item.css("ol li, ul li"):
                    link = slot.css_first("a")
                    text = _clean((link or slot).text())
                    starts = _parse_time(text, day)
                    if starts is None or (starts, raw_format) in seen:
                        continue
                    seen.add((starts, raw_format))
                    shows.append(Showtime(
                        cinema=cinema.slug,
                        raw_title=title,
                        starts_at=starts,
                        raw_format=raw_format,
                        format=normalise_format(raw_format),
                        language=language,
                        booking_url=urljoin(BASE, link.attributes["href"]) if link and link.attributes.get("href") else None,
                        sold_out=False,  # decided below, once we've seen the film's other times
                        runtime=runtime,
                        age_rating=rating,
                        poster_url=poster,
                        source_url=movie_url,
                    ))
    # A greyed-out time (no booking link) means sold out when the film is on sale that day, i.e. some
    # other time of it is bookable. If none are, it just isn't on sale yet (e.g. a one-off event).
    on_sale = {s.raw_title for s in shows if s.booking_url}
    for s in shows:
        if not s.booking_url and s.raw_title in on_sale and s.starts_at > now:
            s.sold_out = True
    return shows, warnings


def parse_coming_soon(html: str, today: date) -> list[ComingSoon]:
    """<article class="movie-summary" data-title="Six to Six"> ... <strong>Release Date:</strong> 10 December 2026"""
    tree = LexborHTMLParser(html)
    out, seen = [], set()
    for card in tree.css("article.movie-summary, article[data-title]"):
        title = _clean(card.attributes.get("data-title"))
        if not title:
            h = card.css_first("h3, h2")
            title = _clean(h.text()) if h else ""
            title = re.sub(r"^(?:\d{1,2}\+|\d{1,2}TC|PG\d*|G|TBC)\s+", "", title)
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        text = card.text(separator=" ")
        release = None
        m = re.search(r"Release Date:\s*" + DATE_TEXT.pattern, text, re.I)
        if m:
            try:
                release = datetime.strptime(f"{m.group(1)} {m.group(2)[:3]} {m.group(3)}", "%d %b %Y").date()
            except ValueError:
                release = None
        lang = re.search(r"Language:\s*([A-Za-z]+)", text)
        img = card.css_first("img.poster, img")
        link = card.css_first("a[href*='/movies/']")
        synopsis = None
        paras = card.css("p")
        if len(paras) > 1:
            synopsis = _clean(paras[-1].text()) or None
        out.append(ComingSoon(
            chain="vox",
            raw_title=title,
            release_date=release if release is None or release >= today - timedelta(days=30) else None,
            poster_url=urljoin(BASE, img.attributes["src"]) if img and img.attributes.get("src") else None,
            source_url=urljoin(BASE, link.attributes["href"]) if link else None,
            synopsis=synopsis,
        ))
    return out


def parse_seats_left(html: str) -> int | None:
    """Free seats on a VOX seat map, or None if there's no seat map on the page."""
    free = seats = 0
    for cls, inner in SEAT_CELL.findall(html):
        classes = cls.split()
        checkbox = re.search(r"<input[^>]*type=\"checkbox\"[^>]*>", inner)
        if "blank" in classes or not checkbox:
            continue
        seats += 1
        if "sold" not in classes and "disabled" not in checkbox.group(0):
            free += 1
    return free if seats else None


def _settle(client, resp, base: str, step: str, sleep, polls: int):
    """Follow a '<step>/processing' page the way the site's own script does: poll until status 1, then go."""
    for _ in range(polls):
        if not str(resp.url).split("#")[0].endswith(f"/{step}/processing"):
            return resp
        sleep(2)
        data = client.get(f"{base}/{step}/processing?json=1").json()["data"]
        if data["status"] < 0:
            raise RuntimeError(f"VOX {step} step failed: {data.get('error')}")
        if data["status"] == 1:
            resp = client.get(urljoin(BASE, data["url"]))
    raise TimeoutError(f"VOX {step} step never finished")


def guest_seats_left(client, booking_url: str, sleep=time.sleep, polls: int = 15) -> int | None:
    """Open the booking as a guest, count free seats, abandon the booking. Only GETs."""
    resp = client.get(booking_url)
    url = str(resp.url)
    if "/guest" not in url:          # e.g. /booking/error/PERFORMANCE_UNAVAILABLE
        return None
    base = url[:url.index("/guest")]
    try:
        _settle(client, resp, base, "guest", sleep, polls)
        seats = _settle(client, client.get(f"{base}/seats/fetch"), base, "seats", sleep, polls)
        return parse_seats_left(seats.text)
    finally:
        client.get(f"{base}/abandon?success_url=%2Fshowtimes")


class VoxScraper(Scraper):
    chain = "vox"

    def __init__(self, fetcher: Fetcher | None = None):
        super().__init__(fetcher or Fetcher(impersonate="chrome"))

    def fetch(self) -> ScrapeResult:
        result = ScrapeResult(chain=self.chain)
        today = datetime.now(BEIRUT).date()
        first = self.fetcher.get(f"{BASE}/showtimes").text
        for day in parse_dates(first, today):
            html = first if day == today else self.fetcher.get(f"{BASE}/showtimes", params={"d": f"{day:%Y%m%d}"}).text
            shows, warnings = parse_day(html, day)
            result.showtimes.extend(shows)
            result.warnings.extend(warnings)
        self.fill_seats(result)
        try:
            soon = self.fetcher.get(f"{BASE}/movies/comingsoon").text
            showing = {s.raw_title.lower() for s in result.showtimes}
            result.coming_soon = [c for c in parse_coming_soon(soon, today) if c.raw_title.lower() not in showing]
        except Exception as e:
            result.warnings.append(f"coming soon page failed: {e}")
        return result

    def fill_seats(self, result: ScrapeResult, now: datetime | None = None) -> None:
        now = now or datetime.now(BEIRUT)
        soon = [s for s in result.showtimes if s.booking_url and now < s.starts_at <= now + SEATS_WINDOW]
        failed = 0
        for s in soon:
            time.sleep(self.fetcher.delay)
            try:
                s.seats_left = guest_seats_left(self.fetcher.client, s.booking_url)
            except Exception:
                failed += 1
                continue
            if s.seats_left == 0:
                s.sold_out = True
        if failed:
            result.warnings.append(f"seat maps: {failed} of {len(soon)} didn't load")

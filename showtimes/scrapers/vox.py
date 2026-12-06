"""VOX Cinemas, City Centre Beirut.

VOX hangs on plain HTTP clients coming from cloud servers, but answers a Chrome TLS fingerprint
(scripts/vox_probe.py), so it is fetched through curl_cffi. The page is plain server-rendered HTML:

    /showtimes?d=YYYYMMDD     one page per day; the day picker lists every published date
    <article>
      <aside> <h2>Hexed</h2> <span>PG</span> <span>English</span> <span>110 min</span>
              <a href="/movies/hexed">Info</a> </aside>
      <div>   <h3>City Centre Beirut</h3>
              <ul><li><strong>Standard</strong>
                     <ul><li><a href="https://lbn.voxcinemas.com/booking/0008-411560">2:00pm</a></li>
                         <li><span>2:20pm</span></li>   <- no link: sold out / closed
              ...
"""

from __future__ import annotations

import html as htmllib
import re
from datetime import date, datetime, timedelta
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser

from .. import BEIRUT
from ..config import cinema_by_source_name, normalise_format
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
                        sold_out=False,  # a greyed-out VOX time can mean full or just not sold online
                        runtime=runtime,
                        age_rating=rating,
                        poster_url=poster,
                        source_url=movie_url,
                    ))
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
        try:
            soon = self.fetcher.get(f"{BASE}/movies/comingsoon").text
            showing = {s.raw_title.lower() for s in result.showtimes}
            result.coming_soon = [c for c in parse_coming_soon(soon, today) if c.raw_title.lower() not in showing]
        except Exception as e:
            result.warnings.append(f"coming soon page failed: {e}")
        return result

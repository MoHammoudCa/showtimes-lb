"""Metropolis Cinema, Mar Mikhael (art house).

Their site is server-rendered, and robots.txt allows everything. Three kinds of page matter:

  /page/weeklyprogram/   the week ahead, one column per day ("Wednesday 23 December 2026"),
                         each film with its times
  /page/showingNow/      films playing now, with the proper portrait posters
  /film/<id>/<title>     one film's full run ("December 23", "January 01" -- no year),
                         plus running time and language

There's no online booking for regular screenings (WhatsApp or box office), so a showtime links
to the film's page on their site.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser

from .. import BEIRUT
from ..config import cinemas_for_chain
from ..models import ScrapeResult, Showtime
from .base import Scraper

BASE = "https://metropoliscinema.net"
FILM_ID = re.compile(r"/film/(\d+)/")
FULL_DATE = re.compile(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})")
SHORT_DATE = re.compile(r"^([A-Za-z]+)\s+(\d{1,2})$")
TIME = re.compile(r"(\d{1,2}):(\d{2})\s*([AP]M)", re.I)
RUNTIME = re.compile(r"(?:(\d+)\s*h)?\s*(\d+)?")
LANGS = {"english": "EN", "arabic": "AR", "french": "FR", "italian": "IT", "german": "DE", "spanish": "ES"}


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())


def _time(text: str) -> time | None:
    m = TIME.search(text)
    if not m:
        return None
    h, minute, ampm = int(m.group(1)), int(m.group(2)), m.group(3).upper()
    return time(h % 12 + (12 if ampm == "PM" else 0), minute)


def _at(day: date, t: time) -> datetime:
    dt = datetime.combine(day, t, tzinfo=BEIRUT)
    return dt + timedelta(days=1) if t.hour < 5 else dt


def _short_date(text: str, today: date) -> date | None:
    """'Today', 'December 23', 'January 01' -> a real date, picking the year that makes it upcoming."""
    text = _clean(text)
    if text.lower() == "today":
        return today
    if text.lower() == "tomorrow":
        return today + timedelta(days=1)
    m = SHORT_DATE.match(text)
    if not m:
        return None
    try:
        month = datetime.strptime(m.group(1)[:3].title(), "%b").month
    except ValueError:
        return None
    for year in (today.year, today.year + 1):
        try:
            d = date(year, month, int(m.group(2)))
        except ValueError:
            continue
        if d >= today - timedelta(days=1):
            return d
    return None


def film_id(href: str | None) -> str | None:
    m = FILM_ID.search(href or "")
    return m.group(1) if m else None


def parse_weekly(html: str) -> tuple[list[dict], dict[str, dict]]:
    """-> (slots, films). slots: {film_id, title, day, time}; films: id -> {title, url, director}."""
    tree = LexborHTMLParser(html)
    slots, films = [], {}
    for column in tree.css("div.masonry"):
        day = None
        for block in column.iter():
            classes = (block.attributes.get("class") or "").split()
            if "small" in classes:
                m = FULL_DATE.search(block.text())
                if m:
                    try:
                        day = datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%d %B %Y").date()
                    except ValueError:
                        day = None
                continue
            link = block.css_first("a[href*='/film/']")
            fid = film_id(link.attributes.get("href") if link else None)
            if not (day and fid):
                continue
            title_node = block.css_first(".medium")
            director = block.css_first(".small.grey")
            films.setdefault(fid, {
                "title": _clean(title_node.text()) if title_node else "",
                "url": urljoin(BASE + "/page/weeklyprogram/", link.attributes["href"]),
                "director": _clean(director.text()).removeprefix("By ").strip() if director else None,
            })
            for slot in block.css(".time-slot"):
                t = _time(slot.text())
                if t:
                    slots.append({"film_id": fid, "day": day, "time": t})
    return slots, films


def parse_showing_now(html: str) -> dict[str, dict]:
    """film id -> {title, url, poster} from the Showing Now page (portrait posters live here)."""
    tree = LexborHTMLParser(html)
    out = {}
    for row in tree.css("div.showingNow div.row"):
        link = row.css_first("a[href*='/film/']")
        fid = film_id(link.attributes.get("href") if link else None)
        if not fid:
            continue
        img = row.css_first("img")
        title = row.css_first(".medium a")
        out[fid] = {
            "title": _clean(title.text()) if title else "",
            "url": urljoin(BASE + "/page/showingNow/", link.attributes["href"]),
            "poster": urljoin(BASE + "/page/showingNow/", img.attributes["src"]) if img and img.attributes.get("src") else None,
        }
    return out


def parse_film_page(html: str, today: date) -> dict:
    """A film's own page -> {slots: [(date, time)], runtime, language}."""
    tree = LexborHTMLParser(html)
    details = {}
    for label in tree.css("div.grey.floatLeft"):
        value = label.next
        while value is not None and value.tag != "div":
            value = value.next
        if value is not None:
            details[_clean(label.text()).lower()] = _clean(value.text())

    runtime = None
    rt = details.get("running time", "")
    m = re.match(r"^(?:(\d+)\s*h)?\s*(\d+)?\s*(?:min)?$", rt.replace("'", ""))
    if m and (m.group(1) or m.group(2)):
        runtime = int(m.group(1) or 0) * 60 + int(m.group(2) or 0)

    language = None
    lang_text = details.get("language", "").lower()
    in_lang = re.search(r"\bin\s+([a-z]+)", lang_text)
    if in_lang and in_lang.group(1) in LANGS:
        language = LANGS[in_lang.group(1)]
    elif lang_text:
        language = next((code for word, code in LANGS.items() if lang_text.startswith(word)), None)

    slots = []
    for block in tree.css("div.grid"):
        parts = [c for c in block.iter() if c.tag == "div"]
        if not parts:
            continue
        day = _short_date(parts[0].text(), today)
        if day is None:
            continue
        for t_text in TIME.findall(block.text()):
            t = _time(f"{t_text[0]}:{t_text[1]} {t_text[2]}")
            if t:
                slots.append((day, t))
    return {"slots": slots, "runtime": runtime, "language": language}


class MetropolisScraper(Scraper):
    chain = "metropolis"

    def fetch(self) -> ScrapeResult:
        result = ScrapeResult(chain=self.chain)
        cinema = cinemas_for_chain(self.chain)[0]
        today = datetime.now(BEIRUT).date()

        slots, films = parse_weekly(self.fetcher.get(f"{BASE}/page/weeklyprogram/").text)
        try:
            now = parse_showing_now(self.fetcher.get(f"{BASE}/page/showingNow/").text)
        except Exception as e:
            now = {}
            result.warnings.append(f"showing now page failed: {e}")
        for fid, info in now.items():
            films.setdefault(fid, {"title": info["title"], "url": info["url"], "director": None})
            films[fid]["poster"] = info.get("poster")

        seen = set()
        details = {}
        for fid, film in films.items():
            try:
                details[fid] = parse_film_page(self.fetcher.get(film["url"]).text, today)
            except Exception as e:
                details[fid] = {"slots": [], "runtime": None, "language": None}
                result.warnings.append(f"{film['url']}: {e}")

        all_slots = [(s["film_id"], s["day"], s["time"]) for s in slots]
        all_slots += [(fid, d, t) for fid, info in details.items() for d, t in info["slots"]]
        for fid, day, t in all_slots:
            starts = _at(day, t)
            if (fid, starts) in seen:
                continue
            seen.add((fid, starts))
            film = films[fid]
            info = details.get(fid, {})
            result.showtimes.append(Showtime(
                cinema=cinema.slug,
                raw_title=film["title"],
                starts_at=starts,
                raw_format="Standard",
                format="STANDARD",
                language=info.get("language"),
                booking_url=None,          # reservations by WhatsApp or at the box office
                runtime=info.get("runtime"),
                poster_url=film.get("poster"),
                source_url=film["url"],
            ))
        return result

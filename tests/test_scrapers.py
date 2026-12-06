import json
from datetime import date, datetime
from pathlib import Path

from showtimes import BEIRUT
from showtimes.scrapers import cinemacity, cinemall, grand, vox

F = Path(__file__).parent / "fixtures"


def read(path: str) -> str:
    return (F / path).read_text(encoding="utf-8")


# ---------------------------------------------------------------- Grand

def test_grand_listing_has_now_showing_and_coming_soon():
    now, soon = grand.parse_listing(read("grand/home.html"))
    assert len(now) >= 10 and len(soon) >= 5
    vn2 = next(m for m in now if "violent-night-2" in m["url"])
    assert vn2["title"] == "VIOLENT NIGHT 2"
    assert vn2["runtime"] == 110 and vn2["rating"] == "PG16"
    assert vn2["poster"].startswith("https://leb.grandcinemasme.com/Media/")


def test_grand_movie_page_showtimes():
    now, _ = grand.parse_listing(read("grand/home.html"))
    movie = next(m for m in now if "violent-night-2" in m["url"])
    shows, warnings = grand.parse_movie_page(read("grand/follow_3.html"), movie)
    assert not warnings
    assert {s.cinema for s in shows} >= {"grand-abc-achrafieh", "grand-abc-dbayeh", "grand-abc-verdun", "grand-las-salinas"}
    first = min(shows, key=lambda s: (s.starts_at, s.cinema))
    assert first.starts_at.tzinfo is not None
    achrafieh = [s for s in shows if s.cinema == "grand-abc-achrafieh" and s.starts_at.date() == date(2026, 12, 6)]
    assert [s.starts_at.strftime("%H:%M") for s in sorted(achrafieh, key=lambda s: s.starts_at)] == ["14:15", "17:00", "19:15", "22:00"]
    assert achrafieh[0].booking_url.startswith("https://leb.grandcinemasme.com/sponsor/")
    # Las Salinas sells at the counter only
    assert all(s.booking_url is None for s in shows if s.cinema == "grand-las-salinas")


# ---------------------------------------------------------------- Cinemacity

def test_cinemacity_schedule_from_page_data():
    shows, warnings = cinemacity.parse_schedule(read("cinemacity/schedules.html"))
    assert not warnings and len(shows) > 100
    days = {s.starts_at.date() for s in shows}
    assert len(days) >= 8 and max(days) >= date(2026, 12, 20)  # the page carries about two weeks
    s = next(x for x in shows if x.booking_url and x.booking_url.endswith("/3800/131/13"))
    assert s.raw_title == "Maserati: The Brothers"
    assert s.starts_at == datetime(2026, 12, 6, 17, 45, tzinfo=BEIRUT)
    assert s.runtime == 98 and s.language == "EN"
    assert any(x.format == "VIP" for x in shows)


def test_cinemacity_upcoming():
    soon = cinemacity.parse_upcoming(read("cinemacity/upcoming.html"), today=date(2026, 12, 6))
    gentleman = next(c for c in soon if c.raw_title == "The Gentleman")
    assert gentleman.release_date == date(2026, 12, 10)
    assert gentleman.genres == ["Action"]


# ---------------------------------------------------------------- CineMall

def test_cinemall_ticket_page_and_sessions():
    movie = cinemall.parse_ticket_page(read("cinemall/follow_1.html"), "https://cine-mall.com/ticket/maserati-the-brothers")
    assert movie["vista_id"] == "0010003275"
    assert movie["runtime"] == 97 and movie["rating"] == "PG13"
    assert movie["poster"].startswith("https://cine-mall.com/")
    shows = cinemall.parse_sessions(json.loads(read("cinemall/sessions_maserati.json")), movie, "cinemall-dbayeh")
    assert shows and shows[0].starts_at == datetime(2026, 12, 6, 15, 10, tzinfo=BEIRUT)
    assert shows[0].raw_format == "Cinema 6"


def test_cinemall_coming_soon_dates():
    soon = cinemall.parse_coming_soon_listing(read("cinemall/coming_soon.html"))
    dune = next(m for m in soon if m["title"] == "Dune Part Three")
    assert dune["release_date"] == date(2026, 12, 17)


# ---------------------------------------------------------------- VOX

def test_vox_day_page():
    now = datetime(2026, 12, 6, 15, 0, tzinfo=BEIRUT)
    shows, warnings = vox.parse_day(read("vox/sample_day.html"), date(2026, 12, 6), now=now)
    assert not warnings and len(shows) == 6
    manzel = [s for s in shows if s.raw_title.startswith("Manzel")]
    assert {s.language for s in manzel} == {"AR"} and manzel[0].runtime == 125 and manzel[0].age_rating == "16+"
    gold = [s for s in manzel if s.raw_format == "GOLD"]
    assert gold and all(s.format == "VIP" and s.booking_url is None for s in gold)
    late = max(shows, key=lambda s: s.starts_at)
    assert late.starts_at == datetime(2026, 12, 7, 0, 15, tzinfo=BEIRUT)   # 12:15am rolls to the next day


def test_vox_dates_and_coming_soon():
    assert vox.parse_dates(read("vox/sample_day.html"), date(2026, 12, 6))[-1] == date(2026, 12, 29)
    soon = vox.parse_coming_soon(read("vox/sample_coming_soon.html"), date(2026, 12, 6))
    assert soon[0].raw_title == "Six to Six" and soon[0].release_date == date(2026, 12, 10)


def test_vox_live_page_from_cloud():
    """probe_cffi.html is what curl_cffi got from a GitHub runner; the live page escapes '=' as &#x3D;."""
    html = read("vox/probe_cffi.html")
    days = vox.parse_dates(html, date(2026, 12, 6))
    assert date(2026, 12, 7) in days and days[-1] == date(2026, 12, 29)
    shows, warnings = vox.parse_day(html, date(2026, 12, 6))
    assert not warnings and len(shows) >= 20


def test_vox_fetches_like_a_browser():
    # VOX hangs on plain httpx from cloud servers but answers a Chrome TLS fingerprint
    scraper = vox.VoxScraper()
    assert scraper.fetcher.impersonate == "chrome"
    scraper.fetcher.close()

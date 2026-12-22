import json
import re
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


def test_grand_seat_map():
    # a real seat map: 74 seats drawn as available_seat.png, 7 as occupied_seat.png
    assert grand.parse_seats_left(read("grand/seats.html")) == 74
    assert grand.parse_seats_left("<html>Session Not Available</html>") is None
    # counting goes straight to the seat map, skipping the slow /sponsor/ hop
    assert grand.seat_map_url("https://leb.grandcinemasme.com/sponsor/170763/0000000006/en/STD/2026-12-06") == \
        "https://leb.grandcinemasme.com/select-seats/170763/0000000006/en"


def test_grand_booking_links_open_the_seat_map():
    # Grand's own CheckUser() sends sessions without an experience to /select-seats/; /seats/ is a 404
    now, _ = grand.parse_listing(read("grand/home.html"))
    shows = []
    for i, page in enumerate(["follow_1", "follow_2", "follow_3", "follow_4"]):
        for movie in now:
            got, _ = grand.parse_movie_page(read(f"grand/{page}.html"), movie)
            if got:
                shows += got
                break
    links = [s.booking_url for s in shows if s.booking_url]
    assert links and not [u for u in links if "/seats/" in u]
    assert all("/select-seats/" in u or "/sponsor/" in u for u in links)


def test_grand_movie_page_showtimes():
    now, _ = grand.parse_listing(read("grand/home.html"))
    movie = next(m for m in now if "violent-night-2" in m["url"])
    shows, warnings = grand.parse_movie_page(read("grand/follow_3.html"), movie)
    assert not warnings   # Las Salinas is on the page but hidden in cinemas.yaml: skipped without a warning
    assert {s.cinema for s in shows} >= {"grand-abc-achrafieh", "grand-abc-dbayeh", "grand-abc-verdun"}
    assert "grand-las-salinas" not in {s.cinema for s in shows}
    first = min(shows, key=lambda s: (s.starts_at, s.cinema))
    assert first.starts_at.tzinfo is not None
    achrafieh = [s for s in shows if s.cinema == "grand-abc-achrafieh" and s.starts_at.date() == date(2026, 12, 6)]
    assert [s.starts_at.strftime("%H:%M") for s in sorted(achrafieh, key=lambda s: s.starts_at)] == ["14:15", "17:00", "19:15", "22:00"]
    assert achrafieh[0].booking_url.startswith("https://leb.grandcinemasme.com/sponsor/")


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


def test_cinemacity_seats_left():
    shows, _ = cinemacity.parse_schedule(read("cinemacity/schedules.html"))
    known = [s for s in shows if s.seats_left is not None]
    assert len(known) == len(shows)
    assert all(s.seats_left >= 0 and s.sold_out == (s.seats_left == 0) for s in known)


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
    assert shows[0].seats_left == 119   # "seatsAvailable": "119"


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


def test_vox_greyed_time_is_full_when_the_film_is_on_sale():
    # Manzel's GOLD times have no booking link while its Standard times do: VOX sold them out
    now = datetime(2026, 12, 6, 15, 0, tzinfo=BEIRUT)
    shows, _ = vox.parse_day(read("vox/sample_day.html"), date(2026, 12, 6), now=now)
    gold = [s for s in shows if s.raw_title.startswith("Manzel") and s.raw_format == "GOLD"]
    assert gold and all(s.sold_out for s in gold)
    assert not any(s.sold_out for s in shows if s.booking_url)


def test_vox_greyed_time_is_not_full_when_nothing_is_on_sale():
    # an event whose every time is greyed just isn't on sale yet (BTS on 29 Dec)
    now = datetime(2026, 12, 6, 15, 0, tzinfo=BEIRUT)
    html = read("vox/sample_day.html")
    greyed = re.sub(r'<a [^>]*href="[^"]*/booking/[^"]*"[^>]*>(.*?)</a>', r"<span>\1</span>", html)
    shows, _ = vox.parse_day(greyed, date(2026, 12, 6), now=now)
    assert shows and not any(s.booking_url for s in shows)
    assert not any(s.sold_out for s in shows)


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


def test_vox_seat_map():
    # a real guest seat map: 100 seats with a live checkbox ("normal"), 13 "sold" with it disabled
    assert vox.parse_seats_left(read("vox/seats.html")) == 100
    assert vox.parse_seats_left("<main>Retrieving Seating Plan...</main>") is None


class FakeVox:
    """Stands in for VOX: guest booking -> processing -> seat map. Records every request."""
    def __init__(self, seats_html, fail_on=None):
        self.seats_html, self.fail_on, self.calls = seats_html, fail_on, []

    def get(self, url, **kw):
        self.calls.append(("GET", url))
        if self.fail_on and self.fail_on in url:
            raise RuntimeError("network down")
        b = "https://lbn.voxcinemas.com/booking/abc_0008-1"
        routes = {
            "https://lbn.voxcinemas.com/booking/0008-1": (b + "/guest/processing", ""),
            b + "/guest/processing?json=1": (None, '{"data": {"status": 1, "url": "/booking/abc_0008-1/guest"}}'),
            b + "/guest": (b + "/guest", "membership"),
            b + "/seats/fetch": (b + "/seats/processing", "Retrieving Seating Plan..."),
            b + "/seats/processing?json=1": (None, '{"data": {"status": 1, "url": "/booking/abc_0008-1/seats"}}'),
            b + "/seats": (b + "/seats", self.seats_html),
            b + "/abandon?success_url=%2Fshowtimes": ("https://lbn.voxcinemas.com/showtimes", ""),
        }
        final, body = routes[url]
        return FakeResponse(final or url, body)

    def post(self, *a, **kw):
        raise AssertionError("must never POST: that would pick seats")


class FakeResponse:
    def __init__(self, url, text):
        self.url, self.text, self.status_code = url, text, 200

    def json(self):
        return json.loads(self.text)


def test_vox_guest_flow_counts_then_abandons():
    fake = FakeVox(read("vox/seats.html"))
    assert vox.guest_seats_left(fake, "https://lbn.voxcinemas.com/booking/0008-1", sleep=lambda s: None) == 100
    assert fake.calls[-1] == ("GET", "https://lbn.voxcinemas.com/booking/abc_0008-1/abandon?success_url=%2Fshowtimes")
    assert all(method == "GET" for method, _ in fake.calls)


def test_vox_guest_flow_abandons_even_when_it_fails():
    fake = FakeVox(read("vox/seats.html"), fail_on="/seats/fetch")
    try:
        vox.guest_seats_left(fake, "https://lbn.voxcinemas.com/booking/0008-1", sleep=lambda s: None)
    except RuntimeError:
        pass
    assert fake.calls[-1][1].endswith("/abandon?success_url=%2Fshowtimes")


def test_vox_fetches_like_a_browser():
    # VOX hangs on plain httpx from cloud servers but answers a Chrome TLS fingerprint
    scraper = vox.VoxScraper()
    assert scraper.fetcher.impersonate == "chrome"
    scraper.fetcher.close()


# ---------------------------------------------------------------- Metropolis

from showtimes.scrapers import metropolis


def test_metropolis_weekly_program():
    slots, films = metropolis.parse_weekly(read("metropolis/weekly_program.html"))
    assert films["1174"]["title"] == "MASERATI: THE BROTHERS"
    assert films["1187"]["director"] == "Nathan Fielder, Lance Oppenheim"
    days = sorted({s["day"] for s in slots})
    assert days[0] == date(2026, 12, 22) and days[-1] == date(2026, 12, 28)
    dune_23 = [s for s in slots if s["film_id"] == "1185" and s["day"] == date(2026, 12, 23)]
    assert [s["time"].strftime("%H:%M") for s in dune_23] == ["20:15"]


def test_metropolis_film_page_runs_into_next_year():
    info = metropolis.parse_film_page(read("metropolis/film_1187.html"), date(2026, 12, 22))
    assert info["runtime"] == 174 and info["language"] == "EN"
    assert info["slots"][0] == (date(2026, 12, 22), datetime(2026, 1, 1, 17, 0).time())
    assert info["slots"][-1][0] == date(2027, 1, 6)


def test_metropolis_showing_now_posters():
    now = metropolis.parse_showing_now(read("metropolis/showing_now.html"))
    assert now["1187"]["poster"].startswith("https://metropoliscinema.net/films/images/")

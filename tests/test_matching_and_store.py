from datetime import datetime, timedelta

from showtimes import BEIRUT
from showtimes.build import display_title
from showtimes.matching import FilmMatcher, key
from showtimes.models import ScrapeResult, Showtime
from showtimes import store


def test_same_film_different_names():
    assert key("Spider-Man: Brand New Day’ Extended") == key("SPIDER-MAN: BRAND NEW DAY (Re-Release)") \
        == key("Spider-Man: (Brand New) Brand New Day")
    assert key("MASERATI: THE BROTHERS (GC)") == key("Maserati: The Brothers")
    assert key("HADOOTA (Arabic)") == key("Hadoota")
    assert key("Manzel El Sayed Ibrahim Al Mohtaram منزل السيد ابراهيم المحترم") == key("Manzel El Sayed Ibrahim Al Mohtaram")


def test_fuzzy_match_but_not_sequels():
    m = FilmMatcher({"manzel": {"title": "Manzel El Sayed Ibrahim Al Mohtaram", "runtime": 125}})
    assert m.match("Manzel Al Sayyed Ibrahim Al Mo7taram", 120).slug == "manzel"
    m = FilmMatcher({"dune-part-two": {"title": "Dune: Part Two"}})
    assert m.match("Dune: Part Three").slug != "dune-part-two"


def test_display_title():
    assert display_title("THE HUNGER GAMES: SUNRISE ON THE REAPING") == "The Hunger Games: Sunrise on the Reaping"
    assert display_title("maserati the brothers") == "Maserati the Brothers"
    assert display_title("Focker In-Law") == "Focker In-Law"


def _result(n: int, chain: str = "grand") -> ScrapeResult:
    start = datetime.now(BEIRUT) + timedelta(hours=2)
    return ScrapeResult(chain=chain, showtimes=[
        Showtime(cinema="grand-abc-verdun", raw_title="X", starts_at=start + timedelta(minutes=i)) for i in range(n)])


def test_safety_rule_keeps_old_data():
    old = _result(100)
    assert store.judge(_result(90), old)[0] == "ok"
    assert store.judge(_result(10), old)[0] == "suspicious"
    assert store.judge(ScrapeResult(chain="grand"), old)[0] == "suspicious"
    assert store.judge(_result(5), None)[0] == "ok"


def test_cinema_display_order():
    # the order cinemas are listed in on the site: config/cinemas.yaml order
    from showtimes import config
    order = [c.slug for c in config.cinemas()]
    assert order[:5] == ["vox-city-centre-beirut", "cinemacity-beirut-souks", "grand-abc-verdun",
                         "grand-abc-achrafieh", "grand-the-spot-saida"]
    assert {c.city for c in config.cinemas()[-2:]} == {"Dbayeh"}


def test_only_web_links_reach_the_pages():
    from showtimes.build import web_url
    assert web_url("https://lbn.voxcinemas.com/book/1") == "https://lbn.voxcinemas.com/book/1"
    assert web_url("javascript:alert(1)") is None
    assert web_url("data:text/html,hi") is None
    assert web_url(None) is None

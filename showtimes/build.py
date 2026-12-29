"""Turn data/ into the static site in site/.

    raw scrapes  ->  match films  ->  TMDB details  ->  pages + small JSON API
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from jinja2 import Environment, PackageLoader, select_autoescape

from . import BEIRUT, SITE_DIR, STATIC_DIR, config, store
from .matching import FilmMatcher, key as title_key, normalise_title
from .models import ComingSoon, Showtime
from .tmdb import TMDB

log = logging.getLogger(__name__)

SMALL_WORDS = {"a", "an", "and", "as", "at", "but", "by", "for", "in", "of", "on", "or", "the", "to", "vs", "with", "de", "la", "le", "el", "al"}
ROMAN = re.compile(r"^(i{1,3}|iv|v|vi{0,3}|ix|x)$", re.I)
TMDB_RETRY_DAYS = 7
LANG_NAMES = {"EN": "English", "AR": "Arabic", "FR": "French", "RU": "Russian", "HI": "Hindi", "TR": "Turkish",
              "KO": "Korean", "JA": "Japanese", "ES": "Spanish", "IT": "Italian", "DE": "German"}


# ---------------------------------------------------------------- titles

def display_title(raw: str) -> str:
    t = re.sub(r"\(\s*gc\s*\)", "", raw, flags=re.I)
    t = re.sub(r"\s*[’']\s*extended\b", "", t, flags=re.I)
    t = re.sub(r"\(brand new\)\s*", "", t, flags=re.I)
    # drop Arabic duplicate of an English title: "Manzel ... منزل السيد"
    latin = re.sub(r"[؀-ۿ]+", " ", t)
    if re.search(r"[A-Za-z]", latin):
        t = latin
    t = " ".join(t.split()).strip(" -:")
    words = t.split()
    plain = [w for w in words if w.lower() not in SMALL_WORDS and w[:1].isalpha()]
    shouting = all(not c.islower() for c in t if c.isalpha())
    whispering = plain and sum(w[:1].islower() for w in plain) * 2 >= len(plain)
    if shouting or whispering:
        out = []
        for i, w in enumerate(words):
            bare = w.strip(":,()")
            after_break = i == 0 or out[-1].endswith((":", "=", "-", "("))
            if ROMAN.match(bare) or (w.startswith("(") and len(bare) <= 3):
                out.append(w.upper())
            elif not after_break and w.lower() in SMALL_WORDS:
                out.append(w.lower())
            else:
                out.append("-".join(p[:1].upper() + p[1:].lower() for p in w.split("-")))
        t = " ".join(out)
    return t


def web_url(url: str | None) -> str | None:
    """Links come from other people's sites, so only real web links get through (no javascript: and the like)."""
    return url if url and re.match(r"https?://", url, re.I) else None


# ---------------------------------------------------------------- data shaping

@dataclass
class Show:
    film: str
    cinema: str
    starts_at: datetime
    format: str
    raw_format: str
    language: str | None
    booking_url: str | None
    sold_out: bool
    seats_left: int | None = None

    @property
    def day(self) -> date:
        # a 00:30 show belongs to the previous evening's listing
        return (self.starts_at - timedelta(hours=5)).date()

    def as_json(self) -> dict:
        return {
            "film": self.film, "cinema": self.cinema, "starts_at": self.starts_at.isoformat(),
            "day": self.day.isoformat(), "time": self.starts_at.strftime("%H:%M"), "format": self.format,
            "raw_format": self.raw_format, "language": self.language, "booking_url": self.booking_url,
            "sold_out": self.sold_out, "seats_left": self.seats_left,
        }


@dataclass
class SiteData:
    now: datetime
    films: dict[str, dict]
    shows: list[Show]
    coming: list[dict]
    chain_horizon: dict[str, date]
    chain_updated: dict[str, dict]
    weak_matches: list[dict] = field(default_factory=list)


def _merge_info(film: dict, s: Showtime | ComingSoon) -> None:
    """Fill gaps in a film record from what a cinema told us (TMDB data wins later)."""
    raw = s.raw_title
    if raw not in film.setdefault("titles", []):
        film["titles"].append(raw)
    for attr, fkey in (("runtime", "runtime"), ("poster_url", "cinema_poster"), ("age_rating", "age_rating")):
        val = getattr(s, attr, None)
        if fkey == "cinema_poster" and film.get(fkey) and not str(film[fkey]).startswith("http"):
            film[fkey] = None   # repair an earlier relative URL
        if fkey == "cinema_poster" and val and not str(val).startswith("http"):
            continue
        if val and not film.get(fkey):
            film[fkey] = val
    genres = getattr(s, "genres", None)
    if genres and not film.get("cinema_genres"):
        film["cinema_genres"] = genres
    lang = getattr(s, "language", None)
    if lang:
        langs = film.setdefault("languages", [])
        if lang not in langs:
            langs.append(lang)


def collect(fetch_tmdb: bool = True, now: datetime | None = None) -> SiteData:
    now = now or datetime.now(BEIRUT)
    today_start = datetime.combine(now.date(), datetime.min.time(), tzinfo=BEIRUT)
    active = {c.slug: c for c in config.cinemas()}
    films = store.load_films()
    matcher = FilmMatcher({k: v for k, v in films.items() if not v.get("merged_into")})
    weak: list[dict] = []

    def film_for(item) -> str:
        m = matcher.match(item.raw_title, getattr(item, "runtime", None))
        if m.method == "new":
            record = {"title": display_title(item.raw_title), "titles": [], "first_seen": now.date().isoformat()}
            matcher.add(m.slug, record)
            films[m.slug] = record
        elif m.method == "fuzzy":
            weak.append({"raw": item.raw_title, "film": m.slug, "score": round(m.score)})
        _merge_info(films[m.slug], item)
        return m.slug

    raws = store.load_all_raw()
    shows: list[Show] = []
    coming_raw: list[tuple[str, ComingSoon]] = []
    horizon: dict[str, date] = {}
    updated: dict[str, dict] = {}
    for chain, result in raws.items():
        if not any(c.chain == chain for c in active.values()):
            continue
        updated[chain] = {"at": result.scraped_at, "ran_on": result.ran_on}
        for s in result.showtimes:
            if s.cinema not in active or s.starts_at < today_start:
                continue
            slug = film_for(s)
            booking = web_url(s.booking_url) or active[s.cinema].booking_url
            show = Show(slug, s.cinema, s.starts_at, s.format, s.raw_format, s.language, booking, s.sold_out, s.seats_left)
            shows.append(show)
            horizon[chain] = max(horizon.get(chain, show.day), show.day)
        for c in result.coming_soon:
            coming_raw.append((chain, c))

    for chain, c in coming_raw:
        slug = film_for(c)
        films[slug].setdefault("announced_by", {})[chain] = c.release_date.isoformat() if c.release_date else None

    if fetch_tmdb:
        _enrich(films, {s.film for s in shows} | {film_for(c) for _, c in coming_raw}, now)

    # two cinema titles that turn out to be the same TMDB film get merged into one
    by_tmdb: dict[int, str] = {}
    redirect: dict[str, str] = {}
    showing_count = defaultdict(int)
    for s in shows:
        showing_count[s.film] += 1
    for slug in sorted(films, key=lambda k: -showing_count[k]):
        f = films[slug]
        tid = f.get("tmdb_id")
        if not tid or f.get("merged_into"):
            continue
        if tid in by_tmdb and by_tmdb[tid] != slug:
            target = by_tmdb[tid]
            redirect[slug] = target
            f["merged_into"] = target
            for t in f.get("titles", []):
                if t not in films[target].setdefault("titles", []):
                    films[target]["titles"].append(t)
        else:
            by_tmdb[tid] = slug
    for s in shows:
        s.film = redirect.get(s.film, s.film)

    store.save_films(films)

    # coming soon: films with no showtimes yet, earliest announced date wins
    showing = {s.film for s in shows}
    coming = []
    seen = set()
    for chain, c in coming_raw:
        slug = redirect.get(film_for(c), film_for(c))
        if slug in showing or slug in seen:
            continue
        seen.add(slug)
        f = films[slug]
        dates = [d for d in f.get("announced_by", {}).values() if d]
        release = min(dates) if dates else None
        if not release and f.get("release_date") and f["release_date"] >= now.date().isoformat():
            release = f["release_date"]
        coming.append({"film": slug, "release_date": release, "chains": sorted(f.get("announced_by", {}))})

    shows.sort(key=lambda s: (s.starts_at, s.cinema))
    return SiteData(now=now, films=films, shows=shows, coming=coming, chain_horizon=horizon,
                    chain_updated=updated, weak_matches=weak)


def _enrich(films: dict[str, dict], wanted: set[str], now: datetime) -> None:
    api = TMDB()
    if not api.enabled:
        log.warning("TMDB_API_KEY not set, skipping posters and details")
        return
    for slug in sorted(wanted):
        f = films.get(slug)
        if not f or f.get("tmdb_locked"):
            continue
        checked = f.get("tmdb_checked")
        if f.get("tmdb_id") and checked:
            continue
        if checked and not f.get("tmdb_id"):
            if (now.date() - date.fromisoformat(checked)).days < TMDB_RETRY_DAYS:
                continue
        try:
            # a re-release keeps its original year, so only hint the year for new films
            raw = f.get("titles", [f["title"]])[0]
            query = re.sub(r"\(.*?\)", "", display_title(raw)).strip()
            is_rerelease = bool(re.search(r"re-?release", " ".join(f.get("titles", [])), re.I))
            tid = f.get("tmdb_id") or api.search(query, None if is_rerelease else None, f.get("runtime"))
            f["tmdb_checked"] = now.date().isoformat()
            if not tid:
                log.info("TMDB: no match for %r", query)
                continue
            details = api.details(tid)
            for k, v in details.items():
                if v not in (None, [], ""):
                    f[k] = v
            log.info("TMDB: %r -> %s", query, details.get("title"))
        except Exception as e:
            log.warning("TMDB lookup failed for %s: %s", slug, e)


# ---------------------------------------------------------------- rendering

class Site:
    def __init__(self, data: SiteData):
        self.d = data
        self.env = Environment(loader=PackageLoader("showtimes", "templates"),
                               autoescape=select_autoescape(["html"]), trim_blocks=True, lstrip_blocks=True)
        self.env.filters["fmt_label"] = config.format_label
        self.env.filters["lang_name"] = lambda c: LANG_NAMES.get((c or "").upper(), c or "")
        self.env.filters["nice_date"] = lambda d: _as_date(d).strftime("%a %-d %b") if d else ""
        self.env.filters["long_date"] = lambda d: _as_date(d).strftime("%A %-d %B") if d else ""
        self.env.filters["runtime"] = lambda m: f"{m // 60}h {m % 60:02d}m" if m and m >= 60 else (f"{m} min" if m else "")
        self.cinemas = {c.slug: c for c in config.cinemas()}
        # ?v=<hash> on our CSS/JS: a changed file gets a new URL, so no cache can hand out the old one
        self.asset_v = {n: hashlib.sha1((STATIC_DIR / n).read_bytes()).hexdigest()[:10] for n in ("style.css", "classic.css", "app.js", "early.js")}
        self.rank = {slug: i for i, slug in enumerate(self.cinemas)}   # cinemas.yaml order
        self.chains = config.chains()
        self.today = data.now.date()

    # helpers ---------------------------------------------------------
    def film(self, slug: str) -> dict:
        f = dict(self.d.films[slug])
        f["slug"] = slug
        f["poster"] = web_url(f.get("poster_url")) or web_url(f.get("cinema_poster"))
        f["genres_list"] = f.get("genres") or f.get("cinema_genres") or []
        f["rating"] = f.get("age_rating")
        langs = f.get("languages") or []
        f["language"] = langs[0] if len(langs) == 1 else None
        return f

    def days_label(self, d: date) -> tuple[str, str]:
        if d == self.today:
            return "Today", d.strftime("%-d %b")
        if d == self.today + timedelta(days=1):
            return "Tomorrow", d.strftime("%-d %b")
        return d.strftime("%a"), d.strftime("%-d %b")

    def group(self, shows: list[Show]) -> list[dict]:
        """Shows -> [{film, rows: [{cinema, chips}]}] sorted by how much a film is playing."""
        by_film: dict[str, dict[str, list[Show]]] = defaultdict(lambda: defaultdict(list))
        for s in shows:
            by_film[s.film][s.cinema].append(s)
        out = []
        for slug, by_cinema in by_film.items():
            rows = []
            for cslug, ss in sorted(by_cinema.items(), key=lambda kv: self.rank[kv[0]]):
                rows.append({"cinema": self.cinemas[cslug], "shows": sorted(ss, key=lambda s: s.starts_at)})
            out.append({"film": self.film(slug), "rows": rows, "count": sum(len(r["shows"]) for r in rows)})
        out.sort(key=lambda g: (-g["count"], g["film"]["title"]))
        return out

    def filter_options(self, shows: list[Show]) -> dict:
        cities = sorted({self.cinemas[s.cinema].city for s in shows})
        cins = sorted({s.cinema for s in shows}, key=self.rank.get)
        films = sorted({s.film for s in shows}, key=lambda f: self.d.films[f]["title"].lower())
        formats = [f for f in ["STANDARD", "VIP", "IMAX", "4DX", "MX4D", "KIDS"] if any(s.format == f for s in shows)]
        langs = sorted({s.language for s in shows if s.language})
        return {
            "cities": cities,
            "cinemas": [(c, self.cinemas[c].name) for c in cins],
            "films": [(f, self.d.films[f]["title"]) for f in films],
            "formats": formats,
            "languages": langs,
        }

    def horizon_notes(self, last_day: date, chains: set[str] | None = None) -> list[str]:
        notes = []
        for chain, until in sorted(self.d.chain_horizon.items()):
            if chains is not None and chain not in chains:
                continue
            if until < last_day:
                notes.append(f"{self.chains[chain].name} hasn't published times past {until:%a %-d %b} yet.")
        return notes

    def render(self, template: str, path: str, **ctx) -> None:
        depth = path.count("/")
        root = "../" * depth or "./"
        html = self.env.get_template(template).render(
            root=root, now=self.d.now, today=self.today, chains=self.chains,
            updated=self.d.chain_updated, page_path=path, asset_v=self.asset_v, **ctx)
        out = SITE_DIR / path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html, encoding="utf-8")

    # pages -----------------------------------------------------------
    def build(self) -> None:
        if SITE_DIR.exists():
            shutil.rmtree(SITE_DIR)
        SITE_DIR.mkdir(parents=True)
        shutil.copytree(STATIC_DIR, SITE_DIR / "assets")

        shows = self.d.shows
        days = sorted({s.day for s in shows if s.day >= self.today}) or [self.today]
        if self.today not in days:
            days.insert(0, self.today)
        last_day = days[-1]
        day_tabs = [{"date": d, "label": self.days_label(d), "href": "showtimes/" if d == self.today else f"showtimes/{d.isoformat()}/"} for d in days]

        # showtimes, one page per day
        for d in days:
            todays = [s for s in shows if s.day == d]
            path = "showtimes/index.html" if d == self.today else f"showtimes/{d.isoformat()}/index.html"
            self.render("showtimes.html", path, day=d, day_tabs=day_tabs, groups=self.group(todays),
                        options=self.filter_options(todays), total=len(todays),
                        notes=self.horizon_notes(d) if d > self.today else [], nav="showtimes")
        self.render("redirect.html", "index.html", target="showtimes/")

        # movies grid + one page per film
        showing = defaultdict(list)
        for s in shows:
            showing[s.film].append(s)
        now_films = sorted(showing, key=lambda f: -len(showing[f]))
        cards = []
        for slug in now_films:
            f = self.film(slug)
            f["count"] = len(showing[slug])
            f["cinema_count"] = len({s.cinema for s in showing[slug]})
            f["next_show"] = next((s for s in showing[slug] if s.starts_at >= self.d.now), None)
            cards.append(f)
        coming_cards = self._coming_cards()
        genres = sorted({g for c in cards for g in c["genres_list"]})
        self.render("movies.html", "movies/index.html", films=cards, coming=coming_cards, genres=genres, nav="movies")

        for slug in now_films:
            fs = showing[slug]
            fdays = sorted({s.day for s in fs})
            by_day = [{"date": d, "label": self.days_label(d), "groups": self.group([s for s in fs if s.day == d])} for d in fdays]
            chains_here = {self.cinemas[s.cinema].chain for s in fs}
            self.render("movie.html", f"movies/{slug}/index.html", film=self.film(slug), by_day=by_day,
                        options=self.filter_options(fs), total=len(fs),
                        notes=self.horizon_notes(fdays[-1], chains_here) if fdays else [], nav="movies")
        for c in coming_cards:
            self.render("movie.html", f"movies/{c['slug']}/index.html", film=c, by_day=[], options=None,
                        total=0, notes=[], nav="coming")

        # cinemas
        cinema_cards = []
        for slug, cin in self.cinemas.items():
            cs = [s for s in shows if s.cinema == slug]
            today_films = {s.film for s in cs if s.day == self.today}
            cinema_cards.append({"cinema": cin, "chain": self.chains[cin.chain], "films_today": len(today_films),
                                 "formats": sorted({s.format for s in cs}), "has_data": bool(cs)})
            cdays = sorted({s.day for s in cs})
            by_day = [{"date": d, "label": self.days_label(d), "groups": self.group([s for s in cs if s.day == d])} for d in cdays]
            self.render("cinema.html", f"cinemas/{slug}/index.html", cinema=cin, chain=self.chains[cin.chain],
                        by_day=by_day, formats=sorted({s.format for s in cs}), nav="cinemas",
                        updated_at=self.d.chain_updated.get(cin.chain))
        cities = sorted({c["cinema"].city for c in cinema_cards})
        chain_names = sorted({c["chain"].name for c in cinema_cards})
        self.render("cinemas.html", "cinemas/index.html", cards=cinema_cards, cities=cities,
                    chain_names=chain_names, nav="cinemas")

        # coming soon
        by_month = defaultdict(list)
        for c in coming_cards:
            key = c["release"][:7] if c["release"] else "tbc"
            by_month[key].append(c)
        months = []
        for k in sorted(by_month, key=lambda k: (k == "tbc", k)):
            label = "Date TBC" if k == "tbc" else datetime.strptime(k, "%Y-%m").strftime("%B %Y")
            months.append({"label": label, "films": sorted(by_month[k], key=lambda c: (c["release"] or "9999", c["title"]))})
        self.render("coming_soon.html", "coming-soon/index.html", months=months, chain_names=sorted(
            {self.chains[ch].name for c in coming_cards for ch in c["chains"]}), nav="coming")

        # status
        runs = store.load_runs()
        latest = {}
        for r in runs:
            latest[r["chain"]] = r
        self.render("status.html", "status/index.html", latest=latest, runs=list(reversed(runs[-40:])),
                    weak=self.d.weak_matches, horizon=self.d.chain_horizon, nav="")

        self._write_api(now_films)
        self._write_pwa()

    def _coming_cards(self) -> list[dict]:
        out = []
        for c in self.d.coming:
            f = self.film(c["film"])
            f["release"] = c["release_date"]
            f["chains"] = c["chains"]
            f["chain_names"] = [self.chains[ch].name for ch in c["chains"] if ch in self.chains]
            out.append(f)
        return out

    def _write_api(self, now_films: list[str]) -> None:
        api = SITE_DIR / "api"
        api.mkdir(exist_ok=True)
        keep = ("title", "original_title", "synopsis", "runtime", "genres", "release_date", "poster_url",
                "trailer_url", "cast", "directors", "age_rating", "tmdb_id")
        (api / "showtimes.json").write_text(json.dumps(
            {"generated_at": self.d.now.isoformat(timespec="seconds"), "showtimes": [s.as_json() for s in self.d.shows]},
            ensure_ascii=False))
        films = {slug: {k: self.d.films[slug].get(k) for k in keep} for slug in now_films}
        for c in self.d.coming:
            films[c["film"]] = {**{k: self.d.films[c["film"]].get(k) for k in keep}, "coming_soon": c}
        (api / "films.json").write_text(json.dumps(films, ensure_ascii=False))
        (api / "cinemas.json").write_text(json.dumps(
            [{"slug": c.slug, "name": c.name, "chain": c.chain, "city": c.city, "address": c.address, "phone": c.phone}
             for c in self.cinemas.values()], ensure_ascii=False))

    def _write_pwa(self) -> None:
        version = self.d.now.strftime("%Y%m%d%H%M")
        sw = (STATIC_DIR / "sw.js").read_text().replace("__VERSION__", version)
        (SITE_DIR / "sw.js").write_text(sw)
        (SITE_DIR / "manifest.webmanifest").write_text(json.dumps({
            "name": "Showtimes.lb",
            "short_name": "Showtimes",
            "description": "Every movie showtime in Lebanon in one place.",
            "start_url": "./showtimes/",
            "scope": "./",
            "display": "standalone",
            "background_color": "#ffffff",
            "theme_color": "#ffffff",
            "icons": [
                {"src": "assets/icon-192.png", "sizes": "192x192", "type": "image/png"},
                {"src": "assets/icon-512.png", "sizes": "512x512", "type": "image/png"},
                {"src": "assets/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            ],
        }, indent=1))
        (SITE_DIR / ".nojekyll").write_text("")


def _as_date(d) -> date:
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, str):
        return date.fromisoformat(d[:10])
    return d


def build(fetch_tmdb: bool = True) -> None:
    data = collect(fetch_tmdb=fetch_tmdb)
    log.info("building site: %d showtimes, %d films showing, %d coming soon",
             len(data.shows), len({s.film for s in data.shows}), len(data.coming))
    Site(data).build()
    log.info("done -> %s", SITE_DIR)

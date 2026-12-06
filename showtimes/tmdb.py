"""Film details from TMDB (posters, synopsis, cast, trailer).

Works with either kind of TMDB credential in TMDB_API_KEY: the short v3 "API key"
or the long v4 "Read Access Token" (starts with "eyJ").
"""

from __future__ import annotations

import logging
import os
import re
from datetime import date

import httpx
from rapidfuzz import fuzz

log = logging.getLogger(__name__)

API = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p/"


def _load_dotenv() -> None:
    from . import ROOT
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


class TMDB:
    def __init__(self, key: str | None = None):
        _load_dotenv()
        self.key = key or os.environ.get("TMDB_API_KEY", "").strip()
        headers, self.params = {"Accept": "application/json"}, {}
        if self.key.startswith("eyJ"):
            headers["Authorization"] = f"Bearer {self.key}"
        elif self.key:
            self.params = {"api_key": self.key}
        self.client = httpx.Client(headers=headers, timeout=20)

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    def _get(self, path: str, **params) -> dict:
        r = self.client.get(API + path, params={**self.params, **params})
        r.raise_for_status()
        return r.json()

    def search(self, title: str, year: int | None = None, runtime: int | None = None) -> int | None:
        """Best TMDB id for a cinema title, or None if nothing is a confident match."""
        if not self.enabled:
            return None
        query = re.sub(r"\s+", " ", title).strip()
        candidates = []
        for y in ([year] if year else []) + [None]:
            try:
                params = {"query": query, "include_adult": "false"}
                if y:
                    params["primary_release_year"] = y
                candidates = self._get("/search/movie", **params).get("results", [])
            except httpx.HTTPError as e:
                log.warning("TMDB search failed for %r: %s", title, e)
                return None
            if candidates:
                break

        this_year = date.today().year
        best, best_score = None, 0.0
        for c in candidates[:8]:
            names = [c.get("title", ""), c.get("original_title", "")]
            score = max(fuzz.token_sort_ratio(query.lower(), n.lower()) for n in names if n)
            rel = (c.get("release_date") or "")[:4]
            if rel.isdigit():
                # what's in cinemas is almost always recent, unless it's a re-release
                age = this_year - int(rel)
                score += 8 if age <= 1 else (0 if age <= 3 else -6)
            score += min(c.get("popularity", 0), 50) / 25
            if score > best_score:
                best, best_score = c, score
        if best and best_score >= 75:
            return best["id"]
        return None

    def details(self, tmdb_id: int) -> dict:
        d = self._get(f"/movie/{tmdb_id}", append_to_response="videos,credits,release_dates")
        trailer = None
        for v in d.get("videos", {}).get("results", []):
            if v.get("site") == "YouTube" and v.get("type") == "Trailer":
                trailer = f"https://www.youtube.com/watch?v={v['key']}"
                if v.get("official"):
                    break
        cast = [c["name"] for c in d.get("credits", {}).get("cast", [])[:6]]
        directors = [c["name"] for c in d.get("credits", {}).get("crew", []) if c.get("job") == "Director"]
        return {
            "tmdb_id": tmdb_id,
            "title": d.get("title"),
            "original_title": d.get("original_title"),
            "synopsis": d.get("overview") or None,
            "runtime": d.get("runtime") or None,
            "genres": [g["name"] for g in d.get("genres", [])],
            "release_date": d.get("release_date") or None,
            "poster_url": IMG + "w500" + d["poster_path"] if d.get("poster_path") else None,
            "backdrop_url": IMG + "w1280" + d["backdrop_path"] if d.get("backdrop_path") else None,
            "trailer_url": trailer,
            "cast": cast,
            "directors": directors,
            "original_language": d.get("original_language"),
            "tmdb_rating": round(d["vote_average"], 1) if d.get("vote_count", 0) >= 20 else None,
        }

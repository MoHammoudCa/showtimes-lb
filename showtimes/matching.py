"""Working out that "MAR CHARBEL MOVIE" at Cinemacity and "Charbel: The Movie" at Grand are one film.

Order of checks:
  1. config/aliases.yaml (a manual answer always wins)
  2. exact match on the normalised title
  3. fuzzy match on the normalised title, with the runtime as a sanity check
  4. otherwise it's a new film
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from rapidfuzz import fuzz

from . import config

# bits chains bolt onto titles that don't change which film it is
NOISE = [
    r"\(re-?release\)", r"\bre-?release\b", r"\(gc\)", r"\(vip\)", r"\(imax\)", r"\(4dx\)", r"\(mx4d\)",
    r"\(arabic\)", r"\barabic\b", r"\(english\)", r"\(french\)", r"\(dubbed\)", r"\bdubbed\b",
    r"\(brand new\)", r"[’']?\s*extended\b", r"\(\d{4}\)", r"\b3d\b", r"\b2d\b",
]
ARABIC_DIACRITICS = re.compile(r"[ً-ْٰـ]")
ARABIC_LETTERS = re.compile(r"[؀-ۿ]+")
DIGIT_SOUNDS = str.maketrans({"7": "h", "3": "a", "2": "a", "5": "kh", "8": "gh"})
FILLER = {"the", "a", "an", "movie", "film", "el", "al", "le", "la", "les"}


def normalise_title(title: str) -> str:
    t = unicodedata.normalize("NFKC", title).lower()
    t = ARABIC_DIACRITICS.sub("", t)
    # chains often write "English title عربي" — keep only the latin part when there is one
    latin = ARABIC_LETTERS.sub(" ", t).strip()
    if re.search(r"[a-z]", latin):
        t = latin
    for pat in NOISE:
        t = re.sub(pat, " ", t)
    t = t.replace("&", " and ")
    t = re.sub(r"[^\w\s]", " ", t)
    # arabizi digits only when mixed into words ("mo7taram"), not standalone numbers ("part 2")
    t = " ".join(w.translate(DIGIT_SOUNDS) if re.search(r"[a-z]\d|\d[a-z]", w) else w for w in t.split())
    return " ".join(t.split())


def key(title: str) -> str:
    """Looser form used for comparing: drops filler words and spaces."""
    words = [w for w in normalise_title(title).split() if w not in FILLER]
    return "".join(words) or normalise_title(title).replace(" ", "")


def slugify(text: str) -> str:
    t = normalise_title(text)
    t = re.sub(r"\s+", "-", t.strip())
    return re.sub(r"[^a-z0-9؀-ۿ-]", "", t) or "film"


@dataclass
class Match:
    slug: str
    score: float        # 100 = certain
    method: str         # alias / exact / fuzzy / new


class FilmMatcher:
    def __init__(self, films: dict[str, dict]):
        # films: slug -> film record (needs at least "title", optional "runtime", "titles")
        self.films = films
        self.aliases = {k.strip().lower(): v for k, v in config.aliases().items()}
        self._index: dict[str, str] = {}
        for slug, f in films.items():
            for t in [f.get("title", "")] + f.get("titles", []):
                if t:
                    self._index.setdefault(key(t), slug)

    def match(self, raw_title: str, runtime: int | None = None) -> Match:
        a = self.aliases.get(raw_title.strip().lower())
        if a:
            return Match(a, 100, "alias")

        k = key(raw_title)
        if k in self._index:
            return Match(self._index[k], 100, "exact")

        best, best_score = None, 0.0
        for other_key, slug in self._index.items():
            score = fuzz.ratio(k, other_key)
            # "dune" vs "dune part two" should not merge, so also check partial match cautiously
            if score < 88:
                partial = fuzz.partial_ratio(k, other_key)
                shorter = min(len(k), len(other_key))
                if partial >= 95 and shorter >= 8 and abs(len(k) - len(other_key)) <= 8:
                    score = max(score, partial - 5)
            if score > best_score:
                best, best_score = slug, score

        if best and best_score >= 88:
            known = self.films[best].get("runtime")
            if runtime and known and abs(runtime - known) > 15:
                return Match(self._new_slug(raw_title), 0, "new")
            return Match(best, best_score, "fuzzy")
        return Match(self._new_slug(raw_title), 0, "new")

    def _new_slug(self, raw_title: str) -> str:
        base = slugify(raw_title)
        slug, n = base, 2
        while slug in self.films and key(self.films[slug].get("title", "")) != key(raw_title):
            slug = f"{base}-{n}"
            n += 1
        return slug

    def add(self, slug: str, record: dict) -> None:
        self.films[slug] = record
        for t in [record.get("title", "")] + record.get("titles", []):
            if t:
                self._index.setdefault(key(t), slug)

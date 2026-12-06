from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime

from . import BEIRUT


@dataclass
class Showtime:
    cinema: str                  # cinema slug from config/cinemas.yaml
    raw_title: str               # title exactly as the chain writes it
    starts_at: datetime          # timezone-aware, Beirut time
    raw_format: str = ""         # e.g. "GOLD", "Standard", "Grand Class"
    format: str = "STANDARD"     # normalised, see config/formats.yaml
    language: str | None = None  # EN / AR / FR / ...
    booking_url: str | None = None
    sold_out: bool = False
    seats_left: int | None = None   # free seats when last scraped, if the chain tells us
    runtime: int | None = None   # minutes, if the chain gives it
    age_rating: str | None = None
    poster_url: str | None = None
    source_url: str | None = None
    film: str | None = None      # film slug, filled in at build time

    def to_dict(self) -> dict:
        d = asdict(self)
        d["starts_at"] = self.starts_at.isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> Showtime:
        d = dict(d)
        d["starts_at"] = datetime.fromisoformat(d["starts_at"]).astimezone(BEIRUT)
        return cls(**d)


@dataclass
class ComingSoon:
    chain: str
    raw_title: str
    release_date: date | None = None   # None means "date TBC"
    poster_url: str | None = None
    source_url: str | None = None
    runtime: int | None = None
    genres: list[str] = field(default_factory=list)
    synopsis: str | None = None
    film: str | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["release_date"] = self.release_date.isoformat() if self.release_date else None
        return d

    @classmethod
    def from_dict(cls, d: dict) -> ComingSoon:
        d = dict(d)
        if d.get("release_date"):
            d["release_date"] = date.fromisoformat(d["release_date"])
        return cls(**d)


@dataclass
class ScrapeResult:
    chain: str
    showtimes: list[Showtime] = field(default_factory=list)
    coming_soon: list[ComingSoon] = field(default_factory=list)
    scraped_at: datetime = field(default_factory=lambda: datetime.now(BEIRUT))
    ran_on: str = "cloud"
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "chain": self.chain,
            "scraped_at": self.scraped_at.isoformat(),
            "ran_on": self.ran_on,
            "warnings": self.warnings,
            "showtimes": [s.to_dict() for s in sorted(self.showtimes, key=lambda s: (s.starts_at, s.cinema, s.raw_title))],
            "coming_soon": [c.to_dict() for c in self.coming_soon],
        }

    @classmethod
    def from_dict(cls, d: dict) -> ScrapeResult:
        return cls(
            chain=d["chain"],
            scraped_at=datetime.fromisoformat(d["scraped_at"]).astimezone(BEIRUT),
            ran_on=d.get("ran_on", "cloud"),
            warnings=d.get("warnings", []),
            showtimes=[Showtime.from_dict(s) for s in d.get("showtimes", [])],
            coming_soon=[ComingSoon.from_dict(c) for c in d.get("coming_soon", [])],
        )

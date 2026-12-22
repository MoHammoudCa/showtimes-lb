from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import yaml

from . import CONFIG_DIR


@dataclass(frozen=True)
class Chain:
    key: str
    name: str
    website: str


@dataclass(frozen=True)
class Cinema:
    slug: str
    chain: str
    name: str
    short_name: str
    source_name: str
    city: str
    address: str
    phone: str | None
    active: bool = True
    booking_url: str | None = None    # used when a chain has no per-show booking links
    booking_note: str | None = None

    @property
    def maps_url(self) -> str:
        from urllib.parse import quote_plus
        return "https://www.google.com/maps/search/?api=1&query=" + quote_plus(f"{self.name}, {self.address}, Lebanon")


def _load(name: str) -> dict:
    with open(CONFIG_DIR / name, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


@lru_cache
def chains() -> dict[str, Chain]:
    raw = _load("cinemas.yaml")["chains"]
    return {k: Chain(key=k, **v) for k, v in raw.items()}


@lru_cache
def cinemas(include_inactive: bool = False) -> list[Cinema]:
    raw = _load("cinemas.yaml")["cinemas"]
    out = [Cinema(**c) for c in raw]
    return out if include_inactive else [c for c in out if c.active]


def cinemas_for_chain(chain: str, include_inactive: bool = False) -> list[Cinema]:
    return [c for c in cinemas(include_inactive) if c.chain == chain]


def cinema_by_source_name(chain: str, source_name: str, include_inactive: bool = False) -> Cinema | None:
    """Find a branch from the name the chain's site uses. Loose match: case and spacing don't matter,
    and either side may contain the other ("ABC Verdun" vs "Grand ABC Verdun")."""
    wanted = " ".join(source_name.lower().split())
    for c in cinemas_for_chain(chain, include_inactive):
        mine = c.source_name.lower()
        if wanted == mine or mine in wanted or wanted in mine:
            return c
    return None


def is_hidden_branch(chain: str, source_name: str) -> bool:
    """A branch we know but switched off (active: false): skip it quietly instead of warning."""
    c = cinema_by_source_name(chain, source_name, include_inactive=True)
    return c is not None and not c.active


@lru_cache
def format_rules() -> dict:
    return _load("formats.yaml")


@lru_cache
def aliases() -> dict[str, str]:
    return _load("aliases.yaml").get("aliases") or {}


def normalise_format(raw: str | None) -> str:
    cfg = format_rules()
    text = (raw or "").lower()
    for rule in cfg["rules"]:
        if rule["match"] in text:
            return rule["format"]
    return cfg["default"]


def format_label(fmt: str) -> str:
    return format_rules()["labels"].get(fmt, fmt.title())

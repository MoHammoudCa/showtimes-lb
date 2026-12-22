from __future__ import annotations

from importlib import import_module

from .base import Scraper

# chain key -> "module:Class"
REGISTRY = {
    "vox": "vox:VoxScraper",
    "grand": "grand:GrandScraper",
    "cinemacity": "cinemacity:CinemacityScraper",
    "cinemall": "cinemall:CinemallScraper",
    "metropolis": "metropolis:MetropolisScraper",
    "empire": "empire:EmpireScraper",
}


def get_scraper(chain: str) -> type[Scraper]:
    module, cls = REGISTRY[chain].split(":")
    return getattr(import_module(f".{module}", __name__), cls)


def available() -> list[str]:
    """Chains that have a scraper and at least one active branch."""
    from ..config import cinemas
    active = {c.chain for c in cinemas()}
    out = []
    for chain in REGISTRY:
        if chain not in active:
            continue
        try:
            get_scraper(chain)
            out.append(chain)
        except (ImportError, AttributeError):
            pass
    return out

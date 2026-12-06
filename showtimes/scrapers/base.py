from __future__ import annotations

from abc import ABC, abstractmethod

from ..http import Fetcher
from ..models import ScrapeResult


class Scraper(ABC):
    chain: str = ""

    def __init__(self, fetcher: Fetcher | None = None):
        self.fetcher = fetcher or Fetcher()

    @abstractmethod
    def fetch(self) -> ScrapeResult:
        """Pull every published showtime and coming-soon title for this chain."""

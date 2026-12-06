"""A small, polite HTTP client shared by all scrapers."""

from __future__ import annotations

import time

import httpx

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36 Showtimes.lb (personal showtimes guide)"
)


class Fetcher:
    def __init__(self, delay: float = 1.0, retries: int = 3, timeout: float = 30.0):
        self.delay = delay
        self.retries = retries
        self.client = httpx.Client(
            headers={
                "User-Agent": USER_AGENT,
                "Accept-Language": "en-US,en;q=0.9",
            },
            timeout=timeout,
            follow_redirects=True,
        )
        self._last = 0.0
        self._cache: dict[str, httpx.Response] = {}

    def get(self, url: str, **kwargs) -> httpx.Response:
        key = url + repr(sorted(kwargs.get("params", {}).items()) if kwargs.get("params") else "")
        if key in self._cache:
            return self._cache[key]

        last_error: Exception | None = None
        for attempt in range(1, self.retries + 1):
            wait = self.delay - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            try:
                self._last = time.monotonic()
                resp = self.client.get(url, **kwargs)
                if resp.status_code >= 500 or resp.status_code == 429:
                    raise httpx.HTTPStatusError(f"{resp.status_code} from {url}", request=resp.request, response=resp)
                resp.raise_for_status()
                self._cache[key] = resp
                return resp
            except (httpx.HTTPError,) as e:
                last_error = e
                # 4xx other than 429 won't fix itself, don't hammer
                if isinstance(e, httpx.HTTPStatusError) and 400 <= e.response.status_code < 500 and e.response.status_code != 429:
                    break
                time.sleep(2 ** attempt)
        raise last_error  # type: ignore[misc]

    def get_json(self, url: str, **kwargs):
        return self.get(url, **kwargs).json()

    def close(self):
        self.client.close()

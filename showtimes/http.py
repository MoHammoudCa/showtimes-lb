"""A small, polite HTTP client shared by all scrapers.

Pass impersonate="chrome" for sites that hang on non-browser clients from cloud servers (VOX):
the request then goes through curl_cffi with a real Chrome TLS/HTTP2 fingerprint.
"""

from __future__ import annotations

import time

import httpx

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36 Showtimes.lb (personal showtimes guide)"
)


class FetchError(Exception):
    def __init__(self, status: int, url: str):
        super().__init__(f"{status} from {url}")
        self.status = status


class Fetcher:
    def __init__(self, delay: float = 1.0, retries: int = 3, timeout: float = 30.0,
                 impersonate: str | None = None):
        self.delay = delay
        self.retries = retries
        self.impersonate = impersonate
        if impersonate:
            from curl_cffi import requests as cffi

            # leave the User-Agent alone: it has to match the browser being impersonated
            self.client = cffi.Session(impersonate=impersonate, timeout=timeout,
                                       headers={"Accept-Language": "en-US,en;q=0.9"})
            self._errors: tuple[type[Exception], ...] = (FetchError, cffi.exceptions.RequestException)
        else:
            self.client = httpx.Client(
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept-Language": "en-US,en;q=0.9",
                },
                timeout=timeout,
                follow_redirects=True,
            )
            self._errors = (FetchError, httpx.HTTPError)
        self._last = 0.0
        self._cache: dict[str, object] = {}

    def get(self, url: str, **kwargs):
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
                if resp.status_code >= 400:
                    raise FetchError(resp.status_code, url)
                self._cache[key] = resp
                return resp
            except self._errors as e:
                last_error = e
                # 4xx other than 429 won't fix itself, don't hammer
                if isinstance(e, FetchError) and 400 <= e.status < 500 and e.status != 429:
                    break
                time.sleep(2 ** attempt)
        raise last_error  # type: ignore[misc]

    def get_json(self, url: str, **kwargs):
        return self.get(url, **kwargs).json()

    def close(self):
        self.client.close()

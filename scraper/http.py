"""Polite HTTP client: identifiable user agent, robots.txt, per-host rate limit."""
from __future__ import annotations

import gzip
import json
import logging
import ssl
import time
import urllib.error
import urllib.request
import urllib.robotparser
from urllib.parse import urlsplit

log = logging.getLogger(__name__)


class RobotsDisallowed(Exception):
    pass


def _ssl_context() -> ssl.SSLContext:
    """Verify certificates against certifi's CA bundle when available.

    Some Windows machines have an outdated root store (e.g. Let's Encrypt's ECDSA chain fails
    with "certificate has expired"). certifi ships current roots. Verification stays on.
    """
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


class Http:
    def __init__(self, user_agent: str, min_interval: float = 2.0, timeout: float = 30):
        self.user_agent = user_agent
        self.min_interval = min_interval
        self.timeout = timeout
        self._last_request: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self.request_count = 0
        self.cache: dict = {}   # per-run scratch space for adapters (e.g. shared cinema lists)
        self._ssl = _ssl_context()

    # -- internals ---------------------------------------------------------
    def _wait(self, host: str) -> None:
        last = self._last_request.get(host)
        if last is not None:
            delay = self.min_interval - (time.monotonic() - last)
            if delay > 0:
                time.sleep(delay)
        self._last_request[host] = time.monotonic()

    def _raw_get(self, url: str, headers: dict | None = None) -> bytes:
        host = urlsplit(url).netloc
        self._wait(host)
        req = urllib.request.Request(url, headers={
            "User-Agent": self.user_agent,
            "Accept-Encoding": "gzip",
            "Accept-Language": "de-DE,de;q=0.9,en;q=0.5",
            **(headers or {}),
        })
        self.request_count += 1
        with urllib.request.urlopen(req, timeout=self.timeout, context=self._ssl) as resp:
            data = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                data = gzip.decompress(data)
            return data

    def _robots_for(self, url: str) -> urllib.robotparser.RobotFileParser | None:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                rp.parse(self._raw_get(origin + "/robots.txt").decode("utf-8", "replace").splitlines())
            except urllib.error.HTTPError as e:
                if 400 <= e.code < 500:
                    rp.parse([])          # no robots.txt -> everything allowed
                else:
                    rp = None             # server trouble -> stay away this run
            except (urllib.error.URLError, TimeoutError):
                rp = None
            self._robots[origin] = rp
        return self._robots[origin]

    # -- public API ----------------------------------------------------------
    def check_allowed(self, url: str) -> None:
        """Raise RobotsDisallowed unless robots.txt lets us fetch url (also used before
        opening a page in a browser) - and apply the per-host rate limit."""
        rp = self._robots_for(url)
        if rp is None:
            raise RobotsDisallowed(f"robots.txt unavailable for {url}; not fetching")
        if not rp.can_fetch(self.user_agent, url):
            raise RobotsDisallowed(f"robots.txt disallows {url}")

    def get(self, url: str, headers: dict | None = None, check_robots: bool = True) -> bytes:
        if check_robots:
            self.check_allowed(url)
        log.debug("GET %s", url)
        return self._raw_get(url, headers)

    def get_text(self, url: str, **kw) -> str:
        return self.get(url, **kw).decode("utf-8", "replace")

    def get_json(self, url: str, **kw):
        headers = {"Accept": "application/json", **(kw.pop("headers", None) or {})}
        return json.loads(self.get(url, headers=headers, **kw).decode("utf-8"))

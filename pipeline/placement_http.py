#!/usr/bin/env python3
"""Shared stdlib HTTP fetcher with per-host pacing, safe robots.txt cache, and retry flags.

Never sleeps or fetches robots.txt under a global lock. Never caches transient
5xx/429/timeout robots.txt errors as permanent rules.
Stdlib only (Python 3.11+).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import datetime as dt
import hashlib
import http.client
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser

USER_AGENT = 'ResearchRankings placement data collector (public academic research; https://github.com/eding42/researchrankings)'
MAX_RESPONSE_BYTES = 15 * 1024 * 1024  # 15 MiB safety cap
RETRYABLE_REASONS = frozenset({'timeout', 'http_5xx', 'http_429', 'network', 'http_protocol', 'robots_transient'})
MULTI_SPACE_RE = re.compile(r'\s+')


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compact(text: str) -> str:
    return MULTI_SPACE_RE.sub(' ', (text or '').strip())


def canonical_url(url: str) -> str:
    u = (url or '').strip()
    if not u:
        return ''
    parts = urllib.parse.urlsplit(u)
    path = parts.path.rstrip('/') if parts.path != '/' else ''
    return urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ''))


def host_of(url: str) -> str:
    return urllib.parse.urlsplit(url).netloc.lower()


def interleave_by_host(items: list, url_fn) -> list:
    """Round-robin items across hosts so worker threads never hammer one server."""
    buckets: dict[str, deque] = {}
    for item in items:
        h = host_of(url_fn(item) or '')
        buckets.setdefault(h, deque()).append(item)
    out = []
    keys = list(buckets.keys())
    while keys:
        next_keys = []
        for k in keys:
            q = buckets[k]
            out.append(q.popleft())
            if q:
                next_keys.append(k)
        keys = next_keys
    return out


@dataclass
class FetchResult:
    url: str
    final_url: str
    status: int | None
    content_type: str
    body: bytes
    observed_at: str
    response_sha256: str | None
    error: str | None = None
    blocked_reason: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.status == 200 and bool(self.body)

    @property
    def retryable(self) -> bool:
        return self.blocked_reason in RETRYABLE_REASONS


class HostPacer:
    """Thread-safe per-host rate limiter that never sleeps under a global lock."""

    def __init__(self, min_delay: float = 0.5) -> None:
        self.min_delay = max(0.0, float(min_delay))
        self._meta_lock = threading.Lock()
        self._host_locks: dict[str, threading.Lock] = {}
        self._last_by_host: dict[str, float] = {}

    def _lock_for(self, host: str) -> threading.Lock:
        with self._meta_lock:
            lock = self._host_locks.get(host)
            if lock is None:
                lock = threading.Lock()
                self._host_locks[host] = lock
            return lock

    def wait(self, url: str) -> None:
        if self.min_delay <= 0:
            return
        host = host_of(url)
        hlock = self._lock_for(host)
        with hlock:
            now = time.monotonic()
            prev = self._last_by_host.get(host, 0.0)
            delay = self.min_delay - (now - prev)
            if delay > 0:
                time.sleep(delay)
            self._last_by_host[host] = time.monotonic()


class RobotsCache:
    """Per-origin robots.txt checker; never blocks other origins or caches 5xx/429."""

    def __init__(self, user_agent: str = USER_AGENT, timeout: float = 10.0) -> None:
        self.user_agent = user_agent
        self.timeout = timeout
        self._meta_lock = threading.Lock()
        self._origin_locks: dict[str, threading.Lock] = {}
        self._cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def _lock_for(self, origin: str) -> threading.Lock:
        with self._meta_lock:
            lock = self._origin_locks.get(origin)
            if lock is None:
                lock = threading.Lock()
                self._origin_locks[origin] = lock
            return lock

    def check(self, url: str) -> tuple[bool, str | None]:
        """Return (allowed, block_reason). block_reason is None when allowed."""
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ('http', 'https') or not parts.netloc:
            return False, 'invalid_url'
        origin = f'{parts.scheme}://{parts.netloc}'.lower()
        with self._meta_lock:
            cached = origin in self._cache
            rp = self._cache.get(origin)
        if not cached:
            with self._lock_for(origin):
                with self._meta_lock:
                    cached = origin in self._cache
                    rp = self._cache.get(origin)
                if not cached:
                    rp, transient_err = self._fetch_robots(origin)
                    if transient_err:
                        return False, 'robots_transient'
                    with self._meta_lock:
                        self._cache[origin] = rp
        if rp is None:
            return True, None
        return (True, None) if rp.can_fetch(self.user_agent, url) else (False, 'robots_disallowed')

    def _fetch_robots(self, origin: str) -> tuple[urllib.robotparser.RobotFileParser | None, bool]:
        rp = urllib.robotparser.RobotFileParser()
        try:
            req = urllib.request.Request(origin + '/robots.txt', headers={'User-Agent': self.user_agent})
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                text = resp.read(512 * 1024).decode('utf-8', errors='replace')
            rp.parse(text.splitlines())
            return rp, False
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 410):
                return None, False
            if exc.code in (401, 403):
                # Conservative: disallow when origin explicitly forbids robots.txt access.
                rp.parse(['User-agent: *', 'Disallow: /'])
                return rp, False
            # 429 / 5xx: do NOT cache permanently.
            return None, True
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException, ValueError):
            # Transient failure: do NOT cache permanently as allow OR disallow.
            return None, True


class PoliteFetcher:
    """Reusable HTTP client with per-host pacing, safe robots.txt, and size caps."""

    def __init__(
        self,
        min_delay: float = 0.5,
        timeout: float = 25.0,
        respect_robots: bool = True,
        user_agent: str = USER_AGENT,
    ) -> None:
        self.timeout = timeout
        self.respect_robots = respect_robots
        self.user_agent = user_agent
        self.pacer = HostPacer(min_delay=min_delay)
        self.robots = RobotsCache(user_agent=user_agent, timeout=min(10.0, timeout))

    def fetch(
        self,
        url: str,
        *,
        accept: str | None = None,
        referer: str | None = None,
        check_robots: bool | None = None,
    ) -> FetchResult:
        observed = utc_now()
        use_robots = self.respect_robots if check_robots is None else check_robots
        if use_robots:
            allowed, reason = self.robots.check(url)
            if not allowed:
                return FetchResult(
                    url=url, final_url=url, status=None, content_type='', body=b'',
                    observed_at=observed, response_sha256=None,
                    error=f'robots check failed: {reason}', blocked_reason=reason,
                )
        self.pacer.wait(url)
        headers = {'User-Agent': self.user_agent}
        if accept:
            headers['Accept'] = accept
        if referer:
            headers['Referer'] = referer
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                status = getattr(resp, 'status', 200)
                ctype = (resp.headers.get('Content-Type') or '').split(';')[0].strip().lower()
                final_url = resp.geturl() or url
                data = resp.read(MAX_RESPONSE_BYTES + 1)
                if len(data) > MAX_RESPONSE_BYTES:
                    return FetchResult(
                        url=url, final_url=final_url, status=status, content_type=ctype, body=b'',
                        observed_at=observed, response_sha256=None,
                        error=f'response exceeded {MAX_RESPONSE_BYTES} bytes', blocked_reason='too_large',
                    )
                return FetchResult(
                    url=url, final_url=final_url, status=status, content_type=ctype, body=data,
                    observed_at=observed, response_sha256=sha256_bytes(data),
                )
        except urllib.error.HTTPError as exc:
            code = exc.code
            if code == 429:
                reason = 'http_429'
            elif 400 <= code < 500:
                reason = 'http_4xx'
            else:
                reason = 'http_5xx'
            return FetchResult(
                url=url, final_url=getattr(exc, 'url', url) or url, status=code, content_type='', body=b'',
                observed_at=observed, response_sha256=None,
                error=f'HTTP {code}: {exc.reason}', blocked_reason=reason,
            )
        except TimeoutError as exc:
            return FetchResult(
                url=url, final_url=url, status=None, content_type='', body=b'',
                observed_at=observed, response_sha256=None,
                error=str(exc) or 'timeout', blocked_reason='timeout',
            )
        except http.client.HTTPException as exc:
            return FetchResult(
                url=url, final_url=url, status=None, content_type='', body=b'',
                observed_at=observed, response_sha256=None,
                error=f'{type(exc).__name__}: {exc}', blocked_reason='http_protocol',
            )
        except (urllib.error.URLError, OSError, ValueError) as exc:
            return FetchResult(
                url=url, final_url=url, status=None, content_type='', body=b'',
                observed_at=observed, response_sha256=None,
                error=str(exc), blocked_reason='network',
            )

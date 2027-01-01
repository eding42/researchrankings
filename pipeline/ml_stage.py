"""Shared state for the staged ML harvest: HTTP cache, JSONL files and one edition's paths."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request

from ml_editions import EDITIONS
import pdf_affiliations
from refresh_ml import atomic_write_json, utc_now
import s2_discovery
from source_api import MAILTO

ROOT = Path(__file__).resolve().parents[1]
STAGES = ("membership", "discover", "enrich", "pdf", "build", "gates")
USER_AGENT = f"ecerankings-harvest-ml/1.0 (mailto:{MAILTO})"
# Reviewed outcomes for papers whose page image disagreed with the publisher
# record (byline or document) or lost an author. Durable, unlike the staging
# tree, so a rebuild replays the same decisions. See resolve_checks().
RESOLUTIONS_PATH = ROOT / "data" / "refresh" / "ml-discrepancy-resolutions.jsonl"
# Papers whose official listing prints no authors. They stay members, earn no credit
# (aggregate skips empty bylines) and do not block byline_integrity.
AUTHORLESS_PATH = ROOT / "data" / "refresh" / "ml-authorless-papers.jsonl"


class HarvestError(RuntimeError):
    pass


class ChallengeError(HarvestError):
    """A bot challenge. Never treated as an empty result."""


class Fetcher:
    """Polite GET/POST with a raw-body disk cache keyed by method+URL+body."""

    INTERVALS = {
        "proceedings.iclr.cc": 1.0, "proceedings.neurips.cc": 1.0,
        "datasets-benchmarks-proceedings.neurips.cc": 1.0,
        "proceedings.mlr.press": 1.0, "api.semanticscholar.org": 1.1,
        "api.crossref.org": 0.3, "api2.openreview.net": 1.0, "api.openreview.net": 1.0,
        "api.openalex.org": 0.1,
        # arXiv's API terms ask for one request every three seconds.
        "export.arxiv.org": 3.0,
    }
    MAX_INTERVAL = 10.0

    def __init__(self, raw_dir, offline=False, attempts=6):
        self.raw_dir = Path(raw_dir)
        self.offline = offline
        self.attempts = attempts
        self.last = {}
        self.intervals = dict(self.INTERVALS)
        self.stats = Counter()
        self.last_headers = {}

    def _cache_path(self, method, url, data):
        digest = hashlib.sha256(f"{method} {url}\n".encode() + (data or b"")).hexdigest()
        host = urllib.parse.urlsplit(url).netloc
        return self.raw_dir / host / digest

    def _wait(self, host):
        interval = self.intervals.get(host, 1.0)
        delta = time.monotonic() - self.last.get(host, 0.0)
        if delta < interval:
            time.sleep(interval - delta)
        self.last[host] = time.monotonic()

    def get(self, url, *, data=None, headers=None, cache=True, ok_statuses=(200,)):
        """Return (status, body). Statuses in ok_statuses are cached and returned."""
        method = "POST" if data is not None else "GET"
        host = urllib.parse.urlsplit(url).netloc
        path = self._cache_path(method, url, data)
        if cache and path.with_suffix(".json").exists():
            meta = json.loads(path.with_suffix(".json").read_text())
            self.stats[f"{host}:cache_hits"] += 1
            return meta["status"], path.with_suffix(".body").read_bytes()
        if self.offline:
            raise HarvestError(f"--offline and no cached response for {url}")
        hdrs = {"User-Agent": USER_AGENT, "Accept": "*/*"}
        hdrs.update(headers or {})
        for attempt in range(self.attempts):
            self._wait(host)
            self.stats[f"{host}:requests"] += 1
            if attempt:
                self.stats[f"{host}:retries"] += 1
            req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
            status, body, retry_after = None, b"", None
            try:
                with urllib.request.urlopen(req, timeout=90) as response:
                    status, body = response.status, response.read()
                    self.last_headers[host] = dict(response.headers.items())
            except urllib.error.HTTPError as exc:
                status, body = exc.code, exc.read() or b""
                retry_after = (exc.headers or {}).get("Retry-After")
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if attempt + 1 < self.attempts:
                    time.sleep(min(60, 2 ** attempt))
                    continue
                raise HarvestError(f"Network failure for {url}: {type(exc).__name__}") from None
            if status in ok_statuses:
                if cache:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.with_suffix(".body").write_bytes(body)
                    path.with_suffix(".json").write_text(json.dumps({"url": url, "method": method, "status": status, "fetched_at": utc_now()}))
                return status, body
            if status == 403 and b"challenge" in body.lower():
                raise ChallengeError(f"Bot challenge from {host} (HTTP 403); authenticate or use another source")
            if status in (429, 500, 502, 503, 504) and attempt + 1 < self.attempts:
                if status == 429:
                    self.intervals[host] = min(self.MAX_INTERVAL, self.intervals.get(host, 1.0) * 1.5)
                try:
                    delay = float(retry_after) if retry_after else 2 ** attempt
                except ValueError:
                    delay = 2 ** attempt
                time.sleep(min(60, max(1, delay)))
                continue
            raise HarvestError(f"HTTP {status} for {url}: {body[:200]!r}")
        raise HarvestError(f"Retries exhausted for {url}")

    def get_json(self, url, **kwargs):
        if url.startswith(s2_discovery.BASE):
            client = getattr(self, '_s2_client', None)
            if client is None:
                client = self._s2_client = s2_discovery.Client(
                    self.raw_dir / 's2', offline=self.offline, attempts=self.attempts)
            parsed = urllib.parse.urlsplit(url)
            params = dict(urllib.parse.parse_qsl(parsed.query))
            headers = kwargs.get('headers') or {}
            if headers.get('x-api-key'):
                client.api_key = headers['x-api-key']
            try:
                return client.request(parsed.path.removeprefix('/graph/v1/'), params,
                                      ok_statuses=kwargs.get('ok_statuses', (200,)))
            except s2_discovery.S2Error as exc:
                raise HarvestError(str(exc)) from exc
        status, body = self.get(url, **kwargs)
        return status, (json.loads(body) if body else None)


def sha256_file(path):
    path = Path(path)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def read_jsonl(path):
    path = Path(path)
    if not path.exists():
        return []
    with path.open(encoding="utf8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def append_jsonl(path, row):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
        handle.flush()


class Edition:
    def __init__(self, venue, year, stage_root, fetcher, env_path):
        if (venue, year) not in EDITIONS:
            raise HarvestError(f"No edition config for {venue} {year} (see EDITIONS)")
        self.venue, self.year = venue, year
        self.config = EDITIONS[(venue, year)]
        self.dir = Path(stage_root) / venue / str(year)
        self.cache_dir = Path(stage_root) / "cache" / venue / str(year)
        self.fetcher = fetcher
        self.env_path = env_path
        self.state_path = self.dir / "state.json"
        self.state = json.loads(self.state_path.read_text()) if self.state_path.exists() else {}
        self.pdf_dir = Path(stage_root) / "pdf" / venue / str(year)
        self.prefer_pdf = True
        self.membership_path = self.dir / "membership.jsonl"
        self.discovery_path = self.dir / "discovery.jsonl"
        self.openalex_path = self.dir / "openalex.jsonl"
        self.pdf_fetch_path = self.dir / "pdf-fetch.jsonl"
        self.pdf_extract_path = self.dir / "pdf-extract.jsonl"
        self.pdf_verify_path = self.dir / "pdf-verify.jsonl"
        self.resolutions_path = RESOLUTIONS_PATH
        self.authorless_path = AUTHORLESS_PATH
        self.pdf_text_dir = self.dir / "pdf-text"
        self.works_path = self.cache_dir / "works.jsonl"

    def included(self):
        tracks = set(self.config["include_tracks"])
        return [m for m in read_jsonl(self.membership_path) if m["track"] in tracks]

    def save_state(self):
        atomic_write_json(self.state_path, self.state)

    def stage_inputs(self, stage):
        """Fingerprint of everything a stage reads; a change makes the stage run again."""
        if stage == "membership":
            return hashlib.sha256(json.dumps(self.config, sort_keys=True).encode()).hexdigest()
        files = {"discover": [self.membership_path], "pdf": [self.membership_path],
                 "enrich": [self.membership_path, self.discovery_path],
                 "build": [self.membership_path, self.discovery_path, self.openalex_path, self.pdf_extract_path,
                           self.pdf_verify_path, self.resolutions_path, self.authorless_path],
                 "gates": [self.works_path]}[stage]
        settings = {"pdf": f":extractor-v{pdf_affiliations.EXTRACTOR_VERSION}", "build": f":prefer_pdf={self.prefer_pdf}"}
        hashes = [sha256_file(p) for p in files]
        # A lone missing file stays None, as recorded in existing state files.
        return hashes[0] if len(files) == 1 and stage != "pdf" else ":".join(map(str, hashes)) + settings.get(stage, "")

    def is_done(self, stage):
        entry = self.state.get(stage) or {}
        return bool(entry.get("done")) and entry.get("input_sha256") == self.stage_inputs(stage)

    def mark(self, stage, done, counts):
        self.state[stage] = {"done": done, "input_sha256": self.stage_inputs(stage),
                             "finished_at": utc_now(), "counts": dict(counts)}
        self.save_state()

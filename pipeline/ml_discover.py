"""Find each paper's OpenAlex work: identifiers from title searches, then affiliations by DOI."""
from __future__ import annotations

from collections import Counter
import html
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET

from ml_identity import arxiv_doi, byline_overlap, is_arxiv
from ml_stage import ROOT, HarvestError, append_jsonl, read_jsonl
import refresh_ml
from refresh_ml import OAClient, RefreshError, candidate_sets, hydrate, title_score, trim_openalex, utc_now
import s2_discovery
from source_api import MAILTO
from workkey import norm_doi, norm_title

# S2 hits only supply an identifier, but a wrong identifier would import the
# wrong paper's affiliations, so the bar is higher than OpenAlex's 0.88 title
# threshold. OpenAlex candidates are then re-checked against the publisher row.
S2_TITLE_MIN = 0.95
S2_BYLINE_MIN = 0.8
_ATOM = "{http://www.w3.org/2005/Atom}"


def legacy_index(venue, year):
    """Identifiers from the committed S2-derived cache. Local, no requests."""
    path = ROOT / "cache" / venue / str(year) / "works.jsonl"
    index = {}
    if not path.exists() or path.read_bytes()[:40].startswith(b"version https://git-lfs"):
        return index
    for row in read_jsonl(path):
        doi = norm_doi(row.get("doi"))
        if is_arxiv(doi):
            names = [a.get("author_name") for a in row.get("authorships") or []]
            index.setdefault(norm_title(row.get("title")), []).append({"doi": doi, "title": row.get("title"), "authors": names})
    return index


def s2_headers(env_path):
    key = s2_discovery.load_api_key(env_path)
    return {"x-api-key": key} if key else {}


def s2_candidate(paper):
    return {"doi": arxiv_doi((paper.get("externalIds") or {}).get("ArXiv")), "title": paper.get("title"),
            "authors": [a.get("name") for a in paper.get("authors") or []], "s2_paper_id": paper.get("paperId")}


def s2_bulk_index(ed):
    venue = ed.config.get("s2_venue")
    index, token = {}, None
    if not venue:
        return index
    headers = s2_headers(ed.env_path)
    while True:
        params = {"query": "*", "venue": venue, "year": ed.year, "fields": "title,externalIds,authors,year"}
        if token:
            params["token"] = token
        _, payload = ed.fetcher.get_json("https://api.semanticscholar.org/graph/v1/paper/search/bulk?" + urllib.parse.urlencode(params), headers=headers)
        for paper in payload.get("data") or []:
            cand = s2_candidate(paper)
            if cand["doi"]:
                index.setdefault(norm_title(paper.get("title")), []).append(cand)
        token = payload.get("token")
        if not token:
            break
    return index


def accept_identifier(member, cand):
    score = title_score(member["title"], cand["title"])
    overlap = byline_overlap(member["authors"], cand["authors"])
    return score >= S2_TITLE_MIN and overlap >= S2_BYLINE_MIN, score, overlap


def first_match(member, candidates):
    """(candidate, title score, byline overlap) for the first candidate that is this paper."""
    for cand in candidates:
        ok, score, overlap = accept_identifier(member, cand)
        if ok and cand["doi"]:
            return cand, score, overlap
    return None


def clean_query_title(title):
    # Commas separate OpenAlex filters and quotes delimit arXiv phrases, so
    # queries carry alphanumeric words only; matching uses the real title.
    return " ".join(re.sub(r"[^\w]+", " ", html.unescape(title or "")).split())


def openalex_title_search(ed, batch, key):
    """One OR-batched title.search call -> {paper_key: [trimmed candidates]}."""
    terms = "|".join(clean_query_title(m["title"]) for m in batch)
    params = {"filter": "title.search:" + terms, "select": "id,doi,title,publication_year,type,authorships",
              "per-page": "100", "mailto": MAILTO}
    headers = {"Authorization": "Bearer " + key} if key else {}
    _, payload = ed.fetcher.get_json("https://api.openalex.org/works?" + urllib.parse.urlencode(params, safe=":|"),
                                     headers=headers)
    if (payload.get("meta") or {}).get("count", 0) > 100 and len(batch) > 1:
        half = len(batch) // 2
        return {**openalex_title_search(ed, batch[:half], key), **openalex_title_search(ed, batch[half:], key)}
    results = [trim_openalex(w) for w in payload.get("results") or []]
    hits = {}
    for member in batch:
        for work in results:
            cand = {"title": work["title"], "authors": [a["author_name"] for a in work["authorships"]]}
            ok, _, _ = accept_identifier(member, cand)
            if ok:
                hits.setdefault(member["paper_key"], []).append(work)
    return hits


def arxiv_title_search(ed, batch):
    """One OR-batched arXiv API query -> {paper_key: candidate}."""
    query = " OR ".join(f'ti:"{clean_query_title(m["title"])}"' for m in batch)
    params = {"search_query": query, "start": 0, "max_results": 5 * len(batch)}
    _, body = ed.fetcher.get("https://export.arxiv.org/api/query?" + urllib.parse.urlencode(params))
    papers = []
    for entry in ET.fromstring(body).iter(_ATOM + "entry"):
        ident = (entry.findtext(_ATOM + "id") or "").rsplit("/abs/", 1)[-1]
        papers.append({"doi": arxiv_doi(ident), "title": " ".join((entry.findtext(_ATOM + "title") or "").split()),
                       "authors": [a.findtext(_ATOM + "name") for a in entry.iter(_ATOM + "author")]})
    hits = {}
    for member in batch:
        if hit := first_match(member, papers):
            hits[member["paper_key"]] = hit
    return hits


class Discovery:
    """One discover run: papers still pending, and the verdicts appended to discovery.jsonl."""

    def __init__(self, ed):
        self.ed = ed
        self.members = ed.included()
        self.done = {r["paper_key"]: r for r in read_jsonl(ed.discovery_path)}
        self.counts = Counter()
        self.counts["openalex_title_calls"] = 0
        self.counts["already_resolved"] = len(self.members) - len(self.pending)

    @property
    def pending(self):
        return [m for m in self.members if m["paper_key"] not in self.done]

    def record(self, member, source, match=None, status="ok", **extra):
        row = {"paper_key": member["paper_key"], "status": status, "source": source, "at": utc_now(), **extra}
        if match:
            cand, score, overlap = match
            row.update(arxiv_doi=cand.get("doi"), s2_paper_id=cand.get("s2_paper_id"),
                       matched_title=cand["title"], title_score=round(score, 4), byline_overlap=round(overlap, 4))
        append_jsonl(self.ed.discovery_path, row)
        self.done[member["paper_key"]] = row
        self.counts[f"{status}:{source}"] += 1

    def from_index(self, source, index):
        for member in self.pending:
            if match := first_match(member, index.get(norm_title(member["title"]), [])):
                self.record(member, source, match)

    def from_openalex(self, key, max_calls, batch_size):
        """Returns the papers OpenAlex was asked about and does not have.

        Title search returns the works themselves, so accepted hits go straight
        into openalex.jsonl; enrich has nothing left to do for them.
        """
        ed, counts = self.ed, self.counts
        misses_path = ed.dir / "title-search-misses.jsonl"
        missed = {r["paper_key"] for r in read_jsonl(misses_path)}
        stored = {r["key"] for r in read_jsonl(ed.openalex_path)}
        queue = [m for m in self.pending if m["paper_key"] not in missed]
        for calls, start in enumerate(range(0, len(queue), batch_size)):
            if calls >= max_calls:
                counts["openalex_title_deferred_by_cap"] += len(queue) - start
                break
            counts["openalex_title_calls"] += 1
            batch = queue[start:start + batch_size]
            try:
                hits = openalex_title_search(ed, batch, key)
            except HarvestError as exc:
                counts["openalex_title_errors"] += 1
                print(f"  OpenAlex title search error: {exc}", file=sys.stderr)
                continue
            for member in batch:
                works = hits.get(member["paper_key"])
                if not works:
                    append_jsonl(misses_path, {"paper_key": member["paper_key"], "at": utc_now()})
                    missed.add(member["paper_key"])
                    continue
                oa_key = "title:" + member["paper_key"]
                if oa_key not in stored:
                    append_jsonl(ed.openalex_path, {"key": oa_key, "status": "ok", "candidates": works, "at": utc_now()})
                    stored.add(oa_key)
                self.record(member, "openalex-title", openalex_key=oa_key, openalex_ids=[w["id"] for w in works],
                            arxiv_doi=next((d for d in (norm_doi(w["doi"]) for w in works) if is_arxiv(d)), None))
            if counts["openalex_title_calls"] % 25 == 0:
                remaining = ed.fetcher.last_headers.get("api.openalex.org", {}).get("X-RateLimit-Remaining-USD")
                print(f"  [{ed.venue}/{ed.year}] OpenAlex title search {counts['openalex_title_calls']} calls; "
                      f"budget remaining ${remaining}", flush=True)
        return [m for m in self.pending if m["paper_key"] in missed]

    def from_arxiv(self, members, batch_size, final):
        for start in range(0, len(members), batch_size):
            batch = members[start:start + batch_size]
            try:
                hits = arxiv_title_search(self.ed, batch)
            except HarvestError as exc:
                self.counts["arxiv_api_errors"] += 1
                print(f"  arXiv API error: {exc}", file=sys.stderr)
                continue
            for member in batch:
                if member["paper_key"] in hits:
                    self.record(member, "arxiv-api", hits[member["paper_key"]])
                elif final:
                    self.record(member, "arxiv-api", status="none",
                                reason="no identity-checked match in OpenAlex title search or arXiv")

    def from_s2_match(self, members, max_calls):
        headers = s2_headers(self.ed.env_path)
        for calls, member in enumerate(members):
            if max_calls is not None and calls >= max_calls:
                self.counts["match_deferred_by_cap"] = len(members) - calls
                break
            url = ("https://api.semanticscholar.org/graph/v1/paper/search/match?" +
                   urllib.parse.urlencode({"query": member["title"], "fields": "title,externalIds,authors,year"}))
            try:
                status, payload = self.ed.fetcher.get_json(url, headers=headers, ok_statuses=(200, 404))
            except HarvestError as exc:
                self.counts["match_request_errors"] += 1
                if self.counts["match_request_errors"] >= 25:
                    print(f"  stopping S2 match after 25 request errors: {exc}", file=sys.stderr)
                    break
                continue
            papers = ((payload or {}).get("data") or []) if status == 200 else []
            if match := first_match(member, map(s2_candidate, papers)):
                self.record(member, "s2-match", match)
            else:
                self.record(member, "s2-match", status="none",
                            reason="no S2 title match" if not papers else "S2 match failed title/byline check or has no arXiv ID")


def stage_discover(ed, key=None, max_search_calls=400, s2_match=False, max_match_calls=None, batch_size=10):
    """Find each publisher paper's arXiv twin / OpenAlex work.

    Sources run cheapest first; a paper stops at its first accepted hit. Only
    a final verdict is appended to discovery.jsonl -- a miss in one source is
    not a negative while later sources remain, and a request error is never a
    negative (the paper stays pending and a re-run retries it).
    """
    run = Discovery(ed)
    if ed.config.get("adapter") == "iclr_2016_archive":
        for member in run.pending:
            run.record(member, "publisher-archive-link", (
                {"doi": arxiv_doi(member["membership_id"]), "title": member["title"]}, 1.0, 1.0))
    if run.pending:
        run.from_index("legacy-s2-cache", legacy_index(ed.venue, ed.year))
    if run.pending:
        run.from_index("s2-bulk", s2_bulk_index(ed))
    missed = run.from_openalex(key, max_search_calls, batch_size)
    run.from_arxiv(missed, batch_size, final=not s2_match)
    if s2_match:
        run.from_s2_match([m for m in missed if m["paper_key"] not in run.done], max_match_calls)
    unresolved = len(run.pending)
    run.counts["papers"] = len(run.members)
    run.counts["with_identifier"] = sum((run.done.get(m["paper_key"]) or {}).get("status") == "ok" for m in run.members)
    ed.mark("discover", unresolved == 0, run.counts)
    if unresolved:
        print(f"  discover incomplete: {unresolved} papers still pending (re-run to resume)", file=sys.stderr)
    return run.counts


def stage_enrich(ed, key, max_list_calls):
    members = ed.included()
    disc = {r["paper_key"]: r for r in read_jsonl(ed.discovery_path)}
    wanted = set()
    for m in members:
        if m.get("publisher_doi"):
            wanted.add(m["publisher_doi"])
        d = disc.get(m["paper_key"]) or {}
        # Title-search hits already carry their OpenAlex works.
        if d.get("status") == "ok" and d.get("arxiv_doi") and not d.get("openalex_key"):
            wanted.add(d["arxiv_doi"])
    done = {r["key"] for r in read_jsonl(ed.openalex_path)}
    pending = sorted(wanted - done)
    counts = Counter(dois_wanted=len(wanted), dois_already_queried=len(wanted & done))
    client = OAClient(key, max_list_calls)
    error = None
    for start in range(0, len(pending), refresh_ml.BATCH):
        batch = pending[start:start + refresh_ml.BATCH]
        try:
            by_doi = candidate_sets(client.batch(batch))
            rows = []
            for doi in batch:
                cands = []
                for raw in by_doi.get(doi, []):
                    full, hydrated = hydrate(raw, client)
                    work = trim_openalex(full)
                    work["authors_hydrated"] = hydrated
                    cands.append(work)
                rows.append({"key": doi, "status": "ok" if cands else "none", "candidates": cands, "at": utc_now()})
        except RefreshError as exc:
            # Nothing from this batch is recorded, so a resume re-queries it.
            error = str(exc)
            break
        for row in rows:
            append_jsonl(ed.openalex_path, row)
            counts[f"doi_{row['status']}"] += 1
    counts["list_calls"] = client.state["list_calls"]
    counts["singleton_calls"] = client.state["singleton_calls"]
    counts["retries"] = client.state["retries"]
    complete = error is None
    ed.mark("enrich", complete, counts)
    if error:
        ed.state["enrich"]["error"] = error
        ed.save_state()
        print(f"  enrich stopped: {error} (partial results kept; re-run to resume)", file=sys.stderr)
    return counts

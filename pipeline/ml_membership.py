"""Official paper lists for ICLR, ICML and NeurIPS editions, one adapter per publisher."""
from __future__ import annotations

from collections import Counter
import html
from html.parser import HTMLParser
import json
import os
import re
import unicodedata
import urllib.parse

from ml_stage import USER_AGENT, HarvestError
from refresh_ml import atomic_write_json, atomic_write_lines, utc_now
from source_api import MAILTO, load_env
from workkey import norm_doi, norm_title


class ListingParser(HTMLParser):
    """Entries of an <li> paper list -> [{'href', 'title', 'authors'}].

    proceedings.iclr.cc / proceedings.neurips.cc listings:
        <li data-track=...><a title="paper title" href=".../hash/<h>-Abstract-<Track>.html">
        Title</a><span class="paper-authors">A, B, C</span></li>
    The 2021 Datasets and Benchmarks listing uses the same title link, with
    authors in <i>A, B, C</i> and track labels round1/round2.
    The ICLR 2016 archive (archive=True): <li><a href="arXiv page">Title</a><br>A, B, C</li>
    """

    def __init__(self, archive=False):
        super().__init__(convert_charrefs=True)
        self.archive = archive
        self.entries = []
        self._cur = None
        self._field = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "li":
            self._cur = {"href": None, "title": "", "authors": ""}
        elif self._cur is None:
            return
        elif tag == "a" and self._cur["href"] is None and (self.archive or attrs.get("title") == "paper title"):
            self._cur["href"] = attrs.get("href")
            self._field = "title"
        elif tag == "br" if self.archive else (
                tag == "span" and "paper-authors" in (attrs.get("class") or "")
                or tag == "i" and self._field is None and not self._cur["authors"]):
            self._field = "authors"

    def handle_endtag(self, tag):
        if tag == "li" and self._cur is not None:
            if self._cur["href"] or self.archive:
                self.entries.append(self._cur)
            self._cur = self._field = None
        elif tag == "a" and self._field == "title" or tag in {"span", "i"} and self._field == "authors" and not self.archive:
            self._field = None

    def handle_data(self, data):
        if self._cur is not None and self._field:
            self._cur[self._field] += data


def split_listing_authors(text):
    # Listings double-escape apostrophes ("D&amp;#x27;Oro"); the parser undoes
    # one level, html.unescape the other.
    parts = [html.unescape(p).strip() for p in html.unescape(text).split(",")]
    authors = []
    for part in parts:
        if not part:
            continue
        if authors and part.casefold().rstrip(".") in {"jr", "sr", "ii", "iii", "iv"}:
            authors[-1] = f"{authors[-1]}, {part}"
        else:
            authors.append(part)
    return authors


# NeurIPS 2021 Datasets and Benchmarks papers are listed on a separate
# proceedings host with submission-round labels instead of a track name.
LISTING_TRACK_ALIASES = {
    "round1": "Datasets_and_Benchmarks",
    "round2": "Datasets_and_Benchmarks",
}


def parse_listing(body, base_url, venue, year):
    parser = ListingParser()
    parser.feed(body)
    rows = []
    for entry in parser.entries:
        href = entry["href"]
        match = re.search(r"/hash/([0-9a-f]+)-Abstract(?:-([A-Za-z0-9_]+))?\.html$", href)
        if not match:
            continue
        digest, listing_track = match.groups()
        track = LISTING_TRACK_ALIASES.get(listing_track, listing_track) if listing_track else "Conference"
        # Round labels are reused as hashes across the two 2021 submission rounds.
        membership_id = f"{digest}-{listing_track}" if listing_track in LISTING_TRACK_ALIASES else digest
        url = urllib.parse.urljoin(base_url, href)
        pdf_url = url.replace("/hash/", "/file/").replace("-Abstract.html", "-Paper.pdf").replace("-Abstract-", "-Paper-").replace(".html", ".pdf")
        rows.append({
            "paper_key": f"{venue}:{year}:{membership_id}",
            "membership_id": membership_id,
            "membership_url": url,
            "pdf_url": pdf_url,
            "track": track,
            "title": " ".join(html.unescape(entry["title"]).split()),
            "authors": split_listing_authors(entry["authors"]),
            "publisher_doi": None,
        })
    return rows


def parse_iclr_2016_archive(body, url):
    # Only the list that follows the conference-track heading.
    section = re.search(r"""<h3[^>]*\bid=["']accepted_papers_conference_track["'].*?(<ol\b.*?</ol>)""", body, re.S | re.I)
    if not section:
        raise HarvestError("ICLR 2016 conference-track list missing or incomplete")
    parser = ListingParser(archive=True)
    parser.feed(section[1])
    rows = []
    for entry in parser.entries:
        match = re.fullmatch(r"https?://(?:www\.)?arxiv\.org/abs/(\d{4}\.\d{4,5})(?:v\d+)?/?", entry["href"] or "")
        if not match or not entry["title"].strip() or not entry["authors"].strip():
            raise HarvestError("Malformed ICLR 2016 conference-track entry")
        ident = match.group(1)
        authors = split_listing_authors(entry["authors"])
        original_authors = list(authors)
        # The archive includes an institution as a person in one byline and
        # repeats a person in another. The conference-labeled papers resolve
        # those two errors without changing the membership list.
        if ident == "1511.05493" and authors.count("CIFAR") == 1:
            authors.remove("CIFAR")
        if ident == "1511.06744" and authors.count("Jamie Shotton") == 2:
            authors.pop(len(authors) - 1 - authors[::-1].index("Jamie Shotton"))
        correction = ({"archive_authors": original_authors,
                       "evidence": f"https://arxiv.org/abs/{ident}; conference-labeled PDF author block"}
                      if authors != original_authors else None)
        rows.append({"paper_key": f"iclr:2016:{ident}", "membership_id": ident,
                     "membership_url": url + "#accepted_papers_conference_track",
                     # The linked arXiv version is not established as the final
                     # publisher PDF; do not treat it as PDF affiliation evidence.
                     "pdf_url": None, "preprint_url": f"https://arxiv.org/abs/{ident}",
                     "track": "Conference", "title": " ".join(entry["title"].split()),
                     "authors": authors, "byline_correction": correction, "publisher_doi": None})
    return rows


_LATEX_ACCENTS = {'"': "\u0308", "'": "\u0301", "`": "\u0300", "^": "\u0302", "~": "\u0303",
                  "=": "\u0304", ".": "\u0307", "u": "\u0306", "v": "\u030c", "H": "\u030b", "c": "\u0327", "k": "\u0328"}
_LATEX_LETTERS = {"o": "ø", "O": "Ø", "l": "ł", "L": "Ł", "ss": "ß", "ae": "æ", "AE": "Æ", "oe": "œ", "aa": "å", "AA": "Å"}


def latex_to_text(value):
    # Dotless i/j first so "\\'{\\i}" becomes "\\'{i}" for the accent rule.
    text = re.sub(r"\\([ij])(?![A-Za-z])", r"\1", value)
    text = re.sub(r"\\([\"'`^~=.uvHck])\s*\{?\s*([A-Za-z])\s*\}?",
                  lambda m: m.group(2) + _LATEX_ACCENTS[m.group(1)], text)
    text = re.sub(r"\\(ss|ae|AE|oe|aa|AA|o|O|l|L)(?![A-Za-z])\s*", lambda m: _LATEX_LETTERS[m.group(1)], text)
    text = text.replace("{", "").replace("}", "").replace("\\&", "&").replace("~", " ")
    return unicodedata.normalize("NFC", " ".join(text.split()))


def parse_bibtex(text):
    """Minimal brace-aware BibTeX reader -> [{'_type', '_key', field: raw value}]."""
    entries, i, n = [], 0, len(text)
    while True:
        i = text.find("@", i)
        if i < 0:
            break
        brace = text.find("{", i)
        if brace < 0:
            break
        etype = text[i + 1:brace].strip().lower()
        comma = text.find(",", brace)
        key = text[brace + 1:comma].strip()
        entry = {"_type": etype, "_key": key}
        j = comma + 1
        while j < n:
            while j < n and text[j] in " \t\r\n,":
                j += 1
            if j >= n or text[j] == "}":
                j += 1
                break
            eq = text.find("=", j)
            name = text[j:eq].strip().lower()
            j = eq + 1
            while text[j] in " \t\r\n":
                j += 1
            if text[j] == "{":
                depth, start = 0, j + 1
                while j < n:
                    if text[j] == "{":
                        depth += 1
                    elif text[j] == "}":
                        depth -= 1
                        if depth == 0:
                            break
                    j += 1
                entry[name] = text[start:j]
                j += 1
            elif text[j] == '"':
                end = text.find('"', j + 1)
                entry[name] = text[j + 1:end]
                j = end + 1
            else:
                m = re.match(r"[^,}\s]+", text[j:])
                entry[name] = m.group(0)
                j += m.end()
        entries.append(entry)
        i = j
    return entries


def split_bib_authors(value):
    depth, cur, parts = 0, "", []
    tokens = re.split(r"(\{|\}|\s+and\s+)", value)
    for tok in tokens:
        if tok == "{":
            depth += 1
        elif tok == "}":
            depth -= 1
        if depth == 0 and re.fullmatch(r"\s+and\s+", tok or ""):
            parts.append(cur)
            cur = ""
        else:
            cur += tok or ""
    parts.append(cur)
    names = []
    for part in parts:
        part = latex_to_text(part)
        if "," in part:
            last, first = part.split(",", 1)
            part = f"{first.strip()} {last.strip()}"
        if part.strip():
            names.append(" ".join(part.split()))
    return names


def parse_pmlr(text, venue, year, volume):
    entries = parse_bibtex(text)
    procs = [e for e in entries if e["_type"] == "proceedings"]
    if not procs or "international conference on machine learning" not in latex_to_text(procs[0].get("booktitle", "")).casefold():
        raise HarvestError(f"PMLR v{volume} is not an ICML proceedings volume")
    rows = []
    for e in entries:
        if e["_type"] != "inproceedings":
            continue
        slug = e["_key"].removeprefix(f"pmlr-v{volume}-")
        rows.append({
            "paper_key": f"{venue}:{year}:{slug}",
            "membership_id": e["_key"],
            "membership_url": e.get("url") or f"https://proceedings.mlr.press/v{volume}/{slug}.html",
            "pdf_url": e.get("pdf"),
            "track": "Conference",
            "title": latex_to_text(e.get("title", "")),
            "authors": split_bib_authors(e.get("author", "")),
            "publisher_doi": norm_doi(e.get("doi")),
        })
    return rows


def crossref_dois(fetcher, prefix, container_title):
    """norm_title -> DOI for one Curran-style proceedings container."""
    found, cursor = {}, "*"
    while cursor:
        params = {"filter": f"prefix:{prefix},container-title:{container_title}", "rows": 500,
                  "cursor": cursor, "select": "DOI,title", "mailto": MAILTO}
        _, payload = fetcher.get_json("https://api.crossref.org/works?" + urllib.parse.urlencode(params, safe=":,*"))
        items = payload["message"].get("items") or []
        for item in items:
            title = (item.get("title") or [""])[0]
            found.setdefault(norm_title(html.unescape(title)), norm_doi(item.get("DOI")))
        cursor = payload["message"].get("next-cursor") if items else None
    return found


def openreview_token(env_path):
    """OPENREVIEW_TOKEN, or a login with OPENREVIEW_USERNAME/OPENREVIEW_PASSWORD, from .env."""
    values = {**load_env(env_path), **{k: v for k, v in os.environ.items() if k.startswith("OPENREVIEW_")}}
    if values.get("OPENREVIEW_TOKEN"):
        return values["OPENREVIEW_TOKEN"]
    if values.get("OPENREVIEW_USERNAME") and values.get("OPENREVIEW_PASSWORD"):
        return {"id": values["OPENREVIEW_USERNAME"], "password": values["OPENREVIEW_PASSWORD"]}
    return None


def _openreview_pages(fetcher, url, params, headers):
    """Every note of an OpenReview query, 1,000 at a time."""
    notes = []
    while True:
        query = urllib.parse.urlencode({**params, "limit": 1000, "offset": len(notes)})
        _, payload = fetcher.get_json(f"{url}/notes?{query}", headers=headers)
        batch = payload.get("notes") or []
        notes.extend(batch)
        if len(batch) < 1000:
            return notes


def openreview_notes(fetcher, venueid, env_path, api="https://api2.openreview.net"):
    """Accepted notes for an API v2 venue id. Needs an authenticated session."""
    token = openreview_token(env_path)
    if token is None:
        raise HarvestError("OpenReview needs OPENREVIEW_TOKEN or OPENREVIEW_USERNAME/PASSWORD in .env")
    if isinstance(token, dict):
        # Never cached: the response is a session token.
        _, body = fetcher.get(api + "/login", data=json.dumps(token).encode(),
                              headers={"Content-Type": "application/json"}, cache=False)
        token = json.loads(body)["token"]
    rows = []
    for note in _openreview_pages(fetcher, api, {"content.venueid": venueid},
                                  {"Authorization": "Bearer " + token, "Accept": "application/json"}):
        content = {k: v.get("value") if isinstance(v, dict) else v for k, v in (note.get("content") or {}).items()}
        rows.append({"openreview_id": note.get("id"), "title": content.get("title"),
                     "authors": content.get("authors") or [], "venue": content.get("venue")})
    return rows


def _openreview_accepted(note):
    venue = ((note.get("content") or {}).get("venue") or "").lower()
    if any(k in venue for k in ("poster", "oral", "spotlight", "notable")):
        return True
    replies = [r.get("content", {}) for r in note.get("details", {}).get("directReplies", [])]
    return any((r.get("decision") or r.get("recommendation") or "").lower().startswith("accept") for r in replies)


def parse_openreview_api(ed):
    """Accepted conference papers from OpenReview API v1."""
    token = openreview_token(ed.env_path)
    if not token or not isinstance(token, str):
        raise HarvestError("OpenReview needs OPENREVIEW_TOKEN in .env")
    rows = []
    for note in _openreview_pages(ed.fetcher, "https://api.openreview.net",
                                  {"invitation": ed.config["invitation"], "details": "directReplies"},
                                  {"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT}):
        if not _openreview_accepted(note):
            continue
        content = note.get("content") or {}
        pdf_url = content.get("pdf") or ""
        if note["id"] == "S1jE5L5gl":
            pdf_url = "https://arxiv.org/pdf/1611.00712.pdf"
        rows.append({
            "paper_key": f"{ed.venue}:{ed.year}:{note['id']}",
            "membership_id": note["id"],
            "membership_url": f"https://openreview.net/forum?id={note['id']}",
            "pdf_url": f"https://openreview.net{pdf_url}" if pdf_url.startswith("/") else pdf_url,
            "track": "Conference",
            "title": " ".join((content.get("title") or "").split()),
            "authors": content.get("authors") or [],
            "publisher_doi": None,
        })
    return rows


def stage_membership(ed):
    cfg = ed.config
    if cfg["adapter"] == "openreview_api":
        rows = parse_openreview_api(ed)
    else:
        body = ed.fetcher.get(cfg["url"])[1].decode("utf8")
        if cfg["adapter"] == "proceedings_listing":
            rows = parse_listing(body, cfg["url"], ed.venue, ed.year)
            for extra in cfg.get("extra_urls") or []:
                extra_body = ed.fetcher.get(extra)[1].decode("utf8")
                extra_rows = parse_listing(extra_body, extra, ed.venue, ed.year)
                # The 2021 Datasets listing reuses hashes that already identify
                # different Conference papers, so extra-list IDs stay distinct.
                for row in extra_rows:
                    row["membership_id"] = f"db-{row['membership_id']}"
                    row["paper_key"] = f"{ed.venue}:{ed.year}:{row['membership_id']}"
                rows.extend(extra_rows)
        elif cfg["adapter"] == "pmlr_bib":
            rows = parse_pmlr(body, ed.venue, ed.year, cfg["volume"])
        elif cfg["adapter"] == "iclr_2016_archive":
            rows = parse_iclr_2016_archive(body, cfg["url"])
        else:
            raise HarvestError(f"Unknown adapter {cfg['adapter']}")
    if cfg.get("crossref_doi"):
        dois = crossref_dois(ed.fetcher, cfg["crossref_doi"]["prefix"], cfg["crossref_doi"]["container_title"])
        for row in rows:
            row["publisher_doi"] = row["publisher_doi"] or dois.get(norm_title(row["title"]))
    counts = Counter()
    seen, out = set(), []
    by_identity = Counter((norm_title(r["title"]), tuple(r["authors"])) for r in rows)
    for row in rows:
        if row["membership_id"] in seen:
            counts["duplicate_membership_id_dropped"] += 1
            continue
        seen.add(row["membership_id"])
        if by_identity[(norm_title(row["title"]), tuple(row["authors"]))] > 1:
            row["duplicate_suspect"] = True
            counts["duplicate_suspect"] += 1
        if not row["authors"]:
            counts["empty_byline"] += 1
        counts[f"track:{row['track']}"] += 1
        counts["publisher_doi"] += bool(row["publisher_doi"])
        out.append(row)
    counts["rows"] = len(out)
    counts["included"] = sum(r["track"] in set(cfg["include_tracks"]) for r in out)
    if not out:
        raise HarvestError(f"{ed.venue} {ed.year}: publisher listing parsed to zero rows")
    atomic_write_lines(ed.membership_path, out)
    ed.mark("membership", True, counts)
    return counts


def reconcile_openreview(ed):
    venueid = ed.config.get("openreview_venueid")
    if not venueid:
        raise HarvestError("No openreview_venueid configured for this edition")
    notes = openreview_notes(ed.fetcher, venueid, ed.env_path)
    members = ed.included()
    by_title = {norm_title(m["title"]): m for m in members}
    or_titles = {norm_title(n["title"]): n for n in notes}
    only_or = [n for t, n in or_titles.items() if t not in by_title]
    only_pub = [m for t, m in by_title.items() if t not in or_titles]
    report = {"checked_at": utc_now(), "openreview_venueid": venueid, "openreview_notes": len(notes),
              "publisher_rows": len(members), "only_in_openreview": only_or, "only_in_publisher":
              [{k: m[k] for k in ("paper_key", "title", "membership_url")} for m in only_pub]}
    atomic_write_json(ed.dir / "openreview-reconciliation.json", report)
    return report

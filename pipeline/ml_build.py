"""Join membership, OpenAlex, PDF and image-review evidence into one works.jsonl row per paper."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import urllib.parse

from harvest_crossref import author_slug
from ml_identity import align_bylines, is_arxiv, year_plausible
from ml_stage import AUTHORLESS_PATH, RESOLUTIONS_PATH, HarvestError, read_jsonl
import pdf_affiliations
from refresh_ml import atomic_write_lines, title_score
from workkey import norm_doi, work_key

# Extraction confidence levels whose per-author values are credited. Only
# "high" was validated (96% agreement with OpenAlex on 300 ICLR 2025 papers;
# the extractor was right in 38 of 45 disagreements checked against page
# images); "partial" papers go to the review queue instead.
PDF_ACCEPT = {"high"}
BYLINE_RESOLUTIONS = {"same_people", "different_people"}
SOURCE_RESOLUTIONS = {"same_paper", "different_document"}
AUTHOR_RESOLUTIONS = {"present", "absent"}
OA_TITLE_MIN = 0.88
ALIGN_MIN = 0.9


def load_resolutions(path=None):
    """paper_key -> reviewed resolution; later lines win."""
    out = {}
    for rec in read_jsonl(Path(path or RESOLUTIONS_PATH)):
        if rec.get("byline") not in BYLINE_RESOLUTIONS | {None}:
            raise HarvestError(f"{rec.get('paper_key')}: unknown byline resolution {rec.get('byline')!r}")
        if rec.get("source") not in SOURCE_RESOLUTIONS | {None}:
            raise HarvestError(f"{rec.get('paper_key')}: unknown source resolution {rec.get('source')!r}")
        for idx, a in (rec.get("authors") or {}).items():
            if a.get("resolution") not in AUTHOR_RESOLUTIONS:
                raise HarvestError(f"{rec.get('paper_key')}: unknown author resolution {a!r}")
            if a["resolution"] == "present" and not [x for x in a.get("page_affiliations") or [] if str(x).strip()]:
                raise HarvestError(f"{rec.get('paper_key')}: author {idx} present without page_affiliations")
        if not (rec.get("evidence") or "").strip():
            raise HarvestError(f"{rec.get('paper_key')}: resolution without evidence")
        out[rec["paper_key"]] = rec
    return out


def load_authorless(path=None):
    """paper_key -> documented exception for a paper whose official listing has no authors."""
    out = {}
    for rec in read_jsonl(Path(path or AUTHORLESS_PATH)):
        if not (rec.get("evidence") or "").strip() or not (rec.get("decided_by") or "").strip():
            raise HarvestError(f"{rec.get('paper_key')}: author-less exception needs evidence and decided_by")
        out[rec["paper_key"]] = rec
    return out


def resolve_checks(rows, resolutions):
    """Apply reviewed resolutions to image-check rows, without touching the
    verdicts the extractor-accuracy sample is scored on.

    same_people / same_paper clear the flag. different_people /
    different_document clear it but withhold the paper's PDF evidence, so the
    publisher byline keeps its OpenAlex evidence only. A not_found author
    resolved "present" carries the page affiliations the reviewer read; "absent"
    stays uncredited but is no longer an open question.
    """
    out = {}
    for key, row in rows.items():
        rec = resolutions.get(key)
        if not rec:
            out[key] = row
            continue
        row = json.loads(json.dumps(row))
        if row.get("byline_discrepancy") and rec.get("byline"):
            row["byline_discrepancy"] = False
            row["pdf_withheld"] = row.get("pdf_withheld") or rec["byline"] == "different_people"
        if row.get("source_discrepancy") and rec.get("source"):
            row["source_discrepancy"] = False
            row["pdf_withheld"] = row.get("pdf_withheld") or rec["source"] == "different_document"
        for idx, a in (rec.get("authors") or {}).items():
            i = int(idx)
            if i < len(row["authors"]) and row["authors"][i]["verdict"] in ("not_found", "unclear"):
                row["authors"][i]["resolution"] = a["resolution"]
                if a["resolution"] == "present":
                    row["authors"][i]["resolved_affiliations"] = [x.strip() for x in a["page_affiliations"] if str(x).strip()]
        row["resolution"] = {"decided_by": rec.get("decided_by"), "evidence": rec.get("evidence")}
        out[key] = row
    return out


def load_checks(ed):
    rows = {r["paper_key"]: r for r in read_jsonl(ed.pdf_verify_path)}
    return resolve_checks(rows, load_resolutions(ed.resolutions_path))


def evaluate_candidate(member, lookup_doi, cand, year):
    """Return (accepted, pairs, reasons) for one OpenAlex candidate.

    lookup_doi is the DOI the candidate was fetched by, or None for a
    title-search hit (identity then rests on title, byline and year alone).
    """
    reasons = []
    cand_doi = norm_doi(cand.get("doi"))
    if lookup_doi and cand_doi != lookup_doi:
        reasons.append("doi_mismatch")
    if title_score(member["title"], cand.get("title")) < OA_TITLE_MIN:
        reasons.append("title_mismatch")
    if not year_plausible(cand_doi, cand.get("publication_year"), year):
        reasons.append("year_implausible")
    cand_names = [a.get("author_name") for a in cand.get("authorships") or []]
    pairs = align_bylines(member["authors"], cand_names)
    if not member["authors"] or len(pairs) < ALIGN_MIN * len(member["authors"]) or len(pairs) < ALIGN_MIN * len(cand_names):
        reasons.append("byline_mismatch")
    return not reasons, pairs, reasons


def has_affiliation(cand):
    return any(a.get("institutions") or a.get("raw_affiliations") for a in cand.get("authorships") or [])


def choose_openalex(member, disc, oa, year, evidence):
    """The best accepted OpenAlex record as (source label, work, aligned pairs), or None.

    Rejected candidates and their reasons are added to `evidence`.
    """
    lookups = [(member.get("publisher_doi"), member.get("publisher_doi"))]
    if (disc or {}).get("status") == "ok":
        lookups.append((disc["openalex_key"], None) if disc.get("openalex_key")
                       else (disc.get("arxiv_doi"), disc.get("arxiv_doi")))
    options = []
    for oa_key, lookup_doi in lookups:
        if not oa_key:
            continue
        if lookup_doi:
            evidence["dois"].append(lookup_doi)
        for cand in (oa.get(oa_key) or {}).get("candidates", []):
            ok, pairs, reasons = evaluate_candidate(member, lookup_doi, cand, year)
            cand_doi = norm_doi(cand.get("doi"))
            if cand_doi and lookup_doi is None and not is_arxiv(cand_doi) and cand_doi != member.get("publisher_doi"):
                # A title-search hit with some other DOI (a journal extension,
                # a workshop version) is a different publication.
                ok, reasons = False, reasons + ["foreign_doi"]
            if ok:
                label = ("openalex-title-match" if not cand_doi else
                         "openalex-arxiv-doi" if is_arxiv(cand_doi) else "openalex-publisher-doi")
                options.append((label, cand, pairs))
            else:
                evidence["rejected"].append({"key": oa_key, "openalex_id": cand.get("id"), "reasons": reasons})
    # Publisher record first when it actually carries affiliations; otherwise
    # the richest accepted twin.
    return max(options, default=None, key=lambda o: (
        has_affiliation(o[1]), o[0] == "openalex-publisher-doi",
        sum(bool(a.get("institutions")) for a in o[1]["authorships"])))


def image_affiliations(check, parsed):
    """(affiliations, source) for one author after the page image was reviewed.

    The page image overrides the text parser: it is the same document, read the
    way a person reads it.
    """
    page = check["page_affiliations"]
    if check.get("resolved_affiliations"):
        return list(check["resolved_affiliations"]), "publisher-pdf-image"
    # "correct" without a parsed value: the reviewer confirmed the parser's string,
    # but the paper's extraction was below PDF_ACCEPT, so the page text is the evidence.
    if page and (check["verdict"] in ("wrong", "missing") or check["verdict"] == "correct" and not parsed):
        return list(page), "publisher-pdf-image"
    if check["verdict"] in ("absent", "unclear", "not_found"):
        # Do not credit what the review could not confirm. A matched OpenAlex
        # record may still supply the affiliation.
        return [], "publisher-pdf"
    return parsed, "publisher-pdf"


def build_row(ed, member, disc, oa, pdf=None, verify=None):
    evidence = {"dois": [], "rejected": []}
    chosen = choose_openalex(member, disc, oa, ed.year, evidence)
    source, work, pairs = chosen or (None, None, [])
    aligned = dict(pairs)
    review = verify or {}
    withheld = bool(review.get("pdf_withheld"))
    image_ok = bool(review.get("image_ok")) and not withheld and not review.get("source_discrepancy")
    pdf_ok = (bool(pdf) and (not verify or image_ok) and pdf.get("confidence") in PDF_ACCEPT
              and len(pdf.get("affiliations") or []) == len(member["authors"]))
    authorships, conflicts = [], []
    for i, name in enumerate(member["authors"]):
        oa_author = work["authorships"][aligned[i]] if i in aligned else {}
        institutions, raw = oa_author.get("institutions") or [], oa_author.get("raw_affiliations") or []
        row = {"author_id": oa_author.get("author_id") or f"{ed.venue}:name:{author_slug(name, '')}",
               "author_name": name, "institutions": [], "raw_affiliations": []}
        pdf_values, pdf_source = (list(pdf["affiliations"][i]) if pdf_ok else []), "publisher-pdf"
        if image_ok and i < len(verify["authors"]):
            pdf_values, pdf_source = image_affiliations(verify["authors"][i], pdf_values)
        if pdf_values and (institutions or raw):
            oa_strings = list(raw) + [x.get("display_name") or "" for x in institutions]
            if not pdf_affiliations.strings_agree(pdf_values, oa_strings):
                conflicts.append({"author": name, "pdf": pdf_values, "openalex": oa_strings[:3]})
        if pdf_values and (ed.prefer_pdf or not (institutions or raw)):
            # Raw strings only: institutions are resolved downstream through
            # data/affiliation-map.csv, exactly like Crossref strings.
            row.update(raw_affiliations=pdf_values, affiliation_source=pdf_source)
        elif institutions or raw:
            row.update(institutions=institutions, raw_affiliations=raw, affiliation_source=source)
        authorships.append(row)
    if pdf:
        evidence["pdf"] = {"confidence": pdf.get("confidence"), "layout": pdf.get("layout"),
                           "credited": pdf_ok, "reason": pdf.get("reason")}
    if verify:
        evidence["pdf_image_check"] = {"kind": verify.get("kind"), "model": verify.get("model"),
                                       "image_ok": verify.get("image_ok"),
                                       "byline_discrepancy": verify.get("byline_discrepancy", False),
                                       "source_discrepancy": verify.get("source_discrepancy", False),
                                       "pdf_withheld": withheld, "resolution": verify.get("resolution"),
                                       "verdicts": [a["verdict"] for a in verify["authors"]]}
    if conflicts:
        evidence["pdf_openalex_conflicts"] = conflicts
    if chosen:
        evidence.update(openalex_id=work.get("id"), openalex_doi=norm_doi(work.get("doi")), source=source,
                        aligned_authors=len(aligned), candidate_authors=len(work["authorships"]))
    if disc:
        evidence["discovered_via"] = disc.get("source") if disc.get("status") == "ok" else None
    return {
        "id": member["paper_key"],
        "doi": f"https://doi.org/{member['publisher_doi']}" if member.get("publisher_doi") else None,
        "title": member["title"],
        "publication_year": ed.year,
        "type": "proceedings-article",
        "source": urllib.parse.urlsplit(member["membership_url"]).netloc,
        "membership": {k: member.get(k) for k in ("membership_id", "membership_url", "pdf_url", "track")},
        "evidence": evidence,
        "authorships": authorships,
    }


def stage_build(ed):
    members = read_jsonl(ed.membership_path)
    disc = {r["paper_key"]: r for r in read_jsonl(ed.discovery_path)}
    oa = {r["key"]: r for r in read_jsonl(ed.openalex_path)}
    pdfs = {r["paper_key"]: r for r in read_jsonl(ed.pdf_extract_path)}
    checks = load_checks(ed)
    tracks = set(ed.config["include_tracks"])
    included, excluded = [], []
    for member in members:
        row = build_row(ed, member, disc.get(member["paper_key"]), oa, pdfs.get(member["paper_key"]),
                        checks.get(member["paper_key"]))
        (included if member["track"] in tracks else excluded).append(row)
    keys = Counter(work_key(r, ed.venue, ed.year) for r in included)
    counts = Counter(works=len(included), excluded_track_rows=len(excluded),
                     duplicate_work_keys=sum(c - 1 for c in keys.values() if c > 1))
    for row in included:
        source = row["evidence"].get("source")
        counts[f"evidence:{source or 'none'}"] += 1
        counts["rejected_candidates"] += len(row["evidence"]["rejected"])
        counts["pdf_openalex_conflict_slots"] += len(row["evidence"].get("pdf_openalex_conflicts") or [])
        for a in row["authorships"]:
            counts[f"slot_source:{a.get('affiliation_source') or 'none'}"] += 1
    sha = atomic_write_lines(ed.works_path, included)
    atomic_write_lines(ed.cache_dir / "excluded-tracks.jsonl", excluded)
    ed.mark("build", True, counts)
    ed.state["build"]["sha256"] = sha
    ed.save_state()
    return counts

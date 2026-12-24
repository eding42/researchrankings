"""Quality gates for a staged ML edition, and the manifest that records them."""
from __future__ import annotations

from collections import Counter
import hashlib
import json

from ml_build import PDF_ACCEPT, load_authorless, load_checks
from ml_stage import ROOT, STAGES, read_jsonl, sha256_file
import pdf_verify
from refresh_ml import atomic_write_json, atomic_write_lines, utc_now

AFFILIATION_SOURCES = {"openalex-publisher-doi", "openalex-arxiv-doi", "openalex-title-match", "publisher-pdf",
                       "publisher-pdf-image"}
# Minimum extractor accuracy (author slots, high-confidence sample, judged
# against the page image) for the pdf_verification gate.
PDF_TEXT_ACCURACY_MIN = 0.98
GATES = {
    "membership_unexplained_diff_max": 0.01,
    "author_slot_affiliation_min": 0.90,
    "institution_resolution_min": 0.95,
}


def load_affiliation_map():
    """data/affiliation-map.csv, read the way aggregate.py reads it."""
    import aggregate
    return aggregate.load_affiliation_map(), aggregate.resolve_raw_affiliations


def classified_noncredit(raws, affil_map):
    """True when every raw string has an adjudicated manual row without an
    institution id: the string was judged and deliberately credits nothing."""
    rows = [affil_map.get(r) for r in raws]
    return bool(rows) and all(isinstance(r, dict) and r.get("status") == "manual"
                              and not (r.get("institution_id") or "").strip() for r in rows)


def _rate(part, whole):
    return part / whole if whole else 0.0


def membership_gate(ed, works, bad_scope):
    anchors = []
    for expected in ed.config.get("expected", []):
        scope = expected["scope"]
        if scope == "included":
            have = len(works)
        elif scope == "all":
            have = len(read_jsonl(ed.membership_path))
        else:
            have = sum(w["membership"]["track"] == scope.split(":", 1)[1] for w in works)
        diff = have - expected["count"]
        anchors.append({**expected, "have": have, "diff": diff, "rel_diff": round(abs(diff) / expected["count"], 5)})
    binding = [a for a in anchors if a["scope"] == "included" or a["scope"].startswith("track:")]
    return {
        "anchors": anchors,
        "rows_without_membership_or_allowed_track": bad_scope,
        # As for every other venue, an official count proves the source on
        # recent editions; older editions from the same source need no count
        # of their own. A count that exists must still reconcile.
        "anchored": bool(binding),
        "pass": bad_scope == 0 and all(a["rel_diff"] <= GATES["membership_unexplained_diff_max"] for a in binding),
        "note": None if binding else
                "No official count for this edition; membership rests on the source proven on anchored editions.",
    }


def coverage_counts(ed, works):
    """Author slots by how far their affiliation evidence got, and papers with problems."""
    affil_map, resolve = load_affiliation_map()
    n = Counter()
    for w in works:
        covered = 0
        for a in w["authorships"]:
            source = a.get("affiliation_source")
            raws, insts = a.get("raw_affiliations") or [], a.get("institutions") or []
            n["slots"] += 1
            n["leaks"] += "profile_affiliations" in a or bool(source and source not in AFFILIATION_SOURCES)
            if not insts and not raws:
                continue
            covered += 1
            if not insts:
                # aggregate.py resolves raw strings through the curated map only
                # when institutions is empty; mirror that here.
                insts = resolve(raws, affil_map)
                n["map_resolved"] += bool(insts)
            # An adjudicated non-university string (a manual row with no
            # institution id, e.g. a company) is a decision, not a gap.
            classified = bool(insts) or classified_noncredit(raws, affil_map)
            n["institution"] += bool(insts)
            n["education"] += any(i.get("type") == "education" for i in insts)
            n["classified"] += classified
            n["image"] += source == "publisher-pdf-image"
            if source in ("publisher-pdf", "publisher-pdf-image"):
                n["pdf"] += 1
                n["pdf_resolved"] += classified
        n["affiliated"] += covered
        n["papers_full"] += bool(w["authorships"]) and covered == len(w["authorships"])
        n["papers_any"] += covered > 0
        n["byline_mismatch"] += (not w["evidence"].get("source")
                                 and any("byline_mismatch" in r["reasons"] for r in w["evidence"]["rejected"]))
        membership = w.get("membership") or {}
        n["bad_scope"] += (not membership.get("membership_id")
                           or membership.get("track") not in ed.config["include_tracks"])
    return n


def compute_gates(ed, works):
    n = coverage_counts(ed, works)
    checks = load_checks(ed)
    reviewed = list(checks.values())
    not_found = sum(a.get("verdict") == "not_found" and not a.get("resolution")
                    for r in reviewed for a in r.get("authors", []))
    byline_discrepancies = sum(bool(r.get("byline_discrepancy")) for r in reviewed)
    source_discrepancies = sum(bool(r.get("source_discrepancy")) for r in reviewed)
    authorless = load_authorless(ed.authorless_path)
    empty = [w["id"] for w in works if not w["authorships"]]
    undocumented = sum(key not in authorless for key in empty)
    affiliation_rate, resolution_rate = _rate(n["affiliated"], n["slots"]), _rate(n["classified"], n["affiliated"])
    duplicates = (ed.state.get("build") or {}).get("counts", {}).get("duplicate_work_keys", 0)
    pdf_state = (ed.state.get("pdf") or {}).get("counts", {})
    accuracy, correct, wrong = pdf_verify.sample_accuracy(checks)
    sample_complete, sample_expected = pdf_verify.sample_complete(ed, checks)
    kinds = Counter(r["kind"] for r in reviewed)
    return {
        "membership": membership_gate(ed, works, n["bad_scope"]),
        "paper_specific_affiliations": {
            "author_slots": n["slots"], "slots_with_affiliation": n["affiliated"], "rate": round(affiliation_rate, 4),
            "papers": len(works), "papers_fully_covered": n["papers_full"], "papers_any_coverage": n["papers_any"],
            "threshold": GATES["author_slot_affiliation_min"],
            "pass": affiliation_rate >= GATES["author_slot_affiliation_min"],
        },
        "institution_resolution": {
            "slots_with_affiliation": n["affiliated"], "slots_with_institution": n["institution"],
            "slots_with_education_institution": n["education"],
            "slots_resolved_or_classified_noncredit": n["classified"],
            "resolved_via_affiliation_map": n["map_resolved"], "pdf_slots": n["pdf"], "pdf_slots_resolved": n["pdf_resolved"],
            "note": "PDF strings resolve only after normalize_semantic.py adds them to data/affiliation-map.csv."
                    if n["pdf"] > n["pdf_resolved"] else None,
            "rate": round(resolution_rate, 4), "threshold": GATES["institution_resolution_min"],
            "pass": resolution_rate >= GATES["institution_resolution_min"],
        },
        "byline_integrity": {
            "papers_without_evidence_due_to_byline_mismatch": n["byline_mismatch"],
            "pdf_author_slots_not_found": not_found, "pdf_byline_discrepancy_papers": byline_discrepancies,
            "empty_bylines": undocumented, "documented_authorless_papers": len(empty) - undocumented,
            "pass": not undocumented and not_found == 0 and byline_discrepancies == 0,
        },
        "scope_purity": {"duplicate_work_keys": duplicates, "pass": duplicates == 0 and n["bad_scope"] == 0,
                         "audit_sample": str(ed.dir / "audit-sample.jsonl")},
        "profile_leakage": {"author_slots_with_profile_or_unknown_source": n["leaks"], "pass": n["leaks"] == 0},
        "pdf_evidence": {
            "papers_extracted": pdf_state.get("extracted", 0),
            "confidence": {k.split(":", 1)[1]: v for k, v in pdf_state.items() if k.startswith("confidence:")},
            "review_queue": pdf_state.get("review_queue", 0),
            "review_queue_path": str(ed.dir / "pdf-review.jsonl"),
            # Conflicts and the review queue need human review but do not by
            # themselves block the edition.
            "pdf_openalex_conflict_slots": sum(len(w["evidence"].get("pdf_openalex_conflicts") or []) for w in works),
            "credited_confidence_levels": sorted(PDF_ACCEPT), "prefer_pdf": ed.prefer_pdf,
            "slots_from_image": n["image"],
            "source_discrepancy_papers": source_discrepancies, "pass": source_discrepancies == 0,
        },
        "pdf_verification": {
            "sample_papers_checked": kinds["sample"], "sample_papers_expected": sample_expected,
            "sample_complete": sample_complete,
            "extractor_slots_correct": correct, "extractor_slots_wrong": wrong,
            "extractor_accuracy": round(accuracy, 4) if accuracy is not None else None,
            "threshold": PDF_TEXT_ACCURACY_MIN,
            "review_papers_read_from_image": kinds["review"], "conflict_papers_checked": kinds["conflict"],
            "judge_model": sorted({r["model"] for r in reviewed if r.get("model")}),
            "pass": sample_complete and accuracy is not None and accuracy >= PDF_TEXT_ACCURACY_MIN,
            "note": None if accuracy is not None else "Image verification not run: --stage verify-prep, then the verify-pdf-affiliations skill, then --stage verify-apply",
        },
    }


def stage_gates(ed):
    works = read_jsonl(ed.works_path)
    gates = compute_gates(ed, works)
    sample = sorted(works, key=lambda w: hashlib.sha256(w["id"].encode()).hexdigest())[:100]
    atomic_write_lines(ed.dir / "audit-sample.jsonl",
                       [{"id": w["id"], "title": w["title"], "track": w["membership"]["track"],
                         "url": w["membership"]["membership_url"], "authors": [a["author_name"] for a in w["authorships"]],
                         "evidence": w["evidence"].get("source")} for w in sample])
    passed = all(g["pass"] for g in gates.values())
    ed.mark("gates", True, Counter(passed=int(passed)))
    ed.state["gates"]["gates"] = gates
    ed.state["gates"]["gates_passed"] = passed
    ed.save_state()
    return gates, passed


def write_manifest(manifest_path, ed, stats):
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    gates_entry = ed.state.get("gates") or {}
    passed = bool(gates_entry.get("gates_passed"))
    all_done = all(ed.is_done(s) for s in STAGES)
    row = {
        "venue": ed.venue, "year": ed.year,
        "status": "complete" if (all_done and passed) else "staged",
        "sha256": sha256_file(ed.works_path), "path": str(ed.works_path.relative_to(ROOT)) if ed.works_path.is_relative_to(ROOT) else str(ed.works_path),
        "works": len(read_jsonl(ed.works_path)), "membership_source": ed.config.get("url") or ed.config.get("invitation"),
        "include_tracks": ed.config["include_tracks"],
        "stages": {s: {k: v for k, v in (ed.state.get(s) or {}).items() if k != "gates"} for s in STAGES},
        "gates": gates_entry.get("gates"), "gates_passed": passed,
        "http_last_run": stats,
    }
    results = [r for r in manifest.get("results", []) if (r.get("venue"), r.get("year")) != (ed.venue, ed.year)]
    results.append(row)
    manifest.update({
        "generated_at": utc_now(), "provider": "harvest_ml.py",
        "membership_semantics": "Rows come only from the publisher's official edition list; track filter applied at build.",
        "affiliation_semantics": "Only paper-specific evidence populates raw_affiliations/institutions: OpenAlex work-author joins for the publisher DOI or an identity-checked arXiv twin, and the author block of the final publisher PDF (affiliation_source records which, per author). Semantic Scholar supplies arXiv identifiers only; no author-profile affiliations are stored.",
        "status_semantics": "status is 'complete' only when every stage is done and every gate passes; otherwise 'staged'.",
        "gate_thresholds": GATES,
        "results": sorted(results, key=lambda r: (r["venue"], r["year"])),
    })
    atomic_write_json(manifest_path, manifest)
    return row

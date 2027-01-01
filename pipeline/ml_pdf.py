"""Download final publisher PDFs and read author affiliations from their first page."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

from ml_membership import openreview_token
from ml_stage import ROOT, USER_AGENT, HarvestError, append_jsonl, read_jsonl
import pdf_affiliations
import pdf_verify
from refresh_ml import atomic_write_lines, utc_now

PDF_WORKERS = 4


def download_pdf(url, attempts=6):
    """Fetch one PDF. Returns bytes; raises HarvestError after retries."""
    headers = {"User-Agent": USER_AGENT}
    is_or = "openreview.net" in url
    if is_or:
        token = openreview_token(ROOT / ".env")
        if token and isinstance(token, str):
            headers["Authorization"] = f"Bearer {token}"
    for attempt in range(attempts):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=120) as response:
                body = response.read()
            if not body.startswith(b"%PDF"):
                idx = body.find(b"%PDF")
                if 0 <= idx < 2048:
                    body = body[idx:]
                else:
                    raise HarvestError(f"Not a PDF: {url}")
            return body
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt + 1 < attempts:
                wait = (4 * (attempt + 1)) if (is_or and exc.code == 429) else min(60, 2 ** attempt)
                time.sleep(wait)
                continue
            raise HarvestError(f"HTTP {exc.code} for {url}") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt + 1 < attempts:
                time.sleep(min(60, 2 ** attempt))
                continue
            raise HarvestError(f"Network failure for {url}") from None
    raise HarvestError(f"Retries exhausted for {url}")


def stage_pdf(ed, workers=PDF_WORKERS, keep_pdfs=False, offline=False):
    """Final publisher PDF -> stored first-page text -> per-author affiliations.

    Two layers so each is cheap to redo: pdf-fetch.jsonl (append-only; one
    successful row per paper means its text is on disk) and pdf-extract.jsonl
    (rewritten every run from the stored text). A download failure is logged
    and retried next run; it never counts as "no affiliations".
    """
    members = ed.included()
    ed.pdf_text_dir.mkdir(parents=True, exist_ok=True)
    ed.pdf_dir.mkdir(parents=True, exist_ok=True)
    fetched = {r["paper_key"]: r for r in read_jsonl(ed.pdf_fetch_path) if r.get("status") == "ok"}
    counts = Counter()

    def text_path(m):
        return ed.pdf_text_dir / f"{m['membership_id']}.txt"

    # An ICML page keys its affiliations in a footnote of the left column,
    # which full-width text interleaves with the right one.
    pmlr = ed.config.get("adapter") == "pmlr_bib"

    def left_path(m):
        return ed.pdf_text_dir / f"{m['membership_id']}.left.txt"

    def read_left(m):
        path, pdf_path = left_path(m), ed.pdf_dir / f"{m['membership_id']}.pdf"
        if pmlr and not path.exists() and pdf_path.exists():
            path.write_text(pdf_affiliations.left_column_text(pdf_path), encoding="utf8")
        return path.read_text(encoding="utf8") if path.exists() else None

    def fetch(member):
        pdf_path = ed.pdf_dir / f"{member['membership_id']}.pdf"
        if pdf_path.exists():
            body, source = pdf_path.read_bytes(), "local"
        elif not member.get("pdf_url"):
            raise HarvestError("No verified publisher PDF URL for this paper")
        elif offline:
            raise HarvestError("--offline and PDF not downloaded")
        else:
            body, source = download_pdf(member["pdf_url"]), "download"
            tmp = pdf_path.with_suffix(".part")
            tmp.write_bytes(body)
            os.replace(tmp, pdf_path)
        text = pdf_affiliations.first_page_text(pdf_path)
        tpath = text_path(member)
        tmp = tpath.with_suffix(".part")
        tmp.write_text(text, encoding="utf8")
        os.replace(tmp, tpath)
        result = pdf_affiliations.extract(text, member["authors"], read_left(member))
        # Keep the PDF only where a human (or the image fallback) may need it.
        if not keep_pdfs and result["confidence"] == "high":
            pdf_path.unlink()
        return {"paper_key": member["paper_key"], "status": "ok", "source": source,
                "pdf_sha256": hashlib.sha256(body).hexdigest(), "pdf_bytes": len(body),
                "text_sha256": hashlib.sha256(text.encode("utf8")).hexdigest(), "at": utc_now()}

    todo = [m for m in members if m["paper_key"] not in fetched or not text_path(m).exists()
            or (pmlr and not left_path(m).exists() and not offline)]
    counts["already_fetched"] = len(members) - len(todo)
    if todo:
        start = time.monotonic()
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = {pool.submit(fetch, m): m for m in todo}
            for number, future in enumerate(futures, 1):
                member = futures[future]
                try:
                    row = future.result()
                except (HarvestError, OSError, subprocess.SubprocessError) as exc:
                    counts["fetch_errors"] += 1
                    append_jsonl(ed.pdf_fetch_path, {"paper_key": member["paper_key"], "status": "error",
                                                     "error": str(exc)[:200], "at": utc_now()})
                    continue
                append_jsonl(ed.pdf_fetch_path, row)
                fetched[member["paper_key"]] = row
                counts[f"fetched_{row['source']}"] += 1
                if number % 250 == 0:
                    print(f"  [{ed.venue}/{ed.year}] PDFs {number}/{len(todo)} ({time.monotonic() - start:.0f}s)", flush=True)

    rows, review = [], []
    for member in members:
        tpath = text_path(member)
        if member["paper_key"] not in fetched or not tpath.exists():
            continue
        result = pdf_affiliations.extract(tpath.read_text(encoding="utf8"), member["authors"], read_left(member))
        rows.append({"paper_key": member["paper_key"], "extractor_version": pdf_affiliations.EXTRACTOR_VERSION,
                     "text_sha256": fetched[member["paper_key"]].get("text_sha256"), **result})
        counts[f"confidence:{result['confidence']}"] += 1
        counts[f"layout:{result['layout']}"] += 1
        if result["confidence"] != "high":
            pdf_path = ed.pdf_dir / f"{member['membership_id']}.pdf"
            review.append({"paper_key": member["paper_key"], "title": member["title"], "confidence": result["confidence"],
                           "reason": result["reason"], "authors": member["authors"], "extracted": result["affiliations"],
                           "pdf_url": member["pdf_url"], "local_pdf": str(pdf_path) if pdf_path.exists() else None})
    atomic_write_lines(ed.pdf_extract_path, rows)
    atomic_write_lines(ed.dir / "pdf-review.jsonl", review)
    counts["papers"] = len(members)
    counts["extracted"] = len(rows)
    counts["review_queue"] = len(review)
    complete = len(rows) == len(members)
    ed.mark("pdf", complete, counts)
    if not complete:
        print(f"  pdf incomplete: {len(members) - len(rows)} papers without text (re-run to retry)", file=sys.stderr)
    return counts


def pdf_verification_reminder(ed):
    """Text telling the agent reading this output to run image verification.

    None once every review-queue paper and the accuracy sample have been
    verified and applied. Printed after the pdf stage on every run until then,
    because the pdf_verification gate fails without it.
    """
    review = {r["paper_key"] for r in read_jsonl(ed.dir / "pdf-review.jsonl")}
    verified = {r["paper_key"]: r for r in read_jsonl(ed.pdf_verify_path)}
    sample_done = any(r["kind"] == "sample" for r in verified.values())
    if review <= set(verified) and sample_done:
        return None
    status = pdf_verify.status(ed)
    prepared = pdf_verify.paths(ed)["batches"].exists() and status["pending_batches"]
    cmd = f"python3 pipeline/harvest_ml.py --venue {ed.venue} --year {ed.year}"
    lines = ["=" * 78,
             "NEXT REQUIRED STEP: image-verify the PDF-extracted affiliations",
             f"  review queue: {len(review)} papers the text parser did not fully resolve; "
             f"verified so far: {len(review & set(verified))}; accuracy sample: {'done' if sample_done else 'not run'}"]
    if prepared:
        lines.append(f"  prepared and pending: {status['pending_batches']} batches / {status['pending_images']} images "
                     f"{status['by_kind']}")
    else:
        lines.append(f"  1. {cmd} --stage verify-prep")
    step = 1 if prepared else 2
    lines += [f"  {step}. run the verify-pdf-affiliations skill "
              "(it asks the user which subagent model and how much to run)",
              f"  {step + 1}. {cmd} --stage verify-apply, then --stage build",
              "  Until then the pdf_verification gate fails and this edition stays 'staged'.",
              "=" * 78]
    return "\n".join(lines)

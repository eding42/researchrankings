#!/usr/bin/env python3
"""Harvest publisher-defined ICLR, ICML, and NeurIPS proceedings into a staged cache.

Publisher bylines define the credit denominator. Affiliations require
identity-checked OpenAlex works or the final publisher PDF; Semantic Scholar
provides identifiers only. Every stage is resumable, and failing coverage or
image-verification gates keep the edition staged. See docs/ml-pipeline.md.

Example: python3 pipeline/harvest_ml.py --venue iclr --year 2025 --stage all
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ml_build import stage_build  # noqa: E402
from ml_discover import stage_discover, stage_enrich  # noqa: E402
from ml_gates import STAGES, stage_gates, write_manifest  # noqa: E402
from ml_membership import reconcile_openreview, stage_membership  # noqa: E402
from ml_pdf import PDF_WORKERS, download_pdf, pdf_verification_reminder, stage_pdf  # noqa: E402
from ml_stage import ROOT, Edition, Fetcher, HarvestError, read_jsonl  # noqa: E402
import pdf_verify  # noqa: E402
from refresh_ml import RefreshError, load_key  # noqa: E402

DEFAULT_STAGE_ROOT = ROOT / ".tmp" / "ml-harvest"
DEFAULT_MANIFEST = ROOT / "data" / "refresh" / "ml-harvest-2026-10-29.json"


def stage_normalize(ed, stage_root):
    """Resolve this edition's new raw strings into data/affiliation-map.csv.

    Writes the shared map, so it is never part of --stage all and refuses to
    start while another map writer is running.
    """
    others = subprocess.run(["pgrep", "-af", "normalize_|fix_acronym|fix_name|fix_campus|adjudication.py"],
                            capture_output=True).stdout.decode().splitlines()
    others = [line for line in others if "pgrep" not in line and str(os.getpid()) != line.split()[0]]
    if others:
        raise HarvestError("another affiliation-map writer is running: " + "; ".join(others)[:300])
    venv = ROOT / ".venv" / "bin" / "python"
    if venv.exists():
        cmd = [str(venv), str(ROOT / "pipeline" / "normalize_semantic.py")]
    else:
        print("  .venv not found: using the stdlib normalizer (normalize_affiliations_local.py)")
        cmd = [sys.executable, str(ROOT / "pipeline" / "normalize_affiliations_local.py")]
    cmd += ["--cache-dir", str(Path(stage_root) / "cache"), "--venue", ed.venue, "--year", str(ed.year)]
    print("  " + " ".join(cmd), flush=True)
    if subprocess.run(cmd, cwd=ROOT).returncode != 0:
        raise HarvestError("normalizer failed")
    return {"normalizer": Path(cmd[1]).name}


def gate_results(ed):
    gates, passed = stage_gates(ed)
    return {**{name: gate["pass"] for name, gate in gates.items()}, "all_passed": passed}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--venue", required=True, choices=("iclr", "icml", "neurips"))
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--stage", default="all",
                        choices=STAGES + ("all", "reconcile-openreview", "normalize", "verify-prep", "verify-status", "verify-apply"))
    parser.add_argument("--stage-root", type=Path, default=DEFAULT_STAGE_ROOT)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--max-list-calls", type=int, default=80, help="OpenAlex list-call budget for this run")
    parser.add_argument("--max-search-calls", type=int, default=400,
                        help="Cap OpenAlex title-search calls this run (10 credits = $0.001 each)")
    parser.add_argument("--s2-match", action="store_true",
                        help="Also try S2 per-title match (needs S2_API_KEY in .env)")
    parser.add_argument("--max-match-calls", type=int, default=None, help="Cap S2 title-match calls this run")
    parser.add_argument("--restart-stage", choices=STAGES, default=None,
                        help="Discard this stage's outputs (and invalidate later stages) before running")
    parser.add_argument("--offline", action="store_true", help="Use only cached HTTP responses")
    parser.add_argument("--pdf-workers", type=int, default=PDF_WORKERS,
                        help="Parallel PDF downloads")
    parser.add_argument("--keep-pdfs", action="store_true", help="Keep every downloaded PDF, not just review-queue ones")
    parser.add_argument("--prefer-openalex", action="store_true",
                        help="Prefer OpenAlex affiliations where both exist (default: publisher PDF first)")
    parser.add_argument("--env", type=Path, default=ROOT / ".env")
    verify = parser.add_argument_group(
        "image verification (verify-prep / verify-status / verify-apply)",
        "Agents read images through the verify-pdf-affiliations skill; this script prepares and validates batches.")
    verify.add_argument("--verify-sample", type=int, default=pdf_verify.DEFAULT_SAMPLE,
                        help="High-confidence papers sampled to measure extractor accuracy")
    verify.add_argument("--verify-batch", type=int, default=pdf_verify.DEFAULT_BATCH, help="Images per subagent")
    verify.add_argument("--verify-limit", type=int, default=None, help="Only the first N tasks (pilots)")
    args = parser.parse_args(argv)
    from cache_store import require_current
    require_current(ROOT / "cache")

    fetcher = Fetcher(args.stage_root / "raw", offline=args.offline)
    try:
        ed = Edition(args.venue, args.year, args.stage_root, fetcher, args.env)
        ed.prefer_pdf = not args.prefer_openalex
        if args.stage == "reconcile-openreview":
            report = reconcile_openreview(ed)
            print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in report.items()}, indent=2))
            return 0
        if args.stage == "normalize":
            print(json.dumps(stage_normalize(ed, args.stage_root)))
            print("  next: harvest_ml.py --stage gates (resolution), then the adjudicate-affiliations skill")
            return 0
        if args.stage == "verify-prep":
            if not ed.works_path.exists():
                raise HarvestError("verify-prep needs a build first (--stage build)")
            counts = pdf_verify.prep(ed, read_jsonl(ed.works_path), args.verify_sample, args.verify_batch,
                                     args.pdf_workers, download_pdf, args.keep_pdfs, args.verify_limit)
            print(json.dumps(dict(counts), indent=2, sort_keys=True))
            print("  next: the verify-pdf-affiliations skill reads the batches with subagents, then --stage verify-apply")
            return 0
        if args.stage == "verify-status":
            print(json.dumps(pdf_verify.status(ed), indent=1))
            return 0
        if args.stage == "verify-apply":
            counts, _ = pdf_verify.apply(ed)
            print(json.dumps(dict(counts), indent=2, sort_keys=True))
            print("  next: --stage build, then --stage gates")
            return 0
        if args.restart_stage:
            outputs = {"membership": [ed.membership_path], "discover": [ed.discovery_path, ed.dir / "title-search-misses.jsonl"],
                       "enrich": [ed.openalex_path], "pdf": [ed.pdf_extract_path],
                       "build": [ed.works_path], "gates": []}
            for stage in STAGES[STAGES.index(args.restart_stage):]:
                ed.state.pop(stage, None)
            for path in outputs[args.restart_stage]:
                if path.exists():
                    path.unlink()
            ed.save_state()
        stages = STAGES if args.stage == "all" else (args.stage,)
        key = load_key(args.env)
        run = {
            "membership": lambda: stage_membership(ed),
            "discover": lambda: stage_discover(ed, key, args.max_search_calls, args.s2_match, args.max_match_calls),
            "enrich": lambda: stage_enrich(ed, key, args.max_list_calls),
            "pdf": lambda: stage_pdf(ed, args.pdf_workers, args.keep_pdfs, args.offline),
            "build": lambda: stage_build(ed),
            "gates": lambda: gate_results(ed),
        }
        for stage in stages:
            if ed.is_done(stage) and stage != "gates":
                print(f"[{args.venue}/{args.year}] {stage}: up to date")
                if stage == "pdf" and (reminder := pdf_verification_reminder(ed)):
                    print(reminder, flush=True)
                continue
            if args.offline and stage == "enrich" and not ed.is_done("enrich"):
                raise HarvestError("--offline cannot run an incomplete enrich stage")
            print(f"[{args.venue}/{args.year}] {stage} ...", flush=True)
            result = run[stage]()
            print(json.dumps(dict(result), indent=2, sort_keys=True))
            if stage == "pdf" and ed.is_done("pdf") and (reminder := pdf_verification_reminder(ed)):
                print(reminder, flush=True)
            if not ed.is_done(stage):
                print(f"[{args.venue}/{args.year}] {stage} incomplete; later stages not run", file=sys.stderr)
                break
        row = write_manifest(args.manifest, ed, dict(fetcher.stats))
        print(f"[{args.venue}/{args.year}] manifest status={row['status']} gates_passed={row['gates_passed']} works={row['works']}")
    except (HarvestError, RefreshError, pdf_verify.VerifyError) as exc:
        print(f"harvest_ml: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

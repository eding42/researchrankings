"""Multi-layer data quality verifier for ResearchRankings pipeline.

Run after harvest, normalization, or aggregation to catch pipeline bugs,
data corruption, and affiliation mismatches before they reach the rankings.

Usage:
    python3 pipeline/verify.py --all                 # Every phase
    python3 pipeline/verify.py --phase 4             # Global audit only (verify_global.py)
    python3 pipeline/verify.py --phase 5             # Author integrity only (verify_authors.py)
    python3 pipeline/verify.py --phase 1             # Harvest integrity only
    python3 pipeline/verify.py --phase 3 --area architecture  # Single area
    python3 pipeline/verify.py --report              # Write report file
"""
import argparse
import csv
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import date
from functools import lru_cache

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from aggregation_runtime import available_cpus  # noqa: E402
from scan_pool import run_scans  # noqa: E402
from workkey import work_key  # noqa: E402  (shared work-identity helper)
from aggregate import raw_affiliations  # noqa: E402
from credit_rules import load_rules  # noqa: E402
from fields import add_field_argument, get_field  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AREAS_JSON = os.path.join(REPO_ROOT, "data", "areas.json")
CACHE_DIR = os.path.join(REPO_ROOT, "cache")
SITE_DATA = os.path.join(REPO_ROOT, "site", "data")
PUBLISHED_DATA = SITE_DATA
MAP_CSV = os.path.join(REPO_ROOT, "data", "affiliation-map.csv")
KNOWN_JSON = os.path.join(REPO_ROOT, "data", "known-strong.json")
INST_JSON = os.path.join(REPO_ROOT, "data", "institutions.json")
REPORTS_DIR = os.path.join(REPO_ROOT, "data", "reports")
CREDIT_TYPES = {"education"}

# Keep findings few. A line belongs here only when somebody can act on it:
# standing weaknesses are grouped one line per venue, per-paper or
# per-institution listings are left out, and anything that got worse since the
# last snapshot is reported on its own.
COVERAGE_LOW = 50       # venue-years under this % are listed, grouped by venue
RESOLUTION_LOW = 50
REGRESSION_EPSILON = 0.5    # pp; below this is float/rounding noise, not a real drop
REGRESSION_CRITICAL_DROP = 50
REGRESSION_HIGH_DROP = 10

# ── Under-collection thresholds (added 2026-07-25) ────────────────────
# These close a blind spot that let the `ml` area ship in the live default
# selection while NeurIPS and ICLR had ZERO works harvested and ICML was 88%
# missing affiliations. Every pre-existing check passed: the known-strong
# tripwire only asserts non-zero, and Stanford/MIT/CMU/Berkeley/UCLA all had
# non-zero counts off the ~8% of ICML that did resolve. Nothing asked whether
# the area had enough data to rank at all.
AREA_GAP_CRITICAL = 50   # % of an area's author slots with NO affiliation signal
AREA_GAP_HIGH = 25
AREA_GAP_MEDIUM = 15
# Relative floor: an area holding a small fraction of the median area's
# institution count is under-collected, not merely niche. Relative rather than
# absolute so it self-calibrates as the corpus grows.
AREA_INST_CRITICAL_FRAC = 0.15
AREA_INST_HIGH_FRAC = 0.30

# ── Non-research contamination (added 2026-07-25) ─────────────────────
# Adjusted count is 1/N per author, so a single-author non-research item earns
# its institution a full 1.0 -- 4x what an author gets on a 4-author paper.
# 66 single-author science-fiction columns in Science Robotics were enough to
# put one institution at #1 in that venue at double the runner-up. Single
# authorship is a PRIOR, not a verdict: tit (8.2%) and automatica (6.2%) are
# theory venues where solo-authored research is entirely normal. So this only
# flags venues for review; pipeline/detect_editorials.py does the semantic
# scoring and a human curates data/excluded-works.csv.
SOLO_SHARE_HIGH = 15     # % of a venue's credited works that are single-author
SOLO_SHARE_MEDIUM = 8
SOLO_MIN_WORKS = 200     # below this, the share is too noisy to act on
# Titles that are non-research on their face. Cheap stdlib backstop for items
# the semantic pass hasn't been run on yet.
NONRESEARCH_TITLE_RE = re.compile(
    r"\b(editorial|erratum|corrigendum|obituary|in memoriam|book review|"
    r"news and views|in this issue|retraction of|letter to the editor)\b", re.I)


# ════════════════════════════════════════════════════════════════════
# Shared: one-pass authorship quality scan
# ════════════════════════════════════════════════════════════════════

_QUALITY_RULES = None
_HARVEST_EXCLUDED = frozenset()
_HARVEST_RULES = None


def _init_quality_worker(rules):
    global _QUALITY_RULES
    _QUALITY_RULES = rules


def _scan_quality_venue(args):
    cache_dir, vkey = args
    rules = _QUALITY_RULES
    vy_stats = {}
    nested = {}
    vdir = os.path.join(cache_dir, vkey)
    if not os.path.isdir(vdir):
        return vy_stats, nested
    for yd in sorted(os.listdir(vdir)):
        if not yd.isdigit():
            continue
        wf = os.path.join(vdir, yd, "works.jsonl")
        if not os.path.exists(wf):
            continue
        year = int(yd)
        s = {"total": 0, "native_clean": 0, "native_flawed": 0,
             "raw_resolved": 0, "raw_unresolved": 0, "empty": 0, "printed": 0}
        with open(wf) as f:
            for line in f:
                w = json.loads(line)
                for a in w.get("authorships", []):
                    s["total"] += 1
                    s["printed"] += a.get("affiliation_source", "").startswith("publisher-pdf")
                    insts = a.get("institutions") or []
                    raw = raw_affiliations(a)
                    if insts:
                        clean = True
                        for inst in insts:
                            iid = inst.get("id")
                            lineage = inst.get("lineage") or [iid]
                            if len(lineage) > 1:
                                clean = False
                                entry = nested.get(iid)
                                if entry is None:
                                    nested[iid] = {"count": 1, "name": inst.get("display_name", "")}
                                else:
                                    entry["count"] += 1
                            if not inst.get("country_code") or not inst.get("type"):
                                clean = False
                        if clean:
                            s["native_clean"] += 1
                        else:
                            s["native_flawed"] += 1
                    elif raw:
                        if rules.credited(a, year):
                            s["raw_resolved"] += 1
                        else:
                            s["raw_unresolved"] += 1
                    else:
                        s["empty"] += 1
        vy_stats[(vkey, year)] = s
    return vy_stats, nested


def scoped_venues(areas, args):
    """Venue to area, for the areas this run covers."""
    return {v["key"]: ak for ak, area in areas["areas"].items()
            if not args.area or args.area == "all" or ak == args.area for v in area["venues"]}


def worker_count(args):
    return 1 if getattr(args, "sequential", False) else max(1, getattr(args, "workers", None) or available_cpus())


def quality_plan(areas, args, rules):
    return _scan_quality_venue, _init_quality_worker, (rules,), scoped_venues(areas, args)


def compute_quality_scan(areas, args, rules, scanned=None):
    """One pass over every cached work, classifying each authorship into:
      - native_clean:  institutions[] resolved AND unambiguous lineage (len 1)
                        AND has country_code AND has type  ("perfect")
      - native_flawed: institutions[] resolved but lineage is ambiguous
                        (len > 1) or missing country_code/type
      - raw_resolved:  no native institutions, but raw_affiliations resolves
                        to an institution the field credits
      - raw_unresolved: raw_affiliations present but none resolve
      - empty:         neither institutions[] nor raw_affiliations present

    Returns per-(venue,year) stats, a global rollup, and a registry of
    nested-lineage institutions (id -> {count, name}) for Phase 2's
    ambiguous-lineage check.
    """
    vy_stats = {}  # (vkey, year) -> counts dict
    nested_institutions = {}  # inst_id -> {"count": n, "name": str}

    def blank():
        return {"total": 0, "native_clean": 0, "native_flawed": 0,
                "raw_resolved": 0, "raw_unresolved": 0, "empty": 0, "printed": 0}

    found = scanned or run_scans({"quality": quality_plan(areas, args, rules)}, CACHE_DIR, worker_count(args))["quality"]
    for v_stats, v_nested in (found[v] for v in sorted(found)):
        vy_stats.update(v_stats)
        for iid, entry in v_nested.items():
            cur = nested_institutions.get(iid)
            if cur is None:
                nested_institutions[iid] = dict(entry)
            else:
                cur["count"] += entry["count"]

    # Global rollup
    global_stats = blank()
    for s in vy_stats.values():
        for k in global_stats:
            global_stats[k] += s[k]

    return vy_stats, global_stats, nested_institutions


def pct(numer, denom):
    return 100.0 * numer / denom if denom else 0.0


def coverage_pct(s):
    """Any affiliation signal at all (native or raw), regardless of quality."""
    return pct(s["native_clean"] + s["native_flawed"] + s["raw_resolved"] + s["raw_unresolved"], s["total"])


def purity_pct(s):
    """Strict 'perfect record' rate: native-resolved, unambiguous, complete."""
    return pct(s["native_clean"], s["total"])


def resolution_pct(s):
    """Of raw-affiliation-only authorships, how many resolved to a real institution.
    None if this venue-year has no raw-only authorships to score (e.g. purely
    OpenAlex-native, or purely empty)."""
    raw_total = s["raw_resolved"] + s["raw_unresolved"]
    if raw_total == 0:
        return None
    return pct(s["raw_resolved"], raw_total)


def is_native_capable(s):
    """Whether this venue-year takes its institutions from OpenAlex, so 'purity' can judge it.
    One that is Crossref/S2-only, or read mostly from the publisher's own papers, holds printed
    addresses instead and is judged by how many of them resolve."""
    return (s["native_clean"] + s["native_flawed"]) > 0 and 2 * s.get("printed", 0) <= s["total"]


def load_baseline(name):
    """The accepted snapshot: beside the data checked, else beside the field's published data."""
    for folder in (SITE_DATA, PUBLISHED_DATA):
        path = os.path.join(folder, name)
        if os.path.exists(path):
            with open(path) as f:
                return json.load(f)
    return None


def baseline_path(name):
    """Where this run writes a new baseline. A candidate's waits beside it as .next.json until
    promotion, so checking the candidate again still compares with the published data."""
    if os.path.realpath(SITE_DATA) != os.path.realpath(PUBLISHED_DATA):
        name = name.replace(".json", ".next.json")
    return os.path.join(SITE_DATA, name)


def may_accept(all_flags, accept_high=False):
    """A baseline is never written over a critical finding, nor over a high one nobody reviewed."""
    return not any(flags["critical"] or (flags["high"] and not accept_high) for flags in all_flags.values())


def load_snapshot():
    return load_baseline(".coverage-snapshot.json")


def save_snapshot(vy_stats, global_stats):
    data = {
        "generated": date.today().isoformat(),
        "global": {
            "coverage_pct": round(coverage_pct(global_stats), 2),
            "purity_pct": round(purity_pct(global_stats), 2),
            "resolution_pct": round(resolution_pct(global_stats), 2) if resolution_pct(global_stats) is not None else None,
        },
        "venue_years": {
            f"{vk}/{yr}": {
                "coverage_pct": round(coverage_pct(s), 2),
                "purity_pct": round(purity_pct(s), 2) if is_native_capable(s) else None,
                "resolution_pct": round(resolution_pct(s), 2) if resolution_pct(s) is not None else None,
            }
            for (vk, yr), s in vy_stats.items()
        },
    }
    with open(baseline_path(".coverage-snapshot.json"), "w") as f:
        json.dump(data, f, indent=2)


# ════════════════════════════════════════════════════════════════════
# Phase 1: Harvest integrity
# ════════════════════════════════════════════════════════════════════

def by_venue_lines(low, what):
    """One line per venue for its venue-years under a threshold."""
    venues = defaultdict(list)
    for venue, year, share in low:
        venues[venue].append((year, share))
    return [f"[{venue}] {what} in " + ", ".join(f"{year} ({share:.0f}%)" for year, share in sorted(years))
            for venue, years in sorted(venues.items())]


def _init_harvest_worker(excluded_keys, rules):
    global _HARVEST_EXCLUDED, _HARVEST_RULES
    _HARVEST_EXCLUDED = excluded_keys
    _HARVEST_RULES = rules


def _scan_harvest_venue(args):
    cache_dir, vkey = args
    vdir = os.path.join(cache_dir, vkey)
    cached_years = set()
    counts = {}
    dup_ids = {}
    credited = 0
    solo_count = 0
    blatant = []
    if not os.path.isdir(vdir):
        return cached_years, counts, dup_ids, credited, solo_count, blatant
    for yd in sorted(os.listdir(vdir)):
        if not yd.isdigit():
            continue
        wf = os.path.join(vdir, yd, "works.jsonl")
        if not os.path.exists(wf):
            continue
        yr = int(yd)
        cached_years.add(yr)
        count = 0
        seen_ids = set()
        dups = []
        with open(wf) as f:
            for line in f:
                w = json.loads(line)
                count += 1
                pid = w.get("id", "")
                if pid and pid in seen_ids:
                    dups.append(pid)
                seen_ids.add(pid)
                aus = w.get("authorships") or []
                if any(_HARVEST_RULES.credited(a, yr) for a in aus):
                    k = work_key(w, vkey, yd)
                    if k not in _HARVEST_EXCLUDED:
                        credited += 1
                        if len(aus) == 1:
                            solo_count += 1
                        title = re.sub(r"<[^>]+>", "", w.get("title") or "")
                        if NONRESEARCH_TITLE_RE.search(title):
                            blatant.append((vkey, yd, title[:70]))
        counts[yr] = count
        if dups:
            dup_ids[yr] = dups
    return cached_years, counts, dup_ids, credited, solo_count, blatant


def excluded_works():
    path = os.path.join(REPO_ROOT, "data", "excluded-works.csv")
    if not os.path.exists(path):
        return frozenset()
    with open(path) as f:
        return frozenset(r["work_key"] for r in csv.DictReader(f) if r.get("work_key"))


def harvest_plan(areas, args, rules):
    return _scan_harvest_venue, _init_harvest_worker, (excluded_works(), rules), scoped_venues(areas, args)


def phase1_harvest(areas, args, rules, vy_stats, global_stats, prev_snapshot, scanned=None):
    """Check venue-year coverage, affiliation coverage, and coverage
    regressions vs. the last recorded run."""
    print("\n═══ Phase 1: Harvest Integrity ═══")
    flags = {"critical": [], "high": [], "medium": [], "low": []}
    venue_years_covered = defaultdict(set)

    # Build venue-to-area mapping
    v2a = {}
    for ak, area in areas["areas"].items():
        if args.area and args.area != "all" and ak != args.area:
            continue
        for v in area["venues"]:
            v2a[v["key"]] = (ak, v)

    found = scanned or run_scans({"harvest": harvest_plan(areas, args, rules)}, CACHE_DIR, worker_count(args))["harvest"]

    solo = defaultdict(int)
    credited_works = defaultdict(int)
    blatant = []

    # Check every venue's cached years
    for vkey, (cached_years, counts, dup_ids, v_credited, v_solo, v_blatant) in sorted(found.items()):
        ak, vdef = v2a[vkey]
        expected_years = vdef.get("years", {})
        expected_floor = vdef.get("expected_per_year", [None, None])[0]
        if v_credited:
            credited_works[vkey] = v_credited
        if v_solo:
            solo[vkey] = v_solo
        blatant.extend(v_blatant)

        if not cached_years:
            flags["critical"].append(
                f"[{vkey}] registered in area '{ak}' (status={vdef.get('status', '?')}) "
                f"but has ZERO cached works — never harvested"
            )

        # 1a. Missing years: registered but no cache
        for yr_str, yr_info in expected_years.items():
            yr = int(yr_str)
            if yr_info.get("source") != "none" and yr not in cached_years:
                flags["critical"].append(
                    f"[{vkey}] year {yr} registered (source={yr_info['source']}) but cache/ missing"
                )

        # 1b. Paper count vs expected
        for yr in sorted(cached_years):
            for pid in dup_ids.get(yr, ()):
                flags["medium"].append(f"[{vkey}/{yr}] duplicate paper ID: {pid}")
            count = counts[yr]
            yr_str = str(yr)
            if yr_str in expected_years:
                expected_count = expected_years[yr_str].get("count")
                if expected_count and expected_floor:
                    pctf = count / expected_floor * 100 if expected_floor else 100
                    if pctf < 70:
                        flags["high"].append(
                            f"[{vkey}/{yr}] {count} papers ({pctf:.0f}% of floor {expected_floor})"
                        )
                    elif pctf < 90:
                        flags["medium"].append(
                            f"[{vkey}/{yr}] {count} papers ({pctf:.0f}% of floor {expected_floor})"
                        )

    excluded_keys = excluded_works()
    if excluded_keys:
        print(f"  Exclusion list active: {len(excluded_keys)} works "
              f"(data/excluded-works.csv)")
    for vkey in sorted(credited_works, key=lambda k: -solo[k] / max(credited_works[k], 1)):
        n = credited_works[vkey]
        if n < SOLO_MIN_WORKS:
            continue
        share = solo[vkey] / n * 100
        if share < SOLO_SHARE_MEDIUM:
            continue
        msg = (f"[{vkey}] {share:.1f}% of credited works are single-author "
               f"({solo[vkey]}/{n}) — each earns a full 1.0; run "
               f"detect_editorials.py --venue {vkey} to check for commentary")
        flags["high" if share >= SOLO_SHARE_HIGH else "medium"].append(msg)

    if blatant:
        examples = "; ".join(f"{vkey}/{yd}: {title}" for vkey, yd, title in blatant[:3])
        flags["medium"].append(
            f"{len(blatant)} credited works have non-research titles (e.g. {examples});"
            f" run detect_editorials.py for the list")

    # 1f. Summary stats
    total_venue_years = sum(len(list(vdef.get("years", {}).keys())) for ak, vdef in v2a.values())
    cached_count = 0
    for vk in v2a:
        vdir = os.path.join(CACHE_DIR, vk)
        if not os.path.isdir(vdir):
            continue
        for yd in os.listdir(vdir):
            if yd.isdigit() and os.path.exists(os.path.join(vdir, yd, "works.jsonl")):
                cached_count += 1
    print(f"  Venue-years cached:   {cached_count}")
    print(f"  Venue-years expected: {total_venue_years}")

    # 1g. Low coverage (any affiliation signal at all: native or raw).
    print(f"\n  Coverage (any affiliation signal): {coverage_pct(global_stats):.1f}% overall")
    low = [(vk, yr, coverage_pct(s)) for (vk, yr), s in vy_stats.items()
           if s["total"] and coverage_pct(s) < COVERAGE_LOW
           and not (args.area and args.area != "all" and v2a.get(vk, (None,))[0] != args.area)]
    flags["high"].extend(by_venue_lines(low, f"affiliation coverage under {COVERAGE_LOW}%"))
    print(f"  Venue-years below {COVERAGE_LOW}% coverage: {len(low)}")

    # 1h. Coverage regression vs. last snapshot (ANY drop is flagged, per
    # explicit decision -- this is the check that would have caught CLEO's
    # 97%->0% collapse from the OpenAlex->Crossref source switch).
    if prev_snapshot:
        prev_vy = prev_snapshot.get("venue_years", {})
        regressions = []
        for (vk, yr), s in sorted(vy_stats.items()):
            key = f"{vk}/{yr}"
            prev = prev_vy.get(key)
            if not prev or prev.get("coverage_pct") is None:
                continue
            cur_cov = coverage_pct(s)
            drop = prev["coverage_pct"] - cur_cov
            if drop > REGRESSION_EPSILON:
                regressions.append((drop, vk, yr, prev["coverage_pct"], cur_cov))
        regressions.sort(reverse=True)
        for drop, vk, yr, prev_cov, cur_cov in regressions:
            msg = f"[{vk}/{yr}] coverage regression: {prev_cov:.1f}% -> {cur_cov:.1f}% ({drop:.1f}pp drop)"
            if drop >= REGRESSION_CRITICAL_DROP:
                flags["critical"].append(msg)
            elif drop >= REGRESSION_HIGH_DROP:
                flags["high"].append(msg)
            else:
                flags["medium"].append(msg)
        if regressions:
            print(f"  Coverage regressions vs. last snapshot: {len(regressions)}")
    else:
        print("  No prior snapshot -- this run establishes the coverage baseline.")

    return flags


# ════════════════════════════════════════════════════════════════════
# Phase 2: Normalization integrity
# ════════════════════════════════════════════════════════════════════

def start_detectors():
    """The map detectors are separate programs, so they run while the rest is checked."""
    detectors = {}
    for name in ("fix_campus_clusters.py", "fix_acronym_collisions.py", "fix_name_mismatches.py"):
        path = os.path.join(REPO_ROOT, "pipeline", name)
        if os.path.exists(path):
            detectors[name] = subprocess.Popen([sys.executable, path], stdout=subprocess.PIPE,
                                               stderr=subprocess.DEVNULL, text=True)
    return detectors


def phase2_normalization(areas, args, vy_stats, global_stats, nested_institutions, prev_snapshot, detectors=None):
    """Check resolution rate, type distribution, cluster misattributions,
    acronyms, ambiguous institution lineage, and purity/resolution regressions."""
    print("\n═══ Phase 2: Normalization Integrity ═══")
    flags = {"critical": [], "high": [], "medium": [], "low": []}

    if not os.path.exists(MAP_CSV):
        flags["critical"].append("affiliation-map.csv not found")
        return flags

    detectors = detectors or start_detectors()

    def finished(name, timeout):
        process = detectors[name]
        try:
            output, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            raise
        return subprocess.CompletedProcess(process.args, process.returncode, output)

    rows = []
    with open(MAP_CSV) as f:
        for r in csv.DictReader(f):
            rows.append(r)

    total = len(rows)
    status_counts = defaultdict(int)
    type_counts = defaultdict(int)
    for r in rows:
        status_counts[r.get("status", "unknown")] += 1
        itype = r.get("institution_type", "")
        if itype:
            type_counts[itype] += 1
        else:
            type_counts["(empty)"] += 1

    resolved = status_counts.get("auto", 0) + status_counts.get("manual", 0) + status_counts.get("joint", 0)
    credited_count = sum(type_counts.get(t, 0) for t in CREDIT_TYPES)
    edu = type_counts.get("education", 0)
    company = type_counts.get("company", 0)

    print(f"  Total distinct affiliations: {total}")
    print(f"  Resolved (auto+manual):      {resolved} ({resolved/total*100:.1f}%)")
    print(f"  Credited types:              {credited_count} ({credited_count/total*100:.1f}%)")
    print(f"  Education:                   {edu} ({edu/total*100:.1f}%)")
    print(f"  Company:                     {company} ({company/total*100:.1f}%)")
    print(f"  Unmatched:                   {status_counts.get('unmatched', 0)} ({status_counts['unmatched']/total*100:.1f}%)")
    print(f"  Review:                      {status_counts.get('review', 0)} ({status_counts.get('review', 0)/total*100:.1f}%)")

    if resolved / total < 0.65:
        flags["high"].append(f"Resolution rate below 65%: {resolved/total*100:.1f}%")
    if credited_count / total < 0.50:
        flags["high"].append(f"Credited rate below 50%: {credited_count/total*100:.1f}%")

    # 2a. Country code consistency check
    inst_countries = defaultdict(set)
    for r in rows:
        iid = r.get("institution_id", "")
        cc = r.get("country_code", "")
        if iid and cc:
            inst_countries[iid].add(cc)

    country_conflicts = 0
    for iid, ccs in inst_countries.items():
        if len(ccs) > 1:
            country_conflicts += 1
            if country_conflicts <= 10:
                sample = next((r for r in rows if r.get("institution_id") == iid), None)
                name = (sample.get("institution_name", "") if sample else "")[:40]
                flags["high"].append(
                    f"[{iid.split('/')[-1]}] {name} has conflicting country codes: {sorted(ccs)}"
                )
    if country_conflicts > 10:
        flags["high"].append(f"... and {country_conflicts - 10} more institutions with conflicting country codes")

    # 2b. Geo-heuristic validation
    known_geo = {
        "US": ["University of California", "Georgia Tech", "MIT", "Stanford",
               "University of Texas", "University of Michigan", "Virginia Tech",
               "Purdue", "Carnegie Mellon", "Caltech", "University of Illinois",
               "University of Washington", "University of Wisconsin",
               "University of Maryland", "University of Minnesota",
               "University of Colorado", "University of Florida",
               "Ohio State", "Pennsylvania State", "Texas A&M",
               "University of Pennsylvania", "Columbia University",
               "Cornell University", "Princeton University",
               "University of Chicago", "Yale University", "Harvard University",
               "Duke University", "Northwestern University",
               "University of California San Diego", "UCSD",
               "University of California, Berkeley", "UCLA",
               "University of California, Los Angeles",
               "University of California, Irvine", "UC Irvine",
               "University of California, Santa Barbara",
               "University of California, Davis", "UC Davis",
               "University of California, Riverside",
               "Michigan State", "Arizona State", "University of Arizona",
               "University of Utah", "University of Colorado",
               "North Carolina State", "University of Pittsburgh",
               "University of Rochester", "Rutgers", "Boston University",
               "Northeastern University", "University of Florida",
               "University of Central Florida", "Florida State",
               "Johns Hopkins", "Rice University", "Vanderbilt",
               "Dartmouth", "Brown University"],
        "CN": ["Tsinghua", "Peking University", "Zhejiang University",
               "Shanghai Jiao Tong", "Fudan", "Nanjing University",
               "Huazhong", "Harbin Institute", "Beihang",
               "Xi'an Jiaotong", "Sun Yat-sen", "Southeast University",
               "Tianjin University", "Beijing Institute of Technology",
               "University of Electronic Science and Technology",
               "South China University", "University of Science and Technology Beijing",
               "Jilin University", "Nankai University", "Xiamen University",
               "Wuhan University", "Tongji University",
               "University of Chinese Academy of Sciences",
               "China Agricultural University"],
        "KR": ["Seoul National", "KAIST", "Korea University", "Yonsei",
               "POSTECH", "Sungkyunkwan", "Hanyang", "Gwangju Institute",
               "Ewha Womans", "Kyungpook", "Pusan National"],
        "SG": ["National University of Singapore", "Nanyang Technological",
               "Singapore University of Technology"],
        "JP": ["University of Tokyo", "Kyoto University", "Tokyo Institute",
               "Osaka University", "Nagoya University", "Tohoku University",
               "Kyushu University", "Hokkaido University", "Waseda",
               "Keio University", "Institute of Science Tokyo"],
        "CH": ["ETH Zurich", "EPFL", "University of Zurich", "École Polytechnique Fédérale"],
        "GB": ["University of Cambridge", "University of Oxford", "Imperial College",
               "University College London", "University of Edinburgh",
               "University of Manchester", "University of Southampton",
               "University of Birmingham", "University of Bristol",
               "University of Glasgow", "University of Sheffield",
               "University of Nottingham", "University of Leeds",
               "King's College London", "Queen Mary"],
        "DE": ["Technical University of Munich", "TU Munich",
               "RWTH Aachen", "Karlsruhe Institute", "KIT,",
               "TU Berlin", "TU Darmstadt", "TU Dresden",
               "University of Stuttgart", "University of Freiburg",
               "University of Bonn", "LMU Munich"],
        "FR": ["Sorbonne", "Université Paris", "CNRS",
               "École Polytechnique", "Grenoble INP",
               "Université Grenoble", "Institut polytechnique",
               "CentraleSupélec", "Télécom Paris"],
        "CA": ["University of Toronto", "University of British Columbia",
               "McGill University", "University of Waterloo",
               "University of Alberta", "University of Montreal",
               "McMaster University", "University of Calgary",
               "University of Ottawa", "Queen's University",
               "Simon Fraser University", "University of Victoria",
               "University of Western Ontario"],
        "TW": ["National Taiwan University", "National Tsing Hua",
               "National Yang Ming Chiao Tung", "National Cheng Kung",
               "National Chiao Tung"],
        "NL": ["Delft University", "TU Delft", "Eindhoven University",
               "University of Amsterdam", "University of Groningen",
               "Utrecht University", "Leiden University",
               "Wageningen University", "Vrije Universiteit Amsterdam"],
        "IL": ["Technion", "Weizmann", "Tel Aviv University",
               "Hebrew University of Jerusalem"],
        "AU": ["University of Melbourne", "University of Sydney",
               "UNSW Sydney", "Australian National University",
               "Monash University", "University of Queensland",
               "University of Adelaide", "University of Western Australia"],
        "SE": ["KTH Royal Institute", "Chalmers", "Lund University",
               "Uppsala University", "Stockholm University"],
        "DK": ["Technical University of Denmark", "DTU",
               "University of Copenhagen", "Aalborg University"],
        "FI": ["Aalto University", "University of Helsinki"],
        "IE": ["Trinity College Dublin", "University College Dublin"],
        "IT": ["Politecnico di Milano", "Politecnico di Torino",
               "Sapienza", "University of Bologna",
               "University of Padua", "University of Milan"],
        "ES": ["Polytechnic University of Catalonia", "UPC",
               "University of Barcelona", "Universidad Politécnica de Madrid"],
        "AT": ["TU Wien", "Johannes Kepler", "University of Vienna"],
        "BE": ["KU Leuven", "Ghent University", "Université Catholique de Louvain"],
        "IN": ["Indian Institute of Technology", "IIT "],
        "HK": ["University of Hong Kong", "Hong Kong University",
               "Hong Kong Polytechnic", "City University of Hong Kong",
               "Hong Kong University of Science"],
    }

    keywords = [(len(k), cc, k, k.lower(), re.compile(r"(?<!\w)" + re.escape(k.lower()) + r"(?!\w)"))
                for cc, names in known_geo.items() for k in names]

    @lru_cache(maxsize=None)
    def best_geo(name):
        # Whole-word match, longest keyword wins: "MIT" must not match RMIT or
        # Mitsubishi, and "École Polytechnique" (FR) must yield to "École
        # Polytechnique Fédérale" (CH). The plain search first skips nearly every pattern.
        name = name.lower()
        return max(((size, cc, k) for size, cc, k, plain, pattern in keywords
                    if plain in name and pattern.search(name)), default=None)

    geo_conflicts = Counter()  # (name, mapped country, expected country) -> map rows
    for r in rows:
        if r["status"] not in ("auto", "manual", "joint"):
            continue
        names = r.get("institution_name", "").split(" | ")
        ccs = r.get("country_code", "").split("|")
        if len(names) != len(ccs):
            continue
        for name, actual_cc in zip(names, ccs):
            if not name or not actual_cc:
                continue
            match = best_geo(name)
            if not match:
                continue
            _, expected_cc, _ = match
            # Mainland campuses of Hong Kong universities (CUHK-Shenzhen,
            # HKUST-Guangzhou) are rightly CN.
            if expected_cc == "HK" and re.search(r"Shenzhen|Guangzhou", name):
                continue
            if actual_cc != expected_cc:
                geo_conflicts[(name, actual_cc, expected_cc)] += 1
    if geo_conflicts:
        examples = "; ".join(f"{name[:45]} is {actual}, name suggests {expected}"
                             for (name, actual, expected), _ in geo_conflicts.most_common(3))
        flags["high"].append(
            f"{sum(geo_conflicts.values())} affiliation-map rows ({len(geo_conflicts)} institution/country pairs)"
            f" disagree with the country suggested by the name (e.g. {examples})")

    # 2c. Compound affiliation detection
    compound_flags = 0
    for r in rows:
        if r["status"] != "manual":
            continue
        raw = r.get("raw_affiliation", "")
        if any(sep in raw for sep in [" and ", " & ", " / "]):
            iid = r.get("institution_id", "")
            if iid:
                ccs = inst_countries.get(iid, set())
                if len(ccs) > 1:
                    compound_flags += 1
                    if compound_flags <= 5:
                        flags["medium"].append(
                            f"Compound affiliation likely: '{raw[:60]}' -> {r['institution_name'][:30]} (cc conflicts: {ccs})"
                        )
    if compound_flags > 0:
        print(f"  Compound affiliations flagged: {compound_flags}")

    # 2d. Acronym check
    inst_db = None
    if os.path.exists(INST_JSON):
        with open(INST_JSON) as f:
            inst_db = json.load(f)["by_id"]

    short_acronym_mismatches = 0
    if inst_db:
        for r in rows:
            if r["status"] not in ("auto", "manual"):
                continue
            mv = r.get("matched_via", "")
            if len(mv) <= 5 and mv.isalpha():
                iid = r.get("institution_id", "")
                inst = inst_db.get(iid)
                if inst:
                    official = [a.lower() for a in inst.get("acronyms", [])]
                    alts = [a.lower() for a in inst.get("alternatives", [])]
                    if mv.lower() not in official and mv.lower() not in alts:
                        short_acronym_mismatches += 1
        if short_acronym_mismatches > 0:
            flags["medium"].append(f"{short_acronym_mismatches} rows where short matched_via is not an official acronym")

    # 2e. Campus cluster check (re-run the fixer and count changes)
    if "fix_campus_clusters.py" in detectors:
        result = finished("fix_campus_clusters.py", timeout=120)
        if result.returncode:
            flags["critical"].append("Campus-cluster detector failed; validation is incomplete")
        fix_match = None
        for line in result.stdout.splitlines():
            if line.startswith("Fixed:"):
                try:
                    fix_match = int(line.split(":")[1].strip())
                except ValueError:
                    pass
        if fix_match and fix_match > 0:
            flags["high"].append(
                f"fix_campus_clusters.py found {fix_match} new misattributions — run and re-aggregate"
            )

    # 2e2. Acronym-collision and full-name-mismatch checks (dry-run the fixers).
    # These catch the two systematic semantic-matcher bug classes found
    # 2026-07-24: (1) ambiguous acronyms ("MIT", "KTH", "CNRS") resolved to an
    # arbitrary owner even when the raw string spells out the right full name;
    # (2) rows assigned to an institution with zero evidence in the raw string
    # while a different institution's full name matches a whole segment.
    for script_name, label in (
        ("fix_acronym_collisions.py", "acronym-collision"),
        ("fix_name_mismatches.py", "full-name-mismatch"),
    ):
        if script_name not in detectors:
            continue
        result = finished(script_name, timeout=600)
        if result.returncode:
            flags["critical"].append(f"{script_name} detector failed; validation is incomplete")
        n_fix = None
        for line in result.stdout.splitlines():
            line = line.strip()
            if line.startswith("to fix:"):
                try:
                    n_fix = int(line.split(":")[1].strip())
                except ValueError:
                    pass
        if n_fix and n_fix > 0:
            flags["high"].append(
                f"{script_name} found {n_fix} {label} misattributions — run with --apply and re-aggregate"
            )

    # 2g. Purity & resolution scorecard (per venue-year), ALWAYS flagged at
    # absolute thresholds, plus regression vs. last snapshot (any drop).
    print(f"\n  Purity (native-clean 'perfect' rate): {purity_pct(global_stats):.1f}% overall")
    v2a = {}
    for ak, area in areas["areas"].items():
        if args.area and args.area != "all" and ak != args.area:
            continue
        for v in area["venues"]:
            v2a[v["key"]] = ak

    low = [(vk, yr, resolution_pct(s)) for (vk, yr), s in vy_stats.items()
           if s["total"] and not is_native_capable(s) and resolution_pct(s) is not None
           and resolution_pct(s) < RESOLUTION_LOW
           and not (args.area and args.area != "all" and v2a.get(vk) != args.area)]
    flags["high"].extend(by_venue_lines(
        low, f"under {RESOLUTION_LOW}% of raw affiliations map to a credited institution"))
    print(f"  Venue-years below {RESOLUTION_LOW}% resolution: {len(low)}")

    if prev_snapshot:
        prev_vy = prev_snapshot.get("venue_years", {})
        regressions = []
        for (vk, yr), s in sorted(vy_stats.items()):
            key = f"{vk}/{yr}"
            prev = prev_vy.get(key)
            if not prev:
                continue
            if is_native_capable(s) and prev.get("purity_pct") is not None:
                cur = purity_pct(s)
                drop = prev["purity_pct"] - cur
                if drop > REGRESSION_EPSILON:
                    regressions.append((drop, "purity", vk, yr, prev["purity_pct"], cur))
            elif not is_native_capable(s) and prev.get("resolution_pct") is not None:
                cur = resolution_pct(s)
                if cur is not None:
                    drop = prev["resolution_pct"] - cur
                    if drop > REGRESSION_EPSILON:
                        regressions.append((drop, "resolution", vk, yr, prev["resolution_pct"], cur))
        regressions.sort(reverse=True)
        for drop, metric, vk, yr, prev_v, cur_v in regressions:
            msg = f"[{vk}/{yr}] {metric} regression: {prev_v:.1f}% -> {cur_v:.1f}% ({drop:.1f}pp drop)"
            if drop >= REGRESSION_CRITICAL_DROP:
                flags["critical"].append(msg)
            elif drop >= REGRESSION_HIGH_DROP:
                flags["high"].append(msg)
            else:
                flags["medium"].append(msg)
        if regressions:
            print(f"  Purity/resolution regressions vs. last snapshot: {len(regressions)}")

    # 2z. Per-AREA affiliation gap.
    # The venue-year coverage scorecard above can look acceptable venue by venue
    # while an entire area is mostly blind, because a bad venue's slots are
    # diluted across many good venue-years. Rankings are computed per area and
    # combined by geometric mean, so a systematically blind area silently
    # distorts every institution's overall score. Roll the same scan up by area.
    v2a = {}
    for ak, area in areas["areas"].items():
        if args.area and args.area != "all" and ak != args.area:
            continue
        for v in area["venues"]:
            v2a[v["key"]] = ak

    area_empty = defaultdict(int)
    area_total = defaultdict(int)
    for (vkey, _yr), s in vy_stats.items():
        ak = v2a.get(vkey)
        if ak is None:
            continue
        area_empty[ak] += s["empty"]
        area_total[ak] += s["total"]

    if area_total:
        print("\n  Per-area affiliation gap (author slots with no institution and no raw string):")
        for ak in sorted(area_total, key=lambda k: -area_empty[k] / max(area_total[k], 1)):
            total = area_total[ak]
            if total == 0:
                continue
            gap = area_empty[ak] / total * 100
            default_on = areas["areas"][ak].get("default_on", False)
            tag = "" if default_on else "  (default_off)"
            print(f"    {ak:14s} {gap:5.1f}%  ({area_empty[ak]:,}/{total:,}){tag}")

            msg = (f"[{ak}] area is {gap:.1f}% missing affiliations "
                   f"({area_empty[ak]:,}/{total:,} author slots)")
            # A default-off area is a known-incomplete area the user has already
            # excluded from ranking, so the same gap is one severity lower —
            # flagged for visibility, not treated as a live ranking defect.
            if gap >= AREA_GAP_CRITICAL:
                flags["critical" if default_on else "high"].append(msg)
            elif gap >= AREA_GAP_HIGH:
                flags["high" if default_on else "medium"].append(msg)
            elif gap >= AREA_GAP_MEDIUM:
                flags["medium"].append(msg)

    return flags


# ════════════════════════════════════════════════════════════════════
# Phase 3: Aggregate integrity
# ════════════════════════════════════════════════════════════════════

def count_author_years(args):
    """Author-area-years in author-info.csv: those with several institutions, and all of them."""
    _, path = args
    first, several = {}, set()
    with open(path, newline="") as f:
        rows = csv.reader(f)
        header = next(rows)
        author, area, year, inst = map(header.index, ("author_id", "area", "year", "institution_id"))
        for r in rows:
            key = (r[author], r[area], r[year])
            if first.setdefault(key, r[inst]) != r[inst]:
                several.add(key)
    return len(several), len(first)


def phase3_aggregate(areas, args, scanned=None):
    """Check zero-count audit, venue contribution, top-N sanity, author consistency."""
    print("\n═══ Phase 3: Aggregate Integrity ═══")
    flags = {"critical": [], "high": [], "medium": [], "low": []}

    inst_csv = os.path.join(SITE_DATA, "inst-area-year.csv")
    author_csv = os.path.join(SITE_DATA, "author-info.csv")

    if not os.path.exists(inst_csv):
        flags["critical"].append("inst-area-year.csv not found — run aggregate.py first")
        return flags

    # Build institution lookup
    inst_names = {}
    if os.path.exists(INST_JSON):
        with open(INST_JSON) as f:
            db = json.load(f)["by_id"]
        for iid, v in db.items():
            inst_names[iid] = v.get("display_name", "")

    # 3a. Venue contribution check
    v2a = {}
    for ak, area in areas["areas"].items():
        if args.area and args.area != "all" and ak != args.area:
            continue
        for v in area["venues"]:
            v2a[v["key"]] = ak

    venue_credited = defaultdict(int)
    area_insts = defaultdict(set)

    with open(inst_csv) as f:
        for r in csv.DictReader(f):
            venue_credited[r["area"]] += float(r.get("adjusted_count", 0))
            area_insts[r["area"]].add(r["institution_id"])

    venue_csv = os.path.join(SITE_DATA, "inst-venue-year.csv")
    credited_by_venue = defaultdict(float)
    if not os.path.exists(venue_csv):
        flags["critical"].append("inst-venue-year.csv not found — cannot validate venue contributions")
    else:
        with open(venue_csv) as f:
            for r in csv.DictReader(f):
                credited_by_venue[r["venue"]] += float(r.get("adjusted_count", 0))
        for vkey, ak in sorted(v2a.items()):
            if credited_by_venue[vkey] <= 0:
                severity = "critical" if areas["areas"][ak].get("default_on") else "high"
                flags[severity].append(f"[{vkey}] venue has zero credited output in area '{ak}'")

    # Area summary
    for ak in sorted(area_insts.keys()):
        area_name = areas["areas"][ak]["name"]
        n_insts = len(area_insts[ak])
        if n_insts == 0:
            flags["critical"].append(f"[{ak}] {area_name} — zero institutions credited")
        print(f"  [{ak}] {area_name:35s}  {n_insts:>5d} institutions")

    # 3a-2. Under-collected areas.
    # Zero institutions is caught above, but the dangerous case is NON-zero and
    # far too small: `ml` shipped with 322 institutions against a ~1,700 median
    # and every existing check passed. Compare each area to the median rather
    # than a fixed floor so the test survives corpus growth.
    counts = {ak: len(v) for ak, v in area_insts.items() if v}
    if len(counts) >= 5:
        ordered = sorted(counts.values())
        median = ordered[len(ordered) // 2]
        for ak in sorted(counts, key=lambda k: counts[k]):
            n_insts = counts[ak]
            frac = n_insts / median if median else 1.0
            if frac >= AREA_INST_HIGH_FRAC:
                continue
            default_on = areas["areas"].get(ak, {}).get("default_on", False)
            msg = (f"[{ak}] only {n_insts} institutions credited vs median {median} "
                   f"({frac * 100:.0f}% of median) — area looks under-collected")
            if frac < AREA_INST_CRITICAL_FRAC:
                flags["critical" if default_on else "high"].append(msg)
            else:
                flags["high" if default_on else "medium"].append(msg)

    # 3b. Zero-count audit (known-strong institutions)
    if os.path.exists(KNOWN_JSON):
        with open(KNOWN_JSON) as f:
            known_strong = json.load(f)
        known_strong = {ak: ids for ak, ids in known_strong.items() if ak in areas["areas"]}
        if not any(known_strong.values()):
            flags["high"].append("[known-strong] no reference institutions configured for this registry; zero-count tripwires remain unassessed")

        area_scores = defaultdict(lambda: defaultdict(float))
        with open(inst_csv) as f:
            for r in csv.DictReader(f):
                area_scores[r["area"]][r["institution_id"]] += float(r["adjusted_count"])

        for ak, strong_ids in known_strong.items():
            if args.area and args.area != "all" and ak != args.area:
                continue
            scores = area_scores.get(ak, {})
            for sid in strong_ids:
                sc = scores.get(sid, 0)
                if sc == 0:
                    name = inst_names.get(sid, sid)
                    flags["critical"].append(
                        f"[{ak}] known-strong {name} has zero count"
                    )

    # 3c. Top-N per area
    print("\n  Top institutions per area:")
    area_scores = defaultdict(lambda: defaultdict(float))
    with open(inst_csv) as f:
        for r in csv.DictReader(f):
            area_scores[r["area"]][r["institution_id"]] += float(r["adjusted_count"])

    for ak in sorted(area_scores.keys()):
        if args.area and args.area != "all" and ak != args.area:
            continue
        area_name = areas["areas"][ak]["name"]
        top = sorted(area_scores[ak].items(), key=lambda x: -x[1])[:5]
        print(f"  [{ak}] {area_name}")
        for iid, sc in top:
            name = inst_names.get(iid, iid.split("/")[-1])
            print(f"         {sc:>8.1f}  {name}")

    # 3d. Author cross-validation
    if not os.path.exists(author_csv):
        print("  [skipped] author cross-validation: author-info.csv is not in Git; "
              "rebuild it with pipeline/aggregate.py")
    else:
        multi_inst_authors, total_keys = scanned or count_author_years((None, author_csv))
        if total_keys > 0 and multi_inst_authors / total_keys > 0.01:
            flags["medium"].append(
                f"{multi_inst_authors}/{total_keys} author-area-year tuples have multiple institutions ({multi_inst_authors/total_keys*100:.1f}%)"
            )

    # 3e. Year-over-year row count consistency per area
    area_years = defaultdict(lambda: defaultdict(int))
    with open(inst_csv) as f:
        for r in csv.DictReader(f):
            area_years[r["area"]][int(r["year"])] += 1

    for ak, year_counts in area_years.items():
        if args.area and args.area != "all" and ak != args.area:
            continue
        years = sorted(year_counts.keys())
        if len(years) < 3:
            continue
        counts = [year_counts[y] for y in years]
        mean = sum(counts) / len(counts)
        if mean == 0:
            continue
        std = (sum((c - mean) ** 2 for c in counts) / len(counts)) ** 0.5
        if std == 0:
            continue
        for y, c in zip(years, counts):
            if abs(c - mean) > 3 * std:
                flags["low"].append(
                    f"[{ak}] outlier year {y}: {c} rows vs mean {mean:.0f}±{std:.0f}"
                )

    # 3f. Ranking regression check
    prev_top50 = load_baseline(".ranking-snapshot.json")
    current_ranking = []
    inst_total = defaultdict(float)
    with open(inst_csv) as f:
        for r in csv.DictReader(f):
            inst_total[r["institution_id"]] += float(r.get("adjusted_count", 0))
    for iid, total in sorted(inst_total.items(), key=lambda x: -x[1]):
        current_ranking.append((iid, total, inst_names.get(iid, iid.split("/")[-1])))
    current_top50 = {iid: (rank, name) for rank, (iid, _, name) in enumerate(current_ranking[:50], 1)}

    if prev_top50:
        big_movers = []
        new_entries = []
        disappeared = []
        for iid, (cur_rank, name) in current_top50.items():
            prev_info = prev_top50.get(iid)
            if prev_info:
                prev_rank = prev_info["rank"]
                delta = prev_rank - cur_rank
                if abs(delta) >= 10:
                    big_movers.append((name, prev_rank, cur_rank, delta))
            else:
                new_entries.append((name, cur_rank))
        for iid, prev_info in prev_top50.items():
            if iid not in current_top50:
                disappeared.append((prev_info["name"], prev_info["rank"]))
        if big_movers:
            flags["medium"].append(f"Ranking regression: {len(big_movers)} institution(s) moved ≥10 positions:")
            for name, prev, cur, delta in big_movers[:10]:
                direction = "↑" if delta > 0 else "↓"
                flags["medium"].append(f"  {direction} {name}: #{prev} → #{cur}")
        if new_entries:
            flags["low"].append(f"New in top 50: {', '.join(n for n, _ in new_entries[:5])}")
        if disappeared:
            flags["low"].append(f"Dropped from top 50: {', '.join(n for n, _ in disappeared[:5])}")

    # Save current snapshot
    snapshot_data = {}
    for iid, (rank, name) in current_top50.items():
        snapshot_data[iid] = {"rank": rank, "name": name}
    # The caller may explicitly accept this only after ALL requested phases pass.
    args._ranking_snapshot = snapshot_data

    return flags


# ════════════════════════════════════════════════════════════════════
# Report & main
# ════════════════════════════════════════════════════════════════════

def write_report(all_flags, args, global_stats=None):
    os.makedirs(REPORTS_DIR, exist_ok=True)
    today = date.today().isoformat()
    path = os.path.join(REPORTS_DIR, f"verify-{args.field}-{today}.md")
    with open(path, "w") as f:
        f.write(f"# Verification Report — {args.field}, {today}\n\n")
        f.write(f"Area: {args.area or 'all'}  |  Phases: {args.phase or 'all'}\n\n")

        if global_stats:
            f.write("## Data Quality Scorecard\n\n")
            f.write(f"- Coverage (any affiliation signal): **{coverage_pct(global_stats):.1f}%**\n")
            f.write(f"- Purity (native-resolved, unambiguous, complete — \"perfect\"): **{purity_pct(global_stats):.1f}%**\n")
            res = resolution_pct(global_stats)
            if res is not None:
                f.write(f"- Resolution (raw-affiliation strings mapped to credited institutions): **{res:.1f}%**\n")
            f.write("\n")

        total_flags = 0
        for phase_name, flags in all_flags.items():
            f.write(f"## {phase_name}\n\n")
            for severity in ["critical", "high", "medium", "low"]:
                items = flags.get(severity, [])
                if not items:
                    continue
                emoji = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🔵"}[severity]
                f.write(f"### {emoji} {severity.upper()} ({len(items)})\n\n")
                for item in items:
                    f.write(f"- {item}\n")
                f.write("\n")
                total_flags += len(items)

        f.write(f"\n**Total flags: {total_flags}**\n")
        if total_flags == 0:
            f.write("\n✅ All checks passed.\n")
    print(f"\nReport written to {path}")
    return path


def main():
    global CACHE_DIR, SITE_DATA, PUBLISHED_DATA, AREAS_JSON, CREDIT_TYPES
    parser = argparse.ArgumentParser(description="Verify pipeline data quality for a field.")
    add_field_argument(parser, default="ece")
    parser.add_argument("--phase", type=int, choices=[1, 2, 3, 4, 5], default=None,
                        help="1=harvest, 2=normalize, 3=aggregate, 4=global audit, 5=author bylines")
    parser.add_argument("--all", action="store_true", help="Run every phase")
    parser.add_argument("--area", type=str, default=None,
                        help="Filter to a single area key (e.g. 'architecture') or 'all'")
    parser.add_argument("--report", action="store_true", help="Write report to data/reports/")
    parser.add_argument("--max-print", type=int, default=25,
                        help="Max critical/high findings printed to stdout per severity (0 for unlimited; default: 25)")
    parser.add_argument("--cache-dir", default=None, help="Raw source tree to audit (default: field-specific cache dir)")
    parser.add_argument("--data-dir", default=None, help="Candidate aggregate directory to audit (default: field-specific site data)")
    parser.add_argument("--areas-json", default=None, help="Path to areas registry (default: field-specific areas.json)")
    parser.add_argument("--update-snapshots", action="store_true",
                        help="Write this run's snapshots as the new baseline (needs --all and every area)")
    parser.add_argument("--accept-high", action="store_true",
                        help="With --update-snapshots: the high findings were reviewed and are known")
    parser.add_argument("--workers", type=int, default=None,
                        help="Number of worker processes (default: all available CPUs)")
    parser.add_argument("--sequential", action="store_true",
                        help="Run single-threaded")
    args = parser.parse_args()

    field_cfg = get_field(args.field) if args.field else get_field("ece")
    CACHE_DIR = os.path.realpath(args.cache_dir or field_cfg.cache_path)
    SITE_DATA = os.path.realpath(args.data_dir or field_cfg.site_data_path)
    PUBLISHED_DATA = os.path.realpath(field_cfg.site_data_path)
    AREAS_JSON = os.path.realpath(args.areas_json or field_cfg.areas_path)
    CREDIT_TYPES = set(field_cfg.default_credit_types)

    if not args.all and not args.phase:
        parser.print_help()
        sys.exit(1)

    # A baseline from part of a field would hide every later regression elsewhere.
    if args.update_snapshots and (not args.all or args.area not in (None, "all")):
        parser.error("--update-snapshots needs --all without --area")

    areas = json.load(open(AREAS_JSON))
    if args.area and args.area != "all" and args.area not in areas["areas"]:
        print(f"Unknown area: {args.area}. Known areas: {list(areas['areas'].keys())}", file=sys.stderr)
        sys.exit(1)

    from cache_store import ensure_current
    try:
        ensure_current(CACHE_DIR)
    except ValueError as error:
        parser.error(str(error))

    all_flags = {}
    import verify_authors
    import verify_global
    workers = worker_count(args)
    # A full run reads the cache once per scan. One pool runs them all, so a
    # large venue in one scan never leaves the other cores idle.
    scanned, rules, detectors = {}, None, None
    author_csv = os.path.realpath(os.path.join(SITE_DATA, "author-info.csv"))
    if args.all:
        rules = load_rules(field_cfg)
        scope = areas if args.area in (None, "all") else {**areas, "areas": {args.area: areas["areas"][args.area]}}
        detectors = start_detectors()
        scanned = run_scans({**({"author_years": (count_author_years, None, (), [author_csv])}
                                if os.path.exists(author_csv) else {}),
                             "quality": quality_plan(areas, args, rules), "harvest": harvest_plan(areas, args, rules),
                             **verify_global.plans(scope, rules, CACHE_DIR),
                             "authors": verify_authors.plan(scope, verify_authors.load_excluded())}, CACHE_DIR, workers)

    # Phases 1 and 2 both need the same per-authorship quality scan
    # (coverage, purity, resolution, nested lineage). Compute it once and
    # share it, rather than re-scanning cache/ per phase.
    need_scan = args.all or args.phase in (1, 2)
    vy_stats = global_stats = nested_institutions = prev_snapshot = None
    if need_scan:
        rules = rules or load_rules(field_cfg)
        print("Scanning the cache for authorship quality (coverage/purity/lineage)...")
        vy_stats, global_stats, nested_institutions = compute_quality_scan(areas, args, rules, scanned.get("quality"))
        prev_snapshot = load_snapshot()

    if args.all or args.phase == 1:
        all_flags["Phase 1: Harvest Integrity"] = phase1_harvest(
            areas, args, rules, vy_stats, global_stats, prev_snapshot, scanned.get("harvest"))
    if args.all or args.phase == 2:
        all_flags["Phase 2: Normalization Integrity"] = phase2_normalization(
            areas, args, vy_stats, global_stats, nested_institutions, prev_snapshot, detectors)
    if args.all or args.phase == 3:
        all_flags["Phase 3: Aggregate Integrity"] = phase3_aggregate(areas, args, scanned.get("author_years", {}).get(author_csv))
    if args.all or args.phase == 4:
        # Corpus-wide findings ranked by the credit they move; see verify_global.py.
        all_flags["Phase 4: Global Audit"] = verify_global.run(
            areas, field_cfg, CACHE_DIR, SITE_DATA, args.area, workers=workers, scanned=scanned)
    if args.all or args.phase == 5:
        # Author lists: missing, truncated, repeated, group-named, garbled; see verify_authors.py.
        all_flags["Phase 5: Author Integrity"] = verify_authors.run(areas, CACHE_DIR, args.area, workers=workers, scanned=scanned.get("authors"))

    # Persist the new snapshot AFTER both phases have diffed against the
    # previous one, so this run's regression checks compare against the
    # prior run, not against themselves.
    accepted = args.update_snapshots and may_accept(all_flags, args.accept_high)
    if args.update_snapshots and not accepted:
        print("\nSnapshots not updated: critical findings, or high ones not passed with --accept-high.")
    if accepted:
        save_snapshot(vy_stats, global_stats)
    if accepted and hasattr(args, "_ranking_snapshot"):
        with open(baseline_path(".ranking-snapshot.json"), "w") as f:
            json.dump(args._ranking_snapshot, f, indent=2)
        print(f"\nBaseline written in {SITE_DATA}")

    # Summary
    print("\n" + "=" * 60)
    total = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    for phase_name, flags in all_flags.items():
        phase_total = sum(len(v) for v in flags.values())
        crit = len(flags.get("critical", []))
        high = len(flags.get("high", []))
        med = len(flags.get("medium", []))
        total["critical"] += crit
        total["high"] += high
        total["medium"] += med
        total["low"] += len(flags.get("low", []))
        print(f"{phase_name}: {crit}c {high}h {med}m  ({phase_total} total)")

    print(f"\nTOTAL: {total['critical']} critical, {total['high']} high, "
          f"{total['medium']} medium, {total['low']} low")

    # The global audit is the short, credit-ranked list; show it before the
    # per-venue-year findings so it is not buried under them.
    ordered = sorted(all_flags.items(), key=lambda kv: not kv[0].startswith(("Phase 4", "Phase 5")))
    limit = None if args.max_print <= 0 else args.max_print
    for key, heading in (("critical", "\n🔴 CRITICAL:"), ("high", "\n🟠 HIGH:")):
        items = [item for _, flags in ordered for item in flags.get(key, [])]
        if not items:
            continue
        print(heading)
        shown = items if limit is None else items[:limit]
        for item in shown:
            print(f"  {item}")
        if limit is not None and len(items) > limit:
            print(f"  ... and {len(items) - limit} more {key} findings (pass --max-print 0 or --report)")

    if args.report:
        write_report(all_flags, args, global_stats)
    return 2 if total["critical"] or total["high"] else 0


if __name__ == "__main__":
    sys.exit(main())

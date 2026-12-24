#!/usr/bin/env python3
"""Build the PhD origins dataset in data/placement/.

Collect from sources, in this order:
  leads             List the faculty in the accepted rosters
  collect-apis      University directory APIs
  collect-profiles  Official profile pages
  collect-links     ORCID records, CVs and personal sites those profiles link to
  search-orcid      Find ORCID records by name and employer
  search-wikidata   Find Wikidata records by ORCID, or by name and employer

Research and review what is left:
  export-queue      People without a doctorate
  import-html       Browser captures of their pages
  import-claims     Researched claims
  export-review     Doctorates without a verdict
  import-review     Verdicts and corrections

Then `build --write` regenerates state.jsonl.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import placement_collect as pc
import placement_leads as pl
import placement_review as pr
import placement_store as ps

# command: (function, default seconds between requests to a host, accepts --workers)
COLLECTORS = {
    'collect-apis': (pc.collect_apis, 0.5, False),
    'collect-profiles': (pc.collect_profiles, 0.5, True),
    'collect-links': (pc.collect_links, 0.5, True),
    'search-orcid': (pc.search_orcid, 0.25, True),
    'search-wikidata': (pc.search_wikidata, 1.0, False),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True, metavar='command')

    def command(name: str, by_school: bool = True) -> argparse.ArgumentParser:
        sub = commands.add_parser(name)
        sub.add_argument('--out-dir', type=Path, default=ps.DEFAULT_OUT_DIR)
        if by_school:
            sub.add_argument('--school', action='append', help='limit to this school key; repeatable')
        return sub

    command('leads', by_school=False)
    for name, (_, delay, parallel) in COLLECTORS.items():
        sub = command(name)
        sub.add_argument('--delay', type=float, default=delay)
        if name != 'collect-apis':
            sub.add_argument('--limit', type=int)
        if parallel:
            sub.add_argument('--workers', type=int, default=4, choices=range(1, 9))
    command('export-queue')
    command('import-html').add_argument('html_dir', type=Path)
    command('import-claims', by_school=False).add_argument('input', type=Path)
    command('export-review').add_argument('--all', action='store_true', help='include reviewed claims')
    review = command('import-review', by_school=False)
    review.add_argument('input', type=Path)
    review.add_argument('--reviewer', help='reviewer for rows that do not name one')
    review.add_argument('--method', help='how the verdict was reached, such as single, agreement or tiebreak')
    command('build', by_school=False).add_argument('--write', action='store_true', help='save state.jsonl')
    return parser


def run(args: argparse.Namespace) -> dict:
    schools = set(args.school) if getattr(args, 'school', None) else None
    if args.command in COLLECTORS:
        options = {k: getattr(args, k) for k in ('delay', 'limit', 'workers') if hasattr(args, k)}
        return COLLECTORS[args.command][0](args.out_dir, schools=schools, **options)
    match args.command:
        case 'leads':
            _, manifest = pl.build_leads(out_dir=args.out_dir)
            return {k: manifest[k] for k in ('schools', 'first_steps', 'with_orcid', 'url_fixes_count')}
        case 'export-queue':
            return pr.export_queue(args.out_dir, schools=schools)
        case 'import-html':
            return pr.import_html(args.html_dir, args.out_dir, schools=schools)
        case 'import-claims':
            return pr.import_claims(args.input, args.out_dir)
        case 'export-review':
            return pr.export_review(args.out_dir, schools=schools, include_reviewed=args.all)
        case 'import-review':
            return pr.import_review(args.input, args.out_dir, reviewer=args.reviewer, method=args.method)
    summary = ps.build_state(args.out_dir, write=args.write)
    summary.pop('reduced')
    return summary


if __name__ == '__main__':
    print(json.dumps(run(build_parser().parse_args()), indent=2, ensure_ascii=False))

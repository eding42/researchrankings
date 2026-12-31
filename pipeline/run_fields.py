#!/usr/bin/env python3
"""Run one pipeline command for every field at the same time.

    python3 pipeline/run_fields.py --logs .tmp/logs pipeline/build_release.py \\
        --field {field} --cache-dir {cache} --out .tmp/release-{field} \\
        --refresh-manifest .tmp/refresh-{field}.json

{field}, {cache} and {data} become each field's id, raw cache and public data
directory. One field's single-process stretches (merging, sorting) then overlap
another's parallel ones, so the cores stay busy. Each field's output goes to
<logs>/<command>-<field>.log. Exits with the highest exit code.
"""
import argparse
import concurrent.futures
import pathlib
import subprocess
import sys
import time

from fields import get_field, list_field_ids

ROOT = pathlib.Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--fields', nargs='+', choices=list_field_ids(), default=list_field_ids())
    parser.add_argument('--logs', type=pathlib.Path, default=ROOT / '.tmp/logs')
    parser.add_argument('command', help='Script to run, relative to the repository')
    parser.add_argument('arguments', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    args.logs.mkdir(parents=True, exist_ok=True)

    def run(field_id):
        field = get_field(field_id)
        values = {'field': field.id, 'cache': field.cache_dir, 'data': field.site_data_dir}
        command = [sys.executable, str(ROOT / args.command)]
        for argument in args.arguments:
            for name, value in values.items():
                argument = argument.replace('{' + name + '}', value)
            command.append(argument)
        started = time.monotonic()
        with open(args.logs / f'{pathlib.Path(args.command).stem}-{field.id}.log', 'w') as log:
            code = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT).returncode
        print(f'{field.id}: exit {code} after {time.monotonic() - started:.0f}s, log {log.name}', flush=True)
        return code

    with concurrent.futures.ThreadPoolExecutor(len(args.fields)) as pool:
        codes = list(pool.map(run, args.fields))
    return max(code if code >= 0 else 1 for code in codes)


if __name__ == '__main__':
    sys.exit(main())

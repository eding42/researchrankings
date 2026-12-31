#!/usr/bin/env python3
"""Run the Python tests on every core, one process per file.

    python3 pipeline/run_tests.py [--workers N]

Runs the same tests as `python3 -m unittest discover -s tests`, prints a file's
output only when it fails, and exits 1 if any did or if no tests were found.
"""
import argparse
import concurrent.futures
import os
import pathlib
import re
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
# These start first, so none is left running alone at the end.
SLOWEST = ('test_package_verify_field', 'test_aggregation_runtime', 'test_faculty_refresh',
           'test_placement_pipeline', 'test_pdf_verify')
# Long files whose tests are independent: each test gets its own process.
SPLIT = ('test_localization',)


LIST_TESTS = """
import sys, unittest
def each(suite):
    for item in suite:
        yield from each(item) if isinstance(item, unittest.TestSuite) else [item.id()]
print(*each(unittest.defaultTestLoader.discover('tests', pattern=sys.argv[1])))
"""


def jobs():
    """(name, file, only this test) for every file, or for every test of a split one."""
    split, whole = [], []
    for path in sorted((ROOT / 'tests').glob('test_*.py')):
        if path.stem in SPLIT:
            listed = subprocess.run([sys.executable, '-c', LIST_TESTS, path.name], cwd=ROOT, check=True,
                                    capture_output=True, text=True).stdout.split()
            split += [(name, path.name, name) for name in listed]
        else:
            whole.append((path.name, path.name, None))
    rank = {f'{name}.py': number for number, name in enumerate(SLOWEST)}
    return split + sorted(whole, key=lambda job: rank.get(job[0], len(rank)))


def run(job):
    name, pattern, only = job
    command = [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', pattern]
    if only:
        command += ['-k', only]
    started = time.monotonic()
    done = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    count = re.search(r'^Ran (\d+) test', done.stdout, re.M)
    tests = int(count[1]) if count else 0
    return name, tests, done.returncode or int(not tests), time.monotonic() - started, done.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--workers', type=int, default=os.cpu_count())
    parser.add_argument('--timings', action='store_true', help='Print how long each file took')
    args = parser.parse_args()
    work = jobs()
    started = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max(1, args.workers)) as pool:
        results = list(pool.map(run, work))
    failed = [result for result in results if result[2]]
    for name, _, _, _, output in failed:
        print(f'===== {name}\n{output}')
    if args.timings:
        for name, tests, _, seconds, _ in sorted(results, key=lambda result: -result[3]):
            print(f'{seconds:6.1f}s {tests:4} {name}')
    print(f'Ran {sum(result[1] for result in results)} tests in '
          f'{time.monotonic() - started:.0f}s: ' + (f'{len(failed)} jobs failed' if failed else 'OK'))
    return 1 if failed or not work else 0


if __name__ == '__main__':
    sys.exit(main())

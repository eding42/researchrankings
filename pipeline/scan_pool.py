"""Run several full-cache scans on one pool of workers.

Each verifier scan reads every venue once. Run one after another, each waits for
its own largest venue while the other workers sit idle. Queued together, largest
venue first, they keep every core busy until the last venue.
"""
import concurrent.futures
import gc
import os

from aggregation_runtime import available_cpus, worker_context


def _set_up(setups):
    for initializer, arguments in setups:
        if initializer:
            initializer(*arguments)


def _initialize(setups):
    # Scans build no reference cycles, so collecting only rescans what they hold.
    gc.disable()
    _set_up(setups)


def _size(cache_dir, venue):
    """Bytes to read; a job that isn't a venue starts first."""
    if not isinstance(venue, str) or os.path.isabs(venue):
        return float("inf")
    total = 0
    try:
        for year in os.scandir(os.path.join(cache_dir, venue)):
            try:
                total += os.stat(os.path.join(year.path, "works.jsonl")).st_size
            except OSError:
                pass
    except OSError:
        pass
    return total


def run_scans(scans, cache_dir, workers=None):
    """Results of each scan by venue.

    `scans` maps a name to (scan, initializer or None, its arguments, venues).
    A scan takes (cache_dir, venue) and returns that venue's result, so neither
    the worker count nor the finishing order can change what comes back. In
    place of venues a scan may name other jobs: numbers or absolute paths.
    """
    setups = [(initializer, arguments) for _, initializer, arguments, _ in scans.values()]
    tasks = [(name, venue) for name, (_, _, _, venues) in scans.items() for venue in sorted(set(venues))]
    workers = min(max(1, workers or available_cpus()), max(1, len(tasks)))
    results = {name: {} for name in scans}
    if workers == 1 or len(tasks) <= 2:
        _set_up(setups)
        for name, venue in tasks:
            results[name][venue] = scans[name][0]((cache_dir, venue))
        return results
    sizes = {venue: _size(cache_dir, venue) for _, venue in tasks}
    tasks.sort(key=lambda task: -sizes[task[1]])
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers, mp_context=worker_context(),
                                                initializer=_initialize, initargs=(setups,)) as pool:
        futures = [(name, venue, pool.submit(scans[name][0], (cache_dir, venue))) for name, venue in tasks]
        for name, venue, future in futures:
            results[name][venue] = future.result()
    return results

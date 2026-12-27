#!/usr/bin/env python3
"""Pure statistics and timeout helpers for Langhuan KB benchmarks."""
from __future__ import annotations

import contextlib
import math
import signal
import time


class BenchmarkTimeout(TimeoutError):
    """Raised when a benchmarked operation exceeds its configured time limit."""


def nearest_rank_percentile(values, percentile):
    """Return the nearest-rank percentile for a 0 < percentile <= 1 value.

    The input order is not preserved and the caller's iterable is not mutated.
    An empty input returns None instead of a misleading zero.
    """
    if not 0 < percentile <= 1:
        raise ValueError("percentile must be in (0, 1]")
    ordered = sorted(values)
    if not ordered:
        return None
    rank = math.ceil(percentile * len(ordered))
    rank = max(1, min(rank, len(ordered)))
    return ordered[rank - 1]


def summarize_samples(samples, latency_key="latency_ms"):
    """Summarize success, failure, timeout, and successful latency samples.

    Percentiles and max are calculated over successful samples only. Timeouts
    and ordinary failures remain visible in the total and rate fields.
    """
    total = len(samples)
    successes = []
    failures = 0
    timeouts = 0
    for sample in samples:
        if sample.get("success") is True:
            successes.append(sample)
        elif sample.get("timeout") is True:
            timeouts += 1
        else:
            failures += 1

    latencies = [sample[latency_key] for sample in successes]
    return {
        "total_samples": total,
        "success_count": len(successes),
        "failure_count": failures,
        "timeout_count": timeouts,
        "success_rate": (len(successes) / total) if total else None,
        "failure_rate": (failures / total) if total else None,
        "timeout_rate": (timeouts / total) if total else None,
        "min_ms": min(latencies) if latencies else None,
        "p50_ms": nearest_rank_percentile(latencies, 0.50),
        "p95_ms": nearest_rank_percentile(latencies, 0.95),
        "max_ms": max(latencies) if latencies else None,
    }


def fetch_statistics(samples, latency_key="latency_ms"):
    """Return the fetch report shape with the documented field names."""
    stats = summarize_samples(samples, latency_key=latency_key)
    return {
        "fetch_sample_count": stats["total_samples"],
        "fetch_success_count": stats["success_count"],
        "fetch_failure_count": stats["failure_count"],
        "fetch_timeout_count": stats["timeout_count"],
        "fetch_success_rate": stats["success_rate"],
        "fetch_failure_rate": stats["failure_rate"],
        "fetch_timeout_rate": stats["timeout_rate"],
        "fetch_min_ms": stats["min_ms"],
        "fetch_p50_ms": stats["p50_ms"],
        "fetch_p95_ms": stats["p95_ms"],
        "fetch_max_ms": stats["max_ms"],
    }


@contextlib.contextmanager
def time_limit(seconds):
    """Interrupt Python work after *seconds* when SIGALRM is available.

    The caller must still check elapsed wall time after the context exits for
    platforms where ITIMER_REAL is unavailable (for example, Windows).
    """
    if seconds is None or seconds <= 0:
        yield
        return
    if not (hasattr(signal, "SIGALRM") and hasattr(signal, "setitimer")):
        yield
        return

    def on_alarm(_signum, _frame):
        raise BenchmarkTimeout()

    previous = signal.signal(signal.SIGALRM, on_alarm)
    signal.setitimer(signal.ITIMER_REAL, float(seconds))
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def elapsed_ms(start_ns, end_ns=None):
    """Convert a perf_counter_ns interval to a full-precision float in ms."""
    if end_ns is None:
        end_ns = time.perf_counter_ns()
    return (end_ns - start_ns) / 1_000_000

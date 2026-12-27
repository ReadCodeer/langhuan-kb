#!/usr/bin/env python3
"""Small synthetic benchmark for exact search and line fetch latency."""
import argparse
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

REPO = Path(__file__).resolve().parents[1]
SERVICE = REPO / "src" / "kb_service"
SYNC = SERVICE / "sync.py"
SEARCH = SERVICE / "kb_search.py"
FETCH = SERVICE / "kb_fetch.py"


def run(cmd, env, timeout=120):
    start = time.perf_counter()
    p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    elapsed = (time.perf_counter() - start) * 1000
    if p.returncode:
        raise RuntimeError(p.stderr[-500:] or p.stdout[-500:])
    return elapsed, p.stdout


def percentile(values, q):
    ordered = sorted(values)
    if not ordered:
        return None
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * q))))
    return round(ordered[index], 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--docs", type=int, default=1000)
    ap.add_argument("--rounds", type=int, default=10)
    ap.add_argument("--timeout", type=float, default=120)
    args = ap.parse_args()
    if args.docs < 1 or args.rounds < 1:
        ap.error("--docs and --rounds must be positive")

    with tempfile.TemporaryDirectory(prefix="langhuan-bench-") as td:
        source = Path(td) / "source"
        root = Path(td) / "kb"
        source.mkdir()
        for i in range(args.docs):
            (source / f"doc_{i:05d}.md").write_text(
                f"---\ndomain: bench\nstability: 高\n---\n\n"
                f"纾困贷 示例文档 {i} 审批流程 计息\n", encoding="utf-8")
        env = {**os.environ, "KB_ROOT": str(root), "KB_SOURCE": str(source),
               "PYTHONPATH": str(SERVICE)}
        init_ms, _ = run([sys.executable, str(SYNC), "--init"], env, timeout=300)
        queries = ["纾困贷", "审批流程", "计息"]
        search_ms = []
        search_timeouts = 0
        for i in range(args.rounds):
            try:
                elapsed, _ = run(
                    [sys.executable, str(SEARCH), "--query", queries[i % len(queries)],
                     "--mode", "exact", "--scope", "main", "--limit", "5", "--json"],
                    env, timeout=args.timeout)
            except subprocess.TimeoutExpired:
                search_timeouts += 1
                continue
            search_ms.append(elapsed)
        fetch_ms = []
        fetch_timeouts = 0
        raw = "raw_text/doc_00000.md.txt"
        for _ in range(args.rounds):
            try:
                elapsed, _ = run(
                    [sys.executable, str(FETCH), "--path", raw, "--line-start", "1",
                     "--line-end", "2", "--json"], env, timeout=args.timeout)
            except subprocess.TimeoutExpired:
                fetch_timeouts += 1
                continue
            fetch_ms.append(elapsed)
        result = {
            "docs": args.docs,
            "rounds": args.rounds,
            "init_ms": round(init_ms, 2),
            "search_exact_ms": {
                "min": round(min(search_ms), 2) if search_ms else None,
                "p50": percentile(search_ms, 0.5),
                "p95": percentile(search_ms, 0.95),
                "max": round(max(search_ms), 2) if search_ms else None,
                "timeouts": search_timeouts,
            },
            "fetch_line_ms": {
                "min": round(min(fetch_ms), 2) if fetch_ms else None,
                "p50": percentile(fetch_ms, 0.5),
                "p95": percentile(fetch_ms, 0.95),
                "max": round(max(fetch_ms), 2) if fetch_ms else None,
                "timeouts": fetch_timeouts,
            },
            "search_exact_samples_ms": [round(x, 2) for x in search_ms],
            "fetch_line_samples_ms": [round(x, 2) for x in fetch_ms],
            "environment": {
                "python": sys.version.split()[0],
                "platform": platform.platform(),
                "kb_exact_backend": os.environ.get("KB_EXACT_BACKEND", "auto"),
            },
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

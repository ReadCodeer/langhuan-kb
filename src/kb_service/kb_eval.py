#!/usr/bin/env python3
"""Repeatable KB retrieval evaluation.

Runs the frozen eval_queries.json against kb_search and reports
hit@1/3/5 and MRR. Read-only.

Usage:
  python3 src/kb_service/kb_eval.py
  python3 src/kb_service/kb_eval.py --mode hybrid --json
  python3 src/kb_service/kb_eval.py --strict
"""
import argparse
import json
import os
import subprocess
import sys

KB = os.path.expanduser(os.environ.get("KB_ROOT") or os.environ.get("HERMES_KB_ROOT") or "~/knowledge")
EVAL = os.path.join(KB, "tests", "eval_queries.json")
SEARCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kb_search.py")


def run_one(item, mode, scope, topk):
    p = subprocess.run(
        [sys.executable, SEARCH, "--query", item["query"],
         "--mode", mode, "--scope", scope, "--limit", str(topk), "--json"],
        capture_output=True, text=True, timeout=120,
    )
    if p.returncode != 0:
        return {"id": item["id"], "query": item["query"], "error": p.stderr[-300:], "rank": None}
    try:
        data = json.loads(p.stdout)
    except json.JSONDecodeError:
        return {"id": item["id"], "query": item["query"], "error": "invalid_json", "rank": None}

    expected = item["expect"]
    rank = None
    hit_name = None
    matched_expected = []
    for i, row in enumerate(data.get("results", []), 1):
        hay = (row.get("filename") or "") + " " + (row.get("path") or "")
        for exp in expected:
            if exp in hay and exp not in matched_expected:
                matched_expected.append(exp)
        if rank is None and any(x in hay for x in expected):
            rank = i
            hit_name = row.get("filename")
    return {
        "id": item["id"],
        "query": item["query"],
        "rank": rank,
        "hit": hit_name,
        "expected": expected,
        "expected_count": len(expected),
        "matched_expected": matched_expected,
        "all_expected": bool(expected) and len(matched_expected) == len(expected),
        "returned": [r.get("filename") for r in data.get("results", [])[:5]],
        "error": None,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["exact", "semantic", "hybrid"], default="hybrid")
    ap.add_argument("--scope", choices=["main", "corpus", "all"], default="main")
    ap.add_argument("--topk", type=int, default=10)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--eval-file", default=EVAL)
    args = ap.parse_args()

    with open(args.eval_file, encoding="utf-8") as f:
        items = json.load(f)

    rows = [run_one(item, args.mode, args.scope, args.topk) for item in items]
    ranks = [r["rank"] for r in rows if r.get("rank")]
    n = len(rows)
    hit1 = sum(1 for r in rows if r.get("rank") == 1)
    hit3 = sum(1 for r in rows if r.get("rank") and r["rank"] <= 3)
    hit5 = sum(1 for r in rows if r.get("rank") and r["rank"] <= 5)
    mrr = round(sum(1.0 / rank for rank in ranks) / n, 4) if n else 0
    multi = [r for r in rows if r.get("expected_count", 0) > 1]
    result = {
        "mode": args.mode,
        "scope": args.scope,
        "queries": n,
        "hit@1": round(hit1 / n, 4) if n else 0,
        "hit@3": round(hit3 / n, 4) if n else 0,
        "hit@5": round(hit5 / n, 4) if n else 0,
        "mrr": mrr,
        "multi_doc_queries": len(multi),
        "multi_doc_all_expected": sum(1 for r in multi if r.get("all_expected")),
        "multi_doc_all_expected_rate": (
            round(sum(1 for r in multi if r.get("all_expected")) / len(multi), 4)
            if multi else None
        ),
        "rows": rows,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"KB EVAL mode={args.mode} scope={args.scope} n={n}")
        print(f"hit@1={result['hit@1']} hit@3={result['hit@3']} hit@5={result['hit@5']} MRR={mrr}")
        for r in rows:
            status = "OK" if r.get("rank") else "MISS"
            print(f"  {status:4s} {r['id']:24s} rank={r.get('rank') or '-':>2} {r['query']}")
    if args.strict and (hit3 < n or any(r.get("error") for r in rows)):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

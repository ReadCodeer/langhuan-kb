#!/usr/bin/env python3
"""Read-only health check for the single-user local KB access contract.

Checks:
  - main/corpus roots and both zvec indexes
  - FTS documents table
  - zvec coverage via `zg status`
  - fixed probe queries through query.py JSON

Usage:
  python3 src/kb_service/kb_access_check.py
  python3 src/kb_service/kb_access_check.py --json
"""
import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys

KB = os.path.expanduser(os.environ.get("KB_ROOT") or os.environ.get("HERMES_KB_ROOT") or "~/knowledge")
CORPUS = os.path.join(KB, "kb_corpus")
QUERY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "query.py")
ZG = os.environ.get("KB_ZG_BINARY", "/opt/homebrew/bin/zg")
FTS = os.path.join(KB, "fts_index.db")
PROBES_FILE = os.path.join(KB, ".kb_access_probes.json")


def load_probes():
    if not os.path.exists(PROBES_FILE):
        return []
    with open(PROBES_FILE, encoding="utf-8") as stream:
        data = json.load(stream)
    items = data.get("probes") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("invalid probes file")
    probes = []
    for item in items:
        if (not isinstance(item, dict) or item.get("scope") not in ("main", "corpus")
                or not isinstance(item.get("query"), str) or not item["query"].strip()
                or not isinstance(item.get("minimum"), int) or item["minimum"] < 1):
            raise ValueError("invalid probe entry")
        probes.append((item["scope"], item["query"], item["minimum"]))
    return probes


def run(cmd, cwd=None, timeout=30):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)


def check_index(root):
    index = os.path.join(root, ".zvec-grep", "index.zvec")
    if not os.path.isdir(index):
        return {"ok": False, "error": "index_missing", "path": index}
    rc, out, err = run([ZG, "status"], cwd=root)
    m = re.search(r"Coverage[^\n]*?([0-9,]+)%\s+([0-9,]+)\s*/\s*([0-9,]+)", out)
    if rc != 0 or not m:
        return {"ok": False, "rc": rc, "error": (err or out)[-300:]}
    pct = int(m.group(1).replace(",", ""))
    have = int(m.group(2).replace(",", ""))
    total = int(m.group(3).replace(",", ""))
    return {"ok": pct == 100 and have == total,
            "coverage_pct": pct, "files": have, "total": total}


def query_json(query, scope):
    rc, out, err = run([sys.executable, QUERY, "--grep", query, "--json",
                        "--scope", scope, "--limit", "5"], timeout=60)
    if rc != 0:
        return {"ok": False, "rc": rc, "error": err[-300:]}
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return {"ok": False, "error": "invalid_json", "raw": out[-300:]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-zvec", action="store_true", help="skip optional zvec checks")
    args = ap.parse_args()
    skip_zvec = (args.no_zvec or os.environ.get("KB_ZVEC_ENABLED", "").lower()
                 in {"0", "false", "off", "no"})
    skip_reason = "--no-zvec" if args.no_zvec else "KB_ZVEC_ENABLED disabled"

    report = {
        "ok": True,
        "roots": {
            "main": {"path": KB, "exists": os.path.isdir(KB)},
            "corpus": {"path": CORPUS, "exists": os.path.isdir(CORPUS)},
        },
        "fts": {"ok": False},
        "zvec": ({"skipped": True, "reason": skip_reason} if skip_zvec else {
            "main": check_index(KB),
            "corpus": check_index(CORPUS),
        }),
        "probes": {},
    }

    if not all(v["exists"] for v in report["roots"].values()):
        report["ok"] = False

    if os.path.exists(FTS):
        try:
            con = sqlite3.connect(FTS)
            n = con.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            manifest_total, manifest_under_root = con.execute(
                "SELECT COUNT(*), COALESCE(SUM(CASE WHEN document_path LIKE ? THEN 1 ELSE 0 END), 0) "
                "FROM kb_source_manifest",
                (os.path.join(KB, "%"),),
            ).fetchone()
            con.close()
            report["fts"] = {
                "ok": n > 0 and manifest_total == manifest_under_root,
                "documents": n,
                "manifest": {
                    "ok": manifest_total == manifest_under_root,
                    "paths_under_root": manifest_under_root,
                    "total": manifest_total,
                },
                "path": FTS,
            }
        except sqlite3.Error as exc:
            report["fts"] = {"ok": False, "error": str(exc), "path": FTS}
    else:
        report["fts"] = {"ok": False, "error": "index_missing", "path": FTS}

    try:
        probes = load_probes()
    except (OSError, ValueError) as exc:
        report["probes_error"] = str(exc)
        report["ok"] = False
        probes = []
    for scope, q, minimum in probes:
        result = query_json(q, scope)
        if "count" not in result:
            report["probes"][f"{scope}:{q}"] = {"ok": False, "error": result.get("error", "no_count")}
            report["ok"] = False
            continue
        ok = result["count"] >= minimum
        report["probes"][f"{scope}:{q}"] = {
            "ok": ok, "count": result["count"], "minimum": minimum,
            "paths": [r.get("path") for r in result.get("results", [])[:2]],
        }
        if not ok:
            report["ok"] = False

    for section in ("fts", "zvec"):
        if section == "zvec":
            if report["zvec"].get("skipped"):
                continue
            if not all(v.get("ok") for v in report[section].values()):
                report["ok"] = False
        elif not report[section].get("ok"):
            report["ok"] = False

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"KB_ACCESS {'OK' if report['ok'] else 'FAIL'}")
        print(f"FTS: {report['fts'].get('documents', '-')} documents")
        if report["zvec"].get("skipped"):
            print("ZVEC: skipped")
        else:
            for name, v in report["zvec"].items():
                print(f"ZVEC {name}: {v.get('files', '-')}/{v.get('total', '-')} {v.get('coverage_pct', '-')}%")
        for name, v in report["probes"].items():
            print(f"PROBE {name}: {'OK' if v.get('ok') else 'FAIL'} count={v.get('count', '-')}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Synthetic, category-separated exact search and fetch benchmark.

The script intentionally keeps its workload synthetic and local. It never
reads a user's knowledge base and never includes temporary paths or document
content in its structured output.
"""
from __future__ import annotations

import argparse
from collections import Counter
import contextlib
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import platform
import random
import re
import sqlite3
import subprocess
import sys
import tempfile
import time

SCRIPT_DIR = Path(__file__).resolve().parent
REPO = SCRIPT_DIR.parent
SERVICE = REPO / "src" / "kb_service"
SYNC = SERVICE / "sync.py"
SEARCH = SERVICE / "kb_search.py"
FETCH = SERVICE / "kb_fetch.py"
BUILD_FTS = SERVICE / "build_fts_index.py"

if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from bench_metrics import (  # noqa: E402
    BenchmarkTimeout,
    elapsed_ms,
    fetch_statistics,
    summarize_samples,
    time_limit,
)


SCHEMA_VERSION = 2
SEARCH_QUERY_LIMIT = 20
FETCH_FIXTURE_COUNT = 7
ALLOWED_SEARCH_BACKENDS = {"trigram", "grep", "fts", "filename", "unknown"}
QUERY_TERM_LINE = (
    "纾困贷 减免息 展期方案 计息 还款 额度 审批 流程 纾困 贷款 "
    "展期 方案 A+B C++ T+1 API Gateway REST API"
)

QUERY_CATEGORIES = {
    "trigram_eligible": [
        {"query_id": "trigram_eligible_01", "query": "纾困贷"},
        {"query_id": "trigram_eligible_02", "query": "减免息"},
        {"query_id": "trigram_eligible_03", "query": "展期方案"},
    ],
    "short_fallback": [
        {"query_id": "short_fallback_01", "query": "计息"},
        {"query_id": "short_fallback_02", "query": "还款"},
        {"query_id": "short_fallback_03", "query": "额度"},
    ],
    "chinese_multiword": [
        {"query_id": "chinese_multiword_01", "query": "审批 流程"},
        {"query_id": "chinese_multiword_02", "query": "纾困 贷款"},
        {"query_id": "chinese_multiword_03", "query": "展期 方案"},
    ],
    "special_chars": [
        {"query_id": "special_chars_01", "query": "A+B"},
        {"query_id": "special_chars_02", "query": "C++"},
        {"query_id": "special_chars_03", "query": "T+1"},
    ],
    "case_boundary": [
        {"query_id": "case_boundary_01", "query": "API Gateway"},
        {"query_id": "case_boundary_02", "query": "REST API"},
        {"query_id": "case_boundary_03", "query": "api gateway"},
    ],
}


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _safe_error_code(*texts):
    """Extract a stable error tag without propagating filesystem paths."""
    for text in texts:
        if not text:
            continue
        for line in reversed(str(text).splitlines()):
            candidate = line.strip().split(":", 1)[0].strip()
            if re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", candidate):
                return candidate
    return "command_failed"


def _exception_code(exc):
    name = type(exc).__name__
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", name):
        return name
    return "benchmark_error"


def _benchmark_env(root, source):
    env = os.environ.copy()
    for key in ("HERMES_KB_ROOT", "HERMES_KB_SOURCE"):
        env.pop(key, None)
    env["KB_ROOT"] = str(root)
    env["KB_SOURCE"] = str(source)
    env["PYTHONPATH"] = str(SERVICE)
    env.setdefault("KB_EXACT_BACKEND", "auto")
    return env


def _run_checked(cmd, env, timeout, error_code):
    start = time.perf_counter_ns()
    try:
        completed = subprocess.run(
            cmd, env=env, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(error_code + "_TIMEOUT") from exc
    elapsed_ns = time.perf_counter_ns() - start
    if completed.returncode != 0:
        raise RuntimeError(_safe_error_code(completed.stderr, completed.stdout, error_code))
    return elapsed_ns, completed.stdout


def _cpu_model():
    try:
        if platform.system() == "Darwin":
            completed = subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True, text=True, timeout=3, check=False,
            )
            value = completed.stdout.strip()
            return value or "unavailable"
        if platform.system() == "Linux":
            with open("/proc/cpuinfo", "r", encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    if line.lower().startswith("model name"):
                        return line.split(":", 1)[1].strip() or "unavailable"
    except Exception:
        pass
    return "unavailable"


def _physical_memory_bytes():
    try:
        return int(os.sysconf("SC_PAGE_SIZE")) * int(os.sysconf("SC_PHYS_PAGES"))
    except Exception:
        return "unavailable"


def _git_commit():
    try:
        completed = subprocess.run(
            ["git", "-C", str(REPO), "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        value = completed.stdout.strip()
        return value if completed.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", value) else "unavailable"
    except Exception:
        return "unavailable"


def _collect_environment(args, total_source_bytes, generation, fts_backend,
                         trigram_status, query_backend_policy, tested_at):
    macos_version = "unavailable"
    if platform.system() == "Darwin":
        macos_version = platform.mac_ver()[0] or "unavailable"
    return {
        "python_version": sys.version.split()[0],
        "macos_version": macos_version,
        "os_platform": platform.platform() or "unavailable",
        "cpu_arch": platform.machine() or "unavailable",
        "cpu_model": _cpu_model(),
        "physical_memory_bytes": _physical_memory_bytes(),
        "document_count": args.docs,
        "document_total_size_bytes": total_source_bytes,
        "index_generation": generation or "unavailable",
        "fts_backend": fts_backend,
        "trigram_status": trigram_status,
        "zvec_status": "not_used",
        "query_backend_policy": query_backend_policy,
        "random_seed": args.seed,
        "tested_at": tested_at,
        "git_commit": _git_commit(),
    }


def _pdf_bytes(page_texts):
    """Build a tiny, valid text PDF without a third-party writer."""
    objects = []

    def add(body):
        objects.append(body)
        return len(objects)

    catalog_num = add(b"")
    pages_num = add(b"")
    font_num = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_nums = []
    for text in page_texts:
        escaped = (
            text.encode("ascii", errors="replace")
            .replace(b"\\", b"\\\\")
            .replace(b"(", b"\\(")
            .replace(b")", b"\\)")
        )
        stream = b"BT /F1 12 Tf 72 720 Td (" + escaped + b") Tj ET"
        content_num = add(
            b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n"
            + stream + b"\nendstream"
        )
        page_num = add(
            b"<< /Type /Page /Parent " + str(pages_num).encode("ascii")
            + b" 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 "
            + str(font_num).encode("ascii") + b" 0 R >> >> /Contents "
            + str(content_num).encode("ascii") + b" 0 R >>"
        )
        page_nums.append(page_num)

    objects[catalog_num - 1] = (
        b"<< /Type /Catalog /Pages " + str(pages_num).encode("ascii") + b" 0 R >>"
    )
    kids = b" ".join(str(num).encode("ascii") + b" 0 R" for num in page_nums)
    objects[pages_num - 1] = (
        b"<< /Type /Pages /Kids [" + kids + b"] /Count "
        + str(len(page_nums)).encode("ascii") + b" >>"
    )

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for number, body in enumerate(objects, 1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
    xref_offset = len(output)
    output += f"xref\n0 {len(objects) + 1}\n".encode("ascii")
    output += b"0000000000 65535 f \n"
    for offset in offsets[1:]:
        output += f"{offset:010d} 00000 n \n".encode("ascii")
    output += (
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_num} 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    ).encode("ascii")
    return bytes(output)


def _size_bucket(size_bytes):
    if size_bytes < 4096:
        return "small"
    if size_bytes < 65536:
        return "medium"
    return "large"


def _raw_path_for(source_rel):
    path = Path(source_rel)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        prefix = "raw_pdf"
    elif suffix == ".docx":
        prefix = "raw_word"
    else:
        prefix = "raw_text"
    flattened = source_rel.replace("/", "_").replace(" ", "_")
    return f"{prefix}/{flattened}.txt"


def _write_text_fixture(source, spec):
    path = source / spec["source_rel"]
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    if spec["file_type"] == "markdown":
        lines.extend(["---", "domain: benchmark", "stability: 高", "---", ""])
    if spec.get("include_terms"):
        lines.append(QUERY_TERM_LINE)
    line_count = spec["line_count"]
    padding = spec.get("padding", "benchmark-record-padding")
    for index in range(1, line_count + 1):
        lines.append(f"{spec['document_id']} line {index:04d} {padding} {index:04d}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _generate_corpus(source, docs_count):
    """Create exactly docs_count synthetic documents, including fetch fixtures."""
    if docs_count < FETCH_FIXTURE_COUNT:
        raise ValueError(f"docs must be at least {FETCH_FIXTURE_COUNT}")

    specifications = [
        {
            "source_rel": "fetch/small/note.md",
            "document_id": "md_small_note",
            "file_type": "markdown",
            "directory_group": "small_md",
            "line_count": 22,
            "padding": "small-markdown-padding",
            "include_terms": True,
        },
        {
            "source_rel": "fetch/medium/guide.md",
            "document_id": "md_medium_guide",
            "file_type": "markdown",
            "directory_group": "medium_md",
            "line_count": 220,
            "padding": "medium-markdown-padding-" * 2,
        },
        {
            "source_rel": "fetch/nested/deep/large.md",
            "document_id": "md_large_manual",
            "file_type": "markdown",
            "directory_group": "deep_md",
            "line_count": 900,
            "padding": "large-markdown-padding-" * 4,
        },
        {
            "source_rel": "fetch/plain/small.txt",
            "document_id": "txt_small_note",
            "file_type": "txt",
            "directory_group": "small_txt",
            "line_count": 18,
            "padding": "small-text-padding",
        },
        {
            "source_rel": "fetch/plain/medium.txt",
            "document_id": "txt_medium_note",
            "file_type": "txt",
            "directory_group": "medium_txt",
            "line_count": 190,
            "padding": "medium-text-padding-" * 2,
        },
        {
            "source_rel": "fetch/plain/nested/large.txt",
            "document_id": "txt_large_note",
            "file_type": "txt",
            "directory_group": "deep_txt",
            "line_count": 780,
            "padding": "large-text-padding-" * 4,
        },
    ]

    fixtures = []
    for spec in specifications:
        path = _write_text_fixture(source, spec)
        size_bytes = path.stat().st_size
        raw_path = _raw_path_for(spec["source_rel"])
        fixture = {
            "source_rel": spec["source_rel"],
            "document_id": spec["document_id"],
            "file_type": spec["file_type"],
            "extension": path.suffix.lower(),
            "directory_group": spec["directory_group"],
            "size_bucket": _size_bucket(size_bytes),
            "size_bytes": size_bytes,
            "total_lines": path.read_text(encoding="utf-8").count("\n"),
            "raw_path": raw_path,
        }
        fixtures.append(fixture)

    pdf_rel = "fetch/pdf/evidence.pdf"
    pdf_path = source / pdf_rel
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    pdf_bytes = _pdf_bytes([
        "Page one evidence alpha synthetic acceptance fixture",
        "Page two evidence omega synthetic acceptance fixture",
    ])
    pdf_path.write_bytes(pdf_bytes)
    fixtures.append({
        "source_rel": pdf_rel,
        "document_id": "pdf_evidence_two_pages",
        "file_type": "pdf",
        "extension": ".pdf",
        "directory_group": "pdf_fixture",
        "size_bucket": _size_bucket(len(pdf_bytes)),
        "size_bytes": len(pdf_bytes),
        "total_lines": None,
        "raw_path": _raw_path_for(pdf_rel),
    })

    remaining = docs_count - FETCH_FIXTURE_COUNT
    bulk_dir = source / "bulk"
    if remaining:
        bulk_dir.mkdir(parents=True, exist_ok=True)
    for index in range(remaining):
        path = bulk_dir / f"record_{index:05d}.md"
        body = ["---", "domain: benchmark", "stability: 高", "---", ""]
        if index < 3:
            body.append(QUERY_TERM_LINE)
        body.append(f"bulk benchmark record {index:05d}")
        path.write_text("\n".join(body) + "\n", encoding="utf-8")

    files = [path for path in source.rglob("*") if path.is_file()]
    if len(files) != docs_count:
        raise RuntimeError("SYNTHETIC_DOCUMENT_COUNT_MISMATCH")
    total_source_bytes = sum(path.stat().st_size for path in files)
    return fixtures, total_source_bytes


def _build_fetch_jobs(fixtures, docs_count, generation):
    jobs = []
    for fixture in fixtures:
        if fixture["file_type"] == "pdf":
            for page in (1, 2):
                jobs.append({
                    **{key: fixture[key] for key in (
                        "document_id", "file_type", "extension", "directory_group",
                        "size_bucket", "size_bytes", "raw_path",
                    )},
                    "locator_id": f"{fixture['document_id']}_page_{page}",
                    "locator_kind": "page",
                    "read_range": f"page_{page}",
                    "range_lines": None,
                    "args": [
                        "--path", fixture["raw_path"], "--scope", "main",
                        "--page", str(page), "--json",
                    ],
                    "docs_count": docs_count,
                    "index_generation": generation,
                })
            continue

        total = fixture["total_lines"]
        ranges = [
            ("head", 1, 1),
            ("middle", max(1, total // 2 - 4), min(total, max(1, total // 2 - 4) + 9)),
            ("tail", max(1, total - 4), total),
        ]
        for read_range, start, end in ranges:
            jobs.append({
                **{key: fixture[key] for key in (
                    "document_id", "file_type", "extension", "directory_group",
                    "size_bucket", "size_bytes", "raw_path",
                )},
                "locator_id": f"{fixture['document_id']}_{read_range}",
                "locator_kind": "line_range",
                "read_range": read_range,
                "range_lines": end - start + 1,
                "args": [
                    "--path", fixture["raw_path"], "--scope", "main",
                    "--line-start", str(start), "--line-end", str(end), "--json",
                ],
                "docs_count": docs_count,
                "index_generation": generation,
            })
    return jobs


def _public_fetch_fields(job):
    return {
        "document_id": job["document_id"],
        "file_type": job["file_type"],
        "extension": job["extension"],
        "directory_group": job["directory_group"],
        "size_bucket": job["size_bucket"],
        "size_bytes": job["size_bytes"],
        "locator_id": job["locator_id"],
        "locator_kind": job["locator_kind"],
        "read_range": job["read_range"],
        "range_lines": job["range_lines"],
        "docs_count": job["docs_count"],
        "index_generation": job["index_generation"],
    }


def _read_index_summary(root, expected_docs):
    db_path = root / "fts_index.db"
    with contextlib.closing(sqlite3.connect(db_path)) as db:
        doc_count = db.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        indexed_bytes = db.execute(
            "SELECT COALESCE(SUM(file_size), 0) FROM kb_source_manifest WHERE active=1"
        ).fetchone()[0]
        tables = {
            row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
            ).fetchall()
        }
        meta_row = db.execute(
            "SELECT value FROM kb_meta WHERE key='generation_id'"
        ).fetchone()
    if doc_count != expected_docs:
        raise RuntimeError("INDEX_DOCUMENT_COUNT_MISMATCH")
    fts_backend = "fts5" if "documents_fts" in tables else "unavailable"
    if "documents_trigram" not in tables:
        trigram_status = "unavailable"
    else:
        with contextlib.closing(sqlite3.connect(db_path)) as db:
            trigram_count = db.execute("SELECT COUNT(*) FROM documents_trigram").fetchone()[0]
        trigram_status = "available" if trigram_count == expected_docs else "incomplete"
    generation = meta_row[0] if meta_row and meta_row[0] else "unavailable"
    return generation, fts_backend, trigram_status, int(indexed_bytes)


def _shuffled_query_cycles(categories, rng):
    cycles = {}
    for category, specs in categories.items():
        order = list(specs)
        rng.shuffle(order)
        cycles[category] = {"order": order, "index": 0}
    return cycles


def _next_query(cycles, category):
    cycle = cycles[category]
    spec = cycle["order"][cycle["index"] % len(cycle["order"])]
    cycle["index"] += 1
    return spec


def _fallback_used(backend, backend_policy):
    if backend == "unknown":
        return None
    return backend == "grep" and backend_policy != "grep"


def _run_search_once(query_module, query_text, query_limit, timeout_s,
                     docs_count, generation, backend_policy, phase_start_ns=None):
    started_at = _utc_now()
    start_ns = time.perf_counter_ns()
    timeout_hit = False
    error = None
    backend = "unknown"
    try:
        with time_limit(timeout_s):
            _rows, mode = query_module._search(
                query_text, limit=query_limit, source=None, scope="main",
                force_grep=True,
            )
        backend = mode if mode in ALLOWED_SEARCH_BACKENDS else "unknown"
    except BenchmarkTimeout:
        timeout_hit = True
        error = "timeout"
    except BaseException as exc:  # SystemExit from a child helper is a sample failure.
        if isinstance(exc, KeyboardInterrupt):
            raise
        error = _exception_code(exc)
    end_ns = time.perf_counter_ns()
    latency_ns = end_ns - start_ns
    if timeout_s and latency_ns > int(timeout_s * 1_000_000_000):
        timeout_hit = True
        error = "timeout"
        backend = "unknown"
    success = (not timeout_hit) and error is None and backend != "unknown"
    result = {
        "started_at": started_at,
        "latency_ns": latency_ns,
        "latency_ms": latency_ns / 1_000_000,
        "success": success,
        "timeout": timeout_hit,
        "error": error,
        "actual_backend": backend if success else "unknown",
        "fallback_used": _fallback_used(backend, backend_policy) if success else None,
        "requested_backend_policy": backend_policy,
        "index_generation": generation,
        "docs_count": docs_count,
    }
    if phase_start_ns is not None:
        result["relative_start_ms"] = (start_ns - phase_start_ns) / 1_000_000
    return result


def _warm_search_worker(config):
    sys.path.insert(0, str(SERVICE))
    import query  # noqa: PLC0415

    categories = config["categories"]
    target = int(config["target_valid_samples"])
    max_attempts = int(config["max_attempts"])
    timeout_s = float(config["timeout_s"])
    seed = int(config["seed"])
    query_limit = int(config.get("query_limit", SEARCH_QUERY_LIMIT))
    docs_count = int(config["docs_count"])
    generation = config["index_generation"]
    backend_policy = config["backend_policy"]

    warmup_rng = random.Random(seed ^ 0x5EED)
    all_specs = [spec for specs in categories.values() for spec in specs]
    warmup_rng.shuffle(all_specs)
    for spec in all_specs:
        _run_search_once(
            query, spec["query"], query_limit, timeout_s, docs_count,
            generation, backend_policy,
        )

    rng = random.Random(seed ^ 0x5741524D)
    cycles = _shuffled_query_cycles(categories, rng)
    attempts = {category: 0 for category in categories}
    successes = {category: 0 for category in categories}
    samples = []
    sequence = 0
    phase_start_ns = time.perf_counter_ns()
    while True:
        eligible = [
            category for category in categories
            if successes[category] < target and attempts[category] < max_attempts
        ]
        if not eligible:
            break
        rng.shuffle(eligible)
        for category in eligible:
            if successes[category] >= target or attempts[category] >= max_attempts:
                continue
            spec = _next_query(cycles, category)
            attempts[category] += 1
            sequence += 1
            sample = _run_search_once(
                query, spec["query"], query_limit, timeout_s, docs_count,
                generation, backend_policy, phase_start_ns=phase_start_ns,
            )
            sample.update({
                "sample_id": f"warm-{sequence:04d}",
                "sequence": sequence,
                "attempt_index": attempts[category],
                "phase": "search_warm",
                "query_id": spec["query_id"],
                "query_category": category,
                "query": spec["query"],
            })
            samples.append(sample)
            if sample["success"]:
                successes[category] += 1
    print(json.dumps({
        "samples": samples,
        "warmup_queries": len(all_specs),
    }, ensure_ascii=False))
    return 0


def _cold_search_once(env, spec, category, args, generation, backend_policy,
                      phase_start_ns, sequence, attempt_index):
    started_at = _utc_now()
    start_ns = time.perf_counter_ns()
    command = [
        sys.executable, str(SEARCH), "--query", spec["query"],
        "--mode", "exact", "--scope", "main", "--limit", "5",
        "--json", "--diagnostics",
    ]
    timeout_hit = False
    error = None
    backend = "unknown"
    try:
        completed = subprocess.run(
            command, env=env, capture_output=True, text=True,
            timeout=args.timeout, check=False,
        )
        if completed.returncode != 0:
            error = _safe_error_code(completed.stderr, completed.stdout, "search_failed")
        else:
            try:
                payload = json.loads(completed.stdout)
            except json.JSONDecodeError:
                error = "invalid_json"
            else:
                if payload.get("errors"):
                    error = "search_error"
                else:
                    backend = (
                        (payload.get("diagnostics") or {}).get("exact_backend")
                        or "unknown"
                    )
                    if backend not in ALLOWED_SEARCH_BACKENDS:
                        backend = "unknown"
    except subprocess.TimeoutExpired:
        timeout_hit = True
        error = "timeout"
    except BaseException as exc:
        if isinstance(exc, KeyboardInterrupt):
            raise
        error = _exception_code(exc)
    end_ns = time.perf_counter_ns()
    latency_ns = end_ns - start_ns
    if timeout_hit or (args.timeout and latency_ns > int(args.timeout * 1_000_000_000)):
        timeout_hit = True
        error = "timeout"
        backend = "unknown"
    success = (not timeout_hit) and error is None and backend != "unknown"
    return {
        "sample_id": f"cold-{sequence:04d}",
        "sequence": sequence,
        "attempt_index": attempt_index,
        "phase": "search_cold_start",
        "query_id": spec["query_id"],
        "query_category": category,
        "query": spec["query"],
        "started_at": started_at,
        "relative_start_ms": (start_ns - phase_start_ns) / 1_000_000,
        "latency_ns": latency_ns,
        "latency_ms": latency_ns / 1_000_000,
        "success": success,
        "timeout": timeout_hit,
        "error": error,
        "actual_backend": backend if success else "unknown",
        "fallback_used": _fallback_used(backend, backend_policy) if success else None,
        "requested_backend_policy": backend_policy,
        "index_generation": generation,
        "docs_count": args.docs,
    }


def _run_cold_search(env, args, generation, backend_policy):
    target = args.cold_rounds
    if target <= 0:
        return []
    max_attempts = args.cold_max_attempts
    rng = random.Random(args.seed ^ 0xC01D)
    cycles = _shuffled_query_cycles(QUERY_CATEGORIES, rng)
    attempts = {category: 0 for category in QUERY_CATEGORIES}
    successes = {category: 0 for category in QUERY_CATEGORIES}
    samples = []
    sequence = 0
    phase_start_ns = time.perf_counter_ns()
    while True:
        eligible = [
            category for category in QUERY_CATEGORIES
            if successes[category] < target and attempts[category] < max_attempts
        ]
        if not eligible:
            break
        rng.shuffle(eligible)
        for category in eligible:
            if successes[category] >= target or attempts[category] >= max_attempts:
                continue
            spec = _next_query(cycles, category)
            attempts[category] += 1
            sequence += 1
            sample = _cold_search_once(
                env, spec, category, args, generation, backend_policy,
                phase_start_ns, sequence, attempts[category],
            )
            samples.append(sample)
            if sample["success"]:
                successes[category] += 1
    return samples


def _fetch_payload_verified(payload):
    return (
        isinstance(payload, dict)
        and payload.get("locator_verified") is True
        and payload.get("path_verified") is True
        and payload.get("content_verified") is True
        and payload.get("source_verified") is True
    )


def _run_in_process_fetch(fetch_module, job, timeout_s, phase_start_ns=None):
    stdout = io.StringIO()
    stderr = io.StringIO()
    old_argv = sys.argv
    started_at = _utc_now()
    start_ns = time.perf_counter_ns()
    timeout_hit = False
    error = None
    try:
        sys.argv = ["kb_fetch.py", *job["args"]]
        with time_limit(timeout_s):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                fetch_module.main()
    except BenchmarkTimeout:
        timeout_hit = True
        error = "timeout"
    except SystemExit as exc:
        if exc.code not in (0, None):
            error = _safe_error_code(str(exc.code), "fetch_failed")
    except BaseException as exc:
        if isinstance(exc, KeyboardInterrupt):
            raise
        error = _exception_code(exc)
    finally:
        sys.argv = old_argv
    end_ns = time.perf_counter_ns()
    latency_ns = end_ns - start_ns
    if timeout_hit or (timeout_s and latency_ns > int(timeout_s * 1_000_000_000)):
        timeout_hit = True
        error = "timeout"
    if error is None and not timeout_hit:
        try:
            payload = json.loads(stdout.getvalue())
        except json.JSONDecodeError:
            error = "invalid_json"
        else:
            if not _fetch_payload_verified(payload):
                error = "verification_failed"
    success = (not timeout_hit) and error is None
    result = {
        "started_at": started_at,
        "latency_ns": latency_ns,
        "latency_ms": latency_ns / 1_000_000,
        "success": success,
        "timeout": timeout_hit,
        "error": error,
    }
    if phase_start_ns is not None:
        result["relative_start_ms"] = (start_ns - phase_start_ns) / 1_000_000
    return result


def _warm_fetch_worker(config):
    sys.path.insert(0, str(SERVICE))
    import kb_fetch  # noqa: PLC0415

    timeout_s = float(config["timeout_s"])
    for warmup_job in config.get("warmup_jobs", []):
        _run_in_process_fetch(kb_fetch, warmup_job, timeout_s)

    samples = []
    phase_start_ns = time.perf_counter_ns()
    for sequence, job in enumerate(config["jobs"], 1):
        result = _run_in_process_fetch(
            kb_fetch, job, timeout_s, phase_start_ns=phase_start_ns
        )
        sample = {
            "sample_id": f"fetch-warm-{sequence:04d}",
            "sequence": sequence,
            "phase": "fetch_warm",
            "cache_state": "warm_fetch",
            **_public_fetch_fields(job),
            **result,
        }
        samples.append(sample)
    print(json.dumps({"samples": samples}, ensure_ascii=False))
    return 0


def _invoke_worker(worker_name, config, env, overall_timeout):
    command = [sys.executable, str(Path(__file__).resolve()), worker_name]
    try:
        completed = subprocess.run(
            command, env=env, input=json.dumps(config, ensure_ascii=False),
            capture_output=True, text=True, timeout=overall_timeout, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("BENCHMARK_WORKER_TIMEOUT") from exc
    if completed.returncode != 0:
        raise RuntimeError(_safe_error_code(completed.stderr, completed.stdout, "benchmark_worker_failed"))
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("BENCHMARK_WORKER_INVALID_JSON") from exc


def _fresh_fetch_once(env, job, args, phase_start_ns, sequence):
    started_at = _utc_now()
    start_ns = time.perf_counter_ns()
    timeout_hit = False
    error = None
    try:
        completed = subprocess.run(
            [sys.executable, str(FETCH), *job["args"]],
            env=env, capture_output=True, text=True, timeout=args.timeout,
            check=False,
        )
        if completed.returncode != 0:
            error = _safe_error_code(completed.stderr, completed.stdout, "fetch_failed")
        else:
            try:
                payload = json.loads(completed.stdout)
            except json.JSONDecodeError:
                error = "invalid_json"
            else:
                if not _fetch_payload_verified(payload):
                    error = "verification_failed"
    except subprocess.TimeoutExpired:
        timeout_hit = True
        error = "timeout"
    except BaseException as exc:
        if isinstance(exc, KeyboardInterrupt):
            raise
        error = _exception_code(exc)
    end_ns = time.perf_counter_ns()
    latency_ns = end_ns - start_ns
    if timeout_hit or (args.timeout and latency_ns > int(args.timeout * 1_000_000_000)):
        timeout_hit = True
        error = "timeout"
    success = (not timeout_hit) and error is None
    return {
        "sample_id": f"fetch-fresh-{sequence:04d}",
        "sequence": sequence,
        "phase": "fetch_fresh_process",
        "cache_state": "fresh_process_fetch",
        "document_id": job["document_id"],
        "file_type": job["file_type"],
        "extension": job["extension"],
        "directory_group": job["directory_group"],
        "size_bucket": job["size_bucket"],
        "size_bytes": job["size_bytes"],
        "locator_id": job["locator_id"],
        "locator_kind": job["locator_kind"],
        "read_range": job["read_range"],
        "range_lines": job["range_lines"],
        "docs_count": job["docs_count"],
        "index_generation": job["index_generation"],
        "started_at": started_at,
        "relative_start_ms": (start_ns - phase_start_ns) / 1_000_000,
        "latency_ns": latency_ns,
        "latency_ms": latency_ns / 1_000_000,
        "success": success,
        "timeout": timeout_hit,
        "error": error,
    }


def _run_fresh_fetch(env, fetch_jobs, args):
    if args.fetch_rounds <= 0:
        return []
    expanded = [job for _ in range(args.fetch_rounds) for job in fetch_jobs]
    rng = random.Random(args.seed ^ 0xF7E5)
    rng.shuffle(expanded)
    samples = []
    phase_start_ns = time.perf_counter_ns()
    for sequence, job in enumerate(expanded, 1):
        samples.append(_fresh_fetch_once(env, job, args, phase_start_ns, sequence))
    return samples


def _run_warm_fetch(env, fetch_jobs, args):
    if args.fetch_rounds <= 0:
        return []
    expanded = [job for _ in range(args.fetch_rounds) for job in fetch_jobs]
    rng = random.Random(args.seed ^ 0xFA17)
    rng.shuffle(expanded)
    config = {
        "timeout_s": args.timeout,
        "warmup_jobs": fetch_jobs,
        "jobs": expanded,
    }
    overall_timeout = max(300, args.timeout * max(1, len(expanded)) * 2)
    response = _invoke_worker("__warm_fetch_worker__", config, env, overall_timeout)
    return response["samples"]


def _distribution(values):
    counter = Counter("unknown" if value is None else str(value).lower() if isinstance(value, bool) else str(value)
                      for value in values)
    return dict(sorted(counter.items()))


def _search_phase_summary(samples, target_valid, max_attempts, metric):
    by_category = {}
    for category in QUERY_CATEGORIES:
        category_samples = [s for s in samples if s.get("query_category") == category]
        summary = summarize_samples(category_samples)
        summary["metric"] = metric
        summary["valid_sample_target"] = target_valid
        summary["max_attempts"] = max_attempts
        summary["target_met"] = summary["success_count"] >= target_valid
        if summary["target_met"]:
            summary["unmet_reason"] = None
        elif summary["total_samples"] >= max_attempts:
            summary["unmet_reason"] = "max_attempts_reached"
        elif summary["total_samples"] == 0:
            summary["unmet_reason"] = "not_run"
        else:
            summary["unmet_reason"] = "insufficient_valid_samples"
        summary["actual_backend_distribution"] = _distribution(
            sample.get("actual_backend", "unknown") for sample in category_samples
        )
        summary["fallback_distribution"] = _distribution(
            sample.get("fallback_used") for sample in category_samples
        )
        backends = sorted({sample.get("actual_backend", "unknown") for sample in category_samples})
        summary["by_actual_backend"] = {
            backend: summarize_samples([
                sample for sample in category_samples
                if sample.get("actual_backend", "unknown") == backend
            ])
            for backend in backends
        }
        by_category[category] = summary
    return {
        "metric": metric,
        "by_category": by_category,
        "sample_count": len(samples),
        "valid_sample_target_per_category": target_valid,
        "max_attempts_per_category": max_attempts,
        "all_targets_met": all(item["target_met"] for item in by_category.values()),
    }


def _grouped_fetch_statistics(samples, key_function):
    keys = sorted({key_function(sample) for sample in samples})
    return {
        key: fetch_statistics([sample for sample in samples if key_function(sample) == key])
        for key in keys
    }


def _fetch_phase_summary(samples):
    return {
        "overall": fetch_statistics(samples),
        "by_file_type": _grouped_fetch_statistics(samples, lambda sample: sample["file_type"]),
        "by_size_bucket": _grouped_fetch_statistics(samples, lambda sample: sample["size_bucket"]),
        "by_read_range": _grouped_fetch_statistics(samples, lambda sample: sample["read_range"]),
        "by_file_type_and_size": _grouped_fetch_statistics(
            samples, lambda sample: f"{sample['file_type']}:{sample['size_bucket']}"
        ),
        "by_document": _grouped_fetch_statistics(samples, lambda sample: sample["document_id"]),
    }


def _public_fixture(fixture):
    return {
        key: fixture[key] for key in (
            "document_id", "file_type", "extension", "directory_group",
            "size_bucket", "size_bytes", "total_lines",
        )
    }


def run_benchmark(args):
    tested_at = _utc_now()
    mode = "search" if args.mode == "exact" else args.mode
    run_search = mode in ("all", "search")
    run_fetch = mode in ("all", "fetch")

    with tempfile.TemporaryDirectory(prefix="langhuan-bench-") as temp_dir:
        temp_path = Path(temp_dir)
        source = temp_path / "source"
        root = temp_path / "kb"
        source.mkdir()
        fixtures, total_source_bytes = _generate_corpus(source, args.docs)

        env = _benchmark_env(root, source)
        backend_policy = env.get("KB_EXACT_BACKEND", "auto")
        init_ns, _ = _run_checked(
            [sys.executable, str(SYNC), "--init"], env, 300, "SYNC_INIT_FAILED"
        )
        init_ms = init_ns / 1_000_000
        generation, fts_backend, trigram_status, indexed_bytes = _read_index_summary(
            root, args.docs
        )

        fetch_jobs = _build_fetch_jobs(fixtures, args.docs, generation)
        environment = _collect_environment(
            args, total_source_bytes, generation, fts_backend, trigram_status,
            backend_policy, tested_at,
        )
        dataset = {
            "search_document_count": args.docs,
            "source_document_count": args.docs,
            "source_total_size_bytes": total_source_bytes,
            "indexed_document_count": args.docs,
            "indexed_total_size_bytes": indexed_bytes,
            "fetch_fixture_count": len(fixtures),
            "fetch_fixtures": [_public_fixture(fixture) for fixture in fixtures],
        }

        cold_samples = []
        warm_samples = []
        fresh_fetch_samples = []
        warm_fetch_samples = []

        if run_search:
            cold_samples = _run_cold_search(env, args, generation, backend_policy)
            warm_config = {
                "categories": QUERY_CATEGORIES,
                "target_valid_samples": args.rounds,
                "max_attempts": args.max_attempts,
                "timeout_s": args.timeout,
                "seed": args.seed,
                "query_limit": SEARCH_QUERY_LIMIT,
                "docs_count": args.docs,
                "index_generation": generation,
                "backend_policy": backend_policy,
            }
            overall_timeout = max(
                3600,
                int(args.timeout * max(1, args.max_attempts) * len(QUERY_CATEGORIES) * 2),
            )
            warm_response = _invoke_worker(
                "__warm_search_worker__", warm_config, env, overall_timeout
            )
            warm_samples = warm_response["samples"]
            warmup_queries = warm_response.get("warmup_queries", len(
                [spec for specs in QUERY_CATEGORIES.values() for spec in specs]
            ))
        else:
            warmup_queries = 0

        if run_fetch:
            fresh_fetch_samples = _run_fresh_fetch(env, fetch_jobs, args)
            warm_fetch_samples = _run_warm_fetch(env, fetch_jobs, args)

        if run_search:
            search_section = {
                "status": "ok",
                "scope": "main",
                "engine": "in-process query._search(force_grep=True) matching kb_search --mode exact",
                "query_limit": SEARCH_QUERY_LIMIT,
                "warmup_queries": warmup_queries,
                "cold_start": _search_phase_summary(
                    cold_samples, args.cold_rounds, args.cold_max_attempts,
                    "cold_start_end_to_end_ms",
                ),
                "warm": _search_phase_summary(
                    warm_samples, args.rounds, args.max_attempts,
                    "warm_search_latency_ms",
                ),
            }
        else:
            search_section = {"status": "not_run"}

        if run_fetch:
            fetch_section = {
                "status": "ok",
                "fresh_process": _fetch_phase_summary(fresh_fetch_samples),
                "warm": _fetch_phase_summary(warm_fetch_samples),
            }
        else:
            fetch_section = {"status": "not_run"}

        return {
            "schema_version": SCHEMA_VERSION,
            "benchmark": "langhuan-kb-search-fetch",
            "mode": args.mode,
            "docs": args.docs,
            "rounds": args.rounds,
            "cold_rounds": args.cold_rounds,
            "fetch_rounds": args.fetch_rounds,
            "seed": args.seed,
            "init_ms": init_ms,
            "environment": environment,
            "dataset": dataset,
            "search": search_section,
            "fetch": fetch_section,
            "raw_samples": {
                "search_cold_start": cold_samples,
                "search_warm": warm_samples,
                "fetch_fresh_process": fresh_fetch_samples,
                "fetch_warm": warm_fetch_samples,
            },
        }


def _build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docs", type=int, default=1000)
    parser.add_argument("--rounds", type=int, default=10,
                        help="target valid warm search samples per query category")
    parser.add_argument("--cold-rounds", type=int, default=1,
                        help="target valid cold-start samples per query category")
    parser.add_argument("--fetch-rounds", type=int, default=5,
                        help="measured samples per fetch locator per cache state")
    parser.add_argument("--max-attempts", type=int, default=None,
                        help="maximum warm attempts per query category (default: 2 * rounds)")
    parser.add_argument("--cold-max-attempts", type=int, default=None,
                        help="maximum cold attempts per query category (default: max(2*cold_rounds, cold_rounds+1))")
    parser.add_argument("--timeout", type=float, default=120.0,
                        help="per-sample timeout in seconds")
    parser.add_argument("--seed", type=int, default=20261227,
                        help="reproducible random seed for all shuffled schedules")
    parser.add_argument("--mode", choices=["all", "search", "fetch", "exact"], default="all",
                        help="all: search+fetch; search/exact: search only; fetch: fetch only")
    parser.add_argument("--output", type=Path, default=None,
                        help="write full JSON to this file; stdout then contains only a short status")
    return parser


def main(argv=None):
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] == "__warm_search_worker__":
        return _warm_search_worker(json.load(sys.stdin))
    if args_list and args_list[0] == "__warm_fetch_worker__":
        return _warm_fetch_worker(json.load(sys.stdin))

    parser = _build_parser()
    args = parser.parse_args(args_list)
    if args.docs < FETCH_FIXTURE_COUNT:
        parser.error(f"--docs must be at least {FETCH_FIXTURE_COUNT}")
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    if args.cold_rounds < 0 or args.fetch_rounds < 0:
        parser.error("--cold-rounds and --fetch-rounds must be non-negative")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.max_attempts is None:
        args.max_attempts = args.rounds * 2
    if args.max_attempts < 1:
        parser.error("--max-attempts must be positive")
    if args.cold_max_attempts is None:
        args.cold_max_attempts = max(args.cold_rounds * 2, args.cold_rounds + 1)
    if args.cold_rounds and args.cold_max_attempts < 1:
        parser.error("--cold-max-attempts must be positive")

    try:
        result = run_benchmark(args)
    except Exception as exc:
        print(f"BENCHMARK_FAILED: {_exception_code(exc)}", file=sys.stderr)
        return 1

    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output is not None:
        output_path = args.output.expanduser()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(rendered + "\n", encoding="utf-8")
        print("BENCHMARK_JSON_WRITTEN")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

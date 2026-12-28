#!/usr/bin/env python3
"""KB search facade: exact FTS + zvec semantic, fused with RRF.

This is a read-only access layer. It does not create or rebuild indexes.

Examples:
  kb_search.py --query "纾困贷" --mode hybrid --scope main --json
  kb_search.py --query "贷款计息" --mode semantic --scope main
  kb_search.py --query "存贷款利率" --mode exact --scope main --json
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

KB = os.path.abspath(os.path.expanduser(os.environ.get("KB_ROOT") or os.environ.get("HERMES_KB_ROOT") or "~/knowledge"))
CORPUS = os.path.join(KB, "kb_corpus")
try:
    from . import kb_visibility
except ImportError:
    try:
        import kb_visibility
    except Exception:
        kb_visibility = None

try:
    from . import kb_zvec_policy
except ImportError:
    try:
        import kb_zvec_policy
    except Exception:
        kb_zvec_policy = None

def _visible(path, scope="main"):
    if kb_visibility is None:
        return False
    if scope == "all":
        relative_path = _normalize_path(path, scope)
        scope = "corpus" if relative_path.startswith("kb_corpus/") else "main"
    return kb_visibility.visible(path, scope)
_PROJECTION_MAP = None
_PROJECTION_MAP_PATH = None


def _projection_map():
    global _PROJECTION_MAP, _PROJECTION_MAP_PATH
    path = os.path.join(KB, "structured_projection_manifest.json")
    if _PROJECTION_MAP is None or _PROJECTION_MAP_PATH != path:
        try:
            with open(path, encoding="utf-8") as stream:
                data = json.load(stream)
            _PROJECTION_MAP = {x["projection"]: x["source_path"] for x in data if x.get("projection") and x.get("source_path")}
        except Exception:
            _PROJECTION_MAP = {}
        _PROJECTION_MAP_PATH = path
    return _PROJECTION_MAP
QUERY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "query.py")
ZG = os.environ.get("KB_ZG_BINARY", "/opt/homebrew/bin/zg")
RRF_K = 20
W_EXACT = 0.40
W_SEMANTIC = 0.60
IDENT_RE = re.compile(r"\b[A-Z][A-Z0-9_]{3,}\b")
IDENT_CONTEXT = ("表结构", "表地图", "链路", "字段", "数据字典", "实体", "源码")


def _run(cmd, cwd=None, timeout=120):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return p


def _normalize_path(path, scope):
    """Return a stable relative key for FTS absolute paths and zg relative paths."""
    if os.path.isabs(path):
        try:
            rel = os.path.relpath(path, KB)
        except ValueError:
            rel = path
    else:
        rel = path
    if scope == "corpus" and not rel.startswith("kb_corpus/"):
        rel = "kb_corpus/" + rel
    return rel


def _exact(query, scope, limit, diagnostic=None):
    p = _run([sys.executable, QUERY, "--grep", query, "--json",
              "--scope", scope, "--limit", str(limit)])
    if p.returncode != 0:
        if diagnostic is not None:
            diagnostic["exact_backend"] = "unknown"
        return [], p.stderr[-300:]
    try:
        data = json.loads(p.stdout)
    except json.JSONDecodeError:
        if diagnostic is not None:
            diagnostic["exact_backend"] = "unknown"
        return [], "invalid query.py JSON"
    if diagnostic is not None:
        mode = data.get("mode", "unknown")
        diagnostic["exact_backend"] = (
            mode if mode in {"trigram", "grep", "fts", "filename"} else "unknown"
        )
    out = []
    for rank, row in enumerate(data.get("results", []), 1):
        rel = _normalize_path(row.get("path", ""), scope)
        out.append({
            "key": rel,
            "path": row.get("path"),
            "filename": row.get("filename"),
            "source_type": row.get("source_type"),
            "snippet": row.get("snippet") or "",
            "line": row.get("line"),
            "asof": row.get("asof"),
            "stability": row.get("stability"),
            "exact_rank": rank,
            "semantic_rank": None,
            "match_count": row.get("match_count", 0),
            "matched_terms": row.get("matched_terms", 0),
            "total_terms": row.get("total_terms", 0),
        })
    return out, None


def _parse_zg(output):
    """Parse zg agent-markdown hit headers into (rank, relative_path)."""
    hits = []
    for line in output.splitlines():
        m = re.match(r"^#(\d+)\s+.*?matchedBy=\S+\s+(.+)$", line)
        if not m:
            continue
        rank = int(m.group(1))
        rest = m.group(2).strip()
        # zg appends :start-end; path may not contain a colon on macOS.
        rest = re.sub(r":\d+(?:-\d+)?$", "", rest)
        hits.append((rank, rest))
    return hits


def _semantic(query, scope, limit):
    if kb_visibility is None:
        return [], "KB_UNAVAILABLE: ZVEC_STATE_UNAVAILABLE"
    try:
        state = kb_visibility.read_state()
        with open(os.path.join(KB, ".zvec_state.json"), encoding="utf-8") as stream:
            zstate = json.load(stream)
    except Exception:
        return [], "KB_UNAVAILABLE: ZVEC_STATE_MISSING"
    if zstate.get("status") != "ready":
        return [], "KB_UNAVAILABLE: ZVEC_REBUILDING"
    if zstate.get("generation_id") != state.get("fts_generation"):
        return [], "KB_UNAVAILABLE: ZVEC_STALE"
    if kb_zvec_policy is None:
        return [], "KB_UNAVAILABLE: ZVEC_POLICY_UNAVAILABLE"
    try:
        current_policy = kb_zvec_policy.get_policy(Path(KB))
    except Exception:
        return [], "KB_UNAVAILABLE: ZVEC_POLICY_UNAVAILABLE"
    if zstate.get("policy_version") != current_policy.get("policy_version"):
        return [], "KB_UNAVAILABLE: ZVEC_POLICY_STALE"
    roots = []
    if scope in ("main", "all"):
        roots.append((KB, "main"))
    if scope in ("corpus", "all"):
        roots.append((CORPUS, "corpus"))
    out = []
    for root, root_scope in roots:
        p = _run([ZG, "query", query, "--limit", str(limit),
                  "--preview", "none", "--refresh", "off",
                  "--model-cache", os.path.expanduser(os.environ.get("KB_MODEL_CACHE", "~/.zvec-grep/models"))], cwd=root)
        if p.returncode != 0:
            return [], p.stderr[-300:]
        for rank, rel in _parse_zg(p.stdout):
            projection = rel if rel.startswith("structured_text/") else None
            mapped = _projection_map().get(rel)
            source_rel = mapped or rel
            effective_rel = rel if projection else source_rel
            full = os.path.join(root, effective_rel)
            source_full = os.path.join(root, source_rel)
            if not _visible(os.path.join(root, rel), root_scope):
                continue
            if not _visible(source_full, "corpus" if root_scope == "corpus" else "main"):
                continue
            out.append({
                "key": _normalize_path(full, "corpus" if root_scope == "corpus" else "main"),
                "path": full,
                "projection": projection,
                "source_path": mapped if projection else None,
                "filename": os.path.basename(source_rel),
                "source_type": ("corpus" if root_scope == "corpus"
                                else "structured" if projection else "semantic"),
                "snippet": "",
                "line": None,
                "asof": None,
                "stability": None,
                "exact_rank": None,
                "semantic_rank": rank,
            })
    # zg returns separate root lists; normalize semantic rank globally.
    uniq = {}
    for row in out:
        if row["key"] not in uniq:
            uniq[row["key"]] = row
    out = list(uniq.values())
    for i, row in enumerate(out, 1):
        row["semantic_rank"] = i
    return out, None


def _frontmatter(path):
    out = {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            head = fh.read(4096)
        if not head.startswith("---"):
            return out
        block = head.split("---", 2)[1]
        for line in block.splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            key = key.strip()
            if key not in ("title", "domain", "asof", "stability", "source_path"):
                continue
            value = value.strip()
            if value.startswith(('"', "'")):
                value = value.strip('"').strip("'")
            else:
                value = value.split("#", 1)[0].strip()
            out[key] = value
    except OSError:
        pass
    return out


def _infer_source_type(rel):
    if rel.startswith("kb_corpus/"):
        return "corpus:personal" if "/personal/" in rel else "corpus"
    parts = rel.split("/")
    if parts and parts[0] == "structured_text":
        return "structured"
    if parts[0] in ("raw_text", "raw_pdf", "raw_word"):
        return {"raw_text": "text", "raw_pdf": "pdf", "raw_word": "word"}[parts[0]]
    if len(parts) > 1:
        return "classified:" + parts[0]
    return "meta"


def _is_identifier_query(query):
    return bool(IDENT_RE.search(query or ""))


def _has_identifier_context(row):
    name = (row.get("filename") or "") + " " + (row.get("key") or "")
    return any(term in name for term in IDENT_CONTEXT)


def _enrich(row):
    rel = row.get("key") or ""
    full = row.get("path") or os.path.join(KB, rel)
    if not os.path.exists(full):
        full = os.path.join(KB, rel)
    row["path"] = full
    meta = _frontmatter(full)
    if rel.startswith("structured_text/"):
        source = row.get("source_path") or _projection_map().get(rel) or meta.get("source_path")
        if source:
            row["projection"] = rel
            row["source_path"] = source
            row["filename"] = os.path.basename(source)
        row["source_type"] = "structured"
    if not row.get("filename"):
        row["filename"] = os.path.basename(full)
    for key in ("asof", "stability", "domain"):
        if not row.get(key):
            row[key] = meta.get(key)
    if not row.get("source_type") or row.get("source_type") == "semantic":
        row["source_type"] = _infer_source_type(rel)
    row.setdefault("title", meta.get("title"))
    return row


def _authority(row, query, identifier=False):
    """Small, explicit authority prior on top of RRF; not a learned model."""
    score = 0.0
    reasons = []
    q = (query or "").strip().lower()
    name = (row.get("filename") or "").lower()
    key = (row.get("key") or "").lower()
    q_norm = re.sub(r"\s+", "", q)
    name_norm = re.sub(r"\s+", "", name)
    key_norm = re.sub(r"\s+", "", key)
    if q and q in name:
        score += 0.015
        reasons.append("filename_exact")
    elif q_norm and q_norm in name_norm:
        score += 0.015
        reasons.append("filename_phrase")
    elif q and q in key:
        score += 0.002
        reasons.append("path_exact")
    elif q_norm and q_norm in key_norm:
        score += 0.002
        reasons.append("path_phrase")
    else:
        tokens = [t for t in re.split(r"[\s_/]+", q) if len(t) >= 2]
        title_hits = [t for t in tokens if t in name_norm]
        if title_hits:
            score += min(0.006, 0.002 * len(title_hits))
            reasons.append("title_tokens:" + ",".join(title_hits))
        if len(tokens) >= 2 and len(title_hits) == len(tokens):
            score += 0.004
            reasons.append("title_tokens_all")

    if identifier and _has_identifier_context(row):
        score += 0.012
        reasons.append("identifier_context")
    if identifier and re.search(r"\b(41|42|43)\b", q):
        if any(term in name for term in ("放款", "链路", "还款")):
            score += 0.020
            reasons.append("status_chain_topic")
        elif any(term in name for term in ("表结构", "数据字典")):
            score -= 0.005
            reasons.append("status_generic_map")

    # Flow-stage intent: trial (试算), submission/disbursement, and BPMN overview
    # are different questions even when they share the word 流程.
    if "试算" in q and "试算" in name:
        score += 0.010
        reasons.append("flow_trial_topic")
    if any(term in q for term in ("放款", "发放", "提交")) and "试算" not in q:
        if "试算" in name:
            score -= 0.012
            reasons.append("flow_trial_penalty")
        if any(term in name for term in ("提交", "放款", "发放", "BPMN", "流程设计")):
            score += 0.006
            reasons.append("flow_disbursement_topic")
    if "BPMN" in q.upper() or "全景" in q or "流程设计" in q:
        if any(term in name for term in ("BPMN", "流程设计", "四大主流程")):
            score += 0.012
            reasons.append("flow_bpmn_topic")
    # Source-trace documents are deep evidence, not the default overview answer
    # for a broad business question. They stay competitive when the query asks
    # for source/code/tracking explicitly.
    if any(term in name for term in ("源码追踪", "源码地图", "源码跟踪")) and not any(
            term in q for term in ("源码", "代码", "实现", "追踪", "调用链")):
        score -= 0.020
        reasons.append("source_trace_penalty")

    stability = row.get("stability")
    if stability == "高":
        score += 0.003
        reasons.append("stability_high")
    elif stability == "低":
        score -= 0.002
        reasons.append("stability_low")
    elif stability == "中":
        pass
    else:
        score -= 0.001
        reasons.append("stability_unknown")

    source_type = row.get("source_type") or ""
    if source_type.startswith("classified:") or source_type == "structured":
        score += 0.003
        reasons.append("structured")
    elif source_type.startswith("corpus"):
        score -= 0.001
        reasons.append("corpus")
    elif source_type in ("text", "pdf", "word"):
        score -= 0.004 if identifier else 0.001
        reasons.append("raw")

    row["authority_score"] = round(score, 6)
    row["authority_reasons"] = reasons
    return score


def _has_title_anchor(row):
    return any(
        reason.startswith(("filename_", "path_", "title_tokens"))
        for reason in (row.get("authority_reasons") or [])
    )


def _identifier_structured(row):
    return (row.get("source_type") or "").startswith("classified:") and _has_identifier_context(row)


def _apply_scores(rows, query, hybrid=False, identifier=False):
    for row in rows:
        _enrich(row)
        auth = _authority(row, query, identifier=identifier)
        rrf = 0.0
        if row.get("exact_rank"):
            # In hybrid mode, a generic exact-body hit without any title/path
            # anchor must not dominate a direct title/semantic hit.
            if not hybrid or _has_title_anchor(row) or (identifier and _identifier_structured(row)):
                rrf += W_EXACT / (RRF_K + row["exact_rank"])
            else:
                row["exact_anchor"] = False
        if row.get("semantic_rank"):
            rrf += W_SEMANTIC / (RRF_K + row["semantic_rank"])
        row["rrf_score"] = round(rrf, 8)
        row["score"] = round(rrf + auth, 8)
    return rows


def _fuse(exact, semantic, query, limit, identifier=False, scope="main"):
    merged = {}
    for row in exact:
        merged[row["key"]] = dict(row)
    for row in semantic:
        cur = merged.get(row["key"])
        if cur is None:
            merged[row["key"]] = dict(row)
        else:
            cur["semantic_rank"] = row["semantic_rank"]
            if not cur.get("snippet") and row.get("snippet"):
                cur["snippet"] = row["snippet"]
    rows = _apply_scores(list(merged.values()), query, hybrid=True, identifier=identifier)
    rows.sort(key=lambda r: (-r["score"], r["key"]))
    rows = [r for r in rows if _visible(r.get("path") or r.get("key") or "", scope)]
    return rows[:limit]


ABSTAIN_STOP = set("请 说明 解释 什么 哪些 怎么 如何 是否 可以 能否 当前 现在 规则 业务 系统 实现 流程 字段 含义 所在 表 处理 链路 输入 输出 前置 条件 失败 版本 历史 冲突 来源 核心 机制 适用 边界 前提 限制 依据 接口 技术 查询 评估 文档 中的 一个 问题 需要 相关 进行 给出 分别 介绍 比较".split())


def _anchor_tokens(q):
    raw = re.findall(r"[A-Za-z][A-Za-z0-9_.=\-]{1,}|\b\d{3,}\b", q or "")
    ids = [x for x in raw if x.lower() not in {"pdf", "docx", "md", "json", "main", "corpus"}]
    if ids:
        return ids, True
    zh = re.findall(r"[\u4e00-\u9fff]{2,}", q or "")
    grams = set()
    for seq in zh:
        for n in (2, 3, 4):
            for i in range(0, max(0, len(seq)-n+1)):
                g = seq[i:i+n]
                if g not in ABSTAIN_STOP and len(g) >= 2:
                    grams.add(g)
    return sorted(grams), False


def _abstain_decision(rows, query, scope):
    if not rows:
        return True, "no_results"
    toks, ids = _anchor_tokens(query)
    hay = " ".join(" ".join(str(r.get(k) or "") for k in ("path", "filename", "snippet")) for r in rows[:8]).lower()
    if ids:
        for x in toks:
            if (len(x) <= 2 or x.isdigit()) and x.lower() not in hay:
                return True, "short_identifier_not_in_top"
            # exact existence check in KB; do not infer from TopK
            found, _ = _exact(x, scope, 1)
            if not found:
                return True, "identifier_absent:" + x
        return False, "identifiers_present"
    if toks and any(g in hay for g in toks):
        return False, "title_ngram"
    return True, "no_title_anchor"


def main():
    global RRF_K, W_EXACT, W_SEMANTIC
    ap = argparse.ArgumentParser(description="KB exact + semantic search facade")
    ap.add_argument("--query", required=True)
    ap.add_argument("--mode", choices=["exact", "semantic", "hybrid"], default=None,
                    help="default: hybrid when zg is available, otherwise exact")
    ap.add_argument("--scope", choices=["main", "corpus", "all"], default="main")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--domain", help="filter results by frontmatter domain")
    ap.add_argument("--stability", help="filter results by frontmatter stability")
    ap.add_argument("--rrf-k", type=int, default=RRF_K)
    ap.add_argument("--w-exact", type=float, default=W_EXACT)
    ap.add_argument("--w-semantic", type=float, default=W_SEMANTIC)
    ap.add_argument("--abstain", action="store_true", help="return empty when query has no verifiable anchor")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--diagnostics", action="store_true",
                    help="include path-free benchmark diagnostics in the JSON payload")
    args = ap.parse_args()
    if args.mode is None:
        args.mode = "hybrid" if os.access(ZG, os.X_OK) else "exact"
    RRF_K = args.rrf_k
    W_EXACT = args.w_exact
    W_SEMANTIC = args.w_semantic
    identifier = _is_identifier_query(args.query)

    exact, eerr = ([], None)
    semantic, serr = ([], None)
    exact_diagnostics = {}
    if args.mode in ("exact", "hybrid"):
        exact, eerr = _exact(
            args.query, args.scope, max(args.limit * 2, 20),
            diagnostic=exact_diagnostics if args.diagnostics else None,
        )
    if args.mode in ("semantic", "hybrid"):
        semantic, serr = _semantic(args.query, args.scope, max(args.limit * 2, 20))

    errors = [x for x in (eerr, serr) if x]
    if args.mode == "exact":
        rows = _apply_scores(exact, args.query, identifier=identifier)[:args.limit]
    elif args.mode == "semantic":
        rows = _apply_scores(semantic, args.query, identifier=identifier)[:args.limit]
    else:
        rows = _fuse(exact, semantic, args.query, args.limit, identifier=identifier, scope=args.scope)

    if args.domain:
        rows = [row for row in rows if (row.get("domain") or "") == args.domain]
    if args.stability:
        rows = [row for row in rows if (row.get("stability") or "") == args.stability]

    abstained, abstain_reason = (False, None)
    if args.abstain:
        abstained, abstain_reason = _abstain_decision(rows, args.query, args.scope)
        if abstained:
            rows = []
    payload = {
        "query": args.query,
        "mode": args.mode,
        "scope": args.scope,
        "identifier_query": identifier,
        "count": len(rows),
        "errors": errors,
        "abstained": abstained,
        "abstain_reason": abstain_reason,
        "results": rows,
    }
    if args.diagnostics:
        payload["diagnostics"] = {
            "exact_backend": exact_diagnostics.get("exact_backend", "unknown"),
        }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{args.query} | {args.mode}/{args.scope} | {len(rows)} 条")
        for i, row in enumerate(rows, 1):
            print(f"[{i}] score={row['score']:.6f} rrf={row.get('rrf_score', 0):.6f} auth={row.get('authority_score', 0):.6f} exact={row.get('exact_rank') or '-'} sem={row.get('semantic_rank') or '-'}")
            print(f"    {row['path']}")
            if row.get("snippet"):
                print(f"    {row['snippet'][:180]}")
    return 0 if not errors else 1


if __name__ == "__main__":
    if kb_visibility is None:
        raise SystemExit("VISIBILITY_UNAVAILABLE")
    raise SystemExit(kb_visibility.read_guard(main)())

#!/usr/bin/env python3
"""Data-root policies shared by index builders and scanners."""
import json
import os
from pathlib import Path

try:
    from . import kb_transaction as tx
except ImportError:
    import kb_transaction as tx

CLASSIFICATION_FILE = ".classification.json"
DEFAULT_CLASSIFICATION = set("""
财务拨备 学习路线 日终跑批 技术架构 业务模式 报账系统 行业选型 资产配置
合同管理 批扣还款 线下还款 催收策略 信贷系统设计 支付通道 信贷核心流程
需求管理 减免调费 生产运维 债转AMC 风控模型 分析方法论 授信策略 合规消保
""".split())


def classification_dirs(root):
    """Return optional classified-directory names from KB_ROOT policy.

    A data-root `.classification.json` with {"dirs": [...]} overrides the
    bundled legacy list; without it, the legacy list preserves behavior.
    """
    root = Path(root)
    path = root / CLASSIFICATION_FILE
    if not os.path.lexists(path):
        return set(DEFAULT_CLASSIFICATION)
    with tx.secure_open(root, CLASSIFICATION_FILE) as stream:
        data = json.load(stream)
    values = data.get("dirs") if isinstance(data, dict) else None
    if (not isinstance(values, list)
            or any(not isinstance(item, str) or not item or "/" in item
                   or "\\" in item or item in (".", "..")
                   for item in values)):
        raise tx.TransactionError("INVALID_CLASSIFICATION_POLICY")
    return set(values)

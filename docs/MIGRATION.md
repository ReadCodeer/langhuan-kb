# Migration notes

## 数据侧策略

个人化排除项和健康检查 probes 分别放在数据根：

- `KB_ROOT/.zvec_policy.json`（`main_exclusions`）
- `KB_ROOT/.kb_access_probes.json`（`probes`）

迁移时要一并复制；这些文件不应进入代码仓库。

## 迁移数据根时的绝对路径

`fts_index.db` 的 `kb_source_manifest.document_path` 和 `documents.file_path`
保存的是**绝对路径**。复制 KB 目录到新根后，查询可能仍能命中，但
`kb_fetch` 会因 manifest 路径不匹配返回 `DOCUMENT_NOT_PUBLISHED`。

冷拷贝后执行（示例将旧根换成新根）：

```sql
UPDATE kb_source_manifest
SET document_path = replace(document_path,
  '/Users/you/.hermes/knowledge_base',
  '/Users/you/knowledge')
WHERE document_path LIKE '/Users/you/.hermes/knowledge_base/%';

UPDATE documents
SET file_path = replace(file_path,
  '/Users/you/.hermes/knowledge_base',
  '/Users/you/knowledge')
WHERE file_path LIKE '/Users/you/.hermes/knowledge_base/%';
```

## 数据根迁移

冷拷贝后可以用脚本预览/应用绝对路径迁移：

```bash
PYTHONPATH=src/kb_service .venv/bin/python scripts/migrate-kb-root.py \
  --db "$HOME/knowledge/fts_index.db" \
  --old-root "/old/data/root" \
  --new-root "$HOME/knowledge"
```

默认只预览；加 `--apply` 才写入，并自动生成 `.bak_migrate_root`。脚本只更新
`kb_source_manifest.document_path` 和 `documents.file_path`。

然后运行：

```bash
KB_ROOT="$HOME/knowledge" \
KB_SOURCE="$HOME/knowledge-source" \
.venv/bin/python src/kb_service/kb_fetch.py --path '...' --line-start 1 --line-end 2 --json
```

## 独立调度

`scripts/kb_nightly.sh` 依次运行单写者同步和维护。示例 LaunchAgent 见
`scripts/ai.langhuan.kb.plist.example`；从 gateway 进程内部无法执行
`launchctl bootstrap`，需要在普通 Terminal 中加载：

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/ai.langhuan.kb.plist
launchctl kickstart -p gui/$(id -u)/ai.langhuan.kb
```

加载前暂停 Hermes 中对应 KB cron，避免双写。

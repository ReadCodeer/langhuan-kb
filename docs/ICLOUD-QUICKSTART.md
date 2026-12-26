# iCloud 快速开始

本项目的目标场景是 **macOS + iCloud 文档 + 本地 agent 检索**。数据根和代码目录分离，iCloud 只作为只读来源。

## 1. 准备路径

```bash
export KB_ROOT="$HOME/knowledge"
export KB_SOURCE="$HOME/Library/Mobile Documents/com~apple~CloudDocs/YourFolder"
export KB_PYTHON="$HOME/Projects/personal-github/langhuan-kb/.venv/bin/python"
```

`KB_SOURCE` 可以指向任意本地目录；macOS iCloud 目录只是最常用的目标。

## 2. 首次初始化

```bash
cd "$HOME/Projects/personal-github/langhuan-kb"
PYTHONPATH=src/kb_service "$KB_PYTHON" src/kb_service/sync.py --init
```

`--init` 会创建最小数据根、FTS 代际和首次同步结果；不要对已有非空数据根重复执行。

## 3. 安装每日服务

在普通 Terminal 中执行（不要在 Hermes gateway 内部执行）：

```bash
scripts/install-service.sh --with-zvec
# 或仅 FTS：
scripts/install-service.sh --no-zvec
```

## 4. 检查与检索

```bash
KB_ROOT="$KB_ROOT" KB_SOURCE="$KB_SOURCE" \
PYTHONPATH=src/kb_service \
"$KB_PYTHON" src/kb_service/kb_access_check.py --json

KB_ROOT="$KB_ROOT" KB_SOURCE="$KB_SOURCE" \
PYTHONPATH=src/kb_service \
"$KB_PYTHON" src/kb_service/kb_search.py \
  --query "关键词" --mode exact --scope main --limit 5 --json
```

## iCloud 注意事项

- 本项目不调用 iCloud API，只读取本地 `KB_SOURCE`。
- 未下载的 `.icloud` 占位文件会报告 `SOURCE_FILE_NOT_DOWNLOADED`，扫描视为不完整，不会推进删除 tombstone。
- 需要时先让 macOS 下载文件，例如使用 `brctl download`。
- `KB_SOURCE` 永远只读；不要把它放进 Git 仓库。
- 默认排除 `.DocumentRevisions`；其他目录可通过 `$KB_ROOT/.source_policy.json` 配置。
- 可选 zvec embedding 模型由 `KB_ZVEC_EMBEDDING` 指定，默认 `local/qwen3-embedding-0.6b`。
- 首次安装后建议先观察一到两轮自然同步，再考虑清理旧数据。

# Uninstall

`langhuan-kb` installs into a Python environment and does not modify system
services, MCP client configuration, or the knowledge data root. Uninstall in
explicit steps so data is never removed by accident.

## 1. Remove the Python package

If you installed in the project virtual environment:

```bash
# uv
uv pip uninstall langhuan-kb

# or standard pip
.venv/bin/python -m pip uninstall langhuan-kb
```

If the virtual environment was created only for this project, you may remove
the whole environment instead:

```bash
rm -rf /ABS/PATH/langhuan-kb/.venv
```

Removing the package removes `langhuan-mcp`; it does **not** remove data under
`KB_ROOT`.

## 2. Remove the MCP client entry

Delete the `langhuan` entry from the MCP client configuration (`mcpServers` in
Claude Desktop, Cursor, Hermes, or another client). Restart the client after
editing its config.

This repository does not read or rewrite client configuration files.

## 3. Stop and remove optional LaunchAgents (macOS)

If you loaded the example LaunchAgents:

```bash
scripts/uninstall-service.sh
```

Or remove them manually:

```bash
launchctl bootout "gui/$(id -u)/ai.langhuan.kb" 2>/dev/null || true
launchctl bootout "gui/$(id -u)/ai.langhuan.kb.zvec" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/ai.langhuan.kb.plist"
rm -f "$HOME/Library/LaunchAgents/ai.langhuan.kb.zvec.plist"
```

The `ai.langhuan.kb.zvec` supervisor owns its `zg server run` child; booting out
the LaunchAgent should stop that child. Verify no process remains:

```bash
pgrep -fl 'zvec_supervisor|zg server run' || true
```

If you configured cron/systemd instead, remove those entries and stop the
corresponding service. This project's supported scheduler is macOS LaunchAgent.

## 4. Data cleanup (optional)

The default data root is `~/knowledge`. It can contain source copies, FTS,
optional zvec indexes, transaction history, and sync state.

**Back up first. Only delete when you no longer need the knowledge base:**

```bash
KB_ROOT="${KB_ROOT:-$HOME/knowledge}"
rm -rf "$KB_ROOT"
```

The source directory (`KB_SOURCE`) is read-only input and is never modified by
this project. Do not delete it unless you separately intend to remove your
source documents.

## 5. Optional external zvec-grep cleanup

`zvec-grep` (`zg`) is a separate Apache-2.0 dependency and is not removed by
uninstalling this Python package.

- macOS Homebrew: `brew uninstall zvec-grep`
- npm: `npm uninstall -g @zvec/zvec-grep`
- model cache: default `~/.zvec-grep/models`; remove only if no other project
  uses it.
- daemon state/logs under `~/.zvec-grep/` may remain; inspect before deleting.

## Uninstall checklist

- [ ] Python package / `.venv` removed
- [ ] MCP client `langhuan` entry removed
- [ ] LaunchAgent entry stopped and removed
- [ ] `KB_ROOT` backed up or intentionally deleted
- [ ] external `zvec-grep` and model cache handled separately

# Uninstall (English)

`langhuan-kb` installs into a Python environment and does not modify system services, MCP client configuration, or the knowledge data root. Uninstall explicitly so data is never removed by accident.

## 1. Remove the Python package

```bash
uv pip uninstall langhuan-kb
# or: .venv/bin/python -m pip uninstall langhuan-kb
```

If the virtual environment is only for this project:

```bash
rm -rf /ABS/PATH/langhuan-kb/.venv
```

Removing the package removes `langhuan-mcp`; it does not remove `KB_ROOT` data.

## 2. Remove the MCP client entry

Delete the `langhuan` entry from the client's MCP configuration (`mcpServers` in Claude Desktop, Cursor, Hermes, etc.) and restart the client. This repository does not rewrite client config files.

## 3. Remove macOS LaunchAgents

```bash
scripts/uninstall-service.sh
```

Or manually:

```bash
launchctl bootout "gui/$(id -u)/ai.langhuan.kb" 2>/dev/null || true
launchctl bootout "gui/$(id -u)/ai.langhuan.kb.zvec" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/ai.langhuan.kb.plist"
rm -f "$HOME/Library/LaunchAgents/ai.langhuan.kb.zvec.plist"
```

Verify no child remains:

```bash
pgrep -fl 'zvec_supervisor|zg server run' || true
```

This project's supported scheduler is macOS LaunchAgent; Linux/Windows service scheduling is out of scope.

## 4. Optional data cleanup

Back up first. Only delete when you no longer need the knowledge base:

```bash
KB_ROOT="${KB_ROOT:-$HOME/knowledge}"
rm -rf "$KB_ROOT"
```

`KB_SOURCE` is read-only input and is never modified by this project.

## 5. Optional zvec-grep cleanup

`zvec-grep` is a separate Apache-2.0 dependency:

```bash
brew uninstall zvec-grep
# or: npm uninstall -g @zvec/zvec-grep
```

The model cache defaults to `~/.zvec-grep/models`; remove it only if no other project uses it.

## Checklist

- [ ] Python package / `.venv` removed
- [ ] MCP client `langhuan` entry removed
- [ ] LaunchAgent entry stopped and removed
- [ ] `KB_ROOT` backed up or intentionally deleted
- [ ] external `zvec-grep` and model cache handled separately

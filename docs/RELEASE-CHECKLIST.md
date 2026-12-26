# Release checklist

Use this checklist before tagging a public release. Do not include real iCloud
paths, credentials, or private knowledge contents in this file.

## Repository hygiene

- [ ] `git status` clean
- [ ] public history has no private paths / personal email
- [ ] `docs/REVIEW-*` internal notes are not in the public tree
- [ ] no `KB_ROOT` data, indexes, `.env`, or credentials tracked
- [ ] `CHANGELOG.md` updated
- [ ] `pyproject.toml` and `src/kb_service/__init__.py` versions match

## Local tests

```bash
cd <repo>
env -u KB_ROOT -u HERMES_KB_ROOT \
  PYTHONPATH=src/kb_service \
  .venv/bin/python -m unittest discover -s tests
bash scripts/demo.sh >/dev/null
bash -n scripts/*.sh src/kb_service/*.sh
bash scripts/test-install-service.sh
```

Expected: all tests pass; demo exits 0; shell syntax passes; installer smoke
prints `INSTALL-SERVICE-SMOKE OK`.

## Clean clone smoke

```bash
git clone https://github.com/ReadCodeer/langhuan-kb.git /tmp/langhuan-kb-clean
cd /tmp/langhuan-kb-clean
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -r requirements.lock
uv pip install --python .venv/bin/python -e . --no-deps
KB_ROOT=/tmp/langhuan-clean-kb KB_SOURCE=/tmp/langhuan-clean-source \
  bash scripts/demo.sh
```

Expected: install succeeds; `langhuan-mcp --help` succeeds; demo succeeds.

## macOS service acceptance

Run from a normal Terminal, not from inside the Hermes gateway:

```bash
KB_ROOT="$HOME/knowledge" \
KB_SOURCE="$HOME/knowledge-source" \
scripts/install-service.sh --with-zvec
launchctl print "gui/$(id -u)/ai.langhuan.kb"
launchctl print "gui/$(id -u)/ai.langhuan.kb.zvec"
```

Then verify MCP search/fetch with a non-sensitive test corpus. Remove the
service with `scripts/uninstall-service.sh` when finished.

## Public remote

- [ ] `gh repo view ReadCodeer/langhuan-kb --json visibility` is `PUBLIC`
- [ ] CI for the release commit is successful
- [ ] tag and GitHub Release point to the intended commit
- [ ] repository topics and description are set
- [ ] private repository remains private and is not linked from public docs

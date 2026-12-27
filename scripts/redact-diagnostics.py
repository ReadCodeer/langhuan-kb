#!/usr/bin/env python3
"""Redact local paths from diagnostic output before sharing it."""
import argparse
import os
from pathlib import Path
import re
import sys


def redact(text, home=None, kb_root=None, kb_source=None):
    values = [
        (kb_source, "$KB_SOURCE"),
        (kb_root, "$KB_ROOT"),
        (home, "~"),
    ]
    for value, label in sorted(
            ((value, label) for value, label in values if value),
            key=lambda item: len(item[0]), reverse=True):
        if value:
            text = text.replace(value, label)
    text = re.sub(r"/Users/[^/\s:]+", "~", text)
    return text


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="*", help="files to redact; default stdin")
    args = ap.parse_args()
    home = os.path.expanduser("~")
    kb_root = os.path.expanduser(os.environ.get("KB_ROOT") or "~/knowledge")
    kb_source = os.path.expanduser(os.environ.get("KB_SOURCE") or "")
    if not args.files:
        sys.stdout.write(redact(sys.stdin.read(), home, kb_root, kb_source))
        return 0
    for name in args.files:
        sys.stdout.write(redact(Path(name).read_text(encoding="utf-8"),
                                home, kb_root, kb_source))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

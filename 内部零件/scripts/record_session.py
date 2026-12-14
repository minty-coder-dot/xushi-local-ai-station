#!/usr/bin/env python3
"""Append a session name to the top-level list, never touching user notes.

Usage: python3 record_session.py "会话名" [list_file_path]

Rules:
- Each line is one session name. Users may append a note in parentheses,
  e.g. "写作（小说项目）". Only the part before the first bracket is the name.
- If the name already exists (ignoring notes and whitespace), do nothing --
  user edits are never overwritten.
- Otherwise append a bare name on a new line.
"""
import os
import re
import sys

import config_loader as cfg
LIST = str(cfg.path("目录.会话清单"))
HEADER = (
    "会话名清单\n"
    "==========\n"
    "每行一个会话名。启动「启动.command」并带记忆时，新名字会自动加到末尾。\n"
    "你可以在名字后面加括号写注释，例如：\n"
    "  示例会话（这里写你的注释）\n"
    "脚本只认括号前面的名字，括号里的注释永远不会被覆盖。\n"
    "==========\n"
)
SEP = "=========="


def bare_name(line: str) -> str:
    """Strip a line down to the session name (before any bracket)."""
    name = re.split(r"[（(\[【]", line, maxsplit=1)[0]
    return name.strip()


def main() -> None:
    if len(sys.argv) < 2:
        return
    name = bare_name(sys.argv[1])
    if not name:
        return
    list_path = sys.argv[2] if len(sys.argv) > 2 else LIST

    if not os.path.isfile(list_path):
        with open(list_path, "w", encoding="utf-8") as f:
            f.write(HEADER)

    with open(list_path, encoding="utf-8") as f:
        lines = f.read().splitlines()

    # Only the data region below the last separator counts. The header
    # (including the example line) is documentation, not recorded sessions.
    start = 0
    for i, line in enumerate(lines):
        if line.strip() == SEP:
            start = i + 1
    for line in lines[start:]:
        if bare_name(line) == name:
            return  # already recorded; leave the user's notes untouched

    # Append only -- never rewrite existing lines (keeps user notes byte-safe).
    with open(list_path, "a", encoding="utf-8") as f:
        f.write(name + "\n")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Soft-delete sessions removed from 会话名清单.txt.

Compares session names in the list against names found in the memory store.
Memories of names no longer in the list are MOVED (never deleted) into
内部零件/回收站/<name>/ so they can be restored.

Safety:
- If the list has no data names at all, do nothing (avoids mass-delete on
  an empty / half-edited list).
- Only files named "<name>--local-chat-*.md" are treated as session memories.
- Prints what it moved so the launcher can inform the user.
"""
import os
import re
import shutil

import config_loader as cfg
ROOT = os.environ.get("SESSION_SYNC_ROOT") or str(cfg.PROJECT)
X = os.path.join(ROOT, "内部零件")
LIST = os.path.join(ROOT, "会话名清单.txt")
DAILY = os.path.join(X, "reme-workspace", "daily")
TRASH = os.path.join(X, "回收站")
KNOWN = os.path.join(X, "reme-workspace", "known_sessions.txt")
SEP = "=========="
# Both ordinary turns and opted-in AI digests belong to a session.
PATTERN = re.compile(r"^(.+?)--(?:local-chat|digest)-.*\.md$")


def bare_name(line: str) -> str:
    return re.split(r"[（(\[【]", line, maxsplit=1)[0].strip()


def listed_names() -> set[str]:
    if not os.path.isfile(LIST):
        return set()
    with open(LIST, encoding="utf-8") as f:
        lines = f.read().splitlines()
    start = 0
    for i, line in enumerate(lines):
        if line.strip() == SEP:
            start = i + 1
    names = set()
    for line in lines[start:]:
        n = bare_name(line)
        if n and not n.startswith("#"):
            names.add(n)
    return names


def stored_names() -> dict[str, list[str]]:
    """Map session name -> list of full file paths."""
    found: dict[str, list[str]] = {}
    if not os.path.isdir(DAILY):
        return found
    for dirpath, _, files in os.walk(DAILY):
        for fn in files:
            m = PATTERN.match(fn)
            if m:
                found.setdefault(m.group(1), []).append(os.path.join(dirpath, fn))
    return found


def main() -> None:
    active = listed_names()
    if not active:
        return  # safety: never mass-move when list appears empty

    stored = stored_names()

    # First run: establish a baseline of everything currently in the store.
    # Legacy memories that were never in the list must not be soft-deleted.
    if not os.path.exists(KNOWN):
        os.makedirs(os.path.dirname(KNOWN), exist_ok=True)
        with open(KNOWN, "w", encoding="utf-8") as f:
            for name in sorted(stored):
                f.write(name + "\n")
        return

    with open(KNOWN, encoding="utf-8") as f:
        known = {line.strip() for line in f if line.strip()}

    # Only names we have seen before, now absent from the list, are removable.
    removed = [name for name in known if name not in active and name in stored]
    if not removed:
        # Still absorb any newly added names into the known set.
        merged = known | active
        if merged != known:
            with open(KNOWN, "w", encoding="utf-8") as f:
                for name in sorted(merged):
                    f.write(name + "\n")
        return

    os.makedirs(TRASH, exist_ok=True)
    for name in sorted(removed):
        dest_dir = os.path.join(TRASH, name)
        os.makedirs(dest_dir, exist_ok=True)
        for path in stored[name]:
            try:
                shutil.move(path, os.path.join(dest_dir, os.path.basename(path)))
            except Exception:
                pass
        print(f"已从清单移除的会话：{name}（记忆已移入回收站，可恢复）")

    # Persist known set: active names plus previously-known-but-not-removed.
    updated = (known - set(removed)) | active
    with open(KNOWN, "w", encoding="utf-8") as f:
        for name in sorted(updated):
            f.write(name + "\n")

    note = os.path.join(TRASH, "恢复说明.txt")
    if not os.path.exists(note):
        with open(note, "w", encoding="utf-8") as f:
            f.write(
                "会话回收站\n"
                "==========\n"
                "当你在「会话名清单.txt」里删掉某个会话名后，\n"
                "下次启动「启动.command」时，该会话的记忆会被移到这里，不会永久删除。\n\n"
                "恢复方法：\n"
                "  1) 把本文件夹里对应会话的 .md 文件移回\n"
                "     内部零件/reme-workspace/daily/ 下对应的日期文件夹；\n"
                "  2) 在「会话名清单.txt」里把会话名加回去。\n"
                "==========\n"
            )


if __name__ == "__main__":
    main()

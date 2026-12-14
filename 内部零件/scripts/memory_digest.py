#!/usr/bin/env python3
"""Opt-in draft of a memory digest. Read-only by default.

The proxy stores raw conversation turns. This script asks the LOCAL model to
extract durable facts from them and writes a candidate file for you to read.
It never writes into the memory store unless --apply is given explicitly.

Usage:
  python3 memory_digest.py                       # draft only, prints the path
  python3 memory_digest.py --days 14 --batch 6   # larger window, smaller batches
  python3 memory_digest.py --apply --session 写作 # after you have read the draft

No dependencies. Reads localhost:8081 (override with DIGEST_ENDPOINT) and the
memory files under 内部零件/reme-workspace/daily/.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

import config_loader as cfg
ROOT = cfg.PROJECT
X = cfg.path("目录.内部零件")
MEM = cfg.path("目录.记忆库")
# Overrides let this be tested against a copy of the memory store.
DAILY = Path(os.environ.get("DIGEST_DAILY_DIR", str(MEM / "daily")))
DIGESTS = Path(os.environ.get("DIGEST_DIGESTS_DIR", str(MEM / "digest")))
ENDPOINT = os.environ.get("DIGEST_ENDPOINT", cfg.url("主模型", "/v1/chat/completions"))
MODEL = cfg.get("模型.Agent用alias")
DATE_DIR = re.compile(r"^\d{4}-\d{2}-\d{2}$")

SYSTEM = (
    "你在整理一个人的长期记忆草稿。输入是若干段过去对话的原文。"
    "只提取值得长期保留的事实、偏好、决定和说法变化，每条一行，以“- ”开头。"
    "若同一件事前后说法不同，写出较晚的说法并注明“后来改为”。"
    "不要解释，不要评论，不要编造输入里没有的信息。"
    "如果没有任何值得保留的内容，只输出：无"
)


def collect(days: int, limit: int) -> list[Path]:
    cutoff = datetime.now() - timedelta(days=days)
    out: list[Path] = []
    for day_dir in sorted(DAILY.iterdir(), reverse=True) if DAILY.is_dir() else []:
        if not day_dir.is_dir() or not DATE_DIR.match(day_dir.name):
            continue
        try:
            if datetime.strptime(day_dir.name, "%Y-%m-%d") < cutoff:
                continue
        except ValueError:
            continue
        for f in sorted(day_dir.glob("*.md"), reverse=True):
            try:
                if "# AI 整理" in f.read_text(encoding="utf-8"):
                    continue  # already a digest, don't re-digest it
            except OSError:
                continue
            out.append(f)
    return out[:limit]


def ask(batch: list[Path]) -> tuple[str, str]:
    parts = []
    for f in batch:
        try:
            text = f.read_text(encoding="utf-8").strip()[:1500]
        except OSError:
            continue
        parts.append(f"【{f.name}】\n{text}")
    body = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": "\n\n".join(parts)[:14000]},
        ],
        "temperature": 0.2,
        "max_tokens": 2048,
        "stream": False,
    }
    req = urllib.request.Request(
        ENDPOINT, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=600) as r:
        data = json.loads(r.read())
    msg = data.get("choices", [{}])[0].get("message", {})
    return str(msg.get("content") or "").strip(), str(msg.get("reasoning_content") or "")[:200]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=int(cfg.get("摘要.默认天数")), help="how many days back to read")
    ap.add_argument("--limit", type=int, default=int(cfg.get("摘要.默认文件数")), help="max number of turn files")
    ap.add_argument("--batch", type=int, default=int(cfg.get("摘要.每批段数")), help="turns per model call")
    ap.add_argument("--apply", action="store_true", help="write the reviewed draft into the memory store")
    ap.add_argument("--session", default="", help="session name required with --apply")
    args = ap.parse_args()

    if args.apply and not re.fullmatch(r"[\w\u4e00-\u9fff_-]+", args.session):
        print("错误：--apply 必须给出合法的 --session 名字（不能含 / 或空格）", file=sys.stderr)
        sys.exit(2)

    files = collect(args.days, args.limit)
    if not files:
        print("没有可整理的对话原文。")
        return

    sections: list[str] = []
    for i in range(0, len(files), args.batch):
        batch = files[i:i + args.batch]
        print(f"整理第 {i // args.batch + 1} 批（{len(batch)} 段）…", flush=True)
        try:
            answer, _ = ask(batch)
        except Exception as e:
            print(f"  失败：{type(e).__name__}: {e}（跳过这一批）", file=sys.stderr)
            continue
        if answer and answer != "无":
            sections.append(f"## 第 {i // args.batch + 1} 批\n\n{answer}\n")

    if not sections:
        print("模型没有提取出值得保留的内容。")
        return

    stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
    body = (
        f"# AI 整理 {stamp}\n\n"
        "以下内容是本地模型从对话原文中抽取的草稿，可能有误。请人工核对后再采用。\n\n"
        + "\n".join(sections)
    )
    DIGESTS.mkdir(parents=True, exist_ok=True)
    draft = DIGESTS / f"候选-{stamp}.md"
    draft.write_text(body, encoding="utf-8")
    print(f"\n草稿已写入：{draft}\n请先读一遍。它还没有进入记忆库。")

    if args.apply:
        safe = re.sub(r"[^\w\u4e00-\u9fff_-]", "-", args.session)[:40]
        target = DAILY / datetime.now().strftime("%Y-%m-%d") / f"{safe}--digest-{stamp}.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
        print(f"已采用（写入会话 [{args.session}] 的记忆）：{target}")
        print("下次该会话提问时即可检索到；ReMe 的文件监听会在几秒内建好索引。")


if __name__ == "__main__":
    main()

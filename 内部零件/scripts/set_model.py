#!/usr/bin/env python3
"""Switch the active model profile in config.json.

Usage:
  python3 set_model.py              -> list profiles and current selection
  python3 set_model.py 14B强力       -> switch to that profile
  python3 set_model.py 9B日常        -> switch back

Only writes the 模型.当前模型 field; all other config stays untouched.
"""
import json
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
import config_loader as cfg

profiles = cfg.get("模型.档案", {})
if not isinstance(profiles, dict) or not profiles:
    print("错误：config.json 里没有 模型.档案 段。")
    sys.exit(1)

current = cfg.get("模型.当前模型", "")

if len(sys.argv) < 2:
    print("当前模型：" + str(current))
    print("可选档案：" + "、".join(profiles.keys()))
    sys.exit(0)

target = sys.argv[1]
if target not in profiles:
    print(f"错误：没有名为「{target}」的档案。可选：{'、'.join(profiles.keys())}")
    sys.exit(1)

# Read fresh from disk (cfg._cfg may be stale) and write back with indent.
data = json.loads(cfg.CONFIG_PATH.read_text(encoding="utf-8"))
data.setdefault("模型", {})["当前模型"] = target
cfg.CONFIG_PATH.write_text(
    json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"已切换到：{target}")
p = profiles[target]
print(f"  模型文件：{p.get('主模型文件')}")
print(f"  日常alias：{p.get('日常档alias')}")

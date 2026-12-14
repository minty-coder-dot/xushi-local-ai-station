#!/usr/bin/env python3
"""Emit shell-safe KEY=VALUE lines from config.json for .command scripts.

Usage in zsh:  eval "$(python3 config_env.py)"
Only emits values the shell scripts need. All values are single-quoted with
embedded single quotes escaped, so eval is safe.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config_loader as cfg


def sh(s):
    return "'" + str(s).replace("'", "'\\''") + "'"


lines = {
    "CFG_ROOT": cfg.PROJECT,
    "CFG_X": cfg.path("目录.内部零件"),
    "CFG_MODELS": cfg.path("目录.模型"),
    "CFG_RUNTIME": cfg.path("目录.运行时"),
    "CFG_MEMORY": cfg.path("目录.记忆库"),
    "CFG_LOGS": cfg.path("目录.日志"),
    "CFG_VERSION": cfg.get("版本.当前"),
    "CFG_PORT_MAIN": cfg.port("主模型"),
    "CFG_PORT_EMBED": cfg.port("语义检索"),
    "CFG_PORT_REME": cfg.port("记忆服务"),
    "CFG_PORT_PROXY": cfg.port("带记忆入口"),
    "CFG_HOST": cfg.host(),
    "CFG_MODEL_FILE": cfg.get("模型.主模型文件"),
    "CFG_EMBED_FILE": cfg.get("模型.向量模型文件"),
    "CFG_ALIAS_DAY": cfg.get("模型.日常档alias"),
    "CFG_ALIAS_THINK": cfg.get("模型.思考档alias"),
    "CFG_ALIAS_EMBED": cfg.get("模型.向量alias"),
    "CFG_CTX": cfg.get("推理.上下文"),
    "CFG_NGL": cfg.get("推理.GPU层数"),
    "CFG_CACHE_RAM": cfg.get("推理.缓存RAM_MB"),
    "CFG_SLEEP": cfg.get("推理.空闲休眠秒"),
}
for k, v in lines.items():
    print(f"{k}={sh(v)}")
# Sampling params for both modes
for mode in ("日常档", "思考档"):
    prefix = "CFG_DAY" if mode == "日常档" else "CFG_THINK"
    for pname in ("temp", "top_p", "top_k", "min_p", "presence_penalty", "repeat_penalty", "n_predict"):
        v = cfg.get(f"推理.{mode}.{pname}")
        if v is not None:
            print(f"{prefix}_{pname.upper()}={sh(v)}")

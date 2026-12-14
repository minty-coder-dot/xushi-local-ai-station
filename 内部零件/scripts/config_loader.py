"""Shared config loader. Every Python script imports this instead of hardcoding.

Locates the project root from __file__ (works from any script location,
including the .app bundle's Resources copy), loads 内部零件/config.json, and
exposes typed getters with hardcoded fallbacks so a broken/missing config
never crashes the whole stack.

Environment variables can override any value for tests (see override()).
"""
import json
import os
from pathlib import Path

# Locate project root from this file's location. Two layouts are supported:
#   scripts/config_loader.py            -> parent x3 = 虚室
#   <app>.app/Contents/Resources/...    -> parent x4 = 虚室
# The bundle copy lives in Resources so an unsigned app can read its own files.
_here = Path(__file__).resolve()
if _here.parent.name == "scripts":
    PROJECT = _here.parent.parent.parent
else:
    PROJECT = _here.parent.parent.parent.parent
X = PROJECT / "内部零件"
CONFIG_PATH = X / "config.json"

DEFAULTS = {
    "端口": {"主模型": 8081, "语义检索": 8090, "记忆服务": 2333, "带记忆入口": 8082},
    "主机": "127.0.0.1",
    "目录": {
        "内部零件": "内部零件", "模型": "内部零件/models",
        "运行时": "内部零件/runtime/llama-b13002",
        "记忆库": "内部零件/reme-workspace", "日志": "内部零件/logs",
        "Agent工作区": "内部零件/agent_workspace", "回收站": "内部零件/回收站",
        "会话清单": "会话名清单.txt",
    },
    "模型": {
        "当前模型": "9B日常",
        "档案": {
            "9B日常": {"主模型文件": "Qwen3.5-9B-Q4_K_M.gguf",
                     "日常档alias": "qwen3.5-9b-q4",
                     "思考档alias": "qwen3.5-9b-thinking",
                     "Agent用alias": "qwen3.5-9b-q4"},
            "14B强力": {"主模型文件": "Qwen3-14B-Q4_K_M.gguf",
                      "日常档alias": "qwen3-14b",
                      "思考档alias": "qwen3-14b-thinking",
                      "Agent用alias": "qwen3-14b"},
            "9B智能体": {"主模型文件": "MiMo-V2.6-Distill-Qwen-9B-Q4_K_M.gguf",
                       "日常档alias": "mimo-9b-agent",
                       "思考档alias": "mimo-9b-agent-thinking",
                       "Agent用alias": "mimo-9b-agent"},
        },
        "向量模型文件": "bge-small-zh-v1.5-q8_0.gguf",
        "向量alias": "bge-small-zh",
    },
    "推理": {
        "上下文": 16384, "GPU层数": 99, "缓存RAM_MB": 1024, "空闲休眠秒": 300,
        "日常档": {"temp": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0,
                 "presence_penalty": 1.5, "repeat_penalty": 1.0},
        "思考档": {"temp": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0,
                 "presence_penalty": 1.5, "repeat_penalty": 1.0, "n_predict": 2048},
    },
    "记忆": {"提示词预算": 8192, "回复预留": 4096, "记忆字符上限": 3000,
             "记忆条数": 3, "上游超时秒": 600},
    "Agent": {"框架": "native-tools", "宽档": False, "步数上限": 12,
              "单步超时秒": 30, "输出字符上限": 2500, "历史字符上限": 14000,
              "停机暗号": "COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"},
    "摘要": {"默认天数": 7, "默认文件数": 40, "每批段数": 8},
}


def _load():
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


_cfg = _load()


def _deep_get(obj, dotted, default):
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


# These four keys live inside the active model profile. Downstream scripts
# ask for e.g. 模型.Agent用alias; we transparently redirect to
# 模型.档案.<当前模型>.Agent用alias so no caller needs to know about profiles.
_MODEL_KEYS = ("主模型文件", "日常档alias", "思考档alias", "Agent用alias")


def get(dotted, default=None):
    """Get a config value by dotted key, e.g. get('端口.主模型').
    Falls back to DEFAULTS, then to the explicit default argument.
    Env override: CONFIG_<PATH> with dots->underscores, e.g.
    CONFIG_端口_主模型=9999 (rarely needed, mostly for tests).
    """
    if dotted.startswith("模型."):
        leaf = dotted[len("模型."):]
        if leaf in _MODEL_KEYS:
            current = _deep_get(_cfg, "模型.当前模型", _MISSING)
            if current is _MISSING:
                current = _deep_get(DEFAULTS, "模型.当前模型", "9B日常")
            dotted = f"模型.档案.{current}.{leaf}"
    val = _deep_get(_cfg, dotted, _MISSING)
    if val is _MISSING:
        val = _deep_get(DEFAULTS, dotted, _MISSING)
    if val is _MISSING:
        return default
    env_key = "CONFIG_" + dotted.replace(".", "_")
    if env_key in os.environ:
        raw = os.environ[env_key]
        if isinstance(val, bool):
            return raw.lower() in ("1", "true", "yes")
        if isinstance(val, int):
            try:
                return int(raw)
            except ValueError:
                return val
        return raw
    return val


class _Missing:
    pass


_MISSING = _Missing()


def path(dotted):
    """Resolve a 目录.* value to an absolute Path under the project root."""
    rel = get(dotted, "")
    p = Path(rel)
    return p if p.is_absolute() else PROJECT / p


def port(name):
    return int(get(f"端口.{name}"))


def host():
    return str(get("主机"))


def url(name, suffix=""):
    return f"http://{host()}:{port(name)}{suffix}"


if __name__ == "__main__":
    print("项目根:", PROJECT)
    print("配置文件:", CONFIG_PATH, "存在" if CONFIG_PATH.exists() else "缺失(用默认值)")
    for k in ["端口.主模型", "端口.带记忆入口", "模型.主模型文件", "推理.上下文",
              "Agent.步数上限", "记忆.提示词预算", "摘要.每批段数"]:
        print(f"  {k} = {get(k)}")

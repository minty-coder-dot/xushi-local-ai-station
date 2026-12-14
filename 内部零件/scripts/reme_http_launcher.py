#!/usr/bin/env python3
"""Start ReMe as a local HTTP service without storing credentials in files."""
import json
import os
import sys

import config_loader as cfg
# ReMe lives inside the deployment so the whole thing is one folder.
DEFAULT_REME = str(cfg.path("目录.内部零件") / "venv-reme" / "bin" / "reme")
# Overrides exist so the stack can be exercised on spare ports during tests.
WORKSPACE = os.environ.get("REME_WORKSPACE", str(cfg.path("目录.记忆库")))
PORT = os.environ.get("REME_PORT", str(cfg.port("记忆服务")))

env = os.environ.copy()
raw_cfg = env.get("CODEBUDDY_MCP_CONFIG")
if raw_cfg:
    try:
        reme_cfg = json.loads(raw_cfg).get("mcpServers", {}).get("reme", {})
        reme_env = reme_cfg.get("env", {})
        for key in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL_NAME", "REME_DISABLE_LOGURU"):
            if key in reme_env and key not in env:
                env[key] = reme_env[key]
    except Exception:
        pass
# The in-deployment copy wins. An MCP config or the old session directory is
# only consulted when the in-deployment program is missing.
candidates = [DEFAULT_REME]
if raw_cfg:
    try:
        candidates.append(json.loads(raw_cfg).get("mcpServers", {}).get("reme", {}).get("command"))
    except Exception:
        pass
reme_bin = next((c for c in candidates if c and os.path.isfile(c)), DEFAULT_REME)

# Fallback for Finder double-click: read 内部零件/reme.env if present.
env_file = str(cfg.path("目录.内部零件") / "reme.env")
if os.path.isfile(env_file):
    with open(env_file, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in env:
                env[key] = value

# Remove the parent MCP config so ReMe does not try to connect to an empty MCP command.
env.pop("CODEBUDDY_MCP_CONFIG", None)

required = ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL_NAME")
missing = [key for key in required if not env.get(key)]
if missing:
    print("ERROR: missing environment variables: " + ", ".join(missing), file=sys.stderr)
    print("Set them in this terminal before starting ReMe HTTP service.", file=sys.stderr)
    sys.exit(1)

args = [
    reme_bin,
    "start",
    "service.backend=http",
    f"service.port={PORT}",
    "service.web_enabled=false",
    "service.mcp_enabled=false",
    "enable_logo=false",
    f"workspace_dir={WORKSPACE}",
]

# Optional local embedding config (bge-small-zh via llama.cpp on :8090).
# Set REME_USE_EMBEDDING=1 to enable semantic search alongside BM25.
if env.get("REME_USE_EMBEDDING") == "1":
    cfg = os.environ.get(
        "REME_EMBED_CFG",
        str(cfg.path("目录.内部零件") / "reme-embedding.yaml"),
    )
    args.append(f"config={cfg}")

os.execve(reme_bin, args, env)

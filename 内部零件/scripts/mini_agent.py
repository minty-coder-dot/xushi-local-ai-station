#!/usr/bin/env python3
"""A tiny bash-only agent, inspired by mini-swe-agent, with a workspace jail.

The model can only act inside 内部零件/agent_workspace/. Everything it does
is a shell command; every command passes through a guard before execution.
No third-party dependencies -- talks to the local llama.cpp OpenAI endpoint
with urllib only.

Honest limits of the guard: it is a string-level allowlist, not an OS sandbox.
It is far tighter than the old blacklist (no variables, pipes, network tools,
interpreters other than `python3 file.py`), but a script the model writes and
runs can still read files the user can read. sandbox-exec was attempted and
refused by this macOS, so there is no second, system-level layer.

Usage: python3 mini_agent.py "任务描述"
"""
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import urllib.error
import urllib.request

# ---- config ---------------------------------------------------------------
import config_loader as cfg
ROOT = cfg.PROJECT
X = cfg.path("目录.内部零件")
WORKSPACE = cfg.path("目录.Agent工作区")
ENDPOINT = os.environ.get("AGENT_ENDPOINT", cfg.url("主模型", "/v1/chat/completions"))
MODEL = cfg.get("模型.Agent用alias")
STEP_LIMIT = int(cfg.get("Agent.步数上限"))
TIMEOUT = int(cfg.get("Agent.单步超时秒"))
MAX_OUTPUT = int(cfg.get("Agent.输出字符上限"))
MAX_HISTORY_CHARS = int(cfg.get("Agent.历史字符上限"))
DONE = cfg.get("Agent.停机暗号")
TRAJ_PATH = os.environ.get(
    "AGENT_TRAJ_PATH", str(cfg.path("目录.日志") / "agent_last_run.json"))

SYSTEM = """你是一个只能在自己的小房间里工作的助手。
你可以执行 bash 命令来建文件、写脚本、查看文件、运行程序。

【严格格式】每次回复必须包含且只包含一个 bash 代码块：
先写一小段 THOUGHT 说明你要做什么，然后：
```bash
你的命令
```
不要写代码块之外的大段文字。

【结束任务】当你完成后，单独输出这个命令（不要和其他命令合并）：
```bash
echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT
```

【重要限制】违反任一条，命令都会被拒绝
- 你只能操作当前目录（你的房间）里的文件，用相对路径。
- 禁止绝对路径（/ 开头）、~、..。
- 只能使用这些命令：ls cat pwd echo mkdir touch cp mv head tail wc grep sort uniq tr cut sed rm find python3 git diff date
- 不能用 | 管道、; 分号、$ 变量、反引号。多条命令之间用 && 连接。
- 不能联网，没有 curl/wget，git 只能本地使用。
- python3 只能运行房间里的 .py 文件：先建文件，再 `python3 文件.py`。
- 写多行文件用这种固定写法（结束标记必须顶格单独一行）：
cat <<'EOF' > 文件名
第一行
第二行
EOF
- rm 不能带 -r。
- 每次命令都是独立执行的，之前的 cd 不会保留；需要时用 `cd 子目录 && 命令`。
- macOS 上改文件用 `sed -i ''`，不要用 `sed -i`。
"""

# ---- guard: the jail ------------------------------------------------------
ALLOWED = {
    "ls", "cat", "pwd", "echo", "mkdir", "touch", "cp", "mv", "head", "tail",
    "wc", "grep", "sort", "uniq", "tr", "cut", "sed", "rm", "find", "python3",
    "git", "diff", "date", "cd",
}
# Local-only git. No clone/pull/push/fetch: the agent has no network.
GIT_SAFE = {"init", "status", "log", "diff", "add", "commit", "show", "branch",
            "checkout", "restore", "stash"}
# Shell syntax the guard does not parse: substitution, pipes, separators.
UNSAFE_SYNTAX = re.compile(r"[|;`$\r\n]|>\(|<\(")
HEREDOC = re.compile(
    r"^(?P<head>cat)\s+<<-?\s*(?P<q>['\"])(?P<tag>[A-Za-z_][A-Za-z0-9_]*)(?P=q)\s*"
    r"(?P<red>>>?)\s*(?P<target>[^\s<>]+)\s*\n(?P<body>.*?)\n(?P=tag)\s*$",
    re.S,
)
PARENT_DIR = re.compile(r"(^|/)\.\.(/|$)")


class ContextOverflow(Exception):
    """llama-server rejected the request because the prompt no longer fits."""


def check_path(token: str) -> str | None:
    """Return a reason if the token points outside the workspace, else None."""
    if token.startswith(("/", "~")):
        return f"绝对路径或 ~ 被拒绝：{token[:40]}"
    if PARENT_DIR.search(token):
        return f"路径越界（..）被拒绝：{token[:40]}"
    return None


def check_segment(seg: list[str]) -> str | None:
    """Validate one `&&`-free piece of the command. Return a reason or None."""
    args: list[str] = []
    i = 0
    while i < len(seg):
        tok = seg[i]
        if tok in (">", ">>"):
            if i + 1 >= len(seg):
                return "重定向缺少目标文件"
            reason = check_path(seg[i + 1])
            if reason:
                return reason
            i += 2
            continue
        if tok.startswith(">"):
            reason = check_path(tok.lstrip(">"))
            if reason:
                return reason
            i += 1
            continue
        if tok.startswith("<"):
            return "输入重定向或 heredoc 写法不被允许（多行文件只能用 cat <<'EOF' > 文件名）"
        args.append(tok)
        i += 1
    if not args:
        return "空命令段"
    cmd = args[0]
    if cmd not in ALLOWED:
        return f"命令不在白名单内：{cmd[:30]}"
    rest = args[1:]
    if cmd == "git":
        if not rest or rest[0] not in GIT_SAFE:
            return "git 只允许本地操作（init/status/log/diff/add/commit/show/branch/checkout/restore/stash），不联网"
        return None
    if cmd == "python3":
        files = [a for a in rest if not a.startswith("-")]
        flags = [a for a in rest if a.startswith("-")]
        if flags or len(files) != 1 or not files[0].endswith(".py"):
            return "python3 只能运行房间里的一个 .py 文件（不带任何选项，不能用 -c/-m）"
        return check_path(files[0])
    if cmd == "find":
        for a in rest:
            if a.startswith(("-exec", "-ok", "-delete", "-fprint")):
                return "find 不允许 -exec/-ok/-delete/-fprint"
    if cmd == "rm":
        for a in rest:
            if a.startswith("-") and re.search(r"[rR]", a):
                return "rm 不允许 -r/-R"
    if cmd == "echo":
        return None  # echo only prints; its redirect target was checked above
    # Every remaining argument that is not an option must be a relative path.
    for a in rest:
        if a.startswith("-"):
            continue
        reason = check_path(a)
        if reason:
            return reason
    return None


def guard(command: str) -> tuple[bool, str]:
    """Return (allowed, reason)."""
    cmd = command.strip()
    if not cmd:
        return False, "空命令"
    if cmd == "echo " + DONE:
        return True, "done"

    heredoc = HEREDOC.match(cmd)
    if heredoc:
        # Body is data with a quoted delimiter, so the shell never expands it.
        # Only the one-line head is command syntax and needs parsing.
        head = f"{heredoc.group('head')} {heredoc.group('red')} {heredoc.group('target')}"
        syntax_text = head
    else:
        if "<<" in cmd:
            return False, "heredoc 只支持 cat <<'EOF' > 文件名 这一种写法"
        head = cmd
        syntax_text = cmd
    if UNSAFE_SYNTAX.search(syntax_text):
        return False, "包含不允许的语法：| 管道、; 分号、$ 变量、反引号、换行"
    # A lone `&` backgrounds a command; only `&&` chains are supported.
    if "&" in re.sub(r"&&", "", syntax_text):
        return False, "单独的 & 不被允许，多条命令用 && 连接"

    segments = [s.strip() for s in re.split(r"&&", head)]
    for seg_text in segments:
        if not seg_text:
            return False, "&& 两侧必须有命令"
        try:
            tokens = shlex.split(seg_text)
        except ValueError as exc:
            return False, f"无法解析的命令（引号不配对？）：{exc}"
        reason = check_segment(tokens)
        if reason:
            return False, reason
    return True, "ok"


def parse_action(text: str) -> str | None:
    """Extract the single bash command from the model reply."""
    blocks = re.findall(r"```(?:bash|sh|mswea_bash_command)?\s*\n(.*?)```", text, re.DOTALL)
    if not blocks:
        return None
    return blocks[0].strip()


def clip(s: str) -> str:
    if len(s) <= MAX_OUTPUT:
        return s
    half = MAX_OUTPUT // 2
    return f"{s[:half]}\n... 中间省略 {len(s) - MAX_OUTPUT} 字符 ...\n{s[-half:]}"


# ---- model call -----------------------------------------------------------
def ask(messages: list[dict]) -> str:
    payload = json.dumps({
        "model": MODEL,
        "messages": messages,
        "temperature": 0.3,
        "max_tokens": 1024,
        "stream": False,
    }).encode()
    req = urllib.request.Request(ENDPOINT, data=payload,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code == 400:
            raise ContextOverflow() from e
        return f"模型调用失败：HTTP {e.code}。请先启动本地 AI（启动.command）。"
    except (urllib.error.URLError, TimeoutError) as e:
        return f"模型调用失败：{e}。请先启动本地 AI（启动.command）。"
    return data.get("choices", [{}])[0].get("message", {}).get("content", "")


# ---- history trimming -------------------------------------------------------
def history_chars(messages: list[dict]) -> int:
    return sum(len(str(m.get("content", ""))) for m in messages)


def shrink_oldest_output(messages: list[dict]) -> bool:
    """Drop the output body of the oldest not-yet-shrunk step. Keep the command."""
    for m in messages[2:]:
        if m.get("role") != "user" or "[早期输出已省略" in m.get("content", ""):
            continue
        first_line = m["content"].split("\n", 1)[0]
        m["content"] = f"{first_line}\n[早期输出已省略]\n\n继续下一步，或完成后输出停机命令。"
        return True
    return False


def fit_history(messages: list[dict], limit: int) -> None:
    while history_chars(messages) > limit and shrink_oldest_output(messages):
        pass


# ---- execution ------------------------------------------------------------
def run(command: str) -> dict:
    allowed, reason = guard(command)
    if not allowed:
        return {"out": f"[沙箱拒绝] {reason}", "code": -1}
    if reason == "done":
        return {"out": DONE, "code": 0}
    try:
        # Clear the environment even in narrow mode. Otherwise a stray
        # DOCS_TOOL_UNLOCKED (or any key) inherited from the launching shell
        # would defeat docs_tool.py's path boundary. Match agent_v2's policy.
        keep = ("PATH", "SDKROOT", "CPATH", "LIBRARY_PATH", "LC_CTYPE",
                "__CF_USER_TEXT_ENCODING")
        clean = {k: os.environ[k] for k in keep if k in os.environ}
        clean["HOME"] = str(WORKSPACE)
        p = subprocess.Popen(
            command, shell=True, text=True, cwd=WORKSPACE, env=clean,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            encoding="utf-8", errors="replace", start_new_session=True,
        )
        try:
            out, _ = p.communicate(timeout=TIMEOUT)
            code = p.returncode
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            out, _ = p.communicate()
            out += f"\n[超时] 命令超过 {TIMEOUT} 秒已终止。"
            code = -1
        return {"out": clip(out), "code": code}
    except Exception as e:
        return {"out": f"执行出错：{e}", "code": -1}


# ---- main loop ------------------------------------------------------------
def main() -> None:
    task = " ".join(sys.argv[1:]).strip() or "在房间里创建一个 hello.txt 文件，内容是你好世界"
    os.makedirs(WORKSPACE, exist_ok=True)
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"任务：{task}\n\n当前目录：{WORKSPACE}\n开始吧。"},
    ]
    traj = []
    limit = MAX_HISTORY_CHARS
    print(f"任务：{task}")
    print(f"沙箱：{WORKSPACE}\n")

    for step in range(1, STEP_LIMIT + 1):
        print(f"--- 第 {step} 步 ---")
        try:
            reply = ask(messages)
        except ContextOverflow:
            # Should not happen while trimming works; shrink harder and retry once.
            limit = max(2000, limit // 2)
            fit_history(messages, limit)
            print("上下文过长，已压缩早期步骤，重试。")
            try:
                reply = ask(messages)
            except ContextOverflow:
                print("上下文仍然过长，Agent 停止。")
                break
        print(f"模型：{clip(reply)[:400]}")

        action = parse_action(reply)
        if not action:
            messages.append({"role": "assistant", "content": reply})
            messages.append({"role": "user", "content":
                "格式错误：你的回复里必须有一个 ```bash 代码块，里面是一条命令。请重试。"})
            continue

        result = run(action)
        print(f"执行 [{action}] -> code={result['code']}")
        print(f"输出：{clip(result['out'])[:300]}\n")

        traj.append({"step": step, "thought": reply, "action": action, **result})
        if result["out"].strip().startswith(DONE):
            print("任务完成，Agent 已停止。")
            break

        messages.append({"role": "assistant", "content": reply})
        messages.append({"role": "user", "content":
            f"命令：{action}\n命令返回码：{result['code']}\n输出：\n{result['out']}\n\n继续下一步，或完成后输出停机命令。"})
        fit_history(messages, limit)
    else:
        print(f"达到 {STEP_LIMIT} 步上限，Agent 停止。")

    os.makedirs(os.path.dirname(TRAJ_PATH), exist_ok=True)
    with open(TRAJ_PATH, "w", encoding="utf-8") as f:
        json.dump({"task": task, "trajectory": traj}, f, ensure_ascii=False, indent=2)
    print(f"轨迹已保存：{TRAJ_PATH}")


if __name__ == "__main__":
    main()

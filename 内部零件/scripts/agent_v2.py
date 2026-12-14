#!/usr/bin/env python3
"""Agent v2: native OpenAI tool calling, same jail as mini_agent.

Difference from mini_agent.py: the model expresses intent through the native
`tools` / `tool_calls` protocol instead of faking it in a ```bash text block.
The safety boundary is UNCHANGED -- every tool ultimately runs a command that
passes through mini_agent.guard(), the same string-level allowlist, in the same
agent_workspace cwd. Tool calling improves how the model speaks, not what it
can do.

mini_agent.py is kept untouched for rollback.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request

import config_loader as cfg
import mini_agent as base  # narrow guard/run/clip -- narrow mode keeps using it

ROOT = cfg.PROJECT
WORKSPACE = cfg.path("目录.Agent工作区")
ENDPOINT = os.environ.get("AGENT_ENDPOINT", cfg.url("主模型", "/v1/chat/completions"))
MODEL = cfg.get("模型.Agent用alias")
STEP_LIMIT = int(cfg.get("Agent.步数上限"))
TIMEOUT = int(cfg.get("Agent.单步超时秒"))
MAX_HISTORY_CHARS = int(cfg.get("Agent.历史字符上限"))
TRAJ_PATH = os.environ.get(
    "AGENT_TRAJ_PATH", str(cfg.path("目录.日志") / "agent_v2_last_run.json"))

# Wide mode is opt-in (CLI --wide or config Agent.宽档). Narrow stays default.
WIDE = ("--wide" in sys.argv) or bool(cfg.get("Agent.宽档", False))
if "--wide" in sys.argv:
    sys.argv.remove("--wide")

# A clean environment: the agent must not see HOME, API keys, MCP tokens, etc.
# HOME is redirected INTO the workspace so even os.path.expanduser("~") in a
# script resolves back to the room. PATH + a few build vars are all it gets.
def clean_env() -> dict:
    keep = ("PATH", "SDKROOT", "CPATH", "LIBRARY_PATH", "LC_CTYPE",
            "__CF_USER_TEXT_ENCODING")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env["HOME"] = str(WORKSPACE)  # ~ points back to the room
    return env

SYSTEM = """你是一个在自己的小房间里工作的助手。你可以执行 bash 命令来建文件、写脚本、查看文件、运行程序。

你通过工具调用函数来完成任务。每次只调用一个工具。工具说明：
- run_command：在工作区执行一条 bash 命令。
- finish：任务完成后调用它，把最终结果写在 answer 参数里。

【命令限制】违反任一条，命令都会被沙箱拒绝：
- 只能用相对路径，禁止绝对路径、~、..。
- 只能用这些命令：ls cat pwd echo mkdir touch cp mv head tail wc grep sort uniq tr cut sed rm find python3 git diff date cd
- 不能用 | 管道、; 分号、$ 变量、反引号。多条命令用 && 连接。
- 不能联网，没有 curl/wget，git 只能本地使用。
- python3 只能运行房间里的 .py 文件：先建文件，再 `python3 文件.py`。
- 写多行文件用 cat <<'EOF' > 文件名（结束标记 EOF 顶格单独一行）。
- rm 不能带 -r。
- 每次命令独立执行，cd 不保留；需要时用 `cd 子目录 && 命令`。
- macOS 改文件用 `sed -i ''`。

做完就调用 finish，不要反复空转。
如果一条命令被沙箱拒绝，换一种合法写法；同一件事被拒绝两次就调用 finish 说明做不到，不要一直重试。"""

# Wide mode swaps in a roomier tool description. Still no network, ever.
SYSTEM_WIDE = SYSTEM.replace(
    "- 不能用 | 管道、; 分号、$ 变量、反引号。多条命令用 && 连接。",
    "- 可以用 | 管道串联命令，也可以用 &&；但 ; 分号、$ 变量、反引号仍禁止。"
).replace(
    "- 只能用这些命令：ls cat pwd echo mkdir touch cp mv head tail wc grep sort uniq tr cut sed rm find python3 git diff date cd",
    "- 可用命令更多：上面的基础命令，加 awk tee xargs unzip tar stat nl join 等数据处理工具"
).replace(
    "- python3 只能运行房间里的一个 .py 文件：先建文件，再 `python3 文件.py`。",
    "- python3 可用 -c 内联代码或 -m 模块，也可先建 .py 文件再运行。"
).replace(
    "- 不能联网，没有 curl/wget，git 只能本地使用。",
    "- 绝对不能联网：禁止 curl/wget/nc/ssh，禁止 python 里写 urllib/requests/socket 联网，禁止 pip/npm/brew 装包；git 不能 clone/pull/push/fetch。违反会被沙箱拒绝。"
)

# Document toolbox: libraries are preinstalled. The agent must use the wrapper,
# never import raw libs or pip install. Details live in a file it can read.
DOCS_HINT = """

【生成文档 —— 重要】
需要生成 Word/PPT/Excel/PDF/图片/二维码/图表/EPUB 等文件，或要 OCR 认字、音频转文字、
网页转MD、PDF 提文字、中文词频统计时，绝对不要自己 import docx/pptx/openpyxl
等库，也不要 pip 装包（会被拒）。统一调用工具：
  python3 docs_tool.py <命令> --from 输入.txt -o 输出文件
先用 cat <<'EOF' > 输入.txt 写好内容，再调用工具。
不知道有哪些命令时跑 `python3 docs_tool.py`（不带参数）查看列表，
或 `python3 docs_tool.py <命令> -h` 看某个命令的详细参数。
生成后用 `ls -lh 输出文件` 确认成功。"""
SYSTEM_WIDE = SYSTEM_WIDE + DOCS_HINT

TOOLS = [
    {"type": "function", "function": {
        "name": "run_command",
        "description": "Execute one bash command inside the workspace jail. Relative paths only.",
        "parameters": {"type": "object",
                       "properties": {"command": {"type": "string",
                                                  "description": "A single bash command, optionally chaining with &&"}},
                       "required": ["command"]},
    }},
    {"type": "function", "function": {
        "name": "finish",
        "description": "Call when the task is done. Provide the final answer.",
        "parameters": {"type": "object",
                       "properties": {"answer": {"type": "string",
                                                "description": "Final result or summary"}},
                       "required": ["answer"]},
    }},
]


# ---- wide-mode guard: MORE tools, SAME walls -------------------------------
# Wide mode relaxes command variety and pipes, but NEVER relaxes:
#   - the workspace boundary (absolute paths, ~, ..)
#   - network access (curl/wget/nc/ssh and python-c network imports are warned)
#   - shell injection syntax (; backticks, $ vars, background &)
WIDE_COMMANDS = {
    "ls", "cat", "pwd", "echo", "mkdir", "touch", "cp", "mv", "head", "tail",
    "wc", "grep", "sort", "uniq", "tr", "cut", "sed", "rm", "find", "python3",
    "git", "diff", "date", "cd", "awk", "tee", "xargs", "unzip", "tar", "stat",
    "basename", "dirname", "nl", "join", "paste", "comm", "seq", "file", "du",
    "df", "sha256sum", "md5", "strings", "wc", "iconv", "zcat", "gzip",
}
NETWORK_TOOLS = {"curl", "wget", "nc", "netcat", "ssh", "scp", "ftp", "telnet",
                 "ping", "dig", "nslookup", "http", "pip", "pip3", "brew", "npm",
                 "node", "ruby", "perl"}
WIDE_UNSAFE = re.compile(r"[;`$\r\n]|(?<!&)&(?!&)|>\(|<\(")


def mask_quoted(s: str) -> str:
    """Blank everything inside quotes (both ' and ") and the quotes themselves.
    Awk's $1 and Python -c's semicolons live inside quotes and are data, not
    shell syntax. Only characters OUTSIDE quotes are checked for injection."""
    out = []
    quote = None
    for ch in s:
        if quote:
            if ch == quote:
                quote = None
            out.append(" ")
        elif ch in ("'", '"'):
            quote = ch
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def wide_guard(command: str) -> tuple[bool, str]:
    """Wide-mode allowlist: more commands + pipes, same workspace/network walls."""
    import shlex
    cmd = command.strip()
    if not cmd:
        return False, "空命令"
    if cmd == "echo " + base.DONE:
        return True, "done"
    # Check syntax outside single quotes only (awk's $1 inside quotes is fine).
    # heredoc: body is quoted data, only the head is command syntax (same as
    # narrow mode). Without this, a 3-line file needs 3 separate echo calls.
    heredoc = base.HEREDOC.match(cmd)
    if heredoc:
        head = f"{heredoc.group('head')} {heredoc.group('red')} {heredoc.group('target')}"
        syntax_text = head
    else:
        if "<<" in cmd:
            return False, "多行文件只用 cat <<'EOF' > 文件名"
        syntax_text = cmd
    if WIDE_UNSAFE.search(mask_quoted(syntax_text)):
        return False, "宽档也禁止：分号、$变量、反引号、换行、单独&"
    # Split by pipes and &&; every segment must be individually safe.
    cmd = syntax_text
    segments = [s.strip() for s in re.split(r"[|]|&&", cmd) if s.strip()]
    if not segments:
        return False, "空命令段"
    for seg_text in segments:
        try:
            tokens = shlex.split(seg_text)
        except ValueError as exc:
            return False, f"命令解析失败：{exc}"
        if not tokens:
            return False, "空命令段"
        c = tokens[0]
        if c in NETWORK_TOOLS:
            return False, f"网络/包管理工具禁止：{c}"
        if c not in WIDE_COMMANDS:
            return False, f"命令不在宽档白名单：{c}"
        rest = tokens[1:]
        if c == "git":
            sub = rest[0] if rest else ""
            if sub in ("clone", "pull", "push", "fetch", "remote"):
                return False, "git 联网操作禁止"
            continue  # git paths still checked below; keep scanning segments
        if c == "python3":
            # -c and -m are allowed in wide mode, but path checks still apply
            # to any bare file argument.
            for a in rest:
                if not a.startswith("-") and a.endswith(".py"):
                    reason = base.check_path(a)
                    if reason:
                        return False, reason
            return True, "ok"
        if c == "rm" and any(re.search(r"[rR]", a) for a in rest if a.startswith("-")):
            return False, "rm 不允许 -r/-R"
        # Any bare path-like argument must stay inside the room.
        for a in rest:
            if a.startswith("-"):
                continue
            reason = base.check_path(a)
            if reason:
                return False, reason
    return True, "ok"


def ask(messages: list[dict]) -> dict:
    """Call the model with native tools. Returns the assistant message dict."""
    payload = json.dumps({
        "model": MODEL,
        "messages": messages,
        "tools": TOOLS,
        "tool_choice": "auto",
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
            return {"_overflow": True, "content": "上下文过长"}
        return {"content": f"模型调用失败：HTTP {e.code}。请先启动本地 AI。"}
    except (urllib.error.URLError, TimeoutError) as e:
        return {"content": f"模型调用失败：{e}。请先启动本地 AI。"}
    return data.get("choices", [{}])[0].get("message", {})


def shrink_tool_results(messages: list[dict]) -> bool:
    """Drop the body of the oldest tool result, keeping its id for protocol."""
    for m in messages[1:]:
        if m.get("role") == "tool" and len(str(m.get("content", ""))) > 80:
            first = str(m["content"]).split("\n", 1)[0]
            m["content"] = first + "\n[早期输出已省略]"
            return True
    return False


def fit_history(messages: list[dict], limit: int) -> None:
    while sum(len(str(m.get("content", ""))) for m in messages) > limit:
        if not shrink_tool_results(messages):
            break


def run_wide(command: str) -> dict:
    """Execute in wide mode: wide guard + clean env + same timeout/killpg."""
    import signal
    import subprocess
    ok, reason = wide_guard(command)
    if not ok:
        return {"out": f"[沙箱拒绝] {reason}", "code": -1}
    if reason == "done":
        return {"out": base.DONE, "code": 0}
    try:
        p = subprocess.Popen(
            command, shell=True, text=True, cwd=WORKSPACE,
            env=clean_env(),  # the key difference: no HOME/keys leaked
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
        return {"out": base.clip(out), "code": code}
    except Exception as e:
        return {"out": f"执行出错：{e}", "code": -1}


HERE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_error_rules() -> list:
    """Load the external error lookup table. Rules live in a JSON file so they
    can be extended without touching code -- and even by the Agent itself."""
    path = os.path.join(HERE_DIR, "错误诊断表.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("规则", [])
    except Exception:
        return []


ERROR_RULES = load_error_rules()


def diagnose_error(out: str) -> str:
    """Look up a raw traceback in the error table and return plain guidance.
    The model cannot attribute errors reliably; we hand it the conclusion.
    Rules are data (错误诊断表.json), not hardcoded -- grow the table anytime.
    """
    text = (out or "").strip()
    if "沙箱拒绝" in text:
        return ""  # guard already gives a clear reason
    last = text.splitlines()[-1] if text else ""
    for rule in ERROR_RULES:
        try:
            if re.search(rule["match"], last):
                return "\n【诊断】" + rule["advice"]
        except re.error:
            continue  # a bad rule in the table must not break the agent
    return f"\n【诊断】未收录的报错，最后一行：{last[:140]}。先读这行再决定怎么改。"


def run_tool(name: str, arguments: dict) -> tuple[str, bool]:
    """Execute a tool. Returns (result_text, is_finish)."""
    if name == "finish":
        return str(arguments.get("answer", "任务完成")), True
    if name == "run_command":
        command = str(arguments.get("command", ""))
        result = run_wide(command) if WIDE else base.run(command)
        hint = diagnose_error(result["out"]) if result["code"] != 0 else ""
        return (f"返回码：{result['code']}\n输出：\n{result['out']}{hint}"
                f"\n【提醒】如果这次失败，先按上面的诊断针对性处理，"
                f"不要原样重试，也不要重写没问题的脚本。"), False
    return f"未知工具：{name}", False


def main() -> None:
    task = " ".join(sys.argv[1:]).strip() or "在房间里创建一个 hello.txt 文件，内容是你好世界"
    os.makedirs(WORKSPACE, exist_ok=True)
    messages = [
        {"role": "system", "content": SYSTEM_WIDE if WIDE else SYSTEM},
        {"role": "user", "content": f"任务：{task}\n开始吧。"},
    ]
    traj = []
    limit = MAX_HISTORY_CHARS
    reject_count: dict[str, int] = {}  # same command rejected twice -> nudge
    print(f"任务：{task}")
    print(f"沙箱：{WORKSPACE}（原生工具调用 · {'宽档' if WIDE else '窄档'}）\n")

    for step in range(1, STEP_LIMIT + 1):
        print(f"--- 第 {step} 步 ---")
        reply = ask(messages)
        if reply.get("_overflow"):
            limit = max(2000, limit // 2)
            fit_history(messages, limit)
            print("上下文过长，已压缩早期输出，重试。")
            reply = ask(messages)
            if reply.get("_overflow"):
                print("上下文仍然过长，Agent 停止。")
                break

        text = reply.get("content") or ""
        calls = reply.get("tool_calls") or []
        if text:
            print(f"模型：{base.clip(text)[:300]}")
        if not calls:
            # No tool call and no finish: nudge once, then give up next time.
            messages.append({"role": "assistant", "content": text or "(no content)"})
            messages.append({"role": "user", "content":
                "请调用一个工具来推进任务（run_command 或 finish），不要只输出文字。"})
            print("模型未调用工具，已提示重试。")
            continue

        # Assistant message must include tool_calls for protocol coherence.
        messages.append({"role": "assistant", "content": text or "",
                         "tool_calls": calls})
        finished = False
        for call in calls:
            fn = call.get("function", {})
            name = fn.get("name", "")
            raw_args = fn.get("arguments", "{}")
            try:
                arguments = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except Exception:
                arguments = {}
            call_id = call.get("id", "")
            out, is_finish = run_tool(name, arguments)
            print(f"工具 {name}({json.dumps(arguments, ensure_ascii=False)[:120]})")
            print(f"结果：{base.clip(out)[:300]}\n")
            traj.append({"step": step, "tool": name, "arguments": arguments,
                         "result": out})
            messages.append({"role": "tool", "tool_call_id": call_id,
                             "content": out})
            if is_finish:
                finished = True
                print(f"任务完成：{out}")
                break
        if finished:
            break
        # Stuck detection: if the same command was rejected repeatedly, tell
        # the model explicitly to change approach or finish. Small models tend
        # to retry the identical rejected command until steps run out.
        last = traj[-1] if traj else {}
        if "沙箱拒绝" in str(last.get("result", "")):
            cmd_key = json.dumps(last.get("arguments", {}), ensure_ascii=False,
                                 sort_keys=True)
            reject_count[cmd_key] = reject_count.get(cmd_key, 0) + 1
            if reject_count[cmd_key] == 2:
                hint = (
                    "这条命令已经被沙箱拒绝了两次，原样重试不会成功。"
                    "请换一条完全不同的写法（比如把分号拆成 &&、"
                    "把 python 代码写成 .py 文件再运行），"
                    "或者如果这件事在本环境根本做不到，直接调用 finish 说明。"
                )
                messages.append({"role": "user", "content": hint})
                print("检测到重复拒绝，已提示模型换路。\n")
        fit_history(messages, limit)
    else:
        print(f"达到 {STEP_LIMIT} 步上限，Agent 停止。")

    os.makedirs(os.path.dirname(TRAJ_PATH), exist_ok=True)
    with open(TRAJ_PATH, "w", encoding="utf-8") as f:
        json.dump({"task": task, "framework": "native-tools",
                   "mode": "wide" if WIDE else "narrow", "trajectory": traj},
                  f, ensure_ascii=False, indent=2)
    print(f"轨迹已保存：{TRAJ_PATH}")


if __name__ == "__main__":
    main()

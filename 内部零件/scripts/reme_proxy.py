#!/usr/bin/env python3
"""Local ReMe memory proxy.

Listens on 127.0.0.1:8082, exposes an OpenAI-compatible chat endpoint, injects
ReMe memory, trims history to a small token budget, calls llama-server on 8081,
then writes the turn back to ReMe.
"""
from __future__ import annotations

import json
import os
import re
import signal
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import config_loader as cfg
# Overrides exist so the stack can be exercised on spare ports during tests.
LLAMA = os.environ.get("REME_PROXY_LLAMA", cfg.url("主模型"))
REME = os.environ.get("REME_PROXY_REME", cfg.url("记忆服务"))
PORT = int(os.environ.get("REME_PROXY_PORT", cfg.port("带记忆入口")))
DAILY_DIR = os.environ.get(
    "REME_PROXY_DAILY_DIR", str(cfg.path("目录.记忆库") / "daily"))
# budget + reserve must stay below llama-server's --ctx-size (config 推理.上下文).
PROMPT_BUDGET = int(cfg.get("记忆.提示词预算"))
RESPONSE_RESERVE = int(cfg.get("记忆.回复预留"))
UPSTREAM_TIMEOUT = int(cfg.get("记忆.上游超时秒"))
MEMORY_CHARS = int(cfg.get("记忆.记忆字符上限"))
MEMORY_LIMIT = int(cfg.get("记忆.记忆条数"))
LOG_PATH = os.environ.get(
    "REME_PROXY_LOG", str(cfg.path("目录.日志") / "reme-proxy.log"))

MEMORY_HEADER = (
    "【参考：本地长期记忆检索结果，仅供参考，与上面的问题无关请忽略。"
    "它们是过去对话的原文片段，可能互相矛盾；有冲突时，以时间戳较晚的片段为准。】\n\n"
)

# Minimal self-contained chat UI served at GET /. No external deps, no CDN:
# this box is meant to work fully offline. Talks to our own /v1/chat/completions.
CHAT_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>虚室 · 聊天</title>
<style>
body{margin:0;font:15px/1.6 -apple-system,"PingFang SC",sans-serif;background:#f7f7f5;color:#222;display:flex;flex-direction:column;height:100vh}
header{padding:12px 18px;background:#fff;border-bottom:1px solid #e2e2df;font-size:14px}
header b{font-weight:600}
header span{color:#888;margin-left:10px;font-size:12px}
#log{flex:1;overflow-y:auto;padding:18px;max-width:820px;width:100%;margin:0 auto;box-sizing:border-box}
.msg{margin:0 0 14px;white-space:pre-wrap;word-break:break-word}
.msg.u{color:#1a5c3a}.msg.a{color:#222}
.msg .who{font-size:12px;color:#999;display:block;margin-bottom:2px}
#bar{padding:12px 18px;background:#fff;border-top:1px solid #e2e2df}
#bar form{max-width:820px;margin:0 auto;display:flex;gap:8px}
input{flex:1;padding:10px 12px;border:1px solid #ccc;border-radius:8px;font:inherit;font-size:15px}
button{padding:10px 18px;border:0;border-radius:8px;background:#2c7a4f;color:#fff;font:inherit;cursor:pointer}
button:disabled{background:#aaa;cursor:default}
</style></head><body>
<header><b>虚室</b><span id="meta">本地模型 · 带记忆</span></header>
<div id="log"></div>
<div id="bar"><form id="f"><input id="q" autocomplete="off" placeholder="说点什么…"><button id="s" type="submit">发送</button></form></div>
<script>
var LOG=document.getElementById('log'),q=document.getElementById('q'),s=document.getElementById('s'),f=document.getElementById('f');
var hist=[];
function add(role,text){var d=document.createElement('div');d.className='msg '+(role==='user'?'u':'a');var w=document.createElement('span');w.className='who';w.textContent=role==='user'?'你':'助手';d.appendChild(w);d.appendChild(document.createTextNode(text));LOG.appendChild(d);LOG.scrollTop=LOG.scrollHeight;return d;}
fetch('/v1/models').then(r=>r.json()).then(d=>{document.getElementById('meta').textContent='本地模型 · '+d.data[0].id+' · 带记忆';}).catch(()=>{});
f.onsubmit=function(e){e.preventDefault();var text=q.value.trim();if(!text)return;q.value='';add('user',text);hist.push({role:'user',content:text});s.disabled=true;var node=add('assistant','');
fetch('/v1/chat/completions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({model:'local',messages:hist,stream:true})}).then(async r=>{var rd=r.body.getReader(),dec=new TextDecoder(),buf='';while(true){var {done,value}=await rd.read();if(done)break;buf+=dec.decode(value,{stream:true});var lines=buf.split('\\n');buf=lines.pop();for(var ln of lines){if(!ln.startsWith('data: '))continue;var d=ln.slice(6);if(d==='[DONE]')continue;try{var j=JSON.parse(d);var t=j.choices[0].delta.content||'';if(t){node.appendChild(document.createTextNode(t));LOG.scrollTop=LOG.scrollHeight;}}catch(e){}}}}).catch(e=>{node.appendChild(document.createTextNode('出错：'+e));}).finally(()=>{s.disabled=false;q.focus();});};
</script></body></html>"""

# Session name comes from the launcher. It isolates long-term memories by a
# filename prefix. Empty means the default shared session.
SESSION = os.environ.get("REME_SESSION", "").strip()
SAFE_SESSION = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff_-]", "-", SESSION)[:40]
MEM_PREFIX = f"{SAFE_SESSION}--" if SAFE_SESSION else ""


def log(msg: str) -> None:
    line = f"{datetime.now().isoformat(timespec='seconds')} {msg}\n"
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass
    print(line, end="", flush=True)


def post_json(url: str, payload: dict, timeout: int = 60) -> dict | None:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
        return json.loads(raw.decode("utf-8")) if raw else {}
    except Exception as exc:
        log(f"POST {url} failed: {type(exc).__name__}: {exc}")
        return None


def get_json(url: str, timeout: int = 10) -> dict | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        log(f"GET {url} failed: {type(exc).__name__}: {exc}")
        return None


def token_count(messages: list[dict]) -> int:
    rendered = post_json(f"{LLAMA}/apply-template", {
        "messages": messages,
        "add_generation_prompt": True,
    }, timeout=20)
    if not rendered or "prompt" not in rendered:
        text = " ".join(str(m.get("content", "")) for m in messages)
        return max(1, len(text) // 2)
    tok = post_json(f"{LLAMA}/tokenize", {
        "content": rendered["prompt"],
        "add_special": True,
    }, timeout=20)
    if not tok or "tokens" not in tok:
        return max(1, len(rendered["prompt"]) // 2)
    return len(tok["tokens"])


# Pure-vector hits below this score are noise (measured: relevant >= 0.42,
# unrelated <= 0.34 on bge-small-zh). Keyword (BM25) hits always pass.
VECTOR_MIN_SCORE = 0.40
# Keyword hits used to pass at any score. On a small store, unrelated turns
# matched on common words like "一句" / "这段" with scores of 0.8-1.9 while real
# hits scored 3.7-14.7. Measured 2026-12-13; revisit if the store grows a lot.
KEYWORD_MIN_SCORE = 2.0


def already_in_conversation(text: str, history: list[dict] | None) -> bool:
    """Drop a hit whose assistant answer is already in the current conversation.

    Re-reading the previous turn is pure noise: the model has that turn in its
    prompt already. The check is deliberately limited to answers of 20+ chars
    so short generic replies ("收到") cannot suppress a genuine memory.
    """
    for m in history or []:
        if m.get("role") != "assistant":
            continue
        content = str(m.get("content", "")).strip()
        if len(content) >= 20 and content[:20] in text:
            return True
    return False


def session_prefixes() -> list[str]:
    """Every date folder that exists on disk, plus the last few days.

    ReMe filters by "daily/YYYY-MM-DD/<session prefix>". Enumerating the real
    folders keeps memories of any age reachable; the previous version only
    listed the last 30 calendar days, so older memories silently became
    unsearchable. The extra recent days cover a folder that does not exist yet.
    """
    days: set[str] = set()
    try:
        for name in os.listdir(DAILY_DIR):
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", name):
                days.add(name)
    except OSError:
        pass
    for back in range(7):
        days.add((datetime.now() - timedelta(days=back)).strftime("%Y-%m-%d"))
    return [f"daily/{day}/{MEM_PREFIX}" for day in sorted(days)]


def search_once(query: str, history: list[dict] | None = None) -> str:
    payload = {"query": query, "limit": MEMORY_LIMIT}
    if MEM_PREFIX:
        payload["search_filter"] = {"path_prefixes": session_prefixes()}
    result = post_json(f"{REME}/search", payload, timeout=30)
    if not result or not result.get("success"):
        return ""
    # With embeddings on, every query returns some vector hit. Keep only
    # keyword matches or strong enough vector matches to avoid injecting noise.
    results = result.get("metadata", {}).get("results", []) or []
    kept = []
    for r in results:
        scores = r.get("scores", {}) or {}
        keyword = scores.get("keyword")
        vec = scores.get("vector")
        keyword_ok = keyword is not None and float(keyword) >= KEYWORD_MIN_SCORE
        vector_ok = vec is not None and float(vec) >= VECTOR_MIN_SCORE
        text = str(r.get("text", "") or "").strip()
        if not (keyword_ok or vector_ok):
            continue
        if already_in_conversation(text, history):
            continue
        kept.append(text)
    if not kept:
        return ""
    return "\n\n".join(kept)


def memory_context(query: str, history: list[dict] | None = None) -> str:
    """BM25 works best on keywords; try the raw sentence, then Chinese bigrams."""
    answer = search_once(query, history)
    if answer:
        return answer[:MEMORY_CHARS]
    cleaned = re.sub(r"[^\w\u4e00-\u9fff]+", " ", query).strip()
    if not cleaned:
        return ""
    bigrams = " ".join(cleaned[i:i + 2] for i in range(len(cleaned) - 1))
    if bigrams and bigrams != cleaned:
        answer = search_once(bigrams, history)
    return answer[:MEMORY_CHARS]


def trim_messages(messages: list[dict], budget: int) -> tuple[list[dict], int]:
    work = [dict(m) for m in messages]
    count = token_count(work)
    # Remove oldest non-system messages first, always preserving the final message.
    while count > budget and len(work) > 2:
        idx = None
        for i in range(1, len(work) - 1):
            if work[i].get("role") != "system":
                idx = i
                break
        if idx is None:
            break
        work.pop(idx)
        count = token_count(work)
    # Last resort: clip the oldest remaining long content.
    if count > budget:
        for i in range(len(work) - 2, -1, -1):
            content = work[i].get("content")
            if isinstance(content, str) and len(content) > 400:
                work[i]["content"] = content[:400]
                count = token_count(work)
                if count <= budget:
                    break
    return work, count


def write_memory(question: str, answer: str) -> None:
    """Store one turn. `question` is the user's own text, never the memory
    that was appended to it for the model -- otherwise old memories would be
    re-saved inside new ones and compound."""
    if not answer.strip():
        return
    now = datetime.now()
    # Microseconds make two turns in the same second land in different files.
    stamp = now.strftime("%Y-%m-%d-%H%M%S-%f")
    content = (
        f"# Local chat {stamp}\n\n"
        f"User: {question[:2000]}\n\n"
        f"Assistant: {answer[:4000]}\n"
    )
    payload = {
        "path": f"daily/{now.strftime('%Y-%m-%d')}/{MEM_PREFIX}local-chat-{stamp}",
        "name": f"Local chat {stamp}",
        "description": "Conversation captured by the local ReMe proxy",
        "content": content,
    }
    # No explicit /reindex here: ReMe indexes its own /write through its file
    # watcher within seconds. A full "scope=all" rebuild on every turn used to
    # delay the answer and would grow with the store.
    post_json(f"{REME}/write", payload, timeout=30)


def inject_memory(messages: list[dict], mem: str) -> tuple[list[dict], str]:
    """Append the retrieved memory to the last user message.

    Return (prepared messages, the user's original question).

    It used to be a system message at the very front. Retrieval changes with
    every question, so that position invalidated llama-server's prompt cache on
    each turn and forced a re-read of the whole history (40s+ on long chats).
    A system message anywhere else is refused by the chat template
    ("System message must be at the beginning"), so the memory rides inside
    the last user turn, which is new content anyway. Everything before it stays
    byte-identical and the cache keeps hitting.
    """
    prepared = [dict(m) for m in messages]
    idx = len(prepared) - 1
    for i in range(len(prepared) - 1, -1, -1):
        if prepared[i].get("role") == "user":
            idx = i
            break
    original = prepared[idx].get("content", "")
    if isinstance(original, str):
        prepared[idx]["content"] = original + "\n\n" + MEMORY_HEADER + mem
    else:  # non-text content: leave it alone and add a separate turn before it
        prepared.insert(idx, {"role": "user", "content": MEMORY_HEADER + mem})
    return prepared, original if isinstance(original, str) else str(original)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        log("http " + (fmt % args))

    def _send_json(self, code: int, obj: dict) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        if self.path == "/":
            raw = CHAT_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        elif self.path in ("/health", "/health_check"):
            self._send_json(200, {
                "status": "ok",
                "service": "reme-proxy",
                "llama": LLAMA,
                "reme": REME,
                "prompt_budget": PROMPT_BUDGET,
                "response_reserve": RESPONSE_RESERVE,
            })
        elif self.path == "/v1/models":
            self._send_json(200, {"object": "list", "data": [
                {"id": cfg.get("模型.Agent用alias"), "object": "model", "owned_by": "local"}
            ]})
        else:
            self._send_json(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:
        if self.path != "/v1/chat/completions":
            self._send_json(404, {"error": {"message": "not found"}})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception as exc:
            self._send_json(400, {"error": {"message": f"bad request: {exc}"}})
            return

        messages = body.get("messages") or []
        if not isinstance(messages, list) or not messages:
            self._send_json(400, {"error": {"message": "messages required"}})
            return
        last_user = ""
        for m in reversed(messages):
            if m.get("role") == "user":
                last_user = str(m.get("content", ""))
                break

        mem = memory_context(last_user, messages)
        if mem:
            prepared, question = inject_memory(messages, mem)
        else:
            prepared, question = [dict(m) for m in messages], last_user
        trimmed, used = trim_messages(prepared, PROMPT_BUDGET)
        log(f"prompt tokens={used}, messages={len(trimmed)}, memory={bool(mem)}")

        body["messages"] = trimmed
        requested_max = body.get("max_tokens")
        try:
            max_tokens = int(requested_max) if requested_max else RESPONSE_RESERVE
        except Exception:
            max_tokens = RESPONSE_RESERVE
        body["max_tokens"] = min(max_tokens, RESPONSE_RESERVE)
        stream = bool(body.get("stream"))

        if stream:
            self._stream_upstream(body, trimmed, question)
            return

        result = post_json(f"{LLAMA}/v1/chat/completions", body, timeout=UPSTREAM_TIMEOUT)
        if result is None:
            self._send_json(502, {"error": {"message": "llama upstream failed"}})
            return
        answer = ""
        try:
            answer = result["choices"][0]["message"].get("content", "") or ""
        except Exception:
            pass
        # Answer the caller first; persist the turn in the background.
        threading.Thread(target=write_memory, args=(question, answer), daemon=True).start()
        self._send_json(200, result)

    def _stream_upstream(self, body: dict, trimmed: list[dict], question: str) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{LLAMA}/v1/chat/completions",
            data=data,
            headers={"Content-Type": "application/json"},
        )
        try:
            upstream = urllib.request.urlopen(req, timeout=UPSTREAM_TIMEOUT)
        except Exception as exc:
            self._send_json(502, {"error": {"message": f"llama stream failed: {exc}"}})
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        # No Content-Length and no chunked framing: HTTP/1.1 clients would wait
        # forever for the body to end. Close the connection when the relay ends
        # so browsers/curl know the stream is done. Upstream [DONE] is relayed.
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()
        answer_parts: list[str] = []
        try:
            for raw in upstream:
                self.wfile.write(raw)
                self.wfile.flush()
                if raw.startswith(b"data: "):
                    chunk = raw[6:].strip()
                    if chunk and chunk != b"[DONE]":
                        try:
                            obj = json.loads(chunk.decode("utf-8"))
                            delta = obj["choices"][0]["delta"].get("content", "")
                            if delta:
                                answer_parts.append(delta)
                        except Exception:
                            pass
        except Exception as exc:
            log(f"stream relay error: {type(exc).__name__}: {exc}")
        finally:
            upstream.close()
        threading.Thread(target=write_memory, args=(question, "".join(answer_parts)), daemon=True).start()


def main() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)

    def shutdown(signum, frame):
        log(f"signal {signum}, shutting down")
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    log(f"ReMe proxy listening on http://127.0.0.1:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()

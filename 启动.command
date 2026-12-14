#!/bin/zsh
# 极简启动器：双击后回答四个问题（含选模型），其余全自动。
D="${0:A:h}"
X="$D/内部零件"
cd "$D" || exit 1
# Finder-double-click does not inherit the shell PATH, so bare `python3` may
# fall back to the system Python (too old / broken Tk). Prefer Homebrew python.
for _p in /opt/homebrew/bin /usr/local/bin; do
  [ -x "$_p/python3" ] && export PATH="$_p:$PATH"
done
# Load all tunables from 内部零件/config.json (single source of truth).
# Use a temp file + source: direct command substitution has been unreliable
# under some zsh execution paths (variables came back empty).
CFG_DUMP="$X/scripts/.cfg-dump.$$"
python3 "$X/scripts/config_env.py" > "$CFG_DUMP" 2>/dev/null
if [ -s "$CFG_DUMP" ]; then
  source "$CFG_DUMP"
else
  echo "警告：配置读取失败，使用内置默认值。"
fi
rm -f "$CFG_DUMP"
# Fallbacks in case config env was empty or partial.
: "${CFG_ROOT:=$D}" "${CFG_X:=$X}"
: "${CFG_PORT_MAIN:=8081}" "${CFG_PORT_EMBED:=8090}" "${CFG_PORT_REME:=2333}" "${CFG_PORT_PROXY:=8082}"
: "${CFG_HOST:=127.0.0.1}"
: "${CFG_MODELS:=$X/models}" "${CFG_RUNTIME:=$X/runtime/llama-b13002}" "${CFG_LOGS:=$X/logs}"
: "${CFG_MODEL_FILE:=Qwen3.5-9B-Q4_K_M.gguf}" "${CFG_EMBED_FILE:=bge-small-zh-v1.5-q8_0.gguf}"
: "${CFG_ALIAS_DAY:=qwen3.5-9b-q4}" "${CFG_ALIAS_THINK:=qwen3.5-9b-thinking}" "${CFG_ALIAS_EMBED:=bge-small-zh}"
: "${CFG_CTX:=16384}" "${CFG_NGL:=99}" "${CFG_CACHE_RAM:=1024}" "${CFG_SLEEP:=300}"
: "${CFG_DAY_TEMP:=0.7}" "${CFG_DAY_TOP_P:=0.8}" "${CFG_DAY_TOP_K:=20}" "${CFG_DAY_MIN_P:=0}"
: "${CFG_DAY_PRESENCE_PENALTY:=1.5}" "${CFG_DAY_REPEAT_PENALTY:=1.0}"
: "${CFG_THINK_TEMP:=1.0}" "${CFG_THINK_TOP_P:=0.95}" "${CFG_THINK_TOP_K:=20}" "${CFG_THINK_MIN_P:=0}"
: "${CFG_THINK_PRESENCE_PENALTY:=1.5}" "${CFG_THINK_REPEAT_PENALTY:=1.0}" "${CFG_THINK_N_PREDICT:=2048}"
D="$CFG_ROOT"
X="$CFG_X"

echo ""
echo "虚室 · 本地 AI 启动器  v${CFG_VERSION:-?}"
echo "=============================="
echo ""
echo -n "0) 用哪个模型？(回车=9B日常 / 14=14B强力 / m=9B智能体): "
read -r MODEL_ANSWER
case "$MODEL_ANSWER" in
  14*) PROFILE="14B强力" ;;
  [mM]*) PROFILE="9B智能体" ;;
  *)   PROFILE="9B日常" ;;
esac
python3 "$X/scripts/set_model.py" "$PROFILE" >/dev/null 2>&1 || {
  echo "警告：模型切换失败，沿用上次的模型。"
}
# Re-read config because the active model profile may have changed.
CFG_DUMP2="$X/scripts/.cfg-dump2.$$"
python3 "$X/scripts/config_env.py" > "$CFG_DUMP2" 2>/dev/null
if [ -s "$CFG_DUMP2" ]; then
  source "$CFG_DUMP2"
else
  echo "警告：模型配置重新读取失败。"
fi
rm -f "$CFG_DUMP2"
echo "   已选：$PROFILE"

echo -n "1) 要不要带记忆？(y=带 / 回车=不带): "
read -r MEM_ANSWER
case "$MEM_ANSWER" in
  [yY]*|带*) WITH_MEM=1 ;;
  *)        WITH_MEM=0 ;;
esac

echo -n "2) 用思考档吗？(y=思考 / 回车=日常): "
read -r ANSWER
case "$ANSWER" in
  [yY]*|思*) MODE="思考" ;;
  *)         MODE="日常" ;;
esac

if [ "$WITH_MEM" -eq 1 ]; then
  echo -n "3) 会话叫什么名字？(回车=日常): "
  read -r SESSION
  SESSION="${SESSION:-日常}"
else
  SESSION=""
fi

SAFE=$(echo "$SESSION" | tr -d '/')
# Record the session name into the top-level list (never overwrites notes).
if [ "$WITH_MEM" -eq 1 ] && [ -n "$SAFE" ]; then
  python3 "$X/scripts/record_session.py" "$SAFE" 2>/dev/null || true
  # Soft-delete: memories of names removed from the list go to 回收站.
  SYNC_MSG=$(python3 "$X/scripts/sync_session_deletes.py" 2>/dev/null)
  [ -n "$SYNC_MSG" ] && echo "$SYNC_MSG"
fi
echo ""
if [ "$WITH_MEM" -eq 1 ]; then
  echo "启动中：会话[$SAFE] · $MODE 档 · 带记忆 ..."
else
  echo "启动中：$MODE 档 · 不带记忆 ..."
fi

echo "[1/4] 清理旧服务 ..."
# 清掉可能残留的服务
for PORT in "$CFG_PORT_PROXY" "$CFG_PORT_REME" "$CFG_PORT_EMBED" "$CFG_PORT_MAIN"; do
  PIDS=$(lsof -t -nP -iTCP:$PORT -sTCP:LISTEN 2>/dev/null || true)
  [ -n "$PIDS" ] && kill $PIDS 2>/dev/null || true
done
sleep 1

PIDS=()
cleanup() {
  for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null || true; done
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

# Check the chosen model file exists before trying to load it.
if [ ! -f "$CFG_MODELS/$CFG_MODEL_FILE" ]; then
  echo ""
  echo "错误：模型文件还没下载 —— $CFG_MODELS/$CFG_MODEL_FILE"
  echo "当前选的是「$PROFILE」。请先下载该模型，或重启选 9B日常。"
  echo ""
  exit 1
fi

echo "[2/4] 加载主模型（首次约需几秒）..."
if [ "$MODE" = "思考" ]; then
  "$CFG_RUNTIME/llama-server" \
    --model "$CFG_MODELS/$CFG_MODEL_FILE" \
    --ctx-size "$CFG_CTX" --parallel 1 --n-gpu-layers "$CFG_NGL" --no-mmproj \
    --cache-ram "$CFG_CACHE_RAM" --sleep-idle-seconds "$CFG_SLEEP" \
    --chat-template-kwargs '{"enable_thinking":true}' --reasoning on \
    --temp "$CFG_THINK_TEMP" --top-p "$CFG_THINK_TOP_P" --top-k "$CFG_THINK_TOP_K" --min-p "$CFG_THINK_MIN_P" \
    --presence-penalty "$CFG_THINK_PRESENCE_PENALTY" --repeat-penalty "$CFG_THINK_REPEAT_PENALTY" --n-predict "$CFG_THINK_N_PREDICT" \
    --host "$CFG_HOST" --port "$CFG_PORT_MAIN" --alias "$CFG_ALIAS_THINK" \
    >> "$CFG_LOGS/llama-basic.log" 2>&1 &
else
  "$CFG_RUNTIME/llama-server" \
    --model "$CFG_MODELS/$CFG_MODEL_FILE" \
    --ctx-size "$CFG_CTX" --parallel 1 --n-gpu-layers "$CFG_NGL" --no-mmproj \
    --cache-ram "$CFG_CACHE_RAM" --sleep-idle-seconds "$CFG_SLEEP" --reasoning off \
    --temp "$CFG_DAY_TEMP" --top-p "$CFG_DAY_TOP_P" --top-k "$CFG_DAY_TOP_K" --min-p "$CFG_DAY_MIN_P" \
    --presence-penalty "$CFG_DAY_PRESENCE_PENALTY" --repeat-penalty "$CFG_DAY_REPEAT_PENALTY" \
    --host "$CFG_HOST" --port "$CFG_PORT_MAIN" --alias "$CFG_ALIAS_DAY" \
    >> "$CFG_LOGS/llama-basic.log" 2>&1 &
fi
PIDS+=($!)

if [ "$WITH_MEM" -eq 1 ]; then
  echo "[3/4] 加载记忆模块（语义 + 记忆服务）..."
  "$CFG_RUNTIME/llama-server" \
    --model "$CFG_MODELS/$CFG_EMBED_FILE" \
    --embeddings --pooling cls --host "$CFG_HOST" --port "$CFG_PORT_EMBED" \
    --alias "$CFG_ALIAS_EMBED" \
    >> "$CFG_LOGS/embedding.log" 2>&1 &
  PIDS+=($!)

  # ReMe needs these three env vars to start. They are placeholders only:
  # /write /search /reindex never call a model, so no real key is required.
  # Run from inside 内部零件 so ReMe's relative "logs/" lands there, not top-level.
  (
    cd "$X" || exit 1
    LLM_API_KEY=local-placeholder \
    LLM_BASE_URL="http://$CFG_HOST:$CFG_PORT_MAIN/v1" \
    LLM_MODEL_NAME="$CFG_ALIAS_DAY" \
    REME_USE_EMBEDDING=1 \
      exec python3 "$X/scripts/reme_http_launcher.py" >> "$X/logs/reme-http.log" 2>&1
  ) &
  PIDS+=($!)
fi

echo "[4/4] 等待就绪 ..."
LLAMA_OK=0
for i in {1..60}; do
  curl -sS --max-time 2 "http://$CFG_HOST:$CFG_PORT_MAIN/health" 2>/dev/null | grep -q ok && { LLAMA_OK=1; break; }
  sleep 1
done
if [ "$LLAMA_OK" -ne 1 ]; then
  echo "错误：主模型($CFG_PORT_MAIN)在 60 秒内没有就绪，已停止。"
  echo "排查：tail -30 \"$X/logs/llama-basic.log\""
  exit 1
fi
if [ "$WITH_MEM" -eq 1 ]; then
  for i in {1..15}; do
    curl -sS --max-time 2 "http://$CFG_HOST:$CFG_PORT_EMBED/health" 2>/dev/null | grep -q ok && break
    sleep 1
  done
  # If ReMe died (e.g. missing env), stop waiting early.
  REME_OK=0
  for i in {1..30}; do
    curl -sS --max-time 2 -X POST "http://$CFG_HOST:$CFG_PORT_REME/health_check" -H 'Content-Type: application/json' -d '{}' 2>/dev/null | grep -q healthy && { REME_OK=1; break; }
    if ! lsof -t -nP -iTCP:$CFG_PORT_REME -sTCP:LISTEN 2>/dev/null | grep -q . && [ "$i" -gt 5 ]; then
      break
    fi
    sleep 1
  done
  if [ "$REME_OK" -ne 1 ]; then
    # The user asked for memory mode. Do not silently continue without it.
    echo "错误：记忆服务($CFG_PORT_REME)启动失败，已停止，本次不会以“无记忆”方式继续。"
    echo "排查：tail -30 \"$X/logs/reme-http.log\""
    echo "临时办法：重新运行并选择“不带记忆”。"
    exit 1
  fi
  curl -sS --max-time 2 "http://$CFG_HOST:$CFG_PORT_EMBED/health" 2>/dev/null | grep -q ok || {
    echo "错误：语义检索服务($CFG_PORT_EMBED)没有就绪，已停止。"
    echo "排查：tail -30 \"$X/logs/embedding.log\""
    exit 1
  }
  REME_SESSION="$SAFE" python3 "$X/scripts/reme_proxy.py" &
  PIDS+=($!)
  URL="http://$CFG_HOST:$CFG_PORT_PROXY"
else
  echo "[3/4] 无需记忆模块，已跳过。"
  URL="http://$CFG_HOST:$CFG_PORT_MAIN"
fi

echo ""
echo "=============================="
echo "好了。浏览器打开 $URL"
if [ "$WITH_MEM" -eq 0 ]; then
  echo "（不带记忆模式：关掉重开什么都不记得）"
fi
echo "这个窗口别关——关掉就停服务。"
echo "=============================="
echo ""
wait

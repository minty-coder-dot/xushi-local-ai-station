#!/bin/zsh
# 一键停止本部署的全部服务。端口来自 内部零件/config.json。
D="${0:A:h}"
X="$D/内部零件"
for _p in /opt/homebrew/bin /usr/local/bin; do
  [ -x "$_p/python3" ] && export PATH="$_p:$PATH"
done
CFG_DUMP="$X/scripts/.cfg-dump.stop.$$"
python3 "$X/scripts/config_env.py" > "$CFG_DUMP" 2>/dev/null
[ -s "$CFG_DUMP" ] && source "$CFG_DUMP"
rm -f "$CFG_DUMP"
: "${CFG_PORT_MAIN:=8081}" "${CFG_PORT_EMBED:=8090}" "${CFG_PORT_REME:=2333}" "${CFG_PORT_PROXY:=8082}"
PORTS=("$CFG_PORT_PROXY" "$CFG_PORT_REME" "$CFG_PORT_EMBED" "$CFG_PORT_MAIN")

echo "正在停止所有服务..."
for PORT in "${PORTS[@]}"; do
  PIDS=$(lsof -t -nP -iTCP:$PORT -sTCP:LISTEN 2>/dev/null || true)
  if [ -n "$PIDS" ]; then
    for PID in $PIDS; do kill "$PID" 2>/dev/null || true; done
    echo "  端口 $PORT: 已停"
  else
    echo "  端口 $PORT: 本来就没运行"
  fi
done
for i in {1..10}; do
  LEFT=0
  for PORT in "${PORTS[@]}"; do
    lsof -t -nP -iTCP:$PORT -sTCP:LISTEN 2>/dev/null | grep -q . && LEFT=1
  done
  [ "$LEFT" -eq 0 ] && break
  sleep 1
done
echo "全部停止。"

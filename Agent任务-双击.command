#!/bin/zsh
# Agent v2 入口：原生工具调用版。需要先用 启动.command 选 m 启动 MiMo。
D="${0:A:h}"
X="$D/内部零件"
mkdir -p "$X/agent_workspace"
# Always refresh the toolbox copy in the agent's room so fixes reach it.
cp "$X/scripts/docs_tool.py" "$X/agent_workspace/docs_tool.py"
for _p in /opt/homebrew/bin /usr/local/bin; do
  [ -x "$_p/python3" ] && export PATH="$_p:$PATH"
done
cd "$D" || exit 1

echo ""
echo "Agent 任务（原生工具调用 · 连续模式）"
echo "=================================="
echo "它只能操作：$X/agent_workspace"
echo "需要本地 AI 8081 在跑，且模型是 9B智能体（MiMo）。"
echo ""

# Check server is up.
if ! curl -sS --max-time 2 http://127.0.0.1:8081/health 2>/dev/null | grep -q ok; then
  echo "错误：本地 AI 没在运行。先双击 启动.command，选 m（9B智能体）。"
  read -r "?按回车退出..."
  exit 1
fi

# Check the active model is the tool-capable one.
CURRENT=$(curl -sS --max-time 3 http://127.0.0.1:8081/v1/models 2>/dev/null | grep -o 'mimo-9b-agent' | head -1)
if [ -z "$CURRENT" ]; then
  echo "警告：当前跑的可能不是 MiMo（工具调用模型）。"
  echo "Agent v2 需要 9B智能体（MiMo）。建议先重启选 m。"
  echo -n "仍要继续？(y=继续 / 回车=退出): "
  read -r GO
  [ "$GO" != "y" ] && [ "$GO" != "Y" ] && exit 0
fi

echo "沙箱档位："
echo "  窄档（回车）= 22 条命令、无管道，最保守"
echo "  宽档（输入 w）= 放开管道/awk/python3 -c，仍禁联网和越界，环境清空"
echo -n "选哪个？(回车=窄档 / w=宽档): "
read -r WIDE_ANSWER
if [ "$WIDE_ANSWER" = "w" ] || [ "$WIDE_ANSWER" = "W" ]; then
  AGENT_FLAG="--wide"
  echo "→ 宽档（环境已清空，HOME 指向工作区）"
else
  AGENT_FLAG=""
  echo "→ 窄档"
fi

echo "每次输入一个任务，做完继续问下一个；直接回车=退出。"
echo ""

ROUND=0
while true; do
  ROUND=$((ROUND + 1))
  if [ "$ROUND" -eq 1 ]; then
    echo -n "请输入任务（回车=演示：建一个 hello.txt）: "
  else
    echo -n "下一个任务（回车=退出）: "
  fi
  read -r TASK

  if [ "$ROUND" -eq 1 ] && [ -z "$TASK" ]; then
    TASK="在房间里创建一个 hello.txt，内容是：你好，世界"
  elif [ -z "$TASK" ]; then
    echo "已退出。房间的东西在：$X/agent_workspace"
    break
  fi

  echo ""
  echo "开始执行：$TASK"
  echo "=================================="
  python3 "$X/scripts/agent_v2.py" $AGENT_FLAG "$TASK"
  echo "=================================="
  echo "完成。房间的东西在：$X/agent_workspace"
  echo ""
done

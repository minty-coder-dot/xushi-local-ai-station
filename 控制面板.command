#!/bin/zsh
# 图形控制面板：四个按钮调用现有脚本，不改动任何核心逻辑。
# 用 python3 启动内嵌的 tkinter 面板（.command 保证双击即用）。
SCRIPT_DIR="${0:A:h}"
export TK_SILENCE_DEPRECATION=1
# Prefer a Python with working Tk. System Python has broken Tcl/Tk 8.5 on
# macOS (widgets render blank); Homebrew python-tk@3.12 has 8.6+/9.x.
PY=""
for c in /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
  # "import tkinter" is not enough: the system Tk 8.5 imports but renders blank.
  if [ -x "$c" ] && "$c" -c "import tkinter; assert tkinter.TkVersion >= 8.6" >/dev/null 2>&1; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "警告：没找到 Tk 8.6+ 的 Python，界面可能显示为空白。"
  echo "请运行 brew install python-tk@3.12 后重试。"
  PY=/usr/bin/python3
fi
exec "$PY" "$SCRIPT_DIR/内部零件/scripts/control_panel.py"

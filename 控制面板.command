#!/bin/zsh
# 图形控制面板：四个按钮调用现有脚本，不改动任何核心逻辑。
# 用 python3 启动内嵌的 tkinter 面板（.command 保证双击即用）。
SCRIPT_DIR="${0:A:h}"
# Use the macOS system Python: Homebrew's python3 here has a broken tkinter.
export TK_SILENCE_DEPRECATION=1
exec /usr/bin/python3 "$SCRIPT_DIR/内部零件/scripts/control_panel.py"

#!/usr/bin/env python3
"""Graphical control panel for the local AI setup.

Buttons call the existing .command scripts (via `open`, same as double-click).
Nothing in the main chain is modified. All paths are derived from __file__ so
moving/renaming the folder never requires editing this file.

Plain native tk widgets: native buttons with black text and a raised border,
no ttk -- macOS Aqua ignores ttk background/theme overrides. Deliberately no
LabelFrame/ScrolledText/fill="both": under the system's broken Tcl/Tk 8.5 those
render blank; with a working Tk (Homebrew python-tk@3.12, Tk 8.6+/9.x) plain
Frame + Label + fixed-height Listbox is reliable everywhere. The launcher
picks a Python with working Tk. No third-party dependencies.
"""
import socket
import subprocess
import tkinter as tk
from pathlib import Path
from tkinter import scrolledtext

import config_loader as cfg
X = cfg.path("目录.内部零件")
ROOT = cfg.PROJECT
LIST_FILE = cfg.path("目录.会话清单")

SCRIPTS = {
    "启动本地 AI": ROOT / "启动.command",
    "停止所有服务": ROOT / "停止.command",
    "打开 Agent": ROOT / "Agent任务-双击.command",
    "记忆整理": X / "记忆整理-双击.command",
}
PORTS = [(cfg.port("主模型"), "主模型"), (cfg.port("语义检索"), "语义检索"),
         (cfg.port("记忆服务"), "记忆服务"), (cfg.port("带记忆入口"), "带记忆入口")]
HOST = cfg.host()

FG = "#000000"
MUTED = "#555555"
GREEN = "#0a7d28"
GRAY = "#888888"
FONT = "PingFang SC"


def port_open(port):
    try:
        with socket.create_connection((HOST, port), timeout=0.25):
            return True
    except OSError:
        return False


def launch(path):
    if not path.exists():
        tk.messagebox.showerror("找不到脚本", f"文件不存在：\n{path}")
        return
    try:
        subprocess.Popen(["open", str(path)])
    except Exception as e:
        tk.messagebox.showerror("启动失败", str(e))


def open_browser():
    """Open the running service in the default browser."""
    if port_open(cfg.port("带记忆入口")):
        url = cfg.url("带记忆入口")
        what = "带记忆"
    elif port_open(cfg.port("主模型")):
        url = cfg.url("主模型")
        what = "不带记忆"
    else:
        tk.messagebox.showinfo("还没启动", "请先点「启动本地 AI」再打开浏览器。")
        return
    try:
        subprocess.Popen(["open", url])
    except Exception as e:
        tk.messagebox.showerror("打开失败", str(e))


def open_workspace():
    """Reveal the Agent workspace folder in Finder so results are easy to see."""
    folder = cfg.path("目录.Agent工作区")
    folder.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.Popen(["open", str(folder)])
    except Exception as e:
        tk.messagebox.showerror("打开失败", str(e))


class Panel:
    def __init__(self, root):
        self.root = root
        root.title("虚室")
        root.resizable(False, False)

        tk.Label(root, text="虚室", font=(FONT, 15, "bold"),
                 fg=FG).pack(anchor="w", padx=16, pady=(16, 2))
        tk.Label(root, text="按钮 = 双击对应脚本；三个问题仍在弹出的终端里回答",
                 font=(FONT, 10), fg=MUTED).pack(anchor="w", padx=16, pady=(0, 12))

        btn_frame = tk.Frame(root)
        btn_frame.pack(fill="x", padx=16, pady=4)
        for label, path in SCRIPTS.items():
            tk.Button(btn_frame, text=label, command=lambda p=path: launch(p),
                      font=(FONT, 12), fg=FG, anchor="w", padx=10, pady=6,
                      relief="raised", bd=1, cursor="hand2").pack(fill="x", pady=3)
        tk.Button(btn_frame, text="打开浏览器", command=open_browser,
                  font=(FONT, 12), fg=FG, anchor="w", padx=10, pady=6,
                  relief="raised", bd=1, cursor="hand2").pack(fill="x", pady=3)
        tk.Button(btn_frame, text="查看Agent产物", command=open_workspace,
                  font=(FONT, 12), fg=FG, anchor="w", padx=10, pady=6,
                  relief="raised", bd=1, cursor="hand2").pack(fill="x", pady=3)

        # Plain Frame + Label instead of LabelFrame: macOS Tk renders
        # LabelFrame titles blank and stretches it into empty space.
        tk.Label(root, text="服务状态（每 2 秒刷新）",
                 font=(FONT, 10, "bold"), fg=MUTED).pack(anchor="w", padx=16, pady=(12, 2))
        self.lamps = {}
        for port, name in PORTS:
            row = tk.Frame(root)
            row.pack(fill="x", padx=20, pady=1)
            dot = tk.Label(row, text="●", fg=GRAY, width=2, anchor="w")
            dot.pack(side="left")
            tk.Label(row, text=f"{port}  {name}", font=(FONT, 11), fg=FG).pack(side="left")
            state = tk.Label(row, text="未运行", font=(FONT, 10), fg=MUTED)
            state.pack(side="right")
            self.lamps[port] = (dot, state)

        # Fixed-height Listbox instead of ScrolledText with fill="both":
        # the latter expands with the window and leaves a blank giant field.
        tk.Label(root, text="会话名清单（只读）",
                 font=(FONT, 10, "bold"), fg=MUTED).pack(anchor="w", padx=16, pady=(12, 2))
        self.list_box = tk.Listbox(root, height=6, fg=FG, font=(FONT, 11),
                                   relief="sunken", bd=1)
        self.list_box.pack(fill="x", padx=16, pady=2)
        self.load_list()

        edit_row = tk.Frame(root)
        edit_row.pack(fill="x", padx=16, pady=(6, 4))
        tk.Button(edit_row, text="用文本编辑器打开清单", command=self.open_list,
                  font=(FONT, 11), fg=FG, relief="raised", bd=1,
                  cursor="hand2").pack(side="left")
        tk.Button(edit_row, text="刷新清单", command=self.load_list,
                  font=(FONT, 11), fg=FG, relief="raised", bd=1,
                  cursor="hand2").pack(side="right")

        tk.Label(root, text="关掉面板不影响正在运行的服务；停服务请按上面的按钮。",
                 font=(FONT, 9), fg=MUTED).pack(anchor="w", padx=16, pady=(8, 14))

        self.refresh_status()

    def load_list(self):
        try:
            text = LIST_FILE.read_text(encoding="utf-8")
        except OSError as e:
            text = f"（读取失败：{e}）"
        self.list_box.delete(0, "end")
        for line in text.splitlines():
            self.list_box.insert("end", line)

    def open_list(self):
        if LIST_FILE.exists():
            subprocess.Popen(["open", str(LIST_FILE)])
        else:
            tk.messagebox.showerror("找不到清单", str(LIST_FILE))

    def refresh_status(self):
        for port, _ in PORTS:
            dot, state = self.lamps[port]
            if port_open(port):
                dot.configure(fg=GREEN)
                state.configure(text="运行中", fg=GREEN)
            else:
                dot.configure(fg=GRAY)
                state.configure(text="未运行", fg=MUTED)
        self.root.after(2000, self.refresh_status)


def main():
    root = tk.Tk()
    Panel(root)
    # Center on screen. Set size AND position in ONE call -- a second geometry
    # call with only +x+y resets the size on macOS Tk and stretches the layout
    # into a mostly-empty window.
    root.update_idletasks()
    w = max(root.winfo_reqwidth(), 480)
    h = root.winfo_reqheight()
    x = (root.winfo_screenwidth() - w) // 2
    y = (root.winfo_screenheight() - h) // 2
    root.geometry(f"{w}x{h}+{x}+{y}")
    root.mainloop()


if __name__ == "__main__":
    main()

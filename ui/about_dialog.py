"""About / legal-notices dialog.

The GPLv3 asks an interactive program to display appropriate legal notices.
This dialog shows the project identity, version, copyright, no-warranty
statement, license scopes and how to open the complete license files.
"""
from __future__ import annotations

import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

from core import i18n
from core.runtime import app_root, open_path
from core.version import APP_TITLE, CONTACT_EMAIL, PROJECT_URL, VERSION
from ui import theme


def show_about(parent):
    """Open (or raise) the About dialog centered over *parent*."""
    existing = getattr(parent, "_about_window", None)
    if existing is not None:
        try:
            if existing.winfo_exists():
                existing.lift()
                existing.focus_force()
                return existing
        except tk.TclError:
            pass

    top = tk.Toplevel(parent)
    top.title("关于测热导台")
    top.configure(bg=theme.BG)
    top.resizable(False, False)
    top.transient(parent)
    parent._about_window = top

    def close():
        parent._about_window = None
        top.destroy()

    top.protocol("WM_DELETE_WINDOW", close)
    top.bind("<Escape>", lambda _event: close())

    body = ttk.Frame(top, padding=(30, 24, 30, 20))
    body.pack(fill="both", expand=True)

    ttk.Label(body, text=APP_TITLE, style="PageTitle.TLabel").pack(anchor="w")
    ttk.Label(
        body,
        text=f"{i18n.t('版本')} {VERSION}  ·  {i18n.t('热测量、计算与电源控制')}",
        style="Muted.TLabel").pack(anchor="w", pady=(2, 14))

    ttk.Label(
        body,
        text="版权所有 © 2026 RemiriaGuermantes",
        style="TLabel").pack(anchor="w", pady=(0, 12))

    lines = (
        "本程序是自由软件，按 GNU GPL v3.0 only 许可；不提供任何担保。",
        "技术文档按 CC BY-SA 4.0 许可。",
        "第三方组件和字体按其各自许可；许可见 LICENSE、LICENSING.md、"
        "LICENSE-CC-BY-SA-4.0、THIRD_PARTY_NOTICES.md 和 fonts/。",
    )
    for line in lines:
        ttk.Label(body, text=line, style="TLabel", justify="left",
                  wraplength=660).pack(anchor="w", pady=(0, 5))

    ttk.Label(
        body,
        text=f"{i18n.t('源码与问题报告：')}{PROJECT_URL}",
        style="TLabel", justify="left", wraplength=660).pack(
            anchor="w", pady=(10, 2))
    ttk.Label(
        body,
        text=f"{i18n.t('联系：')}{CONTACT_EMAIL}",
        style="TLabel", justify="left", wraplength=660).pack(
            anchor="w", pady=(0, 16))

    buttons = ttk.Frame(body)
    buttons.pack(fill="x")

    def open_notices():
        try:
            open_path(app_root())
        except Exception as exc:
            messagebox.showerror("无法打开目录", str(exc))

    ttk.Button(buttons, text="打开许可与通知", command=open_notices).pack(
        side="left")
    ttk.Button(
        buttons, text="项目主页",
        command=lambda: webbrowser.open(PROJECT_URL)).pack(side="left", padx=(8, 0))
    ttk.Button(buttons, text="关闭窗口", command=close).pack(side="right")

    top.update_idletasks()
    width = top.winfo_reqwidth()
    height = top.winfo_reqheight()
    x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
    y = parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 3)
    top.geometry(f"+{x}+{y}")
    top.grab_set()
    top.focus_set()
    top.lift()
    return top

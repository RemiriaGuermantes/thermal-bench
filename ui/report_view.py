"""可折叠的三段式报告视图。

界面只负责显示层：文本内容来自 core.reporting 的 ReportDocument，同一份
内容在导出报告里完整展开。点击节标题可展开/收起该节。
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from core import i18n
from core.reporting import RESULTS
from ui import theme


class ReportView(ttk.Frame):
    def __init__(self, parent, app, *, height=12,
                 default_visible=(RESULTS,)):
        super().__init__(parent)
        self.app = app
        self.f = app.f
        self.default_visible = set(default_visible)
        self.visible = set(default_visible)
        self._document = None
        self._placeholder = ""

        wrap = theme.thin_frame(self, theme.HAIR)
        wrap.pack(fill="both", expand=True)
        self.text = tk.Text(
            wrap, height=height, wrap="word", font=self.f["cjk"],
            bg=theme.FIELD, fg=theme.INK, relief="flat", borderwidth=0,
            padx=16, pady=12, insertbackground=theme.INK,
            selectbackground=theme.PALE_GOLD, selectforeground=theme.INK)
        self.scroll = ttk.Scrollbar(wrap, orient="vertical",
                                    command=self.text.yview)
        self.text.configure(yscrollcommand=self.scroll.set)
        self.scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)

        self.text.tag_configure("header", foreground=theme.MUTED)
        self.text.tag_configure("arrow", foreground=theme.BRICK)
        self.text.tag_configure("section", foreground=theme.INK,
                                font=self.f["cjk_section"])
        self.text.tag_configure("body", lmargin1=18, lmargin2=18)
        self.text.tag_configure("muted", foreground=theme.MUTED)
        self.text.tag_configure("warn", foreground=theme.BRICK)
        self.text.configure(state="disabled", cursor="arrow")

        # Text 处于 disabled 时 tag_bind 不触发，因此在控件上统一处理点击，
        # 按点击位置的标签判断是否落在某一节的标题上。
        self.text.bind("<Button-1>", self._on_click)
        self.text.bind("<Motion>", self._on_motion)

    @staticmethod
    def _section_from_tags(tags):
        tags = set(tags)
        for key in ("monitor", "inputs", RESULTS):
            if f"section-{key}" in tags:
                return key
        return None

    def _on_click(self, event):
        index = self.text.index(f"@{event.x},{event.y}")
        key = self._section_from_tags(self.text.tag_names(index))
        if key:
            return self.toggle(key)
        return None

    def _on_motion(self, event):
        index = self.text.index(f"@{event.x},{event.y}")
        key = self._section_from_tags(self.text.tag_names(index))
        self.text.configure(cursor="hand2" if key else "arrow")

    # ---------------------------------------------------------- 内容
    def set_placeholder(self, text, *, reset_visible=False):
        self._document = None
        self._placeholder = text
        if reset_visible:
            self.visible = set(self.default_visible)
        self._render()
        self.text.yview_moveto(0.0)

    def clear(self):
        self.set_placeholder("")

    def set_document(self, document, *, reset_visible=False):
        self._document = document
        if reset_visible:
            self.visible = set(self.default_visible)
        self._render()
        self.text.yview_moveto(0.0)

    def toggle(self, key):
        if self._document is None:
            return "break"
        if key in self.visible:
            self.visible.remove(key)
        else:
            self.visible.add(key)
        self._render()
        return "break"

    def show_all(self):
        self.visible = {"monitor", "inputs", RESULTS}
        self._render()

    def full_text(self):
        if self._document is not None:
            return self._document.render_text()
        return i18n.t(self.text.get("1.0", "end").strip())

    # ---------------------------------------------------------- 渲染
    def _render(self):
        top = self.text.yview()[0]
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")

        if self._document is None:
            if self._placeholder:
                self.text.insert("end", i18n.t(self._placeholder), "header")
            self.text.configure(state="disabled")
            return

        for line in self._document.header:
            self.text.insert("end", i18n.t(line) + "\n", "header")
        if self._document.header:
            self.text.insert("end", "\n")
        for section in self._document.sections:
            expanded = section.key in self.visible
            arrow = "▼" if expanded else "▶"
            tag = f"section-{section.key}"
            self.text.insert("end", arrow + " ", (tag, "arrow"))
            self.text.insert("end", i18n.t(section.title) + "\n",
                             (tag, "section"))
            if expanded:
                if not section.lines:
                    self.text.insert("end", i18n.t("（尚无数据）") + "\n",
                                     "body")
                else:
                    for line in section.lines:
                        body_tag = ("body", "warn") if (
                            line.startswith("提示：") or line.startswith("判废：")
                        ) else "body"
                        self.text.insert("end", i18n.t(line) + "\n", body_tag)
            self.text.insert("end", "\n")
        self.text.configure(state="disabled")
        self.text.yview_moveto(min(max(top, 0.0), 1.0))

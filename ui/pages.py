"""书页式页签容器。

页签栏是自绘的纸面，选中页用一条带燕尾的朱红书签带标记。切换时书签短距离
滑动；内容区做轻收轻放：向右换页时旧页上收、新页从上落下，向左时反向。
页眉和页签栏不随页面移动，动作短促、不回弹。
"""
from __future__ import annotations

import gc
import time
import tkinter as tk
from tkinter import ttk

from core import i18n

from ui import theme

DURATION = 200          # ms，整体时长
FRAME_MS = 16           # ~60 fps
SETTLE = 20             # 内容页轻收轻放的竖向位移 px
RIBBON_PAD = 14         # 书签带比文字左右各宽出的像素
BAR_HEIGHT = 54


def _ease_out_cubic(t):
    return 1.0 - (1.0 - t) ** 3


class PageSwitcher(tk.Frame):
    def __init__(self, parent, fonts, on_change=None, duration=DURATION):
        super().__init__(parent, bg=theme.BG)
        self.f = fonts
        self.on_change = on_change
        self.duration = duration
        self.pages = []
        self.titles = []
        self.rects = []              # 每个页签文字区 (x0, x1)
        self.index = -1
        self._ribbon = (0.0, 0.0)    # 书签带位置（动画中会变）
        self._ribbon_photos = {}     # 宽度 → 抗锯齿书签图
        self._after = None
        self._hover = -1

        self.bar = theme.PaperCanvas(self, height=BAR_HEIGHT, bg=theme.BG,
                                     theme_token="BG", highlightthickness=0)
        self.bar.pack(fill="x")
        self.bar.bind("<Button-1>", self._on_click)
        self.bar.bind("<Motion>", self._on_motion)
        self.bar.bind("<Leave>", lambda _e: self._set_hover(-1))

        theme.strong_rule(self, height=1).pack(fill="x")
        tk.Frame(self, height=1, bg=theme.GOLD).pack(fill="x")

        # 内容区放进只纵向滚动的画布：页面仍保持原有全宽布局，窗口变矮时
        # 不会把下方的按钮、报告或日志裁掉。滚动条只在当前页确实超出时出现。
        self._body = tk.Frame(self, bg=theme.BG)
        self._body.pack(fill="both", expand=True)
        self._body.grid_rowconfigure(0, weight=1)
        self._body.grid_columnconfigure(0, weight=1)
        self._viewport = tk.Canvas(self._body, bg=theme.BG, highlightthickness=0,
                                   borderwidth=0, yscrollincrement=24)
        self._viewport.grid(row=0, column=0, sticky="nsew")
        self._scrollbar = ttk.Scrollbar(
            self._body, orient="vertical", command=self._viewport.yview)
        self._scrollbar.grid(row=0, column=1, sticky="ns")
        self._scrollbar.grid_remove()
        self._scroll_visible = False
        self._viewport.configure(yscrollcommand=self._scrollbar.set)

        self.container = tk.Frame(self._viewport, bg=theme.BG)
        self._page_window = self._viewport.create_window(
            (0, 0), window=self.container, anchor="nw")
        self._viewport.bind("<Configure>", self._on_viewport_configure)
        self._scroll_fit_after = None

        # 轻收轻放时短暂露出的空白纸面；平时压在页面下面。
        self._blank = tk.Frame(self.container, bg=theme.BG)
        self._blank.place(x=0, y=0, relwidth=1, relheight=1)
        self._blank.lower()

        self.bind_all("<MouseWheel>", self._on_mousewheel, add="+")
        self.bind_all("<Button-4>", self._on_mousewheel, add="+")
        self.bind_all("<Button-5>", self._on_mousewheel, add="+")

    # ---------------------------------------------------------- 公共接口
    def add(self, widget, text):
        self.pages.append(widget)
        self.titles.append(text)
        self._layout()

    def tabs(self):
        return list(range(len(self.pages)))

    def refresh_theme(self):
        """主题切换后重画书签带；文字颜色与背景由 theme.recolor 负责。"""
        self.bar.configure(bg=theme.BG)
        self._viewport.configure(bg=theme.BG)
        self._ribbon_photos.clear()
        self._layout()
        self._schedule_fit()

    def select(self, target):
        index = self._resolve(target)
        if index < 0 or index == self.index:
            return
        self._switch(index)

    def current(self):
        return self.pages[self.index] if 0 <= self.index < len(self.pages) else None

    def tab_text(self, index):
        return self.titles[index]

    # ---------------------------------------------------------- 纵向滚动
    def _on_viewport_configure(self, event):
        self._viewport.itemconfigure(self._page_window,
                                     width=max(1, int(event.width)))
        self._schedule_fit()

    def _schedule_fit(self):
        if self._scroll_fit_after is None:
            self._scroll_fit_after = self.after_idle(self._fit_current)

    def refresh_scroll(self):
        """当前页内容高度变化后，重新计算纵向滚动范围。"""
        self._schedule_fit()

    def _set_scrollbar_visible(self, visible):
        if visible == self._scroll_visible:
            return
        if visible:
            self._scrollbar.grid()
        else:
            self._scrollbar.grid_remove()
        self._scroll_visible = visible

    def _fit_current(self):
        self._scroll_fit_after = None
        if not self.pages or not (0 <= self.index < len(self.pages)):
            return
        page = self.pages[self.index]
        viewport_h = self._viewport.winfo_height()
        viewport_w = self._viewport.winfo_width()
        if viewport_h <= 1 or viewport_w <= 1:
            return
        need = int(page.winfo_reqheight())
        self._set_scrollbar_visible(need > viewport_h + 2)
        # 滚动条显隐会改变可用宽度，下一次 Configure 会再校准页面宽度与高度。
        need = int(page.winfo_reqheight())
        target_h = max(need, viewport_h)
        self._viewport.itemconfigure(self._page_window,
                                     width=viewport_w, height=target_h)
        self._viewport.configure(scrollregion=(0, 0, viewport_w, target_h))
        if target_h <= viewport_h:
            self._viewport.yview_moveto(0)

    @staticmethod
    def _has_inner_scroll(widget):
        if isinstance(widget, (ttk.Scrollbar, tk.Scrollbar)):
            return True
        if isinstance(widget, (tk.Text, tk.Listbox, ttk.Treeview)):
            try:
                first, last = widget.yview()
            except tk.TclError:
                return False
            return (last - first) < 0.999
        return False

    @staticmethod
    def _consumes_wheel(widget):
        """滚轮在这类控件上已有原生意图（调整数值/展开选项/内部滚动）。"""
        if isinstance(widget, (ttk.Spinbox, ttk.Combobox, tk.Spinbox,
                               ttk.Scale, tk.Scale)):
            return True
        return PageSwitcher._has_inner_scroll(widget)

    def _on_mousewheel(self, event):
        widget = self.winfo_containing(event.x_root, event.y_root)
        if widget is None:
            return
        container = str(self.container)
        path = str(widget)
        if path != container and not path.startswith(container + "."):
            return
        if self._consumes_wheel(widget):
            return
        if getattr(event, "num", None) == 4:
            steps = -3
        elif getattr(event, "num", None) == 5:
            steps = 3
        else:
            delta = getattr(event, "delta", 0)
            if not delta:
                return
            steps = -3 if delta > 0 else 3
        self._viewport.yview_scroll(steps, "units")
        return "break"

    # ---------------------------------------------------------- 布局 / 绘制
    def _resolve(self, target):
        if isinstance(target, int):
            return target if 0 <= target < len(self.pages) else -1
        try:
            return self.pages.index(target)
        except ValueError:
            return -1

    def _layout(self):
        """按标题宽度计算每个书签的位置（左对齐，间隔固定）。"""
        self.bar.delete("all")
        x = 6
        self.rects = []
        for title in self.titles:
            width = self.f["cjk"].measure(i18n.t(title)) + RIBBON_PAD * 2
            self.rects.append((x, x + width))
            x += width + 6
        if 0 <= self.index < len(self.rects):
            self._ribbon = self.rects[self.index]
        self._draw()

    def _draw(self):
        self.bar.delete("all")
        height = BAR_HEIGHT
        # 书签先画，文字才能压在它上面；燕尾剪口朝下。优先用抗锯齿图像，
        # 没有 Pillow 时回退到 Canvas 多边形。
        if self._ribbon[1] > self._ribbon[0]:
            x0, x1 = self._ribbon
            width = max(1, int(round(x1 - x0)))
            photo = self._ribbon_photos.get(width, "missing")
            if photo == "missing":
                photo = theme.bookmark_photo(self.bar, width, height)
                self._ribbon_photos[width] = photo
            if photo is not None:
                self.bar.create_image(
                    int(round(x0)) - theme.BOOKMARK_MARGIN, 0,
                    anchor="nw", image=photo)
            else:
                middle = (x0 + x1) / 2
                top, bottom = 4, height - 6
                self.bar.create_polygon(
                    x0, top, x1, top, x1, bottom,
                    middle, bottom - 7, x0, bottom,
                    fill=theme.BRICK, outline=theme.GOLD, width=1)
        for i, title in enumerate(self.titles):
            title = i18n.t(title)
            x0, x1 = self.rects[i]
            overlap = max(0.0, min(x1, self._ribbon[1]) -
                          max(x0, self._ribbon[0]))
            covered = overlap / max(1.0, x1 - x0)
            if covered > 0.5:                  # 书签盖住过半 -> 反白
                colour = theme.BG
            else:
                colour = theme.INK if i == self._hover else theme.MUTED
            self.bar.create_text((x0 + x1) / 2, height / 2, text=title,
                                 fill=colour, font=self.f["cjk"])

    def _set_hover(self, index):
        if index != self._hover:
            self._hover = index
            self._draw()

    def _on_motion(self, event):
        for i, (x0, x1) in enumerate(self.rects):
            if x0 <= event.x <= x1:
                self._set_hover(i)
                return
        self._set_hover(-1)

    def _on_click(self, event):
        for i, (x0, x1) in enumerate(self.rects):
            if x0 <= event.x <= x1:
                self.select(i)
                return

    # ---------------------------------------------------------- 切换动画
    def prewarm(self):
        """把每一页先完整布局一次再收起，免得第一次切换卡一下。"""
        for page in self.pages:
            page.place(x=0, y=0, relwidth=1, relheight=1)
            page.lower()
        if self.pages:
            self.pages[self.index if self.index >= 0 else 0].lift()
        self._blank.lower()
        self.update_idletasks()
        self._schedule_fit()

    def _switch(self, index):
        if self._after is not None:
            self.after_cancel(self._after)
            self._after = None
        old_page = self.current()
        new_page = self.pages[index]
        self._viewport.yview_moveto(0)
        forward = index > self.index
        # 向右换页：旧页上收，新页从上方落下；向左换页动作反向。
        offset = -SETTLE if forward else SETTLE

        # 所有页始终保持映射，只调整层级与位置。空白背板先抬到页面之上，
        # 再抬起当前页和目标页，保证轻收时露出的是纸面，而不是另一个隐藏页。
        for page in self.pages:
            page.place(x=0, y=0, relwidth=1, relheight=1)
        self._blank.place(x=0, y=0, relwidth=1, relheight=1)
        self._blank.lift()
        new_page.place(x=0, y=offset, relwidth=1, relheight=1)
        new_page.lift()
        if old_page is not None and old_page is not new_page:
            old_page.place(x=0, y=0, relwidth=1, relheight=1)
            old_page.lift()

        start_ribbon = self._ribbon if self.index >= 0 else self.rects[index]
        end_ribbon = self.rects[index]
        self.index = index
        self._fit_current()

        started = time.perf_counter()
        duration = self.duration / 1000.0
        gc_was_enabled = gc.isenabled()
        gc.disable()
        frame = 0
        swapped = False

        def tick():
            nonlocal frame, swapped
            t = min(1.0, (time.perf_counter() - started) / duration)
            eased = _ease_out_cubic(t)
            self._ribbon = (
                start_ribbon[0] + (end_ribbon[0] - start_ribbon[0]) * eased,
                start_ribbon[1] + (end_ribbon[1] - start_ribbon[1]) * eased,
            )
            self._draw()
            if t < 0.5:
                phase = _ease_out_cubic(t / 0.5)
                if old_page is not None and old_page is not new_page:
                    old_page.place_configure(y=int(round(offset * phase)))
            else:
                if not swapped:
                    new_page.lift()
                    swapped = True
                phase = _ease_out_cubic((t - 0.5) / 0.5)
                new_page.place_configure(y=int(round(offset * (1.0 - phase))))
            if t < 1.0:
                frame += 1
                target = started + frame * (FRAME_MS / 1000.0)
                delay = max(1, int((target - time.perf_counter()) * 1000))
                self._after = self.after(delay, tick)
            else:
                self._after = None
                if gc_was_enabled:
                    gc.enable()
                for page in self.pages:
                    page.place(x=0, y=0, relwidth=1, relheight=1)
                new_page.lift()
                self._blank.lower()

        tick()
        if self.on_change:
            self.on_change(index)
        self._schedule_fit()

    def place_page(self, index=0):
        """不含动画地直接显示某一页（初始化用）。"""
        self.index = index
        for page in self.pages:
            page.place(x=0, y=0, relwidth=1, relheight=1)
        if 0 <= index < len(self.pages):
            self.pages[index].lift()
        self._blank.lower()
        self._layout()
        self._viewport.yview_moveto(0)
        self._schedule_fit()

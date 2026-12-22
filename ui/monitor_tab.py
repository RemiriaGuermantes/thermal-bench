"""实时监测页：按设备页的全局角色显示温度与最近 60 s 曲线。

本页只读内存数据，不创建实验记录；页面显示时打开已配置的测温设备，
离开页签或关闭程序时释放串口。电源由「电源控制」页单独控制。
"""
from __future__ import annotations

import math
import time
import tkinter as tk
from tkinter import ttk

from core import monitor, temperature_devices as devices
from ui import inkchart, theme

ROLE_SPECS = (
    {"role": "hot", "key": "T_hot", "token": "BRICK", "symbol": "fire"},
    {"role": "cold", "key": "T_cold", "token": "INK", "symbol": "water"},
    {"role": "ambient", "key": "T_amb", "token": "GOLD", "symbol": "air"},
    {"role": "custom", "key": "T_custom", "token": "SILVER", "symbol": "earth"},
)
WINDOW_SECONDS = 60.0
TICK_MS = 200


class MonitorTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(20, 12, 20, 14))
        self.app = app
        self.f = app.f
        self.active = False
        self._runner = None
        self._after_id = None
        self._snapshot = None
        self._chart_photo = None
        self._waiting_formal = False
        self._last_start_error = None
        self._cards = {}
        self._card_columns = []
        self._cards_frame = None
        self._cards_columns = None
        self._last_scroll_need = None
        self._icons = []
        self._legend_labels = {}
        self._card_titles = {}
        self._bound = {}
        self._display_names = {}
        self._mapping_text = ""
        self._build()
        self._refresh_mapping_labels()
        self._reset_display()

    # ---------------------------------------------------------- 布局
    def _build(self):
        theme.page_head(self, "实时监测", "实验准备 / 观察")

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(8, 0))
        self.lbl_conn = tk.Label(bar, text="测温源：尚未开始", bg=theme.BG,
                                 fg=theme.MUTED, font=self.f["cjk"], anchor="w")
        self.lbl_conn.pack(side="left")
        ttk.Button(bar, text="重新检测设备", command=self.recheck).pack(side="right")
        self.lbl_conn_detail = ttk.Label(
            self, text="", style="Meta.TLabel", wraplength=1120, justify="left")
        self.lbl_conn_detail.pack(anchor="w", pady=(1, 0))

        channels = ttk.Frame(self)
        channels.pack(fill="x", pady=(10, 0))
        self._cards_frame = channels
        for col, spec in enumerate(ROLE_SPECS):
            role, key = spec["role"], spec["key"]
            token, symbol = spec["token"], spec["symbol"]
            color = theme.color(token)
            column = tk.Frame(channels, bg=theme.BG)
            self._card_columns.append(column)
            tk.Frame(column, height=2, bg=color).pack(fill="x")
            body = tk.Frame(column, bg=theme.BG)
            body.pack(fill="both", expand=True, padx=(11, 11), pady=(8, 10))
            title_row = tk.Frame(body, bg=theme.BG)
            title_row.pack(fill="x")
            icon = theme.element_icon(title_row, symbol, color, bg=theme.BG, size=17)
            icon.pack(side="left", padx=(0, 6), pady=(1, 0))
            self._icons.append((icon, symbol, token, 17))
            title = tk.Label(
                title_row,
                text=f"{devices.role_label(role)} · {key}",
                bg=theme.BG, fg=theme.MUTED,
                font=self.f["cjk_meta"], anchor="w")
            title.pack(side="left")
            self._card_titles[role] = title
            values = tk.Frame(body, bg=theme.BG)
            values.pack(fill="x", pady=(3, 0))
            value_c = tk.Label(values, text="—", bg=theme.BG, fg=theme.INK,
                               font=self.f["lat_value"], anchor="w")
            value_c.pack(side="left")
            value_k = tk.Label(values, text="—", bg=theme.BG, fg=theme.INK,
                               font=self.f["lat_value"], anchor="w")
            value_k.pack(side="left", padx=(12, 0))
            valid = tk.Label(body, text="等待数据", bg=theme.BG, fg=theme.MUTED,
                             font=self.f["cjk_meta"], anchor="w")
            valid.pack(anchor="w", pady=(3, 0))
            refresh = tk.Label(body, text="尚未刷新", bg=theme.BG, fg=theme.MUTED,
                               font=self.f["cjk_meta"], anchor="w")
            refresh.pack(anchor="w")
            self._cards[role] = (title, value_c, value_k, valid, refresh)
        channels.bind("<Configure>", self._on_cards_resize)
        self._layout_cards(4)

        tk.Frame(self, height=1, bg=theme.HAIR).pack(fill="x", pady=(2, 0))

        def legend(bar):
            for spec in reversed(ROLE_SPECS):
                role = spec["role"]
                label = tk.Label(bar, text=devices.role_label(role), bg=theme.BG,
                                 fg=theme.color(spec["token"]),
                                 font=self.f["cjk_meta"])
                label.pack(side="right", padx=(12, 0))
                self._legend_labels[role] = label

        theme.section(self, "温度变化（最近 60 s）", right=legend, pady=(14, 4))

        note = "按设备页角色取数；数据不储存；本页不启停电源。"
        ttk.Label(self, text=note, style="Meta.TLabel", wraplength=1120,
                  justify="left").pack(side="bottom", anchor="w", pady=(10, 0))

        chart_wrap = theme.chart_frame(self)
        chart_wrap.pack(fill="both", expand=True)
        self.cv = theme.PaperCanvas(chart_wrap, height=300, bg=theme.CHART,
                                    theme_token="CHART", highlightthickness=0)
        self.cv.pack(fill="both", expand=True)
        self.cv.bind("<Configure>", lambda _event: self._draw_chart())

    def _on_cards_resize(self, event):
        width = int(event.width)
        if width < 200:
            # 页签还没显示时的 1px 初始宽度，不代表实际可用宽度。
            return
        columns = 4 if width >= 1180 else 2
        self._layout_cards(columns)

    def _layout_cards(self, columns):
        if not self._card_columns or self._cards_frame is None:
            return
        if columns == self._cards_columns:
            return
        self._cards_columns = columns
        rows_total = max(1, math.ceil(len(self._card_columns) / columns))
        for index, column in enumerate(self._card_columns):
            column.grid_forget()
        for index, column in enumerate(self._card_columns):
            row, col = divmod(index, columns)
            padx = (0, 14) if col < columns - 1 else 0
            pady = (0, 10) if row < rows_total - 1 else 0
            column.grid(row=row, column=col, sticky="nsew", padx=padx, pady=pady)
        for col in range(len(self._card_columns)):
            self._cards_frame.columnconfigure(
                col, weight=1 if col < columns else 0,
                uniform="monitor-channel" if col < columns else "")
        self._schedule_scroll_fit()

    def _schedule_scroll_fit(self):
        if not self.active:
            return
        self.after(120, self._refresh_page_scroll)
        self.after(360, self._refresh_page_scroll)

    def _refresh_page_scroll(self):
        if not self.active:
            return
        notebook = getattr(self.app, "notebook", None)
        if notebook is not None and hasattr(notebook, "refresh_scroll"):
            notebook.refresh_scroll()

    # ---------------------------------------------------------- 生命周期
    def activate(self):
        if self.active:
            return
        self.active = True
        self._last_scroll_need = None
        self._waiting_formal = False
        self._last_start_error = None
        self._refresh_mapping_labels()
        self._reset_display()
        self._start_runner()
        self._schedule_tick()
        # 页面滑入动画和窗口尺寸变化结束后再校准一次滚动高度，
        # 避免卡片从四列自适应成两列时沿用旧的页面高度。
        self.after(350, self._refit_after_show)

    def _refit_after_show(self):
        if not self.active or self._cards_frame is None:
            return
        width = self._cards_frame.winfo_width()
        if width >= 200:
            self._layout_cards(4 if width >= 1180 else 2)
        self._schedule_scroll_fit()

    def deactivate(self):
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        self.active = False
        self._waiting_formal = False
        self._stop_runner()
        self._snapshot = None

    def shutdown(self):
        self.deactivate()

    def refresh_theme(self):
        for icon, symbol, token, size in self._icons:
            theme.update_element_icon(
                icon, symbol, theme.color(token), bg=theme.BG, size=size)
        for spec in ROLE_SPECS:
            label = self._legend_labels.get(spec["role"])
            if label is not None:
                label.configure(fg=theme.color(spec["token"]))
        if hasattr(self, "cv"):
            self.cv.configure(bg=theme.CHART)
            self._draw_chart()

    def recheck(self):
        """重新扫描设备，并按最新角色映射重启本页读取。"""
        if not self.active:
            return
        self._stop_runner()
        self._waiting_formal = False
        self._last_start_error = None
        self._reset_display()
        if self.app.formal_measurement_active():
            self._waiting_formal = True
            self._update_connection(None)
            return
        self.lbl_conn.config(text="测温源：正在重新检测设备…", fg=theme.MUTED)
        self.lbl_conn_detail.config(text="扫描串口并读取设备配置…")
        self.update_idletasks()
        try:
            self.app.source_tab.refresh()
        except Exception as exc:
            self._last_start_error = f"{type(exc).__name__}: {exc}"
            self._update_connection(None)
            return
        self._refresh_mapping_labels()
        self._reset_display()
        self._start_runner()
        if self._after_id is None:
            self._schedule_tick()

    # ---------------------------------------------------------- 数据源
    def _start_runner(self):
        self._stop_runner()
        if self.app.formal_measurement_active():
            self._waiting_formal = True
            self._snapshot = None
            self._update_connection(None)
            return
        self._waiting_formal = False
        if not self.app.is_simulated():
            role_map = self.app.temperature.role_map(devices.MONITOR_ROLES)
            if not role_map:
                self._last_start_error = (
                    "尚未指定任何通道角色，请先到「设备」页编辑角色。")
                self._runner = None
                self._snapshot = None
                self._update_connection(None)
                return
        try:
            source = self.app.make_monitor_source()
            runner = monitor.MonitorRunner(source)
            runner.start()
        except Exception as exc:
            self._runner = None
            self._snapshot = None
            self._last_start_error = f"{type(exc).__name__}: {exc}"
            self._update_connection(None)
            return
        self._runner = runner
        self._last_start_error = None
        self._snapshot = None

    def _stop_runner(self):
        runner, self._runner = self._runner, None
        if runner is not None:
            runner.stop()

    # ---------------------------------------------------------- 角色显示
    def _refresh_mapping_labels(self):
        if self.app.is_simulated():
            bound = {"hot": True, "cold": True, "ambient": True,
                     "custom": False}
            display = {"hot": "加热端", "cold": "冷端", "ambient": "环境",
                       "custom": "自定义"}
            mapping_text = "模拟源：加热端 / 冷端 / 环境固定；自定义 未指定"
        else:
            try:
                mapping = self.app.temperature.role_map(devices.MONITOR_ROLES)
            except Exception:
                mapping = {}
            bound = {role: role in mapping for role in devices.MONITOR_ROLES}
            display = {}
            for role in devices.MONITOR_ROLES:
                binding = mapping.get(role)
                if binding is None:
                    display[role] = devices.role_label(role)
                else:
                    display[role] = binding.display_name
            mapping_text = self.app.monitor_mapping_text()
        self._bound = bound
        self._display_names = display
        self._mapping_text = mapping_text
        for spec in ROLE_SPECS:
            role = spec["role"]
            label = display.get(role, devices.role_label(role))
            short = label if len(label) <= 16 else label[:15] + "…"
            title = self._card_titles.get(role)
            if title is not None:
                title.config(text=f"{short} · {spec['key']}")
            legend = self._legend_labels.get(role)
            if legend is not None:
                suffix = "" if bound.get(role) else "（未指定）"
                legend.config(text=f"{short}{suffix}")

    # ---------------------------------------------------------- 刷新
    def _schedule_tick(self):
        if not self.active or self._after_id is not None:
            return
        self._after_id = self.after(TICK_MS, self._tick)

    def _tick(self):
        self._after_id = None
        if not self.active:
            return
        if (self._runner is None and self._waiting_formal
                and not self.app.formal_measurement_active()):
            self._waiting_formal = False
            self._start_runner()
        snapshot = self._runner.snapshot() if self._runner is not None else None
        self._snapshot = snapshot
        self._update_connection(snapshot)
        self._update_cards(snapshot)
        self._ensure_scroll_fit()
        self._draw_chart()
        self._schedule_tick()

    def _ensure_scroll_fit(self):
        """页面内容高度变化（例如四列卡片变两列）后补一次滚动范围。"""
        need = int(self.winfo_reqheight())
        if need == self._last_scroll_need:
            return
        self._last_scroll_need = need
        notebook = getattr(self.app, "notebook", None)
        if notebook is not None and hasattr(notebook, "refresh_scroll"):
            notebook.refresh_scroll()

    def _update_connection(self, snapshot):
        if snapshot is None:
            if self._waiting_formal:
                self.lbl_conn.config(
                    text="测温源：正式测量正在采集，临时监测未启动",
                    fg=theme.BRICK)
                self.lbl_conn_detail.config(
                    text="为不影响正式测量，本页等它结束后自动开始读取。")
            elif self._last_start_error:
                if self.app.is_simulated():
                    message = "模拟数据源打开失败"
                elif not self.app.temperature.devices:
                    message = "未配置测温设备"
                elif not self.app.temperature.role_map(devices.MONITOR_ROLES):
                    message = "未指定通道角色"
                else:
                    message = "测温源打开失败"
                self.lbl_conn.config(text=f"测温源：{message}", fg=theme.BRICK)
                self.lbl_conn_detail.config(
                    text=self._last_start_error + "\n" + self._mapping_text)
            elif self.active:
                self.lbl_conn.config(text="测温源：正在连接…", fg=theme.MUTED)
                self.lbl_conn_detail.config(text=self._mapping_text)
            else:
                self.lbl_conn.config(text="测温源：尚未开始", fg=theme.MUTED)
                self.lbl_conn_detail.config(text=self._mapping_text)
            return

        if self.app.is_simulated():
            self.lbl_conn.config(
                text="测温源：SIM 模拟数据（非真实模块）", fg=theme.BRICK)
            self.lbl_conn_detail.config(text=self._mapping_text)
            return

        source = snapshot.source_name or "测温源"
        if snapshot.last_error:
            self.lbl_conn.config(text=f"测温源：{source} 通信异常，正在重试",
                                 fg=theme.BRICK)
            self.lbl_conn_detail.config(
                text=f"{snapshot.last_error}\n{self._mapping_text}")
            return
        if not snapshot.running or not snapshot.source_open:
            self.lbl_conn.config(text=f"测温源：{source} 未连接", fg=theme.BRICK)
            self.lbl_conn_detail.config(text=self._mapping_text)
            return
        if snapshot.sample_time is None:
            self.lbl_conn.config(
                text=f"测温源：已连接 {source} · 等待数据", fg=theme.INK)
            self.lbl_conn_detail.config(
                text=f"已打开设备，尚未收到有效温度帧；{self._mapping_text}")
            return
        age = time.monotonic() - snapshot.sample_time
        if age > monitor.STALE_AFTER:
            self.lbl_conn.config(
                text=f"测温源：已连接 {source} · 数据停止刷新", fg=theme.BRICK)
            self.lbl_conn_detail.config(
                text=f"最后有效帧在 {age:.1f} s 前；{self._mapping_text}")
        else:
            self.lbl_conn.config(
                text=f"测温源：已连接 {source} · 刷新正常", fg=theme.INK)
            self.lbl_conn_detail.config(
                text=f"已接收 {snapshot.frames} 帧 · 刷新间隔 "
                     f"{monitor.POLL_INTERVAL:.2f} s · {self._mapping_text}")

    def _update_cards(self, snapshot):
        now = time.monotonic()
        for spec in ROLE_SPECS:
            role = spec["role"]
            title, value_c, value_k, valid_label, refresh_label = self._cards[role]
            if not self._bound.get(role, False):
                value_c.config(text="—", fg=theme.MUTED)
                value_k.config(text="—", fg=theme.MUTED)
                valid_label.config(text="未指定", fg=theme.MUTED)
                refresh_label.config(text="—", fg=theme.MUTED)
                continue
            if snapshot is None:
                value_c.config(text="—", fg=theme.MUTED)
                value_k.config(text="—", fg=theme.MUTED)
                valid_label.config(text="等待数据", fg=theme.MUTED)
                refresh_label.config(text="尚未刷新", fg=theme.MUTED)
                continue
            index = ROLE_SPECS.index(spec)
            value = snapshot.values[index] if index < len(snapshot.values) else None
            state = monitor.channel_health(value, snapshot.sample_time, now)
            age = None if snapshot.sample_time is None else now - snapshot.sample_time
            if age is not None:
                age = max(0.0, age)
            value_text_c = theme.temp_text(value, 2)
            value_text_k = theme.temp_text(value, 2, "K")
            valid_text = "未知（停止刷新）"
            valid_color = theme.BRICK
            refresh_text = "尚未刷新"
            refresh_color = theme.MUTED
            value_color = theme.MUTED
            if state == "waiting":
                valid_text, valid_color = "等待数据", theme.MUTED
                refresh_text, refresh_color = "尚未刷新", theme.MUTED
                value_color = theme.MUTED
            elif state == "stale":
                valid_text, valid_color = "未知（停止刷新）", theme.BRICK
                refresh_text = f"最后刷新 {age:.1f} s 前"
                refresh_color = theme.MUTED
                value_color = theme.MUTED
            elif state == "open":
                valid_text, valid_color = "断线（65535）", theme.BRICK
                refresh_text = f"刷新 {age:.1f} s 前"
                refresh_color = theme.MUTED
                value_color = theme.BRICK
            elif state == "abnormal":
                valid_text, valid_color = "异常（超出量程）", theme.BRICK
                refresh_text = f"刷新 {age:.1f} s 前"
                refresh_color = theme.MUTED
                value_color = theme.BRICK
            else:
                valid_text = "有效（模拟）" if self.app.is_simulated() else "有效"
                valid_color = theme.INK
                refresh_text = f"刷新 {age:.1f} s 前"
                refresh_color = theme.MUTED
                value_color = theme.INK
            value_c.config(text=value_text_c, fg=value_color)
            value_k.config(text=value_text_k, fg=value_color)
            valid_label.config(text=valid_text, fg=valid_color)
            refresh_label.config(text=refresh_text, fg=refresh_color)

    # ---------------------------------------------------------- 绘图
    def _reset_display(self):
        self._snapshot = None
        for spec in ROLE_SPECS:
            role = spec["role"]
            title, value_c, value_k, valid_label, refresh_label = self._cards[role]
            value_c.config(text="—", fg=theme.MUTED)
            value_k.config(text="—", fg=theme.MUTED)
            if self._bound.get(role, False):
                valid_label.config(text="等待数据", fg=theme.MUTED)
                refresh_label.config(text="尚未刷新", fg=theme.MUTED)
            else:
                valid_label.config(text="未指定", fg=theme.MUTED)
                refresh_label.config(text="—", fg=theme.MUTED)
        if hasattr(self, "lbl_conn"):
            self.lbl_conn.config(text="测温源：尚未开始", fg=theme.MUTED)
            self.lbl_conn_detail.config(text=self._mapping_text)
        if hasattr(self, "cv"):
            self.cv.delete("all")
            self._draw_chart()

    def _draw_chart(self):
        cv = self.cv
        cv.delete("all")
        width = max(cv.winfo_width(), 240)
        height = max(cv.winfo_height(), 160)
        snapshot = self._snapshot
        now = time.monotonic()
        history = list(snapshot.history) if snapshot is not None else []
        visible = [(stamp, values) for stamp, values in history
                   if stamp >= now - WINDOW_SECONDS]
        finite = []
        for _stamp, values in visible:
            for index, value in enumerate(values):
                if not self._bound.get(ROLE_SPECS[index]["role"], False):
                    continue
                if value is not None and math.isfinite(float(value)):
                    finite.append(float(value))
        if snapshot is None:
            cv.create_text(width / 2, height / 2, text="等待实时温度数据…",
                           width=max(160, width - 40),
                           fill=theme.MUTED, font=self.f["cjk"])
            return
        if not any(self._bound.values()):
            cv.create_text(width / 2, height / 2,
                           width=max(160, width - 40),
                           text="尚未指定通道角色，请先在设备页编辑",
                           fill=theme.MUTED, font=self.f["cjk"])
            return
        if not visible:
            cv.create_text(width / 2, height / 2, text="最近 60 s 没有有效温度数据",
                           width=max(160, width - 40),
                           fill=theme.MUTED, font=self.f["cjk"])
            return
        if not finite:
            cv.create_text(width / 2, height / 2, text="通道断线，暂无有效温度",
                           width=max(160, width - 40),
                           fill=theme.BRICK, font=self.f["cjk"])
            return

        left, right, top, bottom = 58, width - 18, 26, height - 30
        if right <= left or bottom <= top:
            return
        low, high = min(finite), max(finite)
        if high - low < 0.5:
            middle = (high + low) / 2
            low, high = middle - 0.5, middle + 0.5
        margin = (high - low) * 0.12
        low -= margin
        high += margin

        def x_of(stamp):
            return left + (stamp - (now - WINDOW_SECONDS)) / WINDOW_SECONDS * (right - left)

        def y_of(value):
            return top + (high - value) / (high - low) * (bottom - top)

        for i in range(4):
            fraction = i / 3
            y = top + fraction * (bottom - top)
            value = high - fraction * (high - low)
            cv.create_line(left, y, right, y,
                           fill=theme.GOLD if i == 3 else theme.HAIR)
            cv.create_text(left - 7, y, text=f"{value:.1f}", anchor="e",
                           fill=theme.MUTED, font=self.f["lat_tick"])
        cv.create_text(left, top - 11, text="°C", anchor="w",
                       fill=theme.MUTED, font=self.f["lat_tick"])
        cv.create_text(left, bottom + 18, text="-60 s", anchor="w",
                       fill=theme.MUTED, font=self.f["lat_tick"])
        cv.create_text(right, bottom + 18, text="现在", anchor="e",
                       fill=theme.MUTED, font=self.f["cjk_small"])

        stamps = [stamp for stamp, _values in visible]
        series = []
        for spec in ROLE_SPECS:
            role = spec["role"]
            if not self._bound.get(role, False):
                continue
            index = [item["role"] for item in ROLE_SPECS].index(role)
            ys = []
            for _stamp, values in visible:
                value = values[index] if index < len(values) else None
                try:
                    number = float(value) if value is not None else float("nan")
                except (TypeError, ValueError):
                    number = float("nan")
                ys.append(number if math.isfinite(number) else float("nan"))
            series.append({"x": stamps, "y": ys, "color": theme.color(spec["token"])})
        image = inkchart.render_ink_lines(
            width, height, series, (left, top, right, bottom),
            (now - WINDOW_SECONDS, now), (low, high))
        photo = inkchart.make_photo(image, cv)
        if photo is not None:
            self._chart_photo = photo
            cv.create_image(0, 0, anchor="nw", image=photo)
        else:
            def draw_segment(segment, color):
                if len(segment) >= 4:
                    cv.create_line(*segment, fill=color, width=2)
                elif len(segment) == 2:
                    x, y = segment
                    cv.create_oval(x - 2, y - 2, x + 2, y + 2,
                                   fill=color, outline=color)
            for spec in ROLE_SPECS:
                if not self._bound.get(spec["role"], False):
                    continue
                index = [item["role"] for item in ROLE_SPECS].index(spec["role"])
                color = theme.color(spec["token"])
                segment = []
                for stamp, values in visible:
                    value = values[index] if index < len(values) else None
                    if value is None or not math.isfinite(float(value)):
                        draw_segment(segment, color)
                        segment = []
                        continue
                    segment.extend((x_of(stamp), y_of(float(value))))
                draw_segment(segment, color)

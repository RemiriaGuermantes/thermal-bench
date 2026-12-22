"""模式 B：两端动态热导（整体测量）。

沿用模式 A 的周期热源与多频点基波复振幅比，冷端换成已知
热容的铜参考块；每次实验只测一个对象（一条记录），不测 ON/OFF，不计算
开关比。输出的是整个两端热路的总热导 G（W/K），不是材料热导率。

每次拟合同时给出 K=0（绝热近似）和 K 自由拟合两套结果；数据不足或
参数不可辨识时，相应位置直接写“无法拟合”，不制造数值。C_ref 留空或
填 0 时视为未知：保留 C_ref 符号，只给 G/C_ref、K/C_ref 倍率。
"""
from __future__ import annotations

import math
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np

import thermal_inversion as ti
from core import conductance, replay, reporting, storage
from core.acquisition import AcquisitionRunner, ConductanceSimSource
from core.power import WAVEFORM_NAMES
from ui import inkchart, theme
from ui.report_view import ReportView


class SwitchTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(20, 12, 20, 14))
        self.app = app
        self.f = app.f
        self.points = []
        self.runner = None
        self.session_dir = None
        self._session_sim = None
        self._session_object = None
        self._last_snapshot = []
        self._last_raw = None
        self._point_cfg = None
        self._point_tec = None
        self._point_period = None
        self._point_simulated = False
        self._analysis = None
        self._chart_total = None
        self._chart_photo = None
        self._chart_key = None
        self._amp_check_at = 0.0
        self._c_origin = "用户输入"
        self._block = {}
        self._setting_cap = False
        self._setted_cap = False
        self._build()
        self.f_cap.var.trace_add("write", self._on_cap_field)
        self._on_cap()
        self._on_param()
        self.refresh_source_label()
        self.refresh_power_strip()
        self._set_running(False)
        self._render_results(None, "尚未拟合")

    # ---------------------------------------------------------- 布局
    def _build(self):
        theme.page_head(self, "整体测量", "模式 B · 两端动态热导")
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, pady=(4, 0))
        left = ttk.Frame(body, width=440)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tk.Frame(body, width=1, bg=theme.HAIR).pack(side="left", fill="y",
                                                       padx=(14, 14))
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)
        self._build_left(left)
        self._build_right(right)

    def _build_left(self, parent):
        theme.section(parent, "被测对象")
        ttk.Label(parent, text="对象名称 / 样品名称",
                  style="Muted.TLabel").pack(anchor="w")
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=(2, 2))
        self.v_object = tk.StringVar(value="")
        self.entry_object = ttk.Entry(row, textvariable=self.v_object)
        self.entry_object.pack(side="left", fill="x", expand=True)
        self.btn_new = ttk.Button(row, text="新建实验记录",
                                  command=self.new_experiment)
        self.btn_new.pack(side="left", padx=(6, 0))

        theme.section(parent, "冷端参考铜块")
        self.f_cap = theme.NumberField(
            parent, "C_ref", 8.0, 3, 0.0, 10000.0, unit="J/K",
            on_change=self._on_cap, label_width=11)
        self.f_cap.pack(fill="x", pady=1)
        self.f_sigc = theme.NumberField(
            parent, "σC_ref", 0.16, 3, 0.0, 1000.0, unit="J/K",
            on_change=self._on_cap, label_width=11)
        self.f_sigc.pack(fill="x", pady=1)
        self.btn_calc_c = ttk.Button(
            parent, text="按铜块质量 / 比热计算 C_ref…",
            command=self._calc_block_c)
        self.btn_calc_c.pack(fill="x", pady=(3, 2))
        self.lbl_c = tk.Label(parent, text="", bg=theme.BG, fg=theme.MUTED,
                              font=self.f["cjk_meta"], anchor="w",
                              justify="left", wraplength=400)
        self.lbl_c.pack(anchor="w")

        theme.section(parent, "动态采集")
        self.f_period = theme.NumberField(
            parent, "加热周期 T（电源）", 20.0, 1, 2.0, 1000.0, unit="s",
            on_change=self._on_param)
        self.f_period.pack(fill="x", pady=1)
        self.f_period.set_readonly(True)
        self.f_skip = theme.NumberField(
            parent, "丢弃周期数", 5, 0, 0, 50, unit="个",
            on_change=self._on_param)
        self.f_skip.pack(fill="x", pady=1)
        self.f_cycles = theme.NumberField(
            parent, "采集周期数", 30, 0, 4, 500, unit="个",
            on_change=self._on_param)
        self.f_cycles.pack(fill="x", pady=1)
        self.f_dt = theme.NumberField(
            parent, "采样间隔", 0.20, 2, 0.10, 5.0, unit="s",
            on_change=self._on_param)
        self.f_dt.pack(fill="x", pady=1)

        row = ttk.Frame(parent)
        row.pack(fill="x", pady=(5, 2))
        ttk.Label(row, text="数据源", style="Muted.TLabel").pack(side="left")
        self.lbl_source = tk.Label(row, text="", bg=theme.BG, fg=theme.INK,
                                   font=self.f["cjk_meta"])
        self.lbl_source.pack(side="left", padx=(8, 0))
        ttk.Button(row, text="更改", command=self._goto_source).pack(side="right")
        self.lbl_mapping = ttk.Label(
            parent, text="", style="Meta.TLabel", wraplength=400,
            justify="left")
        self.lbl_mapping.pack(anchor="w", pady=(0, 4))
        ttk.Label(parent,
                  text="电源与周期由「电源控制」页设置，本页只读。",
                  style="Meta.TLabel", wraplength=400,
                  justify="left").pack(anchor="w", pady=(0, 4))
        self.lbl_plan = ttk.Label(parent, text="", style="Meta.TLabel")
        self.lbl_plan.pack(anchor="w")

        self.btn_start = ttk.Button(parent, text="开始本点采集",
                                    style="Primary.TButton",
                                    command=self.start_point)
        self.btn_start.pack(fill="x", pady=(7, 3))
        self.btn_stop = ttk.Button(parent, text="停止（丢弃本点）",
                                   command=self.stop_point, state="disabled")
        self.btn_stop.pack(fill="x", pady=2)
        self.v_ambient = tk.BooleanVar(value=False)
        self.chk_ambient = ttk.Checkbutton(
            parent, text="拟合时使用环境温度做漂移校正",
            variable=self.v_ambient, command=self._ambient_toggled)
        self.chk_ambient.pack(anchor="w", pady=(2, 0))
        self.btn_fit = ttk.Button(parent, text="拟合热导 G",
                                  command=self.fit, state="disabled")
        self.btn_fit.pack(fill="x", pady=2)
        self.btn_clear = ttk.Button(parent, text="清空测点",
                                    command=self.clear_points)
        self.btn_clear.pack(fill="x", pady=2)
        self.btn_export = ttk.Button(parent, text="导出结果",
                                     command=self.export)
        self.btn_export.pack(fill="x", pady=2)
        self.lbl_session = ttk.Label(parent, text="尚未开始",
                                     style="Meta.TLabel", wraplength=410,
                                     justify="left")
        self.lbl_session.pack(anchor="w", pady=(7, 0))

    def _build_right(self, parent):
        self.status = tk.Label(parent, text="就绪", anchor="w", bg=theme.BG,
                               fg=theme.INK, font=self.f["cjk"])
        self.status.pack(fill="x")
        self.progress = ttk.Progressbar(parent, mode="determinate", maximum=100)
        self.progress.pack(fill="x", pady=(6, 4))
        self.lbl_amp = tk.Label(parent, text="加热端温幅：—", anchor="w",
                                bg=theme.BG, fg=theme.MUTED,
                                font=self.f["cjk_meta"])
        self.lbl_amp.pack(fill="x", pady=(0, 4))

        frame = theme.chart_frame(parent)
        frame.pack(fill="x")
        self.cv = theme.PaperCanvas(frame, height=230, bg=theme.CHART,
                                    theme_token="CHART", highlightthickness=0)
        self.cv.pack(fill="x")
        self.cv.bind("<Configure>", self._on_resize)
        self.after(80, self._draw_placeholder)

        strip = tk.Frame(parent, bg=theme.BG)
        strip.pack(fill="x", pady=(5, 6))
        tk.Frame(strip, height=1, bg=theme.HAIR).pack(fill="x")
        strip_body = tk.Frame(strip, bg=theme.BG)
        strip_body.pack(fill="x", padx=9, pady=4)
        power_top = tk.Frame(strip_body, bg=theme.BG)
        power_top.pack(fill="x")
        self.lbl_power = tk.Label(power_top, text="电源未连接", bg=theme.BG,
                                  fg=theme.MUTED, font=self.f["cjk_meta"])
        self.lbl_power.pack(side="left")
        self.lbl_power_info = tk.Label(strip_body, text="", bg=theme.BG,
                                       fg=theme.MUTED, font=self.f["cjk_meta"])
        self.lbl_power_info.pack(fill="x", pady=(1, 0))

        theme.section(parent, "频点", pady=(10, 4), right=lambda bar:
                      ttk.Button(bar, text="删除选中", command=self.remove_point
                                 ).pack(side="left"))
        columns = ("period", "cycles", "lag", "amp", "hot_amp")
        self.tree = ttk.Treeview(parent, columns=columns, show="headings",
                                 height=3, style="Numeric.Treeview")
        for key, title, width in [
            ("period", "T(s)", 58), ("cycles", "周期", 58),
            ("lag", "滞后", 65), ("amp", "幅值比", 120),
            ("hot_amp", "加热端温幅", 140),
        ]:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, minwidth=45, anchor="center",
                             stretch=True)
        self.tree.tag_configure("warn", foreground=theme.BRICK)
        self.tree.pack(fill="x")

        def result_header(bar):
            self.lbl_result_hint = ttk.Label(
                bar, text="K=0 与 Kfit 同时给出", style="Meta.TLabel")
            self.lbl_result_hint.pack(side="left")

        theme.section(parent, "拟合结果", pady=(10, 4),
                      right=result_header)
        self.result_tree = ttk.Treeview(
            parent, columns=("plan", "g", "k", "note"),
            show="headings", height=2, style="Numeric.Treeview")
        for key, title, width in [
            ("plan", "方案", 150), ("g", "G ± u (W/K)", 205),
            ("k", "K ± u (W/K)", 185), ("note", "状态", 230),
        ]:
            self.result_tree.heading(key, text=title)
            self.result_tree.column(key, width=width, minwidth=70,
                                    anchor="w", stretch=(key == "note"))
        self.result_tree.tag_configure("bad", foreground=theme.BRICK)
        self.result_tree.pack(fill="x")

        theme.section(parent, "数据输出", pady=(10, 4))
        self.report_view = ReportView(parent, self.app, height=6)
        self.report_view.pack(fill="both", expand=True)

    # ---------------------------------------------------------- 基础
    def _goto_source(self):
        self.app.notebook.select(self.app.source_tab)

    def refresh_source_label(self):
        self.lbl_source.config(
            text=self.app.source_label(),
            fg=theme.BRICK if self.app.is_simulated() else theme.INK)
        if hasattr(self, "lbl_mapping"):
            self.lbl_mapping.config(text=self.app.mapping_text())

    def _say(self, text, level="info"):
        colour = {"fault": theme.BRICK, "ok": theme.INK,
                  "warn": theme.MUTED}.get(level, theme.INK)
        self.status.config(text=text, fg=colour)

    def _update_plan_text(self):
        if not hasattr(self, "f_period"):
            return
        total = ((self.f_skip.value + self.f_cycles.value)
                 * self.f_period.value + 2 * self.f_dt.value)
        self.lbl_plan.config(
            text=f"本点约 {total/60:.2f} 分；至少准备 2 个不同周期。")

    def _sync_period_from_power(self):
        if self.runner is not None:
            return
        try:
            period = float(self.app.measurement_period())
        except (TypeError, ValueError):
            return
        self.f_period.var.set(self.f_period._fmt(period))

    def _on_param(self):
        if not hasattr(self, "f_period"):
            return
        self._update_plan_text()

    def _on_cap(self):
        if not hasattr(self, "lbl_c"):
            return
        c = self.f_cap.value if hasattr(self, "f_cap") else 0.0
        if c <= 0:
            self.lbl_c.config(
                text="C_ref 未知：保留 C_ref 符号，只给 G/K 倍率。",
                fg=theme.BRICK)
        else:
            block = ""
            if self._block:
                block = (f"（铜 {self._block.get('mass_g', 0):g} g，"
                         f"cp {self._block.get('cp', 0):g} J/(kg·K)，"
                         f"附件 {self._block.get('extra_C', 0):g} J/K）")
            self.lbl_c.config(
                text=f"C_ref 来源：{self._c_origin}{block}；不参与拟合。",
                fg=theme.MUTED)
        if (self.points and not self._setting_cap and not self._setted_cap
                and getattr(self, "session_dir", None) is not None
                and self.runner is None):
            self._invalidate_results("C_ref 已改变，请重新拟合")

    def _on_cap_field(self, *_args):
        if self._setting_cap or self._setted_cap:
            return
        # 用户直接改 C_ref 后，不再沿用上一块铜块的计算来源。
        self._c_origin = "用户输入"
        self._block = {}
        self._on_cap()

    def _calc_block_c(self):
        if self.runner is not None:
            return
        existing_cp = 385.0
        existing_extra = 0.0
        existing_mass = max(0.0, self.f_cap.value / (existing_cp / 1000.0)) \
            if self.f_cap.value > 0 else 0.0
        fields = [
            ("mass_g", "铜块质量 (g)", existing_mass, 2, 0.0, 100000.0),
            ("cp", "铜比热 cp (J/(kg·K))", existing_cp, 0, 100.0, 1000.0),
            ("extra_C", "传感器/胶/夹具附加热容 (J/K)", existing_extra, 3,
             0.0, 1000.0),
        ]
        values = self._ask_fields(fields, "按铜块参数计算 C_ref")
        if values is None:
            return
        c = values["mass_g"] / 1000.0 * values["cp"] + values["extra_C"]
        if not (math.isfinite(c) and c > 0):
            return messagebox.showerror("C_ref 无效", "计算得到的 C_ref 必须大于 0。")
        self._setting_cap = True
        try:
            self.f_cap.var.set(self.f_cap._fmt(c))
        finally:
            self._setting_cap = False
        self._setted_cap = True
        try:
            self._c_origin = "铜块质量/比热计算"
            self._block = {
                "mass_g": float(values["mass_g"]),
                "cp": float(values["cp"]),
                "extra_C": float(values["extra_C"]),
            }
            self._on_cap()
            if self.points:
                self._invalidate_results("C_ref 已改变，请重新拟合")
        finally:
            self._setted_cap = False
        self._say("已按铜块参数填入 C_ref", "ok")

    def _ask_fields(self, fields, title):
        """简单参数对话框；fields=(key, label, value, decimals, low, high)。"""
        dlg = tk.Toplevel(self)
        dlg.title(title)
        dlg.transient(self.winfo_toplevel())
        dlg.grab_set()
        label_width = theme.field_label_width(
            [field[1] for field in fields], 34)
        rows = []
        for key, label, value, decimals, low, high in fields:
            row = ttk.Frame(dlg, padding=(12, 5))
            row.pack(fill="x")
            ttk.Label(row, text=label, width=label_width,
                      anchor="w").pack(side="left")
            var = tk.StringVar(value=f"{value:.{decimals}f}")
            ttk.Spinbox(row, from_=low, to=high, increment=10.0 ** (-decimals),
                        textvariable=var, width=12).pack(side="left")
            rows.append((key, var, decimals, low, high))
        buttons = ttk.Frame(dlg, padding=12)
        buttons.pack(fill="x")
        result = {}

        def confirm():
            for key, var, decimals, low, high in rows:
                try:
                    value = float(var.get())
                except ValueError:
                    messagebox.showerror("参数无效", key, parent=dlg)
                    return
                result[key] = round(min(max(value, low), high), decimals)
            dlg.destroy()

        ttk.Button(buttons, text="取消", command=dlg.destroy).pack(side="right")
        ttk.Button(buttons, text="计算", command=confirm).pack(side="right",
                                                           padx=(0, 6))
        self.wait_window(dlg)
        return result or None

    # ---------------------------------------------------------- 电源状态
    def refresh_power_strip(self):
        if not hasattr(self, "lbl_power"):
            return
        session = self.app.power
        connected = session.connected
        state = session.state
        cfg = session.config
        caps = session.capabilities
        self._sync_period_from_power()
        self._update_plan_text()
        if not connected:
            text, colour = "电源未连接", theme.MUTED
        elif state.output and state.continuous:
            text = "电源周期开关中" if caps.is_switch else "电源持续输出中"
            colour = theme.BRICK
        elif state.output:
            text, colour = "电源短测中", theme.MUTED
        else:
            text, colour = "电源已连接，未输出", theme.MUTED
        self.lbl_power.config(text=text, fg=colour)
        if connected and state.output:
            waveform = state.waveform
            period = state.period
            amplitude = state.amplitude
            compliance = state.compliance
            offset = state.offset
        else:
            waveform = cfg.waveform
            period = self.f_period.value
            amplitude = cfg.manual_amplitude
            compliance = cfg.compliance
            offset = cfg.offset
        if caps.is_switch:
            self.lbl_power_info.config(
                text=f"开关量 · T={period:g} s", fg=theme.MUTED)
            return
        wave_name = WAVEFORM_NAMES.get(waveform, WAVEFORM_NAMES["square"])
        suffix = ""
        if connected and state.in_compliance:
            suffix += " · 合规中"
        self.lbl_power_info.config(
            text=f"{wave_name} · 幅值 ±{amplitude:.4f} A · "
                 f"T={period:g} s · 合规 {compliance:g} V · "
                 f"偏置 {offset:.4f} A{suffix}",
            fg=theme.BRICK if suffix else theme.MUTED)

    def _set_amp_text(self, text, warning=False):
        self.lbl_amp.config(text=text, fg=theme.BRICK if warning else theme.MUTED)

    def _update_live_amplitude(self, snapshot):
        if self.runner is None or not snapshot:
            return
        period = float((self._point_cfg or {}).get("period",
                                                   self.f_period.value))
        if self.runner.elapsed() < period:
            return
        now = time.monotonic()
        if now - self._amp_check_at < 0.5:
            return
        self._amp_check_at = now
        try:
            data = np.asarray(snapshot, dtype=float)
            t, hot = data[:, 0], data[:, 1]
            mask = t >= t[-1] - period
            if np.count_nonzero(mask) < 20:
                return
            amplitude = ti.fundamental_amplitude(
                t[mask], hot[mask], 1.0 / period)
        except (ValueError, IndexError, TypeError):
            return
        if not np.isfinite(amplitude):
            return
        warning = amplitude > ti.TEMP_AMPLITUDE_LIMIT
        text = f"加热端温幅（实时）：{amplitude:.2f} °C"
        if warning:
            text += f"（> {ti.TEMP_AMPLITUDE_LIMIT:g} °C，警告）"
        self._set_amp_text(text, warning)

    # ---------------------------------------------------------- 图表
    def _on_resize(self, _event=None):
        if not self._last_snapshot:
            self._draw_placeholder()

    def _draw_placeholder(self, text="等待采集"):
        self.cv.delete("all")
        width = max(self.cv.winfo_width(), 200)
        self.cv.create_text(width / 2, self.cv.winfo_height() / 2, text=text,
                            width=max(160, width - 40),
                            fill=theme.PLACEHOLDER, font=self.f["cjk"])

    def refresh_theme(self):
        """换肤后按原测点重画当前曲线，不改变采集与拟合状态。"""
        self.cv.configure(bg=theme.CHART)
        self._chart_key = None
        if len(self._last_snapshot):
            self._draw(self._last_snapshot)
        else:
            self._draw_placeholder()

    def _draw(self, snapshot):
        if len(snapshot) < 2:
            self.cv.delete("all")
            return
        width = max(self.cv.winfo_width(), 240)
        height = max(self.cv.winfo_height(), 150)
        data = np.asarray(snapshot, dtype=float)
        finite = data[:, 1:4][np.isfinite(data[:, 1:4])]
        if finite.size == 0:
            self.cv.delete("all")
            return
        lo = finite.min() - 0.3
        hi = finite.max() + 0.3
        if hi <= lo:
            hi = lo + 1
        total = (self.runner.total if self.runner is not None
                 else getattr(self, "_chart_total", None))
        total = float(total or max(data[-1, 0], 1.0))

        def _last(column):
            value = float(data[-1, column])
            return round(value, 6) if np.isfinite(value) else None

        key = (len(data), width, height, round(total, 6), round(lo, 6),
               round(hi, 6), _last(1), _last(2), _last(3))
        if key == self._chart_key:
            return
        self._chart_key = key
        self.cv.delete("all")
        left, right = 56, width - 16
        top, bottom = 66, height - 28
        if right <= left or bottom <= top:
            return
        for index in range(4):
            fraction = index / 3.0
            y = top + (bottom - top) * fraction
            value = hi - (hi - lo) * fraction
            self.cv.create_line(left, y, right, y,
                                fill=(theme.GOLD if index == 3 else theme.HAIR),
                                width=1)
            self.cv.create_text(left - 9, y, text=f"{value:.1f}", anchor="e",
                                fill=theme.MUTED, font=self.f["lat_tick"])
        image = inkchart.render_ink_lines(
            width, height,
            [{"x": data[:, 0], "y": data[:, 1], "color": theme.BRICK},
             {"x": data[:, 0], "y": data[:, 2], "color": theme.INK},
             {"x": data[:, 0], "y": data[:, 3], "color": theme.GOLD}],
            (left, top, right, bottom), (0.0, total), (lo, hi))
        photo = inkchart.make_photo(image, self.cv)
        if photo is not None:
            self._chart_photo = photo
            self.cv.create_image(0, 0, anchor="nw", image=photo)
        else:
            for column, colour in ((1, theme.BRICK), (2, theme.INK),
                                   (3, theme.GOLD)):
                x = left + data[:, 0] / total * (right - left)
                y = bottom - (data[:, column] - lo) / (hi - lo) * (bottom - top)
                valid = np.isfinite(y)
                if valid.any():
                    self.cv.create_line(
                        *np.c_[x[valid], y[valid]].ravel().tolist(),
                        fill=colour, width=2)
        mid = (left + right) / 2
        inkchart.draw_legend_entry(
            self.cv, left, mid - 18, 18, theme.BRICK, "加热端",
            theme.dual_temp_text(data[-1, 1], 2), self.f)
        inkchart.draw_legend_entry(
            self.cv, mid + 4, right, 18, theme.INK, "冷端",
            theme.dual_temp_text(data[-1, 2], 2), self.f)
        inkchart.draw_legend_entry(
            self.cv, left, right, 38, theme.GOLD, "环境",
            theme.dual_temp_text(data[-1, 3], 2), self.f)
        x_label_y = bottom + 16
        self.cv.create_text(left, x_label_y, text="0", anchor="w",
                            fill=theme.MUTED, font=self.f["lat_tick"])
        total_text = (f"{total / 60:.1f} min" if total >= 120
                      else f"{total:g} s")
        self.cv.create_text(right, x_label_y, text=total_text, anchor="e",
                            fill=theme.MUTED, font=self.f["lat_tick"])

    # ---------------------------------------------------------- 会话与采集
    def _editable_widgets(self):
        return [
            self.f_skip.spin, self.f_cycles.spin,
            self.f_dt.spin, self.f_cap.spin, self.f_sigc.spin,
        ]

    def _set_running(self, running):
        self.btn_start.config(state="disabled" if running else "normal")
        self.btn_stop.config(state="normal" if running else "disabled")
        self.btn_fit.config(
            state="disabled" if running or not self.points else "normal")
        self.btn_new.config(state="disabled" if running else "normal")
        self.btn_clear.config(state="disabled" if running else "normal")
        self.btn_calc_c.config(state="disabled" if running else "normal")
        self.chk_ambient.config(state="disabled" if running else "normal")
        self.entry_object.config(
            state="normal" if self.session_dir is None and not running
            else "disabled")
        for widget in self._editable_widgets():
            widget.config(state="disabled" if running else "normal")
        self.refresh_power_strip()

    def _refresh_new_button(self):
        self.btn_new.config(
            state="disabled" if self.runner is not None else "normal")

    def _prepare_source_change(self):
        if self.session_dir is not None and self._session_sim != self.app.is_simulated():
            self._clear_ui_session(keep_object=True)
            self._say("数据源类型变化，已准备新实验记录", "warn")

    def _ensure_session(self, object_name, simulated, source_name):
        if self.session_dir is not None:
            return
        self.session_dir, _ = storage.new_session(
            storage.MODE_SWITCH, object_name, simulated=simulated)
        self._session_sim = simulated
        self._session_object = object_name
        self.lbl_session.config(
            text=f"实验记录：{self.session_dir.name}"
                 f"（{'模拟' if simulated else '实测'}）")
        self.entry_object.config(state="disabled")
        self.btn_new.config(state="normal")

    def _write_meta(self, object_name, simulated, source_name, point_cfg):
        if self.session_dir is None:
            return
        meta = {
            "simulated": simulated,
            "mode": storage.MODE_SWITCH,
            "label": object_name,
            "object": object_name,
            "model_version": conductance.MODEL_VERSION,
            "C_ref": self.f_cap.value,
            "C_ref_unknown": bool(self.f_cap.value <= 0),
            "sigma_C_ref": self.f_sigc.value,
            "C_origin": self._c_origin,
            "C_J_per_K": self.f_cap.value,
            "sigma_C": self.f_sigc.value,
            "source": source_name,
            "channel_map": self.app.channel_map_entries(),
            "channel_map_text": self.app.mapping_text(),
            "skip": self.f_skip.value,
            "cycles": self.f_cycles.value,
            "dt_s": self.f_dt.value,
            "period_s": point_cfg["period"],
            "power_control": "external_manual",
            "tec_auto": bool(point_cfg["tec_info"].get("enabled")),
            "tec_continuous": bool(point_cfg["tec_info"].get("continuous")),
            "tec_mode": point_cfg["tec_info"].get("mode", "current"),
            "tec_waveform": point_cfg["tec_info"].get("waveform", ""),
            "tec_amplitude_mA": point_cfg["tec_info"].get("amplitude", 0.0) * 1000.0,
            "tec_offset_mA": point_cfg["tec_info"].get("offset", 0.0) * 1000.0,
            "tec_compliance_V": point_cfg["tec_info"].get("compliance", 0.0),
            "tec_source": point_cfg["tec_info"].get("source_name", ""),
            "tec_backend_id": point_cfg["tec_info"].get("backend_id", ""),
        }
        if self._block:
            meta.update(self._block)
        existing = storage.read_meta(self.session_dir) or {}
        if existing.get("created"):
            meta["created"] = existing["created"]
        storage.write_meta(self.session_dir, meta)

    def _power_info_for_point(self, period):
        session = self.app.power
        state = session.state
        caps = session.capabilities
        enabled = bool(session.connected and state.output)
        if enabled:
            waveform = state.waveform
            amplitude = state.amplitude
            offset = state.offset
            compliance = state.compliance
            continuous = bool(state.continuous)
        else:
            waveform = ""
            amplitude = offset = compliance = 0.0
            continuous = False
        return {
            "enabled": enabled,
            "continuous": continuous,
            "mode": caps.control_mode,
            "waveform": waveform if enabled else "",
            "amplitude": amplitude if enabled else 0.0,
            "offset": offset if enabled else 0.0,
            "compliance": compliance if enabled else 0.0,
            "period": state.period if enabled else 0.0,
            "source_name": session.source_name,
            "backend_id": caps.backend_id,
        }

    def _measurement_ready(self):
        error = self.app.measurement_ready_error()
        if error:
            messagebox.showerror("测量未就绪", error)
            return False
        return True

    def start_point(self):
        if self.runner is not None:
            return
        self._prepare_source_change()
        object_name = self.v_object.get().strip()
        if not object_name:
            return messagebox.showinfo("缺少对象名称",
                                       "请先填写对象名称 / 样品名称。")
        if (self.session_dir is not None and self._session_object
                and object_name != self._session_object):
            return messagebox.showinfo(
                "实验记录已存在",
                f"当前记录的对象名称是“{self._session_object}”。"
                "要更换对象请点击「新建实验记录」。")
        if not self._measurement_ready():
            return
        simulated = self.app.is_simulated()
        period = float(self.app.measurement_period())
        self.f_period.var.set(self.f_period._fmt(period))
        self._update_plan_text()
        dt = self.f_dt.value
        total = (self.f_skip.value + self.f_cycles.value) * period + 2 * dt
        source_name = self.app.source_name()
        power_caps = self.app.power.capabilities
        power_name = self.app.power.source_name
        tec_info = self._power_info_for_point(period)
        try:
            if simulated:
                c_ref = self.f_cap.value if self.f_cap.value > 0 else 8.0
                source = ConductanceSimSource(c_ref=c_ref)
            else:
                source = self.app.make_source()
        except Exception as exc:
            return messagebox.showerror("数据源未就绪", str(exc))

        self._ensure_session(object_name, simulated, source_name)
        self._point_cfg = {
            "period": period, "dt": dt, "total": total,
            "skip": self.f_skip.value, "cycles": self.f_cycles.value,
            "simulated": simulated, "source_name": source_name,
            "tec_info": tec_info,
        }
        self._write_meta(object_name, simulated, source_name, self._point_cfg)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        raw = storage.unique_path(self.session_dir, f"raw_T{period:g}s_{stamp}")
        self._last_raw = raw
        self._point_tec = tec_info
        self._point_period = period
        self._point_simulated = simulated
        header = [
            f"对象={object_name}, C_ref={self.f_cap.value:g}J/K, "
            f"sigmaC_ref={self.f_sigc.value:g}, C来源={self._c_origin}",
            f"周期={period:g}s, 采样间隔={dt:g}s, 丢弃={self.f_skip.value:g}, "
            f"采集={self.f_cycles.value:g}, 数据源={source_name}",
            f"通道映射={self.app.mapping_text()}",
        ]
        if tec_info["enabled"]:
            if tec_info["mode"] == "switch":
                header.append(
                    f"电源={power_name}（外部手动），"
                    f"模式={'持续' if tec_info['continuous'] else '短测'}，"
                    "控制=开关量")
            else:
                header.append(
                    f"电源={power_name}（外部手动），"
                    f"模式={'持续' if tec_info['continuous'] else '短测'}，"
                    f"波形={WAVEFORM_NAMES.get(tec_info['waveform'], tec_info['waveform'])}, "
                    f"幅值={tec_info['amplitude'] * 1000:.2f}mA, "
                    f"偏置={tec_info['offset'] * 1000:.2f}mA, "
                    f"合规={tec_info['compliance']:g}V")
        else:
            header.append("电源=未参与（外部手动未开启）")
        self._point_compliance_hit = False
        self._compliance_warned = False
        self._chart_total = total
        self._chart_key = None
        self.runner = AcquisitionRunner(
            source, period, dt, total, raw_path=raw, header_lines=header)
        try:
            self.runner.start()
        except Exception as exc:
            self.runner = None
            return messagebox.showerror("无法打开数据源", str(exc))
        self._invalidate_results("采集中，完成后请重新拟合")
        self._set_running(True)
        self.progress["value"] = 0
        self._amp_check_at = 0.0
        self._set_amp_text("加热端温幅（实时）：等待一个完整周期")
        self._say(f"采集中：T = {period:g} s，共 {total/60:.1f} 分"
                  f"（原始数据 → {raw.name}）")
        self.after(120, self._poll)

    def _poll(self):
        if self.runner is None:
            return
        if not self._check_power_health():
            return
        snapshot = self.runner.snapshot()
        self._last_snapshot = snapshot
        elapsed = self.runner.elapsed()
        if self.runner.total > 0:
            self.progress["value"] = min(100, elapsed / self.runner.total * 100)
        self._draw(snapshot)
        self._update_live_amplitude(snapshot)
        if not self.runner.done:
            self.after(120, self._poll)
            return
        runner = self.runner
        self.runner = None
        self._set_running(False)
        self.progress["value"] = 0
        if runner.error:
            self._say(runner.error, "fault")
            messagebox.showerror(
                "采集中止", f"{runner.error}\n\n已采到的数据在：\n{runner.raw_path}")
        else:
            self._finish_point(snapshot)
        self._point_period = None
        self._refresh_new_button()

    def stop_point(self):
        if self.runner is None:
            return
        runner = self.runner
        self.runner = None
        runner.stop()
        self._point_period = None
        self._set_running(False)
        self.progress["value"] = 0
        self._set_amp_text("加热端温幅：采集已停止")
        self._say(f"已停止，本点未计入拟合（原始数据保留在 {runner.raw_path.name}）",
                  "warn")

    def stop(self):
        self.stop_point()

    def _check_power_health(self):
        point_tec = getattr(self, "_point_tec", None) or {}
        if (not point_tec.get("enabled") or
                getattr(self, "_point_simulated", False)):
            return True
        health = self.app.power.refresh_health()
        if not health["output"] or not self.app.power.state.continuous:
            reason = (self.app.power.state.message
                      or "电源已不再保持持续输出")
            self._abort_for_power_loss(reason)
            return False
        if health["in_compliance"]:
            self._point_compliance_hit = True
            if not self._compliance_warned:
                self._compliance_warned = True
                self._say(
                    "警告：电流源进入合规（COMPLIANCE），实际电流可能低于设定值",
                    "warn")
        else:
            self._compliance_warned = False
        return True

    def _abort_for_power_loss(self, reason):
        runner = self.runner
        if runner is None:
            return
        raw = runner.raw_path
        self.stop_point()
        self._say(f"电源输出丢失：{reason}；本点已中止", "fault")
        messagebox.showerror(
            "电源输出丢失",
            f"电源输出丢失：{reason}\n\n本点未计入拟合，原始数据保留在：\n"
            f"{raw}")

    def _finish_point(self, snapshot):
        cfg = self._point_cfg or {}
        period = float(cfg.get("period", self.f_period.value))
        if len(snapshot) < 50:
            self._say("数据太少，本点作废", "fault")
            return
        data = np.asarray(snapshot, dtype=float)
        t, hot, cold = data[:, 0], data[:, 1], data[:, 2]
        ambient_all = data[:, 3] if data.shape[1] > 3 else np.full(len(data), np.nan)
        skip = cfg.get("skip", self.f_skip.value)
        try:
            keep = data[:, 0] >= data[0, 0] + float(skip) * period
            t, hot, cold = ti.trim(t, hot, cold, period, skip)
            n = ti.cycle_count(t, period)
            if n < 4:
                raise ValueError(f"稳态周期数只有 {n} 个，至少 4 个")
            ratio, s_log, s_phase = ti.point_stats(t, hot, cold, period)
            ambient_drift, ambient_range = replay.ambient_metrics(
                t, ambient_all[keep], period)
            cold_amplitude = ti.fundamental_amplitude(t, cold, 1.0 / period)
        except (SystemExit, ValueError) as exc:
            self._say(str(exc), "fault")
            return
        hot_amplitude = ti.fundamental_amplitude(t, hot, 1.0 / period)
        hot_warning = bool(np.isfinite(hot_amplitude)
                           and hot_amplitude > ti.TEMP_AMPLITUDE_LIMIT)
        tec = self._point_tec or {}
        self.points.append({
            "period": period, "ratio": ratio, "s_log": s_log,
            "s_phase": s_phase, "cycles": n, "samples": len(snapshot),
            "raw": str(getattr(self, "_last_raw", "") or ""),
            "hot_amplitude": hot_amplitude,
            "hot_amplitude_warning": hot_warning,
            "tec_enabled": bool(tec.get("enabled")),
            "tec_source": tec.get("source_name", ""),
            "tec_backend_id": tec.get("backend_id", ""),
            "tec_mode": tec.get("mode", "current"),
            "tec_waveform": tec.get("waveform", ""),
            "tec_amplitude_mA": float(tec.get("amplitude", 0.0)) * 1000.0,
            "tec_offset_mA": float(tec.get("offset", 0.0)) * 1000.0,
            "tec_compliance_V": float(tec.get("compliance", 0.0)),
            "tec_compliance_hit": bool(
                getattr(self, "_point_compliance_hit", False)),
            "cold_amplitude": cold_amplitude,
            "ambient_drift_per_period": ambient_drift,
            "ambient_range": ambient_range,
            "skip": self.f_skip.value,
        })
        self.points.sort(key=lambda p: p["period"])
        self._refresh_tree()
        self._invalidate_results("测点已变化，请重新拟合")
        self._set_running(False)
        lag = float(np.degrees((-np.angle(ratio)) % (2 * np.pi)))
        amp = abs(ratio)
        message = (f"本点完成：T = {period:g} s，{n} 个周期，"
                   f"相位滞后 {lag:.1f}°，幅值比 {amp:.3f}，"
                   f"加热端温幅 {hot_amplitude:.2f} °C")
        if hot_warning:
            self._say(message + f"   ← 超过 {ti.TEMP_AMPLITUDE_LIMIT:g} °C"
                                "（警告，数据保留）", "warn")
        else:
            self._say(message, "ok")
        self._set_amp_text(
            f"加热端温幅（稳态）：{hot_amplitude:.2f} °C"
            + (f"（> {ti.TEMP_AMPLITUDE_LIMIT:g} °C，警告）" if hot_warning else ""),
            hot_warning)

    # ---------------------------------------------------------- 测点
    def _refresh_tree(self):
        self.tree.delete(*self.tree.get_children())
        for point in self.points:
            ratio = point["ratio"]
            lag = float(np.degrees((-np.angle(ratio)) % (2 * np.pi)))
            amp = abs(ratio)
            hot = point.get("hot_amplitude", float("nan"))
            try:
                hot = float(hot)
            except (TypeError, ValueError):
                hot = float("nan")
            weak = (lag > 180 or amp < 0.05)
            hot_bad = bool(np.isfinite(hot)
                           and hot > ti.TEMP_AMPLITUDE_LIMIT)
            tags = ("warn",) if (weak or hot_bad) else ()
            lag_text = f"{lag:.1f}" + ("!" if lag > 180 else "")
            amp_text = f"{amp:.3f}" + ("!" if amp < 0.05 else "")
            hot_text = (f"{hot:.2f}" + ("!" if hot_bad else "")
                        if np.isfinite(hot) else "—")
            self.tree.insert("", "end", tags=tags, values=(
                f"{point['period']:g}", point["cycles"], lag_text,
                amp_text, hot_text))

    def remove_point(self):
        if self.runner is not None:
            return
        selection = self.tree.selection()
        if not selection:
            return messagebox.showinfo("未选择", "先在表中选择一个要删除的频点。")
        del self.points[self.tree.index(selection[0])]
        self._refresh_tree()
        self._invalidate_results("测点已变化，请重新拟合")
        self._set_running(False)

    def clear_points(self):
        if self.runner is not None:
            return
        self.points.clear()
        self._refresh_tree()
        self._invalidate_results("测点已清空")
        self._set_amp_text("加热端温幅：—")
        self._set_running(False)

    def new_experiment(self):
        if self.runner is not None:
            return
        self._clear_ui_session(keep_object=True)
        self._say("已准备新建实验记录", "info")

    def reset_session(self):
        if self.runner is not None:
            self.stop_point()
        self._clear_ui_session(keep_object=True)

    def _clear_ui_session(self, keep_object=True):
        self.session_dir = None
        self._session_sim = None
        self._session_object = None
        self.points.clear()
        self._last_snapshot = []
        self._last_raw = None
        self._analysis = None
        self._point_cfg = None
        self._point_tec = None
        self._chart_total = None
        self._chart_key = None
        self._point_period = None
        self.progress["value"] = 0
        self.entry_object.config(state="normal")
        self.btn_new.config(state="normal")
        self._refresh_tree()
        self._render_results(None, "尚未拟合")
        self.lbl_session.config(text="尚未开始")
        self._draw_placeholder()
        self._set_amp_text("加热端温幅：—")
        self._set_running(False)
        self.report_view.set_placeholder(
            "已准备新建实验记录。填写对象与参考铜块 C_ref，设置周期与电流后，"
            "逐个周期点击「开始本点采集」；至少 2 个不同周期后点击「拟合热导 G」。\n"
            "每次会同时给出 K=0 与 K 拟合两套结果；无法拟合会写明原因。",
            reset_visible=True)
        if not keep_object:
            self.v_object.set("")

    # ---------------------------------------------------------- 结果与拟合
    @staticmethod
    def _fit_failure_label(error):
        text = str(error or "")
        if "需要至少" in text:
            return "周期不足"
        if ("秩亏" in text or "条件数" in text
                or "不可辨识" in text):
            return "不可辨识"
        return "拟合失败"

    def _set_result_headers(self, unknown_c):
        if unknown_c:
            self.result_tree.heading("g", text="G/C_ref (s⁻¹)")
            self.result_tree.heading("k", text="K/C_ref (s⁻¹)")
            self.lbl_result_hint.config(
                text="C_ref 未知：G、K 以 C_ref 的倍率表示")
        else:
            self.result_tree.heading("g", text="G ± u (W/K)")
            self.result_tree.heading("k", text="K ± u (W/K)")
            self.lbl_result_hint.config(text="")

    def _render_results(self, analysis, message="尚未拟合"):
        self.result_tree.delete(*self.result_tree.get_children())
        unknown = (self.f_cap.value <= 0 if analysis is None
                   else bool(analysis.get("C_ref_unknown")))
        self._set_result_headers(unknown)
        if analysis is None:
            self.result_tree.insert("", "end", values=(
                "K=0", "—", "—", message))
            self.result_tree.insert("", "end", values=(
                "Kfit", "—", "—", message))
            return
        for key in ("k0", "kfit"):
            variant = analysis["results"][key]
            label = "K=0" if key == "k0" else "Kfit"
            if not variant["ok"]:
                self.result_tree.insert(
                    "", "end", tags=("bad",),
                    values=(label, "—", "—",
                            self._fit_failure_label(variant.get("error"))))
                continue
            if unknown:
                g_text = (f"{variant['G_over_C_ref']:.4f} ± "
                          f"{variant['sigma_G_over_C_ref']:.2g}")
                if key == "kfit":
                    k_text = (f"{variant['K_over_C_ref']:.4g} ± "
                              f"{variant['sigma_K_over_C_ref']:.2g}")
                else:
                    k_text = "0 (fixed)"
            else:
                g_text = f"{variant['G']:.4f} ± {variant['sigma_G']:.2g}"
                if key == "kfit":
                    k_text = f"{variant['K']:.4g} ± {variant['sigma_K']:.2g}"
                else:
                    k_text = "0 (fixed)"
            quality = (f"chi2/dof={variant['chi2']:.2f}; "
                       f"cond={variant['condition']:.1e}")
            self.result_tree.insert("", "end", values=(
                label, g_text, k_text, quality))

    def _invalidate_results(self, message):
        self._analysis = None
        self._render_results(None, message)
        self.report_view.set_placeholder(
            message + "。填写/检查 C_ref 与测点后，点击「拟合热导 G」。",
            reset_visible=True)
        if hasattr(self, "btn_fit"):
            self.btn_fit.config(
                state="disabled" if self.runner is not None or not self.points
                else "normal")

    def _fit_payload(self, analysis, points=None, ambient=False):
        points = list(self.points if points is None else points)

        def point_payload(p):
            return {
                "period": p["period"], "cycles": p["cycles"],
                "ratio_re": float(p["ratio"].real),
                "ratio_im": float(p["ratio"].imag),
                "raw": p.get("raw", ""),
                "hot_amplitude": float(p.get("hot_amplitude", float("nan"))),
                "hot_amplitude_warning": bool(p.get("hot_amplitude_warning")),
                "tec_enabled": bool(p.get("tec_enabled", False)),
                "tec_source": p.get("tec_source", ""),
                "tec_backend_id": p.get("tec_backend_id", ""),
                "tec_mode": p.get("tec_mode", "current"),
                "tec_waveform": p.get("tec_waveform", ""),
                "tec_amplitude_mA": float(p.get("tec_amplitude_mA", 0.0)),
                "tec_offset_mA": float(p.get("tec_offset_mA", 0.0)),
                "tec_compliance_V": float(p.get("tec_compliance_V", 0.0)),
                "tec_compliance_hit": bool(p.get("tec_compliance_hit", False)),
                "ambient_correction": ambient,
                "cold_amplitude": p.get("cold_amplitude"),
                "ambient_drift_per_period": p.get(
                    "ambient_drift_per_period"),
                "ambient_range": p.get("ambient_range"),
            }

        def result_payload(v):
            if not v.get("ok"):
                return {
                    "label": v.get("label", ""),
                    "ok": False, "error": v.get("error"),
                    "C_ref_unknown": bool(v.get("C_ref_unknown")),
                }
            keys = (
                "label", "C_ref_unknown", "G", "G_over_C_ref",
                "sigma_G_over_C_ref", "sigma_G_over_C_ref_expanded",
                "sigma_G_fit", "sigma_G_C_ref", "sigma_G",
                "sigma_G_expanded", "K", "K_over_C_ref",
                "sigma_K_over_C_ref", "sigma_K_over_C_ref_expanded",
                "sigma_K_fit", "sigma_K_C_ref", "sigma_K",
                "sigma_K_expanded", "tau", "sigma_tau",
                "chi2", "dof", "condition", "rank", "n_active", "warnings",
                "ambiguous", "alt_G", "alt_K", "alt_tau",
                "alt_G_over_C_ref", "alt_K_over_C_ref",
            )
            return {k: v.get(k) for k in keys} | {
                "ok": True, "leak_fit": bool(v.get("leak_fit"))}

        unknown_c = self.f_cap.value <= 0
        c_ref = None if unknown_c else float(self.f_cap.value)
        sigma_c = None if unknown_c else float(self.f_sigc.value)
        return {
            "mode": storage.MODE_SWITCH,
            "mode_name": storage.MODE_NAMES.get(storage.MODE_SWITCH, "整体测量"),
            "model_version": conductance.MODEL_VERSION,
            "object": self._session_object or self.v_object.get().strip(),
            "label": self._session_object or self.v_object.get().strip(),
            "C_ref": c_ref,
            "C_ref_unknown": bool(unknown_c),
            "C_ref_symbol": "C_ref" if unknown_c else None,
            "sigma_C_ref": sigma_c,
            "C_origin": self._c_origin,
            "C_J_per_K": c_ref,
            "sigma_C": sigma_c,
            "block": dict(self._block),
            "ambient_correction": bool(ambient),
            "ambient_correction_method": (
                "T_amb（环境端）作为额外基线回归项（仅分析）" if ambient else ""),
            "points": [point_payload(p) for p in points],
            "results": {
                "k0": result_payload(analysis["results"]["k0"]),
                "kfit": result_payload(analysis["results"]["kfit"]),
            },
            "report": analysis["report"],
            "source": self.app.source_name(),
            "channel_map": self.app.channel_map_entries(),
            "channel_map_text": self.app.mapping_text(),
            "power_control": "external_manual",
            "tec_source": next((
                p.get("tec_source") for p in points
                if p.get("tec_enabled") and p.get("tec_source")), ""),
            "tec_backend_id": next((
                p.get("tec_backend_id") for p in points
                if p.get("tec_enabled") and p.get("tec_backend_id")), ""),
            "skip": self.f_skip.value,
            "cycles": self.f_cycles.value,
            "dt_s": self.f_dt.value,
        }

    def _ambient_toggled(self):
        if self.points:
            self._invalidate_results("环境漂移校正选项已改变，请重新拟合")

    def _fit_points(self):
        """返回本次拟合用的测点；仅在用户勾选时从 raw 重算环境校正值。"""
        if not self.v_ambient.get():
            return list(self.points)
        points = []
        for point in self.points:
            raw = point.get("raw")
            if not raw:
                raise ValueError(
                    f"T={point['period']:g} s 的测点没有原始文件，"
                    "无法做环境漂移校正")
            updated = replay.point_from_raw(
                raw, float(point["period"]),
                float(point.get("skip", self.f_skip.value)), ambient=True)
            merged = dict(point)
            merged.update(updated)
            points.append(merged)
        return points

    def fit(self):
        if self.runner is not None:
            return
        if not self.points:
            return messagebox.showinfo("没有测点", "先采集至少一个周期点。")
        if self.session_dir is None:
            return messagebox.showinfo("没有记录", "先采集至少一个周期点。")
        use_ambient = bool(self.v_ambient.get())
        try:
            fit_points = self._fit_points()
            analysis = conductance.analyse_points(
                fit_points, self.f_cap.value, self.f_sigc.value)
        except (Exception, SystemExit) as exc:
            self._invalidate_results(f"无法拟合：{type(exc).__name__}: {exc}")
            return messagebox.showerror(
                "无法拟合", f"{type(exc).__name__}: {exc}")

        self._analysis = analysis
        self._render_results(analysis)
        existing_meta = storage.read_meta(self.session_dir) or {}
        self._write_meta(
            self._session_object or self.v_object.get().strip(),
            bool(self._session_sim if self._session_sim is not None
                 else self.app.is_simulated()),
            existing_meta.get("source") or (
                self.app.source_name()),
            self._point_cfg or {
                "period": self.f_period.value,
                "tec_info": {
                    "enabled": self._point_tec.get("enabled", False)
                    if self._point_tec else False}})
        payload = self._fit_payload(
            analysis, fit_points, ambient=use_ambient)
        storage.write_result(self.session_dir, payload)
        try:
            document = reporting.from_session(self.session_dir)
            storage.write_report(self.session_dir, document.render_text())
            self.report_view.set_document(document)
        except Exception as exc:
            self._say(f"报告生成失败：{type(exc).__name__}: {exc}", "fault")
        results = analysis["results"]
        if analysis.get("ambiguous"):
            self._say("拟合完成：τ>0 时存在互换双解，报告已并列给出两组；"
                      "仅凭本测量不能唯一确定 G/K", "warn")
        elif analysis.get("C_ref_unknown") and results["k0"]["ok"] and results["kfit"]["ok"]:
            self._say("拟合完成：C_ref 未知，G/K 以 C_ref 的倍率给出", "warn")
        elif results["k0"]["ok"] and results["kfit"]["ok"]:
            self._say("拟合完成：K=0 与 K 拟合两套结果已给出", "ok")
        elif results["k0"]["ok"] or results["kfit"]["ok"]:
            self._say("拟合完成：至少一套成功，另一套无法拟合", "warn")
        else:
            self._say("无法拟合：两套 K 模型均未得到有效结果", "fault")
        if use_ambient:
            self._say("本次拟合已使用环境端温度回归；原始数据未改", "info")

    def export(self):
        if self.session_dir is None:
            return messagebox.showinfo("没有数据", "先完成一次实验。")
        path = filedialog.asksaveasfilename(defaultextension=".txt",
                                            filetypes=[("文本", "*.txt")])
        if not path:
            return
        try:
            document = reporting.from_session(self.session_dir)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(document.render_text())
            self._say(f"已导出到 {path}", "ok")
        except OSError as exc:
            return messagebox.showerror("导出失败", str(exc))

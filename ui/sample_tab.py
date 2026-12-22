"""模式 A：单一样品测量（棒材动态法）。

保留原有参数、采集、基波提取和多频点联合拟合，并增加：
- 每个频点的相位法/幅值法 α 与互校；
- 最终综合、相位法、幅值法三套联合拟合结果；
- 加热端温度振幅实时检测与超限警告（不中止采集）；
- 参考性的扩展不确定度（含相位 0.1° 系统项）。
原始数据仍只写入会话 raw 文件，普通测量结果不自动套用标定链。
"""
from __future__ import annotations

import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np

import thermal_inversion as ti
from core import presets, replay, reporting, storage
from core.acquisition import AcquisitionRunner
from core.power import WAVEFORM_NAMES
from ui import inkchart, theme
from ui.report_view import ReportView


class SampleTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(20, 12, 20, 14))
        self.app = app
        self.f = app.f
        self.points = []
        self.runner = None
        self.session_dir = None
        self._last_snapshot = []
        self._amp_check_at = 0.0
        self._point_period = None
        self._point_simulated = False
        self._point_tec = None
        self._chart_total = None
        self._chart_photo = None
        self._chart_key = None
        self.presets = presets.all_presets()
        self._current_preset = (
            presets.DEFAULT_PRESET if presets.DEFAULT_PRESET in self.presets
            else next(iter(self.presets)))
        self._build()
        self._apply_preset()
        self.refresh_power_strip()

    # ---------------------------------------------------------- 布局
    def _build(self):
        theme.page_head(self, "单一样品", "模式 A · 棒材动态法")
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, pady=(4, 0))
        left = ttk.Frame(body, width=460)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tk.Frame(body, width=1, bg=theme.HAIR).pack(side="left", fill="y", padx=(14, 14))
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)

        self._build_left(left)
        self._build_right(right)

    def _build_left(self, parent):
        theme.section(parent, "样品与装置")
        ttk.Label(parent, text="样品预设", style="Muted.TLabel").pack(anchor="w")
        self.v_preset = tk.StringVar(value=presets.DEFAULT_PRESET)
        self.combo_preset = ttk.Combobox(
            parent, textvariable=self.v_preset,
            values=list(self.presets) + [presets.NEW_PRESET],
            state="readonly", width=24)
        self.combo_preset.pack(fill="x", pady=(2, 6))
        self.combo_preset.bind("<<ComboboxSelected>>", self._on_preset_selected)

        row = ttk.Frame(parent)
        row.pack(fill="x", pady=(0, 8))
        ttk.Label(row, text="数据源", style="Muted.TLabel").pack(side="left")
        self.lbl_source = tk.Label(row, text="", bg=theme.BG, fg=theme.INK,
                                   font=self.f["cjk_meta"])
        self.lbl_source.pack(side="left", padx=(8, 0))
        ttk.Button(row, text="更改", command=self._goto_source).pack(side="right")
        self.lbl_mapping = ttk.Label(
            parent, text="", style="Meta.TLabel", wraplength=420,
            justify="left")
        self.lbl_mapping.pack(anchor="w", pady=(0, 6))
        self.refresh_source_label()

        self.f_L = theme.NumberField(parent, "L 传感器间距", 45.00, 2, 5.0, 500.0,
                                     unit="mm", on_change=self._on_param)
        self.f_L.pack(fill="x", pady=1)
        self.f_dL = theme.NumberField(parent, "  dL 间距不确定度", 0.10, 2, 0.0, 10.0,
                                      unit="mm", on_change=self._on_param)
        self.f_dL.pack(fill="x", pady=1)

        hint = ttk.Frame(parent)
        hint.pack(fill="x", pady=(2, 8))
        self.lbl_hint_num = tk.Label(hint, text="", bg=theme.BG, fg=theme.BRICK,
                                     font=self.f["lat_small"])
        self.lbl_hint_num.pack(side="left")
        tk.Label(hint, text="  ← 此项会影响 α", bg=theme.BG, fg=theme.MUTED,
                 font=self.f["cjk_meta"]).pack(side="left")

        self.f_rho = theme.NumberField(parent, "密度 ρ", 8960, 0, 100, 30000,
                                       unit="kg/m³", on_change=self._on_param)
        self.f_rho.pack(fill="x", pady=1)
        self.f_cp = theme.NumberField(parent, "比热 cp", 385, 0, 10, 5000,
                                      unit="J/(kg·K)", on_change=self._on_param)
        self.f_cp.pack(fill="x", pady=1)

        theme.section(parent, "采集参数")
        self.f_period = theme.NumberField(
            parent, "加热周期 T（电源）", 20.0, 1, 2.0, 1000.0,
            unit="s", on_change=self._on_param)
        self.f_period.pack(fill="x", pady=1)
        self.f_period.set_readonly(True)
        self.f_skip = theme.NumberField(parent, "丢弃周期数", 5, 0, 0, 50,
                                        unit="个", on_change=self._on_param)
        self.f_skip.pack(fill="x", pady=1)
        self.f_cycles = theme.NumberField(parent, "采集周期数", 30, 0, 4, 500,
                                          unit="个", on_change=self._on_param)
        self.f_cycles.pack(fill="x", pady=1)
        self.f_dt = theme.NumberField(parent, "采样间隔", 0.20, 2, 0.10, 5.0,
                                      unit="s", on_change=self._on_param)
        self.f_dt.pack(fill="x", pady=1)
        ttk.Label(parent,
                  text="电源与周期由「电源控制」页设置，本页只读。",
                  style="Meta.TLabel", wraplength=420,
                  justify="left").pack(anchor="w", pady=(4, 0))

        self.lbl_suggest = ttk.Label(parent, text="", style="Meta.TLabel")
        self.lbl_suggest.pack(anchor="w", pady=(4, 0))
        self.lbl_plan = ttk.Label(parent, text="", style="Meta.TLabel")
        self.lbl_plan.pack(anchor="w", pady=(1, 8))

        self.btn_start = ttk.Button(parent, text="开始本点采集",
                                    style="Primary.TButton", command=self.start_point)
        self.btn_start.pack(fill="x", pady=(6, 3))
        self.btn_stop = ttk.Button(parent, text="停止（丢弃本点）",
                                   command=self.stop_point, state="disabled")
        self.btn_stop.pack(fill="x", pady=2)
        self.v_ambient = tk.BooleanVar(value=False)
        self.chk_ambient = ttk.Checkbutton(
            parent, text="拟合时使用环境温度做漂移校正",
            variable=self.v_ambient, command=self._ambient_toggled)
        self.chk_ambient.pack(anchor="w", pady=(2, 0))
        self.btn_fit = ttk.Button(parent, text="联合拟合（H=0 / H拟合对照）",
                                  command=self.fit, state="disabled")
        self.btn_fit.pack(fill="x", pady=2)
        self.btn_clear = ttk.Button(parent, text="清空测点", command=self.clear_points)
        self.btn_clear.pack(fill="x", pady=2)
        self.btn_export = ttk.Button(parent, text="导出结果", command=self.export)
        self.btn_export.pack(fill="x", pady=2)

        self.lbl_session = ttk.Label(parent, text="尚未开始", style="Meta.TLabel")
        self.lbl_session.pack(anchor="w", pady=(8, 0))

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

        strip = tk.Frame(parent, bg=theme.BG)
        strip.pack(fill="x", pady=(0, 6))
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

        frame = theme.chart_frame(parent)
        frame.pack(fill="x", before=strip)
        self.cv = theme.PaperCanvas(frame, height=250, bg=theme.CHART,
                                    theme_token="CHART", highlightthickness=0)
        self.cv.pack(fill="x")
        self.cv.bind("<Configure>", self._on_resize)
        self.after(80, self._draw_placeholder)

        theme.section(parent, "测点", pady=(12, 4), right=lambda bar:
                      ttk.Button(bar, text="删除选中", command=self.remove_point
                                 ).pack(side="left"))

        columns = ("period", "cycles", "lag", "amp", "alpha_phase",
                   "alpha_amp", "crosscheck", "hot_amp")
        self.tree = ttk.Treeview(parent, columns=columns, show="headings",
                                 height=5, style="Numeric.Treeview")
        for key, title, width in [
            ("period", "T(s)", 45), ("cycles", "周期", 65),
            ("lag", "滞后", 55), ("amp", "幅值比", 64),
            ("alpha_phase", "α相位", 85), ("alpha_amp", "α幅值", 85),
            ("crosscheck", "互校", 80), ("hot_amp", "温幅", 70),
        ]:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, minwidth=42, anchor="center", stretch=True)
        self.tree.tag_configure("warn", foreground=theme.BRICK)
        self.tree.pack(fill="x")

        theme.section(parent, "数据输出", pady=(12, 4))
        self.report_view = ReportView(parent, self.app, height=12)
        self.report_view.pack(fill="both", expand=True)

    def _goto_source(self):
        self.app.notebook.select(self.app.source_tab)

    def refresh_source_label(self):
        label = self.app.source_label()
        self.lbl_source.config(
            text=label,
            fg=theme.BRICK if self.app.is_simulated() else theme.INK)
        if hasattr(self, "lbl_mapping"):
            self.lbl_mapping.config(text=self.app.mapping_text())

    # ---------------------------------------------------------- 小工具
    def _say(self, text, level="info"):
        colour = {"fault": theme.BRICK, "ok": theme.INK,
                  "warn": theme.MUTED}.get(level, theme.INK)
        self.status.config(text=text, fg=colour)

    def _update_plan_text(self):
        try:
            period = float(self.f_period.var.get())
            skip = self.f_skip.value
            cycles = self.f_cycles.value
            dt = self.f_dt.value
        except (TypeError, ValueError, ZeroDivisionError):
            return
        total = (skip + cycles) * period
        points = total / dt if dt > 0 else 0
        self.lbl_plan.config(
            text=f"约需 {total / 60:.1f} 分，每周期取 {points:.0f} 点")

    def _sync_period_from_power(self):
        if self.runner is not None:
            return
        try:
            period = float(self.app.measurement_period())
        except (TypeError, ValueError):
            return
        self.f_period.var.set(self.f_period._fmt(period))

    def refresh_power_strip(self):
        if not all(hasattr(self, name) for name in
                   ("lbl_power", "lbl_power_info")):
            return
        session = self.app.power
        state = session.state
        cfg = session.config
        connected = session.connected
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
            offset = state.offset
            compliance = state.compliance
        else:
            waveform = cfg.waveform
            period = self.f_period.value
            amplitude = cfg.manual_amplitude
            offset = cfg.offset
            compliance = cfg.compliance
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
        """采集中的实时加热端温幅检查；只更新提示，不干预运行。"""
        if self.runner is None or not snapshot:
            return
        period = float(self._point_period or self.f_period.value)
        elapsed = self.runner.elapsed()
        if elapsed < period:
            self._set_amp_text("加热端温幅（实时）：等待一个完整周期")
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

    def _on_resize(self, _e=None):
        if not self._last_snapshot:
            self._draw_placeholder()

    def _draw_placeholder(self, text="等待采集"):
        self.cv.delete("all")
        width = max(self.cv.winfo_width(), 200)
        height = max(self.cv.winfo_height(), 100)
        self.cv.create_text(width / 2, height / 2, text=text,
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

    def _on_preset_selected(self, _event=None):
        name = self.v_preset.get()
        if name == presets.NEW_PRESET:
            created = self._new_preset_dialog()
            if not created:
                self.v_preset.set(self._current_preset)
                return
            self._reload_presets(select=created)
        self._apply_preset()

    def _reload_presets(self, select=None):
        self.presets = presets.all_presets()
        self.combo_preset["values"] = list(self.presets) + [presets.NEW_PRESET]
        if select is not None:
            self.v_preset.set(select)

    def _apply_preset(self):
        name = self.v_preset.get()
        preset = self.presets.get(name)
        if preset is None:
            name = self._current_preset
            if name not in self.presets:
                name = next(iter(self.presets))
            self.v_preset.set(name)
            preset = self.presets[name]
        self._current_preset = name
        for field, key in ((self.f_rho, "rho"), (self.f_cp, "cp"), (self.f_dL, "dL")):
            field.var.set(field._fmt(preset[key]))
        self.lbl_suggest.config(text=f"建议周期：{preset['periods']} s（至少测 2 个）")
        self._on_param()

    def _new_preset_dialog(self):
        """弹出新建材料对话框；保存成功返回材料名称，取消返回 None。"""
        current = self.presets.get(self._current_preset, {})
        dlg = tk.Toplevel(self)
        dlg.title("新建样品预设")
        dlg.transient(self.winfo_toplevel())
        dlg.resizable(False, False)
        dlg.configure(bg=theme.BG)
        body = ttk.Frame(dlg, padding=(18, 14))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="保存后会出现在样品预设下拉列表里。",
                  style="Muted.TLabel").pack(anchor="w", pady=(0, 8))

        form = ttk.Frame(body)
        form.pack(fill="x")

        label_width = theme.field_label_width([
            "材料名称", "密度 ρ (kg/m³)", "比热 cp (J/(kg·K))",
            "dL 间距不确定度 (mm)", "建议周期 (s，逗号分隔)",
            "模拟用 α (m²/s)",
        ], 21)

        def add_row(label, variable):
            row = ttk.Frame(form)
            row.pack(fill="x", pady=3)
            ttk.Label(row, text=label, width=label_width,
                      anchor="w").pack(side="left")
            entry = ttk.Entry(row, textvariable=variable)
            entry.pack(side="left", fill="x", expand=True)
            return entry

        v_name = tk.StringVar()
        v_rho = tk.StringVar(value=f"{self.f_rho.value:g}")
        v_cp = tk.StringVar(value=f"{self.f_cp.value:g}")
        v_dL = tk.StringVar(value=f"{self.f_dL.value:g}")
        v_periods = tk.StringVar(value=current.get("periods", "30, 45, 60"))
        v_alpha = tk.StringVar(value=f"{current.get('alpha', 1.15e-4):g}")

        entry_name = add_row("材料名称", v_name)
        add_row("密度 ρ (kg/m³)", v_rho)
        add_row("比热 cp (J/(kg·K))", v_cp)
        add_row("dL 间距不确定度 (mm)", v_dL)
        add_row("建议周期 (s，逗号分隔)", v_periods)
        add_row("模拟用 α (m²/s)", v_alpha)
        ttk.Label(body, text="α 只用于模拟数据（SIM），实测不看这一项。",
                  style="Muted.TLabel").pack(anchor="w", pady=(6, 0))

        result = {"name": None}

        def save():
            name = v_name.get().strip()
            try:
                values = {
                    "rho": float(v_rho.get()),
                    "cp": float(v_cp.get()),
                    "dL": float(v_dL.get()),
                    "periods": v_periods.get(),
                    "alpha": float(v_alpha.get()),
                }
            except ValueError:
                messagebox.showerror(
                    "参数无效", "ρ、cp、dL、α 都必须是数字。", parent=dlg)
                return
            try:
                name, values = presets.validate(name, values)
            except ValueError as exc:
                messagebox.showerror("参数无效", str(exc), parent=dlg)
                return
            if name in presets.load_custom() and not messagebox.askyesno(
                    "覆盖预设", f"「{name}」已经存在，要用现在的参数覆盖吗？",
                    parent=dlg):
                return
            try:
                presets.save_custom(name, values)
            except (ValueError, OSError) as exc:
                messagebox.showerror("无法保存", str(exc), parent=dlg)
                return
            result["name"] = name
            dlg.destroy()

        def cancel():
            dlg.destroy()

        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(14, 0))
        ttk.Button(buttons, text="取消", command=cancel).pack(side="right")
        ttk.Button(buttons, text="保存", command=save,
                   style="Primary.TButton").pack(side="right", padx=(0, 8))

        dlg.protocol("WM_DELETE_WINDOW", cancel)
        dlg.bind("<Escape>", lambda _e: cancel())
        dlg.bind("<Return>", lambda _e: save())
        dlg.update_idletasks()
        try:
            top = self.winfo_toplevel()
            x = top.winfo_rootx() + (top.winfo_width() - dlg.winfo_width()) // 2
            y = top.winfo_rooty() + (top.winfo_height() - dlg.winfo_height()) // 2
            dlg.geometry(f"+{max(0, x)}+{max(0, y)}")
        except tk.TclError:
            pass
        dlg.grab_set()
        entry_name.focus_set()
        dlg.wait_window()
        return result["name"]

    def _on_param(self):
        try:
            length = float(self.f_L.var.get())
            dL = float(self.f_dL.var.get())
        except ValueError:
            return
        if length > 0:
            self.lbl_hint_num.config(
                text=f"2·dL/L = {2 * dL / length * 100:.2f}%")
        self._update_plan_text()
        self.refresh_power_strip()

    def _refresh_fit_button(self):
        count = len(self.points)
        self.btn_fit.config(state="normal" if count >= 2 else "disabled")
        self.btn_fit.config(text="联合拟合（H=0 / H拟合对照）")
        self.chk_ambient.config(
            state="normal" if self.runner is None else "disabled")

    # ---------------------------------------------------------- 采集
    def _power_info_for_point(self, period):
        session = self.app.power
        state = session.state
        cfg = session.config
        caps = session.capabilities
        enabled = bool(session.connected and state.output)
        if enabled:
            waveform = state.waveform
            amplitude = state.amplitude
            offset = state.offset
            compliance = state.compliance
            actual_period = state.period
            continuous = bool(state.continuous)
        else:
            waveform = ""
            amplitude = offset = compliance = actual_period = 0.0
            continuous = False
        return {
            "enabled": enabled,
            "continuous": continuous,
            "mode": caps.control_mode,
            "waveform": waveform if enabled else "",
            "amplitude": amplitude if enabled else 0.0,
            "offset": offset if enabled else 0.0,
            "compliance": compliance if enabled else 0.0,
            "period": actual_period if enabled else 0.0,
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
        preset = self.presets.get(self.v_preset.get())
        if preset is None:
            return messagebox.showinfo(
                "未选择材料", "请先选择一个样品预设，或者用「新建材料…」新建并保存一个。")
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
            source = self.app.make_source(
                alpha=preset["alpha"],
                length=self.f_L.value / 1000)
        except Exception as exc:
            return messagebox.showerror("数据源未就绪", str(exc))

        if self.session_dir is None or getattr(self, "_session_sim", None) != simulated:
            if self.session_dir is not None:
                # 数据源类型变了：开新会话，避免实测与模拟数据落进同一个会话
                self.points.clear()
                self._refresh_tree()
                self._refresh_fit_button()
            self.session_dir, _ = storage.new_session(
                storage.MODE_SAMPLE, self.v_preset.get(), simulated=simulated)
            self._session_sim = simulated
            self.lbl_session.config(
                text=f"会话：{self.session_dir.name}（{'模拟' if simulated else '实测'}）")
        storage.write_meta(self.session_dir, {
            "simulated": simulated,
            "mode": storage.MODE_SAMPLE,
            "label": self.v_preset.get(),
            "sample": self.v_preset.get(),
            "L_mm": self.f_L.value, "dL_mm": self.f_dL.value,
            "rho": self.f_rho.value, "cp": self.f_cp.value,
            "source": source_name,
            "channel_map": self.app.channel_map_entries(),
            "channel_map_text": self.app.mapping_text(),
            "skip": self.f_skip.value,
            "cycles": self.f_cycles.value,
            "dt_s": self.f_dt.value,
            "power_control": "external_manual",
            "tec_auto": tec_info["enabled"],
            "tec_continuous": tec_info["continuous"],
            "tec_mode": tec_info["mode"],
            "tec_waveform": tec_info["waveform"],
            "tec_amplitude_mA": tec_info["amplitude"] * 1000.0,
            "tec_offset_mA": tec_info["offset"] * 1000.0,
            "tec_compliance_V": tec_info["compliance"],
            "tec_source": power_name,
            "tec_backend_id": power_caps.backend_id,
        })

        stamp = time.strftime("%Y%m%d_%H%M%S")
        raw = storage.unique_path(self.session_dir, f"raw_T{period:g}s_{stamp}")
        self._last_raw = raw
        header = [
            f"样品={self.v_preset.get()}, L={self.f_L.value:.2f}mm, "
            f"dL={self.f_dL.value:.2f}mm, rho={self.f_rho.value:g}, "
            f"cp={self.f_cp.value:g}",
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
        self._point_tec = tec_info
        self._point_period = period
        self._point_simulated = simulated
        self._point_compliance_hit = False
        self._compliance_warned = False
        self._chart_total = total
        self._chart_key = None
        self.runner = AcquisitionRunner(source, period, dt, total,
                                        raw_path=raw, header_lines=header)
        try:
            self.runner.start()
        except Exception as exc:
            self.runner = None
            return messagebox.showerror("无法打开数据源", str(exc))
        self.refresh_power_strip()
        self._amp_check_at = 0.0
        self._set_amp_text("加热端温幅（实时）：等待一个完整周期")
        self.progress["value"] = 0
        self.btn_start.config(state="disabled")
        self.btn_stop.config(state="normal")
        self.btn_fit.config(state="disabled")
        self.chk_ambient.config(state="disabled")
        self._say(f"采集中：T = {period:g} s，共 {total/60:.1f} 分（原始数据 → {raw.name}）")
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
        self.btn_stop.config(state="disabled")
        self.btn_start.config(state="normal")
        self.progress["value"] = 0
        if runner.error:
            self._say(runner.error, "fault")
            messagebox.showerror("采集中止", f"{runner.error}\n\n已采到的数据在：\n"
                                             f"{runner.raw_path}")
        else:
            self._finish_point(snapshot)
        self._point_period = None
        self._refresh_fit_button()

    def stop_point(self):
        if self.runner is None:
            return
        runner = self.runner
        self.runner = None
        runner.stop()
        self._point_period = None
        self.btn_start.config(state="normal")
        self.btn_stop.config(state="disabled")
        self.chk_ambient.config(state="normal")
        self.progress["value"] = 0
        self._set_amp_text("加热端温幅：采集已停止")
        self._say(f"已停止，本点未计入拟合（原始数据保留在 {runner.raw_path.name}）",
                  "warn")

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
        self._refresh_fit_button()
        messagebox.showerror(
            "电源输出丢失",
            f"电源输出丢失：{reason}\n\n本点未计入拟合，原始数据保留在：\n"
            f"{raw}")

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
        lo, hi = finite.min() - 0.2, finite.max() + 0.2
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

        # 网格：淡墨横线，底部用一条金线收束，像手稿的ruled paper。
        for index in range(4):
            fraction = index / 3.0
            y = top + (bottom - top) * fraction
            value = hi - (hi - lo) * fraction
            self.cv.create_line(left, y, right, y,
                                fill=(theme.GOLD if index == 3 else theme.HAIR),
                                width=1)
            self.cv.create_text(left - 9, y, text=f"{value:.1f}",
                                anchor="e", fill=theme.MUTED,
                                font=self.f["lat_tick"])

        # 数据墨线：按完整采集时长固定横轴，避免每次刷新整条图缩放。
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
        else:                            # Pillow 不可用时的朴素回退
            for column, colour in ((1, theme.BRICK), (2, theme.INK),
                                   (3, theme.GOLD)):
                x = left + data[:, 0] / total * (right - left)
                y = bottom - (data[:, column] - lo) / (hi - lo) * (bottom - top)
                valid = np.isfinite(y)
                if valid.any():
                    self.cv.create_line(
                        *np.c_[x[valid], y[valid]].ravel().tolist(),
                        fill=colour, width=2)

        # 顶部两行图例：加热端/冷端一行，环境单独一行，不压曲线。
        mid = (left + right) / 2
        legend_y = 18
        inkchart.draw_legend_entry(
            self.cv, left, mid - 18, legend_y, theme.BRICK, "加热端",
            theme.dual_temp_text(data[-1, 1], 2), self.f)
        inkchart.draw_legend_entry(
            self.cv, mid + 4, right, legend_y, theme.INK, "冷端",
            theme.dual_temp_text(data[-1, 2], 2), self.f)
        inkchart.draw_legend_entry(
            self.cv, left, right, legend_y + 20, theme.GOLD, "环境",
            theme.dual_temp_text(data[-1, 3], 2), self.f)

        # 坐标说明放在底部，不与曲线或图例相交。
        x_label_y = bottom + 16
        self.cv.create_text(left, x_label_y, text="0", anchor="w",
                            fill=theme.MUTED, font=self.f["lat_tick"])
        total_text = (f"{total / 60:.1f} min" if total >= 120
                      else f"{total:g} s")
        self.cv.create_text(right, x_label_y, text=total_text, anchor="e",
                            fill=theme.MUTED, font=self.f["lat_tick"])

    def _finish_point(self, snapshot):
        period = float(self._point_period or self.f_period.value)
        if len(snapshot) < 50:
            self._say("数据太少，本点作废", "fault")
            return
        data = np.asarray(snapshot, dtype=float)
        t, hot, cold = data[:, 0], data[:, 1], data[:, 2]
        ambient_all = data[:, 3] if data.shape[1] > 3 else np.full(len(data), np.nan)
        try:
            keep = data[:, 0] >= data[0, 0] + self.f_skip.value * period
            t, hot, cold = ti.trim(t, hot, cold, period, self.f_skip.value)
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

        dual = ti.dual_alpha(ratio, period, self.f_L.value / 1000)
        hot_amplitude = ti.fundamental_amplitude(t, hot, 1.0 / period)
        hot_warning = bool(np.isfinite(hot_amplitude)
                           and hot_amplitude > ti.TEMP_AMPLITUDE_LIMIT)
        tec = getattr(self, "_point_tec", None) or {}
        self.points.append(dict(
            period=period, ratio=ratio, s_log=s_log, s_phase=s_phase,
            cycles=n, samples=len(snapshot),
            raw=str(getattr(self, "_last_raw", "")),
            alpha_phase=dual["alpha_phase"],
            alpha_amplitude=dual["alpha_amplitude"],
            crosscheck=dual["crosscheck"],
            crosscheck_warning=dual["crosscheck_warning"],
            hot_amplitude=hot_amplitude,
            hot_amplitude_warning=hot_warning,
            tec_enabled=bool(tec.get("enabled")),
            tec_source=tec.get("source_name", ""),
            tec_backend_id=tec.get("backend_id", ""),
            tec_mode=tec.get("mode", "current"),
            tec_waveform=tec.get("waveform", ""),
            tec_amplitude_mA=float(tec.get("amplitude", 0.0)) * 1000.0,
            tec_offset_mA=float(tec.get("offset", 0.0)) * 1000.0,
            tec_compliance_V=float(tec.get("compliance", 0.0)),
            tec_compliance_hit=bool(
                getattr(self, "_point_compliance_hit", False)),
            cold_amplitude=cold_amplitude,
            ambient_drift_per_period=ambient_drift,
            ambient_range=ambient_range,
            skip=self.f_skip.value))
        self.points.sort(key=lambda p: p["period"])
        self._refresh_tree()
        lag = dual["lag_deg"]
        amplitude = dual["amplitude_ratio"]
        message = (f"本点完成：T = {period:g} s，{n} 个周期，"
                   f"相位滞后 {lag:.1f}°，幅值比 {amplitude:.3f}，"
                   f"加热端温幅 {hot_amplitude:.2f} °C")
        judge = []
        if dual["crosscheck_warning"]:
            judge.append(f"互校偏差 {dual['crosscheck']*100:.1f}% > 5%（判废）")
        if lag > 180:
            judge.append("相位滞后 > 180°")
        if amplitude < 0.05:
            judge.append("幅值比 < 0.05")
        if judge:
            message += "   ← " + "；".join(judge) + "（数据保留）"
            if hot_warning:
                message += f"；加热端温幅 > {ti.TEMP_AMPLITUDE_LIMIT:g} °C（警告）"
            self._say(message, "fault")
        elif hot_warning:
            self._say(message + f"   ← 超过 {ti.TEMP_AMPLITUDE_LIMIT:g} °C（警告，数据保留）",
                      "warn")
        else:
            self._say(message, "ok")
        self._set_amp_text(
            f"加热端温幅（稳态）：{hot_amplitude:.2f} °C"
            + (f"（> {ti.TEMP_AMPLITUDE_LIMIT:g} °C，警告）" if hot_warning else ""),
            hot_warning)

    def _refresh_tree(self):
        self.tree.delete(*self.tree.get_children())
        length = self.f_L.value / 1000
        for point in self.points:
            dual = ti.dual_alpha(point["ratio"], point["period"], length)
            hot = point.get("hot_amplitude")
            try:
                hot = float(hot)
            except (TypeError, ValueError):
                hot = float("nan")
            cross = dual["crosscheck"]
            cross_warning = dual["crosscheck_warning"]
            hot_warning = bool(np.isfinite(hot)
                               and hot > ti.TEMP_AMPLITUDE_LIMIT)
            weak = (dual["lag_deg"] > 180
                    or dual["amplitude_ratio"] < 0.05)
            tags = ("warn",) if (cross_warning or hot_warning or weak) else ()
            cross_text = (f"{cross*100:.2f}%" + ("!" if cross_warning else "")
                          if np.isfinite(cross) else "—")
            hot_text = (f"{hot:.2f}" + ("!" if hot_warning else "")
                        if np.isfinite(hot) else "—")
            self.tree.insert("", "end", tags=tags, values=(
                f"{point['period']:g}", point["cycles"],
                f"{dual['lag_deg']:.1f}", f"{dual['amplitude_ratio']:.3f}",
                f"{dual['alpha_phase']:.3e}",
                f"{dual['alpha_amplitude']:.3e}",
                cross_text, hot_text))

    def remove_point(self):
        selection = self.tree.selection()
        if not selection:
            return
        del self.points[self.tree.index(selection[0])]
        self._refresh_tree()
        self._refresh_fit_button()

    def clear_points(self):
        self.points.clear()
        self._refresh_tree()
        self._refresh_fit_button()
        if self.runner is None:
            self._set_amp_text("加热端温幅：—")

    # ---------------------------------------------------------- 拟合
    def _ambient_toggled(self):
        if self.points:
            self.report_view.set_placeholder(
                "环境漂移校正选项已改变，请重新点击「联合拟合」。\n"
                "原始测点表保持不变，是否使用环境项由本次拟合决定。",
                reset_visible=True)
            self._say("环境漂移校正选项已改变，请重新拟合", "warn")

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
        periods = {round(float(point["period"]), 6) for point in self.points}
        if len(periods) < 2:
            detail = "至少需要 2 个不同周期的测点。"
            if self.points:
                detail += f"（当前只有 {len(periods)} 个不同周期）"
            return messagebox.showinfo("测点不足", detail)
        use_ambient = bool(self.v_ambient.get())
        try:
            fit_points = self._fit_points()
            info, report = ti.analyse_points_details(
                fit_points, self.f_rho.value, self.f_cp.value,
                free=None,
                start=dict(alpha=None, L=self.f_L.value / 1000, tau=0.0, H=None),
                dL=self.f_dL.value)
        except SystemExit as exc:
            return messagebox.showerror("拟合失败", str(exc) or "数据不足")
        except Exception as exc:
            return messagebox.showerror("拟合失败", f"{type(exc).__name__}: {exc}")

        ok = bool(info["passed"])
        if not ok:
            reason = info["failures"][0] if info["failures"] else "见下方报告"
            if len(info["failures"]) > 1:
                reason += " 等"
            self._say(
                f"拟合完成，触发判废：{reason}（原数据保留，详见报告）", "fault")
        elif info["warnings"]:
            self._say("拟合完成，有警告（温度振幅等；原数据保留）", "warn")
        else:
            self._say("拟合完成，判定通过", "ok")
        if use_ambient:
            self._say("本次拟合已使用环境端温度回归；原始数据未改", "info")

        if self.session_dir is not None:
            point_payloads = []
            for index, p in enumerate(fit_points):
                row = (info["points"][index]
                       if index < len(info["points"]) else {})
                point_payloads.append({
                    "period": p["period"], "cycles": p["cycles"],
                    "ratio_re": float(p["ratio"].real),
                    "ratio_im": float(p["ratio"].imag),
                    "raw": p.get("raw", ""),
                    "alpha_phase": row.get("alpha_phase", p.get("alpha_phase")),
                    "alpha_amplitude": row.get(
                        "alpha_amplitude", p.get("alpha_amplitude")),
                    "crosscheck": row.get("crosscheck", p.get("crosscheck")),
                    "crosscheck_warning": row.get(
                        "crosscheck_warning", p.get("crosscheck_warning")),
                    "hot_amplitude": row.get(
                        "hot_amplitude", p.get("hot_amplitude")),
                    "hot_amplitude_warning": row.get(
                        "hot_amplitude_warning", p.get("hot_amplitude_warning")),
                    "tec_enabled": p.get("tec_enabled", False),
                    "tec_source": p.get("tec_source", ""),
                    "tec_backend_id": p.get("tec_backend_id", ""),
                    "tec_mode": p.get("tec_mode", "current"),
                    "tec_waveform": p.get("tec_waveform", ""),
                    "tec_amplitude_mA": p.get("tec_amplitude_mA", 0.0),
                    "tec_offset_mA": p.get("tec_offset_mA", 0.0),
                    "tec_compliance_V": p.get("tec_compliance_V", 0.0),
                    "tec_compliance_hit": p.get("tec_compliance_hit", False),
                    "ambient_correction": use_ambient,
                    "cold_amplitude": p.get("cold_amplitude"),
                    "ambient_drift_per_period": p.get(
                        "ambient_drift_per_period"),
                    "ambient_range": p.get("ambient_range"),
                })
            combined = info["combined"]
            phase = info["phase"]
            amplitude = info["amplitude"]
            reference = info.get("reference") or {}
            h_zero = info.get("H_zero")
            h_free = info.get("H_free")
            storage.write_result(self.session_dir, {
                "mode": storage.MODE_SAMPLE,
                "passed": ok,
                "points": point_payloads,
                "ambient_correction": use_ambient,
                "ambient_correction_method": (
                    "T_amb（环境端）作为额外基线回归项（仅分析）"
                    if use_ambient else ""),
                "L_mm": self.f_L.value, "dL_mm": self.f_dL.value,
                "rho": self.f_rho.value, "cp": self.f_cp.value,
                "skip": self.f_skip.value, "cycles": self.f_cycles.value,
                "dt_s": self.f_dt.value,
                "power_control": "external_manual",
                "tec_auto": bool(any(p.get("tec_enabled") for p in self.points)),
                "tec_source": next((
                    p.get("tec_source") for p in self.points
                    if p.get("tec_enabled") and p.get("tec_source")), ""),
                "tec_backend_id": next((
                    p.get("tec_backend_id") for p in self.points
                    if p.get("tec_enabled") and p.get("tec_backend_id")), ""),
                "alpha_combined": combined["alpha"],
                "alpha_phase": phase["alpha"],
                "alpha_amplitude": amplitude["alpha"],
                "sigma_alpha_combined": combined["sigma_alpha"],
                "sigma_alpha_phase": phase["sigma_alpha"],
                "sigma_alpha_amplitude": amplitude["sigma_alpha"],
                "k_combined": combined["k"],
                "k_phase": phase["k"],
                "k_amplitude": amplitude["k"],
                "sigma_k_combined": combined["sigma_k"],
                "sigma_k_phase": phase["sigma_k"],
                "sigma_k_amplitude": amplitude["sigma_k"],
                "alpha_H0": h_zero["alpha"] if h_zero else None,
                "k_H0": h_zero["k"] if h_zero else None,
                "alpha_H_free": h_free["alpha"] if h_free else None,
                "k_H_free": h_free["k"] if h_free else None,
                "H_zero_error": info.get("H_zero_error"),
                "H_free_error": info.get("H_free_error"),
                "reference_alpha": reference.get("alpha"),
                "reference_sigma_alpha": reference.get("sigma_alpha"),
                "temperature_limit": info["temperature_limit"],
                "warnings": list(info["warnings"]),
                "failures": list(info["failures"]),
                "analysis": ti.methods_for_json(info),
                "report": report,
            })
            document = reporting.from_session(self.session_dir)
            storage.write_report(self.session_dir, document.render_text())
            self.report_view.set_document(document)

    def export(self):
        if self.session_dir is None:
            return messagebox.showinfo("没有数据", "先采集测点。")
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
            messagebox.showerror("导出失败", str(exc))

    def reset_session(self):
        self.session_dir = None
        self._session_sim = None
        self._last_raw = None
        self._last_snapshot = []
        self.points.clear()
        self._refresh_tree()
        self._refresh_fit_button()
        self.lbl_session.config(text="尚未开始")
        self._set_amp_text("加热端温幅：—")
        self._draw_placeholder()
        self.report_view.set_placeholder(
            "当前会话已在历史实验页删除；下一次采集会新建会话。\n"
            "输入 L 与参数 → 逐个周期点击「开始本点采集」→ 至少 2 个测点后"
            "点击「联合拟合」，结果会按照三段式显示在这里。", reset_visible=True)

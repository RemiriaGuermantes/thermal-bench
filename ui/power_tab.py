"""电源控制页：可配置的信号源、开关量输出和电源权限。

真实设备由 ``power_profiles/`` 中的 JSON 配置描述。内置的模拟电源支持
1 A / 30 V，默认合规电压 20 V。当前模式（恒流）显示幅值、偏置和合规电压；
开关量（继电器）模式只显示输出开关和周期。
"""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core import i18n, power_calc
from core.runtime import open_path
from core.power import (WAVEFORM_KEYS, WAVEFORM_NAMES,
                        backend_id_from_label, backend_label, backend_labels,
                        backend_spec, create_power_controller,
                        ensure_profile_directory, reload_profiles)
from ui import inkchart, theme


class PowerTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(20, 12, 20, 14))
        self.app = app
        self.f = app.f
        self.session = app.power
        self.polling = True
        self._last_sig = None
        self._preview_photo = None
        self._shown_events = 0
        self._cards_mode = None
        self._suggested_current = None
        self._build()
        self._sync_from_config()
        self._refresh_cards()
        self._draw_preview()
        self.after(300, self._loop)

    # ---------------------------------------------------------- 布局
    def _build(self):
        theme.page_head(self, "电源控制", "可配置电源")
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, pady=(4, 0))
        left = ttk.Frame(body, width=430)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tk.Frame(body, width=1, bg=theme.HAIR).pack(side="left", fill="y",
                                                       padx=(14, 14))
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)
        self._build_left(left)
        self._build_right(right)

    def _build_left(self, parent):
        theme.section(parent, "电源配置")
        self.v_backend = tk.StringVar(
            value=backend_label(self.session.config.backend_id))
        self.combo_backend = ttk.Combobox(
            parent, textvariable=self.v_backend, state="readonly",
            values=backend_labels())
        self.combo_backend.pack(fill="x", pady=(0, 4))
        self.combo_backend.bind("<<ComboboxSelected>>", self._on_backend_change)

        self.lbl_capabilities = ttk.Label(
            parent, text="", style="Meta.TLabel", wraplength=420,
            justify="left")
        self.lbl_capabilities.pack(anchor="w", pady=(0, 4))

        row = ttk.Frame(parent)
        row.pack(fill="x", pady=(2, 2))
        self.btn_connect = ttk.Button(row, text="连接",
                                      command=self.toggle_connect)
        self.btn_connect.pack(side="left", fill="x", expand=True)
        self.lbl_link = tk.Label(row, text="未连接", bg=theme.BG,
                                 fg=theme.MUTED, font=self.f["cjk_meta"])
        self.lbl_link.pack(side="left", padx=(8, 0))

        row2 = ttk.Frame(parent)
        row2.pack(fill="x", pady=(0, 3))
        self.btn_reload = ttk.Button(row2, text="重新载入",
                                     command=self.reload_profile_files)
        self.btn_reload.pack(side="left", fill="x", expand=True, padx=(0, 3))
        self.btn_open = ttk.Button(row2, text="配置目录",
                                   command=self.open_profile_folder)
        self.btn_open.pack(side="left", fill="x", expand=True, padx=(3, 0))
        self.idn_holder = ttk.Frame(parent)
        self.idn_holder.pack(fill="x")
        self.lbl_idn = tk.Label(
            self.idn_holder, text="", bg=theme.BG, fg=theme.MUTED,
            font=self.f["cjk_meta"], anchor="w", wraplength=400,
            justify="left")

        theme.section(parent, "输出参数")
        self.f_test_period = theme.NumberField(
            parent, "输出周期", 30.0, 1, 2.0, 1000.0, unit="s",
            on_change=self._on_config)
        self.f_test_period.pack(fill="x", pady=1)

        self.current_box = ttk.Frame(parent)
        self.current_box.pack(fill="x")
        self.wave_frame = ttk.Frame(self.current_box)
        ttk.Label(self.wave_frame, text="波形",
                  style="Muted.TLabel").pack(anchor="w")
        self.v_waveform = tk.StringVar()
        self.combo_waveform = ttk.Combobox(
            self.wave_frame, textvariable=self.v_waveform, state="readonly",
            values=[WAVEFORM_NAMES["square"], WAVEFORM_NAMES["sine"]])
        self.combo_waveform.pack(fill="x", pady=(2, 2))
        self.combo_waveform.bind("<<ComboboxSelected>>", self._on_config)
        self.f_test_amp = theme.NumberField(
            self.current_box, "幅值", 0.1000, 4, 0.0001, 1.0, unit="A",
            on_change=self._on_config)
        self.f_offset = theme.NumberField(
            self.current_box, "偏置", 0.0, 4, -1.0, 1.0, unit="A",
            on_change=self._on_config)
        self.f_compliance = theme.NumberField(
            self.current_box, "合规电压", 20.0, 2, 0.1, 30.0, unit="V",
            on_change=self._on_config)

        buttons = ttk.Frame(parent)
        buttons.pack(fill="x", pady=(5, 2))
        self.btn_continuous = ttk.Button(
            buttons, text="开启持续输出", style="Primary.TButton",
            command=self.start_continuous)
        self.btn_continuous.pack(side="left", fill="x", expand=True,
                                 padx=(0, 3))
        self.btn_stop = ttk.Button(buttons, text="立即关断",
                                   command=self.stop_output)
        self.btn_stop.pack(side="left", fill="x", expand=True, padx=(3, 0))
        self.btn_test = ttk.Button(parent, text="2周期短测",
                                   command=self.test_output)
        self.btn_test.pack(fill="x", pady=(0, 3))

        self.suggest_box = ttk.Frame(parent)
        self.suggest_box.pack(fill="x", pady=(5, 0))
        suggest_fields = ttk.Frame(self.suggest_box)
        suggest_fields.pack(fill="x", pady=1)
        self.f_target = theme.NumberField(
            suggest_fields, "目标温幅", 5.0, 1, 0.1, 15.0,
            unit="°C", on_change=self._on_config, width=6, label_width=9)
        self.f_target.pack(side="left", fill="x", expand=True)
        self.f_coeff = theme.NumberField(
            suggest_fields, "泵热系数", 10.0, 1, 0.1, 100.0,
            unit="W/A", on_change=self._on_config, width=6, label_width=9)
        if i18n.language() in ("en", "de"):
            # Cardo Bold labels are wider than the Chinese/CJK fallback;
            # put target and coefficient on separate rows so units never clip.
            self.f_target.pack_forget()
            self.f_target.pack(fill="x", pady=1)
            self.f_coeff.pack(fill="x", pady=1)
        else:
            self.f_coeff.pack(side="left", fill="x", expand=True, padx=(8, 0))
        suggest_row = ttk.Frame(self.suggest_box)
        suggest_row.pack(fill="x", pady=(3, 0))
        self.lbl_suggest = tk.Label(
            suggest_row, text="建议电流：—", bg=theme.BG, fg=theme.MUTED,
            font=self.f["cjk_meta"], anchor="w")
        self.lbl_suggest.pack(side="left", fill="x", expand=True)
        self.btn_use_suggest = ttk.Button(
            suggest_row, text="采用建议", command=self._adopt_suggestion)
        self.btn_use_suggest.pack(side="right")

    def _build_right(self, parent):
        self._cards_area = ttk.Frame(parent)
        self._cards_area.pack(fill="x")
        self._build_cards(False)
        theme.section(parent, "设定波形")
        frame = theme.chart_frame(parent)
        frame.pack(fill="x")
        self.cv = theme.PaperCanvas(frame, height=190, bg=theme.CHART,
                                    theme_token="CHART", highlightthickness=0)
        self.cv.pack(fill="x")
        self.cv.bind("<Configure>", lambda _e: self._draw_preview())

        theme.section(parent, "事件记录", pady=(12, 4), right=lambda bar:
                      ttk.Button(bar, text="保存记录", command=self.save_log
                                 ).pack(side="left"))
        wrap = theme.thin_frame(parent, theme.HAIR)
        wrap.pack(fill="both", expand=True)
        self.log = tk.Text(wrap, height=10, wrap="word",
                           font=self.f["cjk_small"], bg=theme.FIELD,
                           fg=theme.INK, relief="flat", borderwidth=0,
                           padx=12, pady=8)
        self.log.pack(fill="both", expand=True)
        self.log.tag_configure("fault", foreground=theme.BRICK)
        self.log.tag_configure("cmd", foreground=theme.INK)
        self.log.tag_configure("info", foreground=theme.MUTED)

    def _build_cards(self, is_switch):
        for child in list(self._cards_area.winfo_children()):
            child.destroy()
        self.cards = {}
        self._cards_mode = "switch" if is_switch else "current"
        keys = [("link", "连接"), ("output", "输出"), ("period", "周期")]
        if not is_switch:
            keys = [
                ("link", "连接"), ("output", "输出"),
                ("waveform", "波形"), ("period", "周期"),
                ("amplitude", "幅值"), ("compliance", "合规电压"),
            ]
        cards = ttk.Frame(self._cards_area)
        cards.pack(fill="x")
        cards.columnconfigure(0, weight=1, uniform="power-card")
        cards.columnconfigure(2, weight=1, uniform="power-card")
        rows = max(1, (len(keys) + 1) // 2)
        tk.Frame(cards, width=1, bg=theme.HAIR).grid(
            row=0, column=1, rowspan=rows, sticky="ns", padx=(14, 14),
            pady=(4, 0))
        for number, (key, title) in enumerate(keys):
            row, column = number // 2, (number % 2) * 2
            cell = tk.Frame(cards, bg=theme.BG)
            cell.grid(row=row, column=column, sticky="nsew", pady=(0, 9))
            tk.Frame(cell, height=1, bg=theme.HAIR).pack(fill="x", pady=(0, 6))
            tk.Label(cell, text=title, bg=theme.BG, fg=theme.MUTED,
                     font=self.f["cjk_meta"]).pack(anchor="w")
            numeric = key in ("period", "amplitude", "compliance")
            value = tk.Label(cell, text="—", bg=theme.BG, fg=theme.INK,
                             font=self.f["lat_value"] if numeric
                             else self.f["cjk_value"])
            value.pack(anchor="w", pady=(2, 0))
            self.cards[key] = value

    # ---------------------------------------------------------- 配置与权限
    @staticmethod
    def _current_text(amps):
        value = float(amps)
        return f"{value:.4f} A" if abs(value) < 1.0 else f"{value:.3f} A"

    @staticmethod
    def _capability_text(caps):
        max_period = 1.0 / caps.min_frequency
        min_period = 1.0 / caps.max_frequency
        if caps.is_switch:
            return f"开关量 · {min_period:g}–{max_period:g} s"
        return (f"{caps.min_current:g}–{caps.max_current:g} A · "
                f"≤{caps.max_compliance:g} V · "
                f"{min_period:g}–{max_period:g} s")

    def _selected_backend_id(self):
        return backend_id_from_label(self.v_backend.get())

    def _backend_caps(self):
        return self.session.capabilities if self.session.connected \
            else backend_spec(self._selected_backend_id()).capabilities

    def _sync_backend_ui(self):
        backend_id = self._selected_backend_id()
        spec = backend_spec(backend_id)
        caps = (self.session.capabilities if self.session.connected
                else spec.capabilities)
        self.lbl_capabilities.config(text=self._capability_text(caps))
        allowed = [WAVEFORM_NAMES[item] for item in caps.waveforms
                   if item in WAVEFORM_NAMES]
        self.combo_waveform.configure(values=allowed)
        if self.v_waveform.get() not in allowed:
            self.v_waveform.set(WAVEFORM_NAMES["square"])
            self.session.config.waveform = "square"
        if not caps.is_switch:
            self.f_test_amp.set_bounds(1e-4, caps.max_current)
            self.f_offset.set_bounds(caps.min_current, caps.max_current)
            self.f_compliance.set_bounds(caps.min_compliance,
                                         caps.max_compliance)
        self._layout_for_mode(caps)
        self._draw_preview()

    def _layout_for_mode(self, caps):
        for child in (self.wave_frame, self.f_test_amp, self.f_offset,
                      self.f_compliance):
            child.pack_forget()
        if not caps.is_switch:
            if len(caps.waveforms) > 1:
                self.wave_frame.pack(fill="x")
            for field in (self.f_test_amp, self.f_offset, self.f_compliance):
                field.pack(fill="x", pady=1)
            if self.suggest_box.winfo_manager() == "":
                self.suggest_box.pack(fill="x")
        else:
            self.suggest_box.pack_forget()
        if self._cards_mode != ("switch" if caps.is_switch else "current"):
            self._build_cards(caps.is_switch)

    def _on_backend_change(self, _event=None):
        if self.session.connected:
            self.v_backend.set(
                backend_label(self.session.capabilities.backend_id))
            return messagebox.showinfo(
                "先断开电源", "切换电源配置前请先断开当前连接。")
        try:
            backend_id = self._selected_backend_id()
        except Exception as exc:
            self.v_backend.set(
                backend_label(self.session.config.backend_id))
            return messagebox.showerror("配置无效", str(exc))
        self.session.config.backend_id = backend_id
        self._sync_backend_ui()
        self._on_config()
        self._refresh_cards()
        self._draw_preview()

    def _sync_from_config(self):
        cfg = self.session.config
        try:
            label = backend_label(cfg.backend_id)
        except Exception:
            cfg.backend_id = "sim"
            label = backend_label("sim")
        self.v_backend.set(label)
        self.v_waveform.set(WAVEFORM_NAMES.get(cfg.waveform,
                                               WAVEFORM_NAMES["square"]))
        self.f_test_amp.var.set(self.f_test_amp._fmt(cfg.manual_amplitude))
        self.f_offset.var.set(self.f_offset._fmt(cfg.offset))
        self.f_compliance.var.set(self.f_compliance._fmt(cfg.compliance))
        self.f_test_period.var.set(self.f_test_period._fmt(cfg.test_period))
        self.f_target.var.set(self.f_target._fmt(cfg.target_amplitude))
        self.f_coeff.var.set(self.f_coeff._fmt(cfg.tec_coeff))
        self._sync_backend_ui()

    def reload_profile_files(self):
        if self.session.connected:
            return messagebox.showinfo(
                "先断开电源", "重新载入配置前请先断开当前连接。")
        errors = reload_profiles()
        self.combo_backend.configure(values=backend_labels())
        config = self.session.config
        try:
            label = backend_label(config.backend_id)
        except Exception:
            config.backend_id = "sim"
            label = backend_label("sim")
        self.v_backend.set(label)
        self._sync_backend_ui()
        self._on_config()
        self._refresh_cards()
        self._draw_preview()
        if errors:
            messagebox.showwarning("配置文件错误", "\n".join(errors))

    def open_profile_folder(self):
        directory = ensure_profile_directory()
        try:
            open_path(directory)
        except Exception as exc:
            messagebox.showerror("无法打开目录", str(exc))

    def _waveform_key(self):
        return WAVEFORM_KEYS.get(self.v_waveform.get(), "square")

    def _on_config(self, _event=None):
        cfg = self.session.config
        caps = self._backend_caps()
        if caps.is_switch:
            cfg.waveform = "square"
        else:
            cfg.waveform = self._waveform_key()
            cfg.manual_amplitude = self.f_test_amp.value
            cfg.offset = self.f_offset.value
            cfg.compliance = self.f_compliance.value
        cfg.test_period = self.f_test_period.value
        cfg.target_amplitude = self.f_target.value
        cfg.tec_coeff = self.f_coeff.value
        self._update_suggestion()
        self._draw_preview()
        refresh = getattr(self.app, "refresh_power_strips", None)
        if refresh is not None:
            refresh()

    # ---------------------------------------------------------- 建议电流
    def _sample_values(self):
        sample = getattr(self.app, "sample_tab", None)
        if sample is None or not hasattr(sample, "presets"):
            return None
        try:
            preset = sample.presets.get(sample.v_preset.get())
            if preset is None:
                return None
            return {
                "alpha": float(preset["alpha"]),
                "rho": float(sample.f_rho.value),
                "cp": float(sample.f_cp.value),
                "length_m": float(sample.f_L.value) / 1000.0,
            }
        except (AttributeError, KeyError, TypeError, ValueError):
            return None

    def _update_suggestion(self):
        if not hasattr(self, "lbl_suggest"):
            return
        caps = self._backend_caps()
        sample = self._sample_values() if not caps.is_switch else None
        result = None
        if sample is not None:
            cfg = self.session.config
            try:
                result = power_calc.suggest_current(
                    alpha=sample["alpha"], rho=sample["rho"],
                    cp=sample["cp"], length_m=sample["length_m"],
                    period=self.f_test_period.value,
                    target_amplitude=cfg.target_amplitude,
                    tec_coeff=cfg.tec_coeff, waveform=cfg.waveform,
                    offset=cfg.offset, max_current=caps.max_current,
                    min_current=caps.min_current,
                    waveforms=caps.waveforms)
            except (ValueError, TypeError, ZeroDivisionError):
                result = None
        self._suggested_current = result
        if result is None:
            self.lbl_suggest.config(text="建议电流：—", fg=theme.MUTED)
            if hasattr(self, "btn_use_suggest"):
                self.btn_use_suggest.config(state="disabled")
            return
        text = f"建议电流：{result['current']:.3f} A"
        if result["capped"]:
            text += "（限幅）"
        self.lbl_suggest.config(
            text=text, fg=theme.BRICK if result["capped"] else theme.INK)
        if hasattr(self, "btn_use_suggest"):
            self.btn_use_suggest.config(
                state="disabled" if self.session.state.output
                or caps.is_switch else "normal")

    def _adopt_suggestion(self):
        if self.session.state.output or self._suggested_current is None:
            return
        value = min(self.f_test_amp.high,
                    max(self.f_test_amp.low,
                        self._suggested_current["current"]))
        self.f_test_amp.var.set(self.f_test_amp._fmt(value))
        self._on_config()

    # ---------------------------------------------------------- 连接与输出
    def toggle_connect(self):
        if self.session.connected:
            if self.app.formal_measurement_active():
                return messagebox.showinfo(
                    "测量进行中", "请先在测量页停止采集，再断开电源。")
            self.session.disconnect()
        else:
            try:
                backend_id = self._selected_backend_id()
            except Exception as exc:
                return messagebox.showerror("配置无效", str(exc))
            self.session.config.backend_id = backend_id
            try:
                controller = create_power_controller(
                    backend_id, self.session.config)
                self.session.connect(controller)
            except Exception as exc:
                return messagebox.showerror("连接失败", str(exc))
        self._sync_backend_ui()
        self._refresh_cards()
        refresh = getattr(self.app, "refresh_power_strips", None)
        if refresh is not None:
            refresh()

    def _refresh_connection_ui(self):
        connected = self.session.connected
        self.btn_connect.config(text="断开" if connected else "连接")
        self.lbl_link.config(text="已连接" if connected else "未连接",
                             fg=theme.INK if connected else theme.MUTED)
        idn = self.session.state.idn if connected else ""
        self.lbl_idn.config(text=idn)
        if idn and self.lbl_idn.winfo_manager() == "":
            self.lbl_idn.pack(fill="x", pady=(1, 3))
        elif not idn and self.lbl_idn.winfo_manager():
            self.lbl_idn.pack_forget()
        self.combo_backend.configure(
            state="disabled" if connected else "readonly")
        self.btn_reload.config(state="disabled" if connected else "normal")

    def _require_link(self):
        if not self.session.connected:
            messagebox.showinfo("未连接", "请先连接当前电源配置。")
            return False
        return True

    @staticmethod
    def _power_values(caps, fields):
        waveform, amplitude, offset, compliance = fields
        if caps.is_switch:
            return waveform, 0.0, 0.0, 0.0
        return waveform, amplitude, offset, compliance

    def start_continuous(self):
        if not self._require_link():
            return
        if self.session.state.output or self.app.formal_measurement_active():
            return
        self._on_config()
        caps = self._backend_caps()
        values = self._power_values(
            caps, (self._waveform_key(), self.f_test_amp.value,
                   self.f_offset.value, self.f_compliance.value))
        try:
            self.session.start_wave(
                *values, self.f_test_period.value, source="持续输出",
                continuous=True)
        except Exception as exc:
            return messagebox.showerror("输出失败", str(exc))
        self._refresh_cards()
        self.app.refresh_power_strips()

    def test_output(self):
        if not self._require_link():
            return
        if self.session.state.output:
            return messagebox.showinfo(
                "输出进行中", "请先点击「立即关断」，再开始 2 周期短测。")
        if self.app.formal_measurement_active():
            return messagebox.showinfo(
                "测量进行中", "请先停止当前采集，再做 2 周期短测。")
        self._on_config()
        caps = self._backend_caps()
        period = self.f_test_period.value
        values = self._power_values(
            caps, (self._waveform_key(), self.f_test_amp.value,
                   self.f_offset.value, self.f_compliance.value))
        try:
            self.session.start_wave(
                *values, period, 2.0 * period, source="2周期短测")
        except Exception as exc:
            return messagebox.showerror("输出失败", str(exc))
        self._refresh_cards()
        self.app.refresh_power_strips()

    def stop_output(self):
        if not self.session.connected:
            return
        self.session.stop_wave("手动关断")
        self._refresh_cards()
        self.app.refresh_power_strips()

    def _refresh_cards(self):
        state = self.session.state
        cfg = self.session.config
        connected = self.session.connected
        caps = self._backend_caps()
        if connected and state.output:
            output_text = ("周期开关中" if caps.is_switch else "持续输出中") \
                if state.continuous else "短测中"
        else:
            output_text = "关闭"
        if "link" in self.cards:
            self.cards["link"].config(
                text="已连接" if connected else "未连接",
                fg=theme.INK if connected else theme.MUTED)
        if "output" in self.cards:
            self.cards["output"].config(
                text=output_text,
                fg=theme.BRICK if state.output else theme.MUTED)
        if "waveform" in self.cards:
            waveform = (state.waveform if connected and state.output
                        and state.waveform in WAVEFORM_NAMES
                        else cfg.waveform)
            self.cards["waveform"].config(
                text=WAVEFORM_NAMES.get(waveform, WAVEFORM_NAMES["square"]))
        if "period" in self.cards:
            period = (state.period if connected and state.output
                      and state.period > 0 else cfg.test_period)
            self.cards["period"].config(text=f"{period:g} s")
        if "amplitude" in self.cards:
            amplitude = (state.amplitude if connected and state.output
                         else cfg.manual_amplitude)
            self.cards["amplitude"].config(text=f"{amplitude:.4f} A")
        if "compliance" in self.cards:
            compliance = (state.compliance if connected and state.output
                          else cfg.compliance)
            self.cards["compliance"].config(
                text=f"{compliance:g} V",
                fg=theme.BRICK if state.in_compliance else theme.INK)
        self._apply_field_states()
        self._update_suggestion()
        self._draw_preview()
        self._refresh_connection_ui()

    def _apply_field_states(self):
        connected = self.session.connected
        caps = self._backend_caps()
        busy = bool(getattr(self.app, "formal_measurement_active", lambda: False)())
        running = connected and self.session.state.output
        can_start = connected and not busy and not running
        self.btn_continuous.config(state="normal" if can_start else "disabled")
        self.btn_continuous.config(
            text="启动周期开关" if caps.is_switch else "开启持续输出")
        self.btn_test.config(state="normal" if can_start else "disabled")
        self.btn_stop.config(state="normal" if connected else "disabled")
        self.f_test_period.spin.config(state="disabled" if running else "normal")
        for field in (self.f_test_amp, self.f_offset, self.f_compliance):
            field.spin.configure(state="disabled" if running or caps.is_switch
                                 else "normal")
        self.combo_waveform.configure(
            state="readonly" if len(caps.waveforms) > 1 and not running
            else "disabled")
        self.f_target.spin.configure(state="normal")
        self.f_coeff.spin.configure(state="normal")
        if hasattr(self, "btn_use_suggest"):
            self.btn_use_suggest.config(
                state="disabled" if not self._suggested_current
                or running or caps.is_switch else "normal")

    def _loop(self):
        if not self.polling:
            return
        try:
            if self.session.connected and self.session.state.output:
                self.session.refresh_health()
            self._refresh_cards()
            self._flush_events()
            sig = (self.session.connected, self.session.state.output,
                   self.session.state.continuous, self.session.state.source,
                   self.session.state.waveform,
                   self.session.state.in_compliance,
                   round(self.session.state.amplitude, 9),
                   round(self.session.state.period, 9),
                   round(self.session.config.test_period, 9),
                   self.session.config.waveform)
            if sig != self._last_sig:
                self._last_sig = sig
                self.app.refresh_power_strips()
        finally:
            if self.polling:
                self.after(300, self._loop)

    # ---------------------------------------------------------- 波形示意
    def _draw_preview(self):
        if not hasattr(self, "cv"):
            return
        self.cv.delete("all")
        width = max(self.cv.winfo_width(), 240)
        height = max(self.cv.winfo_height(), 120)
        cfg = self.session.config
        state = self.session.state
        caps = self._backend_caps()
        if caps.is_switch:
            self._draw_switch_preview(width, height)
            return
        waveform = (state.waveform if state.output
                    and state.waveform in WAVEFORM_NAMES else cfg.waveform)
        amplitude = state.amplitude if state.output else cfg.manual_amplitude
        offset = state.offset if state.output else cfg.offset
        period = (state.period if state.output and state.period > 0
                  else cfg.test_period)
        left, right, top, bottom = 58, width - 18, 20, height - 30
        self.cv.create_rectangle(left, top, right, bottom, outline=theme.HAIR)
        mid = (top + bottom) / 2
        self.cv.create_line(left, mid, right, mid, fill=theme.HAIR)
        self.cv.create_text(left - 8, mid, text="0", anchor="e",
                            fill=theme.MUTED, font=self.f["lat_small"])
        peak = amplitude + abs(offset)
        if peak <= 0:
            peak = 0.05
        samples = max(120, int(width * 1.2))
        xs, ys = [], []
        for index in range(samples + 1):
            fraction = index / samples
            phase = fraction * 2.0 * 2.0 * math.pi
            if waveform == "square":
                value = amplitude if math.sin(phase) >= 0 else -amplitude
            else:
                value = amplitude * math.sin(phase)
            xs.append(fraction * 2.0 * period)
            ys.append(value + offset)
        image = inkchart.render_ink_lines(
            width, height,
            [{"x": xs, "y": ys, "color": theme.INK, "dot": False}],
            (left, top, right, bottom), (0.0, 2.0 * period),
            (-peak, peak))
        photo = inkchart.make_photo(image, self.cv)
        if photo is not None:
            self._preview_photo = photo
            self.cv.create_image(0, 0, anchor="nw", image=photo)
        else:
            scale = (bottom - top) / 2 / max(peak, 1e-9)
            points = []
            for x, value in zip(xs, ys):
                px = left + x / (2.0 * period) * (right - left)
                py = mid - value * scale
                points.extend((px, py))
            self.cv.create_line(*points, fill=theme.INK, width=2)
        self.cv.create_text(right, top - 8, text="", anchor="e",
                            fill=theme.MUTED, font=self.f["cjk_small"])
        self.cv.create_text(left, top - 8, text=f"±{amplitude:.4f} A",
                            anchor="w", fill=theme.MUTED,
                            font=self.f["lat_small"])
        self.cv.create_text(right, bottom + 15, text=f"T = {period:g} s",
                            anchor="e", fill=theme.MUTED,
                            font=self.f["lat_small"])

    def _draw_switch_preview(self, width, height):
        period = self.session.config.test_period
        left, right, top, bottom = 58, width - 18, 20, height - 30
        self.cv.create_rectangle(left, top, right, bottom, outline=theme.HAIR)
        mid = (top + bottom) / 2
        self.cv.create_line(left, mid, right, mid, fill=theme.HAIR)
        self.cv.create_text(left - 8, top, text="开", anchor="e",
                            fill=theme.MUTED, font=self.f["cjk_small"])
        self.cv.create_text(left - 8, bottom, text="关", anchor="e",
                            fill=theme.MUTED, font=self.f["cjk_small"])
        for index in range(4):
            x0 = left + (right - left) * index / 4
            x1 = left + (right - left) * (index + 0.5) / 4
            x2 = left + (right - left) * (index + 1) / 4
            self.cv.create_line(x0, top, x1, top, fill=theme.INK, width=2)
            self.cv.create_line(x1, top, x1, bottom, fill=theme.INK, width=2)
            self.cv.create_line(x1, bottom, x2, bottom, fill=theme.INK, width=2)
            self.cv.create_line(x2, bottom, x2, top, fill=theme.INK, width=2)
        self.cv.create_text(right, top - 8, text="开关量输出", anchor="e",
                            fill=theme.MUTED, font=self.f["cjk_small"])
        self.cv.create_text(right, bottom + 15, text=f"T = {period:g} s",
                            anchor="e", fill=theme.MUTED,
                            font=self.f["lat_small"])

    # ---------------------------------------------------------- 日志
    def _flush_events(self):
        new_count = self.session.event_sequence - self._shown_events
        if new_count <= 0:
            return
        events = self.session.recent_events(400)
        for stamp, level, message in events[-min(new_count, len(events)):]:
            self._append_log(f"[{stamp:7.1f}s] {message}", level)
        self._shown_events = self.session.event_sequence

    def _append_log(self, text, level="info"):
        tag = {"fault": "fault", "cmd": "cmd"}.get(level, "info")
        self.log.insert("end", i18n.t(text) + "\n", tag)
        self.log.see("end")

    def save_log(self):
        path = filedialog.asksaveasfilename(defaultextension=".txt",
                                            filetypes=[("文本", "*.txt")])
        if path:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(self.log.get("1.0", "end"))

    def refresh(self):
        self._refresh_cards()
        self._flush_events()
        self._draw_preview()

    def refresh_theme(self):
        self.cv.configure(bg=theme.CHART)
        self._draw_preview()

"""设备页：通用 Modbus 测温设备、串口选择、自动检测与通道角色映射。"""
from __future__ import annotations

import json
import re
import tkinter as tk
from tkinter import messagebox, ttk

from core import i18n, ports, temperature_devices as devices
from core.runtime import open_path
from ui import theme


class SourceTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(20, 12, 20, 14))
        self.app = app
        self.f = app.f
        self.registry = app.temperature
        self._port_labels = {}
        self._profile_by_label = {}
        self._last_result = None
        self._busy_after = None
        self.v_sim = tk.BooleanVar(value=app.is_simulated())
        self._build()
        self.refresh()

    # ---------------------------------------------------------- 布局
    def _build(self):
        theme.page_head(self, "设备", "测温配置与通道角色")

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(12, 0))
        self.lbl_state = tk.Label(bar, text="", anchor="w", bg=theme.BG,
                                  fg=theme.INK, font=self.f["cjk_big"])
        self.lbl_state.pack(side="left")
        buttons = ttk.Frame(bar)
        buttons.pack(side="right")
        self.btn_refresh = ttk.Button(buttons, text="重新检测",
                                      command=self.refresh)
        self.btn_refresh.pack(side="right")
        self.btn_open_profile = ttk.Button(
            buttons, text="配置目录", command=self.open_profile_folder)
        self.btn_open_profile.pack(side="right", padx=(0, 6))
        self.btn_reload = ttk.Button(
            buttons, text="重新载入配置", command=self.reload_profiles)
        self.btn_reload.pack(side="right", padx=(0, 6))
        self.btn_edit_profile = ttk.Button(
            buttons, text="编辑配置", command=self.edit_profile)
        self.btn_edit_profile.pack(side="right", padx=(0, 6))
        self.btn_new_profile = ttk.Button(
            buttons, text="新建配置", command=self.new_profile)
        self.btn_new_profile.pack(side="right", padx=(0, 6))

        self.lbl_detail = ttk.Label(self, text="", style="Meta.TLabel",
                                    wraplength=1320, justify="left")
        self.lbl_detail.pack(anchor="w", pady=(2, 0))

        sim_row = ttk.Frame(self)
        sim_row.pack(fill="x", pady=(8, 0))
        self.chk_sim = ttk.Checkbutton(
            sim_row, text="使用模拟数据（仅调试，非实测）",
            variable=self.v_sim, command=self._on_sim)
        self.chk_sim.pack(side="left")

        theme.section(self, "添加测温设备", pady=(12, 4))
        add_row = ttk.Frame(self)
        add_row.pack(fill="x", pady=(2, 0))
        ttk.Label(add_row, text="串口").pack(side="left")
        self.v_port = tk.StringVar()
        self.combo_port = ttk.Combobox(
            add_row, textvariable=self.v_port, state="normal", width=24)
        self.combo_port.pack(side="left", padx=(5, 10))
        ttk.Label(add_row, text="测温配置").pack(side="left")
        self.v_profile = tk.StringVar()
        self.combo_profile = ttk.Combobox(
            add_row, textvariable=self.v_profile, state="readonly", width=36)
        self.combo_profile.pack(side="left", padx=(5, 10))
        self.combo_profile.bind("<<ComboboxSelected>>",
                                self._on_profile_selected)
        ttk.Label(add_row, text="地址").pack(side="left")
        self.v_unit = tk.StringVar(value="1")
        self.spin_unit = ttk.Spinbox(
            add_row, from_=1, to=247, width=5, textvariable=self.v_unit)
        self.spin_unit.pack(side="left", padx=(5, 10))
        self.btn_add = ttk.Button(add_row, text="添加设备",
                                  command=self.add_device)
        self.btn_add.pack(side="right")
        self.lbl_ports = ttk.Label(self, text="", style="Meta.TLabel",
                                   wraplength=1320, justify="left")
        self.lbl_ports.pack(anchor="w", pady=(4, 0))

        theme.section(self, "已配置测温设备", pady=(12, 4))
        tree_wrap = ttk.Frame(self)
        tree_wrap.pack(fill="x", pady=(2, 0))
        self.tree = ttk.Treeview(
            tree_wrap,
            columns=("port", "profile", "channels", "status", "mapping"),
            show="headings", height=2, selectmode="browse")
        for key, title, width in [
                ("port", "串口", 80),
                ("profile", "测温配置", 220),
                ("channels", "设备通道", 130),
                ("status", "状态", 80),
                ("mapping", "角色映射", 500)]:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, minwidth=60,
                             anchor="w", stretch=(key == "mapping"))
        self.tree.tag_configure("offline", foreground=theme.BRICK)
        scrollbar = ttk.Scrollbar(tree_wrap, orient="vertical",
                                  command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="x", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", lambda _event: self.edit_selected())

        device_buttons = ttk.Frame(self)
        device_buttons.pack(fill="x", pady=(5, 0))
        self.btn_edit = ttk.Button(device_buttons, text="编辑通道角色",
                                   command=self.edit_selected)
        self.btn_edit.pack(side="left")
        self.btn_remove = ttk.Button(device_buttons, text="移除设备",
                                     command=self.remove_selected)
        self.btn_remove.pack(side="left", padx=(6, 0))

        self.lbl_roles = tk.Label(self, text="", anchor="w", bg=theme.BG,
                                  fg=theme.INK, font=self.f["cjk_meta"],
                                  justify="left", wraplength=1320)
        self.lbl_roles.pack(anchor="w", pady=(8, 0))

        ttk.Label(
            self,
            text="每种角色全局最多指定一个通道；自定义通道只用于实时监测。",
            style="Meta.TLabel", wraplength=1320,
            justify="left").pack(anchor="w", pady=(12, 0))

    # ---------------------------------------------------------- 配置列表
    def _update_profile_choices(self):
        profiles = self.registry.profiles
        self._profile_by_label = {profile.label: profile for profile in profiles}
        labels = [profile.label for profile in profiles]
        self.combo_profile.configure(values=labels)
        current = self.v_profile.get()
        if current not in self._profile_by_label:
            # 不预设 PT1000；用户自行选择已有配置或点击“新建配置”。
            self.v_profile.set("")

    def _select_profile_default_unit(self):
        profile = self._profile_by_label.get(self.v_profile.get())
        if profile is not None:
            self.v_unit.set(str(profile.default_unit_id))

    def _on_profile_selected(self, _event=None):
        self._select_profile_default_unit()
        self._update_actions()

    def _update_ports(self):
        try:
            infos = ports.list_serial_ports()
        except Exception:
            infos = []
        values = []
        mapping = {}
        descriptions = []
        for info in infos:
            device = info.get("device", "")
            if not device:
                continue
            description = info.get("description", "")
            label = device
            if description:
                label += f" — {description}"
            mapping[label] = device
            values.append(label)
            descriptions.append(label)
        self._port_labels = mapping
        self.combo_port.configure(values=values)
        if descriptions:
            self.lbl_ports.config(
                text="可用串口：" + "；".join(descriptions))
        else:
            self.lbl_ports.config(
                text="未枚举到串口；可在上方手动输入 COMx。")

    def _resolve_port(self):
        text = self.v_port.get().strip()
        if not text:
            return ""
        if text in self._port_labels:
            return self._port_labels[text]
        head = text.split(" — ", 1)[0].strip()
        head = head.split()[0] if head else head
        return devices.normalize_port(head)

    def _selected_device(self):
        selection = self.tree.selection()
        if not selection:
            return None
        return self.registry.device(selection[0])

    def _on_select(self, _event=None):
        self._update_actions()

    def _update_tree(self, select_port=None):
        previous = select_port
        if previous is None and self.tree.selection():
            previous = self.tree.selection()[0]
        self.tree.delete(*self.tree.get_children())
        for device in self.registry.devices:
            profile = self.registry.profile(device.profile_id)
            if profile is None:
                profile_label = "配置缺失"
                channels_text = "—"
                mapping_text = "—"
            else:
                profile_label = profile.label
                total = profile.channel_count
                recognized = profile.recognized_count
                if total > devices.MAX_CHANNELS:
                    channels_text = f"{total} 路（识别前 {recognized}）"
                else:
                    channels_text = f"{total} 路"
                mapping_text = self.registry.device_mapping_text(device)
            if profile is None:
                status = "配置缺失"
            elif self.v_sim.get():
                status = "—（模拟）"
            elif device.port in self.registry.online:
                status = "在线"
            else:
                status = "离线"
            tags = ()
            if status in ("离线", "配置缺失") or self.v_sim.get():
                tags = ("offline",)
            self.tree.insert("", "end", iid=device.port, tags=tags,
                             values=(device.port, profile_label, channels_text,
                                     status, mapping_text))
        self.tree.configure(height=min(6, max(2, len(self.registry.devices))))
        if previous and self.tree.exists(previous):
            self.tree.selection_set(previous)
            self.tree.focus(previous)
        self._update_actions()

    def _update_role_summary(self):
        if self.v_sim.get():
            self.lbl_roles.config(
                text="测量角色：模拟源（固定加热端 / 冷端 / 环境）",
                fg=theme.MUTED)
            return
        if not self.registry.devices:
            self.lbl_roles.config(text="全局角色：尚未配置测温设备",
                                  fg=theme.MUTED)
            return
        error = self.registry.measurement_error()
        text = "全局角色（测量使用加热端/冷端/环境）：" + \
            self.registry.mapping_text(devices.MONITOR_ROLES)
        if error:
            text += "\n" + error
        self.lbl_roles.config(text=text, fg=theme.BRICK if error else theme.INK)

    def _set_state(self, text, bad=False):
        self.lbl_state.config(text=text, fg=theme.BRICK if bad else theme.INK)

    def _update_actions(self):
        busy = self.app.formal_measurement_active()
        sim = bool(self.v_sim.get())
        can_manage = not busy and not sim
        selected = bool(self.tree.selection())
        self.btn_refresh.config(
            state="normal" if not busy and not sim else "disabled")
        self.btn_reload.config(state="disabled" if busy else "normal")
        self.btn_add.config(state="normal" if can_manage else "disabled")
        self.btn_edit.config(
            state="normal" if can_manage and selected else "disabled")
        self.btn_remove.config(
            state="normal" if can_manage and selected else "disabled")
        self.chk_sim.config(state="disabled" if busy else "normal")
        self.combo_port.configure(
            state="normal" if can_manage else "disabled")
        self.combo_profile.configure(
            state="readonly" if not busy else "disabled")
        selected_profile = self._profile_by_label.get(self.v_profile.get())
        can_edit_profile = (
            not busy and selected_profile is not None
            and selected_profile.id != devices.BUILTIN_PROFILE.id)
        self.btn_new_profile.config(state="disabled" if busy else "normal")
        self.btn_edit_profile.config(
            state="normal" if can_edit_profile else "disabled")
        self.spin_unit.configure(
            state="normal" if can_manage else "disabled")

    # ---------------------------------------------------------- 检测与刷新
    def _detail_after_detection(self, result):
        parts = []
        if result is None:
            parts.append("点击「重新检测」扫描串口。")
        else:
            parts.append(
                f"上次检测：在线 {len(result.online_ports)} 台"
                f"（扫描 {len(result.scanned_ports)} 个串口）")
            if result.added_ports:
                parts.append("新增：" + "、".join(result.added_ports))
            if result.errors:
                parts.append("错误：" + "；".join(result.errors))
            if result.profile_errors:
                parts.append("测温配置错误：" + "；".join(result.profile_errors))
        return "　".join(parts)

    def _schedule_busy_refresh(self):
        if self._busy_after is not None:
            return
        try:
            if self.app.notebook.current() is not self:
                return
        except AttributeError:
            pass
        self._busy_after = self.after(500, self._busy_retry)

    def _busy_retry(self):
        self._busy_after = None
        try:
            if self.app.notebook.current() is not self:
                return
        except AttributeError:
            pass
        if self.v_sim.get():
            return
        if self.app.formal_measurement_active():
            self._schedule_busy_refresh()
            return
        self.refresh()

    def refresh(self):
        if self._busy_after is not None:
            try:
                self.after_cancel(self._busy_after)
            except tk.TclError:
                pass
            self._busy_after = None
        if self.v_sim.get():
            self.app.set_data_source("sim")
            self._update_profile_choices()
            self._update_ports()
            self._update_tree()
            self._update_role_summary()
            self._update_actions()
            self._set_state("正在使用模拟数据（非实测）")
            self.lbl_detail.config(
                text="真实设备与角色配置保留，但本次采样使用模拟温度源。")
            return
        if self.app.formal_measurement_active():
            self._update_tree()
            self._update_role_summary()
            self._update_actions()
            self._set_state("正式测量进行中，设备检测与编辑已暂停", bad=True)
            self.lbl_detail.config(
                text="测量结束后可重新检测或编辑角色；当前采集继续使用已打开的设备。")
            self._schedule_busy_refresh()
            return
        self._set_state("正在检测测温设备…")
        self.lbl_detail.config(text="扫描串口并按已加载的 Modbus 配置探测设备…")
        self.update_idletasks()
        try:
            result = self.registry.detect()
        except Exception as exc:
            self._last_result = None
            self._update_profile_choices()
            self._update_ports()
            self._update_tree()
            self._update_role_summary()
            self._update_actions()
            self._set_state("检测失败", bad=True)
            self.lbl_detail.config(text=f"{type(exc).__name__}: {exc}")
            return
        self._last_result = result
        self.app.set_data_source("serial")
        self._update_profile_choices()
        self._update_ports()
        self._update_tree()
        self._update_role_summary()
        self._update_actions()
        self.app.refresh_source_labels()
        online = sum(
            1 for device in self.registry.devices
            if device.port in self.registry.online
            and self.registry.profile(device.profile_id) is not None)
        total = len(self.registry.devices)
        if total == 0:
            self._set_state("尚未配置测温设备", bad=True)
        elif online == total:
            self._set_state(f"{online} 台测温设备在线")
        elif online:
            self._set_state(f"在线 {online} / 配置 {total} 台", bad=True)
        else:
            self._set_state(f"设备均离线（配置 {total} 台）", bad=True)
        self.lbl_detail.config(text=self._detail_after_detection(result))

    def _on_sim(self):
        if self.v_sim.get():
            self.app.set_data_source("sim")
            self._update_tree()
            self._update_role_summary()
            self._update_actions()
            self._set_state("正在使用模拟数据（非实测）")
            self.lbl_detail.config(
                text="真实设备与角色配置保留，但本次采样使用模拟温度源。")
        else:
            self.app.set_data_source("serial")
            self.refresh()

    # ---------------------------------------------------------- 手动添加
    def add_device(self):
        if self.app.formal_measurement_active():
            return messagebox.showinfo("测量进行中", "测量结束后再添加测温设备。")
        if self.v_sim.get():
            return messagebox.showinfo("模拟数据中", "先取消「使用模拟数据」再添加真实设备。")
        port = self._resolve_port()
        if not port:
            return messagebox.showerror("缺少串口", "请从串口列表选择，或手动输入串口号。")
        profile = self._profile_by_label.get(self.v_profile.get())
        if profile is None:
            return messagebox.showerror("缺少测温配置", "请选择一个测温配置。")
        try:
            unit_id = int(self.v_unit.get())
        except (TypeError, ValueError):
            return messagebox.showerror("地址无效", "从站地址必须是 1–247 的整数。")
        try:
            self.registry.add_device(port, profile.id, unit_id)
        except Exception as exc:
            return messagebox.showerror("添加失败", str(exc))
        verified = self.registry.verify_device(port)
        self._update_tree(select_port=port)
        self._update_role_summary()
        self._update_actions()
        self.app.refresh_source_labels()
        if verified:
            self._set_state(f"已添加并验证 {port}")
            self.lbl_detail.config(
                text="请点击「编辑通道角色」分配加热端/冷端/环境（可再加一个自定义监测通道）。")
        else:
            self._set_state(f"已添加 {port}，但当前未收到设备响应", bad=True)
            self.lbl_detail.config(
                text="请检查串口、供电、测温配置和从站地址；连接后可点击「重新检测」。")

    def remove_selected(self):
        if self.app.formal_measurement_active():
            return messagebox.showinfo("测量进行中", "测量结束后再移除测温设备。")
        if self.v_sim.get():
            return messagebox.showinfo("模拟数据中", "先取消「使用模拟数据」再移除真实设备。")
        device = self._selected_device()
        if device is None:
            return
        if not messagebox.askyesno(
                "移除测温设备",
                f"移除 {device.port} 及其通道角色分配？"):
            return
        self.registry.remove_device(device.port)
        self._update_tree()
        self._update_role_summary()
        self._update_actions()
        self.app.refresh_source_labels()
        self._set_state(f"已移除 {device.port}")
        self.lbl_detail.config(text="可点击「重新检测」重新发现设备，或手动添加。")

    # ---------------------------------------------------------- 角色编辑
    def edit_selected(self):
        if self.app.formal_measurement_active():
            return messagebox.showinfo("测量进行中", "测量结束后再编辑通道角色。")
        if self.v_sim.get():
            return messagebox.showinfo("模拟数据中", "先取消「使用模拟数据」再编辑真实设备。")
        device = self._selected_device()
        if device is None:
            return
        self._open_role_dialog(device)

    def _open_role_dialog(self, device):
        profile = self.registry.profile(device.profile_id)
        if profile is None:
            return messagebox.showerror(
                "配置缺失", f"{device.port} 的测温配置不存在：{device.profile_id}")
        dlg = tk.Toplevel(self)
        dlg.title(f"通道角色 — {device.port}")
        dlg.configure(bg=theme.BG)
        dlg.resizable(False, False)
        body = ttk.Frame(dlg, padding=(18, 14))
        body.pack(fill="both", expand=True)

        count = profile.channel_count
        recognized = profile.recognized_count
        if count > devices.MAX_CHANNELS:
            count_text = f"设备共 {count} 路；软件只识别前 {recognized} 路"
        else:
            count_text = f"设备共 {count} 路"
        ttk.Label(body, text=f"{device.port} · {profile.label} · {count_text}",
                  style="Muted.TLabel", justify="left",
                  wraplength=600).pack(anchor="w")
        ttk.Label(body,
                  text="每种角色全局只能指定一个通道。",
                  style="Meta.TLabel", justify="left", wraplength=560).pack(
                      anchor="w", pady=(4, 10))

        grid = ttk.Frame(body)
        grid.pack(fill="x")
        for column, title in enumerate(("通道", "角色", "自定义名称", "颜色", "上次检测")):
            ttk.Label(grid, text=title, style="Meta.TLabel").grid(
                row=0, column=column, sticky="w", padx=(0, 10), pady=(0, 4))
        values = self.registry.port_values(device.port) or []
        role_width = 12
        if i18n.language() not in ("zh", "zh-Hant"):
            role_width = max(16, max(
                len(devices.role_label(key)) for key in devices.ALL_ROLE_KEYS) + 6)
        rows = []
        other_counts = self.registry.role_counts_excluding_device(device.port)
        for index, channel in enumerate(device.channels):
            role_var = tk.StringVar(value=devices.role_label(channel.role))
            name_var = tk.StringVar(value=channel.name)
            ttk.Label(grid, text=f"CH{index + 1}").grid(
                row=index + 1, column=0, sticky="w", padx=(0, 10), pady=3)
            combo = ttk.Combobox(
                grid, textvariable=role_var, state="readonly", width=role_width)
            combo.grid(row=index + 1, column=1, sticky="w",
                       padx=(0, 10), pady=3)
            entry = ttk.Entry(grid, textvariable=name_var, width=16)
            entry.grid(row=index + 1, column=2, sticky="w",
                       padx=(0, 10), pady=3)
            swatch = tk.Frame(grid, width=26, height=16, bg=theme.BG,
                              highlightthickness=1,
                              highlightbackground=theme.HAIR)
            swatch.grid(row=index + 1, column=3, sticky="w",
                        padx=(0, 10), pady=3)
            value = values[index] if index < len(values) else None
            value_text = theme.temp_text(value, 2) if value is not None else "—"
            if device.port not in self.registry.online:
                value_text = "—"
            ttk.Label(grid, text=value_text).grid(
                row=index + 1, column=4, sticky="w", pady=3)
            row = {
                "var": role_var,
                "name": name_var,
                "combo": combo,
                "entry": entry,
                "swatch": swatch,
            }
            rows.append(row)

        def update_row_style(row):
            role = devices.ROLE_KEYS.get(row["var"].get(), "unused")
            row["swatch"].configure(
                bg=theme.color(devices.ROLE_COLOR_TOKENS.get(role, "MUTED")))
            if role == "custom":
                row["entry"].configure(state="normal")
                if not row["name"].get().strip():
                    row["name"].set(devices.ROLE_LABELS["custom"])
            else:
                row["entry"].configure(state="disabled")

        def refresh_options():
            for row in rows:
                counts = dict(other_counts)
                for other in rows:
                    if other is row:
                        continue
                    key = devices.ROLE_KEYS.get(other["var"].get())
                    if key in devices.ROLE_LIMITS:
                        counts[key] = counts.get(key, 0) + 1
                labels = []
                for key in devices.ALL_ROLE_KEYS:
                    limit = devices.ROLE_LIMITS.get(key)
                    if limit is None or counts.get(key, 0) < limit:
                        labels.append(devices.role_label(key))
                current = row["var"].get()
                if current not in labels:
                    labels.append(current)
                row["combo"].configure(values=labels)
                update_row_style(row)

        def _role_changed_callback(rows_ref, other_counts_ref, row):
            current = devices.ROLE_KEYS.get(row["var"].get())
            if current == "custom" and not row["name"].get().strip():
                row["name"].set(devices.ROLE_LABELS["custom"])
            refresh_options()

        for row in rows:
            update_row_style(row)
            row["combo"].bind(
                "<<ComboboxSelected>>",
                lambda _event, row=row: _role_changed_callback(
                    rows, other_counts, row))
        refresh_options()

        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(12, 0))
        result = {"saved": False}

        def save():
            settings = []
            for row in rows:
                role = devices.ROLE_KEYS.get(row["var"].get(), "unused")
                name = row["name"].get().strip()
                if role == "custom" and not name:
                    name = devices.ROLE_LABELS["custom"]
                settings.append(devices.ChannelSetting(role=role, name=name))
            try:
                self.registry.apply_channel_settings(device.port, settings)
            except Exception as exc:
                messagebox.showerror("角色设置无效", str(exc), parent=dlg)
                return
            result["saved"] = True
            dlg.destroy()

        ttk.Button(buttons, text="取消", command=dlg.destroy).pack(side="right")
        ttk.Button(buttons, text="保存角色", command=save,
                   style="Primary.TButton").pack(side="right", padx=(0, 8))

        def close_dialog():
            dlg.destroy()

        dlg.protocol("WM_DELETE_WINDOW", close_dialog)
        dlg.bind("<Escape>", lambda _event: close_dialog())
        dlg.update_idletasks()
        try:
            top = self.winfo_toplevel()
            x = top.winfo_rootx() + max(0, (top.winfo_width() - dlg.winfo_width()) // 2)
            y = top.winfo_rooty() + max(0, (top.winfo_height() - dlg.winfo_height()) // 2)
            dlg.geometry(f"+{x}+{y}")
        except tk.TclError:
            pass
        dlg.transient(self.winfo_toplevel())
        dlg.grab_set()
        dlg.lift()
        dlg.focus_force()
        dlg.wait_window()
        if result["saved"]:
            self._update_tree(select_port=device.port)
            self._update_role_summary()
            self._update_actions()
            self.app.refresh_source_labels()
            self._set_state(f"已更新 {device.port} 的通道角色")
            self.lbl_detail.config(
                text="测量页会只读使用这里的加热端/冷端/环境映射；"
                     "自定义通道只在实时监测页显示。")

    # ---------------------------------------------------------- 配置文件
    def _new_profile_identity(self):
        ids = {profile.id for profile in self.registry.profiles}
        labels = {profile.label for profile in self.registry.profiles}
        profile_id = "custom_modbus_device"
        suffix = 2
        while profile_id in ids:
            profile_id = f"custom_modbus_device_{suffix}"
            suffix += 1
        label = i18n.t("自定义 Modbus 测温设备")
        base_label = label
        suffix = 2
        while label in labels:
            label = f"{base_label} {suffix}"
            suffix += 1
        return profile_id, label

    def _new_profile_data(self):
        profile_id, label = self._new_profile_identity()
        return {
            "id": profile_id,
            "label": label,
            "description": "",
            "channel_count": 4,
            "default_unit_id": 1,
            "serial": {
                "baudrate": 9600, "bytesize": 8, "parity": "N",
                "stopbits": 1, "timeout": 0.3,
            },
            "read": {
                "function": 4,
                "address": 0,
                "channels": [
                    {"offset": 0, "type": "float32",
                     "word_order": "big", "byte_order": "big"},
                    {"offset": 2, "type": "float32",
                     "word_order": "big", "byte_order": "big"},
                    {"offset": 4, "type": "float32",
                     "word_order": "big", "byte_order": "big"},
                    {"offset": 6, "type": "float32",
                     "word_order": "big", "byte_order": "big"},
                ],
                "fault_values": [65535],
            },
            "plausible_range": [-200, 850],
        }

    def _unique_profile_path(self, profile_id):
        folder = self.registry.profile_dir
        folder.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", profile_id).strip("._-")
        if not slug:
            slug = "temperature_profile"
        path = folder / f"{slug}.json"
        suffix = 2
        while path.exists():
            path = folder / f"{slug}_{suffix}.json"
            suffix += 1
        return path

    def new_profile(self):
        if self.app.formal_measurement_active():
            return messagebox.showinfo("测量进行中", "测量结束后再新建测温配置。")
        self._open_profile_editor(None, None)

    def edit_profile(self):
        if self.app.formal_measurement_active():
            return messagebox.showinfo("测量进行中", "测量结束后再编辑测温配置。")
        profile = self._profile_by_label.get(self.v_profile.get())
        if profile is None:
            return messagebox.showinfo("未选择配置", "请先选择要编辑的测温配置。")
        if profile.id == devices.BUILTIN_PROFILE.id:
            return messagebox.showinfo(
                "内置配置", "内置配置不能直接修改；请点击「新建配置」创建自定义配置。")
        path = devices.find_profile_file(profile.id, self.registry.profile_dir)
        if path is None:
            return messagebox.showerror(
                "找不到配置文件", f"未在 {self.registry.profile_dir} 找到 {profile.id}。")
        self._open_profile_editor(profile.id, path)

    def _open_profile_editor(self, original_id, path):
        editing = original_id is not None
        title = "编辑测温配置" if editing else "新建测温配置"
        if editing:
            text = path.read_text(encoding="utf-8-sig")
        else:
            text = json.dumps(self._new_profile_data(), ensure_ascii=False,
                              indent=2)
        dialog = tk.Toplevel(self)
        dialog.title(title)
        dialog.transient(self.winfo_toplevel())
        dialog.configure(bg=theme.BG)
        dialog.minsize(760, 540)
        dialog.geometry("920x660")
        dialog.grab_set()
        ttk.Label(dialog, text="保存后自动校验并载入", style="Muted.TLabel"
                  ).pack(anchor="w", padx=16, pady=(14, 4))
        ttk.Label(dialog, text="字段说明：temperature_profiles/README.txt",
                  style="Meta.TLabel").pack(anchor="w", padx=16, pady=(0, 8))
        text_frame = ttk.Frame(dialog, padding=(16, 0, 16, 0))
        text_frame.pack(fill="both", expand=True)
        text_frame.columnconfigure(0, weight=1)
        text_frame.rowconfigure(0, weight=1)
        scroll = ttk.Scrollbar(text_frame, orient="vertical")
        scroll.grid(row=0, column=1, sticky="ns")
        hscroll = ttk.Scrollbar(text_frame, orient="horizontal")
        hscroll.grid(row=1, column=0, sticky="ew")
        editor = tk.Text(
            text_frame, wrap="none", undo=True, yscrollcommand=scroll.set,
            xscrollcommand=hscroll.set, font=self.f["editor"], bg=theme.FIELD,
            fg=theme.INK, insertbackground=theme.INK, relief="flat",
            borderwidth=0, padx=10, pady=8)
        editor.grid(row=0, column=0, sticky="nsew")
        scroll.config(command=editor.yview)
        hscroll.config(command=editor.xview)
        editor.insert("1.0", text)
        editor.focus_set()

        buttons = ttk.Frame(dialog, padding=(16, 10, 16, 14))
        buttons.pack(fill="x")

        def cancel(_event=None):
            dialog.destroy()

        def save(_event=None):
            try:
                data = json.loads(editor.get("1.0", "end-1c"))
            except json.JSONDecodeError as exc:
                return messagebox.showerror(
                    title, f"JSON 语法错误：第 {exc.lineno} 行，第 {exc.colno} 列。",
                    parent=dialog)
            try:
                profile = devices.validate_profile_data(data)
            except ValueError as exc:
                return messagebox.showerror(title, str(exc), parent=dialog)
            if editing and profile.id != original_id:
                return messagebox.showerror(
                    title, "编辑时不能修改 id；如需新配置，请使用「新建配置」。",
                    parent=dialog)
            for existing in self.registry.profiles:
                if editing and existing.id == original_id:
                    continue
                if existing.id == profile.id:
                    return messagebox.showerror(
                        title, f"id 与已有配置重复：{profile.id}", parent=dialog)
                if existing.label == profile.label:
                    return messagebox.showerror(
                        title, f"名称与已有配置重复：{profile.label}", parent=dialog)
            target = path if editing else self._unique_profile_path(profile.id)
            old_text = target.read_text(encoding="utf-8-sig") \
                if editing and target.exists() else None
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8")
            errors = self.registry.reload_profiles()
            if self.registry.profile(profile.id) is None:
                if old_text is None:
                    try:
                        target.unlink()
                    except OSError:
                        pass
                else:
                    target.write_text(old_text, encoding="utf-8")
                self.registry.reload_profiles()
                detail = "；".join(error for error in errors
                                   if target.name in error) or "载入失败"
                return messagebox.showerror(title, detail, parent=dialog)
            dialog.destroy()
            self._after_profile_saved(profile.id)

        ttk.Button(buttons, text="保存并载入", style="Primary.TButton",
                   command=save).pack(side="right")  # noqa: E501
        ttk.Button(buttons, text="取消", command=cancel).pack(
            side="right", padx=(0, 8))
        dialog.bind("<Escape>", cancel)
        dialog.bind("<Control-s>", save)
        dialog.protocol("WM_DELETE_WINDOW", cancel)
        dialog.update_idletasks()
        root = self.winfo_toplevel()
        x = root.winfo_rootx() + max(
            0, (root.winfo_width() - dialog.winfo_width()) // 2)
        y = root.winfo_rooty() + max(
            0, (root.winfo_height() - dialog.winfo_height()) // 2)
        dialog.geometry(f"+{x}+{y}")
        dialog.wait_window()

    def _after_profile_saved(self, profile_id):
        self._update_profile_choices()
        profile = self.registry.profile(profile_id)
        if profile is not None:
            self.v_profile.set(profile.label)
            self._select_profile_default_unit()
        self._update_tree()
        self._update_role_summary()
        self._update_actions()
        self.app.refresh_source_labels()
        if profile is not None:
            self._set_state(f"已载入测温配置：{profile.label}")

    # ---------------------------------------------------------- 配置文件
    def reload_profiles(self):
        if self.app.formal_measurement_active():
            return messagebox.showinfo("测量进行中", "测量结束后再重新载入测温配置。")
        errors = self.registry.reload_profiles()
        self._update_profile_choices()
        self._update_tree()
        self._update_role_summary()
        self._update_actions()
        self.app.refresh_source_labels()
        if errors:
            messagebox.showwarning("测温配置错误", "\n".join(errors))
        if not self.v_sim.get():
            self.refresh()

    def open_profile_folder(self):
        directory = devices.ensure_profile_directory()
        try:
            open_path(directory)
        except Exception as exc:
            messagebox.showerror("无法打开目录", str(exc))

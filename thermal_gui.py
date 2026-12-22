#!/usr/bin/env python3
"""测热导台 · 热测量、计算与电源控制

页签：
  设备        测温设备与通道角色配置、数据源选择
  实时监测    实验准备用的四角色临时读数（不写记录）
  单一样品    模式 A：棒材多频点动态法（同时给 H=0 与 H 拟合结果）
  整体测量    模式 B：两端动态总热导 G（参考铜块 C_ref，同时给 K=0 与 K 拟合）
  电源控制    可配置电源（SCPI/Modbus/VISA/模拟/开关量）
  标定链      已知 α 标定样品、系统偏差、WF/LFA 交叉比对（处理历史数据）
  历史实验    experiments/ 下的会话查看与导出

运行：python thermal_gui.py
      Windows 也可双击快捷方式 / run_gui.bat；Linux 可用 ./run_gui.sh
依赖：numpy、pyserial，Pillow（画面抗锯齿，缺失时自动回退）；
      同目录需有 thermal_inversion.py、core/、ui/、fonts/
      字体由 fonts/ 随软件携带并在启动时注册，用户无需安装。
"""
import ctypes
import sys
import tkinter as tk
from tkinter import messagebox, ttk


def enable_dpi_awareness():
    """让 Windows 按物理像素渲染；必须在创建 Tk 之前调用。"""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


enable_dpi_awareness()

from core import i18n                                       # noqa: E402
from core import storage                                    # noqa: E402
from core.power import PowerSession                         # noqa: E402
from core.runtime import resource_root                      # noqa: E402
from core.temperature_devices import (MEASUREMENT_ROLES, MONITOR_ROLES,  # noqa: E402
                                      DetectionResult, TemperatureDeviceRegistry)
from core.version import VERSION                            # noqa: E402
from ui import theme                                        # noqa: E402
from ui.about_dialog import show_about as show_about_dialog  # noqa: E402
from ui.calibration_tab import CalibrationTab               # noqa: E402
from ui.history_tab import HistoryTab                       # noqa: E402
from ui.monitor_tab import MonitorTab                       # noqa: E402
from ui.pages import PageSwitcher                           # noqa: E402
from ui.sample_tab import SampleTab                         # noqa: E402
from ui.source_tab import SourceTab                         # noqa: E402
from ui.switch_tab import SwitchTab                         # noqa: E402
from ui.power_tab import PowerTab                           # noqa: E402
from ui.i18n_ui import install as install_i18n               # noqa: E402

install_i18n()


class App:
    def __init__(self, root):
        self.root = root
        base_title = i18n.t("测热导台 · 热测量、计算与电源控制")
        root.title(f"{base_title} · v{VERSION}")
        width = min(1500, max(1320, root.winfo_screenwidth() - 180))
        # 内容区有纵向滚动兜底，较低屏幕也能完整操作页面；默认仍尽量利用屏幕。
        height = min(1400, max(680, root.winfo_screenheight() - 100))
        root.geometry(f"{width}x{height}")
        root.minsize(1320, 680)
        root.configure(bg=theme.BG)
        self._set_icon()
        self.theme_mode = theme.current_theme()

        self.f = theme.build_style(root)
        # 电源只在「电源控制」页启停；测量页只读取状态与周期。
        self.power = PowerSession()
        # 测温设备与角色映射在设备页管理；测量页只读取用户指定角色。
        self.temperature = TemperatureDeviceRegistry()
        # 数据源在 App 层共享：默认实测；只有显式勾选「使用模拟数据」
        # 才切到模拟，不会悄悄回落。
        self.source_mode = "serial"

        header = ttk.Frame(root, padding=(28, 16, 28, 10))
        header.pack(fill="x")
        ttk.Label(header, text="测热导台", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="热测量、计算与电源控制", style="Muted.TLabel").pack(
            side="left", padx=(12, 0), pady=(8, 0))
        self._build_theme_switch(header)
        self._build_language_switch(header)
        self.badge = tk.Label(
            header, text="电源未连接", bg=theme.BG, fg=theme.MUTED,
            font=self.f["cjk_small"], padx=11, pady=4,
            highlightthickness=1, highlightbackground=theme.HAIR,
            highlightcolor=theme.HAIR)
        self.badge.pack(side="right", padx=(0, 12))
        theme.strong_rule(root, height=1).pack(fill="x")
        tk.Frame(root, height=1, bg=theme.GOLD).pack(fill="x")

        self.notebook = PageSwitcher(root, self.f, on_change=self._on_page_change)
        self.notebook.pack(fill="both", expand=True, padx=28, pady=(0, 6))
        tab_labels = {
            "en": {"设备": "Devices", "实时监测": "Monitoring",
                   "单一样品": "Single sample", "整体测量": "Overall",
                   "电源控制": "Power", "标定链": "Calibration",
                   "历史实验": "History"},
            "de": {"设备": "Geräte", "实时监测": "Überwachung",
                   "单一样品": "Einzelprobe", "整体测量": "Gesamt",
                   "电源控制": "Leistung", "标定链": "Kalibrierung",
                   "历史实验": "Historie"},
        }.get(i18n.language(), {})

        holder = self.notebook.container
        self.source_tab = SourceTab(holder, self)
        self.monitor_tab = MonitorTab(holder, self)
        self.sample_tab = SampleTab(holder, self)
        self.switch_tab = SwitchTab(holder, self)
        self.power_tab = PowerTab(holder, self)
        self.calibration_tab = CalibrationTab(holder, self)
        self.history_tab = HistoryTab(holder, self)
        for widget, source in (
                (self.source_tab, "设备"),
                (self.monitor_tab, "实时监测"),
                (self.sample_tab, "单一样品"),
                (self.switch_tab, "整体测量"),
                (self.power_tab, "电源控制"),
                (self.calibration_tab, "标定链"),
                (self.history_tab, "历史实验")):
            self.notebook.add(widget, tab_labels.get(source, source))
        self.notebook.prewarm()
        self.notebook.place_page(0)

        tk.Frame(root, height=1, bg=theme.HAIR).pack(fill="x")
        bar = ttk.Frame(root, padding=(28, 8))
        bar.pack(fill="x")
        self.footer = tk.Label(bar, text=f"实验记录：{storage.experiments_root()}",
                               bg=theme.BG, fg=theme.MUTED,
                               font=self.f["cjk_small"], anchor="w")
        self.footer.pack(side="left", fill="x", expand=True)
        self.about_link = tk.Label(
            bar, text="关于", bg=theme.BG, fg=theme.MUTED,
            font=self.f["cjk_small"], anchor="e", cursor="hand2")
        self.about_link.pack(side="right", padx=(0, 18))
        self.about_link.bind("<Button-1>", lambda _event: self.show_about())
        self.folio = tk.Label(bar, text="", bg=theme.BG, fg=theme.MUTED,
                              font=self.f["cjk_small"], anchor="e")
        self.folio.pack(side="right", padx=(18, 0))
        self._update_folio(0)

        self._badge_after = None
        self._tick_badge()
        theme.apply_window_chrome(root)

    # ---------------------------------------------------------- 主题
    def _build_theme_switch(self, parent):
        """页眉右侧的日间/夜间切换；只改变外观，不重建页面与采集状态。"""
        self._theme_switch = tk.Frame(
            parent, bg=theme.BG, highlightthickness=1,
            highlightbackground=theme.HAIR, highlightcolor=theme.HAIR)
        self._theme_switch.pack(side="right")
        self._theme_buttons = {}
        for mode, text in (("light", "日间"), ("dark", "夜间")):
            cell = tk.Frame(self._theme_switch, bg=theme.BG)
            cell.pack(side="left", padx=(2, 1) if mode == "light" else (1, 2),
                      pady=2)
            label = tk.Label(cell, text=text, bg=theme.BG, fg=theme.MUTED,
                             font=self.f["cjk_meta"], padx=9, pady=2,
                             cursor="hand2")
            label.pack(fill="x")
            underline = tk.Frame(cell, height=2, bg=theme.BG, cursor="hand2")
            underline.pack(fill="x")
            click = lambda _event, value=mode: self.switch_theme(value)
            label.bind("<Button-1>", click)
            underline.bind("<Button-1>", click)
            self._theme_buttons[mode] = (label, underline)
        self._update_theme_switch()

    def _update_theme_switch(self):
        for mode, (label, underline) in self._theme_buttons.items():
            active = mode == self.theme_mode
            label.configure(fg=theme.INK if active else theme.MUTED, bg=theme.BG)
            underline.configure(bg=theme.GOLD if active else theme.BG)
        self._theme_switch.configure(
            bg=theme.BG, highlightbackground=theme.HAIR,
            highlightcolor=theme.HAIR)

    def _build_language_switch(self, parent):
        frame = ttk.Frame(parent)
        frame.pack(side="right", padx=(0, 10))
        ttk.Label(frame, text="语言", style="Meta.TLabel").pack(
            side="left", padx=(0, 4))
        self.v_language = tk.StringVar(value=i18n.language_label())
        self.combo_language = ttk.Combobox(
            frame, textvariable=self.v_language, state="readonly", width=11,
            values=list(i18n.LANGUAGES.values()))
        self.combo_language.pack(side="left")
        self.combo_language.bind("<<ComboboxSelected>>",
                                 self._on_language_change)

    def _on_language_change(self, _event=None):
        label = self.v_language.get()
        code = next((key for key, value in i18n.LANGUAGES.items()
                     if value == label), None)
        if code is None or code == i18n.language():
            self.v_language.set(i18n.language_label())
            return
        if (self.formal_measurement_active() or self.power.connected
                or self.power.state.output):
            self.v_language.set(i18n.language_label())
            messagebox.showinfo(
                "无法切换语言", "请先停止采集并断开电源，再切换语言。")
            return
        if not messagebox.askyesno("切换语言", "界面将重启以应用语言。"):
            self.v_language.set(i18n.language_label())
            return
        previous = i18n.language()
        i18n.set_language(code)
        if not self._restart_application():
            i18n.set_language(previous)
            self.v_language.set(i18n.language_label())

    def _restart_application(self):
        import os
        import subprocess
        import sys
        theme.save_theme_preference(self.theme_mode)
        if getattr(sys, "frozen", False):
            command = [sys.executable, *sys.argv[1:]]
        else:
            script = os.path.abspath(sys.argv[0])
            if not os.path.isfile(script):
                script = os.path.abspath(__file__)
            command = [sys.executable, script, *sys.argv[1:]]
        command.extend(["--theme", self.theme_mode])
        monitor = getattr(self, "monitor_tab", None)
        if monitor is not None:
            try:
                monitor.shutdown()
            except Exception:
                pass
        try:
            subprocess.Popen(command, cwd=os.getcwd())
        except OSError as exc:
            messagebox.showerror("启动失败", str(exc))
            return False
        self.on_close()
        return True

    def switch_theme(self, mode):
        """日间/夜间即时切换，保留当前页、连接、测点和滚动位置。"""
        mode = theme.normalize_theme(mode, self.theme_mode)
        if mode == self.theme_mode:
            return
        previous = theme.current_theme()
        theme.set_theme(mode)
        self.f = theme.build_style(self.root)
        theme.recolor_widget_tree(self.root, previous)
        self.theme_mode = mode
        self.notebook.refresh_theme()
        for name in ("monitor_tab", "sample_tab", "switch_tab", "power_tab"):
            tab = getattr(self, name, None)
            if tab is not None and hasattr(tab, "refresh_theme"):
                tab.refresh_theme()
        self._update_theme_switch()
        theme.apply_window_chrome(self.root)
        theme.save_theme_preference(mode)

    # ---------------------------------------------------------- 数据源
    def set_data_source(self, mode):
        self.source_mode = mode
        self.refresh_source_labels()

    def refresh_source_labels(self):
        for tab in (getattr(self, "sample_tab", None),
                    getattr(self, "switch_tab", None)):
            if tab is not None and hasattr(tab, "refresh_source_label"):
                tab.refresh_source_label()
            if tab is not None and hasattr(tab, "refresh_power_strip"):
                tab.refresh_power_strip()

    def is_simulated(self):
        return self.source_mode == "sim"

    def source_label(self):
        if self.source_mode == "sim":
            return "模拟数据（SIM，非实测）"
        if not self.temperature.devices:
            return "未配置测温设备"
        return f"实测设备 {len(self.temperature.devices)} 台"

    def source_name(self):
        if self.source_mode == "sim":
            return "SIM"
        return self.temperature.source_name(MEASUREMENT_ROLES)

    def mapping_text(self):
        if self.source_mode == "sim":
            return "模拟源（固定加热端 / 冷端 / 环境）"
        if not self.temperature.devices:
            return "通道角色未配置"
        return self.temperature.mapping_text(MEASUREMENT_ROLES)

    def channel_map_entries(self):
        if self.source_mode == "sim":
            return []
        return self.temperature.mapping_entries(MEASUREMENT_ROLES)

    def make_source(self, **sim_kwargs):
        from core.acquisition import SimSource
        if self.source_mode == "sim":
            return SimSource(**sim_kwargs)
        error = self.temperature.measurement_error()
        if error:
            raise RuntimeError(error)
        return self.temperature.make_source(MEASUREMENT_ROLES)

    def make_monitor_source(self):
        from core.acquisition import SimSource
        if self.source_mode == "sim":
            return SimSource(alpha=1.15e-4, length=0.045)
        return self.temperature.make_source(MONITOR_ROLES)

    def monitor_mapping_text(self):
        if self.source_mode == "sim":
            return "加热端 / 冷端 / 环境为模拟源固定通道；自定义未指定"
        if not self.temperature.devices:
            return "尚未配置测温设备"
        return self.temperature.mapping_text(MONITOR_ROLES)

    def measurement_period(self):
        """测量只读周期：电源运行时取实际周期，否则取电源页设定。"""
        session = self.power
        if session.state.output and session.state.period > 0:
            return float(session.state.period)
        return float(session.config.test_period)

    def measurement_ready_error(self):
        """返回测量不能开始的原因；None 表示可以开始。

        模拟温度源不受真实电源约束。实测模式必须先在「电源控制」页
        开启持续输出；测量页本身不再启动或停止电源。
        """
        if self.is_simulated():
            return None
        error = self.temperature.measurement_error()
        if error:
            return error
        session = self.power
        try:
            if session.connected and session.state.output:
                session.refresh_health(force=True)
        except Exception:
            pass
        if not (session.connected and session.state.output
                and session.state.continuous):
            return ("本测量不再自动启动电源。请先在「电源控制」页连接电源并开启"
                    "「持续输出」；2 周期短测不能用于测量。")
        return None

    # ---------------------------------------------------------- 杂项
    def show_about(self):
        return show_about_dialog(self.root)

    def _set_icon(self):
        png = resource_root() / "app.png"
        if png.is_file():
            try:
                self._icon_photo = tk.PhotoImage(file=str(png))
                self.root.iconphoto(True, self._icon_photo)
            except tk.TclError:
                pass
        if sys.platform == "win32":
            icon = resource_root() / "app.ico"
            if icon.is_file():
                try:
                    self.root.iconbitmap(default=str(icon))
                except tk.TclError:
                    pass

    def _on_page_change(self, index):
        self._update_folio(index)
        current = self.notebook.current()
        monitor = getattr(self, "monitor_tab", None)
        if monitor is not None:
            if current is monitor:
                monitor.activate()
            else:
                monitor.deactivate()
        if current is self.calibration_tab:
            self.calibration_tab.refresh()
        elif current is self.history_tab:
            self.history_tab.refresh()
        elif current is self.source_tab and not self.source_tab.v_sim.get():
            self.source_tab.refresh()
        elif current is getattr(self, "power_tab", None):
            self.power_tab.refresh()
        elif current is getattr(self, "switch_tab", None):
            self.switch_tab.refresh_power_strip()
        self.refresh_power_strips()

    def refresh_power_strips(self):
        """让两个测量页的电源/周期状态条保持同步。"""
        for name in ("sample_tab", "switch_tab"):
            tab = getattr(self, name, None)
            if tab is not None and hasattr(tab, "refresh_power_strip"):
                tab.refresh_power_strip()

    def _update_folio(self, index):
        total = len(self.notebook.titles)
        if total:
            self.folio.config(text=f"第 {index + 1} 页 / 共 {total} 页")

    def formal_measurement_active(self):
        """模式 A/B 正在采集时，临时监测不能抢占同一个串口。"""
        for name in ("sample_tab", "switch_tab"):
            tab = getattr(self, name, None)
            if tab is not None and getattr(tab, "runner", None) is not None:
                return True
        return False

    def _tick_badge(self):
        """页眉徽标只显示电源的连接/输出状态，不假定具体型号。"""
        try:
            session = self.power
            if session.connected:
                if session.state.output:
                    if session.state.continuous:
                        text = ("电源周期开关中" if session.capabilities.is_switch
                                else "电源持续输出中")
                    else:
                        text = "电源短测中"
                    self.badge.config(
                        text=text, fg=theme.INK, bg=theme.PALE_GOLD,
                        highlightbackground=theme.GOLD)
                else:
                    self.badge.config(
                        text="电源已连接", fg=theme.INK, bg=theme.BG,
                        highlightbackground=theme.INK)
                self.badge.config(font=self.f["cjk_small"])
            else:
                self.badge.config(
                    text="电源未连接", fg=theme.MUTED, bg=theme.BG,
                    highlightbackground=theme.HAIR, font=self.f["cjk_small"])
        finally:
            self._badge_after = self.root.after(500, self._tick_badge)

    def on_close(self):
        if getattr(self, "_badge_after", None) is not None:
            try:
                self.root.after_cancel(self._badge_after)
            except Exception:
                pass
            self._badge_after = None
        for name, method in (("sample_tab", "stop_point"),
                             ("switch_tab", "stop")):
            tab = getattr(self, name, None)
            if tab is not None and getattr(tab, "runner", None) is not None:
                try:
                    getattr(tab, method)()
                except Exception:
                    pass
        try:
            self.power.close()
        except Exception:
            pass
        monitor = getattr(self, "monitor_tab", None)
        if monitor is not None:
            try:
                monitor.shutdown()
            except Exception:
                pass
        self.root.destroy()


def requested_theme(argv=None):
    """读取 --night / --day / --theme dark|light；未指定时返回 None。"""
    args = list(sys.argv[1:] if argv is None else argv)
    mode = None
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in ("--night", "--dark"):
            mode = "dark"
        elif arg in ("--day", "--light"):
            mode = "light"
        elif arg.startswith("--theme="):
            mode = theme.normalize_theme(arg.split("=", 1)[1], mode)
        elif arg == "--theme" and index + 1 < len(args):
            index += 1
            mode = theme.normalize_theme(args[index], mode)
        index += 1
    return mode


def run_gui_smoke():
    """Start the real Tk UI headlessly, visit pages and close it again.

    Used by the Linux Xvfb CI job and by the build workflow to verify that a
    packaged executable contains the fonts, icons, translations and About
    dialog it needs. Hardware detection is disabled.
    """
    from unittest.mock import patch
    from ui import font_bundle

    with patch.object(
            TemperatureDeviceRegistry, "detect",
            lambda self: DetectionResult([], [], [], [], [])):
        root = tk.Tk()
        app = App(root)
        root.update_idletasks()
        root.update()

        app.source_tab.v_sim.set(True)
        app.source_tab._on_sim()
        root.update_idletasks()
        root.update()

        for name in ("monitor_tab", "sample_tab", "switch_tab", "power_tab",
                     "calibration_tab", "history_tab", "source_tab"):
            app.notebook.select(getattr(app, name))
            root.update_idletasks()
            root.update()

        if not theme._family_ok(root, theme.CJK_FAMILY):
            raise RuntimeError(f"UI font unavailable: {theme.CJK_FAMILY}")
        if not theme._family_ok(root, theme.LATIN_FAMILY):
            raise RuntimeError(f"Latin font unavailable: {theme.LATIN_FAMILY}")

        about = app.show_about()
        root.update_idletasks()
        root.update()
        if about is None or not about.winfo_exists():
            raise RuntimeError("About/Legal dialog did not open")
        about.destroy()

        if sys.platform.startswith("linux"):
            print("linux fontconfig:", font_bundle._prepare_linux_fontconfig())
        print("GUI smoke OK")
        app.on_close()


def main():
    if "--version" in sys.argv[1:]:
        print(f"thermal-bench {VERSION}")
        return
    if "--smoke-test" in sys.argv[1:]:
        run_gui_smoke()
        return
    theme.set_theme(requested_theme() or theme.load_theme_preference())
    root = tk.Tk()
    try:
        app = App(root)
        root.protocol("WM_DELETE_WINDOW", app.on_close)
    except Exception:
        import traceback
        messagebox.showerror("启动失败", traceback.format_exc())
        root.destroy()
        return
    root.mainloop()


if __name__ == "__main__":
    main()

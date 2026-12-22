"""历史实验页：列出 experiments/ 下的会话，重新查看与导出。"""
from __future__ import annotations

import pathlib
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core import conductance, i18n, replay, reporting, storage
from core.runtime import open_path
from ui import theme
from ui.report_view import ReportView


class HistoryTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(20, 12, 20, 14))
        self.app = app
        self.f = app.f
        self.items = []
        self._build()
        self.refresh()

    def _build(self):
        theme.page_head(self, "历史实验", "记录、复算与导出")
        head = ttk.Frame(self)
        head.pack(fill="x", pady=(8, 0))
        ttk.Label(head, text="来源", style="Muted.TLabel").pack(side="left")
        self._filter_map = {
            i18n.t("全部"): None,
            i18n.t("实测"): False,
            i18n.t("模拟"): True,
        }
        self.v_filter = tk.StringVar(value=i18n.t("全部"))
        ttk.Combobox(head, textvariable=self.v_filter,
                     values=list(self._filter_map), state="readonly", width=16
                     ).pack(side="left", padx=(6, 0))
        ttk.Button(head, text="刷新", command=self.refresh).pack(side="right")
        self.v_filter.trace_add("write", lambda *_: self.refresh())
        tools = ttk.Frame(self)
        tools.pack(fill="x", pady=(6, 0))
        ttk.Button(tools, text="重新计算", command=self.recompute).pack(side="left")
        ttk.Button(tools, text="改参数重算…", command=lambda: self.recompute(ask=True)
                   ).pack(side="left", padx=(6, 0))
        ttk.Button(tools, text="打开目录", command=self.open_folder
                   ).pack(side="left", padx=(6, 0))
        ttk.Button(tools, text="导出报告", command=self.export
                   ).pack(side="left", padx=(6, 0))
        ttk.Button(tools, text="删除记录", command=self.delete
                   ).pack(side="left", padx=(6, 0))

        columns = ("name", "mode", "label", "source", "created", "raw", "result")
        self.tree = ttk.Treeview(self, columns=columns, show="headings", height=12)
        for key, title, width in [
            ("name", "会话", 350), ("mode", "模式", 160), ("label", "对象", 136),
            ("source", "来源", 110), ("created", "创建时间", 260),
            ("raw", "原始数据", 85), ("result", "结果", 90),
        ]:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="w", stretch=True)
        self.tree.pack(fill="both", expand=True, pady=(8, 8))
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.show_detail())

        theme.section(self, "数据输出", pady=(8, 4))
        self.report_view = ReportView(
            self, self.app, height=14,
            default_visible=("monitor", "inputs", "results"))
        self.report_view.pack(fill="both", expand=True)
        self._report_document = None
        self.report_view.set_placeholder(
            "选择上方会话查看数据输出。", reset_visible=True)

    # ---------------------------------------------------------- 数据
    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        mode = self.v_filter.get()
        simulated = self._filter_map.get(mode)
        try:
            self.items = storage.list_sessions(simulated=simulated)
        except Exception as exc:
            self.items = []
            messagebox.showerror("读取失败", str(exc))
        for item in self.items:
            mode_name = item["mode_name"]
            if item.get("mode") == "switch":
                mode_name = i18n.t("整体")
            self.tree.insert("", "end", values=(
                item["name"], mode_name, item["label"],
                i18n.t("模拟") if item.get("simulated") else i18n.t("实测"),
                item["created"],
                f"{item['raw_bytes']/1024:.0f} KB" if item["has_raw"]
                else i18n.t("缺失"),
                i18n.t("有") if item["has_result"] else i18n.t("无")))
        self.items = list(self.items)
        root = storage.experiments_root()
        sim_root = storage.experiments_root(simulated=True)
        self._report_document = None
        self.report_view.set_placeholder(
            f"共 {len(self.items)} 个会话\n"
            f"实测数据：{root}\n模拟数据：{sim_root}\n"
            "选择上方会话查看数据输出。",
            reset_visible=True)

    def _selected(self):
        selection = self.tree.selection()
        if not selection:
            return None
        return self.items[self.tree.index(selection[0])]

    def show_detail(self):
        item = self._selected()
        if item is None:
            return
        try:
            document = reporting.from_session(item["path"])
        except Exception as exc:
            self._report_document = None
            self.report_view.set_placeholder(
                f"无法生成报告：{type(exc).__name__}: {exc}", reset_visible=True)
            return
        self._report_document = document
        self.report_view.set_document(document, reset_visible=True)

    # ---------------------------------------------------------- 操作
    def export(self):
        item = self._selected()
        if item is None:
            return messagebox.showinfo("未选择", "先选一个会话。")
        if self._report_document is None:
            return messagebox.showinfo("没有报告", "先选中会话生成数据输出。")
        path = filedialog.asksaveasfilename(defaultextension=".txt",
                                            filetypes=[("文本", "*.txt")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(self._report_document.render_text())
        except OSError as exc:
            return messagebox.showerror("导出失败", str(exc))
        messagebox.showinfo("已导出", path)

    def open_folder(self):
        item = self._selected()
        if item is None:
            return
        path = item["path"]
        try:
            open_path(path)
        except Exception as exc:
            messagebox.showerror("无法打开", str(exc))

    def _referencing_tabs(self, directory):
        """找出正在页签里打开了这个会话的页面。"""
        matches = []
        target = pathlib.Path(directory).resolve()
        for attr, title in (("sample_tab", "单一样品"),
                            ("switch_tab", "整体测量")):
            tab = getattr(self.app, attr, None)
            session = getattr(tab, "session_dir", None) if tab is not None else None
            if not session:
                continue
            try:
                same = pathlib.Path(session).resolve() == target
            except OSError:
                same = False
            if same:
                matches.append((tab, title))
        return matches

    def delete(self):
        item = self._selected()
        if item is None:
            return messagebox.showinfo("未选择", "先选一个会话。")
        referencing = self._referencing_tabs(item["path"])
        for tab, title in referencing:
            if getattr(tab, "runner", None) is not None:
                return messagebox.showwarning(
                    "正在采集",
                    f"这个会话正在「{title}」页采集中，先停止采集再删除。")
        extra = ""
        if referencing:
            titles = "、".join(f"「{title}」" for _tab, title in referencing)
            extra = (f"\n\n该会话目前还在 {titles} 页中打开；"
                     "删除后那一页会清空当前会话和测点。")
        if not messagebox.askyesno(
                "删除记录",
                f"确定删除这个会话吗？\n\n{item['name']}\n\n"
                f"整个会话目录（原始数据、结果和报告）会被永久删除，不能恢复。"
                f"{extra}",
                icon="warning", default="no"):
            return
        try:
            storage.delete_session(item["path"])
        except Exception as exc:
            return messagebox.showerror("删除失败", f"{type(exc).__name__}: {exc}")
        for tab, _title in referencing:
            reset = getattr(tab, "reset_session", None)
            if callable(reset):
                reset()
        self.refresh()

    # ---------------------------------------------------------- 重新计算
    def recompute(self, ask=False):
        """用原始数据重新计算；不覆盖原有结果，另存 recalc_*。"""
        item = self._selected()
        if item is None:
            return messagebox.showinfo("未选择", "先选一个会话。")
        directory = item["path"]
        meta = storage.read_meta(directory) or {}
        mode = meta.get("mode")
        params = None
        if ask:
            if mode == "sample":
                params = self._ask_params([
                    ("L_mm", "L 传感器间距 (mm)", meta.get("L_mm", 45.0), 2, 1.0, 500.0),
                    ("dL_mm", "dL 不确定度 (mm)", meta.get("dL_mm", 0.5), 2, 0.0, 20.0),
                    ("rho", "密度 ρ", meta.get("rho", 8960), 0, 10, 30000),
                    ("cp", "比热 cp", meta.get("cp", 385), 0, 10, 5000),
                ])
            elif mode == "switch":
                if meta.get("model_version") == conductance.MODEL_VERSION:
                    params = self._ask_params([
                        ("c_ref", "参考铜块热容 C_ref (J/K，0=未知)",
                         meta.get("C_ref", meta.get("C_J_per_K", 8.0)), 3, 0.0, 10000),
                        ("sigma_c_ref", "σC_ref (J/K)",
                         meta.get("sigma_C_ref", meta.get("sigma_C", 0.0)), 3, 0.0, 1000),
                    ])
                else:
                    params = self._ask_params([
                        ("capacity", "冷端热容 C (J/K)", meta.get("C_J_per_K", 8.0), 3, 0.01, 10000),
                        ("capacity_sigma", "σC (J/K)", meta.get("sigma_C", 0.0), 3, 0.0, 1000),
                    ])
            else:
                return messagebox.showinfo("不支持", "该会话不是测量会话。")
            if params is None:
                return
        try:
            if mode == "sample":
                outcome = replay.recompute_sample(directory, **(params or {}))
                raw_paths = sorted(pathlib.Path(directory).glob("raw_T*.csv"))
                results_override = outcome["report"]
                overrides = dict(outcome["params"])
            elif mode == "switch":
                if meta.get("model_version") == conductance.MODEL_VERSION:
                    outcome = replay.recompute_conductance(
                        directory, **(params or {}))
                    raw_paths = sorted(pathlib.Path(directory).glob("raw_T*.csv"))
                    results_override = outcome["report"]
                    overrides = dict(outcome["params"])
                    overrides["C_origin"] = meta.get("C_origin", "")
                else:
                    outcome = replay.recompute_switch(directory, **(params or {}))
                    raw_paths = sorted(pathlib.Path(directory).glob("raw_*.csv"))
                    lines = []
                    current_object = None
                    for entry in outcome["results"]:
                        object_id = entry.get("object", "")
                        if object_id != current_object:
                            current_object = object_id
                            lines.append(f"对象 {object_id}" if object_id
                                         else "对象（旧数据未记录编号）")
                        if "error" in entry:
                            lines.append(f"  [{entry['state']}] 计算失败：{entry['error']}")
                            continue
                        lines.append(f"  [{entry['state']}]")
                        lines.extend("    " + line
                                     for line in reporting.switch_result_lines(entry))
                    results_override = "\n".join(lines)
                    overrides = dict(outcome["params"])
                    overrides["C_origin"] = meta.get("C_origin", "")
            else:
                return messagebox.showinfo("不支持", "该会话不是测量会话。")
            document = reporting.from_session(
                directory, results_override=results_override,
                input_overrides=overrides, raw_paths=raw_paths,
                header_note="说明：本次为历史重新计算，使用当前程序；"
                            "未覆盖原 result.json / report.txt。")
        except SystemExit as exc:
            # thermal_inversion 的数据不足提示用 SystemExit；漏到这里会结束
            # Tk 主循环，表现为窗口直接闪退。
            return messagebox.showerror("重新计算失败", str(exc) or "数据不足")
        except Exception as exc:
            return messagebox.showerror("重新计算失败", f"{type(exc).__name__}: {exc}")

        with open(pathlib.Path(directory) / "recalc_report.txt", "w",
                  encoding="utf-8") as handle:
            handle.write(document.render_text())
        self._report_document = document
        self.report_view.set_document(document, reset_visible=True)
        messagebox.showinfo("完成", "已重新计算，结果写在会话目录的 recalc_report.txt。")

    def _ask_params(self, fields):
        """一个简单的参数对话框，fields = [(key, label, value, decimals, low, high)]。"""
        result = {}
        dlg = tk.Toplevel(self)
        dlg.title("重新计算参数")
        dlg.transient(self.winfo_toplevel())
        dlg.grab_set()
        label_width = theme.field_label_width(
            [field[1] for field in fields], 22)
        variables = []
        for key, label, value, decimals, low, high in fields:
            row = ttk.Frame(dlg, padding=(12, 6))
            row.pack(fill="x")
            ttk.Label(row, text=label, width=label_width,
                      anchor="w").pack(side="left")
            var = tk.StringVar(value=f"{value:.{decimals}f}")
            ttk.Spinbox(row, from_=low, to=high, increment=10.0 ** (-decimals),
                        textvariable=var, width=12).pack(side="left")
            variables.append((key, var, decimals, low, high))

        def confirm():
            for key, var, decimals, low, high in variables:
                try:
                    value = float(var.get())
                except ValueError:
                    messagebox.showerror("参数无效", key, parent=dlg)
                    return
                result[key] = round(min(max(value, low), high), decimals)
            dlg.destroy()

        buttons = ttk.Frame(dlg, padding=12)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="取消", command=dlg.destroy).pack(side="right")
        ttk.Button(buttons, text="计算", command=confirm).pack(side="right", padx=(0, 6))
        self.wait_window(dlg)
        return result or None

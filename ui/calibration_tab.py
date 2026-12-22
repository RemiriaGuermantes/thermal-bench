"""标定链处理页：已知 α 基准、系统偏差、WF/LFA 交叉比对。

本页是独立的处理台：普通测量结果不会自动套用标定链；用户在这里选择
一条历史单一样品会话和一个已知 α 的标定样品，处理后把结果保存在
calibration_chain.json。原始会话的 result.json / report.txt 不被改写。
"""
from __future__ import annotations

import pathlib
import time
import tkinter as tk
from tkinter import messagebox, ttk

from core import calibration, replay, storage
from core.reporting import INPUTS, MONITOR, RESULTS, ReportDocument, ReportSection
from ui import theme
from ui.report_view import ReportView


class CalibrationTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(20, 12, 20, 14))
        self.app = app
        self.f = app.f
        self.records = []
        self.sessions = []
        self._build()
        self.refresh()

    # ---------------------------------------------------------- 布局
    def _build(self):
        theme.page_head(self, "标定链", "已知 α 基准与比对")
        top = ttk.Frame(self)
        top.pack(fill="x", pady=(4, 0))
        self._build_records(top)
        self._build_sessions(top)
        ttk.Label(self,
                  text="α 单位 m²/s。",
                  style="Meta.TLabel", wraplength=1000,
                  justify="left").pack(anchor="w", pady=(4, 0))
        theme.section(self, "比对与交叉估算", pady=(10, 4), right=lambda bar:
                      ttk.Label(bar, text="结果不回写测量会话",
                                style="Meta.TLabel").pack(side="left"))
        self.report_view = ReportView(
            self, self.app, height=18,
            default_visible=(MONITOR, INPUTS, RESULTS))
        self.report_view.pack(fill="both", expand=True)
        self.report_view.set_placeholder(
            "选择标定样品和一条历史单一样品会话后处理并保存。",
            reset_visible=True)

    def _build_records(self, parent):
        left = ttk.Frame(parent, width=420)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tk.Frame(parent, width=1, bg=theme.HAIR).pack(
            side="left", fill="y", padx=(14, 14))

        theme.section(left, "标定样品（已知 α）")
        wrap = ttk.Frame(left)
        wrap.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(
            wrap, columns=("name", "known", "bias"),
            show="headings", height=6)
        for key, title, width in [
            ("name", "名称", 160), ("known", "已知α", 110),
            ("bias", "最新偏差", 130),
        ]:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, minwidth=50, anchor="w",
                             stretch=True)
        scroll = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._on_selection())

        buttons = ttk.Frame(left)
        buttons.pack(fill="x", pady=(6, 0))
        ttk.Button(buttons, text="新增标定样品…", command=self.add_record
                   ).pack(fill="x")
        row = ttk.Frame(left)
        row.pack(fill="x", pady=(4, 0))
        ttk.Button(row, text="编辑…", command=self.edit_record
                   ).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="删除", command=self.delete_record
                   ).pack(side="left", fill="x", expand=True, padx=(6, 0))

    def _build_sessions(self, parent):
        right = ttk.Frame(parent)
        right.pack(side="left", fill="both", expand=True)
        theme.section(right, "历史单一样品会话")
        wrap = ttk.Frame(right)
        wrap.pack(fill="both", expand=True)
        self.session_tree = ttk.Treeview(
            wrap, columns=("name", "label", "source", "result"),
            show="headings", height=9)
        for key, title, width in [
            ("name", "会话", 330), ("label", "样品", 120),
            ("source", "来源", 100), ("result", "结果", 90),
        ]:
            self.session_tree.heading(key, text=title)
            self.session_tree.column(key, width=width, minwidth=40, anchor="w",
                                     stretch=True)
        scroll = ttk.Scrollbar(wrap, orient="vertical",
                               command=self.session_tree.yview)
        self.session_tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.session_tree.pack(side="left", fill="both", expand=True)
        self.session_tree.bind("<<TreeviewSelect>>", lambda _e: self._on_selection())

        buttons = ttk.Frame(right)
        buttons.pack(fill="x", pady=(6, 0))
        ttk.Button(buttons, text="刷新会话", command=self.refresh_sessions
                   ).pack(side="left")
        ttk.Button(buttons, text="查看最近比对", command=self.show_latest
                   ).pack(side="left", padx=(6, 0))
        self.btn_process = ttk.Button(
            buttons, text="处理并保存比对", style="Primary.TButton",
            command=self.process, state="disabled")
        self.btn_process.pack(side="left", padx=(6, 0))

    # ---------------------------------------------------------- 数据刷新
    def refresh(self):
        """刷新标定样品和历史会话，尽量保留当前选择。"""
        record_id = self._selected_record().get("id") if self._selected_record() else None
        session_path = (self._selected_session().get("path")
                        if self._selected_session() else None)
        self.records = calibration.load_records()
        self.tree.delete(*self.tree.get_children())
        for record in self.records:
            latest = calibration.latest_link(record)
            bias = (latest or {}).get("bias", {}).get("phase")
            bias_text = f"{bias*100:+.2f}%" if bias is not None else "尚未处理"
            self.tree.insert("", "end", iid=record["id"], values=(
                record.get("name", ""),
                f"{record.get('known_alpha', 0):.3e}",
                bias_text))
        if record_id and self.tree.exists(record_id):
            self.tree.selection_set(record_id)
            self.tree.see(record_id)
        self.refresh_sessions(select=session_path)
        self._on_selection()

    def refresh_sessions(self, select=None):
        current = select
        if current is None:
            item = self._selected_session()
            current = item.get("path") if item else None
        self.sessions = [
            item for item in storage.list_sessions()
            if item.get("mode") == storage.MODE_SAMPLE
        ]
        self.session_tree.delete(*self.session_tree.get_children())
        for index, item in enumerate(self.sessions):
            self.session_tree.insert("", "end", iid=str(index), values=(
                item["name"], item["label"],
                "模拟" if item.get("simulated") else "实测",
                "有" if item["has_result"] else "无"))
        if current:
            for index, item in enumerate(self.sessions):
                if item.get("path") == current:
                    self.session_tree.selection_set(str(index))
                    self.session_tree.see(str(index))
                    break
        self._on_selection()

    def _selected_record(self):
        selection = self.tree.selection() if hasattr(self, "tree") else ()
        if not selection:
            return None
        wanted = selection[0]
        for record in self.records:
            if record.get("id") == wanted:
                return record
        return None

    def _selected_session(self):
        selection = (self.session_tree.selection()
                     if hasattr(self, "session_tree") else ())
        if not selection:
            return None
        try:
            return self.sessions[int(selection[0])]
        except (IndexError, ValueError):
            return None

    def _on_selection(self):
        if not hasattr(self, "btn_process"):
            return
        ready = self._selected_record() is not None and self._selected_session() is not None
        self.btn_process.config(state="normal" if ready else "disabled")

    # ---------------------------------------------------------- 标定样品维护
    def add_record(self):
        data = self._record_dialog()
        if data is None:
            return
        try:
            record = calibration.add_record(data)
        except (ValueError, OSError) as exc:
            return messagebox.showerror("无法保存", str(exc))
        self.refresh()
        if self.tree.exists(record["id"]):
            self.tree.selection_set(record["id"])
            self.tree.see(record["id"])

    def edit_record(self):
        record = self._selected_record()
        if record is None:
            return messagebox.showinfo("未选择", "先选择一条标定样品记录。")
        data = self._record_dialog(record)
        if data is None:
            return
        try:
            calibration.update_record(record["id"], data)
        except (ValueError, OSError) as exc:
            return messagebox.showerror("无法保存", str(exc))
        self.refresh()

    def delete_record(self):
        record = self._selected_record()
        if record is None:
            return messagebox.showinfo("未选择", "先选择一条标定样品记录。")
        if not messagebox.askyesno(
                "删除标定样品",
                f"确定删除「{record.get('name')}」及其保存的比对记录吗？\n"
                "测量会话本身不会被删除。"):
            return
        try:
            calibration.delete_record(record["id"])
        except (ValueError, OSError) as exc:
            return messagebox.showerror("删除失败", str(exc))
        self.refresh()
        self.report_view.set_placeholder(
            "已删除标定样品记录；测量会话本身未被删除。",
            reset_visible=True)

    def _record_dialog(self, record=None):
        editing = record is not None
        dlg = tk.Toplevel(self)
        dlg.title("编辑标定样品" if editing else "新增标定样品")
        dlg.transient(self.winfo_toplevel())
        dlg.configure(bg=theme.BG)
        body = ttk.Frame(dlg, padding=(18, 14))
        body.pack(fill="both", expand=True)
        ttk.Label(
            body,
            text="已知 α 为基准；没有的项留空。",
            style="Meta.TLabel", wraplength=560, justify="left"
        ).pack(anchor="w", pady=(0, 8))

        values = record or {}
        v = {
            "name": tk.StringVar(value=values.get("name", "")),
            "material": tk.StringVar(value=values.get("material", "")),
            "known_alpha": tk.StringVar(
                value=self._fmt(values.get("known_alpha", ""))),
            "known_alpha_sigma": tk.StringVar(
                value=self._fmt(values.get("known_alpha_sigma", 0))),
            "source": tk.StringVar(value=values.get("source", "")),
            "date": tk.StringVar(value=values.get("date", time.strftime("%Y-%m-%d"))),
            "notes": tk.StringVar(value=values.get("notes", "")),
            "wf_sigma": tk.StringVar(
                value=self._fmt(values.get("wf_sigma", ""))),
            "wf_temperature": tk.StringVar(
                value=self._fmt(values.get("wf_temperature", ""))),
            "wf_lorenz": tk.StringVar(
                value=self._fmt(values.get("wf_lorenz", calibration.DEFAULT_LORENZ))),
            "lfa_alpha": tk.StringVar(
                value=self._fmt(values.get("lfa_alpha", ""))),
            "lfa_alpha_sigma": tk.StringVar(
                value=self._fmt(values.get("lfa_alpha_sigma", 0))),
            "lfa_source": tk.StringVar(value=values.get("lfa_source", "")),
            "lfa_date": tk.StringVar(value=values.get("lfa_date", "")),
        }

        label_width = theme.field_label_width([
            "标定样品名称", "材料", "已知 α (m²/s)",
            "已知 α 不确定度 (m²/s)", "已知 α 来源", "日期", "备注",
            "电导率 σ (S/m)", "温度 T (K)", "Lorenz 常数 (WΩ/K²)",
            "第三方 α (m²/s)", "第三方 α 不确定度 (m²/s)",
            "LFA 来源/机构", "LFA 日期",
        ], 25)

        def add_field(parent, label, variable, hint=""):
            row = ttk.Frame(parent)
            row.pack(fill="x", pady=2)
            ttk.Label(row, text=label, width=label_width,
                      anchor="w").pack(side="left")
            entry = ttk.Entry(row, textvariable=variable)
            entry.pack(side="left", fill="x", expand=True)
            if hint:
                ttk.Label(row, text=hint, style="Meta.TLabel").pack(
                    side="left", padx=(6, 0))
            return entry

        first = ttk.Frame(body)
        first.pack(fill="x")
        name_entry = add_field(first, "标定样品名称", v["name"])
        add_field(first, "材料", v["material"])
        add_field(first, "已知 α (m²/s)", v["known_alpha"])
        add_field(first, "已知 α 不确定度 (m²/s)", v["known_alpha_sigma"])
        add_field(first, "已知 α 来源", v["source"])
        add_field(first, "日期", v["date"])
        add_field(first, "备注", v["notes"])

        theme.section(body, "Wiedemann–Franz 交叉估算（可留空）")
        wf = ttk.Frame(body)
        wf.pack(fill="x")
        add_field(wf, "电导率 σ (S/m)", v["wf_sigma"])
        add_field(wf, "温度 T (K)", v["wf_temperature"])
        add_field(wf, "Lorenz 常数 (WΩ/K²)", v["wf_lorenz"])
        ttk.Label(wf, text="k_WF = L0 · σ · T；算出后与实测 k 比较。",
                  style="Meta.TLabel").pack(anchor="w", pady=(2, 0))

        theme.section(body, "LFA 第三方比对（可留空）")
        lfa = ttk.Frame(body)
        lfa.pack(fill="x")
        add_field(lfa, "第三方 α (m²/s)", v["lfa_alpha"])
        add_field(lfa, "第三方 α 不确定度 (m²/s)", v["lfa_alpha_sigma"])
        add_field(lfa, "LFA 来源/机构", v["lfa_source"])
        add_field(lfa, "LFA 日期", v["lfa_date"])

        result = {"data": None}

        def save():
            data = {key: variable.get().strip() for key, variable in v.items()}
            try:
                clean = calibration.validate_record(data)
            except ValueError as exc:
                messagebox.showerror("参数无效", str(exc), parent=dlg)
                return
            result["data"] = clean
            dlg.destroy()

        def cancel():
            dlg.destroy()

        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="取消", command=cancel).pack(side="right")
        ttk.Button(buttons, text="保存", command=save,
                   style="Primary.TButton").pack(side="right", padx=(0, 8))

        dlg.protocol("WM_DELETE_WINDOW", cancel)
        dlg.bind("<Escape>", lambda _e: cancel())
        dlg.update_idletasks()
        try:
            top = self.winfo_toplevel()
            x = top.winfo_rootx() + max(0, (top.winfo_width() - dlg.winfo_width()) // 2)
            y = top.winfo_rooty() + max(0, (top.winfo_height() - dlg.winfo_height()) // 2)
            dlg.geometry(f"+{x}+{y}")
        except tk.TclError:
            pass
        dlg.grab_set()
        name_entry.focus_set()
        dlg.wait_window()
        return result["data"]

    @staticmethod
    def _fmt(value):
        if value is None or value == "":
            return ""
        try:
            return f"{float(value):g}"
        except (TypeError, ValueError):
            return str(value)

    # ---------------------------------------------------------- 历史处理
    def _show_report(self, record, link):
        sections = calibration.comparison_sections(record, link)
        standard = link.get("standard") or {}
        document = ReportDocument(
            header=[
                "标定链处理结果",
                f"标定样品：{standard.get('name') or record.get('name', '—')}",
                f"历史会话：{link.get('session_name', '—')}",
            ],
            sections=[ReportSection(key, title, lines)
                      for key, title, lines in sections])
        self.report_view.set_document(document, reset_visible=True)

    def show_latest(self):
        record = self._selected_record()
        if record is None:
            return messagebox.showinfo("未选择", "先选择一条标定样品记录。")
        link = calibration.latest_link(record)
        if link is None:
            return messagebox.showinfo("没有记录", "这条标定样品还没有处理结果。")
        self._show_report(record, link)

    def process(self):
        record = self._selected_record()
        if record is None:
            return messagebox.showinfo("未选择标定样品", "先在左侧选择一条标定样品。")
        session = self._selected_session()
        if session is None:
            return messagebox.showinfo("未选择会话", "先在右侧选择一条历史单一样品会话。")
        path = pathlib.Path(session["path"])
        sample_tab = getattr(self.app, "sample_tab", None)
        if (sample_tab is not None and getattr(sample_tab, "runner", None) is not None
                and getattr(sample_tab, "session_dir", None)):
            try:
                if pathlib.Path(sample_tab.session_dir).resolve() == path.resolve():
                    return messagebox.showinfo(
                        "正在采集", "这条会话还在采集中，先等本点采集结束再处理。")
            except OSError:
                pass
        self.configure(cursor="watch")
        self.update_idletasks()
        try:
            outcome = replay.recompute_sample(path)
        except (ValueError, OSError) as exc:
            return messagebox.showerror("无法处理", str(exc))
        finally:
            self.configure(cursor="")
        meta = storage.read_meta(path) or {}
        try:
            link = calibration.compare_analysis(
                record, outcome.get("analysis"), path, meta=meta)
            saved = calibration.add_link(record["id"], link)
        except (ValueError, OSError) as exc:
            return messagebox.showerror("无法保存比对", str(exc))
        self.refresh()
        self._show_report(saved, link)

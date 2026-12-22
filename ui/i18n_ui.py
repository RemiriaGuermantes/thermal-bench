"""Display-time translation for Tk widgets and standard dialogs.

Widget source text remains Chinese.  The wrappers translate the text option on
construction and on every later ``configure(text=...)`` call.  The selected
language is fixed for the lifetime of a process; the app restarts after the
language selector changes.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core import i18n


_installed = False


def _tr(value):
    return i18n.t(value) if isinstance(value, str) else value


def _translate_dict(cnf):
    if isinstance(cnf, dict) and "text" in cnf:
        cnf = dict(cnf)
        cnf["text"] = _tr(cnf["text"])
    return cnf


class _TextMixin:
    def __init__(self, master=None, cnf=None, **kw):
        if isinstance(cnf, dict):
            cnf = _translate_dict(cnf)
            merged = dict(cnf)
            merged.update(kw)
            kw = merged
        if "text" in kw:
            kw["text"] = _tr(kw["text"])
        super().__init__(master, **kw)

    def configure(self, cnf=None, **kw):
        if "text" in kw:
            kw["text"] = _tr(kw["text"])
        if cnf is not None:
            cnf = _translate_dict(cnf)
        return super().configure(cnf, **kw)

    config = configure


def _make_widget(base):
    return type(f"_I18n{base.__name__}", (_TextMixin, base), {})


def _wrap_canvas():
    if getattr(tk.Canvas.create_text, "_dsh_i18n", False):
        return

    def create_text(self, *args, **kw):
        if "text" in kw:
            kw["text"] = _tr(kw["text"])
        return original_create_text(self, *args, **kw)

    def itemconfigure(self, tagOrId, cnf=None, **kw):
        if "text" in kw:
            kw["text"] = _tr(kw["text"])
        if cnf is not None:
            cnf = _translate_dict(cnf)
        return original_itemconfigure(self, tagOrId, cnf, **kw)

    original_create_text = tk.Canvas.create_text
    original_itemconfigure = tk.Canvas.itemconfigure
    create_text._dsh_i18n = True
    itemconfigure._dsh_i18n = True
    tk.Canvas.create_text = create_text
    tk.Canvas.itemconfigure = itemconfigure


def _wrap_treeview():
    if getattr(ttk.Treeview.heading, "_dsh_i18n", False):
        return
    original_heading = ttk.Treeview.heading
    original_insert = ttk.Treeview.insert
    original_item = ttk.Treeview.item

    def translate_values(values):
        if isinstance(values, (list, tuple)):
            return type(values)(_tr(value) for value in values)
        return values

    def heading(self, column, **kw):
        if "text" in kw:
            kw["text"] = _tr(kw["text"])
        return original_heading(self, column, **kw)

    def insert(self, parent, index, iid=None, **kw):
        if "values" in kw:
            kw["values"] = translate_values(kw["values"])
        return original_insert(self, parent, index, iid, **kw)

    def item(self, item, **kw):
        if "values" in kw:
            kw["values"] = translate_values(kw["values"])
        return original_item(self, item, **kw)

    heading._dsh_i18n = True
    insert._dsh_i18n = True
    item._dsh_i18n = True
    ttk.Treeview.heading = heading
    ttk.Treeview.insert = insert
    ttk.Treeview.item = item


def _wrap_filedialog(name, title):
    original = getattr(filedialog, name)
    if getattr(original, "_dsh_i18n", False):
        return

    def wrapped(*args, **kw):
        if not kw.get("title"):
            kw["title"] = i18n.t(title)
        filetypes = kw.get("filetypes")
        if filetypes:
            kw["filetypes"] = [
                (i18n.t(label), pattern) for label, pattern in filetypes]
        return original(*args, **kw)

    wrapped._dsh_i18n = True
    setattr(filedialog, name, wrapped)


def _wrap_messagebox(name):
    original = getattr(messagebox, name)
    if getattr(original, "_dsh_i18n", False):
        return

    def wrapped(title=None, message=None, *args, **kw):
        if title is not None:
            title = _tr(title)
        if message is not None:
            message = _tr(message)
        return original(title, message, *args, **kw)

    wrapped._dsh_i18n = True
    setattr(messagebox, name, wrapped)


def _wrap_title():
    original = tk.Wm.wm_title
    if getattr(original, "_dsh_i18n", False):
        return

    def title(self, string=None):
        if string is not None:
            string = _tr(string)
        return original(self, string)

    title._dsh_i18n = True
    tk.Wm.wm_title = title
    tk.Wm.title = title


def install():
    """Install wrappers once.  The selected language is then fixed."""
    global _installed
    if _installed:
        return
    for module, name in (
            (tk, "Label"), (tk, "Button"), (tk, "Checkbutton"),
            (tk, "Radiobutton"), (tk, "Message"), (tk, "LabelFrame"),
            (ttk, "Label"), (ttk, "Button"), (ttk, "Checkbutton"),
            (ttk, "Radiobutton"), (ttk, "LabelFrame")):
        base = getattr(module, name, None)
        if base is not None:
            setattr(module, name, _make_widget(base))
    _wrap_canvas()
    _wrap_treeview()
    _wrap_title()
    _wrap_filedialog("asksaveasfilename", "保存文件")
    _wrap_filedialog("askopenfilename", "打开文件")
    _wrap_filedialog("askdirectory", "选择文件夹")
    for name in ("showinfo", "showwarning", "showerror", "askquestion",
                 "askyesno", "askokcancel", "askyesnocancel",
                 "askretrycancel"):
        if hasattr(messagebox, name):
            _wrap_messagebox(name)
    _installed = True

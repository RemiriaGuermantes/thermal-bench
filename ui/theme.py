"""界面主题：纸面、墨色与旧期刊式排版，支持日间/夜间双主题。

日间是一套以"纸、墨、朱批、烫金"为核心的界面语言：
  象牙白 #F5F0E6  纸面；细纸纹只作极淡的底子
  石墨灰 #303238  正文与主线
  麦金色 #C6A66B  细线、版心标记与次级强调
  砖红   #A54439  朱批、主操作与故障
夜间沿用同一组麦穗金与砖红，把纸面换成灯黑、正文换成暖白，去掉纸纹：
  灯黑 #1D1B18  页面； #24211D 面板； #171614 输入与表格
  暖白 #EEE6D5  正文； #8B8578 次级文字
  麦穗金 #C6A66B、砖红 #C25A4B 仍承担强调与告警
页面用页首双细线、分节金线小标记、细边框和图表组织层级；
页签用一条红色书签带标记当前页，切换时只做短促的落位。
"""
from __future__ import annotations

import json
import math
import pathlib
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from core import i18n
from ui.font_bundle import ensure_bundled_fonts

# 字体随软件放在 fonts/ 下；导入主题时先注册到当前进程，用户不必预装。
ensure_bundled_fonts()

BG = "#F5F0E6"
INK = "#303238"
GOLD = "#C6A66B"
BRICK = "#A54439"

PANEL = "#FBF7EE"
FIELD = "#FFFCF6"
HAIR = "#D9D2C3"
MUTED = "#615C53"
PALE_BRICK = "#F0E2DC"
PALE_GOLD = "#F3EBDD"

# 扩展 token：保持原有控件语义，同时给夜间版留出冷暖层次。
RULE = INK                     # 页首/图表上沿的强分隔线
FOCUS = INK                    # 输入焦点/按钮激活时的边框
CHART = FIELD                  # 图表画布（夜间与输入区区分）
PLACEHOLDER = "#BEB6A6"        # 图表占位文字
SILVER = "#B8B2A4"
SURFACE_ALT = "#F0E9DB"
INK_SECONDARY = "#56565A"
LINE_STRONG = "#C3B7A2"
GOLD_STRONG = "#A88A4E"
BRICK_STRONG = "#8C362D"
DISABLED_INK = "#ADA79A"
DISABLED_BORDER = "#E4DED0"
PRIMARY_DISABLED_INK = "#CDB9B3"

# 夜间 token 取自《现象处理研究》工作台的深色值；浅色保持本软件原貌。
DEFAULT_THEME = "light"
LIGHT = {
    "BG": BG, "PANEL": PANEL, "FIELD": FIELD, "CHART": CHART,
    "INK": INK, "MUTED": MUTED, "GOLD": GOLD, "BRICK": BRICK,
    "HAIR": HAIR, "PALE_BRICK": PALE_BRICK, "PALE_GOLD": PALE_GOLD,
    "RULE": RULE, "FOCUS": FOCUS, "PLACEHOLDER": PLACEHOLDER, "SILVER": SILVER,
    "SURFACE_ALT": SURFACE_ALT, "INK_SECONDARY": INK_SECONDARY,
    "LINE_STRONG": LINE_STRONG, "GOLD_STRONG": GOLD_STRONG,
    "BRICK_STRONG": BRICK_STRONG, "DISABLED_INK": DISABLED_INK,
    "DISABLED_BORDER": DISABLED_BORDER,
    "PRIMARY_DISABLED_INK": PRIMARY_DISABLED_INK,
}
DARK = {
    "BG": "#1D1B18", "PANEL": "#24211D", "FIELD": "#171614",
    "CHART": "#24211D", "INK": "#EEE6D5", "MUTED": "#8B8578",
    "GOLD": "#C6A66B", "BRICK": "#C25A4B", "HAIR": "#3B352C",
    "PALE_BRICK": "#39251F", "PALE_GOLD": "#352E22",
    "RULE": "#51473A", "FOCUS": "#C6A66B", "PLACEHOLDER": "#8F897D", "SILVER": "#8F897D",
    "SURFACE_ALT": "#2A2621", "INK_SECONDARY": "#B8B2A4",
    "LINE_STRONG": "#51473A", "GOLD_STRONG": "#D2B27A",
    "BRICK_STRONG": "#A5463B", "DISABLED_INK": "#6B655A",
    "DISABLED_BORDER": "#3B352C", "PRIMARY_DISABLED_INK": "#6E4A43",
}
PALETTES = {"light": LIGHT, "dark": DARK}
ACTIVE_THEME = DEFAULT_THEME


def normalize_theme(value, default=DEFAULT_THEME):
    """把 theme 参数、偏好文件值统一成 light/dark。"""
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("dark", "night", "夜间"):
            return "dark"
        if text in ("light", "day", "日间"):
            return "light"
    return default


def current_theme():
    return ACTIVE_THEME


def palette(mode=None):
    """返回指定主题的 token 字典（副本）。"""
    key = ACTIVE_THEME if mode is None else normalize_theme(mode, ACTIVE_THEME)
    return dict(PALETTES.get(key, LIGHT))


def color(token, mode=None):
    """按 token 名取当前主题颜色，供运行时重绘使用。"""
    key = ACTIVE_THEME if mode is None else normalize_theme(mode, ACTIVE_THEME)
    return PALETTES.get(key, LIGHT).get(token, globals().get(token))


def set_theme(mode):
    """切换当前 token；不直接重绘既有控件，由 App 的 apply_theme 负责。"""
    global ACTIVE_THEME
    key = normalize_theme(mode, ACTIVE_THEME)
    for name, value in PALETTES[key].items():
        globals()[name] = value
    ACTIVE_THEME = key
    return key


def preference_path():
    """主题偏好放在可写数据目录，与实验记录并列。"""
    from core.runtime import app_root
    return app_root() / "ui_theme.json"


def load_theme_preference(path=None):
    path = pathlib.Path(path) if path is not None else preference_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DEFAULT_THEME
    value = data.get("theme") if isinstance(data, dict) else data
    return normalize_theme(value, DEFAULT_THEME)


def save_theme_preference(mode, path=None):
    """保存主题偏好；目录不可写时静默失败，不影响本次界面切换。"""
    path = pathlib.Path(path) if path is not None else preference_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(
            json.dumps({"theme": normalize_theme(mode)}, ensure_ascii=False,
                       indent=2) + "\n",
            encoding="utf-8")
        temp.replace(path)
        return True
    except OSError:
        try:
            if path.with_name(path.name + ".tmp").exists():
                path.with_name(path.name + ".tmp").unlink()
        except OSError:
            pass
        return False

# Windows exposes the variable font's named instance under a localized
# SemiBold family. On Linux fontconfig exposes the base variable family and
# selects the instance by weight; font_bundle pins its regular pattern to
# demibold so the CJK UI keeps the same visual weight.
if sys.platform.startswith("linux"):
    CJK_DEFAULT_FAMILY = "Source Han Serif CN VF"
    EDITOR_FAMILY = "DejaVu Sans Mono"
else:
    CJK_DEFAULT_FAMILY = "思源宋体 CN VF SemiBold"
    EDITOR_FAMILY = "Consolas"
CJK_FAMILY = CJK_DEFAULT_FAMILY
CJK_WEIGHT = "normal"
# 中文与繁体中文界面使用思源宋体 SemiBold；英文/德文界面所有标签、
# 按钮、表格、对话框、报告和配置编辑器统一使用 Cardo Bold。
# 用户数据里已有的中文名称由系统字体回退显示。
LATIN_FAMILY = "Cardo"
LATIN_WEIGHT = "bold"


def ui_font_family(language=None):
    """English/German UI uses Cardo for every label; CJK UI keeps Source Han."""
    language = language or i18n.language()
    return "Cardo" if language in ("en", "de") else CJK_DEFAULT_FAMILY


def ui_font_weight(language=None):
    language = language or i18n.language()
    return "bold" if language in ("en", "de") else "normal"

SIZE = dict(cjk=14, cjk_small=14, cjk_section=14, cjk_page=20,
            cjk_value=20, cjk_title=26, cjk_headline=28, cjk_meta=11,
            lat=15, lat_small=15, lat_big=27, lat_value=21, lat_tick=13)

_FONTS = {}
_FONT_ROOT = None


def fonts(root):
    global _FONT_ROOT
    # Tk 字体对象属于创建它们的解释器；测试或重开窗口时需跟着新 root 重建。
    if root is not _FONT_ROOT:
        _FONTS.clear()
        _FONT_ROOT = root
    if not _FONTS:
        def make(family, size, weight="normal"):
            return tkfont.Font(root=root, family=family, size=size, weight=weight)
        latin = lambda size: make(LATIN_FAMILY, size, LATIN_WEIGHT)
        if i18n.language() in ("en", "de"):
            editor = make(CJK_FAMILY, 10, CJK_WEIGHT)
        else:
            editor = make(EDITOR_FAMILY, 10)
        _FONTS.update(
            cjk=make(CJK_FAMILY, SIZE["cjk"], CJK_WEIGHT),
            cjk_big=make(CJK_FAMILY, SIZE["cjk_title"], CJK_WEIGHT),
            cjk_small=make(CJK_FAMILY, SIZE["cjk_small"], CJK_WEIGHT),
            cjk_section=make(CJK_FAMILY, SIZE["cjk_section"], CJK_WEIGHT),
            cjk_page=make(CJK_FAMILY, SIZE["cjk_page"], CJK_WEIGHT),
            cjk_headline=make(CJK_FAMILY, SIZE["cjk_headline"], CJK_WEIGHT),
            cjk_meta=make(CJK_FAMILY, SIZE["cjk_meta"], CJK_WEIGHT),
            cjk_value=make(CJK_FAMILY, SIZE["cjk_value"], CJK_WEIGHT),
            lat=latin(SIZE["lat"]),
            lat_small=latin(SIZE["lat_small"]),
            lat_big=latin(SIZE["lat_big"]),
            lat_value=latin(SIZE["lat_value"]),
            lat_tick=latin(SIZE["lat_tick"]),
            editor=editor,
        )
    return _FONTS


def _family_ok(root, family):
    try:
        return tkfont.Font(root=root, family=family, size=10).actual("family") == family
    except tk.TclError:
        return False


def build_style(root):
    """统一 ttk 外观；返回字体字典。"""
    global CJK_FAMILY, CJK_WEIGHT, LATIN_FAMILY
    latin_ui = i18n.language() in ("en", "de")
    preferred = ui_font_family()
    preferred_weight = ui_font_weight()
    if CJK_FAMILY != preferred or CJK_WEIGHT != preferred_weight:
        CJK_FAMILY = preferred
        CJK_WEIGHT = preferred_weight
        _FONTS.clear()
    ensure_bundled_fonts()
    if not _family_ok(root, CJK_FAMILY):
        candidates = (
            ("Cardo", "Georgia", "Times New Roman",
             "Source Han Serif CN VF SemiBold", "Source Han Serif CN",
             "Noto Serif SC", "宋体")
            if latin_ui else
            ("Source Han Serif CN VF SemiBold", "思源宋体 CN VF Medium",
             "思源宋体 CN VF", "Source Han Serif CN VF Medium",
             "Source Han Serif CN VF", "思源宋体",
             "Source Han Serif CN", "Noto Serif SC SemiBold",
             "Noto Serif SC Medium", "Noto Serif SC", "宋体")
        )
        for candidate in candidates:
            if _family_ok(root, candidate):
                CJK_FAMILY = candidate
                break
        _FONTS.clear()
    CJK_WEIGHT = "bold" if latin_ui else "normal"
    if not _family_ok(root, LATIN_FAMILY):
        for candidate in ("Cardo", "Georgia"):
            if _family_ok(root, candidate):
                LATIN_FAMILY = candidate
                break
        _FONTS.clear()
    f = fonts(root)

    try:
        root.tk.call("tk", "scaling", max(root.winfo_fpixels("1i") / 72.0, 1.0))
    except tk.TclError:
        pass

    style = ttk.Style(root)
    style.theme_use("clam")
    root.configure(bg=BG)

    style.configure(".", background=BG, foreground=INK, font=f["cjk"],
                    borderwidth=0, focuscolor=BG)
    style.configure("TFrame", background=BG)
    style.configure("Panel.TFrame", background=PANEL)
    style.configure("TLabel", background=BG, foreground=INK, font=f["cjk"])
    style.configure("Title.TLabel", background=BG, foreground=INK, font=f["cjk_big"])
    style.configure("PageTitle.TLabel", background=BG, foreground=INK,
                    font=f["cjk_headline"])
    style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=f["cjk_small"])
    style.configure("Meta.TLabel", background=BG, foreground=MUTED, font=f["cjk_meta"])
    style.configure("Deck.TLabel", background=BG, foreground=BRICK, font=f["cjk_meta"])
    style.configure("Section.TLabel", background=BG, foreground=INK,
                    font=f["cjk_meta"])
    style.configure("Gold.TLabel", background=BG, foreground=MUTED, font=f["cjk_small"])
    style.configure("Mono.TLabel", background=BG, foreground=INK, font=f["lat"])

    style.configure("TButton", background=BG, foreground=INK, font=f["cjk"],
                    bordercolor=HAIR, lightcolor=HAIR, darkcolor=HAIR,
                    relief="solid", padding=(11, 6), borderwidth=1)
    style.map("TButton",
              background=[("active", PALE_GOLD), ("pressed", PALE_BRICK),
                          ("disabled", BG)],
              foreground=[("disabled", DISABLED_INK)],
              bordercolor=[("active", FOCUS), ("pressed", FOCUS),
                           ("disabled", DISABLED_BORDER)],
              lightcolor=[("!disabled", HAIR)],
              darkcolor=[("!disabled", HAIR)])
    style.configure("Primary.TButton", background=BG, foreground=BRICK,
                    bordercolor=BRICK, lightcolor=BRICK, darkcolor=BRICK,
                    font=f["cjk"], padding=(12, 7), borderwidth=1, relief="solid")
    style.map("Primary.TButton",
              background=[("active", PALE_BRICK), ("pressed", PALE_BRICK),
                          ("disabled", BG)],
              foreground=[("disabled", PRIMARY_DISABLED_INK)],
              bordercolor=[("disabled", DISABLED_BORDER)],
              lightcolor=[("!disabled", BRICK)],
              darkcolor=[("!disabled", BRICK)])
    style.configure("Gold.TButton", background=BG, foreground=INK,
                    bordercolor=HAIR, lightcolor=HAIR, darkcolor=HAIR,
                    font=f["cjk"], padding=(12, 7), borderwidth=1, relief="solid")
    style.map("Gold.TButton",
              background=[("active", PALE_GOLD), ("pressed", PALE_BRICK),
                          ("disabled", BG)],
              bordercolor=[("disabled", DISABLED_BORDER)],
              foreground=[("disabled", DISABLED_INK)],
              lightcolor=[("!disabled", HAIR)],
              darkcolor=[("!disabled", HAIR)])

    style.configure("TSpinbox", fieldbackground=FIELD, background=FIELD,
                    foreground=INK, font=f["lat"], bordercolor=HAIR,
                    lightcolor=HAIR, darkcolor=HAIR, arrowcolor=INK,
                    insertcolor=INK, padding=(6, 5), borderwidth=1)
    style.map("TSpinbox",
              background=[("readonly", FIELD), ("disabled", BG)],
              bordercolor=[("focus", FOCUS)],
              lightcolor=[("focus", FOCUS)],
              darkcolor=[("focus", FOCUS)],
              arrowcolor=[("disabled", DISABLED_INK)],
              selectbackground=[("!disabled", PALE_GOLD)],
              selectforeground=[("!disabled", INK)])
    style.configure("TCombobox", fieldbackground=FIELD, background=BG,
                    foreground=INK, font=f["cjk"], bordercolor=HAIR,
                    lightcolor=HAIR, darkcolor=HAIR, arrowcolor=INK,
                    padding=(8, 6), borderwidth=1)
    style.map("TCombobox",
              fieldbackground=[("readonly", FIELD)],
              background=[("readonly", BG), ("active", PALE_GOLD),
                          ("pressed", PALE_BRICK), ("disabled", BG)],
              foreground=[("readonly", "focus", INK),
                          ("disabled", DISABLED_INK)],
              arrowcolor=[("disabled", DISABLED_INK)],
              bordercolor=[("focus", FOCUS)],
              lightcolor=[("focus", FOCUS)],
              darkcolor=[("focus", FOCUS)],
              selectbackground=[("!disabled", PALE_GOLD)],
              selectforeground=[("!disabled", INK)])
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", INK)
    root.option_add("*TCombobox*Listbox.selectBackground", INK)
    root.option_add("*TCombobox*Listbox.selectForeground", BG)
    root.option_add("*TCombobox*Listbox.font", f["cjk"])

    style.configure("TProgressbar", background=INK, troughcolor=PANEL,
                    bordercolor=HAIR, lightcolor=INK, darkcolor=INK, thickness=4)
    style.configure("TSeparator", background=HAIR)

    # 表格通常同时含中文和数字，不能把整张表设成 Cardo（Cardo 没有汉字，
    # 会触发系统字体回退）；只有纯数字的测点表另用 Numeric.Treeview。
    style.configure("Treeview", background=FIELD, fieldbackground=FIELD,
                    foreground=INK, font=f["cjk"], rowheight=32,
                    bordercolor=HAIR, borderwidth=0)
    style.map("Treeview", background=[("selected", PALE_GOLD)],
              foreground=[("selected", INK)])
    style.configure("Treeview.Heading", background=BG, foreground=MUTED,
                    font=f["cjk_small"], relief="flat", padding=(4, 8))
    style.map("Treeview.Heading", background=[("active", BG)])
    style.configure("Numeric.Treeview", background=FIELD, fieldbackground=FIELD,
                    foreground=INK, font=f["lat"], rowheight=32,
                    bordercolor=HAIR, borderwidth=0)
    style.map("Numeric.Treeview", background=[("selected", PALE_GOLD)],
              foreground=[("selected", INK)])
    style.configure("Numeric.Treeview.Heading", background=BG, foreground=MUTED,
                    font=f["cjk_small"], relief="flat", padding=(4, 8))
    style.map("Numeric.Treeview.Heading", background=[("active", BG)])
    style.configure("Vertical.TScrollbar", background=BG, troughcolor=FIELD,
                    bordercolor=BG, lightcolor=HAIR, darkcolor=HAIR,
                    arrowcolor=INK, relief="flat", width=12)
    style.configure("Horizontal.TScrollbar", background=BG, troughcolor=FIELD,
                    bordercolor=BG, lightcolor=HAIR, darkcolor=HAIR,
                    arrowcolor=INK, relief="flat")


    # 页签名：主界面使用自绘的书签带；这里保留 ttk 页签的纸面风格。
    style.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 4, 0, 0))
    style.configure("TNotebook.Tab", background=PANEL, foreground=MUTED,
                    font=f["cjk"], padding=(18, 10), borderwidth=0)
    style.map("TNotebook.Tab",
              background=[("selected", BRICK)],
              foreground=[("selected", BG)],
              expand=[("selected", (0, 0, 0, 0))])

    style.configure("TCheckbutton", background=BG, foreground=INK, font=f["cjk"],
                    indicatorbackground=FIELD, indicatorforeground=INK,
                    upperbordercolor=HAIR, lowerbordercolor=HAIR)
    style.map("TCheckbutton",
              background=[("active", BG)],
              indicatorbackground=[("pressed", PALE_GOLD),
                                   ("disabled", FIELD)],
              indicatorforeground=[("disabled", DISABLED_INK)],
              lightcolor=[("!disabled", HAIR)],
              darkcolor=[("!disabled", HAIR)])
    style.configure("TRadiobutton", background=BG, foreground=INK, font=f["cjk"],
                    indicatorbackground=FIELD, indicatorforeground=INK,
                    upperbordercolor=HAIR, lowerbordercolor=HAIR)
    style.map("TRadiobutton",
              background=[("active", BG)],
              indicatorbackground=[("pressed", PALE_GOLD),
                                   ("disabled", FIELD)],
              indicatorforeground=[("disabled", DISABLED_INK)],
              lightcolor=[("!disabled", HAIR)],
              darkcolor=[("!disabled", HAIR)])
    style.configure("TEntry", fieldbackground=FIELD, foreground=INK, font=f["cjk"],
                    bordercolor=HAIR, lightcolor=HAIR, darkcolor=HAIR,
                    insertcolor=INK, padding=(6, 5), borderwidth=1)
    style.map("TEntry",
              background=[("readonly", FIELD), ("disabled", BG)],
              bordercolor=[("focus", FOCUS)],
              lightcolor=[("focus", FOCUS)],
              darkcolor=[("focus", FOCUS)],
              selectbackground=[("!disabled", PALE_GOLD)],
              selectforeground=[("!disabled", INK)])
    return f


# ------------------------------------------------------------------ 通用控件
def field_label_width(labels, minimum=0):
    """Label column width in characters, widened for translated labels."""
    minimum = int(minimum)
    if i18n.language() == "zh":
        texts = [str(label) for label in labels]
    else:
        texts = [i18n.t(str(label)) for label in labels]
    return max([minimum] + [len(text) + 6 for text in texts])


class NumberField(ttk.Frame):
    """限定小数位的数字输入框。"""

    def __init__(self, parent, label, value, decimals, low, high,
                 step=None, width=9, unit="", on_change=None, label_width=16):
        super().__init__(parent)
        self.decimals, self.low, self.high = decimals, low, high
        self.step = step if step is not None else 10.0 ** (-decimals)
        self.on_change = on_change
        if i18n.language() != "zh":
            label_width = max(label_width, len(i18n.t(label)) + 2)
        ttk.Label(self, text=label, width=label_width, anchor="w").pack(side="left")
        self.var = tk.StringVar(value=self._fmt(value))
        self.spin = ttk.Spinbox(
            self, from_=low, to=high, increment=self.step, width=width,
            textvariable=self.var, validate="key",
            validatecommand=(self.register(self._accept), "%P"),
            command=self._normalize)
        self.spin.pack(side="left")
        if unit:
            ttk.Label(self, text=unit).pack(side="left", padx=(3, 0))
        self.spin.bind("<FocusOut>", self._normalize)
        self.spin.bind("<Return>", self._normalize)
        self.spin.bind("<KeyRelease>", self._notify)

    def _fmt(self, value):
        return f"{value:.{self.decimals}f}"

    def _accept(self, proposed):
        if proposed == "":
            return True
        if "-" in proposed and self.low >= 0:
            return False
        if proposed in (".", "-."):
            return True
        try:
            float(proposed)
        except ValueError:
            return False
        if proposed.count(".") > 1:
            return False
        if "." in proposed and len(proposed.split(".")[1]) > self.decimals:
            return False
        return True

    def set_readonly(self, readonly=True):
        """只读展示。用 disabled 阻止点击/滚轮/方向键改变数值；程序仍可写 var。"""
        self.spin.configure(state="disabled" if readonly else "normal")

    def set_bounds(self, low=None, high=None):
        """按当前电源后端能力调整输入范围，并夹住旧值。"""
        if low is not None:
            self.low = float(low)
        if high is not None:
            self.high = float(high)
        self.spin.configure(from_=self.low, to=self.high)
        try:
            value = float(self.var.get())
        except ValueError:
            value = self.low
        value = round(min(max(value, self.low), self.high), self.decimals)
        self.var.set(self._fmt(value))

    def _normalize(self, _event=None):
        try:
            value = float(self.var.get())
        except ValueError:
            value = self.low
        value = round(min(max(value, self.low), self.high), self.decimals)
        self.var.set(self._fmt(value))
        self._notify()
        return "break" if getattr(_event, "type", None) == "Return" else None

    def _notify(self, _event=None):
        if self.on_change:
            self.on_change()

    @property
    def value(self):
        try:
            value = float(self.var.get())
        except ValueError:
            value = self.low
        return round(min(max(value, self.low), self.high), self.decimals)


def strong_rule(parent, **kwargs):
    """页首、页签栏等处的强分隔线；夜间比正文暗，仍保留轻重层级。"""
    frame = tk.Frame(parent, bg=RULE, **kwargs)
    frame._theme_role = "rule"
    return frame


def page_head(parent, title, note=""):
    """页首：大标题、红色小 deck 与双细线。"""
    box = ttk.Frame(parent)
    box.pack(fill="x")
    ttk.Label(box, text=title, style="PageTitle.TLabel").pack(side="left")
    if note:
        ttk.Label(box, text=note, style="Deck.TLabel").pack(
            side="right", padx=(12, 0), pady=(11, 0))
    strong_rule(parent, height=1).pack(fill="x", pady=(5, 2))
    tk.Frame(parent, height=1, bg=GOLD).pack(fill="x")
    return box


def section(parent, text, right=None, pady=(10, 4)):
    """分节标题：小字号标签、金色小标记与单道细线。"""
    box = ttk.Frame(parent)
    box.pack(fill="x", pady=pady)
    row = ttk.Frame(box)
    row.pack(fill="x")
    tk.Frame(row, width=3, height=11, bg=GOLD).pack(
        side="left", padx=(0, 7), pady=(2, 0))
    ttk.Label(row, text=text, style="Section.TLabel").pack(side="left")
    if right is not None:
        bar = ttk.Frame(row)
        bar.pack(side="right", padx=(8, 0))
        right(bar)
    tk.Frame(row, height=1, bg=HAIR).pack(
        side="left", fill="x", expand=True, padx=(8, 0), pady=(2, 0))
    return box


def badge(parent, text="", fg=None):
    """细框小印，和旧书上的朱批印记同一种尺度。"""
    return tk.Label(parent, text=text, bg=BG, fg=fg or MUTED,
                    highlightthickness=1, highlightbackground=HAIR,
                    font=fonts(parent.winfo_toplevel())["lat_small"],
                    padx=10, pady=3)


def thin_frame(parent, color=None, double=False):
    """1px 描边的容器；默认对强分隔色再套一道金色外线。"""
    color = RULE if color is None else color
    frame = tk.Frame(parent, bg=color, padx=1, pady=1)
    if color == RULE:
        frame._theme_role = "rule"
    if double or color == RULE:
        frame.configure(highlightthickness=1, highlightbackground=GOLD,
                        highlightcolor=GOLD)
    return frame


def chart_frame(parent):
    """图表区：不做盒状边框，只用一道上边线把图作为版面插图。"""
    frame = tk.Frame(parent, bg=BG)
    strong_rule(frame, height=1).pack(fill="x")
    return frame


KELVIN_OFFSET = 273.15


def _finite(value):
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def temp_text(value, decimals=2, unit="°C"):
    """显示温度；None、非有限值一律显示破折号。"""
    number = _finite(value)
    if number is None:
        return "—"
    if unit == "K":
        number += KELVIN_OFFSET
    return f"{number:.{decimals}f} {unit}"


def dual_temp_text(value, decimals=2):
    """同一行并列显示摄氏度和开尔文，两者小数位一致。"""
    return f"{temp_text(value, decimals)} / {temp_text(value, decimals, 'K')}"


def draw_element_symbol(canvas, kind, color, size=18, x=0, y=0):
    """古典元素符号：火（正三角）、水（倒三角）、气（带横线的正三角）、
    土（带横线的倒三角）。这里使用的是历史炼金术/古典元素记号，不画自造符号。
    """
    pad = max(2.0, size * 0.16)
    left, right = x + pad, x + size - pad
    top, bottom = y + pad, y + size - pad
    middle = (left + right) / 2
    if kind == "fire":
        points = (middle, top, right, bottom, left, bottom)
        canvas.create_polygon(points, outline=color, fill="", width=1)
    elif kind in ("water", "earth"):
        points = (middle, bottom, right, top, left, top)
        canvas.create_polygon(points, outline=color, fill="", width=1)
    else:
        points = (middle, top, right, bottom, left, bottom)
        canvas.create_polygon(points, outline=color, fill="", width=1)
    if kind in ("air", "earth"):
        line_y = top + (bottom - top) * 0.62
        canvas.create_line(left + (right - left) * 0.18, line_y,
                           right - (right - left) * 0.18, line_y,
                           fill=color, width=1)


def _lanczos():
    from PIL import Image
    return getattr(Image, "Resampling", Image).LANCZOS


def _element_photo(parent, kind, color, side):
    """把古典元素记号绘制成抗锯齿 Tk 图像。"""
    from PIL import Image, ImageDraw, ImageTk
    side = max(8, int(side))
    scale = 4
    image = Image.new("RGBA", (side * scale, side * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    pad = max(2.0, side * 0.16) * scale
    left, right = pad, side * scale - pad
    top, bottom = pad, side * scale - pad
    middle = (left + right) / 2
    if kind == "fire":
        points = (middle, top, right, bottom, left, bottom)
    elif kind in ("water", "earth"):
        points = (middle, bottom, right, top, left, top)
    else:
        points = (middle, top, right, bottom, left, bottom)
    draw.polygon(points, fill=None, outline=color, width=scale)
    if kind in ("air", "earth"):
        line_y = top + (bottom - top) * 0.62
        draw.line((left + (right - left) * 0.18, line_y,
                   right - (right - left) * 0.18, line_y),
                  fill=color, width=scale)
    image = image.resize((side, side), _lanczos())
    return ImageTk.PhotoImage(image, master=parent)


def element_icon(parent, kind, color, *, bg=None, size=18):
    """古典元素记号。优先用矢量坐标做 4 倍超采样，得到抗锯齿边缘。"""
    bg = BG if bg is None else bg
    try:
        photo = _element_photo(parent, kind, color, size)
    except Exception:
        canvas = tk.Canvas(parent, width=size, height=size, bg=bg,
                           highlightthickness=0)
        draw_element_symbol(canvas, kind, color, size)
        return canvas
    label = tk.Label(parent, image=photo, bg=bg, bd=0, highlightthickness=0)
    label.image = photo
    return label


def update_element_icon(icon, kind, color, *, bg=None, size=18):
    """主题切换后重生成图像型元素记号；无 Pillow 的 Canvas 回退由重着色处理。"""
    bg = BG if bg is None else bg
    if isinstance(icon, tk.Label):
        try:
            photo = _element_photo(icon, kind, color, size)
        except Exception:
            photo = None
        if photo is not None:
            icon.configure(image=photo, bg=bg)
            icon.image = photo
            return
    try:
        icon.configure(bg=bg)
    except tk.TclError:
        pass


BOOKMARK_MARGIN = 1


def bookmark_photo(master, width, height, *, scale=4):
    """书签带的矢量轮廓 → 抗锯齿的 Tk 图像。

    Tk 8.6 的 Canvas 只做栅格化、不做抗锯齿；直接画多边形会在斜边上出现
    阶梯。这里保留同样的矢量坐标，在 4 倍画布上绘制再缩小，边缘由 Pillow
    抗锯齿合成。缺少 Pillow 时调用方回退到原来的 Canvas 多边形。
    图像左右各留 1 px 透明边，便于金色描边落完整。
    """
    try:
        from PIL import Image, ImageDraw, ImageTk
    except Exception:
        return None
    width = max(1, int(round(width)))
    height = max(12, int(round(height)))
    pad = BOOKMARK_MARGIN
    image = Image.new("RGBA",
                      ((width + pad * 2) * scale, height * scale),
                      (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    left, right = pad * scale, (width + pad) * scale
    middle = (left + right) / 2
    top, bottom = 4 * scale, (height - 6) * scale
    points = ((left, top), (right, top), (right, bottom),
              (middle, bottom - 7 * scale), (left, bottom))
    draw.polygon(points, fill=BRICK, outline=GOLD, width=scale)
    image = image.resize((width + pad * 2, height), _lanczos())
    return ImageTk.PhotoImage(image, master=master)


class PaperCanvas(tk.Canvas):
    """带极淡纸纹的 Canvas；夜间版使用平涂深色，不铺纸纹。

    图表平时用 delete("all") 重画；这里把纸纹保留为底层。纸纹很淡，
    只用于图表和页签这种大面积纸面，不参与任何数据绘制。
    """

    def __init__(self, parent, **kwargs):
        token = kwargs.pop("theme_token", None)
        background_given = "bg" in kwargs
        if token:
            kwargs.setdefault("bg", globals().get(token, CHART))
        else:
            kwargs.setdefault("bg", CHART)
        kwargs.setdefault("highlightthickness", 0)
        super().__init__(parent, **kwargs)
        if token is None:
            if not background_given:
                token = "CHART"
            else:
                initial = str(kwargs.get("bg", "")).upper()
                for name in ("BG", "FIELD", "CHART"):
                    if initial == str(globals().get(name, "")).upper():
                        token = name
                        break
        self._theme_bg_token = token
        self._paper_tile = None
        path = pathlib.Path(__file__).with_name("paper_tile.png")
        if path.is_file():
            try:
                self._paper_tile = tk.PhotoImage(master=self, file=str(path))
            except tk.TclError:
                self._paper_tile = None

    def _paint_paper(self):
        tk.Canvas.delete(self, "paper")
        if ACTIVE_THEME != "light" or self._paper_tile is None:
            return
        width = max(self.winfo_width(), self.winfo_reqwidth(), 1)
        height = max(self.winfo_height(), self.winfo_reqheight(), 1)
        tile = self._paper_tile
        for y in range(0, height, tile.height()):
            for x in range(0, width, tile.width()):
                self.create_image(x, y, anchor="nw", image=tile,
                                  tags=("paper",))
        self.tag_lower("paper")

    def apply_theme(self):
        """主题切换后恢复 canvas 底色，并移除/恢复纸纹。"""
        if self._theme_bg_token:
            self.configure(bg=color(self._theme_bg_token))
        self._paint_paper()

    def delete(self, *args):
        if args == ("all",):
            tk.Canvas.delete(self, "all")
            self._paint_paper()
        else:
            tk.Canvas.delete(self, *args)


# ------------------------------------------------------------------ 运行时换肤
_GENERIC_TOKENS = (
    "BG", "PANEL", "FIELD", "INK", "GOLD", "BRICK", "HAIR", "MUTED",
    "PALE_BRICK", "PALE_GOLD", "PLACEHOLDER", "SILVER", "SURFACE_ALT",
    "INK_SECONDARY", "LINE_STRONG", "GOLD_STRONG", "BRICK_STRONG",
    "DISABLED_INK", "DISABLED_BORDER", "PRIMARY_DISABLED_INK",
)
_COLOR_OPTIONS = (
    "background", "foreground", "activebackground", "activeforeground",
    "disabledforeground", "highlightbackground", "highlightcolor",
    "insertbackground", "insertcolor", "selectbackground", "selectforeground",
    "inactiveselectbackground", "troughcolor", "fieldbackground",
)
_CANVAS_COLOR_OPTIONS = (
    "fill", "outline", "activefill", "disabledfill", "selectfill",
    "selectbackground", "selectforeground",
)
_TREE_TAGS = ("warn", "bad", "ok", "good")


def _generic_color_map(previous_mode):
    """旧色 → 新色；CHART/RULE 由有角色的控件单独处理，避免与 FIELD/INK 冲突。"""
    old = PALETTES.get(normalize_theme(previous_mode, DEFAULT_THEME), LIGHT)
    current = PALETTES[ACTIVE_THEME]
    mapping = {}
    for name in _GENERIC_TOKENS:
        if name in old and name in current:
            mapping.setdefault(old[name].lower(), current[name])
    return mapping


def _mapped(mapping, value):
    if not isinstance(value, str):
        return None
    return mapping.get(value.strip().lower())


def _recolor_tk_widget(widget, mapping):
    for option in _COLOR_OPTIONS:
        try:
            current = widget.cget(option)
        except tk.TclError:
            continue
        new = _mapped(mapping, current)
        if new is not None:
            try:
                widget.configure(**{option: new})
            except tk.TclError:
                pass
    if getattr(widget, "_theme_role", None) == "rule":
        try:
            widget.configure(bg=RULE)
        except tk.TclError:
            pass
    if isinstance(widget, tk.Text):
        for tag in widget.tag_names():
            for option in ("foreground", "background",
                           "selectforeground", "selectbackground"):
                try:
                    current = widget.tag_cget(tag, option)
                except tk.TclError:
                    continue
                new = _mapped(mapping, current)
                if new is not None:
                    try:
                        widget.tag_configure(tag, **{option: new})
                    except tk.TclError:
                        pass


def _recolor_canvas(canvas, mapping):
    for item in canvas.find_all():
        for option in _CANVAS_COLOR_OPTIONS:
            try:
                current = canvas.itemcget(item, option)
            except tk.TclError:
                continue
            new = _mapped(mapping, current)
            if new is not None:
                try:
                    canvas.itemconfigure(item, **{option: new})
                except tk.TclError:
                    pass


def _recolor_tree_tags(widget, mapping):
    for tag in _TREE_TAGS:
        try:
            info = widget.tag_configure(tag)
        except tk.TclError:
            continue
        if not isinstance(info, dict):
            continue
        for option in ("foreground", "background"):
            new = _mapped(mapping, info.get(option))
            if new is not None:
                try:
                    widget.tag_configure(tag, **{option: new})
                except tk.TclError:
                    pass


def recolor_widget_tree(root, previous_mode):
    """主题切换后就地重着色，保留控件、滚动位置和当前页面的全部状态。"""
    mapping = _generic_color_map(previous_mode)
    pending = [root]
    while pending:
        widget = pending.pop()
        try:
            pending.extend(widget.winfo_children())
        except tk.TclError:
            pass
        if isinstance(widget, ttk.Widget):
            if isinstance(widget, ttk.Treeview):
                _recolor_tree_tags(widget, mapping)
        else:
            _recolor_tk_widget(widget, mapping)
            if isinstance(widget, tk.Canvas):
                _recolor_canvas(widget, mapping)
        if isinstance(widget, PaperCanvas):
            widget.apply_theme()


def apply_window_chrome(root):
    """Windows 11/10 上把标题栏一并切到夜间；失败时静默保留系统外观。"""
    import sys
    if sys.platform != "win32":
        return
    try:
        import ctypes
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        if not hwnd:
            hwnd = root.winfo_id()
        value = ctypes.c_int(1 if ACTIVE_THEME == "dark" else 0)
        for attribute in (20, 19):
            result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value))
            if result == 0:
                break
    except Exception:
        pass

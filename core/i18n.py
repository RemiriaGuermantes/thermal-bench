"""Runtime language selection and display-text translation.

The source strings stay Chinese so that saved measurement metadata keeps a
stable schema.  UI widgets, messages and reports pass their display text
through :func:`t`; English, German and Traditional Chinese vocabulary lives in
``core/i18n_en.json``, ``core/i18n_de.json`` and
``core/i18n_zh-Hant.json``.

The language preference is read once when the application starts.  Switching
language saves the preference and restarts the GUI, so every widget and every
module-level display constant is rebuilt in the new language.
"""
from __future__ import annotations

import json
import os
import pathlib
import re

from core.runtime import app_root, resource_root

DEFAULT_LANGUAGE = "zh"
LANGUAGES = {"zh": "简体中文", "zh-Hant": "繁體中文",
             "en": "English", "de": "Deutsch"}
_ASCII_LANGUAGES = {"en", "de"}
_LANGUAGE = DEFAULT_LANGUAGE
_CATALOGS = {}
_FRAGMENT_PATTERNS = {}
_PATTERN_RULES = {}


# Extra entries that were added after the source-string extraction.  Kept in
# code so that a catalog refresh cannot silently drop them.
EXTRA = {
    "en": {
        "语言": "Language",
        "切换语言": "Change language",
        "保存文件": "Save file",
        "打开文件": "Open file",
        "选择文件夹": "Select folder",
        "文本": "Text",
        "无法切换语言": "Cannot change language",
        "界面将重启以应用语言。": "The interface will restart to apply the language.",
        "请先停止采集并断开电源，再切换语言。":
            "Stop acquisition and disconnect the power source before switching language.",
        # Shorter equivalents where English otherwise overflows compact
        # fixed-width instrument controls.
        "测热导台": "Thermal Bench",
        "测热导台 · 热测量、计算与电源控制":
            "Thermal Bench · Measurement, calculation & power",
        "热测量、计算与电源控制": "Measurement, calculation & power",
        "测热导台 · 实验数据输出": "Thermal Bench · Experiment data output",
        "电源未连接": "Power not connected",
        "电源已连接": "Power connected",
        "电源已连接，未输出": "Connected, idle",
        "电源持续输出中": "Power output on",
        "电源周期开关中": "Power switching",
        "电源短测中": "Power test",
        "关闭": "Off",
        "周期不足": "Need 2+ periods",
        "尚未配置测温设备": "No device configured",
        "未配置测温设备": "Not configured",
        "通道角色未配置": "Roles not configured",
        "模拟数据（SIM，非实测）": "Simulated (SIM)",
        "模拟源（固定加热端 / 冷端 / 环境）": "Simulated source",
        "加热端 / 冷端 / 环境为模拟源固定通道；自定义未指定":
            "Simulated roles; custom unassigned",
        "尚未指定任何通道角色，请先到「设备」页编辑角色。":
            "Roles not configured.",
        "合规电压": "Compliance V",
        "泵热系数": "Heat coeff.",
        "目标温幅": "Target amp.",
        "开启持续输出": "Start continuous",
        "启动周期开关": "Start relay",
        "立即关断": "Stop",
        "采用建议": "Apply",
        "加热周期 T（电源）": "Heating period",
        "  dL 间距不确定度": "dL uncertainty",
        "dL 间距不确定度": "dL uncertainty",
        "L 传感器间距": "L spacing",
        "采集周期数": "Acquire cycles",
        "采样间隔": "Sample interval",
        "丢弃周期数": "Discard cycles",
        "比热 cp": "Specific heat",
        "使用模拟数据（仅调试，非实测）": "Use simulated data (debug)",
        "停止（丢弃本点）": "Stop (discard point)",
        "串口": "Port",
        "测温配置": "Profile",
        "设备通道": "Channels",
        "幅值比": "A ratio",
        "α幅值": "α amp.",
        "互校": "Check",
        "温幅": "T amp.",
        "加热端温幅": "Hot amp.",
        "会话": "Session",
        "模式": "Mode",
        "对象": "Object",
        "来源": "Source",
        "创建时间": "Created",
        "原始数据": "Raw",
        "结果": "Result",
        "最新偏差": "Latest bias",
        "等待采集": "Waiting for acquisition",
        "按铜块质量 / 比热计算 C_ref…": "C_ref from copper block",
        "按设备页角色取数；数据不储存；本页不启停电源。":
            "Device-page roles; not stored; no power switching here.",
        "选择上方会话查看数据输出。": "Select a session above.",
        "处理并保存比对": "Save comparison",
        "PT1000 四通道模块": "PT1000 4-channel",
        "自定义 Modbus 测温设备": "Custom Modbus device",
        "拟合时使用环境温度做漂移校正": "Use ambient drift correction",
        "整体": "Overall",
        "关于": "About",
        "关于测热导台": "About Thermal Bench",
        "版本": "Version",
        "版权所有 © 2026 RemiriaGuermantes":
            "Copyright © 2026 RemiriaGuermantes",
        "本程序是自由软件，按 GNU GPL v3.0 only 许可；不提供任何担保。":
            "This program is free software under GNU GPL v3.0 only and comes "
            "with no warranty.",
        "技术文档按 CC BY-SA 4.0 许可。":
            "Technical documentation is licensed CC BY-SA 4.0.",
        "第三方组件和字体按其各自许可；许可见 LICENSE、LICENSING.md、"
        "LICENSE-CC-BY-SA-4.0、THIRD_PARTY_NOTICES.md 和 fonts/。":
            "Third-party components and fonts keep their own licenses; see "
            "LICENSE, LICENSING.md, LICENSE-CC-BY-SA-4.0, "
            "THIRD_PARTY_NOTICES.md and fonts/.",
        "源码与问题报告：": "Source and issue reports: ",
        "联系：": "Contact: ",
        "打开许可与通知": "Open licenses and notices",
        "项目主页": "Project page",
        "关闭窗口": "Close window",
    },
    "de": {
        "语言": "Sprache",
        "切换语言": "Sprache wechseln",
        "保存文件": "Datei speichern",
        "打开文件": "Datei öffnen",
        "选择文件夹": "Ordner wählen",
        "文本": "Text",
        "无法切换语言": "Sprache kann nicht gewechselt werden",
        "界面将重启以应用语言。":
            "Die Oberfläche wird neu gestartet, um die Sprache anzuwenden.",
        "请先停止采集并断开电源，再切换语言。":
            "Bitte zuerst die Messung stoppen und die Stromquelle trennen, "
            "bevor die Sprache gewechselt wird.",
        "测热导台": "Thermische Messbank",
        "测热导台 · 热测量、计算与电源控制":
            "Thermische Messbank · Messung, Berechnung & Leistung",
        "热测量、计算与电源控制": "Messung, Berechnung & Leistung",
        "测热导台 · 实验数据输出":
            "Thermische Messbank · Experimentausgabe",
        "电源未连接": "Getrennt",
        "电源已连接": "Verbunden",
        "电源已连接，未输出": "Verbunden, aus",
        "电源持续输出中": "Ausgang aktiv",
        "电源周期开关中": "Relais schaltet",
        "电源短测中": "Kurztest",
        "关闭": "Aus",
        "周期不足": "Mind. 2 Perioden",
        "尚未配置测温设备": "Kein Gerät konfiguriert",
        "未配置测温设备": "Nicht konfiguriert",
        "通道角色未配置": "Rollen nicht konfiguriert",
        "模拟数据（SIM，非实测）": "Simuliert (SIM)",
        "模拟源（固定加热端 / 冷端 / 环境）": "Simulierte Quelle",
        "加热端 / 冷端 / 环境为模拟源固定通道；自定义未指定":
            "Simulierte Rollen; eigenes unbesetzt",
        "尚未指定任何通道角色，请先到「设备」页编辑角色。":
            "Rollen nicht konfiguriert.",
        "合规电压": "Compliance-Spannung",
        "泵热系数": "Heizkoeff.",
        "目标温幅": "Zielamp.",
        "开启持续输出": "Dauerbetrieb",
        "启动周期开关": "Relaisstart",
        "立即关断": "Stopp",
        "采用建议": "Übernehmen",
        "加热周期 T（电源）": "Heizperiode",
        "  dL 间距不确定度": "dL-Unsicherheit",
        "dL 间距不确定度": "dL-Unsicherheit",
        "L 传感器间距": "L-Abstand",
        "采集周期数": "Messzyklen",
        "采样间隔": "Messintervall",
        "丢弃周期数": "Verworfene",
        "比热 cp": "Spez. Wärme",
        "使用模拟数据（仅调试，非实测）": "Simulierte Daten (Debug)",
        "停止（丢弃本点）": "Stopp (verwerfen)",
        "串口": "Port",
        "测温配置": "Profil",
        "设备通道": "Kanäle",
        "α幅值": "α-Ampl.",
        "互校": "Abgleich",
        "温幅": "T-Ampl.",
        "加热端温幅": "Heiz-Ampl.",
        "会话": "Sitzung",
        "模式": "Modus",
        "对象": "Objekt",
        "来源": "Quelle",
        "创建时间": "Erstellt",
        "原始数据": "Roh",
        "结果": "Ergebnis",
        "最新偏差": "Letzte Abw.",
        "等待采集": "Warte auf Messung",
        "按铜块质量 / 比热计算 C_ref…": "C_ref aus Kupferblock",
        "按设备页角色取数；数据不储存；本页不启停电源。":
            "Rollen der Geräteseite; nicht gespeichert; keine Stromsteuerung.",
        "自定义": "Eigen",
        "新建实验记录": "Neuer Datensatz",
        "滞后": "Verzug",
        "幅值比": "A-Verh.",
        "；不参与拟合。": "; nicht gefittet.",
        "未使用": "Unbenutzt",
        "已知α": "Bekannt α",
        "处理并保存比对": "Vergleich speichern",
        "选择上方会话查看数据输出。": "Sitzung oben auswählen.",
        "PT1000 四通道模块": "PT1000 4-Kanal",
        "自定义 Modbus 测温设备": "Eigenes Modbus-Gerät",
        "拟合时使用环境温度做漂移校正": "Umgebungsdrift korrigieren",
        "新建配置": "Neu",
        "编辑配置": "Bearbeiten",
        "重新载入配置": "Neu laden",
        "配置目录": "Ordner",
        "重新检测": "Scannen",
        "删除记录": "Löschen",
        "整体": "Gesamt",
        "改参数重算…": "Mit Parametern…",
        "打开目录": "Ordner",
        "导出报告": "Export",
        "关于": "Über",
        "关于测热导台": "Über die Thermische Messbank",
        "版本": "Version",
        "版权所有 © 2026 RemiriaGuermantes":
            "Copyright © 2026 RemiriaGuermantes",
        "本程序是自由软件，按 GNU GPL v3.0 only 许可；不提供任何担保。":
            "Dieses Programm ist freie Software unter GNU GPL v3.0 only und "
            "wird ohne jede Gewährleistung bereitgestellt.",
        "技术文档按 CC BY-SA 4.0 许可。":
            "Die technische Dokumentation steht unter CC BY-SA 4.0.",
        "第三方组件和字体按其各自许可；许可见 LICENSE、LICENSING.md、"
        "LICENSE-CC-BY-SA-4.0、THIRD_PARTY_NOTICES.md 和 fonts/。":
            "Drittanbieterkomponenten und Schriftarten unterliegen ihren "
            "eigenen Lizenzen; siehe LICENSE, LICENSING.md, "
            "LICENSE-CC-BY-SA-4.0, THIRD_PARTY_NOTICES.md und fonts/.",
        "源码与问题报告：": "Quelltext und Problemberichte: ",
        "联系：": "Kontakt: ",
        "打开许可与通知": "Lizenzen und Hinweise öffnen",
        "项目主页": "Projektseite",
        "关闭窗口": "Fenster schließen",
    },
    "zh-Hant": {
        "整体": "整體",
        "关于": "關於",
        "关于测热导台": "關於測熱導台",
        "版本": "版本",
        "版权所有 © 2026 RemiriaGuermantes":
            "版權所有 © 2026 RemiriaGuermantes",
        "本程序是自由软件，按 GNU GPL v3.0 only 许可；不提供任何担保。":
            "本程式是自由軟體，按 GNU GPL v3.0 only 授權；不提供任何擔保。",
        "技术文档按 CC BY-SA 4.0 许可。":
            "技術文件按 CC BY-SA 4.0 授權。",
        "第三方组件和字体按其各自许可；许可见 LICENSE、LICENSING.md、"
        "LICENSE-CC-BY-SA-4.0、THIRD_PARTY_NOTICES.md 和 fonts/。":
            "第三方元件與字型依其各自授權；授權見 LICENSE、LICENSING.md、"
            "LICENSE-CC-BY-SA-4.0、THIRD_PARTY_NOTICES.md 與 fonts/。",
        "源码与问题报告：": "原始碼與問題回報：",
        "联系：": "聯絡：",
        "打开许可与通知": "開啟授權與說明",
        "项目主页": "專案頁面",
        "关闭窗口": "關閉視窗",
    },
}


# Explicit templates cover composed status lines where preserving the exact
# sentence is more natural than replacing fragments independently.
_PATTERN_SOURCE = {
    "en": [
        (r"^第 (\d+) 页 / 共 (\d+) 页$", r"Page \1 / \2"),
        (r"上次检测：在线 (\d+) 台（扫描 (\d+) 个串口）",
         r"Last scan: \1 device(s) online (\2 serial ports scanned)"),
        (r"在线 (\d+) / 配置 (\d+) 台", r"Online \1 / configured \2"),
        (r"设备均离线（配置 (\d+) 台）", r"All devices offline (configured: \1)"),
        (r"(\d+) 台测温设备在线", r"\1 temperature device(s) online"),
        (r"已载入测温配置：(.*)", r"Temperature profile loaded: \1"),
        (r"已添加并验证 (.*)", r"Added and verified \1"),
        (r"已添加 (.*)，但当前未收到设备响应",
         r"Added \1, but no device response"),
        (r"已更新 (.*) 的通道角色", r"Channel roles updated for \1"),
        (r"已移除 (.*)", r"Removed \1"),
        (r"实测设备 (\d+) 台", r"Measured: \1 device(s)"),
        (r"本点约 ([\d.]+) 分；至少准备 2 个不同周期。",
         r"About \1 min; need 2+ periods."),
        (r"建议周期：(.*) s（至少测 2 个）",
         r"Periods: \1 s (need 2+)"),
        (r"建议电流：(-?[\d.]+) A（限幅）",
         r"Suggested current: \1 A (limited)"),
        (r"建议电流：(-?[\d.]+) A", r"Suggested current: \1 A"),
    ],
    "de": [
        (r"^第 (\d+) 页 / 共 (\d+) 页$", r"Seite \1 / \2"),
        (r"上次检测：在线 (\d+) 台（扫描 (\d+) 个串口）",
         r"Letzter Scan: \1 Gerät(e) online (\2 serielle Schnittstellen)"),
        (r"在线 (\d+) / 配置 (\d+) 台", r"Online \1 / konfiguriert \2"),
        (r"设备均离线（配置 (\d+) 台）",
         r"Alle Geräte offline (konfiguriert: \1)"),
        (r"(\d+) 台测温设备在线", r"\1 Temperaturgerät(e) online"),
        (r"已载入测温配置：(.*)", r"Temperaturprofil geladen: \1"),
        (r"已添加并验证 (.*)", r"\1 hinzugefügt und verifiziert"),
        (r"已添加 (.*)，但当前未收到设备响应",
         r"\1 hinzugefügt, aber keine Geräteantwort"),
        (r"已更新 (.*) 的通道角色", r"Kanalrollen für \1 aktualisiert"),
        (r"已移除 (.*)", r"\1 entfernt"),
        (r"实测设备 (\d+) 台", r"Gemessen: \1 Gerät(e)"),
        (r"本点约 ([\d.]+) 分；至少准备 2 个不同周期。",
         r"Etwa \1 Min.; mind. 2 Perioden."),
        (r"建议周期：(.*) s（至少测 2 个）",
         r"Perioden: \1 s (mind. 2)"),
        (r"建议电流：(-?[\d.]+) A（限幅）",
         r"Empfohlener Strom: \1 A (begrenzt)"),
        (r"建议电流：(-?[\d.]+) A", r"Empfohlener Strom: \1 A"),
    ],
}


def normalize_language(value):
    text = str(value or "").strip()
    lowered = text.lower()
    for code, label in LANGUAGES.items():
        if lowered in (code.lower(), label.lower()):
            return code
    if lowered in ("zh-cn", "zh_cn", "cn", "chinese", "中文",
                   "简体中文", "simplified"):
        return "zh"
    if lowered in ("zh-hant", "zh_hant", "zh-tw", "zh_tw", "zh-hk",
                   "zh_hk", "tw", "hk", "traditional", "繁體中文",
                   "繁体中文", "繁體", "繁体"):
        return "zh-Hant"
    if lowered in ("eng", "english"):
        return "en"
    if lowered in ("ger", "deutsch", "german"):
        return "de"
    return DEFAULT_LANGUAGE


def preference_path():
    return app_root() / "ui_language.json"


def load_language_preference(path=None):
    override = os.environ.get("DSH_THERMAL_LANG")
    if override:
        return normalize_language(override)
    path = pathlib.Path(path) if path is not None else preference_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DEFAULT_LANGUAGE
    value = data.get("language") if isinstance(data, dict) else data
    return normalize_language(value)


def save_language_preference(language=None, path=None):
    language = normalize_language(language or _LANGUAGE)
    path = pathlib.Path(path) if path is not None else preference_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(
            json.dumps({"language": language}, ensure_ascii=False, indent=2)
            + "\n", encoding="utf-8")
        temp.replace(path)
    except OSError:
        pass
    return language


def language():
    return _LANGUAGE


def language_label(value=None):
    return LANGUAGES.get(normalize_language(value or _LANGUAGE),
                         LANGUAGES[DEFAULT_LANGUAGE])


def _catalog_path(code):
    return resource_root() / "core" / f"i18n_{code}.json"


_PATH_RE = re.compile(
    r"(?i)(?<![\w])(?:[A-Za-z]:\\|\\\\)[^\r\n，。；：！？]+")
_FORMAT_TOKEN_RE = re.compile(
    r"%(?:%|[-+ #0]*\d*(?:\.\d+)?[diouxXeEfFgGcrs])")
_FULLWIDTH_PUNCT = str.maketrans({
    "；": "; ", "，": ", ", "：": ": ", "。": ". ", "！": "! ",
    "？": "? ", "、": ", ", "（": " (", "）": ")",
    "“": '"', "”": '"', "‘": "'", "’": "'",
})
_FORMAT_RULES = {}
_TRIMMED_CATALOGS = {}
_FLAG_VALUES = {
    "en": {"开": "on", "关": "off"},
    "de": {"开": "ein", "关": "aus"},
    "zh-Hant": {"开": "開", "关": "關"},
}


def _has_cjk(text):
    return any("\u4e00" <= char <= "\u9fff" for char in text)


def _normalize_punctuation(text):
    if not isinstance(text, str) or not text:
        return text
    text = text.translate(_FULLWIDTH_PUNCT)
    text = re.sub(r" +([,.;:!?])", r"\1", text)
    text = re.sub(r"\. +$", ".", text)
    return text


def _translate_flag_value(text):
    flags = _FLAG_VALUES.get(_LANGUAGE)
    if not flags:
        return text
    for flag, translated in flags.items():
        pattern = re.compile(r"([：:])\s*" + re.escape(flag) + r"$")
        text = pattern.sub(
            lambda match: f"{': ' if match.group(1) in ':：' else match.group(1)}"
                           f"{translated}", text)
    return text


def _protect_paths(text):
    """Keep Windows/UNC path text verbatim while translating the rest."""
    paths = []

    def mask(match):
        paths.append(match.group(0))
        return f"\ue000{len(paths) - 1}\ue001"

    return _PATH_RE.sub(mask, text), paths


def _restore_paths(text, paths):
    for index, path in enumerate(paths):
        text = text.replace(f"\ue000{index}\ue001", path)
    return text


def _load_catalog(code):
    if code in _CATALOGS:
        return _CATALOGS[code]
    catalog = {}
    try:
        catalog = json.loads(
            _catalog_path(code).read_text(encoding="utf-8"))
        if not isinstance(catalog, dict):
            catalog = {}
    except (OSError, ValueError):
        catalog = {}
    catalog = {str(key): str(value) for key, value in catalog.items()}
    catalog.update(EXTRA.get(code, {}))
    if code in _ASCII_LANGUAGES:
        catalog = {key: _normalize_punctuation(value)
                   for key, value in catalog.items()}
    _CATALOGS[code] = catalog
    # Longest fragments first so a shorter inner term cannot hide a phrase.
    fragments = sorted(
        (key for key in catalog
         if len(key) >= 2 and _has_cjk(key) and key.strip()),
        key=len, reverse=True)
    if fragments:
        _FRAGMENT_PATTERNS[code] = re.compile(
            "|".join(re.escape(key) for key in fragments))
    else:
        _FRAGMENT_PATTERNS[code] = None
    rules = []
    for expression, replacement in _PATTERN_SOURCE.get(code, []):
        try:
            rules.append((re.compile(expression), replacement))
        except re.error:
            continue
    _PATTERN_RULES[code] = rules
    _FORMAT_RULES[code] = _build_format_rules(catalog)
    trimmed = {}
    for key, value in catalog.items():
        stripped = key.strip()
        if stripped and stripped != key:
            trimmed.setdefault(stripped, value)
    _TRIMMED_CATALOGS[code] = trimmed
    return catalog


def _build_format_rules(catalog):
    """Build full-line matchers for printf-style report templates.

    Report generators emit Chinese ``%s``/``%.2f`` templates with values already
    substituted.  These rules match the rendered line and substitute the
    translated template while preserving the captured values.
    """
    rules = []
    for source, translated in catalog.items():
        if not _has_cjk(source) or "%" not in source:
            continue
        source = source.strip()
        tokens = list(_FORMAT_TOKEN_RE.finditer(source))
        conversions = [item for item in tokens if item.group(0) != "%%"]
        if not conversions:
            continue
        source_parts = []
        last = 0
        group = 0
        for token in tokens:
            source_parts.append(
                _escape_with_whitespace(source[last:token.start()]))
            if token.group(0) == "%%":
                source_parts.append("%")
            else:
                group += 1
                source_parts.append("(.*?)")
            last = token.end()
        source_parts.append(_escape_with_whitespace(source[last:]))
        try:
            expression = re.compile(
                r"^\s*" + "".join(source_parts) + r"\s*$", re.DOTALL)
        except re.error:
            continue
        translated_tokens = list(_FORMAT_TOKEN_RE.finditer(translated))
        translated_conversions = [item for item in translated_tokens
                                  if item.group(0) != "%%"]
        if len(translated_conversions) != group:
            continue
        output_parts = []
        last = 0
        group = 0
        for token in translated_tokens:
            output_parts.append(translated[last:token.start()])
            if token.group(0) == "%%":
                output_parts.append("%")
            else:
                group += 1
                output_parts.append(group)
            last = token.end()
        output_parts.append(translated[last:])
        rules.append((len(source), expression, output_parts))
    rules.sort(key=lambda item: item[0], reverse=True)
    return [(expression, parts) for _, expression, parts in rules]


def _render_format(parts, match):
    return "".join(str(match.group(part)) if isinstance(part, int) else part
                   for part in parts)


def _escape_with_whitespace(text):
    chunks = re.split(r"(\s+)", text)
    escaped = "".join(r"\s+" if chunk.isspace() else re.escape(chunk)
                      for chunk in chunks if chunk)
    # Older reports occasionally differ in spaces or use ASCII punctuation
    # around translated prose.  Keep the templated match tolerant of that.
    for punctuation, pattern in (
            ("（", r"\s*[（(]\s*"), ("）", r"\s*[）)]\s*"),
            ("，", r"\s*[，,]\s*"), ("：", r"\s*[：:]\s*"),
            ("；", r"\s*[；;]\s*"), ("。", r"\s*[。.]\s*"),
            ("、", r"\s*[、,]\s*"), ("！", r"\s*[！!]\s*"),
            ("？", r"\s*[？?]\s*")):
        escaped = escaped.replace(re.escape(punctuation), pattern)
    return escaped


def initialize():
    """Load the selected catalog; safe to call repeatedly."""
    _load_catalog(_LANGUAGE)


def set_language(value, *, save=True):
    global _LANGUAGE
    _LANGUAGE = normalize_language(value)
    initialize()
    if save:
        save_language_preference(_LANGUAGE)
    return _LANGUAGE


def t(text, *, fragments=True, patterns=True):
    """Translate one display string into the current language."""
    if not isinstance(text, str) or not text or _LANGUAGE == DEFAULT_LANGUAGE:
        return text
    catalog = _load_catalog(_LANGUAGE)
    exact = catalog.get(text)
    if exact is not None:
        return exact
    stripped = text.strip()
    alternative = None
    if stripped != text:
        alternative = catalog.get(stripped)
    if alternative is None:
        alternative = _TRIMMED_CATALOGS.get(_LANGUAGE, {}).get(stripped)
    if alternative is not None:
        return alternative
    masked, paths = _protect_paths(text)
    if patterns:
        for expression, replacement in _PATTERN_RULES.get(_LANGUAGE, []):
            if expression.search(masked):
                result = expression.sub(replacement, masked)
                if _LANGUAGE in _ASCII_LANGUAGES:
                    result = _normalize_punctuation(result)
                return _restore_paths(result, paths)
    if patterns:
        for expression, parts in _FORMAT_RULES.get(_LANGUAGE, []):
            match = expression.fullmatch(masked)
            if match is not None:
                result = _render_format(parts, match)
                if _LANGUAGE in _ASCII_LANGUAGES:
                    result = _normalize_punctuation(result)
                return _restore_paths(result, paths)
    if fragments:
        expression = _FRAGMENT_PATTERNS.get(_LANGUAGE)
        if expression is not None:
            masked = expression.sub(
                lambda match: catalog.get(match.group(0), match.group(0)),
                masked)
    masked = _translate_flag_value(masked)
    if _LANGUAGE in _ASCII_LANGUAGES:
        masked = _normalize_punctuation(masked)
    return _restore_paths(masked, paths)


def tr(text):
    """Alias used by UI code."""
    return t(text)


def catalog_entries(code):
    return dict(_load_catalog(normalize_language(code)))


_initialize_language = load_language_preference()
_LANGUAGE = _initialize_language
initialize()

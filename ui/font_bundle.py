"""随软件打包的字体，并在启动时对当前进程注册。

Windows 上不把字体永久安装到系统字体目录，只用 GDI 的
AddFontResourceExW（FR_PRIVATE）注册本次进程，Tk 即可直接按字族名使用。
Linux 上字体通过 Tk/Xft 使用的 fontconfig 加载：在创建 Tk 之前生成一个
私有的 fontconfig 配置，把 fonts/ 目录和系统字体目录一起纳入，再把
FONTCONFIG_FILE 指向它。两种平台都不需要用户预先安装字体。

字体文件与 SIL Open Font License 1.1 许可证一起分发。
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile
from xml.sax.saxutils import escape

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _font_dir():
    """普通运行取工程根目录；打包运行时优先看 PyInstaller 的临时解包目录。"""
    if getattr(sys, "frozen", False):
        base = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(sys.executable).parent))
        for candidate in (base / "fonts", pathlib.Path(sys.executable).parent / "fonts"):
            if candidate.is_dir():
                return candidate
    return ROOT / "fonts"


FONT_DIR = _font_dir()
BUNDLED_FONTS = (
    "SourceHanSerifCN-VF.otf",
    "Cardo-Regular.ttf",
    "Cardo-Bold.ttf",
    "Cardo-Italic.ttf",
)

_REGISTERED = None


def _linux_fontconfig_dirs():
    """Yield writable candidate directories for the private fontconfig files."""
    xdg = os.environ.get("XDG_CACHE_HOME")
    home_cache = pathlib.Path(xdg).expanduser() if xdg else \
        pathlib.Path.home() / ".cache"
    yield home_cache / "thermal-bench" / "fontconfig"
    uid = getattr(os, "getuid", lambda: "user")()
    yield pathlib.Path(tempfile.gettempdir()) / f"thermal-bench-fontconfig-{uid}"


def linux_fontconfig_text(font_dir, cache_dir=None, system_config=None):
    """Return a private fontconfig XML document that includes the bundled fonts.

    The document also pins Source Han Serif CN VF's regular pattern to the
    ``demibold`` variable-font instance. This mirrors the Windows build, where
    the bundled font is exposed as its SemiBold named instance, and avoids Tk's
    font weight API (which only exposes normal/bold) selecting the ExtraLight
    default. Only the application process sees this config via FONTCONFIG_FILE.
    """
    font_dir = pathlib.Path(font_dir).resolve()
    lines = [
        '<?xml version="1.0"?>',
        '<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">',
        "<fontconfig>",
    ]
    system_config = (pathlib.Path(system_config)
                     if system_config is not None else
                     pathlib.Path("/etc/fonts/fonts.conf"))
    if system_config.is_file():
        lines.append(f'  <include ignore_missing="yes">'
                     f"{escape(str(system_config))}</include>")
    else:
        for directory in ("/usr/share/fonts", "/usr/local/share/fonts",
                          "~/.local/share/fonts", "~/.fonts"):
            lines.append(f"  <dir>{escape(directory)}</dir>")
    lines.append(f"  <dir>{escape(str(font_dir))}</dir>")
    lines.append("  <match target=\"pattern\">")
    lines.append("    <test name=\"family\" compare=\"eq\">"
                 "<string>Source Han Serif CN VF</string></test>")
    lines.append("    <test name=\"weight\" compare=\"eq\">"
                 "<const>regular</const></test>")
    lines.append("    <edit name=\"weight\" mode=\"assign\">"
                 "<const>demibold</const></edit>")
    lines.append("  </match>")
    if cache_dir is not None:
        lines.append(f"  <cachedir>{escape(str(pathlib.Path(cache_dir)))}</cachedir>")
    lines.append("</fontconfig>")
    return "\n".join(lines) + "\n"


def _prepare_linux_fontconfig():
    """Create/point to a private fontconfig config before Tk is initialized.

    Returns the config path, or None when it cannot be created or the caller
    already supplied FONTCONFIG_FILE. Callers must not modify a user-supplied
    FONTCONFIG_FILE.
    """
    if not sys.platform.startswith("linux") or not FONT_DIR.is_dir():
        return None
    existing = os.environ.get("FONTCONFIG_FILE")
    if existing:
        return pathlib.Path(existing) if pathlib.Path(existing).is_file() else None
    for directory in _linux_fontconfig_dirs():
        cache_dir = directory / "cache"
        config_path = directory / "fonts.conf"
        try:
            directory.mkdir(parents=True, exist_ok=True)
            cache_dir.mkdir(parents=True, exist_ok=True)
            config_path.write_text(
                linux_fontconfig_text(FONT_DIR, cache_dir=cache_dir),
                encoding="utf-8")
        except OSError:
            continue
        os.environ["FONTCONFIG_FILE"] = str(config_path)
        return config_path
    return None


def ensure_bundled_fonts():
    """Register fonts/ for this process; return the bundled file paths used."""
    global _REGISTERED
    if _REGISTERED is not None:
        return list(_REGISTERED)
    available = [str(FONT_DIR / name) for name in BUNDLED_FONTS
                 if (FONT_DIR / name).is_file()]
    if os.name != "nt":
        if sys.platform.startswith("linux"):
            _prepare_linux_fontconfig()
            _REGISTERED = available
        else:
            _REGISTERED = []
        return list(_REGISTERED)
    try:
        import ctypes
        gdi = ctypes.WinDLL("gdi32", use_last_error=True)
        add_private = gdi.AddFontResourceExW
        add_private.argtypes = [ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
        add_private.restype = ctypes.c_int
        try:
            add_session = gdi.AddFontResourceW
            add_session.argtypes = [ctypes.c_wchar_p]
            add_session.restype = ctypes.c_int
        except AttributeError:
            add_session = None
    except (OSError, AttributeError):
        _REGISTERED = []
        return []

    registered = []
    for path in available:
        try:
            count = add_private(path, 0x10, None)  # FR_PRIVATE
            if count == 0 and add_session is not None:
                count = add_session(path)
        except OSError:
            count = 0
        if count:
            registered.append(path)
    _REGISTERED = registered
    return list(registered)

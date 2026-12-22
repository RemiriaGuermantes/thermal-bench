"""运行目录：源码运行与 PyInstaller 打包共用的路径约定。

- 可写数据（experiments/、simulations/、sample_presets.json、
  calibration_chain.json）放在程序目录；
- 只读资源（fonts/、ui/paper_tile.png、app.ico 等）在打包时进入
  PyInstaller 的 _MEIPASS。
- 打开目录/文件按平台调用资源管理器、macOS Finder 或 xdg-open。
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys


def app_root():
    """可写数据目录：打包后是 exe 所在目录，源码运行是项目根目录。"""
    if getattr(sys, "frozen", False):
        return pathlib.Path(sys.executable).resolve().parent
    return pathlib.Path(__file__).resolve().parent.parent


def resource_root():
    """只读资源目录：打包后是 PyInstaller 解包目录。"""
    if getattr(sys, "frozen", False):
        return pathlib.Path(getattr(sys, "_MEIPASS",
                                    pathlib.Path(sys.executable).resolve().parent))
    return pathlib.Path(__file__).resolve().parent.parent


def open_path(path):
    """Open a folder/file with the platform's default application."""
    target = os.fspath(path)
    if sys.platform == "win32":
        os.startfile(target)  # type: ignore[attr-defined]
        return None
    command = ["open", target] if sys.platform == "darwin" else ["xdg-open", target]
    return subprocess.Popen(command)

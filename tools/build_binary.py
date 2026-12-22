#!/usr/bin/env python3
"""Build a portable Windows or Linux binary and a release archive.

Run from a checkout with PyInstaller installed:

    python tools/build_binary.py

Outputs under release/:
    thermal-bench-<version>-<platform>-x64/
    thermal-bench-<version>-<platform>-x64.zip       (Windows)
    thermal-bench-<version>-<platform>-x64.tar.gz    (Linux)
    <archive>.sha256

User data and local profile JSON files are never included.
"""
from __future__ import annotations

import hashlib
import os
import pathlib
import platform
import shutil
import subprocess
import sys
import tarfile
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.version import (APP_NAME, PROJECT_URL, RELEASE_DATE,  # noqa: E402
                          VERSION)

BUILD = ROOT / "build" / "pyinstaller-binary"
DIST = ROOT / "build" / "pyinstaller-dist"
WORK = ROOT / "build" / "pyinstaller-work"
SPEC = ROOT / "build" / "pyinstaller-spec"
RELEASE = ROOT / "release"


def platform_tag():
    system = platform.system().lower()
    machine = platform.machine().lower()
    arch = {
        "amd64": "x64",
        "x86_64": "x64",
        "arm64": "arm64",
        "aarch64": "arm64",
    }.get(machine, machine or "unknown")
    return f"{system}-{arch}"


def _add_data(args, source, destination):
    args.extend(["--add-data", f"{source}{os.pathsep}{destination}"])


def _check_pyinstaller():
    try:
        import PyInstaller  # noqa: F401
    except ImportError as exc:
        raise SystemExit(
            "PyInstaller is required for binary builds. Install it with:\n"
            "  python -m pip install -r requirements-build.txt"
        ) from exc


def _build_executable():
    for directory in (DIST, WORK, SPEC):
        if directory.exists():
            shutil.rmtree(directory)
        directory.mkdir(parents=True, exist_ok=True)

    args = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile",
        "--name", APP_NAME,
        "--distpath", str(DIST),
        "--workpath", str(WORK),
        "--specpath", str(SPEC),
        "--collect-all", "serial",
        "--hidden-import", "PIL.ImageTk",
        "--hidden-import", "PIL.ImageDraw",
        "--hidden-import", "PIL._tkinter_finder",
    ]
    if platform.system() == "Windows":
        args.extend(["--windowed", "--icon", str(ROOT / "app.ico")])

    for source, destination in (
        (ROOT / "fonts", "fonts"),
        (ROOT / "assets" / "audio", "assets/audio"),
        (ROOT / "ui" / "paper_tile.png", "ui"),
        (ROOT / "app.ico", "."),
        (ROOT / "app.png", "."),
    ):
        _add_data(args, source, destination)

    for name in ("i18n_en.json", "i18n_de.json", "i18n_zh-Hant.json"):
        _add_data(args, ROOT / "core" / name, "core")

    args.append(str(ROOT / "thermal_gui.py"))
    print("Building:", " ".join(args))
    subprocess.run(args, cwd=str(ROOT), check=True)
    suffix = ".exe" if platform.system() == "Windows" else ""
    executable = DIST / f"{APP_NAME}{suffix}"
    if not executable.is_file():
        raise SystemExit(f"Build failed: {executable} was not produced")
    return executable


def _copy_tree(source, destination):
    shutil.copytree(source, destination)


def _copy_license_files(folder):
    for name in ("LICENSE", "LICENSE-CC-BY-SA-4.0", "LICENSING.md",
                 "THIRD_PARTY_NOTICES.md"):
        shutil.copy2(ROOT / name, folder / name)
    if (ROOT / "third_party_licenses").is_dir():
        _copy_tree(ROOT / "third_party_licenses", folder / "third_party_licenses")
    font_licenses = folder / "fonts"
    font_licenses.mkdir(exist_ok=True)
    for pattern in ("README.txt", "*-OFL.txt"):
        for path in sorted((ROOT / "fonts").glob(pattern)):
            shutil.copy2(path, font_licenses / path.name)


def _copy_project_docs(folder):
    for name in ("README.md", "README.en.md"):
        source = ROOT / name
        if source.is_file():
            shutil.copy2(source, folder / name)
    if (ROOT / "docs").is_dir():
        _copy_tree(ROOT / "docs", folder / "docs")
    for name in ("requirements.txt", "requirements-optional.txt",
                 "requirements-release.txt", "requirements-build.txt"):
        source = ROOT / name
        if source.is_file():
            shutil.copy2(source, folder / name)
    for name in ("app.ico", "app.png"):
        if (ROOT / name).is_file():
            shutil.copy2(ROOT / name, folder / name)


def _copy_profile_templates(folder):
    for name, readme in (("power_profiles", "README.md"),
                         ("temperature_profiles", "README.txt")):
        source = ROOT / name
        target = folder / name
        target.mkdir(exist_ok=True)
        if (source / readme).is_file():
            shutil.copy2(source / readme, target / readme)
        if (source / "examples").is_dir():
            _copy_tree(source / "examples", target / "examples")


def _write_release_text(folder, tag):
    text = f"""thermal-bench {VERSION} / 测热导台

Windows 便携版：解压到可写文件夹，运行 thermal-bench.exe。
Linux 便携版：解压到可写文件夹，运行 ./thermal-bench；需要 X11 桌面
（Wayland 会话通过 XWayland）；不需要安装 Python。

程序会在可执行文件所在目录创建 experiments/、simulations/ 及偏好文件。
请从压缩包解压后运行，不要在压缩包里直接运行，也不要放在只读目录。
首次使用可用「设备」页的「使用模拟数据」和电源页的「模拟电源/模拟继电器」
验证流程。

本包包含许可证、字体 OFL 文本、第三方许可文本和应用内「关于」窗口。
真实电源、继电器和 Modbus 测温模块仍需在目标硬件上验收；详见 README。

This portable package requires no Python installation. Extract it to a writable
folder before running. It contains the GPL/CC license texts, font OFL texts,
third-party license texts, and an in-app About/Legal dialog. Real power sources,
relays and Modbus temperature modules still need on-device validation.

Version: {VERSION}
Release date: {RELEASE_DATE}
Source: {PROJECT_URL}/tree/{tag}
Contact: DeGuermantesCSQ@outlook.com
"""
    (folder / "README-RELEASE.txt").write_text(text, encoding="utf-8")
    source = f"""thermal-bench {VERSION} — source and license information

Project: thermal-bench (测热导台)
Version: {VERSION}
Source repository: {PROJECT_URL}
Source for this release: {PROJECT_URL}/tree/{tag}

This binary package is distributed under GNU GPL v3.0 only. The Corresponding
Source is the source repository at the tag above. The documentation in this
package is licensed under CC BY-SA 4.0. Third-party components and fonts remain
under their own licenses; see LICENSE, LICENSING.md, THIRD_PARTY_NOTICES.md,
fonts/*-OFL.txt and third_party_licenses/.

The copyright holder is RemiriaGuermantes; contact:
DeGuermantesCSQ@outlook.com.
"""
    (folder / "SOURCE.txt").write_text(source, encoding="utf-8")


def _stage_package(executable, platform_name, tag):
    folder_name = f"{APP_NAME}-{VERSION}-{platform_name}"
    folder = RELEASE / folder_name
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    shutil.copy2(executable, folder / executable.name)
    _copy_project_docs(folder)
    _copy_license_files(folder)
    _copy_profile_templates(folder)
    _write_release_text(folder, tag)
    return folder


def _archive(folder, platform_name):
    base = RELEASE / folder.name
    if platform.system() == "Windows":
        archive = base.with_name(base.name + ".zip")
        if archive.exists():
            archive.unlink()
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=9) as handle:
            for item in sorted(folder.rglob("*")):
                if item.is_file():
                    handle.write(item, item.relative_to(RELEASE))
    else:
        archive = base.with_name(base.name + ".tar.gz")
        if archive.exists():
            archive.unlink()
        with tarfile.open(archive, "w:gz") as handle:
            handle.add(folder, arcname=folder.name)
    return archive


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def build():
    _check_pyinstaller()
    RELEASE.mkdir(exist_ok=True)
    executable = _build_executable()
    platform_name = platform_tag()
    tag = f"v{VERSION}"
    folder = _stage_package(executable, platform_name, tag)
    archive = _archive(folder, platform_name)
    checksum = archive.with_name(archive.name + ".sha256")
    checksum.write_text(f"{_sha256(archive)}  {archive.name}\n",
                        encoding="utf-8")
    print(f"Built: {folder}")
    print(f"Archive: {archive}")
    print(f"Checksum: {checksum}")


if __name__ == "__main__":
    build()

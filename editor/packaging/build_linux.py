"""Build standalone Linux executable, portable .tar.gz, and Debian/Ubuntu .deb package."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

APP_NAME = "ampero-mini-editor"
VERSION = "0.1.0"
ARCH = "amd64"

PACKAGING_DIR = Path(__file__).resolve().parent
EDITOR_DIR = PACKAGING_DIR.parent
REPO_ROOT = EDITOR_DIR.parent
DIST_DIR = EDITOR_DIR / "dist"
BUILD_DIR = EDITOR_DIR / "build"

CATALOG_JSON = EDITOR_DIR / "ampero_editor" / "catalog" / "catalog.json"
SYSBANK_BIN = REPO_ROOT / "Tools" / "Bin" / "SysBank.bin"
ICON_SVG = PACKAGING_DIR / "ampero-mini-editor.svg"
DESKTOP_FILE = PACKAGING_DIR / "ampero-mini-editor.desktop"
ENTRY_PY = PACKAGING_DIR / "entry.py"

# Exclude heavy unused Qt6 & stdlib modules so the package stays lean and fast.
EXCLUDED_MODULES = [
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuick3D",
    "PySide6.QtQml",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.QtGraphsWidgets",
    "PySide6.QtSql",
    "PySide6.QtNetwork",
    "PySide6.QtNetworkAuth",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtSerialBus",
    "PySide6.QtTextToSpeech",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtTest",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtUiTools",
    "PySide6.QtXml",
    "PySide6.QtPrintSupport",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtSpatialAudio",
    "PySide6.QtHttpServer",
    "PySide6.QtWebSockets",
    "PySide6.QtConcurrent",
    "tkinter",
    "unittest",
    "pytest",
    "pydoc",
]


def find_xcb_cursor_lib() -> Path | None:
    candidates = [
        Path("/lib/x86_64-linux-gnu/libxcb-cursor.so.0"),
        Path("/usr/lib/x86_64-linux-gnu/libxcb-cursor.so.0"),
        Path("/usr/lib64/libxcb-cursor.so.0"),
        Path("/usr/lib/libxcb-cursor.so.0"),
    ]
    for p in candidates:
        if p.exists():
            return p
    return None


def pyinstaller_base_cmd() -> list[str]:
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        f"--paths={EDITOR_DIR}",
        f"--workpath={BUILD_DIR / 'pyinstaller'}",
        f"--specpath={BUILD_DIR / 'spec'}",
        f"--add-data={CATALOG_JSON}:ampero_editor/catalog",
        "--hidden-import=rtmidi._rtmidi",
    ]
    if SYSBANK_BIN.exists():
        cmd.append(f"--add-data={SYSBANK_BIN}:ampero_editor/data")
    xcb_cursor = find_xcb_cursor_lib()
    if xcb_cursor is not None:
        cmd.append(f"--add-binary={xcb_cursor}:.")
    for mod in EXCLUDED_MODULES:
        cmd.append(f"--exclude-module={mod}")
    return cmd


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True)


def build_onefile() -> Path:
    cmd = pyinstaller_base_cmd() + [
        "--onefile",
        f"--name={APP_NAME}",
        f"--distpath={DIST_DIR}",
        str(ENTRY_PY),
    ]
    run(cmd)
    out = DIST_DIR / APP_NAME
    out.chmod(0o755)
    return out


def build_onedir() -> Path:
    onedir_dist = BUILD_DIR / "onedir_dist"
    if onedir_dist.exists():
        shutil.rmtree(onedir_dist)
    cmd = pyinstaller_base_cmd() + [
        "--onedir",
        f"--name={APP_NAME}",
        f"--distpath={onedir_dist}",
        str(ENTRY_PY),
    ]
    run(cmd)
    return onedir_dist / APP_NAME


def build_deb(onedir_path: Path) -> Path | None:
    if shutil.which("dpkg-deb") is None:
        print("Skipping .deb (dpkg-deb not found)")
        return None

    stage = BUILD_DIR / "deb_stage"
    if stage.exists():
        shutil.rmtree(stage)

    opt_dir = stage / "opt" / APP_NAME
    bin_dir = stage / "usr" / "bin"
    apps_dir = stage / "usr" / "share" / "applications"
    icon_dir = stage / "usr" / "share" / "icons" / "hicolor" / "scalable" / "apps"
    deb_dir = stage / "DEBIAN"

    for d in (bin_dir, apps_dir, icon_dir, deb_dir):
        d.mkdir(parents=True, exist_ok=True)

    shutil.copytree(onedir_path, opt_dir, symlinks=True)
    os.symlink(f"/opt/{APP_NAME}/{APP_NAME}", bin_dir / APP_NAME)
    shutil.copy2(DESKTOP_FILE, apps_dir / f"{APP_NAME}.desktop")
    shutil.copy2(ICON_SVG, icon_dir / f"{APP_NAME}.svg")

    installed_kb = sum(f.stat().st_size for f in opt_dir.rglob("*") if f.is_file()) // 1024
    control = (
        f"Package: {APP_NAME}\n"
        f"Version: {VERSION}\n"
        f"Section: sound\n"
        f"Priority: optional\n"
        f"Architecture: {ARCH}\n"
        f"Installed-Size: {installed_kb}\n"
        f"Depends: libasound2 | libasound2t64, libegl1, libgl1, libxkbcommon0, libdbus-1-3\n"
        f"Maintainer: leonLuiken <l.a.h.g.luiken@gmail.com>\n"
        f"Description: Linux-native editor for Hotone Ampero Mini (V2.2)\n"
        f" Native Qt6/USB-MIDI editor supporting presets, 9-module signal chain,\n"
        f" realtime parameters, CTRL/EXP, Global EQ, User IR/Clone uploads,\n"
        f" Drum Machine, Looper, Tuner, and a built-in firmware simulator.\n"
    )
    control_path = deb_dir / "control"
    control_path.write_text(control, encoding="utf-8")
    deb_dir.chmod(0o755)
    control_path.chmod(0o644)
    for d in stage.rglob("*"):
        if d.is_dir() and not d.is_symlink():
            d.chmod(0o755)
    stage.chmod(0o755)

    deb_out = DIST_DIR / f"{APP_NAME}_{VERSION}_{ARCH}.deb"
    run(["dpkg-deb", "--build", "--root-owner-group", str(stage), str(deb_out)])
    return deb_out


def build_tarball(onefile_bin: Path) -> Path:
    tar_out = DIST_DIR / f"{APP_NAME}-{VERSION}-linux-x86_64.tar.gz"
    stage = BUILD_DIR / "tar_stage" / f"{APP_NAME}-{VERSION}"
    if stage.parent.exists():
        shutil.rmtree(stage.parent)
    stage.mkdir(parents=True, exist_ok=True)

    shutil.copy2(onefile_bin, stage / APP_NAME)
    (stage / APP_NAME).chmod(0o755)
    shutil.copy2(ICON_SVG, stage / f"{APP_NAME}.svg")
    shutil.copy2(DESKTOP_FILE, stage / f"{APP_NAME}.desktop")

    install_sh = stage / "install-user.sh"
    install_sh.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"\n'
        'mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/scalable/apps"\n'
        f'install -m 755 "$DIR/{APP_NAME}" "$HOME/.local/bin/{APP_NAME}"\n'
        f'install -m 644 "$DIR/{APP_NAME}.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/{APP_NAME}.svg"\n'
        f'sed "s|^Exec=.*|Exec=$HOME/.local/bin/{APP_NAME}|" "$DIR/{APP_NAME}.desktop" > "$HOME/.local/share/applications/{APP_NAME}.desktop"\n'
        'echo "Installed! Run: ampero-mini-editor (or launch from your application menu)"\n',
        encoding="utf-8",
    )
    install_sh.chmod(0o755)

    with tarfile.open(tar_out, "w:gz") as tf:
        tf.add(stage, arcname=stage.name)
    return tar_out


def main() -> None:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    onefile_bin = build_onefile()
    onedir_path = build_onedir()
    deb_path = build_deb(onedir_path)
    tar_path = build_tarball(onefile_bin)

    print("\n=== Build Complete ===")
    for p in (onefile_bin, tar_path, deb_path):
        if p and p.exists():
            mb = p.stat().st_size / (1024 * 1024)
            print(f"  {p}  ({mb:.1f} MiB)")


if __name__ == "__main__":
    main()

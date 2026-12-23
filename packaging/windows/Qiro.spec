# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Windows Qiro.exe (one-folder, windowed).

Build from the repo root:
    python -m PyInstaller --noconfirm --clean packaging/windows/Qiro.spec
Output:
    dist/Qiro/Qiro.exe + dist/Qiro/_internal/
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH).resolve().parents[1]  # repo root

# sounddevice bundles the PortAudio DLL in _sounddevice_data.
datas = collect_data_files("sounddevice")
datas += [(str(ROOT / "assets" / "widget"), "assets/widget")]
binaries = collect_dynamic_libs("sounddevice")

a = Analysis(
    [str(ROOT / "packaging" / "windows" / "entry.py")],
    pathex=[str(ROOT), str(ROOT / "bin")],
    binaries=binaries,
    datas=datas,
    hiddenimports=[
        "qiro_preview",  # shared Gemini Live preview/transcription worker
        "websockets",
        "sounddevice",
        "tkinter",
        "tkinter.ttk",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Never bundle Linux-only GUI libraries into the Windows build.
    excludes=["gi", "Gtk4LayerShell", "pydbus", "dbus"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Qiro",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # windowed; console attaches to the parent for CLI commands
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "packaging" / "windows" / "qiro.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Qiro",
)

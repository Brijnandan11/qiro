"""Platform adapter loader.

Linux adapters are the existing ``bin/qiro`` (bash/PipeWire/wtype) and
``bin/qiro-gui.py`` (GTK4/Gtk4LayerShell) programs. Windows adapters live in
``qiro.platforms.windows`` and are imported only on Windows.
"""
from __future__ import annotations


def load_windows_app():
    from qiro.platform import get_platform

    if get_platform() != "windows":
        raise RuntimeError(
            "The Windows runtime can only start on Windows; Linux uses bin/qiro and bin/qiro-gui"
        )
    from qiro.platforms.windows import app as windows_app

    return windows_app

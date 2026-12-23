"""Qiro cross-platform core and Windows platform integration.

The Linux dictation pipeline lives in ``bin/qiro`` (bash) and the Linux
Wayland widget in ``bin/qiro-gui.py`` (GTK4). This package holds the shared
Python core (config, paths, cleanup, state, pipeline) and the Windows platform
adapters. Importing this package never imports GTK, Gtk4LayerShell or other
Linux-only modules.
"""

__version__ = "1.0.0"

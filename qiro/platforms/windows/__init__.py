"""Windows platform adapters for Qiro.

Modules import Win32 libraries lazily inside functions so the package can be
imported and unit-tested on Linux without GTK, Win32 or audio hardware.
"""

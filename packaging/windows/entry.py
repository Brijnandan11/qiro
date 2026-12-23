"""PyInstaller entry point for Qiro.exe."""
import sys

from qiro.app import main

if __name__ == "__main__":
    sys.exit(main())

"""PyInstaller entry point: GUI with no arguments, CLI otherwise."""
import sys

from pyzeko.cli import main

sys.exit(main())

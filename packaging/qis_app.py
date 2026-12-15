"""PyInstaller 진입점 — python -m qis 와 같음."""
import sys

from qis.__main__ import main

sys.exit(main())

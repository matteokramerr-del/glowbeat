"""Starts Glowbeat inside the Mac app (PyInstaller runs this)."""
import sys

from glowbeat.__main__ import main

sys.exit(main())

#!/usr/bin/env python3
"""Yoink entry point.

The implementation lives in the ``yoink`` package. This file is kept so that
``python yoink.py`` and PyInstaller builds keep working.
"""

from yoink.cli import main

if __name__ == "__main__":
    raise SystemExit(main())

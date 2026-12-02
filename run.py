#!/usr/bin/env python3
"""Start WoW Gold Finder: python3 run.py  (opens http://127.0.0.1:8650 in your browser)"""
import os
import sys

if sys.version_info < (3, 9):
    sys.exit("WoW Gold Finder needs Python 3.9 or newer.")

# Portable/embedded Python builds don't always put the script's folder on sys.path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from wowgold.server import main  # noqa: E402

if __name__ == "__main__":
    main()

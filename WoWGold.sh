#!/bin/sh
# Start WoW Gold Finder. Uses the bundled Python if present, otherwise python3 on your PATH.
cd "$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")" || exit 1
if [ -x ./python/bin/python3 ]; then
    exec ./python/bin/python3 run.py "$@"
fi
if command -v python3 >/dev/null 2>&1; then
    exec python3 run.py "$@"
fi
echo "Python 3.9+ was not found. Download the Linux package that includes Python," >&2
echo "or install python3 with your package manager." >&2
exit 1

#!/bin/sh
# WoW Gold Finder installer for Linux (self-extracting: the app is appended below this script).
#   sh WoWGold-Finder-VERSION-linux-installer.run            install (asks a few questions)
#   sh WoWGold-Finder-VERSION-linux-installer.run --help     options (--wow-dir DIR, --yes, ...)
# Installs to ~/.local/share/wowgold-finder (no root needed), adds an app-menu entry and the
# "wowgold-finder" command, and installs the in-game addon into WoW: Forever.
set -e
TMP=$(mktemp -d "${TMPDIR:-/tmp}/wowgold-install.XXXXXX")
trap 'rm -rf "$TMP"' EXIT INT TERM
LINE=$(awk '/^__WOWGOLD_PAYLOAD__$/ { print NR + 1; exit }' "$0")
tail -n +"$LINE" "$0" | tar -xzf - -C "$TMP"
status=0
"$TMP/WoWGold-Finder/python/bin/python3" "$TMP/WoWGold-Finder/installer/install.py" "$@" || status=$?
exit $status
__WOWGOLD_PAYLOAD__

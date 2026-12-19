#!/bin/bash
set -eu
binary=$(realpath -e "$1")
cd "$(dirname "$0")"
unset WAYLAND_DISPLAY AT_SPI_BUS_ADDRESS
export GTK_A11Y=atspi GDK_BACKEND=x11 GDK_SCALE=1 GSK_RENDERER=cairo XDG_SESSION_TYPE=x11
marker=$(mktemp)
trap 'rm -f -- "$marker"' EXIT
export CHECK_MARKER="$marker"
xvfb-run -a -s "-screen 0 1280x1024x24 -nolisten tcp" dbus-run-session -- python3 check.py "$binary"
grep -qx verified "$marker"

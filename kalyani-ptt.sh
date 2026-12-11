#!/bin/sh
# GNOME custom keybind target: toggles push-to-talk on the running kalyani daemon.
PID_FILE="$HOME/.local/share/kalyani/kalyani.pid"
[ -f "$PID_FILE" ] && kill -USR1 "$(cat "$PID_FILE")" 2>/dev/null

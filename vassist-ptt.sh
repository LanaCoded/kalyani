#!/bin/sh
# GNOME custom keybind target: toggles push-to-talk on the running vassist daemon.
PID_FILE="$HOME/.local/share/vassist/vassist.pid"
[ -f "$PID_FILE" ] && kill -USR1 "$(cat "$PID_FILE")" 2>/dev/null

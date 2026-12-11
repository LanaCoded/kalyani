"""Safety gate for commands the agent wants to run.

YOLO mode: everything is allowed except the HARD DENYLIST below (refused
outright) and the exfiltration heuristic (secrets piped into network tools).
The hard denylist is not configurable — edit this file if you really mean it.
"""
from __future__ import annotations

import re

# Each entry: (regex, human-readable reason spoken back to the user).
HARD_DENYLIST: list[tuple[str, str]] = [
    (r":\(\)\s*\{.*:\|:&.*\}\s*;?", "a fork bomb"),
    (r"\bmkfs\b", "formatting a filesystem"),
    (r"\bwipefs\b", "wiping filesystem signatures"),
    (r"--no-preserve-root", "rm --no-preserve-root"),
    (r"\brm\b[^;|&]*\s-{1,2}[\w-]*[rf][\w-]*\s+/\*?\s*(?:$|;|&|\|)", "rm -rf on /"),
    (r"\brm\b[^;|&]*\s(?:~|\$HOME)\s*(?:$|;|&|\|)", "rm on your home directory"),
    (r"\bdd\b[^;|&]*\bof=/dev/(?!null|zero|random|urandom|full)", "dd writing to a raw device"),
    (r"\bshred\b[^;|&]*\s/dev/(sd|nvme|mmcblk|vd|xvd|hd)", "shredding a raw device"),
    (r"(?<!\w)>+\s*/dev/(sd|nvme|mmcblk|vd|xvd|hd|mmcblk)", "redirecting output onto a raw device"),
    (r"\b(chmod|chown)\b[^;|&]*-R[^;|&]*\s/\s*(?:$|;|&|\|)", "recursive chmod/chown on /"),
    (r"\bkill\b[^;|&]*\s(?:-\w+\s+)*1\s*(?:$|;|&|\|)", "killing PID 1"),
    (r">\s*/dev/mem", "writing to /dev/mem"),
]

_SECRET_PATH = re.compile(
    r"(\.ssh/|\.gnupg/|\.aws/|\.kube/|\.docker/config\.json|\.netrc|\.env\b|"
    r"id_rsa|id_ed25519|id_dsa|\.pem\b|\.key\b|\.p12\b|credentials)"
)
_NET_TOOL = re.compile(r"\b(curl|wget|nc|ncat|netcat|scp|sftp|ssh|ftp|telnet)\b")


def check(command: str, extra_denylist: list[str] | None = None) -> tuple[bool, str]:
    """Return (allowed, reason). allowed=False means refuse and say why."""
    cmd = command.strip()
    for pattern, reason in HARD_DENYLIST:
        if re.search(pattern, cmd, re.IGNORECASE):
            return False, f"Refused: that would be {reason}."
    for pattern in extra_denylist or []:
        try:
            if re.search(pattern, cmd, re.IGNORECASE):
                return False, "Refused: matches your extra denylist."
        except re.error:
            continue
    if _SECRET_PATH.search(cmd) and _NET_TOOL.search(cmd):
        return False, "Refused: that looks like sending secret files over the network."
    return True, ""

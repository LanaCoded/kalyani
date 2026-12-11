"""Agent loop: transcript -> LLM with bash tool -> gated execution -> spoken reply.

Every request, command, gate decision, and output is appended to a daily
jsonl log under paths.log_dir.
"""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .config import load_config
from .gate import check
from .llm import make_backend

MAX_OUTPUT_CHARS = 4000
LOG_OUTPUT_CHARS = 1500


def run_bash(command: str, timeout: int = 90) -> str:
    """Run one command in the user's login shell from their home dir."""
    try:
        proc = subprocess.run(
            ["bash", "-lc", command],
            capture_output=True, text=True, timeout=timeout,
            cwd=os.path.expanduser("~"), env=os.environ.copy(),
        )
    except subprocess.TimeoutExpired:
        return f"[timed out after {timeout}s]"
    out = proc.stdout
    if proc.stderr:
        out += ("\n" if out else "") + proc.stderr
    out = out.strip()
    if proc.returncode != 0:
        out = f"[exit {proc.returncode}]\n{out}"
    return (out or "(no output)")[:MAX_OUTPUT_CHARS]


class SessionLog:
    def __init__(self, log_dir: str):
        self.dir = Path(log_dir)
        self.dir.mkdir(parents=True, exist_ok=True)

    def write(self, record: dict) -> None:
        record = {"ts": datetime.now(timezone.utc).isoformat(), **record}
        path = self.dir / f"{datetime.now():%Y-%m-%d}.jsonl"
        with open(path, "a") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def run_request(transcript: str, cfg: dict | None = None,
                on_step=None) -> tuple[str, list[dict]]:
    """Run one voice request. Returns (spoken_reply, steps)."""
    cfg = cfg or load_config()
    backend = make_backend(cfg)
    log = SessionLog(cfg["paths"]["log_dir"])
    messages = [{"role": "user", "content": transcript}]
    steps: list[dict] = []
    reply = ""

    for _ in range(cfg["llm"]["max_steps"]):
        msg = backend.chat(messages)
        messages.append(msg)
        calls = msg.get("tool_calls") or []
        if not calls:
            reply = (msg.get("content") or "").strip() or "Done."
            break
        for call in calls:
            command = (call.get("arguments") or {}).get("command", "")
            allowed, reason = check(command, cfg["safety"].get("extra_denylist"))
            output = run_bash(command) if allowed else reason
            step = {"command": command, "allowed": allowed, "output": output[:LOG_OUTPUT_CHARS]}
            steps.append(step)
            log.write({"kind": "step", "backend": backend.name, **step})
            if on_step:
                on_step(step)
            messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                             "content": output})
    else:
        reply = "I ran out of steps before finishing — try a simpler request."

    log.write({"kind": "request", "backend": backend.name, "input": transcript,
               "steps": steps, "reply": reply})
    return reply, steps

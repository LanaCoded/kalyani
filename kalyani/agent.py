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


def run_request(transcript: str, cfg: dict | None = None, on_step=None,
                conv: list[dict] | None = None,
                should_interrupt=None) -> tuple[str, list[dict], bool]:
    """Run one voice request. Returns (spoken_reply, steps, interrupted).

    conv: shared conversation history (normalized messages), updated in place
    and trimmed to the last `llm.history_turns` user turns, so follow-ups work.
    should_interrupt: callable -> bool; when it returns True the agent stops
    between steps (barge-in) and reports interrupted=True.
    """
    cfg = cfg or load_config()
    backend = make_backend(cfg)
    log = SessionLog(cfg["paths"]["log_dir"])
    if conv is None:
        conv = []
    turns = cfg["llm"].get("history_turns", 4)
    user_idx = [i for i, m in enumerate(conv) if m.get("role") == "user"]
    if len(user_idx) > turns:
        del conv[: user_idx[-turns]]
    messages = list(conv) + [{"role": "user", "content": transcript}]
    steps: list[dict] = []
    reply = ""
    interrupted = False

    for _ in range(cfg["llm"]["max_steps"]):
        if should_interrupt is not None and should_interrupt():
            interrupted = True
            break
        try:
            msg = backend.chat(messages)
        except Exception as exc:
            if backend.name in ("groq", "anthropic"):
                # cloud backend unreachable / rate-limited -> fall back to local ollama
                log.write({"kind": "fallback", "from": backend.name,
                           "error": str(exc)[:300]})
                from .llm import OllamaBackend
                backend = OllamaBackend(cfg)
                msg = backend.chat(messages)
            else:
                raise
        messages.append(msg)
        calls = msg.get("tool_calls") or []
        if not calls:
            reply = (msg.get("content") or "").strip() or "Done."
            break
        for call in calls:
            if should_interrupt is not None and should_interrupt():
                interrupted = True
                break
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
        if interrupted:
            break
    else:
        if not interrupted:
            reply = "I ran out of steps before finishing — try a simpler request."

    conv.extend(messages[len(conv):])
    log.write({"kind": "request", "backend": backend.name, "input": transcript,
               "steps": steps, "reply": reply, "interrupted": interrupted})
    return reply, steps, interrupted

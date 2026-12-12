"""kalyani daemon.

Push-to-talk (GNOME keybind -> SIGUSR1, or hold the HUD button) -> record from
mic -> local STT -> LLM agent runs gated bash commands -> local TTS reply,
with the HUD showing what's happening.

CLI modes for testing without audio:
  python -m kalyani.daemon --once "list the files in my home directory" --speak
  python -m kalyani.daemon --no-hud          # run headless
"""
from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
import time
from pathlib import Path

from .config import load_config


class Daemon:
    def __init__(self, cfg: dict, use_hud: bool = True):
        self.cfg = cfg
        self.ptt = threading.Event()      # mic is "held" while set
        self.kick = threading.Event()     # a new request was triggered
        self.working = False
        self._lock = threading.Lock()
        self.app = None
        self.hud = None
        if use_hud:
            from PyQt6.QtWidgets import QApplication
            from .hud import HUD
            self.app = QApplication(sys.argv)
            self.hud = HUD(cfg, on_ptt_start=self._ptt_pressed,
                           on_ptt_end=self.ptt.clear,
                           on_backend=self._set_backend,
                           on_quit=self.app.quit)
            self.hud.show()

    # ---- triggers -----------------------------------------------------
    def _ptt_pressed(self) -> None:
        with self._lock:
            if self.working:
                return
            self.working = True
        self.ptt.set()
        self.kick.set()

    def _sigusr1(self, _signum, _frame) -> None:
        # GNOME keybind toggles: press = start talking, press again = stop
        if self.ptt.is_set():
            self.ptt.clear()
        else:
            self._ptt_pressed()

    def _set_backend(self, name: str) -> None:
        self.cfg["llm"]["backend"] = name

    # ---- HUD emissions (thread-safe via Qt signals) --------------------
    def _emit(self, attr: str, value: str) -> None:
        if self.hud is not None:
            getattr(self.hud.sig, attr).emit(value)

    # ---- worker --------------------------------------------------------
    def _work_loop(self) -> None:
        from . import audio, stt, tts
        from .agent import run_request
        while True:
            self.kick.wait()
            self.kick.clear()
            try:
                self._emit("state", "listening")
                pcm = audio.record(
                    self.ptt,
                    vad_silence_ms=self.cfg["audio"]["vad_silence_ms"],
                    max_s=self.cfg["audio"]["max_utterance_s"],
                    min_s=self.cfg["audio"]["min_utterance_s"],
                )
                if len(pcm) == 0:
                    self._emit("state", "idle")
                    continue
                self._emit("state", "thinking")
                transcript = stt.transcribe(pcm, cfg=self.cfg)
                if not transcript:
                    self._emit("state", "idle")
                    continue
                self._emit("transcript", f"you: {transcript}")
                self._emit("state", "executing")
                reply, steps = run_request(
                    transcript, self.cfg,
                    on_step=lambda s: self._emit(
                        "result", f"$ {s['command']}\n{s['output'][:300]}"),
                )
                if steps:
                    self._emit("result", f"$ {steps[-1]['command']}\n→ {reply}")
                else:
                    self._emit("result", f"→ {reply}")
                self._emit("state", "speaking")
                tts.speak(reply, self.cfg)
                self._emit("state", "idle")
            except Exception as exc:  # keep the daemon alive on any error
                self._emit("state", "idle")
                self._emit("result", f"error: {exc}")
            finally:
                self.ptt.clear()
                with self._lock:
                    self.working = False

    # ---- run -----------------------------------------------------------
    def run(self) -> None:
        pid_file = Path(self.cfg["paths"]["pid_file"])
        pid_file.parent.mkdir(parents=True, exist_ok=True)
        pid_file.write_text(str(os.getpid()))
        self._terminate = False

        def _stop(*_):
            self._terminate = True  # polled by the QTimer / headless loop below

        signal.signal(signal.SIGUSR1, self._sigusr1)
        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGINT, _stop)
        worker = threading.Thread(target=self._work_loop, daemon=True)
        worker.start()
        if self.app is not None:
            from PyQt6.QtCore import QTimer
            # Qt's native event loop doesn't run Python signal handlers until it
            # returns, so poll the flag instead of exiting from the handler.
            timer = QTimer()
            timer.timeout.connect(lambda: self.app.quit() if self._terminate else None)
            timer.start(200)
            self.app.exec()
        else:
            while not self._terminate:
                time.sleep(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="kalyani daemon")
    parser.add_argument("--once", help="run a single text request and exit")
    parser.add_argument("--speak", action="store_true", help="speak the reply (with --once)")
    parser.add_argument("--no-hud", action="store_true", help="run without the overlay")
    args = parser.parse_args()

    cfg = load_config()
    if args.once:
        from . import tts
        from .agent import run_request
        reply, steps = run_request(args.once, cfg)
        for s in steps:
            print(f"$ {s['command']}\n{s['output'][:500]}\n")
        print("REPLY:", reply)
        if args.speak:
            tts.speak(reply, cfg)
        return

    Daemon(cfg, use_hud=not args.no_hud).run()


if __name__ == "__main__":
    main()

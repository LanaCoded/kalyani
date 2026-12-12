"""kalyani daemon.

Push-to-talk (hold Super+Z via evdev, or toggle Super+Z via the GNOME keybind,
or hold the crystal ball) -> record from mic -> local STT -> LLM agent runs
gated bash commands -> streamed local TTS reply, with the HUD showing state.

v2 behaviors:
- conversation memory: the last `llm.history_turns` exchanges stay in context
- barge-in: pressing PTT while kalyani is executing/speaking interrupts it
  (agent stops between steps, paplay is killed mid-sentence) and listens
- streaming replies: speaks each sentence as soon as it is synthesized

CLI modes for testing without audio:
  python -m kalyani.daemon --once "list the files in my home directory" --speak
  python -m kalyani.daemon --no-hud          # run headless
"""
from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from .config import load_config


class Daemon:
    def __init__(self, cfg: dict, mode: str = "orb"):
        self.cfg = cfg
        self.mode = mode                    # orb | qt | none
        self.ptt = threading.Event()        # mic is "held" while set
        self.kick = threading.Event()       # a new utterance was triggered
        self._interrupt = threading.Event() # barge-in: abort current reply
        self._busy = False
        self._lock = threading.Lock()
        self.conv: list[dict] = []          # conversation memory (normalized messages)
        self.orb_server = None
        self.app = None
        self.hud = None
        if mode == "qt":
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
            busy = self._busy
            if not busy:
                self._busy = True
        self.ptt.set()
        if busy:
            # barge-in: interrupt the current reply, then listen
            self._interrupt.set()
        self.kick.set()

    def _sigusr1(self, _signum, _frame) -> None:
        # GNOME keybind (toggle): press = start talking, press again = stop;
        # pressing while busy = barge-in
        with self._lock:
            busy = self._busy
        if busy:
            self._interrupt.set()
            self.ptt.set()
            self.kick.set()
        elif self.ptt.is_set():
            self.ptt.clear()
        else:
            self._ptt_pressed()

    def _set_backend(self, name: str) -> None:
        self.cfg["llm"]["backend"] = name

    # ---- HUD emissions (SSE broadcast for orb mode, Qt signals for qt) -
    def _emit(self, attr: str, value: str) -> None:
        if self.orb_server is not None:
            self.orb_server.broadcast({"type": attr, "data": value})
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
                    on_chunk=lambda rms: self._emit(
                        "energy", f"{min(1.0, rms / 6000.0):.3f}"),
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
                reply, steps, interrupted = run_request(
                    transcript, self.cfg, conv=self.conv,
                    should_interrupt=self._interrupt.is_set,
                    on_step=lambda s: self._emit(
                        "result", f"$ {s['command']}\n{s['output'][:300]}"),
                )
                if interrupted:  # barged in during the agent run: listen again
                    self._interrupt.clear()
                    continue
                if steps:
                    self._emit("result", f"$ {steps[-1]['command']}\n→ {reply}")
                else:
                    self._emit("result", f"→ {reply}")
                self._emit("state", "speaking")
                barged = tts.speak(reply, self.cfg, interrupt=self._interrupt)
                if barged:  # barged in mid-sentence: listen again
                    self._interrupt.clear()
                    continue
                self._emit("state", "idle")
            except Exception as exc:  # keep the daemon alive on any error
                self._emit("state", "idle")
                self._emit("result", f"error: {exc}")
            finally:
                with self._lock:
                    self._busy = False
                if not self.kick.is_set():
                    self.ptt.clear()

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

        # true hold-to-talk via evdev (falls back to the SIGUSR1 keybind)
        ptt_cfg = self.cfg.get("ptt", {})
        if ptt_cfg.get("keyboard", True):
            try:
                from .ptt_key import start_keyboard_watcher
                start_keyboard_watcher(
                    tuple(ptt_cfg.get("keys", ["KEY_LEFTMETA", "KEY_Z"])),
                    on_press=self._ptt_pressed, on_release=self.ptt.clear)
            except Exception as exc:
                print(f"[kalyani] keyboard PTT unavailable ({exc}); "
                      "the Super+Z keybind still works", flush=True)

        worker = threading.Thread(target=self._work_loop, daemon=True)
        worker.start()
        if self.mode == "orb":
            from .orb_server import OrbServer
            h = self.cfg["hud"]
            self.orb_server = OrbServer(
                "127.0.0.1", int(h.get("port", 8765)),
                on_ptt_start=self._ptt_pressed, on_ptt_stop=self.ptt.clear,
                on_backend=self._set_backend,
                on_get_backend=lambda: self.cfg["llm"]["backend"])
            self.orb_server.start()
            print(f"[kalyani] orb HUD at {self.orb_server.url()}", flush=True)
            if h.get("open_browser") and (os.environ.get("DISPLAY")
                                          or os.environ.get("WAYLAND_DISPLAY")):
                subprocess.Popen(["xdg-open", self.orb_server.url()],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
        reply, steps, _interrupted = run_request(args.once, cfg)
        for s in steps:
            print(f"$ {s['command']}\n{s['output'][:500]}\n")
        print("REPLY:", reply)
        if args.speak:
            tts.speak(reply, cfg)
        return

    mode = "none" if args.no_hud else cfg["hud"].get("mode", "orb")
    Daemon(cfg, mode=mode).run()


if __name__ == "__main__":
    main()

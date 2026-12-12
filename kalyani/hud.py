"""The crystal ball: a round HUD that glows faint red.

The whole ball is the hold-to-talk button (press and hold). Right-click opens
a small menu (LLM backend switcher, quit). The glow pulses, brighter in
active states.
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (QApplication, QGraphicsDropShadowEffect, QLabel,
                             QMenu, QMainWindow, QVBoxLayout, QWidget)

# state -> (glow color, base alpha, blur radius, pulse speed)
_STATE_GLOW = {
    "idle":      (QColor(255, 40, 40),   90, 28, 0.6),
    "listening": (QColor(255, 25, 25),  225, 55, 2.4),
    "thinking":  (QColor(255, 150, 60), 190, 46, 1.5),
    "executing": (QColor(255, 60, 60), 205, 48, 1.9),
    "speaking":  (QColor(255, 20, 70), 205, 52, 1.1),
}


class HUDSignals(QObject):
    """Thread-safe signals from the worker thread into the Qt main thread."""
    state = pyqtSignal(str)
    transcript = pyqtSignal(str)
    result = pyqtSignal(str)


class HUD(QMainWindow):
    def __init__(self, cfg: dict, on_ptt_start, on_ptt_end, on_backend, on_quit=None):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        size = int(cfg["hud"].get("size", 260))
        margin = 90  # breathing room for the glow around the ball
        self.resize(size + 2 * margin, size + 2 * margin)
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(screen.right() - self.width() - 24,
                  screen.bottom() - self.height() - 24)

        self._ptt_start = on_ptt_start
        self._ptt_end = on_ptt_end
        self._on_backend = on_backend
        self._on_quit = on_quit
        self._backend_current = cfg["llm"]["backend"]

        # the ball
        self.orb = QWidget(self)
        self.orb.setGeometry(margin, margin, size, size)
        self.orb.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.orb.setStyleSheet(
            "background: qradialgradient(cx:0.5, cy:0.38, radius:0.78,"
            " stop:0 rgba(92,17,23,235), stop:0.55 rgba(40,8,12,242), stop:1 rgba(13,2,4,248));"
            f" border-radius: {size // 2}px;"
            " border: 1px solid rgba(255,90,90,80);"
        )
        self.glow = QGraphicsDropShadowEffect(self.orb)
        self.glow.setOffset(0, 0)
        self.orb.setGraphicsEffect(self.glow)

        layout = QVBoxLayout(self.orb)
        layout.setContentsMargins(20, 0, 20, 14)

        self.state_label = QLabel("idle", self.orb)
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.state_label.setFont(QFont("Sans", 15, QFont.Weight.Bold))
        self.state_label.setStyleSheet("color: #ffd2d2; background: transparent; border: none;")
        self.state_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.state_label)

        self.transcript_label = QLabel("", self.orb)
        self.transcript_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.transcript_label.setWordWrap(True)
        self.transcript_label.setFont(QFont("Sans", 9))
        self.transcript_label.setStyleSheet("color: #f0a0a0; background: transparent; border: none;")
        self.transcript_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.transcript_label)

        self.result_label = QLabel("", self.orb)
        self.result_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.result_label.setWordWrap(True)
        self.result_label.setFont(QFont("Sans", 8))
        self.result_label.setStyleSheet("color: #c07070; background: transparent; border: none;")
        self.result_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.result_label, stretch=1)

        hint = QLabel("hold the ball to talk · right-click for menu", self.orb)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setFont(QFont("Sans", 7))
        hint.setStyleSheet("color: rgba(255,160,160,120); background: transparent; border: none;")
        hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(hint)

        # pulsing glow
        self._t = 0.0
        self._tgt = _STATE_GLOW["idle"]
        self.glow.setColor(self._tgt[0])
        self.glow.setBlurRadius(self._tgt[2])
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(50)

        self.sig = HUDSignals()
        self.sig.state.connect(self._set_state)
        self.sig.transcript.connect(self.transcript_label.setText)
        self.sig.result.connect(self.result_label.setText)

    # ---- glow animation -------------------------------------------------
    def _tick(self) -> None:
        self._t += 0.05
        color, alpha, blur, speed = self._tgt
        pulse = math.sin(self._t * speed * 6.0)
        self.glow.setColor(QColor(color.red(), color.green(), color.blue(),
                                  int(min(255, alpha * (1.0 + 0.28 * pulse)))))
        self.glow.setBlurRadius(blur * (0.85 + 0.3 * pulse))

    def _set_state(self, state: str) -> None:
        self.state_label.setText(state)
        self._tgt = _STATE_GLOW.get(state, _STATE_GLOW["idle"])

    # ---- input: the ball is the push-to-talk button -----------------------
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._ptt_start()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._ptt_end()
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        for name in ("auto", "groq", "anthropic", "ollama"):
            act = menu.addAction(f"backend: {name}")
            act.setCheckable(True)
            act.setChecked(name == self._backend_current)
            act.triggered.connect(lambda _checked=False, n=name: self._pick_backend(n))
        menu.addSeparator()
        quit_act = menu.addAction("quit kalyani")
        quit_act.triggered.connect(lambda: self._on_quit() if self._on_quit else None)
        menu.exec(event.globalPos())

    def _pick_backend(self, name: str) -> None:
        self._backend_current = name
        self._on_backend(name)

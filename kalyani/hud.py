"""PyQt6 always-on-top overlay HUD: state, transcript, last command, hold-to-talk button."""
from __future__ import annotations

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel,
                             QMainWindow, QPushButton, QVBoxLayout, QWidget)

_STYLES = """
QMainWindow { background: rgba(18, 18, 22, 0.88); border-radius: 14px; }
QLabel { color: #e8e8ec; }
QPushButton {
    background: #2b2b33; color: #e8e8ec; border: 1px solid #44444f;
    border-radius: 8px; padding: 8px; font-weight: bold;
}
QPushButton:pressed { background: #3d5afe; }
QComboBox { background: #2b2b33; color: #e8e8ec; border: 1px solid #44444f;
            border-radius: 6px; padding: 4px; }
"""

_STATE_COLORS = {
    "idle": "#8a8a93",
    "listening": "#ff5252",
    "thinking": "#ffb300",
    "executing": "#3d5afe",
    "speaking": "#00c853",
}


class HUDSignals(QObject):
    """Thread-safe signals from the worker thread into the Qt main thread."""
    state = pyqtSignal(str)
    transcript = pyqtSignal(str)
    result = pyqtSignal(str)


class HUD(QMainWindow):
    def __init__(self, cfg: dict, on_ptt_start, on_ptt_end, on_backend):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(cfg["hud"]["width"], cfg["hud"]["height"])
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(screen.right() - self.width() - 24, screen.bottom() - self.height() - 24)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(14, 12, 14, 12)

        self.state_label = QLabel("idle")
        self.state_label.setFont(QFont("Sans", 16, QFont.Weight.Bold))
        layout.addWidget(self.state_label)

        self.transcript_label = QLabel("")
        self.transcript_label.setWordWrap(True)
        self.transcript_label.setFont(QFont("Sans", 11))
        layout.addWidget(self.transcript_label)

        self.result_label = QLabel("")
        self.result_label.setWordWrap(True)
        self.result_label.setFont(QFont("Sans", 9))
        self.result_label.setStyleSheet("color: #9a9aa5;")
        layout.addWidget(self.result_label, stretch=1)

        buttons = QHBoxLayout()
        self.talk_btn = QPushButton("● HOLD TO TALK")
        self.talk_btn.pressed.connect(on_ptt_start)
        self.talk_btn.released.connect(on_ptt_end)
        buttons.addWidget(self.talk_btn, stretch=1)
        self.backend = QComboBox()
        self.backend.addItems(["auto", "anthropic", "ollama"])
        self.backend.setCurrentText(cfg["llm"]["backend"])
        self.backend.currentTextChanged.connect(on_backend)
        buttons.addWidget(self.backend)
        layout.addLayout(buttons)

        self.setStyleSheet(_STYLES)

        self.sig = HUDSignals()
        self.sig.state.connect(self._set_state)
        self.sig.transcript.connect(self.transcript_label.setText)
        self.sig.result.connect(self.result_label.setText)

    def _set_state(self, state: str) -> None:
        self.state_label.setText(state)
        self.state_label.setStyleSheet(f"color: {_STATE_COLORS.get(state, '#e8e8ec')};")

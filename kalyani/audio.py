"""Mic capture via parec and playback via paplay (PipeWire), plus a simple energy VAD."""
from __future__ import annotations

import os
import subprocess
import tempfile
import threading
import time

import numpy as np
import soundfile as sf

SAMPLE_RATE = 16000
CHUNK_MS = 30
_NOISE_FLOOR = 200.0  # int16 RMS floor, raised by measured noise
_MIN_SPEECH_RMS = 700.0


def _chunk_samples(ms: int = CHUNK_MS) -> int:
    return SAMPLE_RATE * ms // 1000


def record(active: threading.Event, vad_silence_ms: int = 1200,
           max_s: float = 15.0, min_s: float = 0.3, on_chunk=None) -> np.ndarray:
    """Record 16kHz mono int16 PCM while `active` is set.

    Stops when: released after speech was seen, `vad_silence_ms` of silence
    after speech, `max_s` elapsed, or released without any speech.
    on_chunk(rms): optional callback with each chunk's RMS level (live energy).
    Returns an empty array if nothing worth transcribing was captured.
    """
    proc = subprocess.Popen(
        ["parec", "--format=s16le", f"--rate={SAMPLE_RATE}", "--channels=1",
         "--latency-msec=40"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    nch = _chunk_samples()
    buf: list[np.ndarray] = []
    noise = _NOISE_FLOOR
    speech_seen = False
    last_speech: float | None = None
    start = time.monotonic()
    vad_silence_s = vad_silence_ms / 1000.0
    try:
        while True:
            now = time.monotonic()
            if now - start > max_s:
                break
            if not active.is_set():
                if speech_seen or now - start > 0.5:
                    break
            data = proc.stdout.read(nch * 2)
            if not data:
                break
            x = np.frombuffer(data, dtype=np.int16)
            buf.append(x)
            rms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) if len(x) else 0.0
            if on_chunk is not None:
                on_chunk(rms)
            if len(buf) <= 10:  # first ~300ms: measure the noise floor
                noise = max(noise, rms)
            threshold = max(noise * 4.0, _MIN_SPEECH_RMS)
            if rms >= threshold:
                speech_seen = True
                last_speech = now
            if speech_seen and last_speech and now - last_speech > vad_silence_s:
                break
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()

    audio = np.concatenate(buf) if buf else np.zeros(0, dtype=np.int16)
    if len(audio) / SAMPLE_RATE < min_s:
        return np.zeros(0, dtype=np.int16)
    return audio


def record_fixed(seconds: float) -> np.ndarray:
    """Record for a fixed duration (used by the --mic-test CLI)."""
    active = threading.Event()
    active.set()
    return record(active, vad_silence_ms=10 ** 9, max_s=seconds, min_s=0.0)


def save_wav(path: str, audio_int16: np.ndarray, sr: int = SAMPLE_RATE) -> None:
    sf.write(path, audio_int16, sr, subtype="PCM_16")


def play_wav_bytes(wav: bytes, interrupt=None) -> bool:
    """Play raw WAV bytes through the default sink via paplay.

    If `interrupt` (a threading.Event) gets set during playback, the player is
    killed and True is returned (barge-in). Returns False when it played fully.
    """
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        f.write(wav)
        path = f.name
    proc = subprocess.Popen(["paplay", path], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    try:
        while proc.poll() is None:
            if interrupt is not None and interrupt.is_set():
                proc.kill()
                proc.wait()
                return True
            time.sleep(0.05)
        return False
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        os.unlink(path)

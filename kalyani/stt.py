"""Speech-to-text via faster-whisper (fully local)."""
from __future__ import annotations

import argparse

import numpy as np

from .audio import SAMPLE_RATE, record_fixed, save_wav
from .config import load_config

_model = None


def get_model(cfg: dict):
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        _model = WhisperModel(
            cfg["stt"]["model"],
            device=cfg["stt"]["device"],
            compute_type=cfg["stt"]["compute_type"],
        )
    return _model


def transcribe(audio_int16: np.ndarray, sr: int = SAMPLE_RATE, cfg: dict | None = None) -> str:
    """Transcribe an int16 mono PCM array to text (resampled to 16kHz if needed)."""
    if audio_int16 is None or len(audio_int16) == 0:
        return ""
    cfg = cfg or load_config()
    if sr != SAMPLE_RATE:
        n = int(len(audio_int16) * SAMPLE_RATE / sr)
        audio_int16 = np.interp(
            np.linspace(0, len(audio_int16), n, endpoint=False),
            np.arange(len(audio_int16)),
            audio_int16.astype(np.float64),
        ).astype(np.int16)
    segments, _info = get_model(cfg).transcribe(
        audio_int16.astype(np.float32) / 32768.0, language="en", vad_filter=True
    )
    return " ".join(seg.text for seg in segments).strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="kalyani STT test")
    parser.add_argument("--mic-test", action="store_true", help="record 5s from mic and transcribe")
    parser.add_argument("--seconds", type=float, default=5.0)
    parser.add_argument("--save", help="save the recording to this wav file")
    parser.add_argument("text", nargs="?", help="transcribe this wav file instead of the mic")
    args = parser.parse_args()

    import soundfile as sf

    if args.text:
        audio, sr = sf.read(args.text, dtype="int16")
    else:
        print(f"Recording {args.seconds}s from mic... (speak now)")
        audio = record_fixed(args.seconds)
        if args.save:
            save_wav(args.save, audio)
        print(f"captured {len(audio) / SAMPLE_RATE:.1f}s")

    print("Transcribing...")
    print("YOU SAID:", transcribe(audio, sr=sr if args.text else SAMPLE_RATE))


if __name__ == "__main__":
    main()

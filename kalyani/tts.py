"""Text-to-speech via Piper (fully local) with paplay playback."""
from __future__ import annotations

import argparse
import io
import wave
from pathlib import Path

from .audio import play_wav_bytes
from .config import load_config

_voice = None


def get_voice(cfg: dict):
    global _voice
    if _voice is None:
        from piper import PiperVoice
        model_path = Path(cfg["tts"]["models_dir"]) / f"{cfg['tts']['voice']}.onnx"
        if not model_path.exists():
            raise FileNotFoundError(
                f"Piper voice not found at {model_path} — run install.sh to download it"
            )
        _voice = PiperVoice.load(str(model_path))
    return _voice


def synthesize(text: str, cfg: dict | None = None) -> bytes:
    """Synthesize text to WAV bytes."""
    cfg = cfg or load_config()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        get_voice(cfg).synthesize_wav(text, wav_file)
    return buf.getvalue()


def speak_stream(text: str, cfg: dict | None = None, interrupt=None) -> bool:
    """Speak sentence by sentence as soon as each is ready (streaming reply).

    Returns True if playback was interrupted via the `interrupt` event."""
    import re
    sentences = [s for s in re.split(r"(?<=[.!?])\s+|\n+", text.strip()) if s.strip()]
    for sentence in sentences:
        if interrupt is not None and interrupt.is_set():
            return True
        if play_wav_bytes(synthesize(sentence, cfg), interrupt=interrupt):
            return True
    return False


def speak(text: str, cfg: dict | None = None, interrupt=None) -> bool:
    """Speak text aloud (streamed sentence-by-sentence). Returns True if interrupted."""
    if not text.strip():
        return False
    return speak_stream(text, cfg, interrupt=interrupt)


def main() -> None:
    parser = argparse.ArgumentParser(description="kalyani TTS test")
    parser.add_argument("text", help="text to speak")
    parser.add_argument("--no-play", action="store_true", help="synthesize only, don't play")
    args = parser.parse_args()
    if args.no_play:
        wav = synthesize(args.text)
        print(f"synthesized {len(wav)} bytes of wav")
    else:
        speak(args.text)
        print("spoke:", args.text)


if __name__ == "__main__":
    main()

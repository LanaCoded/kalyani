# kalyani

> 📖 **New here? Start with [HOWTO.md](HOWTO.md)** — install in 3 commands, then press Super+Z and talk.

A local push-to-talk voice assistant for Arch Linux + GNOME that can actually **do things** in
your terminal: hold a key (or the HUD button), say what you want, and an LLM runs real bash
commands on your laptop while a small overlay shows what's happening. Replies are spoken back
with local TTS. All audio, STT and TTS are on-device; only the LLM step may use the network
(Anthropic backend) — the Ollama backend is 100% offline.

## Pipeline

```
PTT (Super+Z keybind -> SIGUSR1, or hold the HUD button)
  └─▶ parec captures mic ─▶ energy-VAD trims the utterance
      └─▶ faster-whisper (local STT) ─▶ LLM agent with a bash tool
                                          (anthropic API or local ollama — switchable)
          └─▶ safety gate (hard denylist) ─▶ run command ─▶ log everything
              └─▶ Piper TTS reply ─▶ paplay
              └─▶ HUD: state / transcript / last command + output
```

## Install

📖 Full guide for new users: **[HOWTO.md](HOWTO.md)**

```sh
git clone https://github.com/LanaCoded/kalyani.git ~/kalyani
cd ~/kalyani
./install.sh                 # one-time: system deps, venv, AI models, Super+Z keybind, service
```

The service is enabled at login and started by the installer; run it by hand with
`systemctl --user start kalyani`.

Set your cloud key (optional) in `~/.config/kalyani/env`:

```
ANTHROPIC_API_KEY=sk-ant-...
```

## Use

- **Hold Super+Z** to talk, release to go (true hold-to-talk via evdev; tap toggles if the
  `input` group isn't active yet). Or press-and-hold the **crystal ball** itself (bottom-right;
  glows faint red, pulses brighter while active). Barge in any time by pressing while it talks.
- Right-click the ball to switch the LLM backend live (`auto` / `anthropic` / `ollama`) or quit.
- Test without audio: `python -m kalyani.daemon --once "what's using the most disk space?" --speak`
- Piece tests: `python -m kalyani.stt --mic-test`, `python -m kalyani.tts "hi"`

## Safety model

YOLO by design: it will run almost anything you ask — installs, `sudo`, git, reboots. The one
thing the voice path refuses outright is the hard denylist in `kalyani/gate.py` (fork bombs,
`rm -rf /`, `dd`/`mkfs` onto disks, wiping block devices, recursive `chmod`/`chown` on `/`, ...)
plus a heuristic that blocks piping secrets (`.ssh`, `.env`, keys) into network tools. Everything
it runs is logged to `~/.local/share/kalyani/logs/YYYY-MM-DD.jsonl`.

## Config

`config.yaml` holds defaults; override in `config.local.yaml` (gitignored), or env vars
`ANTHROPIC_API_KEY`, `KALYANI_BACKEND=anthropic|ollama`.

## Layout

```
kalyani/
  audio.py    parec capture + energy VAD + paplay playback
  stt.py      faster-whisper
  tts.py      Piper
  llm.py      anthropic / ollama backends, bash tool
  agent.py    tool-use loop + bash runner + jsonl logging
  gate.py     hard denylist + exfil heuristic
  hud.py      PyQt6 overlay
  daemon.py   PTT triggers (SIGUSR1 / HUD), state machine
```

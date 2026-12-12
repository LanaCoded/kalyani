# CLAUDE.md

## Project Overview

- **Name:** `kalyani` (working title — rename anytime)
- **What it is:** A local voice-controlled terminal assistant for an Arch Linux laptop running GNOME. Push-to-talk (or hold the overlay button) → it records what you say → transcribes locally → an LLM plans → runs real shell commands → speaks the result back (local TTS), with a small always-on-top HUD showing what it's doing.
- **Stack:** Python venv · PipeWire (`parec`/`paplay`) for audio · faster-whisper (local STT) · Piper (local TTS) · PyQt6 HUD · systemd user service · LLM = **both switchable at runtime**: Anthropic API (cloud) and local Ollama. Optional module: OpenWakeWord for a spoken wake word (custom phrase trainable) — off by default.
- **Status:** Working prototype — all milestones implemented and verified (2026-12-11), see below

## Locked Decisions

| Decision | Choice |
|---|---|
| LLM brain | Both Anthropic API + local Ollama, switchable at runtime from HUD / config (`llm.backend`) |
| Desktop | GNOME → PyQt6 frameless always-on-top HUD (notify-send fallback) |
| Activation | Push-to-talk: GNOME custom keybind (gsettings) + hold-button on HUD; optional OpenWakeWord wake-word module later |
| Safety | YOLO: auto-run + log everything, EXCEPT hard denylist which is refused outright (see below) |

## Architecture

```
PTT (keybind → SIGUSR1, or HUD hold-button)
   └─▶ parec captures 16kHz PCM while held ─▶ energy-VAD (silence = end, max 15s)
        └─▶ faster-whisper STT ─▶ transcript ─▶ LLM agent (bash tool)
                                              │  llm.backend: anthropic | ollama
                                              ▼
                                        denylist gate ─▶ run command ─▶ capture output
                                              │                            │
                                              ▼                            ▼
                                        Piper TTS ─▶ paplay          full log (jsonl)
                                              └─▶ HUD shows state/transcript/command/output
```

- Audio, STT, TTS all local. Only the LLM step may hit the network (Anthropic backend); Ollama backend is 100% offline.
- Single daemon process: audio/state machine + Qt HUD in main thread, LLM calls on a worker thread.
- Runs as `systemctl --user` service, autostart at login.

## Safety Model (YOLO + hard denylist)

- **Auto-run:** everything else — installs, file edits, git, systemctl, `sudo`, reboots, you name it. Every command + output logged.
- **Hard denylist (voice path refuses outright, speaks why):** fork bombs (`:(){ :|:& };:` etc.), `rm -rf /`, `rm -rf /*`, `--no-preserve-root`, `mkfs.*`, `wipefs`, `dd`/`shred` writing to `/dev/sd*`, `/dev/nvme*`, `/dev/mmcblk*`, raw `> /dev/sd*`, `chmod -R`/`chown -R` on `/`, `kill -9 1`, writes to `/dev/mem`.
- **Exfil heuristic:** piping secret material (`.ssh`, `.gnupg`, `.env`, `id_rsa`, `.aws`, `.kube`, `*.pem`, `*.key`) into `curl`/`wget`/`nc`/`scp` is refused.
- Denylist/allowlist/confirm lists are tunable in `config.yaml`, but the built-in hard denylist cannot be disabled from config.
- **Log:** every command, decision, transcript → `~/.local/share/kalyani/logs/YYYY-MM-DD.jsonl`.
- **Privacy:** push-to-talk means the mic is only live while held — no always-on listening by default. (If the wake-word module is enabled later: anyone near the mic can trigger it; use a personal phrase + hardware mic mute.)

## Open Questions / Later

- Wake-word module (OpenWakeWord, custom phrase training) — optional, off by default
- Rename project / pick final name
- HUD position/theme tweaks

## Conventions

- Python project: deps in `requirements.txt`, venv at `.venv/` (use `uv` to pin a Python with good wheel support if the system Python is too new).
- System packages via `pacman`/`yay`, all listed in an idempotent `install.sh`.
- Config: `config.yaml` (committed defaults) + `config.local.yaml` (gitignored; API keys via env vars `ANTHROPIC_API_KEY` etc., never committed).
- Layout: `kalyani/` package — `audio.py`, `stt.py`, `tts.py`, `llm.py`, `agent.py`, `gate.py` (denylist), `hud.py`, `daemon.py`, `ptt.py`.
- Test each milestone in a terminal before wiring the next.

## Milestones (all done 2026-12-11)

0. Env setup: pacman deps, venv (uv, py3.12), requirements, models (whisper small.en int8, piper lessac) ✔
1. PTT plumbing: GNOME keybind **Super+V** → `kalyani-ptt.sh` → SIGUSR1 toggle; HUD hold-button; energy-VAD capture ✔
2. STT: faster-whisper — round-trip test (piper wav → whisper) transcribed correctly ✔
3. TTS: Piper `synthesize_wav` → paplay ✔
4. LLM agent loop: dual backend, bash tool, hard denylist (verified refusing `dd of=/dev/sda` and `rm -rf / --no-preserve-root` through the agent), jsonl logs ✔
5. HUD: PyQt6 overlay starts cleanly, clean SIGTERM shutdown ✔
6. systemd user service enabled (`systemctl --user enable kalyani`), keybind installed, install.sh ✔

## Verified

- `python -m kalyani.daemon --once "..."` runs real commands and replies (tested with local ollama `qwen2.5-coder:7b`)
- Gate unit tests pass; agent-level refusals logged with `allowed: false`
- Simulated PTT chain (canned wav → record → STT → agent → TTS) completes
- SIGUSR1 toggle cycle on headless daemon: alive after cycle, clean exit on TERM

## Notes / quirks

- Local ollama models sometimes emit the tool call as JSON text — `llm._extract_tool_call` parses that fallback
- Default local model: `qwen2.5-coder:7b` (pulled). 17GB models like `sia:latest` work but are slow on CPU
- To use the Anthropic backend: put `ANTHROPIC_API_KEY=...` in `~/.config/kalyani/env` (chmod 600), flip HUD dropdown or `KALYANI_BACKEND=anthropic`. Default `llm.backend: auto` = anthropic if key set, else local ollama
- Repo is PUBLIC: https://github.com/LanaCoded/kalyani — anyone installs via `git clone` + `./install.sh` (idempotent; installs ollama + pulls model, models, Super+V keybind, systemd unit, starts service). User guide: `HOWTO.md`. License: MIT (`LICENSE`)
- HUD = **crystal ball**: round orb, faint red glow that pulses (state-dependent color/intensity), press-and-hold the ball to talk, right-click for backend/quit menu. Size via `hud.size` in config.yaml
- v2 daemon (verified 2026-12-12): conversation memory (`llm.history_turns`, shared `conv` trimmed per turn in agent.run_request, returns (reply, steps, interrupted)); barge-in (PTT while busy sets interrupt → agent aborts between steps, paplay killed mid-sentence, worker re-listens); streaming TTS (`tts.speak_stream`, sentence-by-sentence, `audio.play_wav_bytes(wav, interrupt)`); true hold-to-talk via evdev (`kalyani/ptt_key.py`, `ptt.keys`, needs `input` group + relogin — install.sh adds it; SIGUSR1 Super+V toggle remains as fallback)
- Start the daemon: `systemctl --user start kalyani` (already enabled for login). Logs: `journalctl --user -u kalyani -f`, session log `~/.local/share/kalyani/logs/`

## Useful Commands

- Run daemon: `kalyani` (or `python -m kalyani.daemon` from repo)
- Logs: `journalctl --user -u kalyani -f` · session log: `~/.local/share/kalyani/logs/`
- Test pieces: `python -m kalyani.stt --mic-test`, `python -m kalyani.tts "hello"`

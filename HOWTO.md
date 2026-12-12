# How to use kalyani

kalyani is a **push-to-talk voice assistant for your Arch Linux laptop**. Press a key, say what
you want, and it runs real terminal commands for you and speaks the answer back. Everything
(audio, speech-to-text, text-to-speech) runs locally on your machine; only the LLM step can touch
the network, and only if you configure the cloud backend.

```
you press Super+Z  →  kalyani records while you talk  →  transcribes locally (whisper)
  →  an LLM decides what to run  →  it runs the command (safety-gated)  →  speaks the reply (piper)
  →  a small overlay (bottom-right) shows what it heard and did
```

## Requirements

- Arch Linux with **GNOME** (the Super+Z keybind is GNOME-specific; on other desktops use the
  HUD hold button or bind `kalyani-ptt.sh` yourself)
- A microphone and speakers (PipeWire, the Arch default)
- ~6 GB free disk (AI models), any modern CPU (a GPU speeds up the local LLM a lot)
- sudo (asked once, for system packages)

## Install (3 commands)

```sh
git clone https://github.com/LanaCoded/kalyani.git ~/kalyani
cd ~/kalyani
./install.sh
```

`install.sh` is idempotent — run it again any time to update. It installs system packages
(pipewire, ollama, uv, ...), creates a Python venv, downloads the AI models (whisper + piper
voice + a local LLM), binds **Super+Z**, and starts the `kalyani` systemd user service.

## Use it

1. **Hold Super+Z** and talk — release and kalyani acts (true hold-to-talk; install.sh adds
   you to the `input` group, relogin once to activate). Until then, **tap Super+Z** to toggle
   talk on/off.
   A **crystal ball** glows bottom-right showing: state → what you said → the command it ran →
   the reply, spoken sentence-by-sentence as soon as each part is ready.
2. Or press-and-hold the crystal ball itself. Right-click the ball for the menu
   (LLM backend switcher, quit).
3. It **remembers the last few exchanges**, so follow-ups just work: "open firefox" →
   "search arch wiki" → "bookmark this page". And you can **barge in**: press to talk while
   it's speaking and it stops mid-sentence and listens to you.
3. Try things like:
   - "what's using the most disk space?"
   - "is my battery above 50 percent?"
   - "open firefox and search for arch wiki"
   - "restart bluetooth"
   - "summarize the last 20 lines of my journal"

Test it without the mic first:

```sh
.venv/bin/python -m kalyani.daemon --once "list the 3 biggest folders in my home" --speak
```

## Choose the brain (LLM)

Two backends, switchable live in the HUD dropdown (or via `KALYANI_BACKEND=anthropic|ollama`):

| Backend | Privacy | Setup |
|---|---|---|
| `groq` (cloud OSS models, very fast; preferred in `auto` if key set) | only your text leaves the machine | `echo 'GROQ_API_KEY=gsk_...' >> ~/.config/kalyani/env` (model via `GROQ_MODEL`, default `openai/gpt-oss-20b`) |
| `anthropic` (cloud, best quality) | only your text leaves the machine | `echo 'ANTHROPIC_API_KEY=sk-ant-...' >> ~/.config/kalyani/env && chmod 600 ~/.config/kalyani/env`, then restart: `systemctl --user restart kalyani` |
| `ollama` (local, automatic fallback) | 100% offline | nothing — `install.sh` pulls `qwen2.5-coder:7b` and starts the ollama service |

If a cloud backend is unreachable or rate-limited (429), kalyani logs a `fallback` entry and
retries the step on local ollama automatically.

Default is `auto` = Anthropic if a key is configured, otherwise local ollama.
Pick a different local model with `ollama pull <model>` + `KALYANI_OLLAMA_MODEL=<model>`,
or edit `config.local.yaml` (copy of `config.yaml` — it's gitignored).

On an NVIDIA GPU, `yay -S ollama-cuda` instead of `ollama` makes the local model much faster.

## Safety: what it will and won't run

kalyani runs in **yolo mode**: it will execute almost anything you ask — installs, `sudo`, git,
reboots. Two protections are always on:

- a **hard denylist** it refuses outright (fork bombs, `rm -rf /`, `dd`/`mkfs`/`shred` onto
  disks, wiping block devices, recursive `chmod -R` on `/`, ...) — a misheard word can't brick
  the machine;
- a **secret-exfiltration heuristic**: piping `~/.ssh`, `.env`, keys, etc. into
  curl/wget/ssh is refused.

Everything it runs is logged to `~/.local/share/kalyani/logs/YYYY-MM-DD.jsonl`.
Since it's push-to-talk, the mic is only live while you hold the key.

## Troubleshooting

| Problem | Check |
|---|---|
| Nothing happens on Super+Z | `systemctl --user status kalyani` · `journalctl --user -u kalyani -f` · keybind: `gsettings get org.gnome.settings-daemon.plugins.media-keys custom-keybindings` |
| It heard nothing | `pactl list sources short` (is your mic the default?) · test: `.venv/bin/python -m kalyani.stt --mic-test --seconds 5` |
| No voice out | `pactl list sinks short` · test: `.venv/bin/python -m kalyani.tts "hello"` |
| Local LLM slow / not answering | `ollama list` (model pulled?) · `sudo systemctl status ollama` |
| HUD missing | it needs a graphical session; headless: run with `--no-hud` |
| Hold-to-talk does nothing | `groups` should list `input` (install.sh adds it) — **relogin**, then check `journalctl --user -u kalyani` for the keyboard-PTT line; tapping Super+Z (toggle) works regardless |
| Weird transcriptions | room noise — raise `audio.vad_silence_ms` or move the mic; try `stt.model: medium` in `config.local.yaml` |

Re-run `./install.sh` after pulling updates — it's safe and idempotent.

## Build your own UI on kalyani (WebSocket API)

The daemon's HUD server (127.0.0.1:8765) speaks WebSocket at `/ws` for custom frontends:

```
server -> client (JSON text frames): {"type":"state","data":"listening"}   state|transcript|result|energy|backend
client -> server: {"type":"ptt_down"}  {"type":"ptt_up"}  {"type":"backend","data":"groq"}
```

`energy` streams live mic RMS (0..1) while listening — e.g. to scale an orb. A working
example is the bottom-dock sliding orb in the **[LanaCoded/react-ai-orb](https://github.com/LanaCoded/react-ai-orb)**
fork (`demo/` — serve the repo root, open `/demo/`). The SSE variant (`GET /events`) plus
`POST /ptt/start|stop` backs the built-in HUD page.

## Uninstall

```sh
systemctl --user disable --now kalyani
rm -rf ~/kalyani ~/.config/systemd/user/kalyani.service ~/.config/kalyani ~/.local/share/kalyani
gsettings set org.gnome.settings-daemon.plugins.media-keys custom-keybindings "[]"
```

## Config reference

Defaults in `config.yaml`; override in `config.local.yaml`. Key knobs: `llm.backend`
(`auto`/`anthropic`/`ollama`), `llm.anthropic.model`, `llm.ollama.model`, `llm.history_turns`
(past exchanges remembered), `stt.model` (`tiny`/`base`/`small`/`medium`...), `tts.voice`,
`audio.vad_silence_ms` / `max_utterance_s`, `safety.extra_denylist` (extra regexes to refuse),
`hud.size` (crystal-ball diameter in px), `ptt.keyboard` / `ptt.keys` (hold-to-talk combo).

Source layout: `kalyani/audio.py` (mic/VAD/playback) · `stt.py` · `tts.py` · `llm.py` (backends +
bash tool) · `agent.py` (tool loop + logging) · `gate.py` (denylist) · `hud.py` (overlay) ·
`daemon.py` (PTT + state machine).

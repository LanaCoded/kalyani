#!/bin/sh
# kalyani installer — idempotent, safe to re-run. From a fresh clone: ./install.sh
# Requires: Arch Linux, a mic + speakers, sudo (asked once for system packages).
set -e
cd "$(dirname "$0")"
REPO="$(pwd)"
DATA="$HOME/.local/share/kalyani"

echo "==> system packages (sudo)"
sudo pacman -S --needed --noconfirm pipewire pipewire-pulse pipewire-alsa \
    espeak-ng git curl uv ollama
# input group enables true hold-to-talk (Super+Z) via evdev — relogin to activate
sudo usermod -aG input "$USER" 2>/dev/null || true

echo "==> ollama (local LLM server)"
sudo systemctl enable --now ollama.service 2>/dev/null || true
ollama list 2>/dev/null | grep -q qwen2.5-coder:7b || ollama pull qwen2.5-coder:7b

echo "==> python venv + deps"
if [ ! -x .venv/bin/python ]; then
    uv venv --python 3.12 .venv
fi
uv pip install --python .venv/bin/python -r requirements.txt

echo "==> AI models (whisper STT + piper TTS voice)"
mkdir -p "$DATA/models/piper"
if [ ! -s "$DATA/models/piper/en_US-lessac-medium.onnx" ]; then
    curl -sL --retry 3 -o "$DATA/models/piper/en_US-lessac-medium.onnx" \
        https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/medium/en_US-lessac-medium.onnx
    curl -sL --retry 3 -o "$DATA/models/piper/en_US-lessac-medium.onnx.json" \
        https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json
fi
.venv/bin/python -c "from faster_whisper import WhisperModel; WhisperModel('small.en', device='cpu', compute_type='int8')"

echo "==> push-to-talk keybind: Super+Z (GNOME)"
chmod +x kalyani-ptt.sh
if [ "${XDG_CURRENT_DESKTOP:-}" = "GNOME" ] || command -v gsettings >/dev/null; then
    KB=/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/kalyani/
    gsettings set org.gnome.settings-daemon.plugins.media-keys custom-keybindings "['$KB']"
    gsettings set "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:$KB" name 'kalyani talk'
    gsettings set "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:$KB" binding '<Super>z'
    gsettings set "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:$KB" command "$REPO/kalyani-ptt.sh"
    echo "    bound Super+Z -> $REPO/kalyani-ptt.sh"
else
    echo "    not GNOME: bind '$REPO/kalyani-ptt.sh' to a key in your WM, or use the HUD hold button"
fi

echo "==> systemd user service"
mkdir -p "$HOME/.config/systemd/user" "$HOME/.config/kalyani"
cp kalyani.service "$HOME/.config/systemd/user/kalyani.service"
sed -i "s|/home/j/kalyaani|$REPO|g" "$HOME/.config/systemd/user/kalyani.service"
if [ ! -f "$HOME/.config/kalyani/env" ]; then
    echo '# ANTHROPIC_API_KEY=sk-ant-...   (optional: enables the cloud backend)' > "$HOME/.config/kalyani/env"
fi
chmod 600 "$HOME/.config/kalyani/env" 2>/dev/null || true
systemctl --user daemon-reload
systemctl --user enable kalyani.service
systemctl --user restart kalyani.service

echo
echo "==> kalyani installed and running"
echo "    Talk: press Super+Z, speak, press Super+Z again (or hold the HUD button)"
echo "    HUD: bottom-right overlay (state / what you said / last command / reply)"
echo "    Test without mic: .venv/bin/python -m kalyani.daemon --once \"list the 3 biggest folders in my home\" --speak"
echo "    Logs: journalctl --user -u kalyani -f   |   session log: $DATA/logs/"
echo "    Full guide: $REPO/HOWTO.md"

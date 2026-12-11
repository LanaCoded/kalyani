#!/bin/sh
# kalyani installer (idempotent). Run from the repo root: ./install.sh
set -e
cd "$(dirname "$0")"
REPO="$(pwd)"
DATA="$HOME/.local/share/kalyani"

echo "==> system packages"
if command -v sudo >/dev/null; then
    sudo pacman -S --needed --noconfirm pipewire pipewire-pulse pipewire-alsa \
        espeak-ng python-pip git base-devel curl uv >/dev/null
fi

echo "==> python venv + deps"
if [ ! -x .venv/bin/python ]; then
    uv venv --python 3.12 .venv
fi
uv pip install --python .venv/bin/python -r requirements.txt

echo "==> models"
mkdir -p "$DATA/models/piper"
if [ ! -s "$DATA/models/piper/en_US-lessac-medium.onnx" ]; then
    curl -sL --retry 3 -o "$DATA/models/piper/en_US-lessac-medium.onnx" \
        https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/medium/en_US-lessac-medium.onnx
    curl -sL --retry 3 -o "$DATA/models/piper/en_US-lessac-medium.onnx.json" \
        https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json
fi
.venv/bin/python -c "from faster_whisper import WhisperModel; WhisperModel('small.en', device='cpu', compute_type='int8')"

echo "==> push-to-talk keybind (GNOME): Super+V toggles talk"
chmod +x kalyani-ptt.sh
KB=/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/kalyani/
gsettings set org.gnome.settings-daemon.plugins.media-keys custom-keybindings "['$KB']"
gsettings set "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:$KB" name 'kalyani talk'
gsettings set "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:$KB" binding '<Super>v'
gsettings set "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:$KB" command "$REPO/kalyani-ptt.sh"

echo "==> systemd user service"
mkdir -p "$HOME/.config/systemd/user"
cp kalyani.service "$HOME/.config/systemd/user/kalyani.service"
sed -i "s|/home/j/kalyaani|$REPO|g" "$HOME/.config/systemd/user/kalyani.service"
mkdir -p "$HOME/.config/kalyani"
[ -f "$HOME/.config/kalyani/env" ] || echo '# ANTHROPIC_API_KEY=sk-ant-...' > "$HOME/.config/kalyani/env"
chmod 600 "$HOME/.config/kalyani/env" 2>/dev/null || true
systemctl --user daemon-reload
systemctl --user enable kalyani.service

echo "==> done. Start now with: systemctl --user start kalyani"
echo "    Logs: journalctl --user -u kalyani -f  |  session log: $DATA/logs/"

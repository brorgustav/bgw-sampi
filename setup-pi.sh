#!/bin/sh
set -eu
cd "$(dirname "$0")"
case "$*" in
    "") ;;
    "--audio auto"|"--audio hdmi"|"--audio system") python3 audio_settings.py sampi-audio "$2" ;;
    *) echo "Usage: bash setup-pi.sh [--audio auto|system|hdmi]" >&2; exit 2 ;;
esac
sudo apt-get update
sudo apt-get install -y git python3-venv python3-gpiozero python3-rtmidi python3-numpy libportaudio2 alsa-utils
prepare_venv() {
    python3 -m venv --system-site-packages .venv &&
        .venv/bin/python -m pip --version
}

if [ -e .venv ] || [ -L .venv ]; then
    if [ -L .venv ] || [ ! -x .venv/bin/python3 ] || ! prepare_venv; then
        backup=".venv-backup-$(date +%s)"
        while [ -e "$backup" ] || [ -L "$backup" ]; do
            backup="$backup-1"
        done
        echo "Saving unusable .venv as $backup and rebuilding it for this Pi."
        mv -T .venv "$backup"
        prepare_venv
    fi
else
    prepare_venv
fi
.venv/bin/python -m pip install sounddevice mido
.venv/bin/python -m unittest -v
sh diagnose.sh
sh install-commands.sh

#!/bin/sh
set -eu
cd "$(dirname "$0")"
ble=off
lcd=off
while [ "$#" -gt 0 ]; do
    case "$1:${2:-}" in
        --audio:auto|--audio:hdmi|--audio:system|--audio:usb|--audio:i2s) python3 audio_settings.py sampi-audio "$2" ;;
        --lcd:crowpi2) lcd=crowpi2 ;;
        --ble:native|--ble:peripheral|--ble:bridge|--ble:off) ble=$2 ;;
        *) echo "Usage: bash setup-pi.sh [--audio auto|system|hdmi|usb|i2s] [--ble native|bridge|peripheral|off] [--lcd crowpi2]" >&2; exit 2 ;;
    esac
    shift 2
done
sudo apt-get update
sudo apt-get install -y git python3-venv python3-gpiozero python3-rtmidi python3-evdev python3-numpy libportaudio2 alsa-utils pulseaudio-utils
if [ "$ble" != off ]; then
    sudo apt-get install -y bluez
    sudo systemctl enable --now bluetooth.service
    bluetoothctl list || echo 'Check your Bluetooth adapter with sampi-ble status.'
fi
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
# Keep mock devices and test banks independent of the installed user's settings.
(
    test_home=$(mktemp -d)
    trap 'rm -rf -- "$test_home"' EXIT
    HOME="$test_home" .venv/bin/python -m unittest -v
)
if [ "$lcd" = crowpi2 ]; then
    .venv/bin/python -m pip install RPLCD smbus2
fi
if [ "$ble" = peripheral ]; then
    sudo apt-get install -y python3-dbus python3-gi
    .venv/bin/python -m pip install --no-deps bluezero
fi
if [ "$ble" = bridge ]; then
    command -v gatttool || echo 'Missing gatttool. Native Bluetooth remains available.'
fi
sh diagnose.sh
sh install-commands.sh

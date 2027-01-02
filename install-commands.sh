#!/bin/sh
set -eu
cd "$(dirname "$0")"
bin="$HOME/.local/bin"
mkdir -p "$bin"
chmod +x sampi-launch sampi-update
for cmd in sampi sampi-instrument sampi-kit sampi-backup sampi-quit sampti-quit sampi-benchmark sampi-midimon sampi-gamepad sampi-doctor sampi-rgb-test sampi-buttons-test sampi-joystick-calibrate sampi-lcd-test sampi-config sampi-ble sampi-a2dp sampi-demo sampi-demo-full sampi-volume sampi-audio sampi-audio-reset sampi-update; do
    target="$PWD/sampi-launch"
    if [ "$cmd" = sampi-update ]; then target="$PWD/sampi-update"; fi
    dest="$bin/$cmd"
    if [ -e "$dest" ] || [ -L "$dest" ]; then
        if [ ! -L "$dest" ] || [ ! "$dest" -ef "$target" ]; then
            echo "Cannot replace unrelated command $dest" >&2
            exit 1
        fi
    else
        ln -s "$target" "$dest"
    fi
done
echo "Installed sampi, sampi-instrument, sampi-kit, sampi-backup, sampi-quit, sampti-quit, sampi-benchmark, sampi-midimon, sampi-gamepad, sampi-doctor, sampi-rgb-test, sampi-buttons-test, sampi-joystick-calibrate, sampi-lcd-test, sampi-config, sampi-ble, sampi-a2dp, sampi-demo, sampi-demo-full, sampi-volume, sampi-audio, sampi-audio-reset and sampi-update in $bin"
case ":$PATH:" in
    *":$bin:"*) ;;
    *) echo 'For this terminal run: export PATH="$HOME/.local/bin:$PATH"' ;;
esac

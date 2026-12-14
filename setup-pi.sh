#!/bin/sh
set -eu
cd "$(dirname "$0")"
sudo apt-get update
sudo apt-get install -y python3-venv python3-gpiozero python3-rtmidi python3-numpy libportaudio2 alsa-utils
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install sounddevice mido
.venv/bin/python -m unittest -v
sh diagnose.sh

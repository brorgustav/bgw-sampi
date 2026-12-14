#!/bin/sh
cd "$(dirname "$0")" || exit 1
cat /proc/device-tree/model
echo
cat /etc/os-release
uname -m
arecord -l
aplay -l
amidi -l
.venv/bin/python sampler.py --list

#!/usr/bin/env bash
# Optional Pi-only setup. Keep the hardware writer separate from the user checkout.
set -euo pipefail
cd "$(dirname "$0")"
if [[ $EUID == 0 ]]; then
    echo 'Run as your regular Pi user. The installer calls sudo when needed.' >&2
    exit 1
fi
if ! grep -aq 'Raspberry Pi' /proc/device-tree/model; then
    echo 'This installer requires a Raspberry Pi.' >&2
    exit 1
fi
if grep -aq 'Raspberry Pi 5' /proc/device-tree/model; then
    echo 'This GPIO 12 PWM driver does not support Pi 5.' >&2
    exit 1
fi
elevate=(sudo)
if [[ ${2:-} == --non-interactive ]]; then
    elevate+=(-n)
fi
dir=/opt/sampi-rgb
if [[ ${1:-} == --packages-ready || ${1:-} == --check ]] &&
   cmp -s rgb_driver.py "$dir/rgb_driver.py" &&
   cmp -s sampi-rgb@.service /etc/systemd/system/sampi-rgb@.service &&
   cmp -s sampi-rgb.socket /etc/systemd/system/sampi-rgb.socket &&
   grep -Fxq "SocketUser=$(id -u)" /etc/systemd/system/sampi-rgb.socket.d/user.conf &&
   systemctl is-enabled --quiet sampi-rgb.socket &&
   systemctl is-active --quiet sampi-rgb.socket &&
   "$dir/venv/bin/python" -I -c 'from rpi_ws281x import PixelStrip'; then
    echo 'RGB helper already installed and active.'
    exit 0
fi
if [[ ${1:-} == --check ]]; then
    exit 1
fi
if [[ ${1:-} != --packages-ready ]]; then
    "${elevate[@]}" apt-get update
    "${elevate[@]}" apt-get install -y python3-venv python3-dev build-essential swig
fi
"${elevate[@]}" install -d -o root -g root -m 755 "$dir"
"${elevate[@]}" /usr/bin/python3 -I -m venv "$dir/venv"
"${elevate[@]}" "$dir/venv/bin/python" -I -m pip install --isolated 'rpi-ws281x==5.0.0'
"${elevate[@]}" "$dir/venv/bin/python" -I -c 'from rpi_ws281x import PixelStrip'
"${elevate[@]}" install -m 644 rgb_driver.py "$dir/rgb_driver.py"
"${elevate[@]}" install -m 644 sampi-rgb@.service /etc/systemd/system/
"${elevate[@]}" install -m 644 sampi-rgb.socket /etc/systemd/system/
"${elevate[@]}" install -d -m 755 /etc/systemd/system/sampi-rgb.socket.d
printf '[Socket]\nSocketUser=%s\n' "$(id -u)" | "${elevate[@]}" tee /etc/systemd/system/sampi-rgb.socket.d/user.conf >/dev/null
"${elevate[@]}" systemctl daemon-reload
"${elevate[@]}" systemctl enable sampi-rgb.socket
"${elevate[@]}" systemctl restart sampi-rgb.socket
echo 'RGB writer installed. Run sampi-rgb-test, then enable RGB in sampi-config.'

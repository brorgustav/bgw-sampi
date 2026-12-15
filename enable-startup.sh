#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
if [[ $EUID == 0 || ! -x .venv/bin/python ]]; then
    echo "Run bash setup-pi.sh first, then run this script as your regular Pi user." >&2
    exit 1
fi
if [[ ! . -ef "$HOME/bgw-sampi" ]]; then
    echo 'The service expects the project in ~/bgw-sampi.' >&2
    exit 1
fi

if [[ ! -e sampi.env ]]; then
    printf '%s\n' 'OPTIONS="--bank --sync --midi auto"' > sampi.env
else
    echo "Keeping existing settings in sampi.env"
fi

install -Dm644 sampi.service "$HOME/.config/systemd/user/sampi.service"
systemctl --user daemon-reload
loginctl enable-linger "$USER"
systemctl --user enable sampi.service
systemctl --user restart sampi.service
sleep 3
if ! systemctl --user is-active --quiet sampi.service; then
    journalctl --user -u sampi.service -n 25 --no-pager
    exit 1
fi
echo "Sampi is running. Play a note to test your audio setup."

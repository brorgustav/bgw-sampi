#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
if [[ $EUID == 0 || ! -x .venv/bin/python ]]; then
    echo "Run bash setup-pi.sh first, then run this script as your regular Pi user." >&2
    exit 1
fi
if [[ ! . -ef "$HOME/bgw-samplepi" ]]; then
    echo 'The service expects the project in ~/bgw-samplepi.' >&2
    exit 1
fi

if [[ ! -e samplepi.env ]]; then
    printf '%s\n' 'OPTIONS="--bank --sync --midi auto"' > samplepi.env
else
    echo "Keeping existing settings in samplepi.env"
fi

install -Dm644 samplepi.service "$HOME/.config/systemd/user/samplepi.service"
systemctl --user daemon-reload
loginctl enable-linger "$USER"
systemctl --user enable samplepi.service
systemctl --user restart samplepi.service
sleep 3
if ! systemctl --user is-active --quiet samplepi.service; then
    journalctl --user -u samplepi.service -n 25 --no-pager
    exit 1
fi
echo "SamplePi is running. Play a note to test your audio setup."

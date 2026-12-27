#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
mode=${1:-headless}
marker="$HOME/.config/sampi/tty1"
defer=false
if [[ ${2:-} == --next-boot ]]; then
    defer=true
elif [[ $# -gt 1 ]]; then
    echo "Expected --next-boot" >&2
    exit 2
fi
case "$mode" in
    status)
        if systemctl --user is-enabled --quiet sampi.service 2>/dev/null; then
            echo headless
        elif [[ -f $marker ]]; then
            echo tui
        else
            echo console
        fi
        exit 0 ;;
    tui|headless|console) ;;
    *) echo "Usage: bash enable-startup.sh [tui|headless|console|status]" >&2; exit 2 ;;
esac
if [[ $EUID == 0 ]]; then
    echo "Run this as your regular Pi user." >&2
    exit 1
fi
if [[ $mode != console && ! -x .venv/bin/python ]]; then
    echo "Run bash setup-pi.sh first." >&2
    exit 1
fi
if [[ $mode == tui ]]; then
    SHELL=${SHELL:-/bin/bash}
    if [[ ${SHELL##*/} != bash || ! -x $HOME/.local/bin/sampi ]]; then
        echo 'TUI startup needs Bash and the installed sampi command.' >&2
        exit 1
    fi
    # Bash uses only the first readable login file. Preserve its contents.
    profile="$HOME/.profile"
    for candidate in "$HOME/.bash_profile" "$HOME/.bash_login"; do
        if [[ -r $candidate ]]; then
            profile=$candidate
            break
        fi
    done
    mkdir -p "$HOME/.config/sampi"
    if ! grep -Fxq '# Sampi local console startup' "$profile" 2>/dev/null; then
        if [[ -f $profile && ! -e $profile.before-sampi ]]; then
            cp -p "$profile" "$profile.before-sampi"
        fi
        cat >> "$profile" <<'HOOK'

# Sampi local console startup
if [ -f "$HOME/.config/sampi/tty1" ] && [ -z "${SSH_CONNECTION:-}" ] &&
   [ -t 0 ] && [ "$(tty)" = /dev/tty1 ] && [ -x "$HOME/.local/bin/sampi" ]; then
    if ! systemctl --user is-active --quiet sampi.service; then
        SAMPI_TTY_BOOT=1 flock -n "$HOME/.config/sampi/tty1.lock" "$HOME/.local/bin/sampi" ||
            echo 'Sampi exited or is already running. Returning to the console.'
    fi
fi
HOOK
    fi
fi
if [[ $mode != headless ]]; then
    state=$(systemctl --user show sampi.service -p LoadState --value) || {
        [[ $state == not-found ]] || exit 1
    }
    if [[ $state != not-found ]]; then
        if $defer; then
            systemctl --user disable sampi.service
        else
            systemctl --user disable --now sampi.service
        fi
    fi
    if [[ $mode == tui ]]; then
        touch "$marker"
        echo 'Sampi will open on the next local tty1 login. Boot directly with console autologin.'
    else
        rm -f -- "$marker"
        echo 'Normal console selected. Quit any open Sampi terminal with Q.'
    fi
    exit 0
fi

if [[ ! . -ef "$HOME/bgw-sampi" ]]; then
    echo 'The service expects the project in ~/bgw-sampi.' >&2
    exit 1
fi
mkdir -p "$HOME/.config/sampi"
exec 9>>"$HOME/.config/sampi/tty1.lock"
if ! $defer && ! flock -n 9; then
    echo 'Save and quit the Sampi TUI with Q before enabling headless mode.' >&2
    exit 1
fi

if [[ ! -e sampi.env ]]; then
    if [[ ${SAMPI_MIDI_ROUTE:-default} == default ]]; then
        printf '%s\n' 'OPTIONS="--bank --sync --midi auto"' > sampi.env
    else
        # The sampler reads the selected route from saved user settings.
        printf '%s\n' 'OPTIONS="--bank --sync"' > sampi.env
    fi
else
    echo "Keeping existing settings in sampi.env"
fi

unit="$HOME/.config/systemd/user/sampi.service"
if [[ -f $unit && ! -e $unit.before-sampi ]] && ! cmp -s sampi.service "$unit"; then
    cp -p "$unit" "$unit.before-sampi"
fi
install -Dm644 sampi.service "$unit"
systemctl --user daemon-reload
if $defer; then
    loginctl --no-ask-password enable-linger "$(id -un)"
else
    loginctl enable-linger "$(id -un)"
fi
systemctl --user enable sampi.service
rm -f -- "$marker"
if $defer; then
    echo "Headless service enabled for next boot."
    exit 0
fi
systemctl --user restart sampi.service
sleep 3
if ! systemctl --user is-active --quiet sampi.service; then
    journalctl --user -u sampi.service -n 25 --no-pager
    exit 1
fi
echo "Sampi is running. Play a note to test your audio setup."

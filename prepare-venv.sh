#!/bin/sh
set -eu
cd "$(dirname "$0")"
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

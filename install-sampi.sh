#!/usr/bin/env bash
set -euo pipefail
if (( EUID == 0 )); then echo 'Run as the sampler user.' >&2; exit 1; fi
dest="$HOME/bgw-sampi"
if [[ -e "$dest" || -L "$dest" ]]; then
    echo 'Existing install found. Use sampi-update or run setup-pi.sh in the checkout.' >&2
    exit 1
fi
if ! command -v git >/dev/null; then
    sudo apt-get update
    sudo apt-get install -y git
fi
git clone --branch development https://github.com/brorgustav/bgw-sampi.git "$dest"
cd "$dest"
if (( $# == 0 )); then set -- --wizard --preset auto; fi
exec bash setup-pi.sh "$@"

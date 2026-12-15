#!/bin/sh
set -eu
cd "$(dirname "$0")"
bin="$HOME/.local/bin"
mkdir -p "$bin"
chmod +x sampi-launch
for cmd in sampi-demo sampi-demo-full; do
    dest="$bin/$cmd"
    if [ -e "$dest" ] || [ -L "$dest" ]; then
        if [ "$(readlink "$dest" || true)" != "$PWD/sampi-launch" ]; then
            echo "Cannot replace unrelated command $dest" >&2
            exit 1
        fi
    else
        ln -s "$PWD/sampi-launch" "$dest"
    fi
done
echo "Installed sampi-demo and sampi-demo-full in $bin"
case ":$PATH:" in
    *":$bin:"*) ;;
    *) echo 'For this terminal run: export PATH="$HOME/.local/bin:$PATH"' ;;
esac

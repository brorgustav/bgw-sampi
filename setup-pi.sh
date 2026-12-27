#!/bin/sh
set -eu
cd "$(dirname "$0")"
# Check the branch after checkout so even older updaters get the fast path.
if [ "${SAMPI_UPDATE:-}" = 1 ] && [ "$(git branch --show-current)" = development ]; then
    export SAMPI_UPDATE=development
fi
exec python3 pi_setup.py "$@"

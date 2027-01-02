#!/bin/bash
cd "$(dirname "$0")" || exit 1
if [ "${1:-}" = --instrument ]; then
    shift
    exec .venv/bin/python instrument.py "$@"
fi
exec .venv/bin/python sampler.py --gui "$@"

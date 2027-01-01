#!/bin/sh
cd "$(dirname "$0")" || exit 1
[ -f venv/ready.txt ] || { python3 -m venv venv && venv/bin/pip install -q -r requirements.txt && touch venv/ready.txt; } || exit 1
exec venv/bin/python app.py "$@"

#!/bin/sh
cd "$(dirname "$0")" || exit 1
PY=""
for v in python3.12 python3.13 python3.14 python3.11 python3.10; do
  if command -v "$v" >/dev/null 2>&1; then PY="$v"; break; fi
done
if [ -z "$PY" ]; then
  echo "DeadAir needs Python 3.10 to 3.14. Python 3.15 and newer do not work yet."
  exit 1
fi
if [ -x venv/bin/python ] && ! venv/bin/python -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,14) else 1)" >/dev/null 2>&1; then
  rm -rf venv
fi
[ -f venv/ready.txt ] || { "$PY" -m venv venv && venv/bin/pip install -q -r requirements.txt && touch venv/ready.txt; } || exit 1
exec venv/bin/python app.py "$@"

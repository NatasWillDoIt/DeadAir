#!/bin/sh
set -u
cd "$(dirname "$0")" || exit 1

# ---------- 1. Find a Python 3.10 to 3.14 ----------
ok_ver() {
  "$1" -c 'import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,14) else 1)' >/dev/null 2>&1
}
PY=""
for c in python3.12 python3.13 python3.14 python3.11 python3.10 python3 python; do
  if command -v "$c" >/dev/null 2>&1 && ok_ver "$c"; then PY="$c"; break; fi
done

# ---------- 2. No good Python: install Python 3.12 for this user ----------
if [ -z "$PY" ]; then
  echo "DeadAir needs Python 3.10 to 3.14. No good Python was found. Trying to install Python 3.12..."
  UV=""
  for u in "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv" "$(command -v uv 2>/dev/null || true)"; do
    [ -n "$u" ] && [ -x "$u" ] && { UV="$u"; break; }
  done
  if [ -z "$UV" ] && command -v curl >/dev/null 2>&1; then
    echo "Downloading uv (a small Python installer)..."
    curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null 2>&1
    for u in "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv"; do
      [ -x "$u" ] && { UV="$u"; break; }
    done
  fi
  if [ -n "$UV" ]; then
    "$UV" python install 3.12 >/dev/null 2>&1
    p=$("$UV" python find 3.12 2>/dev/null || true)
    if [ -n "$p" ] && ok_ver "$p"; then PY="$p"; fi
  fi
fi
if [ -z "$PY" ] && command -v brew >/dev/null 2>&1; then
  brew install python@3.12 >/dev/null 2>&1
  p="$(brew --prefix python@3.12 2>/dev/null)/bin/python3.12"
  [ -x "$p" ] && ok_ver "$p" && PY="$p"
fi
if [ -z "$PY" ] && command -v apt-get >/dev/null 2>&1; then
  sudo apt-get update >/dev/null 2>&1 && sudo apt-get install -y python3 python3-venv python3-pip >/dev/null 2>&1
  command -v python3 >/dev/null 2>&1 && ok_ver python3 && PY=python3
fi
if [ -z "$PY" ] && command -v dnf >/dev/null 2>&1; then
  sudo dnf install -y python3 python3-pip >/dev/null 2>&1
  command -v python3 >/dev/null 2>&1 && ok_ver python3 && PY=python3
fi
if [ -z "$PY" ] && command -v pacman >/dev/null 2>&1; then
  sudo pacman -Sy --noconfirm python >/dev/null 2>&1
  command -v python3 >/dev/null 2>&1 && ok_ver python3 && PY=python3
fi
if [ -z "$PY" ]; then
  echo "Python 3.10 to 3.14 could not be installed automatically."
  echo "Install Python 3.12 by hand, then run ./start.sh again."
  exit 1
fi
echo "Using Python: $PY"

# ---------- 3. Check the venv ----------
if [ -x venv/bin/python ] && ! ok_ver venv/bin/python; then
  rm -rf venv
fi
if [ ! -f venv/ready.txt ]; then
  echo "Setting up DeadAir. This happens once and takes a few minutes."
  if [ ! -x venv/bin/python ]; then
    "$PY" -m venv venv || exit 1
  fi
  venv/bin/python -m pip install -q --upgrade pip || true
  venv/bin/python -m pip install -q --prefer-binary -r requirements.txt || {
    echo "Setup didn't finish. Check your internet connection and run ./start.sh again."
    exit 1
  }
  touch venv/ready.txt
fi
# Deno is optional (needed only for YouTube links). Do not stop if it fails.
if [ ! -x venv/bin/deno ]; then
  venv/bin/python -m pip install -q --prefer-binary deno >/dev/null 2>&1 || true
fi
exec venv/bin/python app.py "$@"

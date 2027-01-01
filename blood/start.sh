#!/bin/sh
# Start the Blood version of DeadAir (cut the dead air out of a video).
# Usage: ./start.sh video.mp4 [--shape 9:16|1:1|16:9] [--style NAME] [--gap S] [--max-len S] [--out DIR]
set -eu
cd "$(dirname "$0")"

if ! command -v blood >/dev/null 2>&1; then
  if [ -x "$HOME/.blood/bin/blood" ]; then
    PATH="$HOME/.blood/bin:$PATH"
    export PATH
  else
    echo "Blood 0.0.29 is not installed."
    echo "Install it with: curl -fsSL https://raw.githubusercontent.com/anomalyco/blood/HEAD/tools/install/install.sh | sh"
    exit 1
  fi
fi

if ! command -v clang >/dev/null 2>&1 && [ -z "${BLOOD_CC:-}" ]; then
  echo "Clang 16 or newer is needed to build Blood programs."
  echo "Install Clang (for example: sudo apt install clang lld), then run ./start.sh again."
  exit 1
fi

if [ ! -x ./bdead ] || [ main.blood -nt ./bdead ] || [ package.blood -nt ./bdead ]; then
  echo "Getting the deadair_core library (needs internet the first time)..."
  blood pkg fetch
  blood build
fi

exec ./bdead "$@"

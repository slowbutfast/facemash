#!/bin/bash
# facecast installer for macOS. Double-click (first time: right-click > Open), or run:
#   bash install_mac.command
set -e
cd "$(dirname "$0")"
echo "== facecast installer =="

# 1. a Python that has wheels for every dependency (3.11 - 3.13). macOS's built-in 3.9 is too old.
PY=""
for c in python3.12 python3.13 python3.11 \
         /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.11 \
         /usr/local/bin/python3.12 /usr/local/bin/python3.13 /usr/local/bin/python3.11 \
         /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 \
         /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 \
         /Library/Frameworks/Python.framework/Versions/3.11/bin/python3; do
  if command -v "$c" >/dev/null 2>&1; then PY="$(command -v "$c")"; break; fi
done
if [ -z "$PY" ]; then
  echo ""
  echo "Python 3.12 is needed (macOS's built-in python3 is too old)."
  echo "Opening the download page: install 'Python 3.12.x macOS 64-bit universal2 installer',"
  echo "then run this installer again."
  open "https://www.python.org/downloads/macos/"
  exit 1
fi
echo "using $PY ($("$PY" --version))"

# 2. compiler for one small C extension
if ! xcode-select -p >/dev/null 2>&1; then
  echo "Installing Apple command line tools (a window will pop up). Run this installer again when it finishes."
  xcode-select --install || true
  exit 1
fi

# 3. private environment + packages
[ -d .venv ] || "$PY" -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip wheel >/dev/null
python -m pip install -r requirements.txt

# 4. 3DDFA_V2: clone + patch + build + self-test
python setup_3ddfa.py
echo ""
echo "== installed. Double-click start_mac.command to scan. =="

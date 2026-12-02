#!/bin/bash
# Start scanning + open the live 3D viewer. Double-click, or: bash start_mac.command
# The first time, macOS asks to let Terminal use the camera: click Allow (then restart this).
cd "$(dirname "$0")"
if [ ! -d .venv ]; then echo "Run install_mac.command first."; exit 1; fi
source .venv/bin/activate
python viewer/serve.py --open &
VIEWER=$!
trap "kill $VIEWER 2>/dev/null" EXIT
python run.py "$@"

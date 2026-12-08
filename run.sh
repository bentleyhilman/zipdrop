#!/bin/bash
# ZipDrop supervisor — restarts the server if it ever exits.
cd "$(dirname "$0")"
export ZD_PORT=8465
export ZD_DATA="$HOME/Desktop/zipdrop-data"
export PYTHONPATH="$HOME/Desktop/zipdrop-server/pylibs"
mkdir -p "$HOME/Desktop/zipdrop-data"
ulimit -n 8192
while true; do
  python3 server/zipdrop_server.py >> "$HOME/Desktop/zipdrop-data/server.log" 2>&1
  sleep 5
done

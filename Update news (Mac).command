#!/bin/bash
cd "$(dirname "$0")"
echo "Fetching the latest news..."
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed. Install it from https://www.python.org/downloads/ and try again."
  read -n 1 -s -r -p "Press any key to close"; exit 1
fi
if python3 build.py; then
  open site/index.html
else
  echo
  echo "The update failed. Copy the lines above and send them to Claude."
  read -n 1 -s -r -p "Press any key to close"
fi

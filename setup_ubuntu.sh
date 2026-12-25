#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

sudo apt update
sudo apt install -y python3-venv python3-pip ffmpeg

python3 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip wheel
python -m pip install -r requirements.txt

echo
echo "Setup complete."
echo "Run the app with:"
echo "  source venv/bin/activate"
echo "  streamlit run app/main.py"

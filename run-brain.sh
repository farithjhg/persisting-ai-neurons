#!/usr/bin/env bash
set -euo pipefail

BRAIN_NAME="${BRAIN_NAME:-my-brain}"
BRAIN_DIRECTORY="${BRAIN_DIRECTORY:-./brain/$BRAIN_NAME}"
BIND_ADDRESS="${BIND_ADDRESS:-127.0.0.1}"
PORT="${PORT:-8000}"
LOCK_TIMEOUT="${LOCK_TIMEOUT:-2}"
REQUEST_TIMEOUT="${REQUEST_TIMEOUT:-5}"
PYTHON_EXECUTABLE="${PYTHON_EXECUTABLE:-}"

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

if [[ -z "$PYTHON_EXECUTABLE" ]]; then
    if [[ -x .venv/bin/python ]]; then
        PYTHON_EXECUTABLE="./.venv/bin/python"
    elif [[ -x .venv/Scripts/python.exe ]]; then
        PYTHON_EXECUTABLE="./.venv/Scripts/python.exe"
    else
        PYTHON_EXECUTABLE="python3"
    fi
fi

exec "$PYTHON_EXECUTABLE" -c '
import os
import sys
from dotenv import load_dotenv
from neurons.server import main

load_dotenv(".env", override=False)
for token_name in ("NEURONS_BRAIN_TOKEN", "NEURONS_ADMIN_TOKEN"):
    if not os.environ.get(token_name):
        sys.exit("Set " + token_name + " in the environment or .env before starting the server.")
sys.exit(main())
' \
    --brain "$BRAIN_DIRECTORY" \
    --name "$BRAIN_NAME" \
    --host "$BIND_ADDRESS" \
    --port "$PORT" \
    --lock-timeout "$LOCK_TIMEOUT" \
    --request-timeout "$REQUEST_TIMEOUT"
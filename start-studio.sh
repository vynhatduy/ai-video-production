#!/bin/sh
# 1-click launcher for AI Video Production Web Studio (Linux / macOS / WSL).
# Usage: ./start-studio.sh [path/to/project.json|sequence-state.json] [--port 8080] [--no-browser]
SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
if [ -x "$SCRIPT_DIR/.venv/bin/python" ]; then
    PYTHON="$SCRIPT_DIR/.venv/bin/python"
else
    PYTHON="python3"
fi
exec "$PYTHON" "$SCRIPT_DIR/scripts/launch_studio.py" "$@"

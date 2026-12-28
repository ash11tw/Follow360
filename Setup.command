#!/bin/bash
set -e
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if [ -x .venv/bin/python ]; then
  .venv/bin/python -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else "Use a Python 3.12 environment. Move the old .venv aside before retrying.")'
elif command -v python3.12 >/dev/null; then
  python3.12 -m venv .venv
else
  echo "Install Python 3.12 from python.org or run brew install python@3.12, then retry."
  exit 1
fi
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
.venv/bin/python - <<'PY'
import json
from pathlib import Path
import av
from follow360.server import serve
av.Codec("libx264", "w")
av.Codec("aac", "w")
try:
    import tkinter
except ImportError:
    print("For mouse selection install Tk for Python 3.12, for example brew install python-tk@3.12. CLI box selection works without Tk.")
folder = Path.home() / "Movies/Follow360"
folder.mkdir(exist_ok=True,parents=True)
app = Path.cwd()
config = {"mcpServers":{"follow360":{"command":str(app/".venv/bin/python"),
    "args":[str(app/"mcp_start.py"),str(folder)]}}}
settings = app / "mcp-config.json"
if settings.is_symlink() or settings.exists():
    print("Keeping existing MCP settings. Check the paths if you moved the project.")
else:
    with settings.open("x") as f:
        json.dump(config, f, indent=2)
print("Ready. Open Follow360.command or configure your local MCP client with",app/"mcp-config.json")
PY

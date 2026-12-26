#!/bin/bash
set -e
cd "$(dirname "$0")"
py=.venv/bin/python
if [ ! -x "$py" ]; then echo 'Run Setup.command first.'; exit 1; fi
"$py" - <<'PY'
import os
from pathlib import Path
import cv2
from datetime import datetime
from follow360.recording049 import recreate
cv2.setNumThreads(3)
output=Path.cwd().parent / "Exports"
output.mkdir(exist_ok=True)
target=output/datetime.now().strftime("Stabilized-049-%Y%m%d-%H%M%S.mp4")
media=Path(os.environ.get("FOLLOW360_MEDIA", Path.home() / "Movies/Follow360"))
if not any(media.glob("VID_*_00_*.insv")):
    import subprocess
    selected=subprocess.check_output(["osascript", "-e", 'POSIX path of (choose folder with prompt "Select the original X3 camera folder")'],text=True)
    media=Path(selected.strip())
recreate(media,target,lambda s,n,m:print(f"{s} {n}/{m}",flush=True))
print("Saved",target)
PY

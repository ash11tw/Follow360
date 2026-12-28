# Follow360

**Keep routine video work local to reduce token use.** Let Follow360 decode, stitch, stabilize, track, render and summarize. Use AI for decisions such as resolving a crossing, choosing framing or planning a difficult shot. Do not send a recording, per-frame images, coordinates or progress logs to a model for routine tracking.

For edits, read the [shared tracking instructions](.agents/skills/follow360-tracking/SKILL.md) once. MCP exposes the same instructions through `tracking_guide()`. See [the user guide](GUIDE.md) for commands and examples. Follow the user's chosen subject. Consult untracked `subject.local.md` only on explicit request. Preserve originals and prior edits.

For development, keep media, personal profiles, model weights, paths and recording presets out of commits and packages. Run `.venv/bin/python test_follow360.py`. Keep the Mac picker, CLI, MCP, shared instructions and the ZIP allowlist in `share.py` in sync.

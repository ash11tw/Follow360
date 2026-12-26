# Working on Follow360

For snowboard tracking, read the [Follow360 tracking skill](.agents/skills/follow360-tracking/SKILL.md) before choosing a tracker. With MCP, call `tracking_guide` for the same instructions. The guide contains the rider cues, the approved 049 workflow, and the procedure for new recordings.

Use local code for tracking. Preserve source footage and prior exports. The preferred edit follows the rider in white pants with green horizontal stripes, even at a distance, with gyro stabilization, portrait framing and camera audio. Use balanced framing by default. Leave space for the terrain and board, especially at a distance. The hood and jacket can change. The saved 049 camera path is specific to one recording.

For code changes, keep the skill and MCP tools in sync. Run `.venv/bin/python test_follow360.py` after setup. Use `python3 share.py` to package only the source, guides, tests and saved path. Keep user media, private configuration, models and environments out of the ZIP.

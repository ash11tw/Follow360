---
name: follow360-tracking
description: Use local Follow360 tracking, stabilization and export for a selected person or object in 360 video. Reserve AI for occasional decisions about selection, identity and framing.
---

# Follow360 operating instructions

**Run the video pipeline locally.** Read this once per task. Keep full videos, frame loops, dense tracks and progress logs out of model context. No AI service or API key is required. CLI and local MCP are alternatives. Use one.

1. Confirm the requested subject and range. Use the supplied box or one clear preview. Ask for a cue only if the choice is ambiguous. Never assume an outfit or identity. Use a saved profile only on explicit request. MCP `tracking_guide(use_local_profile=true)` shares up to 4,000 characters of private notes with its client.
2. Find the source with `list_recordings` or `list_media` if necessary. Preserve originals, select a fresh output name and keep both X3 lenses together. Enable gyro stabilization for supported 29.97 fps X3 pairs with motion data. Stitched 2:1 panoramas keep their existing orientation.
3. Use `subject_preview` then `start_subject_export` with the same video, start, stabilize and shift_seam settings. Box = [left / width, top / height, box width / width, box height / height] on that preview. Pick a textured area within one subject. If split across the panorama edges, shift the seam on both calls. Use Balanced framing unless asked otherwise. Increase min_fov for more context. End is exclusive. For a small selected subject in high-resolution footage, try `distant=true` in `start_subject_export` or CLI `track --distant`. Use the same preview. Test a short crossing first. When the subject may pass behind an obstruction, set a bounded search window with MCP `reacquire=5` or CLI `--reacquire 5` (source seconds, up to 30, zero disables). This enables Distant mode. Check `recovered_gaps_seconds` and visually verify the same subject on both sides of each gap. Framing between sightings is estimated. Never report a return based solely on the tracker score.
4. Request `check_sheet=true`. Wait with `export_status(wait_seconds=20)` until done, failed or cancelled. Allow for the client's timeout. CLI equivalent is `track --check-sheet --quiet` with the required file and box arguments. Never call an AI per frame.
5. Read `stopped_early`, `tracked_until`, `needs_review`, `review_events` and `review_seconds`. Run CLI `verify` or MCP `verify_export` locally for timing, dimensions and audio presence. When visual confirmation matters, inspect the one local check sheet first. Scores measure appearance, not identity. Even a clean result can drift.
6. For uncertainty, inspect only the relevant source seconds with `review_strip` or `review_frame`. Check continuity before and after obstructions. If confident, reselect at a clear frame or use `start_reviewed_export` with sparse [seconds, yaw, pitch, horizontal FOV] keys. Keep the same stabilization and use unshifted review coordinates. Split unresolved gaps or ask the user for a decision. Never guess a replacement from color alone.
7. Report the local path, verified coverage and any uncertainty. Never describe a partial result as complete. Keep footage private unless authorized to share.

For optional face matching with a permitted single-face reference, use `start_export`. Standard stitch is the default. Compare `steady_seam=true` only on continuous original X3 exports if ripple is visible. See GUIDE.md for recovery, coordinate conversion and recording limits.

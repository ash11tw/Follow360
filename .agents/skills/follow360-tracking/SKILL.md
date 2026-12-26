---
name: follow360-tracking
description: Use Follow360 to find the Pikachu or yellow-hood snowboarder, review distant passes, stabilize and export Insta360 X3 footage, or recreate the saved 049 edit. Use when asked to track this rider, work on a new recording or repeat the preferred snowboard edit.
---

# Follow360 rider tracking

Follow the current request first. These defaults describe the example snowboarder. For another rider, replace these cues with the ones the user supplies. Use a different subject when asked. No prior chat is required.

## Recognize the rider

- The strongest cue is **white pants with green horizontal stripes**. In clear frames, check the position and spacing of the bands. A yellow Pikachu hood with black-tipped ears is helpful when visible. The rider also wears a gray helmet and goggles. Jackets change, including tan and dark teal. A red board base is a supporting clue.
- A yellow hood or jacket alone is insufficient. Watch for another yellow-and-black jacket, a bright full suit and the camera rider in a blue pattern. Confirm with another cue or uninterrupted movement from a clear view.
- Follow the same path forward and backward into distant views, across both lenses and around the panorama seam. Check before and after crossings. Keep credible tiny passes. Split when continuity breaks, flag uncertain intervals and avoid switching to somebody else.

## Choose the source and method

1. Use `list_recordings` for matched X3 pairs, newest camera timestamp first. Select the requested recording, or the newest complete pair when asked for the latest. Check `list_media` for missing mates. Keep 00 and 10 originals together. The matching 11 LRV is optional for scouting. Never edit the originals.
2. To reproduce the preferred 12-shot, approximately 118-second edit of **the original 049 pair**, call `extended_049(output="Tracked-049-v2.mp4")` with a fresh name. This saved path only fits that recording. The older `yellow_hood_reel` is a five-shot highlight from 042, 037 and 038. Use it only when requested.
3. For another recording, follow the review process below. The separate `start_export` face matcher needs a clear reference photo and visible face. Avoid using it for the masked rider. For a requested face edit on a compatible X3, choose stabilize=true, distant=true and fast=false.

## Review and render a new recording

Keep frame processing local with Python, PyAV and OpenCV. Avoid sending a video or a stream of frames to a language model. Use visual judgment on a few difficult examples when needed. The MCP tools return paths and metadata. A client needs local file access to inspect images. If it cannot see them, ask for the relevant reviewed positions or selected stills before labeling a rider.

- Use `review_strip(video, start, interval, count)` to save a local sheet of level panoramas, one row per timestamp. Start with sparse samples across the **whole** recording. Use shorter intervals around possible matches and gaps. A coarse scan can miss brief appearances. In local code use `camera_proxy(source).images(step=6)` for roughly five samples per second when available. Compare motion and color across adjacent views. Check both original lenses before ruling out tiny figures.
- Use `review_frame(video, seconds)` for a level panorama from the originals. For pixel (x, y) on that panorama, yaw = 360 × (x / width − 0.5), pitch = 180 × (0.5 − y / (height − 1)). To check a candidate, pass yaw, pitch and fov to the same tool for a portrait crop. The ordinary `stitch_preview` is in a different coordinate system.
- Make one ordered list of keyframes per continuous shot. Each keyframe is **[source seconds, yaw degrees, pitch degrees, horizontal field of view degrees]**. Center on the torso with room for the board. Use **balanced framing** by default. Leave enough terrain to see where the rider is going. Avoid enlarging a distant rider until the picture looks soft. Let the rider become smaller with distance. Use framing="original" for precise angle checks or to repeat the earlier tighter edit. A balanced review crop reports the adjusted horizontal_fov. Keep the requested angle in the keyframes to avoid applying the adjustment twice. Add points around turns, crossings and scale changes. Keep shots chronological, with at least two distinct frames each. Endpoints are inclusive.
- Call `start_reviewed_export(video, output, shots, mode="portrait")` with a new MP4 name. Example structure for the first second of 049 only, `[[[0,-76.5,-26.5,42],[0.5,-82.75,-20.5,36],[1,-84.5,-16.75,30]]]`. Always measure new angles for new footage. The program interpolates and smooths framing and zoom for every frame, compensates camera motion and levels the horizon. It needs paired 29.97 fps X3 footage with valid motion metadata. It cannot identify the rider by itself.
- Without MCP, run Python from the Follow360 folder. Use `Source(path_to_00)` from `follow360.source` and `review_frame`, `review_strip`, `export_reviewed` from `follow360.review`. For 049 use `follow360.recording049.recreate(media_folder, new_mp4_path, print)`. See README.md for setup and examples.

## Finish

Prefer a stabilized, smooth **9:16, 1080 × 1920** MP4 with original camera sound and no added music. Keep all confirmed riding, trimming absences. Use 16:9 or short highlights when requested. Keep MCP connected and poll `export_status` until done, failed or cancelled. Compare clip count, duration, dimensions and audio with the plan. Check starts, middles, ends, seams and distant sections for drift, wrong riders, sudden zooms or tilted horizons. Report any remaining uncertainties. Give a clickable file path and offer to reveal the video in Finder.

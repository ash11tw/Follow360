---
name: follow360-tracking
description: Track a user-selected person, pet, vehicle or other visible subject in Insta360 X3 or stitched 360 video with Follow360. Use for selection, reference faces, reviewed keyframes, reframing, stabilization and export.
---

# Follow360 subject tracking

## Confirm the target

Use the subject and time range specified by the user. Ask for a point, box, short description or distinguishing cue if there are several possible matches. Avoid assumptions about appearance, activity or clothing. Only use a local subject profile when explicitly requested. In MCP, `tracking_guide(use_local_profile=true)` shares this file with the requesting client. A project-aware assistant can read `subject.local.md` locally.

Use `list_recordings` for paired X3 recordings sorted by camera timestamp or `list_media` for other sources. Keep 00 and 10 originals together. Never edit the source. Prefer local analysis and a few visual checks at ambiguous moments. Avoid sending an entire recording to an AI service.

## Check the stitch first

Use the original paired lenses. Follow360 aligns the overlap and measures local brightness and tint before the tracker sees the frame. Use the built-in correction for paired X3 footage. Check exposure with corresponding low-detail regions on both sides of the join. Avoid widening the detail blend to hide a brightness step, since that can create a double outline. Check a lens crossing and a direction reversal in a continuous preview before correcting a track. Consecutive frames smooth the lens alignment. Seeking to individual frames resets that history. Measure changes in local scale through the turn to distinguish stretching from movement of the virtual camera. A double outline with the subject still centered can indicate a stitch problem. Already-stitched panoramas skip lens alignment. The automatic X3 geometry uses 191° with a symmetric radial profile. To check for scale changes, measure how nearby background features move relative to one another during turns. Check separate shots, including turns with no visible join. Keep the same profile throughout the recording. Keep lens options consistent between camera preview and face export. Manual rotations, radius or field of view bypass automatic correction.

## Choose the workflow

- **Any visible subject.** Start where the target is distinct. Use `subject_preview(video,start,stabilize)` and select a textured, stable area within one subject. Avoid surrounding objects and background. Divide left and width by preview width, top and height by preview height. Pass those four fractions as `box=[left,top,width,height]` to `start_subject_export`. Keep the same start and stabilization settings. Set an exclusive end time if needed. The tracker searches forward, including across the 360° seam. A weak match can cause drift or an early stop. Check `stopped_early` and `tracked_until`. For another pass, select a new starting frame.
- **Recognizable face.** Use `start_export` with a clear single-face photo and permission to process it. Choose distant search for small visible faces. Fast mode uses an optional matching 11 LRV proxy. A covered face may require box selection.
- **Hard cases.** On paired 29.97 fps X3 footage with valid motion data, use `review_strip` for a sequence of level panoramas and `review_frame` for original-resolution checks. Look on both sides of occlusions and crossings. Verify the same subject and trajectory. Split shots at uncertain gaps. Never assume a match from color alone.

## Reviewed camera paths

On a level panorama, yaw = 360 × (x / width − 0.5) and pitch = 180 × (0.5 − y / (height − 1)). For a strip use the coordinates within a single row. The camera-space stitch preview uses a different coordinate system.

Supply `start_reviewed_export` with one list per shot. Each row is [source seconds, yaw degrees, pitch degrees, horizontal field of view degrees]. Use two or more distinct frames per shot in increasing time order. Endpoints are inclusive. Add keyframes near turns, scale changes or seam crossings. Use the requested field of view when writing keyframes, since Balanced adjusts it once during rendering.

## Export and verify

Choose the requested aspect ratio. Default to a balanced portrait edit with original camera sound. Keep room around the subject and avoid over-enlarging distant targets. Balanced automatically eases quick changes in heading, tilt and zoom inside each shot. If the ground appears to roll on a fast turn, compare continuous exports in Balanced and Original. Measure the pan in level coordinates before applying the sensor rotations. Check that the subject remains in frame and that the top or bottom edge stays clear of the poles where possible. A stationary blurry area in one source lens may be an obstruction. Use Original to bypass turn easing and the zoom adjustment. Enable stabilization on supported X3 pairs. The default geometry corrects for the timing of each sensor row. When investigating shake, check background features across the whole turn at normal speed. Compare the same framing with and without gyro correction, and distinguish whole-view motion from a local join error. Stitched 2:1 panoramas use their existing orientation.

Choose a new MP4 filename. Keep the MCP session running and poll `export_status`. The server returns paths and metadata. Inspect the local video near the beginning, middle, end and any crossings. Verify dimensions, duration, sound and tracking. State any uncertainty or early stop and give the user a clickable file link.

For the Mac picker, CLI and Python equivalents, see README.md.

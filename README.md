# Follow360

**Choose a subject in a 360° video and export a portrait or landscape clip that follows it.** Draw a box around a person, pet, car, bike or another visible object. Follow360 tracks the selected area locally with OpenCV. You can also use a reference face or direct the camera with keyframes.

Experimental macOS project for Insta360 X3 pairs and stitched 2:1 panoramas. This independent project has no affiliation with Insta360. No footage, personal subject profile or downloaded model weights are included.

**[Read the step-by-step user guide](GUIDE.md)** · [Try a practice clip](GUIDE.md#try-it-without-a-camera) · [Instructions for AI assistants](.agents/skills/follow360-tracking/SKILL.md)

Follow360 runs the video pipeline locally without language-model calls. An assistant can make occasional decisions about selection, ambiguous crossings or framing. Request a small check sheet and read the tracking summary before asking a model to inspect anything. The [guide](GUIDE.md#use-an-ai-assistant-sparingly) explains how to do this from the picker, CLI and MCP.

## Choose a workflow

| Goal | Start here | What you need |
| --- | --- | --- |
| Follow a visible person or object | [Box selection](#select-a-subject) | A clear view of one distinctive area |
| Find a person by face | Match a reference face | A sharp photo of a single face and permission to process it |
| Correct a tricky path or edit several shots | [Reviewed tracking](#reviewed-tracking) | A supported 360° source and at least two positions per shot |
| Use an AI assistant | [AI and MCP](#ai-and-mcp) | A project-aware assistant or a local MCP client |

## Quick start on a Mac

[Download the latest Mac ZIP](https://github.com/ash11tw/Follow360/releases/latest/download/Follow360-Mac.zip) and extract it to a new folder. Keep older installations and their local settings until you have checked the new version.

Tested on Apple Silicon. Use macOS 14 or later and Python 3.12 with Tk for the visual picker. If using Homebrew, install both with `brew install python@3.12 python-tk@3.12`. Run these commands from the project directory.

```sh
bash Setup.command
.venv/bin/python -m follow360 --version
.venv/bin/python test_follow360.py
bash Follow360.command
```

Setup creates a virtual environment, installs the requirements, checks the H.264 encoder and creates `~/Movies/Follow360` and local MCP settings. Selection tracking needs no model downloads. Reference-face matching downloads and verifies two models on first use.

Open a stitched 2:1 panorama or choose either file of a matching X3 pair. Keep both original lenses together, for example `VID_20250101_123456_00_001.insv` and `VID_20250101_123456_10_001.insv`. An optional matching LRV file speeds up some previews and face searches.

## Stabilization during fast turns

For paired X3 recordings at 29.97 fps, enabling stabilization interpolates the gyro measurements at each frame’s exposure time. The sensors read rows at slightly different times. Follow360 estimates the angle at each row before sampling the original lenses. This helps reduce shake and skew during fast turns. The picker, CLI and MCP use the same correction for stabilized previews and exports. Use the default lens geometry for row correction.

The timing constants are estimates for the tested recording mode. Firmware, lens geometry and camera settings may affect them. Rapid pans can still look uneven at the recorded frame rate. Stabilization cannot recover missing detail from motion blur.

## Stitching comes first

The Mac app, CLI and MCP tools automatically align paired X3 lenses before selection, tracking and export. Follow360 measures corresponding features around the lens overlap, adjusts the join for nearby objects and balances the two views using matching colors. It computes the stitch in camera coordinates. Stabilization and framing then sample those coordinates directly from the source pixels, so there is no intermediate panorama encode. A 2:1 video that is already stitched skips this step.

The default **Standard** alignment is unchanged. **Steady seam (experimental)** uses the prior calibration when only a few features match and lets unsupported local offsets decay gradually. Use `--steady-seam` during an X3 export or `steady_seam=true` in an MCP export. Compare the same continuous shot both ways. Some turns can still ripple, and close objects can leave a trailing edge. See [the comparison procedure](GUIDE.md#check-a-ripple-or-a-moving-seam).

The default X3 projection uses a smooth, symmetric lens profile. It accounts for changes in magnification from the center to the edge of either fisheye. This can reduce the ripple visible when the camera turns, even before the join enters the frame. The profile was estimated from motion in real footage. It is an approximation and has not been checked on every X3 or lens accessory. It applies to box selection, face search, tracking and rendering. Stitched panoramas and custom lens geometry bypass the profile.

When the view swings across a lens boundary, a short transition can make objects stretch and shrink. Follow360 spreads the lens calibration over a wider angle and keeps adjustments for nearby objects close to the join. It smooths small changes between consecutive frames in camera coordinates. Each new shot or seek starts with fresh measurements.

Follow360 compares brightness and color at corresponding points around the join. It balances the two lenses overall, then corrects remaining local differences over a wider area than the blend used for fine detail. The adjustment fades toward each lens interior. This helps keep a subject sharp while reducing visible steps across smooth areas such as snow or sky. Clipped highlights, strong edges and weak matches limit the correction.

The default field of view for each lens is 191°. To reproduce the previous face-search geometry, set `--lens-fov 200` for both CLI preview and export or `lens_fov=200` in both MCP calls. A custom lens angle, radius or rotation uses manual projection and bypasses automatic alignment and color matching. When a frame lacks reliable matches, the program falls back to the nominal lens projection. Inspect a crossing in the preview. Snow on a lens, rapid movement or a subject extremely close to the camera can still leave a visible seam.

## Select a subject

1. Open **Follow360.command** and choose **Select a person or object**. Choose stabilization when available, the output shape and framing.
2. Move the slider to a frame where the subject is clearly visible. Drag a snug box around a distinctive, textured part of it. Redraw to correct the selection. Moving the slider resets the box.
3. For a small subject, try [Distant (slower)](GUIDE.md#follow-a-distant-subject). This uses original image detail and checks motion locally. Set **Search after loss (s)** to try finding the subject after an obstruction. Review any estimated gaps. Optionally set **End** in seconds from the start of the recording. Click **Use selection** and pick a new MP4 name. Keep Terminal open while the program tracks and renders.
4. Check the result and optional check JPG. The sheet shows up to six frames, including weak matches and gaps. See [how to read the result](GUIDE.md#read-the-result). Tracking proceeds forward from your chosen frame, including across the panorama seam. If tracking stops early, pick another clear frame to start a new clip.

Follow360 compares the original patch with nearby candidates and updates its appearance and size over time. This is visual matching. Similar objects, rapid motion, occlusion, rotation and changes in lighting can lead to drift or early termination. The program can bridge brief misses. It stops after sustained weak matches and reports the last tracked time. It cannot reliably recognize the same object after it leaves the scene.

Output is H.264 at the source frame rate, either **1080 × 1920** or **1920 × 1080**. Camera audio follows the cuts and is re-encoded as 48 kHz stereo AAC. A silent source stays silent.

## Framing

**Balanced** is the default for exports and portrait review crops. It eases back on the tightest zooms so the subject stays in context and the image needs less enlargement. For still previews and ordinary pans in portrait, a requested 16° view becomes about 25°, a 30° view becomes 33.5°, and views of 53° or wider keep their angle. Landscape keeps angles of 88° or wider. Balanced uses cubic interpolation when sampling the original images. It cannot recover detail hidden by snow or blur.

On fast tracking pans, Balanced also eases the virtual camera's heading, tilt and zoom. A wide view aimed too far down can look past straight down. The ground then appears to roll backwards as the camera pans. Follow360 accounts for the frame shape and tries to keep both poles outside the picture. It limits how far the aim can move to keep the subject in view. The effect fades in and out within each shot. The adjustment uses one perspective view per frame and works with box selection, reference faces and reviewed paths.

This adjustment depends on movement over time. Check a moving preview or short export through a turn. A single review frame shows only the zoom adjustment. Extreme close passes can still show perspective changes, and lens obstructions can still soften part of the image.

Choose **Original** to skip automatic turn easing and keep the previous crop and interpolation. The Mac workflows offer both choices. Use `--framing original` on the export command or `framing="original"` with the Python and MCP export tools.

For manual keyframes, keep the requested angle as your input. The portrait `review_frame` tool returns the displayed angle in `horizontal_fov`. Feeding that adjusted value back into Balanced would widen it again.

## Reviewed tracking

For fast action or occlusions, confirm the subject in clear frames and follow its path in both directions. Check crossings and split the shot if identity becomes uncertain.

Review uses a gyro-level panorama for paired 29.97 fps X3 inputs by default. Stitched panoramas keep their orientation. If gyro data is unusable, specify `stabilize=False` on every review and export call. The CLI has [strip, frame and reviewed commands](GUIDE.md#direct-a-difficult-shot). Mark the center of the subject in several frames. A keyframe contains **source seconds, yaw, pitch and horizontal field of view**. All angles are degrees. At panorama pixel (x, y), yaw is `360 * (x / width - 0.5)` and pitch is `180 * (0.5 - y / (height - 1))`. Use the individual panorama dimensions for each row of a strip.

Run this example with the project Python. Replace the example filename and positions with measurements from your footage. The values below demonstrate a one-second shot.

```python
from pathlib import Path
from follow360.source import Source
from follow360.review import review_strip, review_frame, export_reviewed

media = Path.home() / "Movies/Follow360"
source = Source(media / "VID_20250101_123456_00_001.insv")
review_strip(source, media / "overview.jpg", start=0, interval=1, count=8)
review_frame(source, media / "level.jpg", seconds=0.5)
review_frame(source, media / "crop.jpg", seconds=0.5, yaw=-82.75, pitch=-20.5, fov=36)

shots = [[[0, -76.5, -26.5, 42], [0.5, -82.75, -20.5, 36], [1, -84.5, -16.75, 30]]]
export_reviewed(source, media / "reviewed.mp4", shots)
```

Supply at least two distinct frames per shot. Keep shots ordered and separate. Endpoints are inclusive. Let distant subjects occupy less of the frame and leave room for motion on close passes. Follow360 interpolates across the 360° seam, smooths framing and zoom inside each shot, compensates for motion and renders from the originals. Selecting the correct person in new footage still requires review.

## AI and MCP

Open the project in an assistant that reads [AGENTS.md](AGENTS.md) or load the [tracking skill](.agents/skills/follow360-tracking/SKILL.md). Describe your target, select a box or provide a reference photo. You can save recurring preferences in an optional `subject.local.md` in the project root. Git and the sharing script exclude this file. Asking MCP for `tracking_guide(use_local_profile=true)` sends up to 4,000 characters of those notes to the client.

> Follow the bicycle with the front basket from the 12-second mark. Keep it in view as it turns, use balanced framing and preserve the camera sound. Tell me if tracking stops early.

For a local stdio MCP client, merge the `follow360` entry from the generated `mcp-config.json` into the client's server configuration and restart the connection. Setup defaults to `~/Movies/Follow360`. You can pass a dedicated input directory and a separate **existing** output directory as arguments to `mcp_start.py`. Restrict access to folders containing only trusted project media.

| MCP interface | Purpose |
| --- | --- |
| `tracking_guide`, `track_subject` prompt, `follow360://tracking/guide` resource | Read the saved procedure |
| `list_recordings`, `list_media` | Find complete pairs by camera timestamp or inspect available files |
| `review_strip`, `review_frame`, `start_reviewed_export` | Scout, check positions and render a level camera path |
| `stitch_preview`, `start_export` | Preview the camera-space stitch and run the reference-face workflow |
| `subject_preview`, `start_subject_export` | Choose and follow a person or object from a bounding box |
| `export_status`, `cancel_export`, `verify_export` | Wait for a summary, stop the active job or decode a finished MP4 locally |

Keep the client and server running through export. Only one export runs at a time. Review tools save JPEGs locally and return paths. The assistant needs local file access to inspect them. The camera-space stitch preview uses different coordinates from the level tracking tools.

## Command line

Save a preview, measure a box on that specific image, then export. The four box values below are examples. Use left, top, width and height as fractions of the preview dimensions. The origin is the top left. For example, a box starting at (640, 320) with size 160 × 120 in a 1600 × 800 preview becomes `0.4 0.4 0.1 0.15`. Use the same start and stabilization settings in both commands. End time is exclusive.

```sh
.venv/bin/python -m follow360 selection panorama.mp4 select.jpg --start 12
.venv/bin/python -m follow360 track panorama.mp4 subject.mp4 --start 12 --end 28 --box 0.4 0.4 0.1 0.15 --check-sheet --quiet
.venv/bin/python -m follow360 verify subject.mp4
```

MCP uses the same box format with `subject_preview` and `start_subject_export`. For X3 gyro support add `--stabilize` to both CLI commands, or set `stabilize=true` on both MCP tools. The tracker follows one selection at a time. If a target straddles the panorama edges, add `--shift-seam` to both commands and remeasure the box. Set `--min-fov 65` for a wider minimum horizontal view. The picker has equivalent controls.

### Reference-face commands

```sh
.venv/bin/python -m follow360 preview ~/Movies/Follow360/VID_20250101_123456_00_001.insv check.jpg --seconds 1
.venv/bin/python -m follow360 export ~/Movies/Follow360/VID_20250101_123456_00_001.insv me.jpg reel.mp4 --stabilize --distant
.venv/bin/python -m follow360 export stitched.mp4 me.jpg wide.mp4 --mode landscape --gap 0
.venv/bin/python -m follow360 export --help
```

The face workflow accepts a full 2:1 equirectangular video. Use `--stabilize` only on compatible X3 pairs. Use `--fast` or `--distant` individually. Higher face thresholds reduce false positives but may miss matches. A longer `--gap` bridges short head turns and can retain unwanted frames.

## Privacy and limitations

- Use footage and reference photos you have permission to process. Check identities and obtain appropriate permission before sharing an edit. Avoid posting footage or private paths in public issues.
- Frame processing runs locally without language-model calls. MCP exposes filenames, local paths, the guide and result metadata. Any assistant you use may process prompts, tool responses or images you explicitly share under its own settings.
- Fisheye geometry and gyro timing are approximate. Other firmware, frame rates and camera models may behave differently. Snow, blur and stitching errors can hide detail. Check the horizon, seams and cut boundaries.
- Face matching can miss or confuse similar faces. Review uncertain matches. The program cannot restore details lost at long distances.

## Development and credits

Run `.venv/bin/python test_follow360.py` for synthetic offline tests. See [release notes](CHANGELOG.md) for what has been tested on real footage. Use `python3 share.py` for an allowlisted source ZIP or `git archive` for the committed tree. Keep local configurations, media and downloaded models out of commits.

Built with Python, PyAV, NumPy, OpenCV and the MCP Python SDK. The optional face matcher downloads [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) and [SFace](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface) from OpenCV Zoo.

## License

Follow360 is released under the [MIT License](LICENSE). Copyright © 2026 ash11tw. Third-party dependencies and downloaded models retain their own licenses.

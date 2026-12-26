# Follow360

**A local Insta360 X3 video editor for macOS.** Follow a person through a 360° recording and export a conventional portrait or landscape video. Follow360 combines a virtual camera, gyro stabilization and the original camera audio. You can operate it through Mac dialogs, Python, the command line or a local MCP client.

**Experimental preview.** This independent project has no affiliation with Insta360. Bring your own footage. The repository contains no videos, reference photos, face embeddings or model weights.

## Choose a workflow

| Goal | Start here | What you need |
| --- | --- | --- |
| Follow someone with a visible face | `Follow360.command` | A clear, single-person reference photo and a paired X3 recording or stitched panorama |
| Follow a helmeted rider through distant passes | [Reviewed tracking](#reviewed-tracking) | Paired 29.97 fps X3 originals with motion data and a few checked positions per shot |
| Work with an AI assistant | [AI and MCP](#ai-and-mcp) | A project-aware assistant or a local MCP client |
| Rebuild an example edit | [Recording-specific presets](#recording-specific-presets) | The exact original recordings, which are excluded from this repository |

## Quick start on a Mac

Tested on Apple Silicon. Use macOS 14 or later and Python 3.12. Run the commands from the cloned project folder.

```sh
bash Setup.command
.venv/bin/python test_follow360.py
bash Follow360.command
```

Setup creates a project environment, installs the packages in `requirements.txt`, verifies the H.264 encoder and downloads two OpenCV Zoo models with SHA-256 checks. It also creates `~/Movies/Follow360` and writes local MCP settings. Once setup is complete, the video pipeline can run offline.

1. Keep both lenses together with their original names, such as `VID_20250101_123456_00_001.insv` and `VID_20250101_123456_10_001.insv`. Choose either lens. Keep the matching LRV file for optional fast previews.
2. For a face edit, inspect the panorama, adjust lens alignment if needed and select a sharp photo of one person. Start with Standard search. Small or distant search is slower. Fast search uses the low-resolution proxy and can miss people.
3. Choose a new MP4 filename. Keep Terminal open through rendering. Review the result for missed passes, identity switches and seam artifacts.

Output is H.264 at the recording frame rate, either **1080 × 1920** or **1920 × 1080**. Audio follows the selected cuts and is re-encoded as 48 kHz stereo AAC. Multichannel audio is downmixed. A silent source produces a silent video. No music is added.

## Framing

**Balanced** is the default for exports and portrait review crops. It eases back on the tightest zooms so the rider stays in context and the image needs less enlargement. The camera still follows the same direction. In portrait, a requested 16° view becomes about 25°, a 30° view becomes 33.5°, and views of 53° or wider keep their angle. Landscape keeps angles of 88° or wider. Balanced uses cubic interpolation when sampling the original images. It cannot recover detail hidden by snow or blur.

Choose **Original** for the previous tighter crop and interpolation. The Mac face workflow offers both choices. Use `--framing original` on the export command or `framing="original"` with the Python and MCP export tools. The two preset launchers use Balanced. To repeat the previous 049 edit, call `extended_049` with `framing="original"` and a new output name.

For manual keyframes, keep the requested angle as your input. The portrait `review_frame` tool returns the displayed angle in `horizontal_fov`. Feeding that adjusted value back into Balanced would widen it again.

## Reviewed tracking

A snowboarder may change jackets, turn away, wear goggles or shrink to a few pixels. Confirm the rider in a clear frame, then follow the motion in both directions. Check crossings and keep distant passes when the trajectory is continuous. Split a shot when identity is uncertain.

The review tools use a gyro-level panorama. Mark the center of the rider in several frames. A keyframe contains **source seconds, yaw, pitch and horizontal field of view**. All angles are degrees. At panorama pixel (x, y), yaw is `360 * (x / width - 0.5)` and pitch is `180 * (0.5 - y / (height - 1))`. Use the individual panorama dimensions for each row of a strip.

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

Supply at least two distinct frames per shot. Keep shots ordered and separate. Endpoints are inclusive. Let distant subjects occupy less of the frame and leave room for the board on close passes. Follow360 interpolates across the 360° seam, smooths framing and zoom inside each shot, compensates for motion and renders from the originals. Selecting the correct person in new footage still requires review.

## AI and MCP

Open the project in an assistant that reads [AGENTS.md](AGENTS.md) or load the [tracking skill](.agents/skills/follow360-tracking/SKILL.md). The example profile uses a yellow hood and white pants with green stripes. Supply your own subject cues when following another rider.

> Read the Follow360 tracking guide. Review the newest X3 pair, include confirmed distant passes, and make a stabilized portrait edit with camera audio. Flag any uncertain sections.

For a local stdio MCP client, merge the `follow360` entry from the generated `mcp-config.json` into the client's server configuration and restart the connection. Setup defaults to `~/Movies/Follow360`. You can pass a dedicated input directory and a separate **existing** output directory as arguments to `mcp_start.py`. Restrict access to folders containing only trusted project media.

| MCP interface | Purpose |
| --- | --- |
| `tracking_guide`, `track_rider` prompt, `follow360://tracking/guide` resource | Read the saved procedure |
| `list_recordings`, `list_media` | Find complete pairs by camera timestamp or inspect available files |
| `review_strip`, `review_frame`, `start_reviewed_export` | Scout, check positions and render a level camera path |
| `stitch_preview`, `start_export` | Preview the raw stitch and run the reference-face workflow |
| `extended_049`, `yellow_hood_reel` | Replay the recording-specific presets |
| `export_status`, `cancel_export` | Monitor or stop the active job |

Keep the client and server running through export. Only one export runs at a time. Review tools save JPEGs locally and return paths. The assistant needs local file access to inspect them. The raw stitch preview uses different coordinates from the level tracking tools.

## Command line

```sh
.venv/bin/python -m follow360 preview ~/Movies/Follow360/VID_20250101_123456_00_001.insv check.jpg --seconds 1
.venv/bin/python -m follow360 export ~/Movies/Follow360/VID_20250101_123456_00_001.insv me.jpg reel.mp4 --stabilize --distant
.venv/bin/python -m follow360 export stitched.mp4 me.jpg wide.mp4 --mode landscape --gap 0
.venv/bin/python -m follow360 export --help
```

The face workflow accepts a full 2:1 equirectangular video. Use `--stabilize` only on compatible X3 pairs. Use `--fast` or `--distant` individually. Higher face thresholds reduce false positives but may miss matches. A longer `--gap` bridges short head turns and can retain unwanted frames.

## Recording-specific presets

The 049 example replays 12 reviewed shots, about 118 seconds, including distant riding. The compressed file `follow360/track049.npz` contains frame ranges, camera transforms and field-of-view values. The five-shot yellow-hood example follows color within selected regions of chapters 042, 037 and 038 using their matching proxies. Both require the corresponding originals. Chapter numbers alone are insufficient.

The preset launchers use `FOLLOW360_MEDIA`, then the default Movies folder if the variable is unset. If no front lenses are present, a folder picker opens. Outputs go into an adjacent Exports folder. For your own footage, use reviewed tracking or the reference-face workflow.

## Privacy and limitations

- Use footage and reference photos you have permission to process. Check identities and obtain appropriate permission before sharing an edit. Avoid posting footage or private paths in public issues.
- Frame processing runs locally without language-model calls. MCP exposes filenames, local paths, the guide and result metadata. Any assistant you use may process prompts, tool responses or images you explicitly share under its own settings.
- Fisheye geometry and gyro timing are approximate. The gyro implementation was calibrated on one X3 recording. Other firmware, frame rates and camera models may behave differently. Snow, blur and stitching errors can hide detail. Check the horizon, seams and cut boundaries.
- Face matching can miss or confuse riders. A clothing cue alone is insufficient. The program cannot restore details lost at long distances.

## Development and credits

Run `.venv/bin/python test_follow360.py` for synthetic offline tests. See [release notes](CHANGELOG.md) for what has been tested on real footage. Use `python3 share.py` for an allowlisted source ZIP or `git archive` for the committed tree. Keep local configurations, media and downloaded models out of commits.

Built with Python, PyAV, NumPy, OpenCV and the MCP Python SDK. Setup downloads [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) and [SFace](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface) from OpenCV Zoo.

## License

Follow360 is released under the [MIT License](LICENSE). Copyright © 2026 ash11tw. Third-party dependencies and downloaded models retain their own licenses.

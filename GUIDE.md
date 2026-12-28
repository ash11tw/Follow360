# Follow360 user guide

Follow360 turns 360° recordings into ordinary, shareable videos. You choose one person or object. The computer tracks that choice, moves a virtual camera, and writes an MP4. The original recording stays intact. The Mac picker and command line can finish a tracking job with **zero language-model calls**. An assistant can help choose the subject or resolve an uncertain moment.

[Install](#install-on-a-mac) · [Practice](#try-it-without-a-camera) · [Mac picker](#follow-someone-on-a-mac) · [CLI](#track-from-terminal) · [Checks](#read-the-result) · [AI](#use-an-ai-assistant-sparingly) · [Keyframes](#direct-a-difficult-shot) · [Face search](#find-a-visible-face) · [Troubleshooting](#troubleshooting)

## Install on a Mac

1. Download the source ZIP from [GitHub](https://github.com/ash11tw/Follow360) and extract it, or clone the repository. Keep the hidden `.agents` folder with the program.
2. Use Python 3.12 with Tk. The Mac launcher uses macOS dialogs. The tested platform is Apple Silicon. If you use Homebrew, run `brew install python@3.12 python-tk@3.12`.
3. Open Terminal in the extracted folder. You can type `cd `, drag the folder from Finder into Terminal, then press Return. Run the following commands.

```sh
bash Setup.command
.venv/bin/python test_follow360.py
bash Follow360.command
```

Setup creates a Python environment, installs the dependencies and checks H.264 and AAC encoding. Internet access is needed for installation. After setup, box tracking and keyframe editing work offline. Face matching needs two extra models on first use. Setup creates a media folder at `~/Movies/Follow360` and a local `mcp-config.json`. Neither an assistant nor MCP is required. If you move the project, check the absolute paths in the configuration.

### What files can I use?

| Source | How to open it | Stabilization |
| --- | --- | --- |
| Insta360 X3 lens pair | Keep the two original files together. Choose either one. | Gyro leveling and sensor row correction require a supported 29.97 fps pair with intact motion data and default geometry. |
| Already stitched 360° panorama | Use a constant-frame-rate, full spherical 2:1 equirectangular MP4 or MOV. Other cameras can use this route. | The existing orientation is preserved. Level it in your stitching software first if needed. |
| Flat phone video, cropped export, screenshot or single unmatched X3 lens | Return to the original 360° source. A flat export cannot reveal what was outside the frame. | Unsupported as a 360° source. |

A typical pair is `VID_20250101_123456_00_001.insv` and `VID_20250101_123456_10_001.insv`. Both the timestamp and the chapter number must match. An optional `LRV_20250101_123456_11_001.lrv` can speed up review strips and Fast face search. Keep the full-resolution pair for export. An arbitrary 2:1 picture is not necessarily a spherical panorama.

## Try it without a camera

Run these from the project folder. The practice file contains a patterned marker moving through the edge of a panorama. The commands use a new folder and fresh filenames so you can run them again without replacing anything.

```sh
P=.venv/bin/python
D=$(mktemp -d "$HOME/Movies/Follow360/practice.XXXXXX")
echo "$D"
"$P" examples/demo.py "$D/demo.mp4"
"$P" -m follow360 inspect "$D/demo.mp4"
"$P" -m follow360 selection "$D/demo.mp4" "$D/start.jpg"
"$P" -m follow360 track "$D/demo.mp4" "$D/follow.mp4" \
  --box 0.85 0.425 0.08 0.15 --check-sheet --quiet
```

Open `follow.mp4` and `follow.check.jpg` in the printed folder. Expect three seconds of silent portrait video, a marker that stays in view, and `stopped_early` set to false. For practice with missed matches, continue in the same Terminal.

```sh
"$P" examples/demo.py "$D/gaps.mp4" --gaps
"$P" -m follow360 track "$D/gaps.mp4" "$D/partial.mp4" \
  --box 0.85 0.425 0.08 0.15 --check-sheet --quiet
```

The marker vanishes briefly at 1 second and disappears at 2.25 seconds. Look for both times in the result. The partial MP4 ends at 2.25 seconds. This example illustrates why a successful export can still need a decision.

## Follow someone on a Mac

1. Open **Follow360.command** or run `bash Follow360.command`. Pick the video and **Select a person or object**.
2. Choose **Stabilize with X3 gyro** if offered and supported. Choose **Portrait 9:16** for a vertical phone edit or **Landscape 16:9** for a wide scene. Start with **Balanced** to ease fast turns and tight zooms.
3. For X3 lens alignment, start with **Standard**. [Compare the experimental setting](#check-a-ripple-or-a-moving-seam) if the join moves. Move the slider to the first clear frame you want to include. The tracker runs forward. If the target is split between the far left and right, turn on **Move seam to center**. This repositions the preview boundary without changing the lens stitch. Moving the slider or changing this option clears the selection.
4. Drag around one distinctive area of the subject. Include a persistent shape or texture, such as a helmet with the upper jacket, a bicycle frame or a marked panel on a vehicle. Avoid a tiny plain patch, large areas of ground, moving limbs and other people. Redraw if necessary.
5. For a small subject, try [Distant (slower)](#follow-a-distant-subject). Leave **Min view °** at 0 for automatic zoom. For more surroundings, try 55–75° in portrait or 85–100° in landscape. A larger minimum horizontal field of view makes the subject smaller. Check a short section with a close pass. A wider view cannot recover hidden feet, wheels or a board outside the source.
6. Leave **Save check JPG** enabled for a small review sheet. Set **End** to an absolute source time in seconds, or leave it blank. A start of 12 and end of 28 requests 16 seconds. Choose **Use selection** and a new MP4 name.
7. Keep Terminal open until the file is saved. Check the sheet and play the MP4 through turns, crossings and any reported gaps. A target temporarily behind another rider may need a second selection.

## Track from Terminal

Use the project Python. Replace the paths, times and example box with your own. Quote paths containing spaces. For a stitched panorama, omit `--stabilize` on **both** commands.

```sh
P=.venv/bin/python
M="$HOME/Movies/Follow360"
V="$M/VID_20250101_123456_00_001.insv"
"$P" -m follow360 inspect "$V"
"$P" -m follow360 selection "$V" "$M/choose.jpg" --start 12 --stabilize
```

Check `layout`, `duration`, `fps` and `audio`. The `gyro_candidate` flag checks the container and frame rate. Only a stabilized preview or export actually reads and validates the motion samples.

Measure on **choose.jpg**. The top-left corner is the origin. For a 1600 × 800 image, a box starting at x = 640, y = 320 with width 160 and height 120 gives the following fractions.

| Argument | Calculation | Value |
| --- | --- | --- |
| Left | 640 / 1600 | 0.4 |
| Top | 320 / 800 | 0.4 |
| Width | 160 / 1600 | 0.1 |
| Height | 120 / 800 | 0.15 |

```sh
"$P" -m follow360 track "$V" "$M/follow.mp4" \
  --start 12 --end 28 --stabilize --box 0.4 0.4 0.1 0.15 \
  --mode portrait --framing balanced --min-fov 60 --check-sheet --quiet
```

- The box must fit inside the preview. Choose at least 10 × 10 pixels at 1600 × 800 (4 × 4 with `--distant`) and at most 45% of its width and 80% of its height.
- If the subject straddles the edges, add `--shift-seam` to both commands and measure again. Keep the video, start time, lens order and gyro choice identical. For renamed lens files, supply the front lens first and `--second "other.insv"` on both commands.
- `--end` is exclusive. Times snap to nearby frames. Use at least two frames. `--min-fov` ranges from 0 to 120 horizontal degrees. `--framing original` skips automatic turn easing and zoom adjustment. It still honors an explicit minimum view.
- `--quiet` returns a compact JSON result. Terminal progress is suppressed when redirected. Run `"$P" -m follow360 track --help` for the complete syntax.

## Follow a distant subject

Start with a short test that includes a turn or crossing. Pick a clear frame, then draw a tight box around a distinctive patch with visible texture and edges. Include enough of the subject to distinguish it from the background. A solid dot of color is easy to confuse with another object.

- **Mac** — Select **Distant (slower)** alongside **Save check JPG** in the box picker.
- **CLI** — Add `--distant` to `track`. Reuse the same selection preview and box coordinates.
- **MCP** — Set `distant=true` and `check_sheet=true` in `start_subject_export`.

The following example assumes an X3 pair and a box measured on the stabilized preview at 12 seconds. Substitute your own fractions.

```sh
"$P" -m follow360 track "$V" "$M/distant.mp4" \
  --start 12 --end 18 --stabilize --box 0.48 0.52 0.009 0.03 \
  --distant --check-sheet --quiet
```

Distant mode decodes the full source and projects a local search area at up to three times the preview sampling density on each axis. It checks motion by tracking features forward and back between adjacent frames, compares size and appearance, and skips competing matches with similar scores. During a turn, motion and a strong recent appearance match can sustain tracking for up to one second of very weak similarity to the first selection. The tracker flags those frames for review. This costs extra processing time. It does not require a model, alter the requested field of view or add detail missing from the recording.

Check the sheet and play the crossing. If two similar subjects overlap, tracking can still switch or end early. After a long obstruction, try the optional search below, start another selection or use reviewed keyframes. The separate `export --distant` option applies to reference faces.

### When a tree or another person blocks the view

Set **Search after loss (s)** in the Mac picker, add `--reacquire 5` to `track`, or pass `reacquire=5` to MCP `start_subject_export`. This enables Distant mode. Zero disables the extra search by default. Try 2–5 seconds for a brief obstruction. Allow enough time for the subject to return and for several consecutive matches. The limit is 30 seconds from the last match.

The tracker keeps the last appearance and periodically searches a widening area around the last position. It checks the original and recent appearance at different sizes, rejects ambiguous candidates and waits for several consecutive matches before resuming. When the selection has a distinctive color, the tracker also checks its strength and position within the box. Large changes of location, lighting or pose can defeat this search. A lookalike can still fool it. Longer windows cost more processing time and increase the chance of a false match.

On recovery, the video and sound continue through the gap. The camera aim between sightings is interpolated. Review the start and end of every reported gap before trusting the result. If the search fails, the export ends at the last match. Select the subject again on a clear frame or use [reviewed keyframes](#direct-a-difficult-shot) for longer gaps.

## Read the result

| Field | Meaning and next step |
| --- | --- |
| `output`, `size`, `audio` | Open the MP4. Expect H.264 at the source frame rate, 1080 × 1920 or 1920 × 1080. Source sound becomes stereo 48 kHz AAC. Silent footage stays silent. |
| `stopped_early`, `tracked_until` | If true, the selection was lost before the requested end. The time is the exclusive end in **source seconds**, even when the clip started later. |
| `recovered_gaps_seconds` | Source times from the first missing frame to the first frame of a confirmed return. Camera aim in between is estimated. |
| `needs_review`, `review_events` | A weak appearance match, gap or early stop warrants inspection. Weak observations within one second of each other are grouped. |
| `review_seconds` | Up to three representative source times from the weakest groups. Additional events can exist. These are suggestions for inspection, never proof of identity. |
| `check_sheet` | Optional local JPEG with up to six views from the render. Start, Middle and End sample coverage. Weak indicates lower similarity. Gap marks a missed match. Resumed marks a return after a search. Last match shows the final exported frame before a loss. |
| `check_warning` | The video was written but the sheet could not be saved. Check folder access and space. |

Run `"$P" -m follow360 verify "$M/follow.mp4"` to decode a completed MP4 from start to finish. The command reports frames, seconds, dimensions, frame rate, audio presence and file size in bytes. It checks timestamps and audio length. Visual identity, audible quality and lip sync still require human judgment.

The tracker compares an initial patch and an evolving patch locally. It can interpolate across short misses. With extra search disabled, tracking stops after roughly 0.2 seconds of consecutive misses in standard mode or 0.4 seconds in Distant mode. It can still follow a lookalike or drift without raising a warning. Check the result before sharing. If you need to resume, choose a clear frame after the loss and export to a second filename. For a continuous edit across known positions, use reviewed keyframes.

## Use an AI assistant sparingly

The built-in tracker and renderer use local computer vision. A model can help with a decision such as which person emerges from behind a tree. The assistant still uses tokens for its conversation, tool responses and any images it opens. There is no fixed token cost or guarantee of a particular saving.

**Project-aware assistants** can read [AGENTS.md](AGENTS.md) and the [shared tracking skill](.agents/skills/follow360-tracking/SKILL.md). If your assistant does not load those files automatically, point it to the skill. Try this request.

> Follow the cyclist with the front basket from 12 to 28 seconds. Use local tracking and a wide portrait view. Keep the sound. Check the summary first. If a crossing is uncertain, inspect only that part. Tell me if the clip ends early.

**MCP clients** can launch the local stdio server. Run setup, then merge only the `follow360` entry from `mcp-config.json` into your client's server settings. Restart the connection. The generated entry uses `~/Movies/Follow360` for input and output. To separate them, add an existing export folder as the final argument after the media directory. Use absolute paths. Grant access only to trusted project folders. The client can see paths and metadata. Opening a preview in a hosted assistant can send that image to its provider.

| Step | Tool and example arguments |
| --- | --- |
| Read once | `tracking_guide()` or the `follow360://tracking/guide` resource |
| Find inputs if necessary | `list_recordings()` sorts complete X3 pairs by camera timestamp. `list_media()` lists media names in the configured directory. |
| Get one preview | `subject_preview(video="demo.mp4", start=0)` |
| Track locally | `start_subject_export(video="demo.mp4", output="result.mp4", box=[0.85, 0.425, 0.08, 0.15], check_sheet=true)` |
| Wait for the summary | `export_status(wait_seconds=20)` waits at most 20 seconds. Repeat until done, failed or cancelled. Choose 0–60 seconds below the client's timeout. |
| Resolve uncertainty | Inspect the local sheet first. If needed use `review_strip` around a reported source time and `review_frame` for a closer look. Use `start_reviewed_export` for a confirmed path. |
| Check the file | `verify_export(output="result.mp4")` decodes the finished export locally. For long files allow time for a full decode or use CLI verify. |
| Stop work | `cancel_export()` requests cancellation at the next progress check. |

Use the actual file names under your configured media folder. The table assumes you put the demo directly there. Only one export runs at a time. Keep the server and client running. The tools return paths, so an assistant needs local access to inspect a file. Avoid sending full recordings, per-frame crops or long logs to a model. If you choose to store personal preferences in `subject.local.md`, keep them private. Calling `tracking_guide(use_local_profile=true)` includes up to 4,000 characters of that file in the response.

## Direct a difficult shot

Use keyframes when a subject is tiny, turns away, changes appearance or moves through a crowd. The camera follows the **positions you give it**. It cannot identify someone behind an obstruction.

1. Run `strip` for an overview and `frame` for a precise check. In review commands, paired 29.97 fps X3 sources default to gyro coordinates. A stitched panorama uses its existing orientation. For an X3 pair with unusable motion data, use `--no-stabilize` consistently on strip, frame and reviewed export. Do not reuse gyro coordinates after changing this setting.
2. On one unshifted panorama, measure the target center. Compute yaw as `360 * (x / width - 0.5)` and pitch as `180 * (0.5 - y / (height - 1))`. For a strip, y is measured within a single row. Use the returned `row_seconds`. The stitch preview and a shifted selection preview can have different coordinates.
3. For each shot, create at least two rows of `[source seconds, yaw, pitch, horizontal field of view]`. Use degrees. Yaw accepts ±360, pitch ±90 and field of view 5–130. Increase the angle to zoom out. Add keys near turns, crossings, and changes in distance. Keep keys on distinct increasing frames. Separate shots must be ordered without overlap. Both endpoints are **inclusive**.
4. Check a crop with `frame`. Balanced returns the adjusted angle in `horizontal_fov`. Keep the original requested angle in your keyframes to avoid applying the adjustment twice. Only continuous playback shows turn easing.
5. Render with `reviewed`, choose **Use reviewed keyframes (JSON)** on Mac, or pass the list directly as `shots` to MCP. Use the same stabilization, mode and framing.

Here is a complete practice path for the demo generated above. It follows the short way across ±180°. The final key at 2.5 seconds gives 61 frames at 24 fps because both endpoints count.

```sh
"$P" -m follow360 strip "$D/demo.mp4" "$D/strip.jpg" --interval 1 --count 3
"$P" -m follow360 frame "$D/demo.mp4" "$D/crop.jpg" \
  --seconds 0 --yaw 140.4 --pitch 0 --fov 50 --mode landscape
printf '%s\n' '[[[0,140.4,0,50],[1.5,-171,0,50],[2.5,-138.6,0,50]]]' > "$D/demo.shots.json"
"$P" -m follow360 reviewed "$D/demo.mp4" "$D/demo.shots.json" \
  "$D/directed.mp4" --mode landscape --quiet
```

### Find a visible face

Use **Match a reference face** for an identifiable, visible face with permission. Provide a sharp JPEG or PNG containing exactly one face. This scans the recording and joins matching sections. A helmet, mask or turned head can prevent matches. Box tracking is usually a better starting point when faces are covered.

```sh
"$P" -m follow360 export "$V" "$M/reference.jpg" "$M/matches.mp4" \
  --scans 5 --gap 0.4 --threshold 0.42 --quiet
```

Standard search uses the source. `--fast` needs the matching X3 proxy and works best for nearby faces. `--distant` searches smaller fields of view more slowly. Choose one or neither. Increasing `--threshold` (0.2–1) may reduce false matches and miss real ones. `--scans` sets searches per second (1–30). `--gap` bridges missed matches in seconds (0–5). Verify every cut before sharing. First use downloads checksum-verified YuNet and SFace models to `~/.follow360/models` or the directory specified by `FOLLOW360_MODELS`.

## Check a ripple or a moving seam

First identify the motion. If the entire view swings, check gyro stabilization and compare Balanced with Original. If a strip of ground stretches, the exposure changes abruptly, or an object doubles at a lens boundary, compare the lens alignment. Snow or water on a lens, parallax and motion blur can persist with either approach.

Use original X3 lenses and the default lens settings. Render a short, continuous range containing the turn. Use exactly the same settings for the second export, add `--steady-seam` and choose another filename. In the picker use **Steady seam (experimental)**. In MCP set `steady_seam=true` on the export. In Python use `Source(video, steady_seam=True)` for box or reviewed workflows. For a strictly identical camera path, use the same reviewed keyframes for both exports.

Standard remains the default. Steady seam slows changes to the estimated global lens alignment and gradually releases a local correction when evidence weakens. A fully blank frame resets history. Fast foreground changes may leave an offset briefly. Watch straight edges, textured ground and the subject outline on both sides of a reversal. A still preview has no motion history. This option cannot change the seam in footage that was already stitched.

## Troubleshooting

| Symptom | What to try |
| --- | --- |
| Tk unavailable | Install Tk for the same Python 3.12 interpreter or use the CLI. Check `.venv/bin/python -c "import tkinter"`. |
| Missing lens or mismatched chapter | Restore both original names from the same recording. Check with `inspect`. Do not pair files by chapter number alone. |
| Time outside recording or discontinuous timestamps | Check seconds and frame count. Convert variable-frame-rate footage to a constant-rate 2:1 panorama. A selection needs at least two frames. |
| Selection lost immediately | Start with a clearer view. Include a stable edge and texture. Avoid a tiny plain patch or a box dominated by background. Moving to a later clear frame may help. |
| Wrong person after a crossing | Inspect before and after the crossing. Use distinctive equipment, movement and position together. Split the shot if uncertain. |
| Subject too large or board cut off | Increase the minimum view, try landscape, or direct a lower aim with a slightly negative pitch. Inspect at the closest pass. |
| Ripple, ghosting or brightness change | Check a continuous section around the turn. Compare the same path with Balanced and Original. Use default lens settings for automatic X3 alignment. A single frame cannot show temporal stability. Blur, snow on a lens, close foreground parallax and missing detail can persist. |
| Existing output or check JPG | Pick a fresh base name. Leave room for the temporary render and final file, especially on drives without hard links. |
| AI client cannot open a path | Verify the input and output directories and local client access. Ask the user for a decision if the client cannot see the relevant subject. |
| No sound | Check `inspect` for an audio track. Only the first available source audio track is used. |

## Share the program safely

Run `python3 share.py` from the project folder. It creates a ZIP in the parent directory using an explicit source file list. Send that ZIP to collaborators. Keep recordings, reference photos, check sheets, user profiles, local settings, tracking paths and downloaded weights out of public commits. The source ZIP includes this guide, the practice generator, tests, AI instructions and the MIT license.

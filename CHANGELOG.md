# Follow360 release notes

## v0.5.0 — Distant tracking and recovery after obstructions

- Add optional Distant mode to box tracking in the Mac picker, CLI and MCP. Use original-resolution search patches, local motion checks and competing matches for small subjects. Keep the existing default and the separate face search.
- Add an optional search after occlusion. Confirm several matches before resuming and report the intervals with estimated camera aim.
- Report the winning scale's match quality in standard tracking so review hints describe the selected candidate.

## v0.4.0 — Local tracking and focused review

- Keep routine tracking local. Summarize weak matches and gaps, optionally save a small check sheet during rendering, and support quiet CLI results and timed MCP status waits. Decode and verify exports locally.
- Select a subject across the panorama boundary and set a minimum horizontal view. Review and render keyframes on stitched panoramas and sources without gyro data. Add CLI inspection and review commands, Mac JSON input, a practice generator and a [user guide](GUIDE.md).
- Add optional Steady seam for X3 lens alignment. A local comparison across 26 short windows from six recordings found lower pooled median motion shear, with mixed results on individual turns. This is a motion proxy. Standard stays the default.
- Preserve existing setup configuration, validate lens pairing, and avoid replacing existing exports and previews.
- Reduce changes in apparent scale on moving X3 footage with a smooth center-to-edge lens profile. Use the same mapping on both lenses during selection, tracking and export. Keep gyro timing, seam matching, color correction and the selected framing mode. Already stitched panoramas and explicit custom lens settings keep their previous projection.

## v0.3.0 — Smoother turns and X3 stitching

- Detect fast pans in Balanced exports and ease yaw, tilt and zoom within each shot. Limit views that look past straight up or down while keeping the original aim near the center. Works in portrait and landscape for any selected subject, reference face or reviewed camera path. Choose Original to skip this adjustment.

- Reduce shake on fast turns in stabilized 29.97 fps X3 pairs. Interpolate cumulative gyro measurements between samples and compensate for rolling shutter with row-dependent projection. Standard previews, tracking and exports share the correction. Missing motion samples at the edge of a readout disable row correction for that frame.

- Reduce stretching as the view crosses a lens boundary and turns back. Smooth consecutive alignment estimates, spread lens calibration over a wider angle and keep local depth adjustments near the join.

- Match brightness and tint locally around the lens join. Reduce uneven shading on smooth surfaces while keeping the narrow blend for fine detail. Add automated checks for exposure, tint, wraparound, real scene gradients and clipping.

- Align overlapping fisheye images and match their colors before tracking or framing. The preview, selection tracker, reference-face search and export use the same stitching method. Already-stitched panoramas pass through unchanged.
- Use 191° for the default X3 lens angle across all tools. Explicit custom geometry keeps manual projection. For previous face previews and exports, select 200°.
- Fall back to nominal geometry on textureless frames. Occlusion and large differences in viewpoint can still affect the join.

### Verification and limits

The offline suite checks pan direction, longitude wrapping, both output shapes, frame rates, cut isolation, face framing and gyro compensation. A local comparison on a paired X3 close pass reduced peak virtual pan speed from 7.6° to 5.1° per frame at 29.97 fps. This is one measured example. Perspective changes, close objects at the join and obstructions on a lens may still be visible.

## v0.2.0 — Select a person or object

- Drag a box on a local 360° preview. Follow a subject from any clear start frame without a face photo or a specific outfit.
- Use the Mac picker, the `selection` and `track` commands, or the `subject_preview` and `start_subject_export` MCP tools. The tracker follows across the panorama seam and reports when it stops early.
- The AI guide starts with the user's chosen subject. Optional personal notes stay in an ignored local file unless explicitly requested. Recording-specific launchers, camera paths and MCP presets have been retired from the public package.
- Reference-face matching and reviewed keyframes remain available. Face models download only when needed.
- Fast motion, changing appearance, similar subjects and obstructions can still cause tracking errors. Check the output before sharing.

## v0.1.2 — Balanced framing

- Reduce digital zoom on distant subjects. Wider views keep their angle. The framing change leaves tracking direction, stabilization, shot timing and audio intact.
- Use cubic interpolation when rendering Balanced views from the original footage. Choose Original to restore the previous crop and sampling.
- Select framing in the Mac face workflow, CLI, Python or MCP. The original example launchers default to Balanced.

## v0.1.1 — MIT license

Follow360 is now available under the MIT License. The Mac download and ZIPs created by Share.command include the license. Third-party dependencies and downloaded models retain their own licenses. Tracking and rendering are unchanged.

## v0.1.0 — Experimental Mac preview

Follow360 turns a 360° recording into a portrait or landscape video centered on a person. The initial release focuses on Insta360 X3 snowboarding footage.

### Included

- Local reference-face search, optional proxy scanning and high-resolution distant search.
- Gyro-level review panoramas, portrait checks and smooth camera paths from reviewed keyframes. Separate shots keep their own framing.
- H.264 export with synchronized camera sound and controls for monitoring or cancelling MCP jobs.
- A reusable tracking guide for AI assistants, an MCP prompt and a Markdown resource. The guide describes how to follow a rider through clothing changes, occlusions and distant passes.
- Two examples of recording-specific edits. Their source videos and reference photos are excluded.

### Verification and limitations

Six offline regression tests cover camera paths, seam crossing, gyro correction, recording order, pairing, export and audio behavior. A fresh MCP session discovered the workflow, listed 12 real X3 pairs and rendered a 31-frame portrait sample with decodable stereo audio. A saved edit contains 3,534 frames in 12 shots.

The Finder dialogs have not been tested end to end. Gyro review currently requires paired 29.97 fps X3 footage with motion metadata. Other cameras and firmware are unverified. A helmet or a distant subject may prevent face matching. New masked-rider edits need reviewed positions.

### Installation

See the [quick start](README.md#quick-start-on-a-mac). In this version setup required network access for Python packages and model weights. Rendering could run offline after setup.

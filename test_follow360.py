"""Local regression tests. No camera, models, or network needed."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import av
import cv2
import numpy as np

from follow360.export import SIZES, export, timeline
from follow360.projection import Lens, View, basis
from follow360.source import Source


class Tests(unittest.TestCase):
    def test_follow_selected_object(self):
        from follow360.subject import attitudes, export_subject, track

        with tempfile.TemporaryDirectory() as tmp:
            movie = Path(tmp) / "input.mp4"
            output = Path(tmp) / "subject.mp4"
            # A patterned object traverses the longitude seam and disappears.
            rng = np.random.default_rng(4)
            pattern = cv2.resize(
                rng.integers(10, 240, (10, 12, 3), dtype=np.uint8),
                (60, 50),
                interpolation=cv2.INTER_NEAREST,
            )
            with av.open(str(movie), "w") as out:
                stream = out.add_stream("libx264", rate=20)
                stream.width, stream.height, stream.pix_fmt = 800, 400, "yuv420p"
                for i in range(23):
                    frame = np.full((400, 800, 3), 40, np.uint8)
                    if i < 16:
                        frame[175:225, (np.arange(60) + 705 + 7 * i) % 800] = pattern
                    frame[100:145, 300:360] = pattern[:45]
                    out.mux(
                        stream.encode(av.VideoFrame.from_ndarray(frame, format="bgr24"))
                    )
                out.mux(stream.encode())
            src = Source(movie)
            box = [705 / 800, 175 / 400, 60 / 800, 50 / 400]
            ranges, lost = track(
                src, box, 0, None, "portrait", attitudes(src, False), lambda *_: None
            )
            self.assertTrue(lost)
            a, b, poses = ranges[0]
            self.assertEqual((a, b), (0, 16))
            self.assertLess(poses[:, 8].max(), -0.82)
            self.assertGreater(poses[0, 6], 0)
            self.assertLess(poses[-1, 6], 0)
            with patch.dict(SIZES, portrait=(108, 192)):
                result = export_subject(
                    src, output, box, end=0.65, progress=lambda *_: None
                )
                self.assertFalse(result["stopped_early"])
                self.assertAlmostEqual(result["tracked_until"], 0.65)
                with av.open(str(output)) as clip:
                    self.assertEqual(clip.streams.video[0].frames, 13)
                with self.assertRaises(ValueError):
                    export_subject(src, output, box)

    def test_local_review_and_early_stop(self):
        from examples.demo import generate
        from follow360.subject import export_subject

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(SIZES, portrait=(90, 160)),
        ):
            path = Path(tmp) / "gaps.mp4"
            generate(path, gaps=True)
            dest = Path(tmp) / "new/partial.mp4"
            src = Source(path)
            result = export_subject(
                src,
                dest,
                [0.85, 0.425, 0.08, 0.15],
                check_sheet=True,
                progress=lambda *_: None,
            )
            self.assertTrue(result["needs_review"])
            self.assertTrue(result["stopped_early"])
            self.assertEqual(result["tracked_until"], 2.25)
            self.assertEqual(result["review_seconds"], [1.0, 2.25])
            self.assertEqual(result["review_events"], 2)
            self.assertIsNotNone(cv2.imread(result["check_sheet"]))
            with av.open(str(dest)) as video:
                self.assertEqual(video.streams.video[0].frames, 54)
                self.assertFalse(video.streams.audio)
            other = Path(tmp) / "taken.mp4"
            other.with_suffix(".check.jpg").write_bytes(b"keep")
            with self.assertRaisesRegex(ValueError, "already exists"):
                export_subject(src, other, [0.85, 0.425, 0.08, 0.15], check_sheet=True)
            self.assertFalse(other.exists())
            self.assertEqual(other.with_suffix(".check.jpg").read_bytes(), b"keep")

    def test_bounded_review(self):
        from follow360.checks import TrackCheck

        check = TrackCheck(30)
        for n in range(0, 6000, 60):
            check.observe(n, 0.63)
            check.observe(n + 1, 0.61)
        check.observe(5998, -1)
        report = check.plan(0, 6000, False)
        self.assertTrue(report["needs_review"])
        self.assertEqual(report["review_events"], 101)
        self.assertEqual(len(report["review_seconds"]), 3)
        self.assertIn(round(5998 / 30, 4), report["review_seconds"])
        self.assertLessEqual(len(check.samples), 6)

    def test_edge_selection_and_wide_view(self):
        from examples.demo import generate
        from follow360.checks import TrackCheck
        from follow360.subject import prepare_subject, selection_frame, track

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "demo.mp4"
            generate(path)
            src, rotations = prepare_subject(Source(path), False)
            original = selection_frame(src, 1.25, rotations)
            shifted = selection_frame(src, 1.25, rotations, True)
            np.testing.assert_array_equal(shifted, np.roll(original, 800, axis=1))
            check = TrackCheck(src.fps)
            box = [0.4625, 0.425, 0.08, 0.15]
            ranges, lost = track(
                src,
                box,
                1.25,
                None,
                "landscape",
                rotations,
                lambda *_: None,
                shift_seam=True,
                min_fov=80,
                check=check,
            )
            self.assertFalse(lost)
            a, b, curve = ranges[0]
            self.assertFalse(check.plan(a, b, lost)["needs_review"])
            self.assertEqual((a, b), (30, 72))
            self.assertTrue(np.all(curve[:, 9] >= 80))
            self.assertLess(curve[0, 8], -0.99)
            with self.assertRaises(ValueError):
                track(
                    src, box, 0, 1, "portrait", rotations, print, min_fov=float("nan")
                )

    def test_review_stitched_and_non_gyro(self):
        from examples.demo import generate
        from follow360.review import export_reviewed, review_frame, review_strip

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(SIZES, landscape=(160, 90)),
        ):
            root = Path(tmp)
            generate(root / "demo.mp4")
            src = Source(root / "demo.mp4")
            result = review_strip(src, root / "s.jpg", interval=1, count=3)
            self.assertFalse(result["stabilized"])
            self.assertEqual(result["row_seconds"], [0, 1, 2])
            self.assertFalse(result["proxy"])
            crop = review_frame(src, root / "view.jpg", 0, 140, 0, 60, mode="landscape")
            self.assertEqual((crop["width"], crop["height"]), (1280, 720))
            with self.assertRaisesRegex(ValueError, "gyro|Gyro"):
                review_frame(src, root / "invalid.jpg", 0, stabilize=True)
            shots = [[[0, 140, 0, 60], [1, 173, 0, 60]]]
            out = export_reviewed(
                src, root / "cuts/landscape.mp4", shots, "landscape", lambda *_: None
            )
            self.assertFalse(out["stabilized"])
            with av.open(out["output"]) as f:
                self.assertEqual(f.streams.video[0].frames, 25)

    def test_source_zip_includes_workflow_only(self):
        from zipfile import ZipFile

        from share import package

        with (
            tempfile.TemporaryDirectory() as tmp,
            ZipFile(package(Path(tmp) / "test.zip")) as archive,
        ):
            names = {name.removeprefix("Follow360/") for name in archive.namelist()}
            for required in (
                "GUIDE.md",
                "examples/demo.py",
                "follow360/checks.py",
                ".agents/skills/follow360-tracking/SKILL.md",
                "AGENTS.md",
            ):
                self.assertIn(required, names)
            self.assertNotIn("subject.local.md", names)
            self.assertNotIn("mcp-config.json", names)
            for name in names:
                self.assertNotIn(
                    Path(name).suffix.lower(),
                    {".mp4", ".insv", ".jpg", ".onnx", ".npz", ".mov", ".lrv"},
                )

    def test_publish_without_overwrite(self):
        from follow360.export import publish_video

        with tempfile.TemporaryDirectory() as tmp:
            src, dest = Path(tmp) / "render", Path(tmp) / "saved"
            src.write_bytes(b"new")
            dest.write_bytes(b"original")
            with self.assertRaises(FileExistsError):
                publish_video(src, dest)
            self.assertEqual(dest.read_bytes(), b"original")
            with patch.object(Path, "hardlink_to", side_effect=OSError):
                new = Path(tmp) / "external"
                publish_video(src, new)
                self.assertEqual(new.read_bytes(), b"new")
                with self.assertRaises(FileExistsError):
                    publish_video(src, dest)
            self.assertEqual(dest.read_bytes(), b"original")

    def test_distant_selection_crosses_seam_and_bridges_short_gap(self):
        from follow360.checks import TrackCheck
        from follow360.subject import selection_pixels, track

        box = [1590 / 1600, 395 / 800, 6 / 1600, 10 / 800]
        with self.assertRaises(ValueError):
            selection_pixels(box)
        with self.assertRaises(ValueError):
            selection_pixels([0, 0, 3 / 1600, 0.1], distant=True)

        pattern = np.random.default_rng(8).integers(
            10, 240, (20, 12, 3), dtype=np.uint8
        )
        image = np.full((1600, 3200, 3), 30, np.uint8)

        def images(start, stop, small):
            self.assertFalse(small)
            for n in range(start, stop):
                image[790:810] = 30
                if n < 6 or 11 <= n < 19:
                    image[790:810, (3180 + 2 * n + np.arange(12)) % 3200] = pattern
                yield n, [image]

        src = SimpleNamespace(fps=20, frames=32, images=images)
        check = TrackCheck(src.fps)
        ranges, lost = track(
            src,
            box,
            0,
            None,
            "portrait",
            np.repeat(np.eye(3)[None], 32, axis=0),
            lambda *_: None,
            distant=True,
            check=check,
            min_fov=45,
        )
        a, b, poses = ranges[0]
        self.assertTrue(lost)
        self.assertEqual((a, b), (0, 19))
        self.assertGreater(poses[0, 6], 0)
        self.assertLess(poses[-1, 6], 0)
        self.assertTrue(np.all(poses[:, 9] >= 45))
        self.assertTrue(check.plan(a, b, lost)["needs_review"])

    def test_distant_ambiguous_or_wrong_color_does_not_move_anchor(self):
        from follow360.subject import Subject

        rng = np.random.default_rng(12)
        target = rng.integers(30, 130, (24, 24, 3), dtype=np.uint8)
        with patch("follow360.subject.patch", return_value=target):
            tracker = Subject(None, None, [0.5, 0.5, 8 / 1600, 8 / 800], distant=True)
        start = tracker.center.copy()
        # Two identical, equally plausible objects flank the expected center.
        crop = np.full((96, 96, 3), 25, np.uint8)
        crop[36:60, 24:48] = crop[36:60, 48:72] = target
        with patch("follow360.subject.patch", return_value=crop):
            self.assertFalse(tracker.update(None, None))
        crop[:] = 25
        # Normalized correlation alone cannot distinguish this channel shift.
        crop[36:60, 36:60] = target + np.array([110, 0, 110], np.uint8)
        with patch("follow360.subject.patch", return_value=crop):
            self.assertFalse(tracker.update(None, None))
        self.assertEqual(tracker.misses, 2)
        np.testing.assert_array_equal(tracker.center, start)
        np.testing.assert_array_equal(tracker.recent, target)

    def test_standard_review_score_uses_winning_scale(self):
        from follow360.subject import Subject

        frame = np.zeros((800, 1600, 3), np.uint8)
        frame[380:420, 780:820] = np.random.default_rng(1).integers(
            0, 255, (40, 40, 3), dtype=np.uint8
        )
        tracker = Subject(
            [frame], np.eye(3), [780 / 1600, 380 / 800, 40 / 1600, 40 / 800]
        )
        self.assertTrue(tracker.update([frame], np.eye(3)))
        self.assertGreater(tracker.similarity, 0.99)

    def test_motion_lock_needs_agreement_and_expires(self):
        from follow360.subject import Subject

        rng = np.random.default_rng(18)
        original = rng.integers(55, 185, (42, 42, 3), dtype=np.uint8)
        changed = rng.integers(55, 185, (42, 42, 3), dtype=np.uint8)
        with patch("follow360.subject.patch", return_value=original):
            tracker = Subject(
                None, None, [0.5, 0.5, 14 / 1600, 14 / 800], distant=True, fps=3
            )
        # Simulate a gradual pose change learned before this test interval.
        tracker.recent = changed
        before = np.full((114, 114, 3), 40, np.uint8)
        before[36:78, 36:78] = changed
        after = np.roll(before, 3, axis=1)
        center = np.array([19.0, 19.0])
        # The new appearance by itself must not override the original box.
        self.assertIsNone(tracker._detail_match(after, center, None))
        tracker.previous = (cv2.cvtColor(before, cv2.COLOR_BGR2GRAY), center)
        motion = tracker._motion(cv2.cvtColor(after, cv2.COLOR_BGR2GRAY), center)
        np.testing.assert_allclose(motion, [20, 19], atol=0.1)
        start = tracker.center.copy()
        with patch("follow360.subject.patch", return_value=after):
            for _ in range(3):
                self.assertTrue(tracker.update(None, None))
                self.assertLess(tracker.similarity, 0.65)
            self.assertFalse(tracker.update(None, None))
        self.assertGreater(tracker.center[0], start[0])
        self.assertEqual(tracker.misses, 1)

    def test_reacquire_after_occlusion_and_require_consistency(self):
        from follow360.checks import TrackCheck
        from follow360.subject import track

        # A moving marker disappears behind an obstruction. Its short-lived
        # duplicate and a differently colored pattern appear during the gap.
        target = np.random.default_rng(4).integers(30, 120, (8, 8, 3), dtype=np.uint8)
        target = cv2.resize(target, (20, 20), interpolation=cv2.INTER_NEAREST)
        box = [1560 / 1600, 390 / 800, 20 / 1600, 20 / 800]
        image = np.zeros((800, 1600, 3), np.uint8)

        def run(search, returns=True):
            def images(start, stop, small):
                for n in range(start, stop):
                    image[390:410] = 0
                    if n < 7 or (returns and n >= 29):
                        image[390:410, (1560 + 2 * n + np.arange(20)) % 1600] = target
                    if n in (15, 16):
                        image[390:410, 1530:1550] = target
                    if n >= 12:
                        image[390:410, 1470:1490] = target + np.array(
                            [110, 0, 110], np.uint8
                        )
                    yield n, [image]

            src = SimpleNamespace(fps=20, frames=45, images=images)
            check = TrackCheck(src.fps)
            ranges, lost = track(
                src,
                box,
                0,
                None,
                "portrait",
                np.repeat(np.eye(3)[None], src.frames, axis=0),
                lambda *_: None,
                distant=True,
                reacquire=search,
                check=check,
            )
            a, b, poses = ranges[0]
            return b, lost, poses, check.plan(a, b, lost)

        for seconds in (-1, float("nan"), 31):
            with self.assertRaises(ValueError):
                run(seconds)
        for seconds, returns in [(0, True), (0.8, True), (2, False)]:
            b, lost, _, report = run(seconds, returns)
            self.assertEqual(b, 7)
            self.assertTrue(lost)
            self.assertEqual(report["recovered_gaps_seconds"], [])
        b, lost, poses, report = run(2)
        self.assertEqual(b, 45)
        self.assertFalse(lost)
        self.assertEqual(len(poses), 45)
        self.assertLess(poses[-1, 6], 0)
        self.assertTrue(report["needs_review"])
        self.assertEqual(len(report["recovered_gaps_seconds"]), 1)
        start, resume = report["recovered_gaps_seconds"][0]
        self.assertEqual(start, 7 / 20)
        self.assertTrue(29 / 20 <= resume <= 34 / 20)

    def test_recovery_rejects_similar_riders_and_faint_background(self):
        from follow360.recovery import accent_matches, locate

        rider = np.full((40, 20, 3), 202, dtype=np.uint8)
        cv2.circle(rider, (10, 6), 5, (195, 50, 42), -1)
        cv2.rectangle(rider, (4, 12), (15, 23), (47, 47, 47), -1)
        for x in [6, 13]:
            cv2.line(rider, (x, 24), (x, 35), (80, 80, 80), 4)
        # Same spatial pattern but an almost gray background tint.
        faded = rider.copy()
        cv2.circle(faded, (10, 6), 5, (195, 137, 132), -1)
        self.assertFalse(accent_matches(rider, faded))
        self.assertFalse(accent_matches(rider, np.flipud(rider)))
        self.assertTrue(accent_matches(rider, cv2.resize(rider, (50, 100))))
        area = np.full((90, 210, 3), 202, dtype=np.uint8)
        area[20:60, 20:40] = rider
        # A second rider with nearly identical gear makes the choice ambiguous.
        area[20:60, 140:160] = rider
        area[35:39, 146:152] = 82
        size = np.array([20, 40])
        self.assertIsNone(locate(area, rider, rider, size, 1.0, 1))
        area[:, 100:] = 202
        center, scale = locate(area, rider, rider, size, 1.0, 1)
        np.testing.assert_allclose(center, [30, 40], atol=1)
        self.assertEqual(scale, 1)
        # The same selection reappears more than twice as large.
        enlarged = np.full((140, 200, 3), 202, np.uint8)
        enlarged[10:126, 80:138] = cv2.resize(rider, (58, 116))
        center, scale = locate(enlarged, rider, rider, size, 1.0, 1)
        np.testing.assert_allclose(center, [109, 68], atol=1)
        self.assertGreater(scale, 2)

    def test_subject_box(self):
        from follow360.subject import selection_pixels

        self.assertEqual(selection_pixels([0.25, 0.5, 0.1, 0.2]), (400, 400, 160, 160))
        for bad in (
            [0, 0, 0.01],
            [0, 0, 0.001, 0.2],
            [0, 0, 0.9, 0.5],
            [0.9, 0, 0.4, 0.1],
            [-0.1, 0.1, 0.2, 0.2],
            [0, 0, float("nan"), 0.1],
        ):
            with self.assertRaises(ValueError):
                selection_pixels(bad)

    def test_balanced_framing(self):
        from follow360.export import framed_fov

        for mode, wide in [("portrait", 53), ("landscape", 88)]:
            values = np.arange(5, 131)
            adjusted = np.array([framed_fov(v, mode, "balanced") for v in values])
            self.assertTrue(np.all(adjusted >= values))
            self.assertTrue(np.all(np.diff(adjusted) > 0))
            self.assertTrue(np.all(np.diff(adjusted) <= 1.00001))
            self.assertTrue(
                np.array_equal(adjusted[values >= wide], values[values >= wide])
            )
            for v in values:
                self.assertEqual(framed_fov(v, mode, "original"), v)
        self.assertAlmostEqual(framed_fov(16, "portrait", "balanced"), 25.04, places=2)
        with self.assertRaises(ValueError):
            framed_fov(16, "portrait", "other")

    @staticmethod
    def quick_pass(fps=30):
        t = np.linspace(-2, 2, 4 * fps + 1)
        close = np.exp(-((t / 0.47) ** 2))
        yaw = 175 + 90 * np.tanh(3 * t)
        return np.column_stack(
            (
                np.radians((yaw + 180) % 360 - 180),
                np.radians(-50 * close),
                42 + 41 * close,
            )
        )

    def test_balanced_turn_bounds_and_wrap(self):
        from follow360.turns import ease_turns, framed_fov

        camera = self.quick_pass()
        keep = camera.copy()
        result = ease_turns(camera, 30, "portrait", "balanced")
        np.testing.assert_array_equal(camera, keep)
        for sign in (1, -1):
            turn = camera * [sign, sign, 1]
            adjusted = ease_turns(turn, 30, "portrait", "balanced")
            np.testing.assert_allclose(adjusted, result * [sign, sign, 1], atol=1e-6)
            speed = np.diff(np.unwrap(adjusted[:, 0]))
            self.assertLess(
                abs(speed).max(), 0.85 * abs(np.diff(np.unwrap(turn[:, 0]))).max()
            )
            self.assertLess(
                abs(np.diff(adjusted[:, 2])).max(), abs(np.diff(turn[:, 2])).max()
            )
            # The edge crossed the pole before easing. The intended aim
            # must still project well inside the new frame on the close pass.
            tangent = np.tan(
                np.radians(framed_fov(adjusted[:, 2], "portrait", "balanced") / 2)
            )
            edge = abs(adjusted[:, 1]) + np.arctan(tangent * 16 / 9)
            self.assertLess(edge.max(), np.pi / 2)
            old = np.stack([basis(y, p)[2] for y, p, _ in turn])
            pose = np.stack([basis(y, p) for y, p, _ in adjusted])
            x, y, z = np.einsum("nij,nj->ni", pose, old).T
            self.assertTrue(np.all(z > 0))
            self.assertLess(abs(x / z / tangent).max(), 0.5)
            self.assertLess(abs(y / z / tangent * 9 / 16).max(), 0.5)

    def test_turn_speed_uses_seconds_and_output_aspect(self):
        from follow360.turns import ease_turns

        paths = []
        for fps in (24, 30, 60):
            p = self.quick_pass(fps)
            q = ease_turns(p, fps, "portrait", "balanced")
            paths.append(q[:: fps // 6])
            landscape = ease_turns(p, fps, "landscape", "balanced")
            self.assertLess(landscape[2 * fps, 1], q[2 * fps, 1])
        for path in paths[1:]:
            np.testing.assert_allclose(path[:, :2], paths[0][:, :2], atol=0.01)
            np.testing.assert_allclose(path[:, 2], paths[0][:, 2], atol=0.3)

    def test_original_slow_and_short_shots_are_unchanged(self):
        from follow360.turns import ease_turns

        p = self.quick_pass()
        np.testing.assert_array_equal(ease_turns(p, 30, "portrait", "original"), p)
        for n in (1, 2):
            short = p[59 : 59 + n]
            np.testing.assert_array_equal(
                ease_turns(short, 30, "portrait", "balanced"), short
            )
        p[:, 0] = np.radians((np.linspace(170, 200, len(p)) + 180) % 360 - 180)
        np.testing.assert_array_equal(ease_turns(p, 30, "portrait", "balanced"), p)

    def test_turn_before_gyro_and_within_cut(self):
        from follow360.review import camera_ranges

        src = SimpleNamespace(frames=121, fps=30)
        gyro = np.stack([basis(i / 6, np.sin(i / 7)) for i in range(src.frames)])
        still = np.broadcast_to(np.eye(3), gyro.shape)
        shots = [
            [[0, 110, -45, 80], [0.6, 170, -45, 80], [1, -90, -45, 80]],
            [[1.1, -20, -55, 80], [3, -20, -55, 80]],
        ]
        paths = camera_ranges(src, shots, gyro)
        original = camera_ranges(src, shots, gyro, framing="original")
        fixed = camera_ranges(src, shots, still)
        self.assertFalse(np.allclose(paths[0][2], original[0][2]))
        np.testing.assert_array_equal(paths[1][2], original[1][2])
        for (a, b, track), (_, _, level) in zip(paths, fixed):
            actual = track[:, :9].reshape(-1, 3, 3) @ gyro[a:b].transpose(0, 2, 1)
            np.testing.assert_allclose(actual.reshape(-1, 9), level[:, :9], atol=1e-6)

    def test_face_turn_with_and_without_stabilization(self):
        from follow360.export import face_path
        from follow360.stabilize import smooth_camera

        p = self.quick_pass()
        direction = np.stack([basis(y, t)[2] for y, t, _ in p])
        curve = np.column_stack((direction, np.ones(len(p))))
        identity = np.broadcast_to(np.eye(3), (len(p), 3, 3))

        def paths(framing):
            a = face_path(curve, 30, "portrait", framing)
            b = smooth_camera(curve, identity, "portrait", 30, framing)
            return a[:, 1], np.arcsin(b[:, 7])

        for adjusted, original in zip(paths("balanced"), paths("original")):
            self.assertGreater(adjusted.min(), original.min() + 0.1)

    def test_review_framing_matches_export(self):
        from follow360.export import framed_fov
        from follow360.review import review_frame

        frame = np.full((64, 64, 3), 120, np.uint8)
        source = SimpleNamespace(
            frames=5, fps=30, images=lambda start: iter([(start, [frame, frame])])
        )
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch(
                "follow360.review.review_view", return_value=(source, [np.eye(3)], True)
            ),
        ):
            for framing in ("balanced", "original"):
                result = review_frame(
                    source, Path(tmp) / (framing + ".jpg"), 0, 0, 0, 16, framing
                )
                self.assertEqual(
                    result["horizontal_fov"], framed_fov(16, "portrait", framing)
                )

    def test_reviewed_path(self):
        from follow360.review import camera_ranges

        source = SimpleNamespace(frames=60, fps=30)
        rotations = np.tile(np.eye(3), (60, 1, 1))
        shot = [[0, 179, 0, 30], [1, -179, 0, 40]]
        second = [[1.1, 0, 0, 60], [1.8, 0, 0, 60]]
        ranges = camera_ranges(source, [shot, second], rotations)
        self.assertEqual([(a, b) for a, b, _ in ranges], [(0, 31), (33, 55)])
        self.assertLess(ranges[0][2][15, 8], -0.999)
        self.assertAlmostEqual(ranges[0][2][15, 9], 35)
        self.assertAlmostEqual(ranges[1][2][0, 8], 1)
        for invalid in (
            [],
            [shot, shot],
            [[shot[0]]],
            [[shot[0], [2, 0, 0, 30]]],
            [[shot[0], [0.01, 0, 0, 20]]],
            [[shot[0], [1, 0, 0, 0]]],
        ):
            with self.assertRaises(ValueError):
                camera_ranges(source, invalid, rotations)

    def test_camera_order(self):
        from follow360.review import recordings

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for date in ["20260202", "20240101", "20270303"]:
                for lens in ["00", "10"]:
                    if date == "20270303" and lens == "10":
                        continue
                    (root / f"VID_{date}_150000_{lens}_001.insv").touch()
            items = recordings(root)
            self.assertEqual(
                [v["camera_time"] for v in items],
                ["20260202_150000", "20240101_150000"],
            )

    def test_wrap_and_cut(self):
        hits = [
            (n, basis(np.deg2rad(angle), 0)[2], 0.9, 0.02)
            for n, angle in [(0, 179), (2, -179), (10, 90)]
        ]
        ranges = list(timeline(hits, 2, 10, 12, 0.4))
        self.assertEqual(len(ranges), 2)
        self.assertLess(ranges[0][2][1, 2], -0.99)
        self.assertAlmostEqual(ranges[0][2][1, 3], 2)

    def test_subsample_gyro_avoids_turn_jitter(self):
        from follow360.stabilize import _integral_at

        ticks = np.arange(0, 400000, 1000)
        speed = np.array([0.002, -0.001, 0.003])
        values = ticks[:, None] * speed
        frames = 1200 + np.arange(10) * 100100 / 3
        poses = _integral_at(ticks, values, frames)
        np.testing.assert_allclose(poses, frames[:, None] * speed)
        self.assertLess(np.max(np.abs(np.diff(poses, n=2, axis=0))), 1e-9)
        # Rounding to the next tick would alternately integrate 33 or 34 samples.
        rounded = values[np.searchsorted(ticks, frames)]
        self.assertGreater(np.max(np.abs(np.diff(rounded, n=2, axis=0))), 1)
        with self.assertRaises(ValueError):
            _integral_at(ticks, values, np.array([ticks[-1] + 1]))

    def test_readout_compensates_both_lenses(self):
        from follow360.projection import readout_rays, unit
        from follow360.stitch import X3_FOV

        rays = unit(
            np.array(
                [
                    [[0, 0.65, 1], [0, 0, 1], [0, -0.65, 1]],
                    [[0, 0.65, -1], [0, 0, -1], [0, -0.65, -1]],
                ],
                dtype="f",
            )
        )
        omega = np.array([0, 0.012, 0], dtype="f")
        corrected = readout_rays(rays, np.stack([-omega, omega]))
        np.testing.assert_allclose(corrected[:, 1], rays[:, 1], atol=1e-6)
        np.testing.assert_allclose(np.linalg.norm(corrected, axis=-1), 1, atol=1e-6)
        # Undo the known angular velocity at each projected sensor row.
        for row, ref in zip(corrected.reshape(-1, 3), rays.reshape(-1, 3)):
            x, y, z = row
            r = np.hypot(x, y)
            t = -y * np.arctan2(r, abs(z)) / max(r, 1e-7) * 360 / (np.pi * X3_FOV)
            restored = cv2.Rodrigues(-t * omega)[0] @ row
            np.testing.assert_allclose(restored, ref, atol=2e-6)
        self.assertIs(readout_rays(rays, None), rays)
        self.assertIs(readout_rays(rays, np.zeros((2, 3))), rays)

    def test_readout_uses_absolute_frames_and_private_reader(self):
        from follow360.source import Source
        from follow360.stabilize import stabilized_source

        reader = Source.__new__(Source)
        reader.tracks, reader.layout = [0, 1], "pair"
        turns = np.arange(48, dtype="f").reshape(8, 2, 3) * 0.0002
        rotations = np.repeat(np.eye(3)[None], 8, axis=0)

        def read(track, start, step, small):
            for n in range(start, 8, step):
                yield n, np.zeros((64, 64, 3), np.uint8)

        with patch("follow360.stabilize._motion", return_value=(rotations, turns)):
            stable, poses = stabilized_source(reader)
        self.assertIsNone(reader.row_motion)
        self.assertIs(poses, rotations)
        with patch("follow360.source.read", read):
            pairs = list(stable.images(start=2, step=3))
        self.assertEqual([n for n, _ in pairs], [2, 5])
        for n, images in pairs:
            np.testing.assert_array_equal(images.row_motion, turns[n])
        # A cached view entirely outside the overlap must still update its rays.
        first, second = [pair[1] for pair in pairs]
        view = View(first, Lens(), 0, 0, 64, 64, 46)
        old_map = view.maps[0][0][0].copy()
        view.draw(second)
        new_map = View(second, Lens(), 0, 0, 64, 64, 46).maps[0][0][0]
        self.assertFalse(np.array_equal(old_map, new_map))
        np.testing.assert_allclose(view.maps[0][0][0], new_map)

    def test_row_timing_falls_back_at_motion_boundaries(self):
        from follow360.stabilize import (
            GYRO_SCALE,
            READOUT_US,
            _integral_at,
            _row_motion,
        )

        times = np.arange(0, 100001, 1000)
        sums = np.zeros((len(times), 6))
        sums[:, 5] = times
        mid = np.array([500, 30000, 67670, 99000])
        rotations = _row_motion(times, sums, mid, _integral_at(times, sums, mid))
        np.testing.assert_array_equal(rotations[[0, 3]], 0)
        np.testing.assert_allclose(
            rotations[1, :, 0], np.array([1, -1]) * GYRO_SCALE * READOUT_US / 2
        )
        np.testing.assert_allclose(rotations[1], rotations[2])

    def test_gyro_removes_camera_motion(self):
        from follow360.stabilize import smooth_camera

        angles = np.linspace(-1, 1, 31)
        attitude = np.stack([basis(yaw, 0.1 * np.sin(yaw * 10)) for yaw in angles])
        forward = np.array([0.0, 0.0, 1.0])
        hits = [(k, attitude[k].T @ forward, 0.9, 0.1) for k in range(0, 31, 5)]
        _, _, curve = next(timeline(hits, 5, 30, 31, 0.2, attitude=attitude))
        stabilized = smooth_camera(curve, attitude, "portrait")
        world = stabilized[:, :9].reshape(-1, 3, 3) @ attitude.transpose(0, 2, 1)
        np.testing.assert_allclose(
            world, np.broadcast_to(world[0], world.shape), atol=1e-5
        )

    @staticmethod
    def shifted_pair(dx=-10, dy=5):
        """Two mirrored fisheyes with known displacement and opposite tints."""
        from follow360.stitch import ROWS, X3_FOV, R, StitchedPair

        size = 768
        center = (size - 1) / 2
        edge = (size - 1) * 90 / X3_FOV
        y, x = np.indices((size, size), dtype="f") - center
        radius = np.hypot(x, y)
        rng = np.random.default_rng(21)
        dots = rng.integers(50, 195, (ROWS // 4, 32), dtype=np.uint8)
        texture = cv2.resize(dots, (128, ROWS), interpolation=cv2.INTER_LINEAR)
        pair = []
        for side, sign in enumerate((1, -1)):
            u = 64 + sign * (radius / edge - 1) * R - side * dx
            v = np.arctan2(y, sign * x) * R - side * dy
            gray = cv2.remap(
                texture, u, v, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP
            )
            tint = np.array([1 - 0.05 * sign, 1, 1 + 0.04 * sign])
            pair.append(np.rint(gray[..., None] * tint).astype(np.uint8))
        return StitchedPair(pair)

    def test_alignment_and_color_before_tracking(self):
        from follow360.projection import preview
        from follow360.subject import patch

        images = self.shifted_pair()
        np.testing.assert_allclose(
            np.median(images.seam[:, :2], axis=0), [-10, 5], atol=0.3
        )
        self.assertIsNotNone(images.gains)
        np.testing.assert_allclose(images.gains[0], [1.05, 1, 0.96], atol=0.02)
        # The tracker's window must agree with the stitched selection panorama.
        rotation = np.eye(3, dtype="f")
        area = patch(images, rotation, 1170, 350, 60, 100)
        pano = preview(images, Lens(), 1600, rotation)
        np.testing.assert_allclose(area.astype(float), pano[350:450, 1170:1230], atol=4)
        self.assertLess(np.mean(np.ptp(area, axis=2)), 3)

        # Both lenses should resolve the same features at the join.
        def disagreement(frames):
            view = View(frames, Lens(), np.pi / 2, 0, 161, 161, 12)
            maps, _ = view.maps
            a, b = [
                cv2.remap(im, *m, cv2.INTER_LINEAR)[35:125, 75:86, 1]
                for im, m in zip(frames, maps)
            ]
            return np.mean(cv2.absdiff(a, b))

        self.assertLess(disagreement(images), disagreement(list(images)) * 0.35)

    def test_reused_view_updates_stitch_and_respects_manual_lens(self):
        first, second = self.shifted_pair(), self.shifted_pair(8, -3)
        view = View(first, Lens(), np.pi / 2, 0, 97, 97, 24)
        fresh = View(second, Lens(), np.pi / 2, 0, 97, 97, 24)
        np.testing.assert_array_equal(view.draw(second).image, fresh.draw(second).image)
        manual = Lens(lens_fov=200)
        raw = View(list(first), manual, np.pi / 2, 0, 97, 97, 24)
        custom = View(first, manual, np.pi / 2, 0, 97, 97, 24)
        np.testing.assert_array_equal(
            raw.draw(list(first)).image, custom.draw(first).image
        )

    def test_x3_radial_scale(self):
        from follow360.projection import x3_sensor_angle

        rays = np.linspace(0, np.pi, 2049, dtype=np.float32)
        mapped = x3_sensor_angle(rays)
        # Both lens axes and the center of the join must remain fixed.
        np.testing.assert_allclose(mapped[::1024], rays[::1024], atol=1e-6)
        np.testing.assert_allclose(mapped + mapped[::-1], np.pi, atol=1e-6)
        scale = np.diff(mapped) / np.diff(rays)
        self.assertGreater(scale.min(), 0.9)
        self.assertLess(scale.max(), 1.1)
        self.assertLess(abs(mapped - rays).max(), np.radians(1.5))
        # No sudden change of magnification when a feature moves from
        # the edge of one lens to the edge of the opposite lens.
        self.assertLess(abs(np.diff(scale)).max(), 0.005)
        # The inverse map samples fewer sensor pixels per degree near
        # the rim. Using the forward profile here increases the ripple.
        self.assertLess(scale[1024], 0.97)
        self.assertAlmostEqual(float(mapped[1024]), np.pi / 2, places=6)

    def test_x3_projection_uses_same_profile_on_both_sides(self):
        from follow360.projection import projection, x3_sensor_angle

        image = np.zeros((721, 721, 3), dtype=np.uint8)
        angles = np.radians(np.array([[12, 42, 74, 86]], dtype=np.float32))
        x, z = np.sin(angles), np.cos(angles)
        for side, sign in enumerate((1, -1)):
            rays = np.stack((sign * x, np.zeros_like(x), sign * z), -1)
            for lens in (Lens(), Lens(lens_fov=200), Lens(radius=0.93)):
                maps, _ = projection([image, image], lens, rays, 4, 1)
                u, v = maps[side]
                expected = x3_sensor_angle(angles) if lens == Lens() else angles
                radius = 720 * lens.radius / np.radians(lens.lens_fov)
                np.testing.assert_allclose(u, 360 + radius * expected, atol=0.001)
                np.testing.assert_allclose(v, 360, atol=0.001)
        # Ordinary equirectangular inputs already encode the viewing angle.
        rays = np.stack((x, np.zeros_like(x), z), -1)
        for lens in (Lens(), Lens(lens_fov=200)):
            maps, _ = projection([image], lens, rays, 4, 1)
            np.testing.assert_allclose(
                maps[0][0], 360 + 721 * angles / (2 * np.pi), atol=0.001
            )

    def test_sweep_reversal_preserves_overlap_and_limits_stretch(self):
        from follow360.stitch import LENS_FADE, SECTORS, R, aligned_rays

        # A view pans across both lenses and immediately returns. Include
        # a local object offset on top of the common lens calibration.
        ramp = np.arange(-LENS_FADE - 1, LENS_FADE + 2, dtype="f")
        distance = np.concatenate([ramp, ramp[::-1]])[None, :]
        theta = np.pi / 2 + distance * (np.pi / (2 * R))
        table = np.tile(np.array([-18, 6, 1, -20, 6], "f"), (SECTORS, 1))
        _, radial, angular, weight = aligned_rays(
            np.ones_like(theta), np.zeros_like(theta), theta, table
        )
        offset = radial * (2 * R / np.pi)
        np.testing.assert_allclose(offset[abs(distance) <= 10], -9, atol=1e-5)
        np.testing.assert_allclose(angular[distance == 0] * R, 3, atol=1e-5)
        np.testing.assert_allclose(weight[distance == 0], 0.5, atol=1e-5)
        np.testing.assert_allclose(offset[abs(distance) >= LENS_FADE], 0, atol=1e-5)
        np.testing.assert_allclose(offset, offset[:, ::-1])
        # A narrow taper on the full offset used to stretch by over 19%.
        self.assertLess(np.max(np.abs(np.diff(offset))), 0.06)

    def test_steady_seam_handles_missing_evidence(self):
        from follow360.stitch import SECTORS, smooth_matches

        quality = np.ones(SECTORS)
        shifts = np.tile([-12.0, 5.0], (SECTORS, 1))
        first = smooth_matches(shifts, quality)
        np.testing.assert_array_equal(
            first, smooth_matches(shifts, quality, steady=True)
        )
        prior = first.copy()
        prior[30:40, 0] += 6
        weak = quality * (np.arange(SECTORS) < 4)
        old = smooth_matches(shifts, weak, prior)
        stable = smooth_matches(shifts, weak, prior, steady=True)
        np.testing.assert_allclose(stable[:, 3:5], first[:, 3:5], atol=1e-5)
        self.assertLess(
            abs(stable[35, 0] - prior[35, 0]), abs(old[35, 0] - prior[35, 0])
        )
        for _ in range(30):
            stable = smooth_matches(shifts, weak, stable, steady=True)
        self.assertLess(abs(stable[35, 0] - first[35, 0]), 0.05)
        changed = smooth_matches(-shifts, quality, stable, steady=True)
        np.testing.assert_allclose(changed[:, :2], -shifts, atol=0.2)

    def test_stitch_opt_in_and_video_verification(self):
        from examples.demo import generate
        from follow360.checks import verify_export

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "video.mp4"
            generate(path)
            with self.assertRaisesRegex(ValueError, "original lens"):
                Source(path, steady_seam=True)
            result = verify_export(path)
            self.assertEqual(result["frames"], 72)
            self.assertEqual(result["seconds"], 3)
            self.assertFalse(result["audio"])
            with self.assertRaisesRegex(ValueError, "completed MP4"):
                verify_export(Path(tmp) / "missing.mp4")

    def test_stitch_damps_noise_and_follows_large_changes(self):
        from follow360.stitch import SECTORS, smooth_matches, stabilize_offsets

        quality = np.ones(SECTORS)
        shifts = np.tile([-12.0, 5.0], (SECTORS, 1))
        initial = smooth_matches(shifts, quality)
        previous = initial.copy()
        series = []
        for i in range(20):
            noisy = shifts + [(-1) ** i * 0.5, 0]
            previous = smooth_matches(noisy, quality, previous)
            series.append(previous[0, 0])
        self.assertLess(np.std(series), 0.2)
        # Sparse evidence should not reset the entire lens in one frame.
        sparse = smooth_matches(shifts, quality * (np.arange(SECTORS) < 4), initial)
        np.testing.assert_allclose(sparse[:, 3:5], shifts, atol=0.7)
        # A fast local depth change needs an immediate response.
        jumps = np.arange(27, dtype="f")[:, None]
        result = stabilize_offsets(jumps, np.zeros_like(jumps))
        self.assertLess(np.max(abs(result - jumps)), 0.73)
        changed = smooth_matches(-shifts, quality, previous)
        np.testing.assert_allclose(changed[:, :2], -shifts, atol=0.2)
        np.testing.assert_allclose(initial[:, :2], shifts, atol=1e-5)

    def test_stitch_history_is_local_to_continuous_decoding(self):
        from unittest.mock import patch

        from follow360.source import Source

        first = self.shifted_pair()
        second = self.shifted_pair(-9, 5)
        blank = [np.zeros_like(im) for im in first]
        source = Source.__new__(Source)
        source.tracks = [0, 1]
        source.layout = "pair"

        def read(track, start, step, small):
            sequence = [first, second, blank, second, first]
            for i in range(start, len(sequence), step):
                yield i, sequence[i][track]

        with patch("follow360.source.read", read):
            frames = [images for _, images in source.images()]
            self.assertFalse(np.array_equal(frames[1].seam, second.seam))
            self.assertIsNone(frames[2].seam)
            np.testing.assert_array_equal(frames[3].seam, second.seam)
            np.testing.assert_array_equal(
                next(source.images(start=1))[1].seam, second.seam
            )
            sparse = list(source.images(step=3))
            np.testing.assert_array_equal(sparse[1][1].seam, second.seam)

    def test_local_exposure_and_tint(self):
        """Changing lighting around the ring cannot be fixed by one global gain."""
        from follow360.stitch import HALF, ROWS, SECTORS, STEP, color_gains

        y = np.arange(-STEP, ROWS + STEP, dtype="f")[:, None, None]
        x = np.arange(-HALF, HALF + 1, dtype="f")[None, :, None]
        tint = np.array([0.08, 0.05, 0.03], dtype="f")
        difference = np.cos(y * (2 * np.pi / ROWS)) * tint + 0.001 * x
        strips = [165 * np.exp(sign * difference) for sign in (1, -1)]
        seam = np.zeros((SECTORS, 3), dtype="f")
        gains, (left, right) = color_gains(strips, seam)
        corrected = []
        for strip, gain, field in zip(strips, gains, (left, right)):
            half = field.shape[1] // 2
            zone = strip[STEP:-STEP:3, HALF - half : HALF + half + 1]
            corrected.append(zone * gain * np.exp(field))
        error = np.abs(corrected[0] - corrected[1])
        self.assertLess(np.percentile(error, 90), 3)
        # Both ends of the table are neighbours on the sphere.
        np.testing.assert_allclose(left[0], left[-1], atol=0.002)

    def test_preserve_scene_gradient_and_reject_clipping(self):
        from follow360.stitch import HALF, ROWS, SECTORS, STEP, color_gains

        shape = (ROWS + 2 * STEP, 2 * HALF + 1, 3)
        ramp = np.linspace(120, 156, shape[1], dtype="f")
        strip = np.broadcast_to(ramp[None, :, None], shape).copy()
        seam = np.zeros((SECTORS, 3), dtype="f")
        gains, fields = color_gains([strip, strip], seam)
        np.testing.assert_allclose(gains, 1, atol=1e-6)
        np.testing.assert_allclose(fields, 0, atol=1e-6)
        clipped = np.full_like(strip, 255)
        self.assertEqual(color_gains([strip, clipped], seam), (None, None))

    def test_balance_fade_and_wrapping(self):
        from follow360.stitch import COLOR_FADE, COLOR_HALF, R, balance_field

        angles = np.array([[-0.01, 0, 0.01]], dtype="f")
        distance = np.array([[-COLOR_FADE - 1, 0, COLOR_FADE + 1]], dtype="f")
        theta = np.pi / 2 + distance * (np.pi / (2 * R))
        table = np.full((128, 2 * COLOR_HALF + 1, 3), 0.05, dtype="f")
        gain = balance_field(angles, theta, np.ones_like(theta), (table, table))
        np.testing.assert_allclose(gain[0, [0, 2]], 1.0)
        np.testing.assert_allclose(gain[0, 1], np.exp(0.05), rtol=1e-6)

    def test_textureless_pair_falls_back(self):
        from follow360.stitch import StitchedPair

        frames = StitchedPair([np.full((512, 512, 3), n, np.uint8) for n in (85, 95)])
        self.assertIsNone(frames.seam)
        self.assertIsNone(frames.gains)
        view = View(frames, Lens(), np.pi / 2, 0, 51, 51, 20)
        self.assertEqual(view.draw(frames).image[25, 25, 0], 90)

    def test_packed_source_stitches_before_selection(self):
        from follow360.stitch import StitchedPair
        from follow360.subject import attitudes, selection_frame

        lenses = self.shifted_pair()
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder) / "packed.insv"
            with av.open(str(video), "w", format="mp4") as out:
                stream = out.add_stream("libx264", rate=30)
                stream.width, stream.height = 1536, 768
                raw = av.VideoFrame.from_ndarray(np.hstack(lenses), format="bgr24")
                out.mux(stream.encode(raw))
                out.mux(stream.encode())
            source = Source(video)
            _, frame = next(source.images())
            self.assertIsInstance(frame, StitchedPair)
            np.testing.assert_allclose(
                np.median(frame.seam[:, :2], axis=0), [-10, 5], atol=0.4
            )
            selected = selection_frame(source, 0, attitudes(source, False))
            self.assertEqual(selected.shape, (800, 1600, 3))

    def test_seam(self):
        images = [np.full((200, 200, 3), value, np.uint8) for value in (20, 220)]
        v = View(images, Lens(), np.pi / 2, 0, 101, 101, 90)
        stripe = v.draw(images).image[50, :, 0]
        self.assertEqual(tuple(stripe[[0, 50, 100]]), (20, 120, 220))

    def test_media(self):
        with tempfile.TemporaryDirectory() as folder:
            front = Path(folder) / "VID_t_00_001.insv"
            back = Path(folder) / "VID_t_10_001.insv"
            for path in [front, back]:
                with av.open(str(path), "w", format="mp4") as out:
                    v = out.add_stream("libx264", rate=4)
                    v.width = v.height = 128
                    if path == front:
                        a = out.add_stream("aac", rate=48000)
                        a.layout = "stereo"
                    for n in range(12):
                        img = np.full((128, 128, 3), 50 + n * 10, np.uint8)
                        out.mux(
                            v.encode(av.VideoFrame.from_ndarray(img, format="bgr24"))
                        )
                        if path == front:
                            tone = np.sin(
                                2
                                * np.pi
                                * (300 + 100 * (n // 4))
                                * np.arange(12000)
                                / 48000
                            )
                            block = av.AudioFrame.from_ndarray(
                                np.array([tone, tone], np.float32),
                                format="fltp",
                                layout="stereo",
                            )
                            block.sample_rate = 48000
                            out.mux(a.encode(block))
                    out.mux(v.encode())
                    if path == front:
                        out.mux(a.encode())
            self.assertEqual(Source(back).audio, front.resolve())
            self.assertEqual(Source(back, front).tracks[0].path, front.resolve())
            other = back.with_name("VID_t_10_002.insv")
            other.touch()
            with self.assertRaisesRegex(ValueError, "same recording"):
                Source(front, other)
            dest = Path(folder) / "cut.mp4"
            with (
                patch("follow360.export.Matcher") as fake,
                patch.dict(SIZES, portrait=(90, 160)),
            ):
                hit = (np.array([0.0, 0.0, 1.0]), 0.9, 0.1)
                fake.return_value.best.side_effect = [hit] * 4 + [None] * 5 + [hit] * 4
                result = export(front, "unused", dest, Lens(), scans=4, gap=0)
                self.assertEqual(result["cuts_seconds"], [[0, 1], [2, 3]])
                from follow360.checks import verify_export

                self.assertTrue(verify_export(dest)["audio"])
                with av.open(str(dest)) as c:
                    self.assertEqual(c.streams.video[0].frames, 8)
                    samples = np.concatenate(
                        [f.to_ndarray()[0] for f in c.decode(audio=0)]
                    )
                    for i, expected in enumerate([300, 500]):
                        actual = np.abs(
                            np.fft.rfft(samples[i * 48000 : (i + 1) * 48000])
                        ).argmax()
                        self.assertEqual(actual, expected)
                fake.return_value.best.side_effect = None
                fake.return_value.best.return_value = None
                empty = Path(folder) / "empty.mp4"
                with self.assertRaisesRegex(ValueError, "No matches"):
                    export(back, "unused", empty, Lens(), scans=2)
                self.assertFalse(empty.exists())


if __name__ == "__main__":
    cv2.setNumThreads(2)
    unittest.main()

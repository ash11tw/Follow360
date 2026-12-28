"""Summarize uncertain intervals locally. No frame stream goes to the client."""

from pathlib import Path

import av
import cv2
import numpy as np

from .review import save


class TrackCheck:
    """Keep a few representative moments, independent of recording length."""

    def __init__(self, fps):
        self.fps = float(fps)
        self.last = None
        self.events = 0
        self.current = None
        self.worst = []
        self.samples = {}
        self.tiles = {}
        self.gaps = []

    def resumed(self, first_missing, first_match):
        self.gaps.append((first_missing, first_match))

    def observe(self, n, score):
        # These are template similarities, never identity probabilities.
        if score >= 0.65:
            return
        if self.last is None or n - self.last > self.fps:
            self._finish_event()
            self.events += 1
        if self.current is None or score < self.current[0]:
            self.current = (score, n)
        self.last = n

    def _finish_event(self):
        if self.current is not None:
            self.worst = sorted([*self.worst, self.current])[:3]
            self.current = None

    def plan(self, a, b, lost):
        """Choose output frames. A terminal miss is beyond the exported range."""
        self._finish_event()
        self.samples = {a: "Start", (a + b - 1) // 2: "Middle", b - 1: "End"}
        for score, n in self.worst:
            self.samples[min(n, b - 1)] = "Gap" if score < 0 else "Weak"
        for _, resume in self.gaps[:3]:
            if len(self.samples) >= 6:
                break
            self.samples[resume] = "Resumed"
        if lost:
            self.samples[b - 1] = "Last match"
        return {
            "needs_review": bool(self.events or lost or self.gaps),
            "recovered_gaps_seconds": [
                [round(left / self.fps, 4), round(right / self.fps, 4)]
                for left, right in self.gaps
            ],
            "review_events": self.events,
            "review_seconds": sorted(round(n / self.fps, 4) for _, n in self.worst),
        }

    def capture(self, n, image):
        """Take at most six small samples during rendering, without another decode."""
        if n not in self.samples:
            return
        name = self.samples[n]
        alert = name in ("Gap", "Weak", "Last match", "Resumed")
        color = (86, 199, 255) if alert else (203, 237, 243)
        h, w = image.shape[:2]
        width, height = (180, 320) if h > w else (320, 180)
        tile = np.full((height + 32, width, 3), (36, 29, 22), np.uint8)
        tile[:height] = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
        cv2.putText(
            tile,
            f"{n / self.fps:.2f}s  {name}",
            (6, height + 21),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            color,
            1,
            cv2.LINE_AA,
        )
        self.tiles[n] = tile

    def save(self, path):
        tiles = [self.tiles[n] for n in sorted(self.samples)]
        cols = 2 if len(tiles) == 4 else min(3, len(tiles))
        while len(tiles) % cols:
            tiles.append(np.zeros_like(tiles[0]))
        rows = [np.hstack(tiles[i : i + cols]) for i in range(0, len(tiles), cols)]
        return save(np.vstack(rows), path)["path"]


def verify_export(output):
    """Decode a local Follow360 MP4 and report timing without returning frames."""
    path = Path(output).expanduser()
    if not path.is_file() or path.suffix.lower() != ".mp4":
        raise ValueError("Choose a completed MP4 export")
    with av.open(str(path)) as file:
        if len(file.streams.video) != 1 or len(file.streams.audio) > 1:
            raise ValueError("Expected one video stream and at most one audio stream")
        video = file.streams.video[0]
        audio = file.streams.audio[0] if file.streams.audio else None
        if video.name != "h264" or not video.average_rate:
            raise ValueError("Expected constant-rate H.264 video")
        if audio is not None and (
            audio.name != "aac" or audio.rate != 48000 or audio.channels != 2
        ):
            raise ValueError("Expected 48 kHz stereo AAC")
        video.thread_type = "AUTO"
        video.thread_count = 4
        fps = float(video.average_rate)
        count = samples = 0
        streams = [video] if audio is None else [video, audio]
        for frame in file.decode(*streams):
            if frame.is_corrupt or frame.pts is None:
                raise ValueError("Corrupt frame or missing timestamp")
            if isinstance(frame, av.VideoFrame):
                if abs(frame.time - count / fps) > 0.5 / fps:
                    raise ValueError(f"Video timestamp discontinuity at frame {count}")
                count += 1
            else:
                if abs(frame.time - samples / audio.rate) > 1.5 / audio.rate:
                    raise ValueError(
                        f"Audio timestamp discontinuity at sample {samples}"
                    )
                samples += frame.samples
        duration = count / fps
        if not count or (video.frames and video.frames != count):
            raise ValueError("Video did not decode to the expected frame count")
        # The last decoded AAC packet may include up to one block of padding.
        if audio is not None and (
            not samples or abs(samples - duration * audio.rate) > 1025
        ):
            raise ValueError("Audio and video lengths disagree")
        return {
            "frames": count,
            "seconds": round(duration, 6),
            "size": [video.width, video.height],
            "fps": fps,
            "audio": audio is not None,
            "bytes": path.stat().st_size,
        }

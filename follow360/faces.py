"""Local face detection and comparison using OpenCV Zoo weights."""

import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

import cv2
import numpy as np

MODELS = Path(os.environ.get("FOLLOW360_MODELS", Path.home() / ".follow360/models"))
FILES = {
    "yunet": (
        "face_detection_yunet/face_detection_yunet_2023mar.onnx",
        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    ),
    "sface": (
        "face_recognition_sface/face_recognition_sface_2021dec.onnx",
        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
    ),
}


def weights(key):
    name, digest = FILES[key]
    path = MODELS / (key + ".onnx")
    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
        return str(path)
    MODELS.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=MODELS) as tmp:
        dest = Path(tmp) / path.name
        url = (
            "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
            + name
        )
        subprocess.run(["curl", "-fsSL", "--retry", "2", "-o", dest, url], check=True)
        if hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
            raise ValueError(
                f"Unexpected checksum for {key}. Check OpenCV Zoo model version."
            )
        dest.replace(path)
    return str(path)


class Matcher:
    def __init__(self, photo):
        self.detector = cv2.FaceDetectorYN.create(
            weights("yunet"), "", (320, 320), 0.73
        )
        self.model = cv2.FaceRecognizerSF.create(weights("sface"), "")
        img = cv2.imread(str(photo))
        if img is None:
            raise ValueError("Cannot read reference photo. Use a JPEG or PNG.")
        if max(img.shape) > 1400:
            ratio = 1400 / max(img.shape)
            img = cv2.resize(
                img, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA
            )
        faces = self.detect(img)
        if len(faces) != 1:
            raise ValueError(
                f"Found {len(faces)} faces. Crop the photo to one clear face."
            )
        self.target = self.feature(img, faces[0])

    def detect(self, img):
        self.detector.setInputSize((img.shape[1], img.shape[0]))
        faces = self.detector.detect(img)[1]
        return [] if faces is None else faces

    def feature(self, img, face):
        vec = self.model.feature(self.model.alignCrop(img, face)).flatten()
        return vec / np.linalg.norm(vec)

    def best(self, views, threshold):
        hit = None
        for view in views:
            img = view.image
            for face in self.detect(img):
                score = float(self.feature(img, face) @ self.target)
                if score >= threshold:
                    x, y, w, h = face[:4]
                    center = view.direction(x + w / 2, y + h / 2)
                    top = view.direction(x + w / 2, y)
                    size = 2 * np.linalg.norm(top - center)
                    hit = (center, score, size)
                    threshold = score
        return hit

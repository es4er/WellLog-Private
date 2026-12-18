"""MediaPipe FaceMesh blink and mouth-open liveness challenge.

YuNet only exposes five coarse landmarks, which is not enough to reliably
detect a blink or a mouth-open gesture. This module adds a FaceMesh landmarker
that verifies a live person performs a blink and a mouth-open gesture across a
short burst of frames, then returns a single frontal frame for recognition.

The recognition model (SFace) and its 128-dimensional embedding are unchanged,
so existing templates keep working; this only hardens the capture step.
"""

import logging
import os

# Silence the LiteRT/TFLite C++ runtime chatter before mediapipe loads.
os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision

from errors import CaptureError

LOGGER = logging.getLogger("welllog.face")

# FaceMesh landmark indices (478-point topology; the first 468 match the classic
# 468-point topology, the last 10 are iris points we do not use).
LEFT_EYE = (33, 160, 158, 133, 153, 144)
RIGHT_EYE = (362, 385, 387, 263, 373, 380)
MOUTH_TOP = 13
MOUTH_BOTTOM = 14
MOUTH_LEFT = 61
MOUTH_RIGHT = 291

# Minimum burst length and thresholds for the two gestures.
MIN_LIVENESS_FRAMES = 6
EAR_CLOSED = 0.19          # absolute "eyes shut" eye aspect ratio
EAR_CLOSED_RATIO = 0.45    # relative fallback for people with smaller eyes
MAR_OPEN = 0.60            # mouth aspect ratio that counts as "open"


class LivenessDetector:
    """Detects blink + mouth-open gestures and returns a frontal frame."""

    def __init__(self, model_path: str):
        base = mp_python.BaseOptions(model_asset_path=model_path)
        options = vision.FaceLandmarkerOptions(
            base_options=base,
            num_faces=1,
            running_mode=vision.RunningMode.IMAGE,
        )
        self.landmarker = vision.FaceLandmarker.create_from_options(options)

    def close(self) -> None:
        self.landmarker.close()

    def assess(self, images: list[np.ndarray]) -> np.ndarray:
        """Require one blink and one mouth-open gesture, then return a frontal frame."""
        if len(images) < MIN_LIVENESS_FRAMES:
            raise CaptureError("FACE_LIVENESS_FRAMES")
        ears: list[float] = []
        mars: list[float] = []
        for image in images:
            landmarks = self._landmarks(image)
            ears.append(self._ear(landmarks))
            mars.append(self._mar(landmarks))
        self._require_blink(ears)
        self._require_mouth_open(mars)
        frontal = [i for i, mar in enumerate(mars) if mar < MAR_OPEN]
        if not frontal:
            raise CaptureError("FACE_LIVENESS_MOUTH")
        return images[max(frontal, key=lambda i: ears[i])]

    def _landmarks(self, image: np.ndarray):
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        result = self.landmarker.detect(mp_image)
        if not result.face_landmarks:
            raise CaptureError("FACE_NOT_FOUND")
        if len(result.face_landmarks) != 1:
            raise CaptureError("FACE_MULTIPLE_FACES")
        return result.face_landmarks[0]

    def _ear(self, landmarks) -> float:
        left = self._aspect_ratio(self._points(landmarks, LEFT_EYE))
        right = self._aspect_ratio(self._points(landmarks, RIGHT_EYE))
        return (left + right) / 2.0

    def _mar(self, landmarks) -> float:
        top = self._point(landmarks, MOUTH_TOP)
        bottom = self._point(landmarks, MOUTH_BOTTOM)
        left = self._point(landmarks, MOUTH_LEFT)
        right = self._point(landmarks, MOUTH_RIGHT)
        vertical = float(np.linalg.norm(top - bottom))
        horizontal = float(np.linalg.norm(left - right))
        return vertical / max(horizontal, 1e-6)

    def _require_blink(self, ears: list[float]) -> None:
        baseline = float(np.median(ears))
        closed = max(min(EAR_CLOSED, baseline * EAR_CLOSED_RATIO), 0.08)
        for i in range(1, len(ears) - 1):
            if ears[i] < closed and ears[i - 1] > closed and ears[i + 1] > closed:
                return
        raise CaptureError("FACE_LIVENESS_BLINK")

    def _require_mouth_open(self, mars: list[float]) -> None:
        if max(mars) < MAR_OPEN:
            raise CaptureError("FACE_LIVENESS_MOUTH")

    @staticmethod
    def _points(landmarks, indices) -> np.ndarray:
        return np.array([(landmarks[i].x, landmarks[i].y) for i in indices], dtype=np.float32)

    @staticmethod
    def _point(landmarks, index) -> np.ndarray:
        return np.array([landmarks[index].x, landmarks[index].y], dtype=np.float32)

    @staticmethod
    def _aspect_ratio(points: np.ndarray) -> float:
        # Eye aspect ratio (Soukupova & Cech): (|p2-p6| + |p3-p5|) / (2 * |p1-p4|).
        a = float(np.linalg.norm(points[1] - points[5]))
        b = float(np.linalg.norm(points[2] - points[4]))
        c = float(np.linalg.norm(points[0] - points[3]))
        return (a + b) / (2.0 * max(c, 1e-6))

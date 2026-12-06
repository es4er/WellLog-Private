import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from errors import CaptureError
from liveness import (
    LEFT_EYE,
    MOUTH_BOTTOM,
    MOUTH_LEFT,
    MOUTH_RIGHT,
    MOUTH_TOP,
    RIGHT_EYE,
    LivenessDetector,
    MIN_LIVENESS_FRAMES,
)


def lm(x, y):
    return SimpleNamespace(x=x, y=y, z=0.0)


def eye_points(openness):
    # openness 1 -> EAR ~1.0 (open); openness 0 -> EAR ~0.1 (closed).
    v = 0.004 + 0.036 * openness
    return [lm(0.30, 0.50), lm(0.32, 0.50 - v), lm(0.36, 0.50 - v),
            lm(0.38, 0.50), lm(0.36, 0.50 + v), lm(0.32, 0.50 + v)]


def build(eye_open, mouth_open):
    points = [lm(0.0, 0.0) for _ in range(478)]
    for idx, p in zip(LEFT_EYE, eye_points(eye_open)):
        points[idx] = p
    for idx, p in zip(RIGHT_EYE, eye_points(eye_open)):
        points[idx] = p
    v = 0.01 + 0.05 * mouth_open
    mouth = (lm(0.50, 0.70 - v), lm(0.50, 0.70 + v), lm(0.42, 0.70), lm(0.58, 0.70))
    for idx, p in zip((MOUTH_TOP, MOUTH_BOTTOM, MOUTH_LEFT, MOUTH_RIGHT), mouth):
        points[idx] = p
    return points


class LivenessTests(unittest.TestCase):
    def setUp(self):
        self.detector = object.__new__(LivenessDetector)

    def test_ear_distinguishes_open_and_closed_eyes(self):
        self.assertGreater(
            self.detector._ear(build(1.0, 0.0)),
            self.detector._ear(build(0.0, 0.0)) * 5,
        )

    def test_mar_distinguishes_open_and_closed_mouth(self):
        self.assertGreater(
            self.detector._mar(build(1.0, 1.0)),
            self.detector._mar(build(1.0, 0.0)) * 4,
        )

    def test_assess_accepts_blink_and_mouth_and_returns_frontal_frame(self):
        sequence = [build(1.0, 0.0), build(0.0, 0.0), build(1.0, 0.0),
                    build(1.0, 1.0), build(1.0, 1.0), build(1.0, 0.0)]
        images = [f"img{i}" for i in range(len(sequence))]
        self.detector._landmarks = Mock(side_effect=list(sequence))
        self.assertEqual(self.detector.assess(images), "img0")

    def test_assess_rejects_missing_blink(self):
        sequence = [build(1.0, 0.0)] * 8
        images = [f"img{i}" for i in range(len(sequence))]
        self.detector._landmarks = Mock(side_effect=list(sequence))
        with self.assertRaisesRegex(CaptureError, "FACE_LIVENESS_BLINK"):
            self.detector.assess(images)

    def test_assess_rejects_missing_mouth_open(self):
        sequence = [build(1.0, 0.0), build(0.0, 0.0), build(1.0, 0.0),
                    build(1.0, 0.0), build(1.0, 0.0), build(1.0, 0.0)]
        images = [f"img{i}" for i in range(len(sequence))]
        self.detector._landmarks = Mock(side_effect=list(sequence))
        with self.assertRaisesRegex(CaptureError, "FACE_LIVENESS_MOUTH"):
            self.detector.assess(images)

    def test_assess_rejects_too_few_frames(self):
        images = ["img0", "img1"]
        self.detector._landmarks = Mock()
        with self.assertRaisesRegex(CaptureError, "FACE_LIVENESS_FRAMES"):
            self.detector.assess(images)
        self.detector._landmarks.assert_not_called()

    def test_assess_requires_minimum_frame_count(self):
        self.assertEqual(MIN_LIVENESS_FRAMES, 6)

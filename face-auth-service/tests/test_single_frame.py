import unittest
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from engine import CaptureError, FaceEngine, MAX_FRAMES


def landmarks(yaw):
    return np.array([50, 50, 200, 200, 100, 100, 200, 100,
                     150 + 100 * yaw, 150, 115, 190, 185, 190, 0.99], dtype=np.float32)


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.engine = object.__new__(FaceEngine)
        self.engine.lock = Lock()
        self.engine.threshold = 0.50
        self.engine.liveness = Mock()
        self.image = np.zeros((320, 320, 3), dtype=np.uint8)
        self.vector = np.zeros(128, dtype=np.float32)
        self.vector[0] = 1

    def test_burst_of_frames_selects_frontal_frame_and_embeds(self):
        frames = tuple(f"frame{i}" for i in range(8))
        self.engine.liveness.assess.return_value = self.image
        with patch('engine.decode_frame', return_value=self.image) as decode, \
                patch.object(self.engine, '_detect', return_value=landmarks(0)) as detect, \
                patch.object(self.engine, '_check_quality') as quality, \
                patch.object(self.engine, '_embedding', return_value=self.vector) as embedding:
            result = self.engine._capture(frames)
            np.testing.assert_array_equal(result, self.vector)
            self.assertEqual(decode.call_count, len(frames))
            self.engine.liveness.assess.assert_called_once()
            detect.assert_called_once_with(self.image)
            quality.assert_called_once()
            embedding.assert_called_once()

    def test_sideways_face_is_still_rejected_after_liveness(self):
        self.engine.liveness.assess.return_value = self.image
        frames = tuple(f"frame{i}" for i in range(8))
        for yaw in (-0.25, 0.25):
            with self.subTest(yaw=yaw), patch('engine.decode_frame', return_value=self.image), \
                    patch.object(self.engine, '_detect', return_value=landmarks(yaw)), \
                    patch.object(self.engine, '_embedding') as embedding:
                with self.assertRaisesRegex(CaptureError, 'FACE_CENTER_REQUIRED'):
                    self.engine._capture(frames)
                embedding.assert_not_called()

    def test_empty_or_too_many_frames_are_rejected(self):
        for frames in ((), tuple(f"f{i}" for i in range(MAX_FRAMES + 1))):
            with self.subTest(frames=frames), patch('engine.decode_frame') as decode:
                with self.assertRaisesRegex(CaptureError, 'FACE_INVALID_CAPTURE'):
                    self.engine._capture(frames)
                decode.assert_not_called()

    def test_liveness_failure_is_propagated(self):
        self.engine.liveness.assess.side_effect = CaptureError('FACE_LIVENESS_BLINK')
        frames = tuple(f"f{i}" for i in range(8))
        with patch('engine.decode_frame', return_value=self.image), \
                patch.object(self.engine, '_embedding') as embedding:
            with self.assertRaisesRegex(CaptureError, 'FACE_LIVENESS_BLINK'):
                self.engine._capture(frames)
            embedding.assert_not_called()

    def test_match_uses_one_vector_and_preserves_the_existing_threshold(self):
        other = np.zeros(128, dtype=np.float32)
        other[1] = 1
        for stored, expected in ((self.vector, True), (other, False)):
            with self.subTest(expected=expected), patch.object(self.engine, '_capture', return_value=self.vector), \
                    patch.object(self.engine, '_record', return_value=SimpleNamespace(vector=stored.tolist())):
                self.assertEqual(self.engine.verify(123, ('front',)), expected)

    def test_unenrolled_account_does_not_match(self):
        with patch.object(self.engine, '_capture', return_value=self.vector), \
                patch.object(self.engine, '_record', return_value=None):
            self.assertFalse(self.engine.verify(123, ('front',)))

    def test_quality_rejects_dark_image(self):
        dark = np.zeros((320, 320, 3), dtype=np.uint8)
        with self.assertRaisesRegex(CaptureError, 'FACE_TOO_DARK'):
            self.engine._check_quality(dark, landmarks(0))

    def test_quality_rejects_blurry_image(self):
        flat = np.full((320, 320, 3), 160, dtype=np.uint8)
        with self.assertRaisesRegex(CaptureError, 'FACE_BLURRY'):
            self.engine._check_quality(flat, landmarks(0))

    def test_quality_accepts_textured_bright_image(self):
        rng = np.random.default_rng(42)
        textured = rng.integers(0, 255, (320, 320, 3), dtype=np.uint8)
        self.engine._check_quality(textured, landmarks(0))

    def test_enrollment_stores_the_single_frontal_vector(self):
        self.engine.database = Mock()
        with patch.object(self.engine, '_capture', return_value=self.vector):
            self.assertTrue(self.engine.enroll(123, ('front',))['enrolled'])
        point = self.engine.database.upsert.call_args.kwargs['points'][0]
        self.assertEqual(point.id, 123)
        np.testing.assert_array_equal(point.vector, self.vector)

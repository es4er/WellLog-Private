import unittest
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from engine import CaptureError, FaceEngine


def landmarks(yaw):
    return np.array([50, 50, 200, 200, 100, 100, 200, 100,
                     150 + 100 * yaw, 150, 115, 190, 185, 190, 0.99], dtype=np.float32)


class SingleFrameTests(unittest.TestCase):
    def setUp(self):
        self.engine = object.__new__(FaceEngine)
        self.engine.lock = Lock()
        self.engine.threshold = 0.50
        self.image = np.zeros((320, 320, 3), dtype=np.uint8)
        self.vector = np.zeros(128, dtype=np.float32)
        self.vector[0] = 1

    def test_one_frontal_photo_is_enough_without_any_second_capture(self):
        for yaw in (-0.10, 0, 0.10):
            with self.subTest(yaw=yaw), patch('engine.decode_frame', return_value=self.image) as decode, \
                    patch.object(self.engine, '_detect', return_value=landmarks(yaw)) as detect, \
                    patch.object(self.engine, '_embedding', return_value=self.vector) as embedding:
                result = self.engine._capture(('front',))
                np.testing.assert_array_equal(result, self.vector)
                decode.assert_called_once_with('front')
                detect.assert_called_once()
                embedding.assert_called_once()

    def test_sideways_face_is_still_rejected(self):
        for yaw in (-0.25, 0.25):
            with self.subTest(yaw=yaw), patch('engine.decode_frame', return_value=self.image), \
                    patch.object(self.engine, '_detect', return_value=landmarks(yaw)), \
                    patch.object(self.engine, '_embedding') as embedding:
                with self.assertRaisesRegex(CaptureError, 'FACE_CENTER_REQUIRED'):
                    self.engine._capture(('front',))
                embedding.assert_not_called()

    def test_empty_or_multiple_frames_are_rejected(self):
        for frames in ((), ('front', 'another')):
            with self.subTest(frames=frames), patch('engine.decode_frame') as decode:
                with self.assertRaisesRegex(CaptureError, 'FACE_INVALID_CAPTURE'):
                    self.engine._capture(frames)
                decode.assert_not_called()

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

    def test_enrollment_stores_the_single_frontal_vector(self):
        self.engine.database = Mock()
        with patch.object(self.engine, '_capture', return_value=self.vector):
            self.assertTrue(self.engine.enroll(123, ('front',))['enrolled'])
        point = self.engine.database.upsert.call_args.kwargs['points'][0]
        self.assertEqual(point.id, 123)
        np.testing.assert_array_equal(point.vector, self.vector)


if __name__ == '__main__':
    unittest.main()

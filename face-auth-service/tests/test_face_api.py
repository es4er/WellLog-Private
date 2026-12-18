import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import main


TEST_KEY = "test-only-service-key-for-unit-tests"
PROFILE_PATH = "/internal/face/profiles/123"
BURST = ("Zm9v", "YmFy", "Zm9v", "YmFy", "Zm9v", "YmFy")  # 6 valid frames


class FaceApiTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"FACE_SERVICE_KEY": TEST_KEY}))
        self.engine = self.enterContext(patch("main.FaceEngine")).return_value
        self.client = self.enterContext(TestClient(main.app, raise_server_exceptions=False))
        self.headers = {"X-Face-Service-Key": TEST_KEY}

    def test_rejects_unauthorized_capture_before_parsing(self):
        response = self.client.put(PROFILE_PATH, content=b"invalid JSON")
        self.assertEqual(response.status_code, 403)
        self.engine.enroll.assert_not_called()

    def test_invalid_capture_does_not_expose_request_body(self):
        frames = ["private-input", "second-private-input"]
        response = self.client.put(PROFILE_PATH, headers=self.headers, json={"frames": frames})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"detail": "FACE_INVALID_CAPTURE"})
        self.engine.enroll.assert_not_called()

    def test_forwards_verified_shape_and_selected_account(self):
        self.engine.verify.return_value = False
        response = self.client.post(
            PROFILE_PATH + "/verify",
            headers=self.headers,
            json={"frames": list(BURST)},
        )
        self.assertEqual(response.json(), {"matched": False})
        self.engine.verify.assert_called_once_with(123, BURST)

    def test_enrollment_accepts_a_burst_of_frames(self):
        self.engine.enroll.return_value = {"enrolled": True, "updatedAt": "2026-11-22T00:00:00Z"}
        response = self.client.put(PROFILE_PATH, headers=self.headers, json={"frames": list(BURST)})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["enrolled"])
        self.engine.enroll.assert_called_once_with(123, BURST)

    def test_rejects_too_few_frames_and_legacy_payloads(self):
        for payload in ({"frames": []}, {"frames": ["Zm9v", "YmFy"]},
                        {"frames": ["Zm9v"], "direction": "LEFT"}, {"frames": [None]}):
            for method, path in ((self.client.put, PROFILE_PATH), (self.client.post, PROFILE_PATH + "/verify")):
                with self.subTest(payload=payload, path=path):
                    response = method(path, headers=self.headers, json=payload)
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.json(), {"detail": "FACE_INVALID_CAPTURE"})
        self.engine.enroll.assert_not_called()
        self.engine.verify.assert_not_called()

    def test_oversized_body_is_rejected(self):
        response = self.client.put(
            PROFILE_PATH,
            headers={**self.headers, "Content-Type": "application/json"},
            content=b"x" * (main.MAX_CAPTURE_BODY + 1),
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"detail": "FACE_INVALID_CAPTURE"})
        self.engine.enroll.assert_not_called()

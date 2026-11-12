"""OpenCV capture processing and private per-account Qdrant template storage."""

import base64
import binascii
from datetime import datetime, timezone
import os
from pathlib import Path
from threading import Lock

# Configure OpenCV before import so an oversized JPEG is rejected before decoding.
os.environ["OPENCV_IO_MAX_IMAGE_WIDTH"] = "1920"
os.environ["OPENCV_IO_MAX_IMAGE_HEIGHT"] = "1920"
os.environ["OPENCV_IO_MAX_IMAGE_PIXELS"] = "2073600"

import cv2
import numpy as np
from qdrant_client import QdrantClient, models

from download_models import MODELS, matches

MODEL_VERSION = "yunet-2023mar+sface-2021dec"
VECTOR_SIZE = 128
MAX_FRAME_BYTES = 500_000
MAX_BASE64_LENGTH = 4 * ((MAX_FRAME_BYTES + 2) // 3)
MIN_FACE_EDGE = 80
CENTER_YAW_LIMIT = 0.16
TURN_YAW_MINIMUM = 0.14
TURN_YAW_DELTA = 0.12
SAME_CAPTURE_THRESHOLD = 0.45
COLLECTION = "welllog_face_sface_2021dec"


class CaptureError(Exception):
    """A capture problem that can be shown to the user."""


def decode_frame(encoded: str) -> np.ndarray:
    try:
        jpeg = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as error:
        raise CaptureError("FACE_INVALID_CAPTURE") from error
    if len(jpeg) > MAX_FRAME_BYTES or not jpeg.startswith(b"\xff\xd8\xff"):
        raise CaptureError("FACE_INVALID_CAPTURE")
    try:
        image = cv2.imdecode(
            np.frombuffer(jpeg, dtype=np.uint8),
            cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION,
        )
    except cv2.error as error:
        raise CaptureError("FACE_INVALID_CAPTURE") from error
    if image is None or min(image.shape[:2]) < MIN_FACE_EDGE:
        raise CaptureError("FACE_INVALID_CAPTURE")
    return image


def yaw_from_landmarks(face: np.ndarray) -> float:
    eyes = sorted((face[4:6], face[6:8]), key=lambda eye: eye[0])
    eye_axis = eyes[1] - eyes[0]
    squared_eye_span = float(eye_axis @ eye_axis)
    if squared_eye_span < 1.0:
        raise CaptureError("FACE_INVALID_CAPTURE")
    nose_offset = face[8:10] - (eyes[0] + eyes[1]) / 2
    return float(nose_offset @ eye_axis) / squared_eye_span


def unit_vector(vector: np.ndarray) -> np.ndarray:
    vector = np.asarray(vector, dtype=np.float32).reshape(-1)
    norm = np.linalg.norm(vector)
    if vector.size != VECTOR_SIZE or not np.isfinite(norm) or norm <= 0:
        raise CaptureError("FACE_INVALID_CAPTURE")
    return vector / norm


class FaceEngine:
    def __init__(self, model_dir: Path, vector_dir: Path, threshold: float):
        paths = []
        for _, filename, size, sha256 in MODELS:
            path = model_dir / filename
            if not matches(path, size, sha256):
                raise RuntimeError(f"Model missing or invalid: {filename}. Run download_models.py.")
            paths.append(str(path))
        self.detector = cv2.FaceDetectorYN.create(paths[0], "", (320, 320), 0.85, 0.3, 5000)
        self.recognizer = cv2.FaceRecognizerSF.create(paths[1], "")
        self.threshold = threshold

        # OpenCV changes detector input size per request. Qdrant local's SQLite
        # connection also needs serialized access across FastAPI worker threads.
        self.lock = Lock()
        vector_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.database = QdrantClient(path=str(vector_dir), force_disable_check_same_thread=True)
        try:
            if not self.database.collection_exists(COLLECTION):
                self.database.create_collection(
                    collection_name=COLLECTION,
                    vectors_config=models.VectorParams(size=VECTOR_SIZE, distance=models.Distance.COSINE),
                )
        except Exception:
            self.database.close()
            raise

    def close(self) -> None:
        self.database.close()

    def profile(self, user_id: int) -> dict:
        with self.lock:
            record = self._record(user_id, with_vectors=False)
            if record is None:
                return {"enrolled": False, "updatedAt": None}
            return {"enrolled": True, "updatedAt": record.payload["updatedAt"]}

    def enroll(self, user_id: int, frames: tuple[str, str], direction: str) -> dict:
        with self.lock:
            frontal, turned = self._capture(frames, direction)
            template = unit_vector(frontal + turned)
            updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            self.database.upsert(
                collection_name=COLLECTION,
                points=[models.PointStruct(
                    id=user_id,
                    vector=template.tolist(),
                    payload={"model": MODEL_VERSION, "updatedAt": updated_at},
                )],
                wait=True,
            )
            return {"enrolled": True, "updatedAt": updated_at}

    def delete(self, user_id: int) -> None:
        with self.lock:
            self.database.delete(
                collection_name=COLLECTION,
                points_selector=models.PointIdsList(points=[user_id]),
                wait=True,
            )

    def verify(self, user_id: int, frames: tuple[str, str], direction: str) -> bool:
        with self.lock:
            # Validate captures before checking enrollment to keep errors consistent.
            captured = self._capture(frames, direction)
            record = self._record(user_id, with_vectors=True)
            if record is None:
                return False
            template = np.asarray(record.vector, dtype=np.float32)
            return all(float(frame @ template) >= self.threshold for frame in captured)

    def _record(self, user_id: int, *, with_vectors: bool):
        records = self.database.retrieve(
            collection_name=COLLECTION,
            ids=[user_id],
            with_payload=True,
            with_vectors=with_vectors,
        )
        if not records or (records[0].payload or {}).get("model") != MODEL_VERSION:
            return None
        return records[0]

    def _capture(self, frames: tuple[str, str], direction: str) -> tuple[np.ndarray, np.ndarray]:
        frontal_image, turned_image = (decode_frame(frame) for frame in frames)
        frontal_face = self._detect(frontal_image)
        turned_face = self._detect(turned_image)
        frontal_yaw = yaw_from_landmarks(frontal_face)
        turned_yaw = yaw_from_landmarks(turned_face)
        if abs(frontal_yaw) > CENTER_YAW_LIMIT:
            raise CaptureError("FACE_CENTER_REQUIRED")
        direction_sign = -1 if direction == "LEFT" else 1
        if (direction_sign * turned_yaw < TURN_YAW_MINIMUM
                or direction_sign * (turned_yaw - frontal_yaw) < TURN_YAW_DELTA):
            raise CaptureError("FACE_TURN_REQUIRED")

        frontal = self._embedding(frontal_image, frontal_face)
        turned = self._embedding(turned_image, turned_face)
        if float(frontal @ turned) < SAME_CAPTURE_THRESHOLD:
            raise CaptureError("FACE_INCONSISTENT")
        return frontal, turned

    def _detect(self, image: np.ndarray) -> np.ndarray:
        height, width = image.shape[:2]
        self.detector.setInputSize((width, height))
        _, faces = self.detector.detect(image)
        if faces is None or len(faces) == 0:
            raise CaptureError("FACE_NOT_FOUND")
        if len(faces) != 1:
            raise CaptureError("FACE_MULTIPLE_FACES")
        if min(faces[0][2:4]) < MIN_FACE_EDGE:
            raise CaptureError("FACE_TOO_SMALL")
        return faces[0]

    def _embedding(self, image: np.ndarray, face: np.ndarray) -> np.ndarray:
        aligned = self.recognizer.alignCrop(image, face)
        return unit_vector(self.recognizer.feature(aligned))

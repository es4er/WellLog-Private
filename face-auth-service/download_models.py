"""Download and verify the two OpenCV Zoo ONNX weights used by WellLog."""

import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen


ZOO_REVISION = "48b10fa505aeb51fbd127fc60a5c660040e823b7"
ZOO_URL = f"https://media.githubusercontent.com/media/opencv/opencv_zoo/{ZOO_REVISION}/models"
MODELS = (
    (
        "face_detection_yunet",
        "face_detection_yunet_2023mar.onnx",
        232_589,
        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    ),
    (
        "face_recognition_sface",
        "face_recognition_sface_2021dec.onnx",
        38_696_353,
        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
    ),
)
# MediaPipe FaceLandmarker (liveness): (filename, size, sha256, full URL).
LIVENESS_MODEL = (
    "face_landmarker.task",
    3_758_596,
    "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
)
DEFAULT_MODEL_DIR = Path(__file__).resolve().parent / "models"


def model_directory() -> Path:
    return Path(os.environ.get("FACE_MODEL_DIR", str(DEFAULT_MODEL_DIR))).expanduser()


def matches(path: Path, size: int, sha256: str) -> bool:
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as model:
        return hashlib.file_digest(model, "sha256").hexdigest() == sha256


def _download(directory: Path, filename: str, size: int, sha256: str, source: str) -> None:
    target = directory / filename
    if matches(target, size, sha256):
        print(f"Verified {filename}")
        return
    temporary = None
    try:
        with NamedTemporaryFile(dir=directory, delete=False) as download:
            temporary = Path(download.name)
            with urlopen(source, timeout=60) as response:
                total = 0
                while chunk := response.read(256 * 1024):
                    total += len(chunk)
                    if total > size:
                        raise ValueError(f"Unexpected model size for {filename}")
                    download.write(chunk)
        if not matches(temporary, size, sha256):
            raise ValueError(f"Model SHA-256 or size mismatch for {filename}")
        temporary.replace(target)
        print(f"Downloaded and verified {filename}")
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def download_models(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for folder, filename, size, sha256 in MODELS:
        _download(directory, filename, size, sha256, f"{ZOO_URL}/{folder}/{filename}")
    filename, size, sha256, source = LIVENESS_MODEL
    _download(directory, filename, size, sha256, source)


if __name__ == "__main__":
    download_models(model_directory())

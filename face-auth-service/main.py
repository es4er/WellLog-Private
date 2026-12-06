"""Internal API for the WellLog face authentication service."""

from contextlib import asynccontextmanager
from hmac import compare_digest
import logging
import os
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Path as PathParameter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from download_models import model_directory
from engine import CaptureError, FaceEngine, MAX_BASE64_LENGTH, MAX_FRAMES, MODEL_VERSION
from liveness import MIN_LIVENESS_FRAMES


MAX_CAPTURE_BODY = 4_000_000
DEFAULT_VECTOR_DIR = Path(__file__).resolve().parent / "data" / "vectors"
LOGGER = logging.getLogger("welllog.face")
UserId = Annotated[int, PathParameter(gt=0, le=2**63 - 1)]
Frame = Annotated[str, StringConstraints(min_length=4, max_length=MAX_BASE64_LENGTH)]


class Capture(BaseModel):
    model_config = ConfigDict(extra="forbid")
    frames: tuple[Frame, ...] = Field(min_length=MIN_LIVENESS_FRAMES, max_length=MAX_FRAMES)


class Profile(BaseModel):
    enrolled: bool
    updatedAt: str | None


class Verification(BaseModel):
    matched: bool


@asynccontextmanager
async def lifespan(app: FastAPI):
    key = os.environ.get("FACE_SERVICE_KEY", "")
    if len(key) < 32:
        raise RuntimeError("Set FACE_SERVICE_KEY to a shared secret of at least 32 characters.")
    threshold = float(os.environ.get("FACE_MATCH_THRESHOLD", "0.50"))
    if not 0.36 <= threshold <= 0.90:
        raise RuntimeError("FACE_MATCH_THRESHOLD must be between 0.36 and 0.90.")
    vector_dir = Path(os.environ.get("FACE_VECTOR_DIR", str(DEFAULT_VECTOR_DIR))).expanduser()
    engine = FaceEngine(model_directory(), vector_dir, threshold)
    app.state.engine = engine
    app.state.service_key = key.encode("utf-8")
    try:
        yield
    finally:
        engine.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def authorize(request: Request, x_face_service_key: Annotated[str | None, Header()] = None) -> None:
    supplied = (x_face_service_key or "").encode("utf-8")
    if not compare_digest(supplied, request.app.state.service_key):
        raise HTTPException(status_code=403, detail="FACE_SERVICE_FORBIDDEN")


async def read_capture(request: Request) -> Capture:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(status_code=400, detail="FACE_INVALID_CAPTURE")
    size = request.headers.get("content-length")
    if size and size.isdecimal() and int(size) > MAX_CAPTURE_BODY:
        raise HTTPException(status_code=400, detail="FACE_INVALID_CAPTURE")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_CAPTURE_BODY:
            raise HTTPException(status_code=400, detail="FACE_INVALID_CAPTURE")
        body.extend(chunk)
    try:
        return Capture.model_validate_json(body)
    except ValidationError:
        raise HTTPException(status_code=400, detail="FACE_INVALID_CAPTURE") from None


def engine_call(operation, *args):
    try:
        return operation(*args)
    except CaptureError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except Exception as error:
        LOGGER.error("Face operation %s failed (%s)", operation.__name__, type(error).__name__)
        raise HTTPException(status_code=503, detail="FACE_SERVICE_UNAVAILABLE") from None


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ready", "model": MODEL_VERSION}


profiles = APIRouter(prefix="/internal/face/profiles", dependencies=[Depends(authorize)])


@profiles.get("/{user_id}", response_model=Profile)
def profile(user_id: UserId, request: Request):
    return engine_call(request.app.state.engine.profile, user_id)


@profiles.put("/{user_id}", response_model=Profile)
def enroll(user_id: UserId, request: Request, capture: Annotated[Capture, Depends(read_capture)]):
    return engine_call(request.app.state.engine.enroll, user_id, capture.frames)


@profiles.delete("/{user_id}", status_code=204)
def delete(user_id: UserId, request: Request) -> Response:
    engine_call(request.app.state.engine.delete, user_id)
    return Response(status_code=204)


@profiles.post("/{user_id}/verify", response_model=Verification)
def verify(user_id: UserId, request: Request, capture: Annotated[Capture, Depends(read_capture)]):
    matched = engine_call(request.app.state.engine.verify, user_id, capture.frames)
    return {"matched": matched}


app.include_router(profiles)

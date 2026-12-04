import logging
import os
import threading
import time
from pathlib import Path

from azure.core.exceptions import ClientAuthenticationError
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from openai import APIConnectionError, APIStatusError, APITimeoutError, AuthenticationError, RateLimitError
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.formparsers import MultiPartParser
from starlette.types import ASGIApp, Receive, Scope, Send

from . import recognition
from .geometry import measure
from .markers import CalibrationError
from .imaging import MAX_BYTES, grid_candidates, normalize_image
from .models import AnalysisResult, MeasurementRequest, MeasurementResult

logger = logging.getLogger("audiogram")
logging.basicConfig(level=logging.INFO)
for library in ("azure", "httpx", "httpcore", "openai"):
    logging.getLogger(library).setLevel(logging.WARNING)

app = FastAPI(title="Audiogram Digitizer", docs_url=None, redoc_url=None)
recognition_slots = threading.BoundedSemaphore(2)
upload_slots = threading.BoundedSemaphore(2)
# Keep bounded image uploads in memory instead of spooling patient scans to disk.
MultiPartParser.max_file_size = MAX_BYTES + 1


class RequestLimit:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        upload = scope.get("path") in {"/api/prepare", "/api/analyze"}
        if upload and not upload_slots.acquire(blocking=False):
            return await JSONResponse(
                {"detail": "Image processing is busy. Retry shortly."}, status_code=429,
            )(scope, receive, send)
        total = 0

        async def limited_receive():
            nonlocal total
            message = await receive()
            total += len(message.get("body", b""))
            if total > MAX_BYTES + 1024 * 1024:
                raise HTTPException(413, "Request exceeds the upload limit.")
            return message

        try:
            await self.app(scope, limited_receive, send)
        finally:
            if upload:
                upload_slots.release()


app.add_middleware(RequestLimit)


@app.middleware("http")
async def privacy_headers(request: Request, call_next):
    if request.method == "POST":
        length = request.headers.get("content-length")
        if length:
            try:
                if int(length) > MAX_BYTES + 1024 * 1024:
                    return JSONResponse({"detail": "Request exceeds the upload limit."}, status_code=413)
            except ValueError:
                return JSONResponse({"detail": "Invalid content length."}, status_code=400)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.get("/api/health")
def health():
    return {"status": "ok", "application": "audiogram", "recognition_configured": recognition.configured(),
            "persistence": "none", "review_required": True}


@app.post("/api/measure", response_model=MeasurementResult)
def remeasure(body: MeasurementRequest):
    try:
        return measure(body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


async def read_image(file: UploadFile):
    try:
        data = await file.read(MAX_BYTES + 1)
        return await run_in_threadpool(normalize_image, data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        await file.close()


@app.post("/api/prepare")
async def prepare(file: UploadFile = File(...)):
    image, url = await read_image(file)
    candidates = await run_in_threadpool(grid_candidates, image)
    return {"width": image.width, "height": image.height, "image_data_url": url,
            "grid_candidates": candidates}


def analyze_image(image, url, candidates):
    if not recognition_slots.acquire(blocking=False):
        raise HTTPException(429, "Recognition is busy. Retry shortly; manual digitization is available.")
    start = time.monotonic()
    try:
        proposals = recognition.extract(url, image.width, image.height, [c.model_dump() for c in candidates], image)
        result = measure(MeasurementRequest(
            **proposals.model_dump(), width=image.width, height=image.height,
        ))
    except RateLimitError as exc:
        logger.warning("Recognition throttled")
        raise HTTPException(429, "Foundry capacity is busy. Retry shortly or use manual digitization.") from exc
    except (AuthenticationError, ClientAuthenticationError) as exc:
        logger.warning("Recognition authentication unavailable")
        raise HTTPException(503, "Foundry authentication is unavailable. Configure keyless access or use manual digitization.") from exc
    except APITimeoutError as exc:
        logger.warning("Recognition timeout")
        raise HTTPException(504, "Recognition timed out. Retry or use manual digitization.") from exc
    except APIConnectionError as exc:
        logger.warning("Recognition connection failed")
        raise HTTPException(503, "Cannot reach Foundry. Retry or use manual digitization.") from exc
    except APIStatusError as exc:
        logger.warning("Recognition service failed status=%s", exc.status_code)
        raise HTTPException(503, "Foundry rejected recognition. Check model availability and access; manual digitization is available.") from exc
    except recognition.IncompleteExtraction as exc:
        logger.warning("Recognition did not finish structured extraction")
        raise HTTPException(502, "Recognition did not finish. Try a crop containing one chart, or use manual digitization.") from exc
    except CalibrationError as exc:
        logger.warning("Recognition grid calibration failed: %s", str(exc))
        raise HTTPException(502, "Recognition calibration failed: " + str(exc)) from exc
    except (ValueError, ValidationError) as exc:
        logger.warning("Recognition returned invalid calibration or structured data")
        if isinstance(exc, ValidationError):
            logger.warning("Recognition schema failures=%s",
                           [(error["loc"], error["type"]) for error in exc.errors(include_input=False)])
            axis_errors = [error["msg"] for error in exc.errors(include_input=False)
                           if error["type"].startswith("axis_")]
            if axis_errors:
                raise HTTPException(502, "Recognition calibration failed: " + " ".join(axis_errors[:5])) from exc
        raise HTTPException(502, "Recognition could not establish valid chart geometry. Use manual calibration or retry.") from exc
    finally:
        recognition_slots.release()
        logger.info("recognition_finished duration_seconds=%.2f", time.monotonic() - start)
    if not result.points:
        result.warnings.append("No plotted markers were recognized. This may be an empty or unreadable chart; inspect the source.")
    return AnalysisResult(**result.model_dump(), width=image.width, height=image.height,
                          image_data_url=url, grid_candidates=candidates)


@app.post("/api/analyze", response_model=AnalysisResult)
async def analyze(file: UploadFile = File(...)):
    if not recognition.configured():
        await file.close()
        raise HTTPException(503, "Recognition is not configured. Use manual digitization or set AZURE_OPENAI_ENDPOINT.")
    image, url = await read_image(file)
    candidates = await run_in_threadpool(grid_candidates, image)
    return await run_in_threadpool(analyze_image, image, url, candidates)


static = Path(os.environ.get("AUDIOGRAM_STATIC_DIR", Path(__file__).parents[1] / "frontend" / "dist"))
if static.is_dir():
    app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

    @app.get("/")
    def index():
        return FileResponse(static / "index.html")

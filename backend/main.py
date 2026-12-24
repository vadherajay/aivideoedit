from __future__ import annotations

import logging
import threading
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.renderer import RenderCancelled, render_video


ROOT = Path(__file__).resolve().parents[1]
WEB_DIST = ROOT / "frontend" / "dist"
UPLOAD_DIR = ROOT / "uploads"
OUTPUT_DIR = ROOT / "output"
TEMP_DIR = ROOT / "temp"
LOG_DIR = ROOT / "logs"
for directory in (UPLOAD_DIR, OUTPUT_DIR, TEMP_DIR, ROOT / "assets", ROOT / "models", LOG_DIR):
    directory.mkdir(parents=True, exist_ok=True)

MAX_ZIP_BYTES = 300 * 1024 * 1024
MAX_AUDIO_BYTES = 150 * 1024 * 1024
ALLOWED_AUDIO = {".mp3", ".wav", ".m4a"}
ASPECT_RATIOS = {"9:16", "16:9", "1:1"}

logger = logging.getLogger("stickyield")
if not logger.handlers:
    handler = logging.FileHandler(LOG_DIR / "backend.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

app = FastAPI(title="Stick Yield AI Video Editor", docs_url=None, redoc_url=None)
jobs: dict[str, dict[str, Any]] = {}
job_files: dict[str, Path] = {}
cancel_events: dict[str, threading.Event] = {}
jobs_lock = threading.Lock()
render_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="video-render")


def update_job(job_id: str, **values: Any) -> None:
    with jobs_lock:
        job = jobs.get(job_id)
        if job and job["status"] in {"queued", "processing"}:
            job.update(values)


async def store_upload(upload: UploadFile, destination: Path, limit: int) -> int:
    total = 0
    with destination.open("wb") as target:
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                destination.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=413,
                    detail=f"{upload.filename or 'The upload'} exceeds the upload size limit.",
                )
            target.write(chunk)
    if total == 0:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"{upload.filename or 'The upload'} is empty.")
    return total


def render_job(job_id: str, audio_path: Path, zip_path: Path, output_path: Path, aspect_ratio: str) -> None:
    cancel_event = cancel_events[job_id]
    with jobs_lock:
        job = jobs.get(job_id)
        if not job or job["status"] == "cancelled":
            cancel_events.pop(job_id, None)
            return
        job.update(status="processing", message="Starting local video pipeline")

    def progress(value: float, message: str) -> None:
        update_job(job_id, progress=round(value * 100), message=message)

    try:
        metadata = render_video(
            str(audio_path),
            str(zip_path),
            str(output_path),
            progress,
            cancel_check=cancel_event.is_set,
            temp_root=str(TEMP_DIR),
            aspect_ratio=aspect_ratio,
        )
        update_job(
            job_id,
            status="completed",
            progress=100,
            message="Your video is ready",
            metadata=metadata,
            video_url=f"/api/jobs/{job_id}/video",
            download_url=f"/api/jobs/{job_id}/download",
        )
    except RenderCancelled:
        output_path.unlink(missing_ok=True)
        update_job(job_id, status="cancelled", message="Editing canceled", error=None)
    except Exception as error:
        output_path.unlink(missing_ok=True)
        logger.exception("Render job %s failed", job_id)
        update_job(job_id, status="failed", message="Video creation failed", error=str(error))
    finally:
        with jobs_lock:
            cancel_events.pop(job_id, None)


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/jobs", status_code=202)
async def create_job(
    images_zip: UploadFile = File(...),
    audio: UploadFile = File(...),
    aspect_ratio: str = Form("9:16"),
) -> dict[str, str]:
    extension = Path(audio.filename or "").suffix.lower()
    if extension not in ALLOWED_AUDIO:
        raise HTTPException(status_code=415, detail="Choose an MP3, WAV, or M4A voiceover file.")
    if Path(images_zip.filename or "").suffix.lower() != ".zip":
        raise HTTPException(status_code=415, detail="Choose one ZIP archive containing your scene images.")
    if aspect_ratio not in ASPECT_RATIOS:
        raise HTTPException(status_code=422, detail="Choose 9:16, 16:9, or 1:1 output.")

    job_id = uuid.uuid4().hex
    zip_path = UPLOAD_DIR / f"{job_id}_scenes.zip"
    audio_path = UPLOAD_DIR / f"{job_id}_voiceover{extension}"
    try:
        await store_upload(images_zip, zip_path, MAX_ZIP_BYTES)
        await store_upload(audio, audio_path, MAX_AUDIO_BYTES)
        if not zipfile.is_zipfile(zip_path):
            raise HTTPException(status_code=400, detail="The scene images upload is not a valid ZIP archive.")
    except Exception:
        zip_path.unlink(missing_ok=True)
        audio_path.unlink(missing_ok=True)
        raise
    finally:
        await images_zip.close()
        await audio.close()

    output_path = OUTPUT_DIR / f"stick-yield-{job_id}.mp4"
    with jobs_lock:
        jobs[job_id] = {
            "id": job_id,
            "status": "queued",
            "progress": 0,
            "message": "Waiting for the local render worker",
            "error": None,
            "metadata": None,
            "video_url": None,
            "download_url": None,
        }
        job_files[job_id] = output_path
        cancel_events[job_id] = threading.Event()
    render_pool.submit(render_job, job_id, audio_path, zip_path, output_path, aspect_ratio)
    return {"id": job_id, "status": "queued"}


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str) -> dict[str, Any]:
    with jobs_lock:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="This render job was not found.")
        return dict(job)


@app.delete("/api/jobs/{job_id}")
async def cancel_job(job_id: str) -> dict[str, Any]:
    with jobs_lock:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="This render job was not found.")
        if job["status"] in {"queued", "processing"}:
            cancel_event = cancel_events.get(job_id)
            if cancel_event:
                cancel_event.set()
            if job["status"] == "queued":
                job.update(status="cancelled", message="Editing canceled")
        return dict(job)


def job_video(job_id: str) -> Path:
    with jobs_lock:
        job = jobs.get(job_id)
        path = job_files.get(job_id)
        if job is None or path is None:
            raise HTTPException(status_code=404, detail="This render job was not found.")
        if job["status"] != "completed":
            raise HTTPException(status_code=409, detail="The video is not ready yet.")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="The rendered video is no longer available.")
    return path


@app.get("/api/jobs/{job_id}/video")
async def preview_video(job_id: str) -> FileResponse:
    return FileResponse(job_video(job_id), media_type="video/mp4")


@app.get("/api/jobs/{job_id}/download")
async def download_video(job_id: str) -> FileResponse:
    path = job_video(job_id)
    return FileResponse(path, media_type="video/mp4", filename=path.name)


if WEB_DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    async def frontend(path: str) -> FileResponse:
        index = WEB_DIST / "index.html"
        if not index.is_file():
            return JSONResponse({"detail": "Frontend build is missing."}, status_code=404)
        return FileResponse(index)

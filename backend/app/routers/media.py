"""Grade source media for previews and create downloadable exports."""

import asyncio
import logging
import re
import shutil
import tempfile
from decimal import Decimal
from pathlib import Path

from anyio import CancelScope
from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.types import Receive, Scope, Send

from app.config import PROXY_MAX_EDGE
from app.routers.luts import LutServiceDep
from app.routers.sessions import ManagerDep, SessionDep
from app.schemas import (
    CancelExportResponse, ExportCreateResponse, ExportJobStatus, ExportRequest,
    GradeRequest, PreviewClipRequest, PreviewFrameRequest,
)
from app.services import ffmpeg_service, live_photo_service
from app.services.lut_service import LutService
from app.services.session_manager import ExportJob, Session, SessionManager

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/session/{session_id}")


def _clip_duration(body: PreviewClipRequest, video_duration: float) -> float:
    if not 0 <= body.in_point < body.out_point <= video_duration:
        raise HTTPException(400, "片段范围必须满足 0 <= in_point < out_point <= 视频时长")
    return float(Decimal(str(body.out_point)) - Decimal(str(body.in_point)))


def _export_duration(body: ExportRequest, video_duration: float) -> float:
    duration = _clip_duration(body, video_duration)
    if not body.in_point <= body.cover_time <= body.out_point:
        raise HTTPException(400, "cover_time 必须在 [in_point, out_point] 范围内")
    return duration


def _grade(body: GradeRequest, service: LutService) -> dict:
    return {
        "lut_path": service.resolve(body.lut_id),
        "intensity": body.lut_intensity,
        "adjustments": body.adjustments.model_dump() if body.adjustments is not None else None,
    }


@router.post("/preview-frame", response_class=Response,
             responses={200: {"content": {"image/jpeg": {}}}})
def preview_frame(
    session: SessionDep, service: LutServiceDep,
    body: PreviewFrameRequest = Body(default_factory=PreviewFrameRequest),
) -> Response:
    grade = _grade(body, service)
    with tempfile.TemporaryDirectory(prefix="frame-", dir=session.output_dir) as directory:
        path = Path(directory) / "preview.jpg"
        try:
            ffmpeg_service.render_image(
                session.original_path, body.time, dst=path, video_duration=session.video.duration,
                dimensions=ffmpeg_service.video_dimensions(session.video, PROXY_MAX_EDGE),
                **grade,
            )
        except ffmpeg_service.FFmpegError as exc:
            logger.exception("Frame preview failed for session %s", session.session_id)
            raise HTTPException(500, "预览帧生成失败") from exc
        return Response(path.read_bytes(), media_type="image/jpeg")


@router.post("/preview-clip", response_class=FileResponse,
             responses={200: {"content": {"video/mp4": {}}}})
def preview_clip(
    session: SessionDep, service: LutServiceDep, body: PreviewClipRequest
) -> FileResponse:
    duration = _clip_duration(body, session.video.duration)
    grade = _grade(body, service)
    directory = Path(tempfile.mkdtemp(prefix="clip-", dir=session.output_dir))
    path = directory / "preview.mp4"
    try:
        ffmpeg_service.render_clip(
            session.original_path, body.in_point, duration, dst=path, preview=True,
            dimensions=ffmpeg_service.video_dimensions(session.video, PROXY_MAX_EDGE),
            video_duration=session.video.duration,
            mute_audio=body.mute_audio,
            **grade,
        )
    except BaseException as exc:
        shutil.rmtree(directory)
        if isinstance(exc, ffmpeg_service.FFmpegError):
            logger.exception("Clip preview failed for session %s", session.session_id)
            raise HTTPException(500, "预览片段生成失败") from exc
        raise
    return FileResponse(
        path, media_type="video/mp4", background=BackgroundTask(shutil.rmtree, directory)
    )


def _render_export(
    session: Session, service: LutService, body: ExportRequest, duration: float, directory: Path,
    job: ExportJob | None = None,
) -> tuple[Path, str]:
    grade = _grade(body, service)
    name = re.sub(r"[^a-zA-Z0-9_-]", "", body.output_name)[:120] or "IMG_0001"
    samsung = body.format == "samsung"
    if samsung and not name.startswith("MV"):
        name = "MV" + name
    clip = directory / (name + (".mp4" if samsung else ".mov"))
    cover = directory / "cover.png"
    dimensions = ffmpeg_service.video_dimensions(session.video, 1920 if samsung else None)
    cancel_event = job.cancel_event if job is not None else None
    on_progress = (lambda percent: job.update_progress("video", percent * 80 // 100)) if job else None

    ffmpeg_service.render_clip(
        session.original_path, body.in_point, duration, dst=clip,
        dimensions=dimensions, video_duration=session.video.duration,
        mute_audio=body.mute_audio,
        brand="mp42" if samsung else None, cancel_event=cancel_event, on_progress=on_progress, **grade,
    )
    ffmpeg_service.check_cancelled(cancel_event)
    if job is not None:
        job.update_progress("video", 80)
        job.update_progress("cover", 85)
    ffmpeg_service.render_image(
        session.original_path, body.cover_time, dst=cover, video_duration=session.video.duration,
        cancel_event=cancel_event, **grade,
    )
    ffmpeg_service.check_cancelled(cancel_event)
    if job is not None:
        job.update_progress("package", 92)

    if samsung:
        path = directory / f"{name}.jpg"
        presentation_ts_us = int((Decimal(str(body.cover_time)) - Decimal(str(body.in_point))) * 1_000_000)
        live_photo_service.create_motion_photo(cover, clip, path, presentation_ts_us)
        return path, "image/jpeg"

    content_id = live_photo_service.new_content_identifier()
    live_photo_service.inject_mov_content_id(clip, content_id, cancel_event=cancel_event)
    ffmpeg_service.check_cancelled(cancel_event)
    image = live_photo_service.png_to_heic(cover, directory / f"{name}.heic", content_id)
    ffmpeg_service.check_cancelled(cancel_event)
    path = live_photo_service.pack_zip(directory / f"{name}.zip", [image, clip], name)
    return path, "application/zip"


@router.post("/export", response_class=FileResponse,
             responses={200: {"content": {"application/zip": {}, "image/jpeg": {}}}})
def export(session: SessionDep, service: LutServiceDep, body: ExportRequest) -> FileResponse:
    duration = _export_duration(body, session.video.duration)

    directory = Path(tempfile.mkdtemp(prefix="export-", dir=session.output_dir))
    try:
        path, media_type = _render_export(session, service, body, duration, directory)
    except Exception as exc:
        shutil.rmtree(directory)
        logger.exception("Export failed for session %s", session.session_id)
        raise HTTPException(500, "导出失败") from exc
    return FileResponse(
        path, media_type=media_type, filename=path.name,
        background=BackgroundTask(shutil.rmtree, directory),
    )


def _process_export(
    manager: SessionManager, session_id: str, service: LutService, body: ExportRequest,
    duration: float, job: ExportJob,
) -> None:
    with manager.borrow(session_id) as session:
        if session is None:
            job.fail()
            return
        try:
            ffmpeg_service.check_cancelled(job.cancel_event)
            job.directory.mkdir()
            path, media_type = _render_export(session, service, body, duration, job.directory, job)
            if job.complete(path, media_type):
                return
        except ffmpeg_service.FFmpegCancelled:
            pass
        except Exception:
            logger.exception("Export %s failed for session %s", job.export_id, session_id)
        try:
            shutil.rmtree(job.directory)
        except FileNotFoundError:
            pass
        except OSError:
            logger.exception("Could not remove output for export %s", job.export_id)
        job.fail()


def _require_export(session: Session, export_id: str) -> ExportJob:
    job = session.get_export(export_id)
    if job is None:
        raise HTTPException(404, "导出任务不存在")
    return job


@router.post("/exports")
async def create_export(
    request: Request, session: SessionDep, manager: ManagerDep, service: LutServiceDep, body: ExportRequest,
) -> ExportCreateResponse:
    duration = _export_duration(body, session.video.duration)
    job = session.create_export()
    if job is None:
        raise HTTPException(404, "会话不存在")
    job.task = asyncio.create_task(run_in_threadpool(
        _process_export, manager, session.session_id, service, body, duration, job,
    ))
    jobs: set[asyncio.Task] = request.app.state.processing_jobs
    jobs.add(job.task)
    job.task.add_done_callback(jobs.discard)
    return ExportCreateResponse(export_id=job.export_id)


@router.get("/exports/{export_id}/status")
def export_status(session: SessionDep, export_id: str) -> ExportJobStatus:
    return _require_export(session, export_id).status


@router.get("/exports/{export_id}/events", response_class=StreamingResponse,
            responses={200: {"content": {"text/event-stream": {}}}})
def export_events(session: SessionDep, manager: ManagerDep, export_id: str) -> StreamingResponse:
    job = _require_export(session, export_id)

    async def events():
        index = 0
        while not manager.is_deleted(session):
            for status in job.statuses_since(index):
                yield f"data: {status.model_dump_json()}\n\n"
                if status.status != "running":
                    return
                index += 1
            await asyncio.sleep(0.1)

    return StreamingResponse(
        events(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class _ExportDownload(FileResponse):
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Release the one-time result even if the transfer is interrupted.
        cleanup, self.background = self.background, None
        try:
            await super().__call__(scope, receive, send)
        finally:
            if cleanup is not None:
                with CancelScope(shield=True):
                    await cleanup()


@router.get("/exports/{export_id}/download", response_class=FileResponse,
            responses={200: {"content": {"application/zip": {}, "image/jpeg": {}}}})
def download_export(session: SessionDep, export_id: str) -> FileResponse:
    job = _require_export(session, export_id)
    if job.status.status != "ready":
        raise HTTPException(409, "导出尚未完成")
    result = job.take_result()
    if result is None:
        raise HTTPException(404, "导出任务不存在")
    path, media_type = result

    def cleanup() -> None:
        try:
            shutil.rmtree(job.directory)
        finally:
            session.remove_export(export_id)

    return _ExportDownload(
        path, media_type=media_type, filename=path.name, background=BackgroundTask(cleanup),
    )


@router.delete("/exports/{export_id}")
async def cancel_export(session: SessionDep, export_id: str) -> CancelExportResponse:
    job = _require_export(session, export_id)
    cancelled = job.cancel()
    if cancelled:
        await asyncio.shield(job.task)
    return CancelExportResponse(cancelled=cancelled)

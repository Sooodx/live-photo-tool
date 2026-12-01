"""Session registry and workspace lifetime management."""

import asyncio
import shutil
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event, Lock
from typing import BinaryIO, Iterator, Literal

from app.config import UPLOAD_CHUNK_SIZE, Settings
from app.schemas import ExportJobStatus, SessionStatus, VideoMetadata


class UploadTooLarge(Exception):
    pass


def copy_upload(source: BinaryIO, destination: Path, max_bytes: int) -> None:
    size = 0
    with destination.open("wb") as output:
        while chunk := source.read(UPLOAD_CHUNK_SIZE):
            size += len(chunk)
            if size > max_bytes:
                raise UploadTooLarge
            output.write(chunk)


@dataclass(slots=True)
class ExportJob:
    export_id: str
    directory: Path
    task: asyncio.Task[None] = field(init=False)
    cancel_event: Event = field(default_factory=Event, init=False)
    _statuses: list[ExportJobStatus] = field(init=False)
    _result: tuple[Path, str] | None = field(default=None, init=False)
    _lock: Lock = field(default_factory=Lock, init=False)

    def __post_init__(self) -> None:
        self._statuses = [ExportJobStatus(export_id=self.export_id)]

    @property
    def status(self) -> ExportJobStatus:
        with self._lock:
            return self._statuses[-1]

    def statuses_since(self, index: int) -> list[ExportJobStatus]:
        with self._lock:
            return self._statuses[index:]

    def update_progress(self, stage: Literal["video", "cover", "package"], progress: int) -> None:
        with self._lock:
            previous = self._statuses[-1]
            if progress > previous.progress and not self.cancel_event.is_set():
                self._statuses.append(previous.model_copy(update={"stage": stage, "progress": progress}))

    def cancel(self) -> bool:
        with self._lock:
            if self._statuses[-1].status != "running" or self.cancel_event.is_set():
                return False
            self.cancel_event.set()
            return True

    def complete(self, path: Path, media_type: str) -> bool:
        with self._lock:
            if self.cancel_event.is_set():
                return False
            self._result = path, media_type
            self._statuses.append(ExportJobStatus(
                export_id=self.export_id, status="ready", stage="ready", progress=100, filename=path.name,
            ))
            return True

    def fail(self) -> None:
        with self._lock:
            if self.cancel_event.is_set():
                changes = {"status": "cancelled", "stage": "cancelled"}
            else:
                changes = {"status": "error", "stage": "error", "error": "导出失败"}
            self._statuses.append(self._statuses[-1].model_copy(update=changes))

    def take_result(self) -> tuple[Path, str] | None:
        with self._lock:
            result, self._result = self._result, None
            return result


@dataclass(slots=True)
class Session:
    session_id: str
    work_dir: Path
    filename: str
    source_ext: str
    video: VideoMetadata = field(init=False)
    last_active: float = field(default_factory=time.monotonic)
    leases: int = 0
    deleted: bool = False
    _statuses: list[SessionStatus] = field(init=False)
    _exports: dict[str, ExportJob] = field(default_factory=dict, init=False)
    _lock: Lock = field(default_factory=Lock)

    def __post_init__(self) -> None:
        self._statuses = [SessionStatus(session_id=self.session_id)]

    @property
    def original_path(self) -> Path:
        return self.work_dir / f"original{self.source_ext}"

    @property
    def proxy_path(self) -> Path:
        return self.work_dir / "proxy.mp4"

    @property
    def thumbnails_dir(self) -> Path:
        return self.work_dir / "thumbnails"

    @property
    def waveform_path(self) -> Path:
        return self.work_dir / "waveform.json"

    @property
    def output_dir(self) -> Path:
        return self.work_dir / "output"

    @property
    def status(self) -> SessionStatus:
        with self._lock:
            return self._statuses[-1]

    def latest_status_index(self) -> int:
        with self._lock:
            return len(self._statuses) - 1

    def statuses_since(self, index: int) -> list[SessionStatus]:
        with self._lock:
            return self._statuses[index:]

    def update_status(self, **changes: object) -> None:
        with self._lock:
            previous = self._statuses[-1]
            status = previous.model_copy(update=changes)
            if status != previous:
                self._statuses.append(status)

    def create_export(self) -> ExportJob | None:
        with self._lock:
            if self.deleted:
                return None
            export_id = uuid.uuid4().hex
            job = ExportJob(export_id, self.output_dir / f"export-{export_id}")
            self._exports[export_id] = job
            return job

    def get_export(self, export_id: str) -> ExportJob | None:
        with self._lock:
            return self._exports.get(export_id)

    def remove_export(self, export_id: str) -> None:
        with self._lock:
            self._exports.pop(export_id, None)

    def mark_deleted(self) -> None:
        with self._lock:
            self.deleted = True
            for job in self._exports.values():
                job.cancel()
            self._exports.clear()


class SessionManager:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._sessions: dict[str, Session] = {}
        self._lock = Lock()

    @contextmanager
    def new_workspace(self, filename: str, source_ext: str) -> Iterator[Session]:
        session_id = str(uuid.uuid4())
        session = Session(session_id, self._settings.workspace_dir / session_id, filename, source_ext)
        session.work_dir.mkdir()
        try:
            session.output_dir.mkdir()
            yield session
        except BaseException:
            shutil.rmtree(session.work_dir)
            raise

    def register(self, session: Session) -> None:
        with self._lock:
            session.last_active = time.monotonic()
            self._sessions[session.session_id] = session

    @contextmanager
    def borrow(self, session_id: str) -> Iterator[Session | None]:
        # Retain files until active renders and streaming responses have finished.
        with self._lock:
            session = self._sessions.get(session_id)
            if session is not None:
                session.leases += 1
        try:
            yield session
        finally:
            if session is not None:
                with self._lock:
                    session.leases -= 1
                    session.last_active = time.monotonic()
                    remove = session.deleted and session.leases == 0
                if remove:
                    shutil.rmtree(session.work_dir)

    def is_deleted(self, session: Session) -> bool:
        with self._lock:
            return session.deleted

    def delete(self, session_id: str) -> bool:
        with self._lock:
            session = self._sessions.pop(session_id, None)
            if session is None:
                return False
            session.mark_deleted()
            remove = session.leases == 0
        if remove:
            shutil.rmtree(session.work_dir)
        return True

    def cleanup_expired(self) -> None:
        deadline = time.monotonic() - self._settings.session_timeout_hours * 3600
        with self._lock:
            expired = [
                session for session in self._sessions.values()
                if not session.leases and session.last_active < deadline
            ]
            for session in expired:
                del self._sessions[session.session_id]
                session.mark_deleted()
        for session in expired:
            shutil.rmtree(session.work_dir)

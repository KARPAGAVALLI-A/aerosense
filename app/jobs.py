"""Thread-safe in-memory job tracking and background execution for AeroSense."""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


@dataclass
class JobState:
    job_id: str
    filename: str
    focal_length_px: float
    status: str = "queued"  # queued | processing | completed | failed
    stage: str = "Queued"
    progress: float = 0.0
    frame_current: int = 0
    frame_total: int = 0
    live_alerts_count: int = 0
    live_nearest_m: float | None = None
    live_alert_label: str = ""
    message: str = ""
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    completed_at: float | None = None
    input_path: Path | None = None
    output_video_path: Path | None = None
    output_csv_path: Path | None = None
    source_label: str = "upload"
    result: dict[str, Any] | None = None

    def to_dict(self, include_result: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "job_id": self.job_id,
            "filename": self.filename,
            "focal_length_px": self.focal_length_px,
            "status": self.status,
            "stage": self.stage,
            "progress": round(self.progress, 2),
            "frame_current": self.frame_current,
            "frame_total": self.frame_total,
            "live_alerts_count": self.live_alerts_count,
            "live_nearest_m": self.live_nearest_m,
            "live_alert_label": self.live_alert_label,
            "message": self.message,
            "error": self.error,
            "created_at": self.created_at,
            "elapsed_s": round(
                (self.completed_at or time.time()) - (self.started_at or self.created_at), 2
            ),
        }
        if include_result and self.result is not None:
            payload["result"] = self.result
        return payload


class JobManager:
    """Simple thread-safe store for video processing jobs."""

    def __init__(self) -> None:
        self._jobs: dict[str, JobState] = {}
        self._lock = threading.Lock()

    def create_job(
        self,
        filename: str,
        focal_length_px: float,
        input_path: Path,
        output_video_path: Path,
        output_csv_path: Path,
        source_label: str = "upload",
    ) -> JobState:
        job_id = uuid.uuid4().hex[:12]
        job = JobState(
            job_id=job_id,
            filename=filename,
            focal_length_px=focal_length_px,
            input_path=input_path,
            output_video_path=output_video_path,
            output_csv_path=output_csv_path,
            source_label=source_label,
        )
        with self._lock:
            self._jobs[job_id] = job
        return job

    def get_job(self, job_id: str) -> JobState | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list_jobs(self) -> list[JobState]:
        with self._lock:
            return sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)

    def update(self, job_id: str, **kwargs: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            for key, value in kwargs.items():
                if hasattr(job, key):
                    setattr(job, key, value)

    def start_worker(
        self,
        job_id: str,
        worker_fn: Callable[[JobState, Callable[..., None]], dict[str, Any]],
    ) -> None:
        def _run() -> None:
            job = self.get_job(job_id)
            if job is None:
                return
            self.update(
                job_id,
                status="processing",
                stage="Initializing",
                started_at=time.time(),
                progress=1.0,
                message="Preparing video pipeline...",
            )

            def _progress(**kwargs: Any) -> None:
                self.update(job_id, **kwargs)

            try:
                result = worker_fn(job, _progress)
                self.update(
                    job_id,
                    status="completed",
                    stage="Complete",
                    progress=100.0,
                    completed_at=time.time(),
                    message="Analysis complete.",
                    result=result,
                )
                try:
                    from app.db import save_video_run

                    save_video_run(
                        job_id=job.job_id,
                        filename=job.filename,
                        focal_length_px=job.focal_length_px,
                        result=result,
                        source_label=job.source_label,
                    )
                except Exception:  # noqa: BLE001
                    pass
            except Exception as exc:  # noqa: BLE001
                self.update(
                    job_id,
                    status="failed",
                    stage="Failed",
                    completed_at=time.time(),
                    error=str(exc),
                    message=f"Processing failed: {exc}",
                )

        thread = threading.Thread(target=_run, daemon=True, name=f"aerosense-job-{job_id}")
        thread.start()


job_manager = JobManager()

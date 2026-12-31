"""Shared vision helpers: OpenCV YuNet face detector (detection only), YOLO loader, tracking & smoothing."""

from __future__ import annotations

import threading
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from typing import Sequence

import cv2
import numpy as np

from app.config import (
    DEFAULT_CONFIDENCE,
    FACE_MODEL_PATH,
    FACE_MODEL_URL,
    MIN_CONTINUOUS_FRAMES,
    MODEL_PATH,
    SMOOTHING_WINDOW,
)

_MODEL_LOCK = threading.Lock()
_SHARED_YOLO_MODELS: dict[str, object] = {}
_FACE_LOCK = threading.Lock()
_FACE_DETECTOR = None
_FACE_INPUT_SIZE: tuple[int, int] | None = None


def ensure_face_model() -> None:
    """Download the OpenCV Zoo YuNet face detection model if missing."""
    if FACE_MODEL_PATH.exists() and FACE_MODEL_PATH.stat().st_size > 10000:
        return
    FACE_MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(FACE_MODEL_URL, str(FACE_MODEL_PATH))


def get_face_detector(width: int, height: int, score_threshold: float = DEFAULT_CONFIDENCE):
    """Return a thread-safe OpenCV FaceDetectorYN (detection only — no recognition).

    Loads the ONNX model from an in-memory byte buffer so Windows paths containing
    non-ASCII characters (e.g. OneDrive localized folders) work reliably.
    """
    global _FACE_DETECTOR, _FACE_INPUT_SIZE
    ensure_face_model()
    if _FACE_DETECTOR is None:
        model_bytes = FACE_MODEL_PATH.read_bytes()
        model_buf = np.frombuffer(model_bytes, dtype=np.uint8)
        empty_cfg = np.empty(0, dtype=np.uint8)
        _FACE_DETECTOR = cv2.FaceDetectorYN.create(
            "onnx",
            model_buf,
            empty_cfg,
            (width, height),
            score_threshold,
            0.3,
            50,
        )
        _FACE_INPUT_SIZE = (width, height)
    else:
        if _FACE_INPUT_SIZE != (width, height):
            _FACE_DETECTOR.setInputSize((width, height))
            _FACE_INPUT_SIZE = (width, height)
        _FACE_DETECTOR.setScoreThreshold(score_threshold)
    return _FACE_DETECTOR


def detect_faces(
    frame: np.ndarray,
    min_confidence: float = DEFAULT_CONFIDENCE,
) -> list[tuple[float, float, float, float, float]]:
    """Run OpenCV YuNet face detection only (no face recognition).

    Returns list of (x1, y1, x2, y2, confidence) strictly above min_confidence.
    """
    h, w = frame.shape[:2]
    if w <= 0 or h <= 0:
        return []
    with _FACE_LOCK:
        detector = get_face_detector(w, h, score_threshold=min_confidence)
        _, raw_faces = detector.detect(frame)

    if raw_faces is None or len(raw_faces) == 0:
        return []

    results: list[tuple[float, float, float, float, float]] = []
    for row in raw_faces:
        fx, fy, fw, fh = float(row[0]), float(row[1]), float(row[2]), float(row[3])
        score = float(row[14])
        if score <= min_confidence:
            continue
        if fw < 8 or fh < 8:
            continue
        x1 = max(0.0, fx)
        y1 = max(0.0, fy)
        x2 = min(float(w), fx + fw)
        y2 = min(float(h), fy + fh)
        if x2 <= x1 or y2 <= y1:
            continue
        results.append((x1, y1, x2, y2, min(score, 1.0)))
    return results


def _resolve_model_path(model_name: str | None = None):
    from app.config import BASE_DIR, MODEL_NAME

    target = model_name or MODEL_NAME
    return BASE_DIR / target


def ensure_yolo_weights(model_name: str | None = None) -> None:
    """Download requested YOLO weights once if missing locally."""
    from ultralytics import YOLO  # type: ignore[import-untyped]

    path = _resolve_model_path(model_name)
    with _MODEL_LOCK:
        if not path.exists():
            YOLO(str(path))


def create_yolo_instance(model_name: str | None = None):
    """Return a fresh YOLO instance for per-job ByteTrack state isolation."""
    from ultralytics import YOLO  # type: ignore[import-untyped]

    path = _resolve_model_path(model_name)
    ensure_yolo_weights(model_name)
    return YOLO(str(path))


def get_shared_yolo_instance(model_name: str | None = None):
    """Return a cached YOLO instance for stateless live camera/image prediction."""
    from ultralytics import YOLO  # type: ignore[import-untyped]

    path = _resolve_model_path(model_name)
    key = path.name
    with _MODEL_LOCK:
        model = _SHARED_YOLO_MODELS.get(key)
        if model is None:
            if not path.exists():
                YOLO(str(path))
            model = YOLO(str(path))
            _SHARED_YOLO_MODELS[key] = model
    return model


def compute_iou(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    denom = area_a + area_b - inter
    return inter / denom if denom > 0.0 else 0.0


@dataclass
class TrackHistory:
    """Tracks continuous frame streak and last-N reliable distances for one object."""

    last_frame_idx: int
    streak: int = 1
    distances: deque[float] = field(default_factory=lambda: deque(maxlen=SMOOTHING_WINDOW))

    def update(self, frame_idx: int, raw_distance_m: float | None) -> tuple[bool, int, float | None]:
        if frame_idx == self.last_frame_idx + 1:
            self.streak += 1
        elif frame_idx > self.last_frame_idx + 1:
            # Missed at least one frame -> reset continuous streak and smoothing window
            self.streak = 1
            self.distances.clear()
        self.last_frame_idx = frame_idx

        smoothed: float | None = None
        if raw_distance_m is not None:
            self.distances.append(raw_distance_m)
        if len(self.distances) > 0:
            smoothed = float(sum(self.distances) / len(self.distances))
        return self.streak >= MIN_CONTINUOUS_FRAMES, self.streak, smoothed


class TrackStateManager:
    """Manages continuous-frame confirmation and 10-frame distance smoothing by track key."""

    def __init__(
        self,
        min_continuous: int = MIN_CONTINUOUS_FRAMES,
        window: int = SMOOTHING_WINDOW,
        max_gap: int = 0,
    ):
        self.min_continuous = min_continuous
        self.window = window
        self.max_gap = max_gap
        self._histories: dict[str, TrackHistory] = {}

    def record(
        self,
        track_key: str,
        frame_idx: int,
        raw_distance_m: float | None,
    ) -> tuple[bool, int, float | None]:
        hist = self._histories.get(track_key)
        if hist is None:
            hist = TrackHistory(
                last_frame_idx=frame_idx,
                streak=1,
                distances=deque(maxlen=self.window),
            )
            self._histories[track_key] = hist
            smoothed: float | None = None
            if raw_distance_m is not None:
                hist.distances.append(raw_distance_m)
                smoothed = raw_distance_m
            return hist.streak >= self.min_continuous, hist.streak, smoothed

        gap = frame_idx - hist.last_frame_idx
        if gap <= self.max_gap + 1:
            hist.streak += 1
        else:
            hist.streak = 1
            hist.distances.clear()
        hist.last_frame_idx = frame_idx

        smoothed = None
        if raw_distance_m is not None:
            hist.distances.append(raw_distance_m)
        if len(hist.distances) > 0:
            smoothed = float(sum(hist.distances) / len(hist.distances))
        return hist.streak >= self.min_continuous, hist.streak, smoothed

    def prune_stale(self, current_frame_idx: int, max_gap: int = 0) -> None:
        """Remove tracks not seen within max_gap frames."""
        stale = [k for k, h in self._histories.items() if current_frame_idx - h.last_frame_idx > max_gap]
        for k in stale:
            del self._histories[k]


@dataclass
class _ActiveSimpleTrack:
    track_id: int
    cls_name: str
    box: tuple[float, float, float, float]
    last_frame_idx: int


class SimpleIoUTracker:
    """Class-consistent IoU + center-proximity tracker with configurable miss tolerance."""

    def __init__(self, prefix: str = "", iou_threshold: float = 0.25, max_miss: int = 0):
        self.prefix = prefix
        self.iou_threshold = iou_threshold
        self.max_miss = max_miss
        self._next_id = 1
        self._tracks: dict[int, _ActiveSimpleTrack] = {}

    def assign(
        self,
        frame_idx: int,
        detections: Sequence[tuple[float, float, float, float, str, float]],
    ) -> list[tuple[str, float, float, float, float, str, float]]:
        """Assign persistent IDs across frames.

        Input: list of (x1, y1, x2, y2, cls_name, conf)
        Output: list of (track_key, x1, y1, x2, y2, cls_name, conf)
        """
        active_prev = {
            tid: t
            for tid, t in self._tracks.items()
            if (frame_idx - t.last_frame_idx) <= (self.max_miss + 1)
        }
        matched_prev: set[int] = set()
        new_active: dict[int, _ActiveSimpleTrack] = {}
        # Keep unmatched tracks within max_miss alive for one grace frame
        for tid, t in active_prev.items():
            if (frame_idx - t.last_frame_idx) <= self.max_miss:
                new_active[tid] = t
        assigned: list[tuple[str, float, float, float, float, str, float]] = []

        # Greedy highest-IoU class-consistent matching
        candidates: list[tuple[float, int, int]] = []
        for det_idx, (x1, y1, x2, y2, cls_name, _conf) in enumerate(detections):
            box = (x1, y1, x2, y2)
            for tid, tr in active_prev.items():
                if tr.cls_name != cls_name:
                    continue
                iou = compute_iou(box, tr.box)
                if iou >= self.iou_threshold:
                    candidates.append((iou, det_idx, tid))
                else:
                    # Fallback for fast webcam motion: center distance relative to box size
                    acx, acy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
                    bcx, bcy = (tr.box[0] + tr.box[2]) / 2.0, (tr.box[1] + tr.box[3]) / 2.0
                    dist = ((acx - bcx) ** 2 + (acy - bcy) ** 2) ** 0.5
                    ref = max(x2 - x1, y2 - y1, tr.box[2] - tr.box[0], tr.box[3] - tr.box[1], 1.0)
                    if dist < 0.65 * ref:
                        candidates.append((0.20 * (1.0 - dist / ref), det_idx, tid))

        candidates.sort(key=lambda item: item[0], reverse=True)
        det_to_tid: dict[int, int] = {}
        for _score, det_idx, tid in candidates:
            if det_idx in det_to_tid or tid in matched_prev:
                continue
            det_to_tid[det_idx] = tid
            matched_prev.add(tid)

        for det_idx, (x1, y1, x2, y2, cls_name, conf) in enumerate(detections):
            tid = det_to_tid.get(det_idx)
            if tid is None:
                tid = self._next_id
                self._next_id += 1
            new_active[tid] = _ActiveSimpleTrack(
                track_id=tid,
                cls_name=cls_name,
                box=(x1, y1, x2, y2),
                last_frame_idx=frame_idx,
            )
            assigned.append((f"{self.prefix}{tid}", x1, y1, x2, y2, cls_name, conf))

        self._tracks = new_active
        return assigned

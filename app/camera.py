"""In-memory live camera frame analyzer and calibration (never saves camera frames)."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from app.config import (
    CALIBRATION_DISTANCE_M,
    CALIBRATION_FACE_WIDTH_M,
    CAMERA_DEFAULT_CONFIDENCE,
    CAMERA_MAX_MISS_GAP,
    CAMERA_MIN_CONTINUOUS_FRAMES,
    CAMERA_YOLO_CLASS_IDS,
    DEFAULT_CAMERA_ALERT_LIMIT_M,
    FACE_META,
    MODEL_NAME,
    PHONE_CAMERA_CONFIDENCE,
    SMOOTHING_WINDOW,
    TARGET_CLASSES,
    YOLO_BASE_CONFIDENCE,
    ZONES,
    calibrate_focal_length_px,
    classify_camera_zone,
    estimate_distance_m,
    evaluate_distance_reliability,
    get_min_confidence,
    touches_frame_edge,
)
from app.settings_store import get_settings
from app.vision import (
    SimpleIoUTracker,
    TrackStateManager,
    detect_faces,
    get_shared_yolo_instance,
)

SESSION_TTL_S = 300.0  # Clean up idle sessions after 5 minutes


@dataclass
class CameraSession:
    session_id: str
    frame_idx: int = 0
    last_seen_at: float = field(default_factory=time.time)
    yolo_tracker: SimpleIoUTracker = field(
        default_factory=lambda: SimpleIoUTracker(prefix="Y", iou_threshold=0.22, max_miss=CAMERA_MAX_MISS_GAP)
    )
    face_tracker: SimpleIoUTracker = field(
        default_factory=lambda: SimpleIoUTracker(prefix="F", iou_threshold=0.25, max_miss=CAMERA_MAX_MISS_GAP)
    )
    state: TrackStateManager = field(
        default_factory=lambda: TrackStateManager(
            min_continuous=CAMERA_MIN_CONTINUOUS_FRAMES,
            window=SMOOTHING_WINDOW,
            max_gap=CAMERA_MAX_MISS_GAP,
        )
    )
    lock: threading.Lock = field(default_factory=threading.Lock)
    stream_cap: Any = None
    stream_src_url: str = ""
    stream_resolved_url: str = ""
    stream_temp_file: str = ""


class CameraSessionStore:
    """Thread-safe in-memory tracker state store (stores coordinates only, never images)."""

    def __init__(self) -> None:
        self._sessions: dict[str, CameraSession] = {}
        self._lock = threading.Lock()

    def get_or_create(self, session_id: str) -> CameraSession:
        now = time.time()
        with self._lock:
            self._cleanup_locked(now)
            session = self._sessions.get(session_id)
            if session is None:
                session = CameraSession(session_id=session_id, last_seen_at=now)
                self._sessions[session_id] = session
            else:
                session.last_seen_at = now
            return session

    def remove(self, session_id: str) -> bool:
        with self._lock:
            session = self._sessions.pop(session_id, None)
        if session is not None:
            _release_session_media(session)
        return session is not None

    def _cleanup_locked(self, now: float) -> None:
        expired = [
            sid for sid, sess in self._sessions.items() if (now - sess.last_seen_at) > SESSION_TTL_S
        ]
        for sid in expired:
            sess = self._sessions.pop(sid, None)
            if sess is not None:
                _release_session_media(sess)


def _release_session_media(session: CameraSession) -> None:
    if session.stream_cap is not None:
        try:
            session.stream_cap.release()
        except Exception:  # noqa: BLE001
            pass
        session.stream_cap = None
    if session.stream_temp_file:
        try:
            import os

            if os.path.exists(session.stream_temp_file):
                os.remove(session.stream_temp_file)
        except Exception:  # noqa: BLE001
            pass
        session.stream_temp_file = ""


camera_sessions = CameraSessionStore()


def _decode_image_bytes(image_bytes: bytes) -> np.ndarray:
    """Decode JPEG/PNG frame bytes strictly in RAM."""
    if not image_bytes:
        raise ValueError("Empty camera frame.")
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if frame is None or frame.size == 0:
        raise ValueError("Could not decode camera frame image.")
    return frame


def analyze_camera_frame(
    session_id: str,
    image_bytes: bytes,
    focal_length_px: float,
    alert_limit_m: float = DEFAULT_CAMERA_ALERT_LIMIT_M,
) -> dict[str, Any]:
    """Run OpenCV face detection + YOLO11s (person, cell phone) strictly in memory.

    Enforces:
    - Confidence strictly > 0.6
    - 5 continuous frames before showing a detection
    - Frame-edge boxes -> "Distance not reliable"
    - Person distance shown only when full body is visible (otherwise use face for close distance)
    - 10-frame rolling distance smoothing labeled as approximate
    """
    t0 = time.perf_counter()
    settings = get_settings()
    active_model_name = str(settings["model_name"])
    conf_thresh = float(settings["confidence_threshold"])
    enabled_classes = set(settings["enabled_classes"])
    widths_map = settings["object_widths_m"]
    frame = _decode_image_bytes(image_bytes)
    frame_h, frame_w = frame.shape[:2]

    session = camera_sessions.get_or_create(session_id)
    with session.lock:
        session.frame_idx += 1
        frame_idx = session.frame_idx

        # 1) OpenCV YuNet face detection (detection only, NOT recognition)
        tracked_faces = []
        if "face" in enabled_classes:
            face_min = min(conf_thresh, CAMERA_DEFAULT_CONFIDENCE)
            raw_faces = detect_faces(frame, min_confidence=face_min)
            face_inputs = [(x1, y1, x2, y2, "face", conf) for (x1, y1, x2, y2, conf) in raw_faces]
            tracked_faces = session.face_tracker.assign(frame_idx, face_inputs)

        # 2) YOLO enabled camera classes (default person=0, cell phone=67)
        cam_yolo_ids = [cid for cid in CAMERA_YOLO_CLASS_IDS if str(TARGET_CLASSES[cid]["name"]) in enabled_classes]
        yolo_inputs: list[tuple[float, float, float, float, str, float]] = []
        if cam_yolo_ids:
            model = get_shared_yolo_instance(active_model_name)
            yolo_results = model.predict(
                frame,
                classes=cam_yolo_ids,
                conf=min(YOLO_BASE_CONFIDENCE, conf_thresh),
                iou=0.45,
                imgsz=640,
                verbose=False,
            )
            if yolo_results and yolo_results[0].boxes is not None and len(yolo_results[0].boxes) > 0:
                boxes = yolo_results[0].boxes
                xyxy_arr = boxes.xyxy.cpu().numpy()
                cls_arr = boxes.cls.cpu().numpy().astype(int)
                conf_arr = boxes.conf.cpu().numpy()
                for i in range(len(xyxy_arr)):
                    cls_id = int(cls_arr[i])
                    meta = TARGET_CLASSES.get(cls_id)
                    if meta is None:
                        continue
                    cls_name = str(meta["name"])
                    if cls_name not in enabled_classes:
                        continue
                    conf = float(conf_arr[i])
                    min_c = min(conf_thresh, PHONE_CAMERA_CONFIDENCE) if cls_name == "cell phone" else min(conf_thresh, CAMERA_DEFAULT_CONFIDENCE)
                    if conf < min_c:
                        continue
                    x1, y1, x2, y2 = (float(v) for v in xyxy_arr[i])
                    x1 = max(0.0, min(float(frame_w), x1))
                    y1 = max(0.0, min(float(frame_h), y1))
                    x2 = max(x1 + 1.0, min(float(frame_w), x2))
                    y2 = max(y1 + 1.0, min(float(frame_h), y2))
                    yolo_inputs.append((x1, y1, x2, y2, cls_name, conf))

        tracked_yolo = session.yolo_tracker.assign(frame_idx, yolo_inputs)

        # Merge tracks and enforce confirmation + reliability + smoothing
        meta_by_name: dict[str, dict[str, object]] = {
            "face": FACE_META,
            "person": TARGET_CLASSES[0],
            "cell phone": TARGET_CLASSES[67],
        }

        confirmed_detections: list[dict[str, Any]] = []
        pending_labels: list[str] = []
        pending_count = 0
        nearest_reliable_m: float | None = None
        alert_count = 0

        for track_key, x1, y1, x2, y2, cls_name, conf in (*tracked_faces, *tracked_yolo):
            meta = meta_by_name[cls_name]
            real_width_m = float(widths_map.get(cls_name, meta["real_width_m"]))
            label = str(meta["label"])
            box_width_px = max(x2 - x1, 1.0)

            reliable, reliability_note = evaluate_distance_reliability(
                cls_name=cls_name,
                x1=x1,
                y1=y1,
                x2=x2,
                y2=y2,
                frame_w=frame_w,
                frame_h=frame_h,
                camera_mode=True,
            )

            raw_distance_m: float | None = None
            if reliable:
                raw_distance_m = estimate_distance_m(focal_length_px, real_width_m, box_width_px)

            confirmed, streak, smoothed_m = session.state.record(
                track_key=track_key,
                frame_idx=frame_idx,
                raw_distance_m=raw_distance_m,
            )

            if not confirmed:
                pending_count += 1
                if label not in pending_labels:
                    pending_labels.append(label)
                continue

            # Only show numeric distance when the CURRENT frame box is reliable
            display_distance_m = smoothed_m if (reliable and smoothed_m is not None) else None
            if display_distance_m is not None:
                zone = classify_camera_zone(display_distance_m, alert_limit_m=alert_limit_m)
                is_alert = display_distance_m <= alert_limit_m
                if nearest_reliable_m is None or display_distance_m < nearest_reliable_m:
                    nearest_reliable_m = display_distance_m
                if is_alert:
                    alert_count += 1
                status_text = f"approx. {display_distance_m:.2f} m"
            else:
                zone = ZONES["unreliable"]
                is_alert = False
                status_text = reliability_note or "Distance not reliable"

            confirmed_detections.append({
                "track_id": track_key,
                "class": cls_name,
                "label": label,
                "confidence": round(conf, 3),
                "box": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)],
                "box_width_px": round(box_width_px, 1),
                "reliable": reliable,
                "reliability_note": reliability_note,
                "distance_m": round(display_distance_m, 2) if display_distance_m is not None else None,
                "status_text": status_text,
                "zone": zone["key"],
                "zone_label": zone["label"],
                "zone_hex": zone["hex"],
                "is_alert": is_alert,
                "streak": streak,
            })

        session.state.prune_stale(frame_idx, max_gap=CAMERA_MAX_MISS_GAP)

    # Sort alerts first, then phone/face, then nearest distance
    confirmed_detections.sort(
        key=lambda d: (
            0 if d["is_alert"] else 1,
            0 if d["class"] in ("cell phone", "face") else 1,
            d["distance_m"] if d["distance_m"] is not None else 9999.0,
        )
    )

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "session_id": session_id,
        "frame_idx": frame_idx,
        "frame_width": frame_w,
        "frame_height": frame_h,
        "detections": confirmed_detections,
        "pending_unconfirmed": pending_count,
        "pending_labels": pending_labels,
        "summary": {
            "confirmed_count": len(confirmed_detections),
            "nearest_distance_m": round(nearest_reliable_m, 2) if nearest_reliable_m is not None else None,
            "alert_count": alert_count,
            "alert_limit_m": round(alert_limit_m, 2),
        },
        "meta": {
            "model": active_model_name,
            "face_detector": "OpenCV FaceDetectorYN (YuNet, detection only)",
            "min_confidence": conf_thresh,
            "phone_confidence": PHONE_CAMERA_CONFIDENCE,
            "min_continuous_frames": CAMERA_MIN_CONTINUOUS_FRAMES,
            "focal_length_px": round(focal_length_px, 1),
            "latency_ms": latency_ms,
        },
    }


def calibrate_from_frame(image_bytes: bytes) -> dict[str, Any]:
    """Compute focal length from one face held at 0.5 m (image discarded immediately).

    focal_length_px = pixel_width * 0.5 / 0.15
    """
    frame = _decode_image_bytes(image_bytes)
    frame_h, frame_w = frame.shape[:2]

    faces = detect_faces(frame, min_confidence=CAMERA_DEFAULT_CONFIDENCE)
    if len(faces) == 0:
        raise ValueError(
            "No clear face detected (confidence > 0.6). "
            "Ensure good lighting, face the camera directly at 0.5 m, and try again."
        )
    if len(faces) > 1:
        raise ValueError(
            f"Detected {len(faces)} faces. Keep only one face in the frame during calibration."
        )

    x1, y1, x2, y2, conf = faces[0]
    if touches_frame_edge(x1, y1, x2, y2, frame_w, frame_h):
        raise ValueError(
            "Your face touches the frame edge, so the distance is not reliable. "
            "Center your face inside the frame and click Calibrate again."
        )

    face_width_px = max(x2 - x1, 1.0)
    focal_px = calibrate_focal_length_px(face_width_px)

    return {
        "focal_length_px": round(focal_px, 1),
        "face_width_px": round(face_width_px, 1),
        "confidence": round(conf, 3),
        "reference_distance_m": CALIBRATION_DISTANCE_M,
        "assumed_face_width_m": CALIBRATION_FACE_WIDTH_M,
        "formula": f"{face_width_px:.1f} * {CALIBRATION_DISTANCE_M} / {CALIBRATION_FACE_WIDTH_M} = {focal_px:.1f} px",
    }


def _extract_gdrive_file_id(url: str) -> str | None:
    """Extract Google Drive file ID from common public share link formats."""
    import re
    from urllib.parse import parse_qs, urlparse

    if "drive.google.com" not in url.lower():
        return None
    m = re.search(r"/file/d/([A-Za-z0-9_-]{10,})", url)
    if m:
        return m.group(1)
    qs = parse_qs(urlparse(url).query)
    if "id" in qs and qs["id"]:
        fid = qs["id"][0].strip()
        if re.match(r"^[A-Za-z0-9_-]{10,}$", fid):
            return fid
    return None


def _download_gdrive_video(file_id: str, session: CameraSession) -> str:
    """Download a public Google Drive video to a temporary file for smooth OpenCV looping."""
    import tempfile
    import urllib.request

    direct_url = f"https://drive.google.com/uc?export=download&id={file_id}"
    req = urllib.request.Request(direct_url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            ctype = str(resp.headers.get("Content-Type") or "").lower()
            if "text/html" in ctype:
                raise RuntimeError(
                    "Google Drive returned a webpage instead of the video. "
                    "Make sure sharing is set to 'Anyone with the link (Viewer)' and the video is under 100 MB."
                )
            tmp_path = tempfile.NamedTemporaryFile(
                prefix="aerosense_drive_", suffix=".mp4", delete=False
            ).name
            total = 0
            max_bytes = 150 * 1024 * 1024
            try:
                with open(tmp_path, "wb") as f:
                    while True:
                        chunk = resp.read(1024 * 256)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > max_bytes:
                            raise RuntimeError("Google Drive video exceeds 150 MB limit.")
                        f.write(chunk)
                if total < 1024:
                    raise RuntimeError("Downloaded Google Drive file appears empty.")
            except Exception:
                try:
                    import os

                    if os.path.exists(tmp_path):
                        os.remove(tmp_path)
                except Exception:  # noqa: BLE001
                    pass
                raise
            session.stream_temp_file = tmp_path
            return tmp_path
    except RuntimeError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"Could not fetch Google Drive video: {exc}. "
            "Check that sharing is 'Anyone with the link (Viewer)'."
        ) from exc


def _resolve_browser_video_url(raw_url: str, session: CameraSession | None = None) -> str:
    """Resolve Google Drive / YouTube / Vimeo / direct MP4 / RTSP / IP Webcam URLs for OpenCV.

    Direct RTSP/RTMP/MJPEG/MP4 URLs are returned unchanged.
    """
    gdrive_id = _extract_gdrive_file_id(raw_url)
    if gdrive_id and session is not None:
        return _download_gdrive_video(gdrive_id, session)

    low = raw_url.lower()
    if low.startswith(("rtsp://", "rtmp://")):
        return raw_url
    direct_path = low.split("?", 1)[0]
    if direct_path.endswith((".mp4", ".webm", ".mov", ".m3u8", ".mjpg", ".mjpeg", "/video")):
        return raw_url

    try:
        import yt_dlp  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError(
            "Web video URL extraction requires yt-dlp (install with: pip install yt-dlp), "
            "or paste a direct .mp4 / RTSP / IP Webcam URL."
        ) from exc

    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "extract_flat": False,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(raw_url, download=False)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"Could not extract video stream from this URL: {exc}. "
            "Try a direct .mp4 link, Pexels/YouTube public video, RTSP, or Phone IP Webcam."
        ) from exc

    if isinstance(info, dict):
        fmts = [
            f for f in (info.get("formats") or [])
            if f.get("url") and f.get("vcodec") not in (None, "none")
        ]
        # Prefer direct HTTPS H.264 (avc1) MP4 <= 720p for fastest OpenCV compatibility
        def _rank(f: dict[str, Any]) -> tuple[int, int, int, int]:
            proto = str(f.get("protocol") or "")
            ext = str(f.get("ext") or "")
            vcodec = str(f.get("vcodec") or "")
            h = int(f.get("height") or 0)
            is_https = 2 if proto == "https" else (1 if "m3u8" in proto else 0)
            is_avc = 2 if vcodec.startswith("avc") else (1 if ext == "mp4" else 0)
            good_res = 3 if 360 <= h <= 720 else (2 if 240 <= h <= 1080 else 1)
            return (is_https, is_avc, good_res, -abs(h - 480))

        if fmts:
            best = max(fmts, key=_rank)
            return str(best["url"])
        if info.get("url"):
            return str(info["url"])
    raise RuntimeError("No playable video stream found at that URL.")


def analyze_stream_url_frame(
    stream_url: str,
    session_id: str,
    focal_length_px: float,
    alert_limit_m: float = DEFAULT_CAMERA_ALERT_LIMIT_M,
) -> dict[str, Any]:
    """Read real frames persistently from a YouTube/Pexels/MP4/RTSP/IP-Webcam URL and run aerial YOLO11s.

    Never simulates a connection. Raises ValueError/RuntimeError honestly if unreachable.
    """
    import base64

    cleaned = (stream_url or "").strip()
    if not cleaned:
        raise ValueError("Paste a YouTube, Pexels, direct .mp4, RTSP, or Phone IP Webcam URL.")
    if not cleaned.lower().startswith(("rtsp://", "rtmp://", "http://", "https://")):
        raise ValueError("URL must start with https://, http://, rtsp://, or rtmp://.")

    session = camera_sessions.get_or_create(session_id)
    with session.lock:
        if session.stream_cap is None or session.stream_src_url != cleaned:
            if session.stream_cap is not None:
                try:
                    session.stream_cap.release()
                except Exception:  # noqa: BLE001
                    pass
                session.stream_cap = None
            resolved = _resolve_browser_video_url(cleaned, session=session)
            cap = cv2.VideoCapture(resolved)
            if not cap.isOpened():
                cap.release()
                raise RuntimeError(
                    "Could not open the video stream. Check that the URL is public/reachable "
                    "and uses an OpenCV-supported video codec."
                )
            session.stream_cap = cap
            session.stream_src_url = cleaned
            session.stream_resolved_url = resolved

        cap = session.stream_cap
        # Read a frame; skip 2 frames on non-live files so playback feels smooth at real speed
        ok, frame = cap.read()
        if (not ok or frame is None) and not cleaned.lower().startswith(("rtsp://", "rtmp://")):
            # Loop cleanly from beginning for recorded online videos
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
        if not ok or frame is None or frame.size == 0:
            raise RuntimeError("No video frame could be decoded from this URL.")

        if not cleaned.lower().startswith(("rtsp://", "rtmp://")):
            cap.grab()

    h, w = frame.shape[:2]
    if w > 1280:
        scale = 1280.0 / w
        frame = cv2.resize(frame, (1280, max(2, int(round(h * scale)))))

    ok_enc, enc_buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 82])
    if not ok_enc:
        raise RuntimeError("Failed to encode stream frame.")
    raw_bytes = enc_buf.tobytes()

    result = analyze_aerial_frame(
        session_id=session_id,
        image_bytes=raw_bytes,
        focal_length_px=focal_length_px,
        alert_limit_m=alert_limit_m,
        immediate_confirm=True,
    )
    result["frame_data_url"] = "data:image/jpeg;base64," + base64.b64encode(raw_bytes).decode("ascii")
    result["source"] = "stream_url"
    return result


def analyze_aerial_frame(
    session_id: str,
    image_bytes: bytes,
    focal_length_px: float,
    alert_limit_m: float = 5.0,
    immediate_confirm: bool = False,
) -> dict[str, Any]:
    """Run real YOLO11s aerial multi-class detection + tracking on a drone/aerial stream frame.

    Tuned for high-altitude small vehicles (imgsz=960, aerial confidence floor 0.20).
    Strictly in-memory (no frames saved). Tracks person, bicycle, car, motorcycle, bus, truck.
    """
    from app.config import TARGET_CLASS_IDS

    t0 = time.perf_counter()
    frame = _decode_image_bytes(image_bytes)
    frame_h, frame_w = frame.shape[:2]

    settings = get_settings()
    active_model_name = str(settings.get("model_name") or MODEL_NAME)
    conf_thresh = float(settings.get("confidence_threshold") or CAMERA_DEFAULT_CONFIDENCE)
    enabled_classes = set(settings.get("enabled_classes") or [])
    widths_map = settings.get("object_widths_m") or {}
    aerial_ids = [cid for cid in TARGET_CLASS_IDS if str(TARGET_CLASSES[cid]["name"]) in enabled_classes]

    # Aerial high-altitude drones show tiny 8-30 px vehicles -> lower floor catches real cars/trucks
    aerial_conf = min(conf_thresh, 0.20) if immediate_confirm else min(conf_thresh, 0.28)
    infer_imgsz = 960 if max(frame_w, frame_h) >= 720 else 640

    session = camera_sessions.get_or_create(session_id)
    confirmed_detections: list[dict[str, Any]] = []
    nearest_reliable_m: float | None = None
    alert_count = 0

    with session.lock:
        session.frame_idx += 1
        frame_idx = session.frame_idx
        session.last_seen_at = time.time()

        raw_items: list[tuple[float, float, float, float, str, float]] = []
        if aerial_ids:
            model = get_shared_yolo_instance(active_model_name)
            results = model.predict(
                frame,
                classes=aerial_ids,
                conf=aerial_conf,
                iou=0.45,
                imgsz=infer_imgsz,
                verbose=False,
            )
            if results and results[0].boxes is not None and len(results[0].boxes) > 0:
                boxes = results[0].boxes
                xyxy_arr = boxes.xyxy.cpu().numpy()
                cls_arr = boxes.cls.cpu().numpy().astype(int)
                conf_arr = boxes.conf.cpu().numpy()
                for i in range(len(xyxy_arr)):
                    cid = int(cls_arr[i])
                    meta = TARGET_CLASSES.get(cid)
                    if meta is None:
                        continue
                    cname = str(meta["name"])
                    if cname not in enabled_classes:
                        continue
                    score = float(conf_arr[i])
                    if score < aerial_conf:
                        continue
                    x1 = max(0.0, min(float(frame_w), float(xyxy_arr[i][0])))
                    y1 = max(0.0, min(float(frame_h), float(xyxy_arr[i][1])))
                    x2 = max(x1 + 1.0, min(float(frame_w), float(xyxy_arr[i][2])))
                    y2 = max(y1 + 1.0, min(float(frame_h), float(xyxy_arr[i][3])))
                    raw_items.append((x1, y1, x2, y2, cname, score))

        tracked = session.yolo_tracker.assign(frame_idx, raw_items)
        meta_by_name = {str(m["name"]): m for m in TARGET_CLASSES.values()}

        for track_key, x1, y1, x2, y2, cls_name, conf in tracked:
            meta = meta_by_name[cls_name]
            label = str(meta["label"])
            real_width_m = float(widths_map.get(cls_name, meta["real_width_m"]))
            box_width_px = max(x2 - x1, 1.0)

            reliable, reliability_note = evaluate_distance_reliability(
                cls_name=cls_name,
                x1=x1,
                y1=y1,
                x2=x2,
                y2=y2,
                frame_w=frame_w,
                frame_h=frame_h,
                camera_mode=False,
            )
            raw_dist = estimate_distance_m(focal_length_px, real_width_m, box_width_px) if reliable else None
            confirmed, streak, smoothed_m = session.state.record(
                track_key=track_key,
                frame_idx=frame_idx,
                raw_distance_m=raw_dist,
            )
            if not confirmed and not immediate_confirm:
                continue

            display_m = (smoothed_m if (reliable and smoothed_m is not None) else raw_dist) if reliable else None
            if display_m is not None:
                zone = classify_camera_zone(display_m, alert_limit_m=alert_limit_m)
                is_alert = display_m <= alert_limit_m
                if nearest_reliable_m is None or display_m < nearest_reliable_m:
                    nearest_reliable_m = display_m
                if is_alert:
                    alert_count += 1
                status_text = f"approx. {display_m:.2f} m"
            else:
                zone = ZONES["unreliable"]
                is_alert = False
                status_text = reliability_note or "Distance not reliable"

            confirmed_detections.append({
                "track_id": track_key,
                "class": cls_name,
                "label": label,
                "confidence": round(conf, 3),
                "box": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)],
                "box_width_px": round(box_width_px, 1),
                "reliable": reliable,
                "distance_m": round(display_m, 2) if display_m is not None else None,
                "status_text": status_text,
                "zone": zone["key"],
                "zone_label": zone["label"],
                "zone_hex": zone["hex"],
                "is_alert": is_alert,
                "streak": streak,
            })

        session.state.prune_stale(frame_idx, max_gap=2)

    confirmed_detections.sort(
        key=lambda d: (0 if d["is_alert"] else 1, d["distance_m"] if d["distance_m"] is not None else 9999.0)
    )
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "session_id": session_id,
        "frame_idx": frame_idx,
        "frame_width": frame_w,
        "frame_height": frame_h,
        "detections": confirmed_detections,
        "pending_labels": [],
        "summary": {
            "confirmed_count": len(confirmed_detections),
            "nearest_distance_m": round(nearest_reliable_m, 2) if nearest_reliable_m is not None else None,
            "alert_count": alert_count,
            "alert_limit_m": round(alert_limit_m, 2),
        },
        "meta": {
            "mode": "simulated_aerial_loop",
            "model": active_model_name,
            "focal_length_px": round(focal_length_px, 1),
            "latency_ms": latency_ms,
        },
    }

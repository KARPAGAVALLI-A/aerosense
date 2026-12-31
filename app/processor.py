"""Upload video processor: YOLOv11s + ByteTrack + OpenCV YuNet face detection + H.264 + CSV.

Accuracy rules enforced:
- Uses yolo11s.pt for COCO classes (person, bicycle, car, motorcycle, bus, truck, cell phone)
- Uses OpenCV FaceDetectorYN (YuNet) for face detection only (not recognition)
- Displays label only when confidence > 0.6 AND seen in 5 continuous frames
- If a box touches the frame edge, displays "Distance not reliable" instead of a number
- For person, shows distance only when the full body is visible
- Smooths reliable distances over the last 10 frames and labels them as "approx."
"""

from __future__ import annotations

import csv
import shutil
import subprocess
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

from app.config import (
    DEFAULT_CONFIDENCE,
    FACE_META,
    MIN_CONTINUOUS_FRAMES,
    MODEL_NAME,
    SMOOTHING_WINDOW,
    TARGET_CLASS_IDS,
    TARGET_CLASSES,
    TRACKER_CONFIG,
    YOLO_BASE_CONFIDENCE,
    ZONES,
    classify_zone,
    estimate_distance_m,
    evaluate_distance_reliability,
    get_min_confidence,
)
from app.jobs import JobState
from app.settings_store import get_settings
from app.vision import (
    SimpleIoUTracker,
    TrackStateManager,
    create_yolo_instance,
    detect_faces,
)


def _classify_with_limits(distance_m: float, vc_max: float, med_max: float):
    if distance_m <= vc_max:
        return ZONES["very_close"]
    if distance_m <= med_max:
        return ZONES["medium"]
    return ZONES["far"]


def _resolve_ffmpeg_exe() -> str | None:
    """Return a path to ffmpeg (system PATH preferred, else imageio-ffmpeg bundle)."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    try:
        import imageio_ffmpeg  # type: ignore[import-untyped]

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        return None


def _start_ffmpeg_writer(
    ffmpeg_exe: str,
    output_path: Path,
    width: int,
    height: int,
    fps: float,
) -> subprocess.Popen[bytes]:
    cmd = [
        ffmpeg_exe,
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{width}x{height}",
        "-r",
        f"{fps:.4f}",
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    return subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


def _draw_detection(
    frame: np.ndarray,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    label_text: str,
    color_bgr: tuple[int, int, int],
    is_alert: bool,
    prefer_below: bool = False,
) -> None:
    """Draw a clean corner-bracket bounding box and high-contrast label badge."""
    h, w = frame.shape[:2]
    thickness = max(2, int(round(min(w, h) / 480)))
    font = cv2.FONT_HERSHEY_SIMPLEX
    font_scale = max(0.42, min(0.70, w / 1650))
    font_thickness = 1 if font_scale < 0.6 else 2

    cv2.rectangle(frame, (x1, y1), (x2, y2), color_bgr, thickness, cv2.LINE_AA)

    corner = max(8, min(18, int(min(x2 - x1, y2 - y1) * 0.22)))
    c_thick = thickness + 1
    for (px, py, dx, dy) in (
        (x1, y1, corner, corner),
        (x2, y1, -corner, corner),
        (x1, y2, corner, -corner),
        (x2, y2, -corner, -corner),
    ):
        cv2.line(frame, (px, py), (px + dx, py), color_bgr, c_thick, cv2.LINE_AA)
        cv2.line(frame, (px, py), (px, py + dy), color_bgr, c_thick, cv2.LINE_AA)

    (tw, th), baseline = cv2.getTextSize(label_text, font, font_scale, font_thickness)
    pad_x, pad_y = 6, 4
    badge_w = tw + pad_x * 2
    badge_h = th + pad_y * 2 + baseline // 2

    bx1 = max(0, min(x1, w - badge_w))
    if prefer_below and y2 + 2 + badge_h <= h:
        by1 = y2 + 2
        by2 = by1 + badge_h
    else:
        by2 = y1 - 2
        by1 = by2 - badge_h
        if by1 < 0:
            by1 = min(y1 + 2, max(0, h - badge_h))
            by2 = by1 + badge_h

    bg_color = color_bgr if is_alert else (15, 15, 15)
    cv2.rectangle(frame, (bx1, by1), (bx1 + badge_w, by2), bg_color, -1)
    cv2.rectangle(frame, (bx1, by1), (bx1 + badge_w, by2), color_bgr, 1, cv2.LINE_AA)

    text_y = by1 + pad_y + th
    cv2.putText(
        frame,
        label_text,
        (bx1 + pad_x, text_y),
        font,
        font_scale,
        (255, 255, 255),
        font_thickness,
        cv2.LINE_AA,
    )


def _draw_hud(
    frame: np.ndarray,
    frame_idx: int,
    total_frames: int,
    active_count: int,
    nearest_m: float | None,
    has_alert: bool,
    focal_length_px: float,
) -> None:
    """Draw minimal editorial telemetry bar at the top of the video frame."""
    h, w = frame.shape[:2]
    bar_h = max(32, min(44, int(h * 0.06)))
    overlay = frame.copy()
    cv2.rectangle(overlay, (0, 0), (w, bar_h), (10, 10, 10), -1)
    cv2.addWeighted(overlay, 0.74, frame, 0.26, 0, frame)

    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = max(0.38, min(0.58, w / 1650))
    thick = 1
    nearest_str = f"approx. {nearest_m:.1f}m" if nearest_m is not None else "--"
    total_str = str(total_frames) if total_frames > 0 else "?"
    if w < 860:
        left_text = f"AEROSENSE | F {frame_idx}/{total_str} | OBJ {active_count} | MIN {nearest_str}"
        alert_text = "ALERT: <= 5m"
    else:
        left_text = (
            f"AEROSENSE PROTOTYPE  |  F {frame_idx}/{total_str}"
            f"  |  CONFIRMED {active_count}  |  MIN {nearest_str}"
            f"  |  f={int(round(focal_length_px))}px (conf>{DEFAULT_CONFIDENCE:.1f}, {MIN_CONTINUOUS_FRAMES}f)"
        )
        alert_text = "ALERT: VERY CLOSE (<= 5m)"

    (lw, lh), _ = cv2.getTextSize(left_text, font, scale, thick)
    text_y = (bar_h + lh) // 2
    cv2.putText(frame, left_text, (12, text_y), font, scale, (245, 245, 245), thick, cv2.LINE_AA)

    if has_alert:
        (aw, _ah), _ = cv2.getTextSize(alert_text, font, scale, thick)
        pad = 9
        ax1 = max(12 + lw + 12, w - aw - pad * 2 - 10)
        if ax1 + aw + pad * 2 <= w:
            ay1 = 5
            ay2 = bar_h - 5
            cv2.rectangle(frame, (ax1, ay1), (ax1 + aw + pad * 2, ay2), ZONES["very_close"]["bgr"], -1)
            cv2.putText(
                frame,
                alert_text,
                (ax1 + pad, text_y),
                font,
                scale,
                (255, 255, 255),
                thick,
                cv2.LINE_AA,
            )


def process_video_job(job: JobState, update_progress: Callable[..., None]) -> dict[str, Any]:
    """Run YOLOv11s + ByteTrack + OpenCV YuNet face detection + H.264 encode + CSV export."""
    if job.input_path is None or job.output_video_path is None or job.output_csv_path is None:
        raise ValueError("Job paths are not initialized.")

    t_start = time.perf_counter()
    settings = get_settings()
    active_model_name = str(settings["model_name"])
    conf_thresh = float(settings["confidence_threshold"])
    enabled_classes = set(settings["enabled_classes"])
    widths_map = settings["object_widths_m"]
    vc_max = float(settings["zone_very_close_m"])
    med_max = float(settings["zone_medium_m"])
    active_yolo_ids = [cid for cid in TARGET_CLASS_IDS if str(TARGET_CLASSES[cid]["name"]) in enabled_classes]

    update_progress(stage="Loading models", progress=3.0, message=f"Loading {active_model_name}, ByteTrack, and OpenCV face detector...")
    model = create_yolo_instance(active_model_name)

    cap = cv2.VideoCapture(str(job.input_path))
    if not cap.isOpened():
        raise RuntimeError("Could not open the uploaded video file. Verify the codec and format.")

    raw_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    raw_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    if fps <= 0 or fps > 240 or np.isnan(fps):
        fps = 25.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

    if raw_w <= 0 or raw_h <= 0:
        cap.release()
        raise RuntimeError("Video has invalid dimensions.")

    out_w = raw_w - (raw_w % 2)
    out_h = raw_h - (raw_h % 2)

    ffmpeg_exe = _resolve_ffmpeg_exe()
    ffmpeg_proc: subprocess.Popen[bytes] | None = None
    cv_writer: cv2.VideoWriter | None = None
    encoder_used = "unknown"

    if ffmpeg_exe:
        ffmpeg_proc = _start_ffmpeg_writer(ffmpeg_exe, job.output_video_path, out_w, out_h, fps)
        encoder_used = "H.264 (libx264 / yuv420p)"
    else:
        for fourcc_name in ("avc1", "H264", "X264", "mp4v"):
            fourcc = cv2.VideoWriter_fourcc(*fourcc_name)
            candidate = cv2.VideoWriter(str(job.output_video_path), fourcc, fps, (out_w, out_h))
            if candidate.isOpened():
                cv_writer = candidate
                encoder_used = f"OpenCV ({fourcc_name})"
                break
        if cv_writer is None:
            cap.release()
            raise RuntimeError("No usable video encoder available. Install imageio-ffmpeg or ffmpeg.")

    update_progress(
        stage="Detecting and tracking",
        progress=6.0,
        frame_total=total_frames,
        message="Running YOLO11s + ByteTrack + OpenCV face detection...",
    )

    face_tracker = SimpleIoUTracker(prefix="F")
    track_state = TrackStateManager(min_continuous=MIN_CONTINUOUS_FRAMES, window=SMOOTHING_WINDOW)

    meta_by_name: dict[str, dict[str, object]] = {"face": FACE_META}
    for meta in TARGET_CLASSES.values():
        meta_by_name[str(meta["name"])] = meta

    csv_rows: list[list[Any]] = []
    track_stats: dict[str, dict[str, Any]] = {}
    unique_tracks_by_class: dict[str, set[str]] = defaultdict(set)
    alert_frames: list[dict[str, Any]] = []
    nearest_overall_m: float | None = None
    total_confirmed_detections = 0
    alert_frames_count = 0
    fallback_id_counter = 100000

    frame_idx = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            frame_idx += 1
            if frame.shape[1] != out_w or frame.shape[0] != out_h:
                frame = frame[:out_h, :out_w]

            timestamp_s = (frame_idx - 1) / fps
            frame_items: list[tuple[str, float, float, float, float, str, float]] = []

            # 1) OpenCV YuNet face detection (detection only, not recognition)
            if "face" in enabled_classes:
                raw_faces = detect_faces(frame, min_confidence=conf_thresh)
                face_inputs = [(x1, y1, x2, y2, "face", conf) for (x1, y1, x2, y2, conf) in raw_faces]
                frame_items.extend(face_tracker.assign(frame_idx, face_inputs))

            # 2) YOLO + ByteTrack for enabled COCO classes
            if active_yolo_ids:
                results = model.track(
                    frame,
                    persist=True,
                    tracker=TRACKER_CONFIG,
                    classes=active_yolo_ids,
                    conf=min(YOLO_BASE_CONFIDENCE, conf_thresh),
                    iou=0.45,
                    verbose=False,
                )

                if results and results[0].boxes is not None and len(results[0].boxes) > 0:
                    boxes = results[0].boxes
                    xyxy_arr = boxes.xyxy.cpu().numpy()
                    cls_arr = boxes.cls.cpu().numpy().astype(int)
                    conf_arr = boxes.conf.cpu().numpy()
                    id_arr = boxes.id.cpu().numpy().astype(int) if boxes.id is not None else None

                    for i in range(len(xyxy_arr)):
                        cls_id = int(cls_arr[i])
                        meta = TARGET_CLASSES.get(cls_id)
                        if meta is None:
                            continue
                        cls_name = str(meta["name"])
                        if cls_name not in enabled_classes:
                            continue
                        conf = float(conf_arr[i])
                        min_c = min(conf_thresh, 0.32) if cls_name == "cell phone" else conf_thresh
                        if conf < min_c:
                            continue

                        x1_f, y1_f, x2_f, y2_f = (float(v) for v in xyxy_arr[i])
                        x1_f = max(0.0, min(float(out_w), x1_f))
                        y1_f = max(0.0, min(float(out_h), y1_f))
                        x2_f = max(x1_f + 1.0, min(float(out_w), x2_f))
                        y2_f = max(y1_f + 1.0, min(float(out_h), y2_f))

                        if id_arr is not None:
                            track_key = str(int(id_arr[i]))
                        else:
                            fallback_id_counter += 1
                            track_key = str(fallback_id_counter)

                        frame_items.append((track_key, x1_f, y1_f, x2_f, y2_f, cls_name, conf))

            frame_nearest_m: float | None = None
            frame_alert_ids: list[str] = []
            frame_alert_label: str = ""
            confirmed_active_count = 0
            draw_queue: list[tuple[int, int, int, int, int, str, tuple[int, int, int], bool, bool]] = []

            for track_key, x1_f, y1_f, x2_f, y2_f, cls_name, conf in frame_items:
                meta = meta_by_name[cls_name]
                cls_label = str(meta["label"])
                real_width_m = float(widths_map.get(cls_name, meta["real_width_m"]))

                x1 = max(0, min(out_w - 1, int(round(x1_f))))
                y1 = max(0, min(out_h - 1, int(round(y1_f))))
                x2 = max(x1 + 1, min(out_w, int(round(x2_f))))
                y2 = max(y1 + 1, min(out_h, int(round(y2_f))))
                box_width_px = float(max(x2_f - x1_f, 1.0))

                reliable, reliability_note = evaluate_distance_reliability(
                    cls_name=cls_name,
                    x1=x1_f,
                    y1=y1_f,
                    x2=x2_f,
                    y2=y2_f,
                    frame_w=out_w,
                    frame_h=out_h,
                    camera_mode=False,
                )

                raw_distance_m: float | None = None
                if reliable:
                    raw_distance_m = estimate_distance_m(job.focal_length_px, real_width_m, box_width_px)

                confirmed, _streak, smoothed_m = track_state.record(
                    track_key=track_key,
                    frame_idx=frame_idx,
                    raw_distance_m=raw_distance_m,
                )

                # Accuracy rule: only show label/box once seen in 5 continuous frames
                if not confirmed:
                    continue

                confirmed_active_count += 1
                total_confirmed_detections += 1
                unique_tracks_by_class[cls_name].add(track_key)

                display_distance_m = smoothed_m if (reliable and smoothed_m is not None) else None
                if display_distance_m is not None:
                    zone = _classify_with_limits(display_distance_m, vc_max, med_max)
                    is_alert = zone["key"] == "very_close"
                    if frame_nearest_m is None or display_distance_m < frame_nearest_m:
                        frame_nearest_m = display_distance_m
                    if nearest_overall_m is None or display_distance_m < nearest_overall_m:
                        nearest_overall_m = display_distance_m
                    if is_alert:
                        frame_alert_ids.append(track_key)
                        if not frame_alert_label or display_distance_m == frame_nearest_m:
                            frame_alert_label = cls_label
                    label_text = f"{cls_label} {conf:.2f} | approx. {display_distance_m:.1f}m"
                else:
                    zone = ZONES["unreliable"]
                    is_alert = False
                    label_text = f"{cls_label} {conf:.2f} | {reliability_note or 'Distance not reliable'}"

                stat = track_stats.get(track_key)
                if stat is None:
                    track_stats[track_key] = {
                        "track_id": track_key,
                        "class": cls_name,
                        "label": cls_label,
                        "real_width_m": real_width_m,
                        "nearest_distance_m": display_distance_m,
                        "distance_sum": display_distance_m or 0.0,
                        "reliable_frames": 1 if display_distance_m is not None else 0,
                        "frames_seen": 1,
                        "first_seen_s": timestamp_s,
                        "last_seen_s": timestamp_s,
                        "nearest_timestamp_s": timestamp_s,
                        "peak_confidence": conf,
                        "has_alert": is_alert,
                        "last_reliability_note": reliability_note,
                    }
                else:
                    stat["frames_seen"] += 1
                    stat["last_seen_s"] = timestamp_s
                    if conf > stat["peak_confidence"]:
                        stat["peak_confidence"] = conf
                    if display_distance_m is not None:
                        stat["reliable_frames"] += 1
                        stat["distance_sum"] += display_distance_m
                        if (
                            stat["nearest_distance_m"] is None
                            or display_distance_m < stat["nearest_distance_m"]
                        ):
                            stat["nearest_distance_m"] = display_distance_m
                            stat["nearest_timestamp_s"] = timestamp_s
                    elif reliability_note:
                        stat["last_reliability_note"] = reliability_note
                    if is_alert:
                        stat["has_alert"] = True

                csv_rows.append([
                    frame_idx,
                    round(timestamp_s, 3),
                    track_key,
                    cls_name,
                    round(conf, 4),
                    x1,
                    y1,
                    x2,
                    y2,
                    round(box_width_px, 2),
                    real_width_m,
                    round(raw_distance_m, 2) if raw_distance_m is not None else "",
                    round(display_distance_m, 2) if display_distance_m is not None else "",
                    "YES" if reliable else "NO",
                    reliability_note,
                    zone["label"],
                    "YES" if is_alert else "NO",
                ])

                area = (x2 - x1) * (y2 - y1)
                draw_queue.append((
                    area, x1, y1, x2, y2, label_text, zone["bgr"], is_alert, cls_name == "face"
                ))

            # Draw larger boxes first so Face/Phone labels stay crisp on top
            draw_queue.sort(key=lambda item: item[0], reverse=True)
            for _area, x1, y1, x2, y2, label_text, color_bgr, is_alert, is_face in draw_queue:
                _draw_detection(frame, x1, y1, x2, y2, label_text, color_bgr, is_alert, prefer_below=is_face)

            track_state.prune_stale(frame_idx, max_gap=0)

            has_frame_alert = len(frame_alert_ids) > 0
            if has_frame_alert:
                alert_frames_count += 1
                alert_frames.append({
                    "timestamp_s": round(timestamp_s, 3),
                    "min_distance_m": round(float(frame_nearest_m or 0.0), 2),
                    "track_ids": sorted(set(frame_alert_ids)),
                })
                # Push live alert state immediately so the browser sounds the alarm BEFORE encoding finishes
                if alert_frames_count == 1 or alert_frames_count % 5 == 0:
                    update_progress(
                        live_alerts_count=alert_frames_count,
                        live_nearest_m=round(float(frame_nearest_m or 0.0), 2),
                        live_alert_label=frame_alert_label or "Object",
                    )

            _draw_hud(
                frame,
                frame_idx=frame_idx,
                total_frames=total_frames,
                active_count=confirmed_active_count,
                nearest_m=frame_nearest_m,
                has_alert=has_frame_alert,
                focal_length_px=job.focal_length_px,
            )

            if ffmpeg_proc is not None and ffmpeg_proc.stdin is not None:
                ffmpeg_proc.stdin.write(frame.tobytes())
            elif cv_writer is not None:
                cv_writer.write(frame)

            if frame_idx == 1 or frame_idx % 5 == 0 or (total_frames > 0 and frame_idx == total_frames):
                if total_frames > 0:
                    pct = 6.0 + (frame_idx / total_frames) * 86.0
                else:
                    pct = min(90.0, 6.0 + frame_idx * 0.25)
                update_progress(
                    frame_current=frame_idx,
                    frame_total=total_frames,
                    progress=min(92.0, pct),
                    message=f"Processing frame {frame_idx}" + (f" of {total_frames}" if total_frames > 0 else "") + "...",
                )
    finally:
        cap.release()
        if cv_writer is not None:
            cv_writer.release()

    if frame_idx == 0:
        if ffmpeg_proc is not None:
            if ffmpeg_proc.stdin:
                ffmpeg_proc.stdin.close()
            ffmpeg_proc.wait()
        raise RuntimeError("No frames could be read from the uploaded video.")

    if ffmpeg_proc is not None:
        update_progress(stage="Encoding H.264 video", progress=94.0, message="Finalizing H.264 MP4 stream...")
        if ffmpeg_proc.stdin:
            ffmpeg_proc.stdin.close()
        stderr_bytes = ffmpeg_proc.stderr.read() if ffmpeg_proc.stderr else b""
        ret_code = ffmpeg_proc.wait()
        if ret_code != 0:
            err_msg = stderr_bytes.decode("utf-8", errors="ignore").strip()
            raise RuntimeError(f"H.264 video encoding failed: {err_msg or 'ffmpeg returned non-zero exit status'}")

    update_progress(stage="Writing CSV report", progress=97.0, message="Exporting frame-level CSV results...")
    with job.output_csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "frame",
            "timestamp_s",
            "track_id",
            "class",
            "confidence",
            "x1",
            "y1",
            "x2",
            "y2",
            "box_width_px",
            "real_width_m",
            "raw_distance_m",
            "approx_distance_m",
            "distance_reliable",
            "reliability_note",
            "zone",
            "alert",
        ])
        writer.writerows(csv_rows)

    tracks_summary: list[dict[str, Any]] = []
    for stat in track_stats.values():
        nearest_m = stat["nearest_distance_m"]
        rel_frames = int(stat["reliable_frames"])
        if nearest_m is not None and rel_frames > 0:
            avg_m: float | None = float(stat["distance_sum"]) / rel_frames
            zone = _classify_with_limits(float(nearest_m), vc_max, med_max)
            status_note = ""
        else:
            avg_m = None
            zone = ZONES["unreliable"]
            status_note = stat["last_reliability_note"] or "Distance not reliable"

        tracks_summary.append({
            "track_id": stat["track_id"],
            "class": stat["class"],
            "label": stat["label"],
            "real_width_m": stat["real_width_m"],
            "nearest_distance_m": round(float(nearest_m), 2) if nearest_m is not None else None,
            "avg_distance_m": round(avg_m, 2) if avg_m is not None else None,
            "distance_reliable": nearest_m is not None,
            "reliability_note": status_note,
            "zone": zone["key"],
            "zone_label": zone["label"],
            "zone_range": zone["range_label"],
            "zone_hex": zone["hex"],
            "frames_seen": stat["frames_seen"],
            "reliable_frames": rel_frames,
            "first_seen_s": round(stat["first_seen_s"], 2),
            "last_seen_s": round(stat["last_seen_s"], 2),
            "nearest_timestamp_s": round(stat["nearest_timestamp_s"], 2),
            "peak_confidence": round(stat["peak_confidence"], 3),
            "is_alert": bool(stat["has_alert"]),
        })

    tracks_summary.sort(
        key=lambda row: row["nearest_distance_m"] if row["nearest_distance_m"] is not None else 99999.0
    )

    alert_intervals: list[dict[str, Any]] = []
    gap_threshold = max(0.5, 2.5 / fps)
    for item in alert_frames:
        t = item["timestamp_s"]
        if not alert_intervals or (t - alert_intervals[-1]["end_s"]) > gap_threshold:
            alert_intervals.append({
                "start_s": t,
                "end_s": round(t + 1.0 / fps, 3),
                "min_distance_m": item["min_distance_m"],
                "track_ids": list(item["track_ids"]),
            })
        else:
            cur = alert_intervals[-1]
            cur["end_s"] = round(t + 1.0 / fps, 3)
            cur["min_distance_m"] = min(cur["min_distance_m"], item["min_distance_m"])
            cur["track_ids"] = sorted(set(cur["track_ids"]) | set(item["track_ids"]))

    alerts_count = sum(1 for row in tracks_summary if row["is_alert"])
    very_close_count = sum(1 for row in tracks_summary if row["zone"] == "very_close")
    medium_count = sum(1 for row in tracks_summary if row["zone"] == "medium")
    far_count = sum(1 for row in tracks_summary if row["zone"] == "far")
    unreliable_count = sum(1 for row in tracks_summary if row["zone"] == "unreliable")
    nearest_zone = _classify_with_limits(nearest_overall_m, vc_max, med_max) if nearest_overall_m is not None else None
    duration_s = round(frame_idx / fps, 2)
    processing_s = round(time.perf_counter() - t_start, 2)
    processing_fps = round(frame_idx / max(processing_s, 0.01), 2)

    return {
        "summary": {
            "objects_tracked": len(tracks_summary),
            "nearest_distance_m": round(nearest_overall_m, 2) if nearest_overall_m is not None else None,
            "nearest_zone": nearest_zone["key"] if nearest_zone else None,
            "nearest_zone_label": nearest_zone["label"] if nearest_zone else None,
            "nearest_zone_hex": nearest_zone["hex"] if nearest_zone else None,
            "alerts_count": alerts_count,
            "very_close_count": very_close_count,
            "medium_count": medium_count,
            "far_count": far_count,
            "unreliable_count": unreliable_count,
            "alert_frames_count": alert_frames_count,
            "total_detections": total_confirmed_detections,
        },
        "class_counts": {cls_name: len(ids) for cls_name, ids in sorted(unique_tracks_by_class.items())},
        "tracks": tracks_summary,
        "alert_intervals": alert_intervals,
        "metadata": {
            "width": out_w,
            "height": out_h,
            "fps": round(fps, 2),
            "frames_processed": frame_idx,
            "duration_s": duration_s,
            "processing_time_s": processing_s,
            "processing_fps": processing_fps,
            "focal_length_px": job.focal_length_px,
            "confidence_threshold": conf_thresh,
            "min_continuous_frames": MIN_CONTINUOUS_FRAMES,
            "smoothing_window": SMOOTHING_WINDOW,
            "model": active_model_name,
            "face_detector": "OpenCV FaceDetectorYN (YuNet, detection only)",
            "tracker": "ByteTrack + IoU face tracker",
            "encoder": encoder_used,
            "approximate_notice": "Distances are approximate monocular pinhole estimates.",
        },
        "downloads": {
            "input_video_url": f"/api/jobs/{job.job_id}/input",
            "video_url": f"/api/jobs/{job.job_id}/video",
            "csv_url": f"/api/jobs/{job.job_id}/csv",
        },
    }

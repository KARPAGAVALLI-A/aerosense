"""Single-image AI analysis module using shared YOLO11s + OpenCV YuNet face detection."""

from __future__ import annotations

import shutil
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.config import (
    FACE_META,
    IMAGE_CLASS_IDS,
    IMAGE_DEFAULT_CONFIDENCE,
    MODEL_NAME,
    OUTPUTS_DIR,
    TARGET_CLASSES,
    UPLOADS_DIR,
    YOLO_BASE_CONFIDENCE,
    ZONES,
    classify_zone,
    estimate_distance_m,
    evaluate_distance_reliability,
    get_min_confidence,
)
from app.settings_store import get_settings
from app.vision import detect_faces, get_shared_yolo_instance


def _classify_with_limits(distance_m: float, vc_max: float, med_max: float):
    if distance_m <= vc_max:
        return ZONES["very_close"]
    if distance_m <= med_max:
        return ZONES["medium"]
    return ZONES["far"]


def _draw_image_detection(
    img: np.ndarray,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    label_text: str,
    color_bgr: tuple[int, int, int],
    is_alert: bool,
    prefer_below: bool = False,
) -> None:
    h, w = img.shape[:2]
    thickness = max(2, int(round(min(w, h) / 420)))
    font = cv2.FONT_HERSHEY_SIMPLEX
    font_scale = max(0.45, min(0.85, w / 1550))
    font_thickness = 1 if font_scale < 0.6 else 2

    cv2.rectangle(img, (x1, y1), (x2, y2), color_bgr, thickness, cv2.LINE_AA)
    corner = max(10, min(24, int(min(x2 - x1, y2 - y1) * 0.22)))
    c_thick = thickness + 1
    for px, py, dx, dy in (
        (x1, y1, corner, corner),
        (x2, y1, -corner, corner),
        (x1, y2, corner, -corner),
        (x2, y2, -corner, -corner),
    ):
        cv2.line(img, (px, py), (px + dx, py), color_bgr, c_thick, cv2.LINE_AA)
        cv2.line(img, (px, py), (px, py + dy), color_bgr, c_thick, cv2.LINE_AA)

    (tw, th), baseline = cv2.getTextSize(label_text, font, font_scale, font_thickness)
    pad_x, pad_y = 7, 5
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

    bg = color_bgr if is_alert else (15, 23, 42)
    cv2.rectangle(img, (bx1, by1), (bx1 + badge_w, by2), bg, -1)
    cv2.rectangle(img, (bx1, by1), (bx1 + badge_w, by2), color_bgr, 1, cv2.LINE_AA)
    cv2.putText(
        img,
        label_text,
        (bx1 + pad_x, by1 + pad_y + th),
        font,
        font_scale,
        (255, 255, 255),
        font_thickness,
        cv2.LINE_AA,
    )


def analyze_image_bytes(
    image_bytes: bytes,
    filename: str,
    focal_length_px: float,
    source_label: str = "uploaded",
) -> dict[str, Any]:
    """Run real YOLO11s + OpenCV YuNet detection on a single image and persist outputs."""
    t0 = time.perf_counter()
    if not image_bytes:
        raise ValueError("Uploaded image file is empty.")

    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    original = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if original is None or original.size == 0:
        raise ValueError("Could not decode image file. Upload JPG, JPEG, PNG, or WEBP.")

    h, w = original.shape[:2]
    annotated = original.copy()

    job_id = uuid.uuid4().hex[:12]
    ext = Path(filename).suffix.lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        ext = ".jpg"

    orig_path = UPLOADS_DIR / f"img_{job_id}_orig{ext}"
    ann_path = OUTPUTS_DIR / f"img_{job_id}_annotated.png"
    orig_path.write_bytes(image_bytes)

    detections: list[dict[str, Any]] = []
    class_counts: Counter[str] = Counter()
    zone_counts: Counter[str] = Counter()
    draw_queue: list[tuple[int, int, int, int, int, str, tuple[int, int, int], bool, bool]] = []
    nearest_m: float | None = None

    settings = get_settings()
    model_name = str(settings["model_name"])
    conf_thresh = float(settings["confidence_threshold"])
    enabled_classes = set(settings["enabled_classes"])
    widths_map = settings["object_widths_m"]
    vc_max = float(settings["zone_very_close_m"])
    med_max = float(settings["zone_medium_m"])

    # 1) YOLO object detection using active saved model & classes
    active_yolo_ids = [cid for cid in IMAGE_CLASS_IDS if str(TARGET_CLASSES[cid]["name"]) in enabled_classes]
    raw_items: list[tuple[float, float, float, float, str, str, float, float]] = []
    if active_yolo_ids:
        model = get_shared_yolo_instance(model_name)
        results = model.predict(
            original,
            classes=active_yolo_ids,
            conf=min(YOLO_BASE_CONFIDENCE, conf_thresh),
            iou=0.45,
            imgsz=640,
            verbose=False,
        )

        if results and results[0].boxes is not None and len(results[0].boxes) > 0:
            boxes = results[0].boxes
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
                min_c = min(conf_thresh, 0.32) if cls_name == "cell phone" else conf_thresh
                if conf < min_c:
                    continue
                x1_f, y1_f, x2_f, y2_f = (float(v) for v in xyxy_arr[i])
                x1_f = max(0.0, min(float(w), x1_f))
                y1_f = max(0.0, min(float(h), y1_f))
                x2_f = max(x1_f + 1.0, min(float(w), x2_f))
                y2_f = max(y1_f + 1.0, min(float(h), y2_f))
                real_w = float(widths_map.get(cls_name, meta["real_width_m"]))
                raw_items.append((
                    x1_f, y1_f, x2_f, y2_f,
                    cls_name, str(meta["label"]), real_w, conf,
                ))

    # 2) OpenCV YuNet face detection (detection only)
    if "face" in enabled_classes:
        face_min = max(conf_thresh, 0.55)
        face_w = float(widths_map.get("face", FACE_META["real_width_m"]))
        for fx1, fy1, fx2, fy2, fconf in detect_faces(original, min_confidence=face_min):
            raw_items.append((
                fx1, fy1, fx2, fy2,
                "face", str(FACE_META["label"]), face_w, fconf,
            ))

    for idx, (x1_f, y1_f, x2_f, y2_f, cls_name, cls_label, real_width_m, conf) in enumerate(raw_items, start=1):
        x1 = max(0, min(w - 1, int(round(x1_f))))
        y1 = max(0, min(h - 1, int(round(y1_f))))
        x2 = max(x1 + 1, min(w, int(round(x2_f))))
        y2 = max(y1 + 1, min(h, int(round(y2_f))))
        box_width_px = max(x2_f - x1_f, 1.0)

        reliable, reliability_note = evaluate_distance_reliability(
            cls_name=cls_name,
            x1=x1_f,
            y1=y1_f,
            x2=x2_f,
            y2=y2_f,
            frame_w=w,
            frame_h=h,
            camera_mode=False,
        )

        if reliable:
            distance_m: float | None = estimate_distance_m(focal_length_px, real_width_m, box_width_px)
            zone = _classify_with_limits(distance_m, vc_max, med_max)
            is_alert = zone["key"] == "very_close"
            if nearest_m is None or distance_m < nearest_m:
                nearest_m = distance_m
            badge_text = f"{cls_label} {conf * 100:.0f}% | approx. {distance_m:.1f}m"
        else:
            distance_m = None
            zone = ZONES["unreliable"]
            is_alert = False
            badge_text = f"{cls_label} {conf * 100:.0f}% | {reliability_note or 'Unreliable'}"

        class_counts[cls_label] += 1
        zone_counts[zone["key"]] += 1

        detections.append({
            "id": f"#{idx}",
            "class": cls_name,
            "label": cls_label,
            "confidence": round(conf, 3),
            "box": [x1, y1, x2, y2],
            "box_width_px": round(box_width_px, 1),
            "real_width_m": real_width_m,
            "reliable": reliable,
            "reliability_note": reliability_note,
            "distance_m": round(distance_m, 2) if distance_m is not None else None,
            "zone": zone["key"],
            "zone_label": zone["label"],
            "zone_hex": zone["hex"],
            "is_alert": is_alert,
        })

        area = (x2 - x1) * (y2 - y1)
        draw_queue.append((area, x1, y1, x2, y2, badge_text, zone["bgr"], is_alert, cls_name == "face"))

    # Draw larger boxes first so Face/Phone tags remain legible on top
    draw_queue.sort(key=lambda item: item[0], reverse=True)
    for _area, x1, y1, x2, y2, badge_text, color_bgr, is_alert, is_face in draw_queue:
        _draw_image_detection(annotated, x1, y1, x2, y2, badge_text, color_bgr, is_alert, prefer_below=is_face)

    cv2.imwrite(str(ann_path), annotated)

    detections.sort(
        key=lambda d: (
            0 if d["is_alert"] else 1,
            d["distance_m"] if d["distance_m"] is not None else 99999.0,
        )
    )

    nearest_zone = _classify_with_limits(nearest_m, vc_max, med_max) if nearest_m is not None else None
    processing_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    total = len(detections)
    summary_parts = [f"Detected {total} object{'s' if total != 1 else ''}"]
    if class_counts:
        summary_parts.append(", ".join(f"{cnt} {lbl}" for lbl, cnt in class_counts.most_common()))
    if nearest_m is not None and nearest_zone is not None:
        summary_parts.append(f"nearest approx. {nearest_m:.2f} m ({nearest_zone['label']})")

    return {
        "job_id": job_id,
        "filename": filename,
        "source_label": source_label,
        "summary": {
            "total_objects": total,
            "nearest_distance_m": round(nearest_m, 2) if nearest_m is not None else None,
            "nearest_zone": nearest_zone["key"] if nearest_zone else None,
            "nearest_zone_label": nearest_zone["label"] if nearest_zone else None,
            "alerts_count": zone_counts["very_close"],
            "very_close_count": zone_counts["very_close"],
            "medium_count": zone_counts["medium"],
            "far_count": zone_counts["far"],
            "unreliable_count": zone_counts["unreliable"],
            "summary_text": " — ".join(summary_parts) + ".",
        },
        "class_counts": dict(class_counts.most_common()),
        "detections": detections,
        "metadata": {
            "width": w,
            "height": h,
            "focal_length_px": focal_length_px,
            "model": model_name,
            "confidence_threshold": conf_thresh,
            "face_detector": "OpenCV FaceDetectorYN (YuNet, detection only)",
            "processing_ms": processing_ms,
            "monocular_note": (
                "Single-image distance estimates are approximate monocular calculations using "
                "assumed object widths and focal length. Edge-touching or partial-body person "
                "detections are flagged as unreliable."
            ),
        },
        "urls": {
            "original_url": f"/api/images/{job_id}/original",
            "annotated_url": f"/api/images/{job_id}/annotated",
            "download_url": f"/api/images/{job_id}/annotated?download=1",
        },
    }


def analyze_sample_image(sample_path: Path, focal_length_px: float) -> dict[str, Any]:
    return analyze_image_bytes(
        image_bytes=sample_path.read_bytes(),
        filename=sample_path.name,
        focal_length_px=focal_length_px,
        source_label="demonstration_sample",
    )


def find_image_paths(job_id: str) -> tuple[Path | None, Path | None]:
    orig_matches = list(UPLOADS_DIR.glob(f"img_{job_id}_orig.*"))
    orig_path = orig_matches[0] if orig_matches else None
    ann_path = OUTPUTS_DIR / f"img_{job_id}_annotated.png"
    return orig_path, (ann_path if ann_path.exists() else None)

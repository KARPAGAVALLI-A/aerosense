"""SQLite persistence for AeroSense analysis runs, tracked objects, and alerts.

Never stores camera frames. All dashboard, tracking, alert, and report views
read strictly real records from this database.
"""

from __future__ import annotations

import csv
import json
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import DATA_DIR, OUTPUTS_DIR

DB_PATH: Path = DATA_DIR / "aerosense.db"
_DB_LOCK = threading.Lock()


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    """Create tables if they do not exist."""
    with _DB_LOCK:
        conn = _connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS analysis_runs (
                    id TEXT PRIMARY KEY,
                    run_type TEXT NOT NULL,           -- 'image' | 'video'
                    filename TEXT NOT NULL,
                    source_label TEXT DEFAULT 'upload',
                    focal_length_px REAL DEFAULT 800,
                    status TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    created_date TEXT NOT NULL,       -- YYYY-MM-DD (UTC local)
                    objects_count INTEGER DEFAULT 0,
                    total_detections INTEGER DEFAULT 0,
                    nearest_distance_m REAL,
                    alerts_count INTEGER DEFAULT 0,
                    very_close_count INTEGER DEFAULT 0,
                    medium_count INTEGER DEFAULT 0,
                    far_count INTEGER DEFAULT 0,
                    unreliable_count INTEGER DEFAULT 0,
                    frames_processed INTEGER DEFAULT 0,
                    processing_fps REAL DEFAULT 0,
                    processing_time_s REAL DEFAULT 0,
                    class_counts_json TEXT DEFAULT '{}',
                    input_media_url TEXT DEFAULT '',
                    output_media_url TEXT DEFAULT '',
                    csv_url TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS tracked_objects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    track_id TEXT NOT NULL,
                    class_name TEXT NOT NULL,
                    label TEXT NOT NULL,
                    frames_seen INTEGER DEFAULT 1,
                    nearest_distance_m REAL,
                    avg_distance_m REAL,
                    zone TEXT NOT NULL,
                    zone_label TEXT NOT NULL,
                    peak_confidence REAL DEFAULT 0,
                    first_seen_s REAL DEFAULT 0,
                    last_seen_s REAL DEFAULT 0,
                    is_alert INTEGER DEFAULT 0,
                    cx_norm REAL,
                    cy_norm REAL,
                    FOREIGN KEY (run_id) REFERENCES analysis_runs(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT,
                    source_type TEXT NOT NULL,        -- 'image' | 'video' | 'camera'
                    filename TEXT DEFAULT '',
                    label TEXT DEFAULT '',
                    track_ids TEXT DEFAULT '',
                    distance_m REAL,
                    start_s REAL DEFAULT 0,
                    end_s REAL DEFAULT 0,
                    created_at REAL NOT NULL,
                    created_date TEXT NOT NULL,
                    FOREIGN KEY (run_id) REFERENCES analysis_runs(id) ON DELETE CASCADE
                );
                """
            )
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(tracked_objects)").fetchall()}
            if "cx_norm" not in cols:
                conn.execute("ALTER TABLE tracked_objects ADD COLUMN cx_norm REAL")
            if "cy_norm" not in cols:
                conn.execute("ALTER TABLE tracked_objects ADD COLUMN cy_norm REAL")
            run_cols = {row["name"] for row in conn.execute("PRAGMA table_info(analysis_runs)").fetchall()}
            if "result_json" not in run_cols:
                conn.execute("ALTER TABLE analysis_runs ADD COLUMN result_json TEXT DEFAULT ''")
            conn.commit()
        finally:
            conn.close()


def _today_str(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts if ts is not None else time.time())
    return dt.strftime("%Y-%m-%d")


def save_image_run(result: dict[str, Any], focal_length_px: float) -> None:
    """Persist a completed single-image analysis result."""
    init_db()
    now = time.time()
    today = _today_str(now)
    s = result.get("summary", {})
    m = result.get("metadata", {})
    urls = result.get("urls", {})
    run_id = str(result["job_id"])

    with _DB_LOCK:
        conn = _connect()
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO analysis_runs (
                    id, run_type, filename, source_label, focal_length_px, status,
                    created_at, created_date, objects_count, total_detections,
                    nearest_distance_m, alerts_count, very_close_count, medium_count,
                    far_count, unreliable_count, frames_processed, processing_fps,
                    processing_time_s, class_counts_json, input_media_url,
                    output_media_url, csv_url, result_json
                ) VALUES (?, 'image', ?, ?, ?, 'completed', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?, ?, ?, ?, '', ?)
                """,
                (
                    run_id,
                    str(result.get("filename", "image.jpg")),
                    str(result.get("source_label", "upload")),
                    float(focal_length_px),
                    now,
                    today,
                    int(s.get("total_objects", 0)),
                    int(s.get("total_objects", 0)),
                    s.get("nearest_distance_m"),
                    int(s.get("alerts_count", 0)),
                    int(s.get("very_close_count", 0)),
                    int(s.get("medium_count", 0)),
                    int(s.get("far_count", 0)),
                    int(s.get("unreliable_count", 0)),
                    round(float(m.get("processing_ms", 0.0)) / 1000.0, 3),
                    json.dumps(result.get("class_counts", {})),
                    str(urls.get("original_url", "")),
                    str(urls.get("annotated_url", "")),
                    json.dumps(result),
                ),
            )
            conn.execute("DELETE FROM tracked_objects WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM alerts WHERE run_id = ?", (run_id,))

            img_w = float(m.get("width") or 0)
            img_h = float(m.get("height") or 0)
            for det in result.get("detections", []):
                cx_n: float | None = None
                cy_n: float | None = None
                box = det.get("box")
                if isinstance(box, (list, tuple)) and len(box) == 4 and img_w > 0 and img_h > 0:
                    cx_n = round(((float(box[0]) + float(box[2])) / 2.0) / img_w, 4)
                    cy_n = round(((float(box[1]) + float(box[3])) / 2.0) / img_h, 4)
                conn.execute(
                    """
                    INSERT INTO tracked_objects (
                        run_id, track_id, class_name, label, frames_seen,
                        nearest_distance_m, avg_distance_m, zone, zone_label,
                        peak_confidence, first_seen_s, last_seen_s, is_alert, cx_norm, cy_norm
                    ) VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?)
                    """,
                    (
                        run_id,
                        str(det.get("id", "")),
                        str(det.get("class", "")),
                        str(det.get("label", "")),
                        det.get("distance_m"),
                        det.get("distance_m"),
                        str(det.get("zone", "unreliable")),
                        str(det.get("zone_label", "Unreliable")),
                        float(det.get("confidence", 0.0)),
                        1 if det.get("is_alert") else 0,
                        cx_n,
                        cy_n,
                    ),
                )
                if det.get("is_alert"):
                    conn.execute(
                        """
                        INSERT INTO alerts (
                            run_id, source_type, filename, label, track_ids,
                            distance_m, start_s, end_s, created_at, created_date
                        ) VALUES (?, 'image', ?, ?, ?, ?, 0, 0, ?, ?)
                        """,
                        (
                            run_id,
                            str(result.get("filename", "")),
                            str(det.get("label", "")),
                            str(det.get("id", "")),
                            det.get("distance_m"),
                            now,
                            today,
                        ),
                    )
            conn.commit()
        finally:
            conn.close()


def save_video_run(
    job_id: str,
    filename: str,
    focal_length_px: float,
    result: dict[str, Any],
    source_label: str = "upload",
) -> None:
    """Persist a completed video ByteTrack analysis result."""
    init_db()
    now = time.time()
    today = _today_str(now)
    s = result.get("summary", {})
    m = result.get("metadata", {})
    dl = result.get("downloads", {})

    with _DB_LOCK:
        conn = _connect()
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO analysis_runs (
                    id, run_type, filename, source_label, focal_length_px, status,
                    created_at, created_date, objects_count, total_detections,
                    nearest_distance_m, alerts_count, very_close_count, medium_count,
                    far_count, unreliable_count, frames_processed, processing_fps,
                    processing_time_s, class_counts_json, input_media_url,
                    output_media_url, csv_url, result_json
                ) VALUES (?, 'video', ?, ?, ?, 'completed', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    filename,
                    source_label,
                    float(focal_length_px),
                    now,
                    today,
                    int(s.get("objects_tracked", 0)),
                    int(s.get("total_detections", 0)),
                    s.get("nearest_distance_m"),
                    int(s.get("alerts_count", 0)),
                    int(s.get("very_close_count", 0)),
                    int(s.get("medium_count", 0)),
                    int(s.get("far_count", 0)),
                    int(s.get("unreliable_count", 0)),
                    int(m.get("frames_processed", 0)),
                    float(m.get("processing_fps", 0.0)),
                    float(m.get("processing_time_s", 0.0)),
                    json.dumps(result.get("class_counts", {})),
                    str(dl.get("input_video_url", "")),
                    str(dl.get("video_url", "")),
                    str(dl.get("csv_url", "")),
                    json.dumps(result),
                ),
            )
            conn.execute("DELETE FROM tracked_objects WHERE run_id = ?", (job_id,))
            conn.execute("DELETE FROM alerts WHERE run_id = ?", (job_id,))

            for t in result.get("tracks", []):
                conn.execute(
                    """
                    INSERT INTO tracked_objects (
                        run_id, track_id, class_name, label, frames_seen,
                        nearest_distance_m, avg_distance_m, zone, zone_label,
                        peak_confidence, first_seen_s, last_seen_s, is_alert
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        str(t.get("track_id", "")),
                        str(t.get("class", "")),
                        str(t.get("label", "")),
                        int(t.get("frames_seen", 1)),
                        t.get("nearest_distance_m"),
                        t.get("avg_distance_m"),
                        str(t.get("zone", "unreliable")),
                        str(t.get("zone_label", "Unreliable")),
                        float(t.get("peak_confidence", 0.0)),
                        float(t.get("first_seen_s", 0.0)),
                        float(t.get("last_seen_s", 0.0)),
                        1 if t.get("is_alert") else 0,
                    ),
                )

            for iv in result.get("alert_intervals", []):
                conn.execute(
                    """
                    INSERT INTO alerts (
                        run_id, source_type, filename, label, track_ids,
                        distance_m, start_s, end_s, created_at, created_date
                    ) VALUES (?, 'video', ?, 'Very Close', ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        filename,
                        ", ".join(f"#{tid}" for tid in iv.get("track_ids", [])),
                        iv.get("min_distance_m"),
                        float(iv.get("start_s", 0.0)),
                        float(iv.get("end_s", 0.0)),
                        now,
                        today,
                    ),
                )
            conn.commit()
        finally:
            conn.close()


def get_history_summary(uploaded_only: bool = False) -> dict[str, Any]:
    """Return aggregated real statistics, runs, tracked objects, alerts, and chart series.

    When uploaded_only=True, demonstration sample runs are excluded completely.
    """
    init_db()
    with _DB_LOCK:
        conn = _connect()
        try:
            if uploaded_only:
                runs_raw = conn.execute(
                    """
                    SELECT * FROM analysis_runs
                    WHERE source_label IN ('upload', 'uploaded')
                    ORDER BY created_at DESC LIMIT 100
                    """
                ).fetchall()
                tracks_raw = conn.execute(
                    """
                    SELECT t.*, r.filename, r.run_type
                    FROM tracked_objects t
                    JOIN analysis_runs r ON r.id = t.run_id
                    WHERE r.source_label IN ('upload', 'uploaded')
                    ORDER BY r.created_at DESC, t.id ASC
                    LIMIT 200
                    """
                ).fetchall()
                alerts_raw = conn.execute(
                    """
                    SELECT a.*
                    FROM alerts a
                    LEFT JOIN analysis_runs r ON r.id = a.run_id
                    WHERE a.run_id IS NULL OR r.source_label IN ('upload', 'uploaded')
                    ORDER BY a.created_at DESC LIMIT 200
                    """
                ).fetchall()
            else:
                runs_raw = conn.execute(
                    "SELECT * FROM analysis_runs ORDER BY created_at DESC LIMIT 100"
                ).fetchall()
                tracks_raw = conn.execute(
                    """
                    SELECT t.*, r.filename, r.run_type
                    FROM tracked_objects t
                    JOIN analysis_runs r ON r.id = t.run_id
                    ORDER BY r.created_at DESC, t.id ASC
                    LIMIT 200
                    """
                ).fetchall()
                alerts_raw = conn.execute(
                    "SELECT * FROM alerts ORDER BY created_at DESC LIMIT 200"
                ).fetchall()
        finally:
            conn.close()

    runs: list[dict[str, Any]] = []
    class_totals: dict[str, int] = {}
    very_close_total = medium_total = far_total = unreliable_total = 0
    total_objects = total_frames = total_alerts = image_runs = video_runs = 0

    for row in runs_raw:
        item = dict(row)
        try:
            cc = json.loads(item.get("class_counts_json") or "{}")
        except json.JSONDecodeError:
            cc = {}
        item["class_counts"] = cc
        item["created_label"] = datetime.fromtimestamp(float(item["created_at"])).strftime("%Y-%m-%d %H:%M")
        runs.append(item)

        if item["run_type"] == "image":
            image_runs += 1
        else:
            video_runs += 1
        total_objects += int(item.get("objects_count") or 0)
        total_frames += int(item.get("frames_processed") or 0)
        total_alerts += int(item.get("alerts_count") or 0)
        very_close_total += int(item.get("very_close_count") or 0)
        medium_total += int(item.get("medium_count") or 0)
        far_total += int(item.get("far_count") or 0)
        unreliable_total += int(item.get("unreliable_count") or 0)
        for k, v in cc.items():
            label = str(k).capitalize()
            class_totals[label] = class_totals.get(label, 0) + int(v)

    today = _today_str()
    alerts_list = [
        {
            **dict(a),
            "created_label": datetime.fromtimestamp(float(a["created_at"])).strftime("%Y-%m-%d %H:%M"),
            "is_today": a["created_date"] == today,
        }
        for a in alerts_raw
    ]
    tracks_list = [dict(t) for t in tracks_raw]
    today_alerts = [a for a in alerts_list if a["is_today"]]

    class_chart = [
        {"label": k, "count": v}
        for k, v in sorted(class_totals.items(), key=lambda x: x[1], reverse=True)
    ]
    zone_chart = [
        {"label": "Very Close (0–5 m)", "count": very_close_total, "color": "#ef4444"},
        {"label": "Medium (5–15 m)", "count": medium_total, "color": "#f59e0b"},
        {"label": "Far (> 15 m)", "count": far_total, "color": "#10b981"},
        {"label": "Unreliable", "count": unreliable_total, "color": "#64748b"},
    ]

    return {
        "total_runs": len(runs),
        "completed_count": len(runs),
        "total_jobs": len(runs),
        "image_runs": image_runs,
        "video_runs": video_runs,
        "total_tracked": total_objects,
        "total_frames": total_frames,
        "total_alerts": total_alerts,
        "today_alerts_count": len(today_alerts),
        "runs": runs,
        "tracks": tracks_list,
        "alerts": alerts_list,
        "today_alerts": today_alerts,
        "class_chart": class_chart,
        "zone_chart": zone_chart,
        "db_path": str(DB_PATH.name),
    }


def get_saved_run(run_id: str) -> dict[str, Any] | None:
    """Return a persisted run's full result payload (even after server restart)."""
    init_db()
    with _DB_LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM analysis_runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                return None
            tracks_rows = conn.execute(
                "SELECT * FROM tracked_objects WHERE run_id = ? ORDER BY id ASC",
                (run_id,),
            ).fetchall()
        finally:
            conn.close()

    item = dict(row)
    raw_json = item.get("result_json") or ""
    if raw_json:
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, dict):
                return {"run_type": item["run_type"], "job_id": item["id"], "filename": item["filename"], "result": parsed}
        except json.JSONDecodeError:
            pass

    # Fallback reconstruction for older rows created before result_json existed
    try:
        cc = json.loads(item.get("class_counts_json") or "{}")
    except json.JSONDecodeError:
        cc = {}
    zone_hex_map = {"very_close": "#ef4444", "medium": "#f59e0b", "far": "#10b981", "unreliable": "#64748b"}
    if item["run_type"] == "image":
        dets = [
            {
                "id": t["track_id"],
                "class": t["class_name"],
                "label": t["label"],
                "confidence": t["peak_confidence"],
                "box_width_px": 0,
                "distance_m": t["nearest_distance_m"],
                "zone": t["zone"],
                "zone_label": t["zone_label"],
                "zone_hex": zone_hex_map.get(t["zone"], "#64748b"),
                "is_alert": bool(t["is_alert"]),
                "reliability_note": "Distance not reliable" if t["nearest_distance_m"] is None else "",
            }
            for t in tracks_rows
        ]
        reconstructed = {
            "job_id": item["id"],
            "filename": item["filename"],
            "source_label": item["source_label"],
            "summary": {
                "total_objects": item["objects_count"],
                "nearest_distance_m": item["nearest_distance_m"],
                "nearest_zone_label": "",
                "alerts_count": item["alerts_count"],
                "very_close_count": item["very_close_count"],
                "medium_count": item["medium_count"],
                "far_count": item["far_count"],
                "unreliable_count": item["unreliable_count"],
                "summary_text": f"Restored from SQLite ({item['filename']}, {item['objects_count']} object(s)).",
            },
            "class_counts": cc,
            "detections": dets,
            "metadata": {
                "width": "—",
                "height": "—",
                "processing_ms": round(float(item.get("processing_time_s") or 0) * 1000.0, 1),
            },
            "urls": {
                "original_url": item["input_media_url"],
                "annotated_url": item["output_media_url"],
                "download_url": f"{item['output_media_url']}?download=1" if item["output_media_url"] else "",
            },
        }
        return {"run_type": "image", "job_id": item["id"], "filename": item["filename"], "result": reconstructed}

    tracks = [
        {
            "track_id": t["track_id"],
            "class": t["class_name"],
            "label": t["label"],
            "nearest_distance_m": t["nearest_distance_m"],
            "avg_distance_m": t["avg_distance_m"],
            "zone": t["zone"],
            "zone_label": t["zone_label"],
            "zone_hex": zone_hex_map.get(t["zone"], "#64748b"),
            "frames_seen": t["frames_seen"],
            "peak_confidence": t["peak_confidence"],
            "nearest_timestamp_s": t["first_seen_s"],
            "is_alert": bool(t["is_alert"]),
        }
        for t in tracks_rows
    ]
    reconstructed_vid = {
        "summary": {
            "objects_tracked": item["objects_count"],
            "total_detections": item["total_detections"],
            "nearest_distance_m": item["nearest_distance_m"],
            "alerts_count": item["alerts_count"],
            "very_close_count": item["very_close_count"],
            "medium_count": item["medium_count"],
            "far_count": item["far_count"],
            "unreliable_count": item["unreliable_count"],
        },
        "class_counts": cc,
        "tracks": tracks,
        "alert_intervals": [],
        "metadata": {
            "frames_processed": item["frames_processed"],
            "processing_fps": item["processing_fps"],
            "processing_time_s": item["processing_time_s"],
            "width": "—",
            "height": "—",
            "fps": "—",
            "encoder": "H.264",
            "model": "yolo11s.pt",
        },
        "downloads": {
            "input_video_url": item["input_media_url"],
            "video_url": item["output_media_url"],
            "csv_url": item["csv_url"],
        },
    }
    return {"run_type": "video", "job_id": item["id"], "filename": item["filename"], "result": reconstructed_vid}


def count_hidden_sample_runs() -> int:
    """Count demonstration_sample runs hidden from upload-only Analytics."""
    init_db()
    with _DB_LOCK:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM analysis_runs WHERE source_label NOT IN ('upload', 'uploaded')"
            ).fetchone()
            return int(row["cnt"]) if row else 0
        finally:
            conn.close()


def get_uploaded_only_summary() -> dict[str, Any]:
    """Convenience helper: strictly user-uploaded runs (never demonstration samples)."""
    return get_history_summary(uploaded_only=True)


def get_run_telemetry(run_id: str, uploaded_only: bool = False) -> dict[str, Any] | None:
    """Return real trajectory heatmap, distance timeline, radar points, and dwell data for one persisted run."""
    init_db()
    with _DB_LOCK:
        conn = _connect()
        try:
            if uploaded_only:
                row = conn.execute(
                    """
                    SELECT * FROM analysis_runs
                    WHERE id = ? AND source_label IN ('upload', 'uploaded')
                    """,
                    (run_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM analysis_runs WHERE id = ?",
                    (run_id,),
                ).fetchone()
            if row is None:
                return None
            tracks_rows = conn.execute(
                "SELECT * FROM tracked_objects WHERE run_id = ? ORDER BY frames_seen DESC, id ASC",
                (run_id,),
            ).fetchall()
            alert_rows = conn.execute(
                "SELECT * FROM alerts WHERE run_id = ? ORDER BY start_s ASC, id ASC",
                (run_id,),
            ).fetchall()
        finally:
            conn.close()

    run = dict(row)
    try:
        run["class_counts"] = json.loads(run.get("class_counts_json") or "{}")
    except json.JSONDecodeError:
        run["class_counts"] = {}
    run["created_label"] = datetime.fromtimestamp(float(run["created_at"])).strftime("%Y-%m-%d %H:%M")

    tracks = [dict(t) for t in tracks_rows]
    alerts = [
        {
            **dict(a),
            "created_label": datetime.fromtimestamp(float(a["created_at"])).strftime("%Y-%m-%d %H:%M"),
        }
        for a in alert_rows
    ]

    heatmap_points: list[list[float]] = []
    timeline: list[dict[str, Any]] = []
    radar_points: list[dict[str, Any]] = []
    frame_w = 0.0
    frame_h = 0.0

    # Video runs: parse real frame-level CSV produced by ByteTrack processor
    csv_path = OUTPUTS_DIR / f"{run_id}_results.csv"
    if run["run_type"] == "video" and csv_path.exists():
        raw_rows: list[dict[str, str]] = []
        max_x2 = 0.0
        max_y2 = 0.0
        with csv_path.open("r", encoding="utf-8", errors="ignore") as f:
            reader = csv.DictReader(f)
            for rec in reader:
                raw_rows.append(rec)
                try:
                    x2 = float(rec.get("x2") or 0)
                    y2 = float(rec.get("y2") or 0)
                    if x2 > max_x2:
                        max_x2 = x2
                    if y2 > max_y2:
                        max_y2 = y2
                except ValueError:
                    pass

        # Read exact video frame dimensions when video exists on disk
        vid_path = OUTPUTS_DIR / f"{run_id}_annotated.mp4"
        if vid_path.exists():
            try:
                import cv2

                cap = cv2.VideoCapture(str(vid_path))
                if cap.isOpened():
                    frame_w = float(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                    frame_h = float(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
                cap.release()
            except Exception:  # noqa: BLE001
                pass
        if frame_w <= 0:
            frame_w = max(max_x2, 1.0)
        if frame_h <= 0:
            frame_h = max(max_y2, 1.0)

        # Subsample evenly if massive CSV to keep browser snappy
        step_hm = max(1, len(raw_rows) // 2500)
        by_bucket: dict[int, dict[str, Any]] = {}
        radar_by_time: dict[float, list[dict[str, Any]]] = {}

        for idx, rec in enumerate(raw_rows):
            try:
                x1 = float(rec.get("x1") or 0)
                y1 = float(rec.get("y1") or 0)
                x2 = float(rec.get("x2") or 0)
                y2 = float(rec.get("y2") or 0)
                t_s = float(rec.get("timestamp_s") or 0)
            except ValueError:
                continue

            cx_norm = max(0.0, min(1.0, ((x1 + x2) / 2.0) / frame_w))
            cy_norm = max(0.0, min(1.0, ((y1 + y2) / 2.0) / frame_h))
            dist_raw = rec.get("approx_distance_m") or ""
            dist_m: float | None = None
            if dist_raw != "":
                try:
                    dist_m = round(float(dist_raw), 2)
                except ValueError:
                    dist_m = None
            is_alert = str(rec.get("alert", "")).upper() == "YES"
            zone_label = str(rec.get("zone") or "")
            if "Very Close" in zone_label:
                zone_key = "very_close"
            elif "Medium" in zone_label:
                zone_key = "medium"
            elif "Far" in zone_label:
                zone_key = "far"
            else:
                zone_key = "unreliable"

            if idx % step_hm == 0:
                heatmap_points.append([round(cx_norm, 3), round(cy_norm, 3)])

            # Timeline bucket (every 0.5 s)
            bucket = int(round(t_s * 2))
            b = by_bucket.get(bucket)
            if b is None:
                b = {"t": round(bucket / 2.0, 1), "nearest_m": dist_m, "active_ids": set(), "alerts": 0}
                by_bucket[bucket] = b
            b["active_ids"].add(str(rec.get("track_id", "")))
            if dist_m is not None and (b["nearest_m"] is None or dist_m < b["nearest_m"]):
                b["nearest_m"] = dist_m
            if is_alert:
                b["alerts"] += 1

            # Radar snapshot bucket (round to 0.2s)
            tb = round(round(t_s * 5) / 5.0, 2)
            # Map cx_norm (0..1) -> horizontal angle across radar arc (150° left -> 30° right)
            angle_deg = round(150.0 - cx_norm * 120.0, 1)
            rlist = radar_by_time.setdefault(tb, [])
            if len(rlist) < 25:
                rlist.append({
                    "track_id": str(rec.get("track_id", "")),
                    "label": str(rec.get("class", "")).capitalize(),
                    "angle_deg": angle_deg,
                    "distance_m": dist_m,
                    "zone": zone_key,
                    "is_alert": is_alert,
                })

        for bk in sorted(by_bucket.keys()):
            b = by_bucket[bk]
            timeline.append({
                "t": b["t"],
                "nearest_m": b["nearest_m"],
                "active_count": len(b["active_ids"]),
                "alerts": b["alerts"],
            })

        # Keep up to 150 evenly spaced radar time slices
        t_keys = sorted(radar_by_time.keys())
        r_step = max(1, len(t_keys) // 150)
        for tk in t_keys[::r_step]:
            radar_points.append({"t": tk, "items": radar_by_time[tk]})

    else:
        # Uploaded image: real points from tracked_objects
        img_items: list[dict[str, Any]] = []
        for idx, t in enumerate(tracks):
            cx_n = t.get("cx_norm")
            cy_n = t.get("cy_norm")
            if cx_n is None:
                cx_n = (idx + 0.5) / max(1, len(tracks))
            if cy_n is None:
                cy_n = 0.55
            cx_f = max(0.0, min(1.0, float(cx_n)))
            cy_f = max(0.0, min(1.0, float(cy_n)))
            heatmap_points.append([round(cx_f, 3), round(cy_f, 3)])
            img_items.append({
                "track_id": str(t.get("track_id", "")),
                "label": str(t.get("label", "")),
                "angle_deg": round(150.0 - cx_f * 120.0, 1),
                "distance_m": t.get("nearest_distance_m"),
                "zone": str(t.get("zone", "unreliable")),
                "is_alert": bool(t.get("is_alert")),
            })
        if img_items:
            radar_points.append({"t": 0.0, "items": img_items})

    # Dwell / Behavior bar chart (real tracked frames & duration per track ID)
    dwell = [
        {
            "id": f"#{t['track_id']} {t['label']}" if not str(t["track_id"]).startswith("#") else f"{t['track_id']} {t['label']}",
            "frames_seen": int(t.get("frames_seen") or 1),
            "duration_s": round(max(0.0, float(t.get("last_seen_s") or 0) - float(t.get("first_seen_s") or 0)), 2),
            "nearest_m": t.get("nearest_distance_m"),
            "zone": str(t.get("zone") or "unreliable"),
        }
        for t in tracks[:16]
    ]

    # Category rollup for Object Tracking panel (People / Vehicles / Two-Wheelers)
    cc = run["class_counts"]
    people = sum(int(v) for k, v in cc.items() if str(k).lower() in ("person", "face"))
    vehicles = sum(int(v) for k, v in cc.items() if str(k).lower() in ("car", "bus", "truck"))
    two_wheelers = sum(int(v) for k, v in cc.items() if str(k).lower() in ("bicycle", "motorcycle"))
    other = sum(int(v) for k, v in cc.items() if str(k).lower() not in ("person", "face", "car", "bus", "truck", "bicycle", "motorcycle"))

    return {
        "run": run,
        "tracks": tracks,
        "alerts": alerts,
        "counts_group": {
            "people": people,
            "vehicles": vehicles,
            "two_wheelers": two_wheelers,
            "other": other,
        },
        "heatmap_points": heatmap_points,
        "timeline": timeline,
        "radar_frames": radar_points,
        "dwell": dwell,
        "zone_counts": {
            "very_close": int(run.get("very_close_count") or 0),
            "medium": int(run.get("medium_count") or 0),
            "far": int(run.get("far_count") or 0),
            "unreliable": int(run.get("unreliable_count") or 0),
        },
    }


def clear_history() -> None:
    """Clear stored analysis history (explicit user action from Settings)."""
    init_db()
    with _DB_LOCK:
        conn = _connect()
        try:
            conn.execute("DELETE FROM alerts")
            conn.execute("DELETE FROM tracked_objects")
            conn.execute("DELETE FROM analysis_runs")
            conn.commit()
        finally:
            conn.close()


init_db()

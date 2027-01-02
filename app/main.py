"""FastAPI application serving AeroSense landing, AI Analysis Center, Gallery, Live Monitoring, and APIs."""

from __future__ import annotations

import asyncio
import re
import shutil
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.auth import (
    SESSION_COOKIE,
    SESSION_TTL_S,
    authenticate_local_user,
    create_session_token,
    get_current_user,
    is_https_request,
    register_local_user,
)

from app.camera import (
    analyze_aerial_frame,
    analyze_camera_frame,
    analyze_stream_url_frame,
    calibrate_from_frame,
    camera_sessions,
)
from app.db import (
    clear_history,
    count_hidden_sample_runs,
    get_history_summary,
    get_run_telemetry,
    get_saved_run,
    get_uploaded_only_summary,
    save_image_run,
)
from app.reports_export import build_runs_csv, build_runs_pdf
from app.config import (
    ALLOWED_EXTENSIONS,
    ALLOWED_IMAGE_EXTENSIONS,
    ASSETS_DIR,
    CAMERA_MIN_CONTINUOUS_FRAMES,
    DEFAULT_CAMERA_ALERT_LIMIT_M,
    DEFAULT_CONFIDENCE,
    DEFAULT_FOCAL_LENGTH_PX,
    FACE_META,
    FACE_MODEL_PATH,
    IMAGE_DEFAULT_CONFIDENCE,
    MAX_CAMERA_ALERT_LIMIT_M,
    MAX_FOCAL_LENGTH_PX,
    MAX_IMAGE_UPLOAD_BYTES,
    MAX_IMAGE_UPLOAD_MB,
    MAX_UPLOAD_BYTES,
    MAX_UPLOAD_MB,
    MIN_CAMERA_ALERT_LIMIT_M,
    MIN_CONTINUOUS_FRAMES,
    MIN_FOCAL_LENGTH_PX,
    MODEL_NAME,
    MODEL_PATH,
    OUTPUTS_DIR,
    PHONE_CAMERA_CONFIDENCE,
    PHONE_UPLOAD_CONFIDENCE,
    SMOOTHING_WINDOW,
    STATIC_DIR,
    TARGET_CLASSES,
    TEMPLATES_DIR,
    UPLOADS_DIR,
    ZONES,
)
from app.image_analyzer import analyze_image_bytes, analyze_sample_image, find_image_paths
from app.jobs import job_manager
from app.processor import process_video_job
from app.samples import get_sample_path, list_available_samples
from app.settings_store import (
    ALL_CLASS_KEYS,
    AVAILABLE_MODELS,
    DEFAULT_WIDTHS,
    get_available_models_info,
    get_settings,
    reset_settings,
    update_settings,
)

app = FastAPI(
    title="AeroSense",
    description="Commercial-style AI drone vision prototype: detection, tracking, range estimation, and proximity alerts.",
    version="1.0.0",
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

PROTECTED_HTML_PATHS = {
    "/dashboard",
    "/analysis",
    "/demo",
    "/gallery",
    "/live",
    "/detection",
    "/distance",
    "/tracking",
    "/alerts",
    "/reports",
    "/analytics",
    "/calibration",
    "/settings",
    "/database",
}


def _safe_next(raw: str | None) -> str:
    val = (raw or "").strip()
    if val.startswith("/") and not val.startswith("//"):
        return val
    return "/dashboard"


@app.middleware("http")
async def auth_guard_middleware(request: Request, call_next):
    if request.method == "GET" and request.url.path in PROTECTED_HTML_PATHS:
        if get_current_user(request) is None:
            target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
            return RedirectResponse(
                url=f"/login?next={__import__('urllib.parse', fromlist=['quote']).quote(target)}",
                status_code=302,
            )
    return await call_next(request)

SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
SAFE_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
SAFE_JOB_RE = re.compile(r"^[a-f0-9]{12}$")


def _sanitize_filename(name: str) -> str:
    stem = Path(name or "file").name
    cleaned = SAFE_FILENAME_RE.sub("_", stem).strip("._")
    return cleaned or "upload"


def _format_num(v: float) -> str:
    return f"{v:.0f}" if abs(v - round(v)) < 1e-6 else f"{v:g}"


def _common_context(request: Request, active_page: str, title: str) -> dict[str, object]:
    s = get_settings()
    widths = s.get("object_widths_m", DEFAULT_WIDTHS)
    classes_list = [
        {**FACE_META, "real_width_m": widths.get("face", FACE_META["real_width_m"])},
        *[
            {**meta, "real_width_m": widths.get(str(meta["name"]), meta["real_width_m"])}
            for meta in TARGET_CLASSES.values()
        ],
    ]
    vc_max = float(s["zone_very_close_m"])
    med_max = float(s["zone_medium_m"])
    zones_list = [
        {**ZONES["very_close"], "max_m": vc_max, "range_label": f"0–{_format_num(vc_max)} m"},
        {**ZONES["medium"], "min_m": vc_max, "max_m": med_max, "range_label": f"{_format_num(vc_max)}–{_format_num(med_max)} m"},
        {**ZONES["far"], "min_m": med_max, "range_label": f"> {_format_num(med_max)} m"},
    ]
    focal_val = float(s["focal_length_px"])
    return {
        "request": request,
        "active_page": active_page,
        "page_title": title,
        "current_user": get_current_user(request),
        "app_settings": s,
        "available_models": get_available_models_info(),
        "all_class_keys": ALL_CLASS_KEYS,
        "default_widths": DEFAULT_WIDTHS,
        "classes": classes_list,
        "zones": zones_list,
        "default_focal_length": int(focal_val) if abs(focal_val - round(focal_val)) < 1e-6 else round(focal_val, 1),
        "default_camera_alert_limit": DEFAULT_CAMERA_ALERT_LIMIT_M,
        "min_confidence": float(s["confidence_threshold"]),
        "image_min_confidence": IMAGE_DEFAULT_CONFIDENCE,
        "min_continuous_frames": MIN_CONTINUOUS_FRAMES,
        "camera_min_frames": CAMERA_MIN_CONTINUOUS_FRAMES,
        "smoothing_window": SMOOTHING_WINDOW,
        "model_name": str(s["model_name"]),
        "max_upload_mb": MAX_UPLOAD_MB,
        "max_image_upload_mb": MAX_IMAGE_UPLOAD_MB,
        "has_hero_img": (ASSETS_DIR / "hero_aerial.jpg").exists(),
        "has_about_img": (ASSETS_DIR / "about_aerial.jpg").exists(),
    }


# ---------- Authentication Pages & APIs (Email/Password + Demo Guest) ----------


def _attach_session_cookie(resp: Response, request: Request, user: dict[str, object]) -> None:
    token = create_session_token(user)
    resp.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_TTL_S,
        httponly=True,
        samesite="lax",
        secure=is_https_request(request),
        path="/",
    )


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, next: str = "/dashboard", error: str = "") -> HTMLResponse:
    safe_next = _safe_next(next)
    if get_current_user(request) is not None and not error:
        return RedirectResponse(url=safe_next, status_code=302)  # type: ignore[return-value]
    ctx = _common_context(request, "login", "Sign In — AeroSense")
    ctx["next_url"] = safe_next
    ctx["auth_error"] = error
    return templates.TemplateResponse(request=request, name="login.html", context=ctx)


@app.get("/api/auth/me")
async def auth_me_api(request: Request) -> dict[str, object]:
    user = get_current_user(request)
    if user is None:
        return {"authenticated": False, "user": None}
    return {"authenticated": True, "user": user}


@app.post("/api/auth/register")
async def auth_register_api(request: Request) -> JSONResponse:
    try:
        body = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="Invalid JSON payload.") from exc
    try:
        user = register_local_user(
            name=str(body.get("name", "")),
            email=str(body.get("email", "")),
            password=str(body.get("password", "")),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    resp = JSONResponse(status_code=201, content={"authenticated": True, "user": user})
    _attach_session_cookie(resp, request, user)
    return resp


@app.post("/api/auth/login")
async def auth_login_api(request: Request) -> JSONResponse:
    try:
        body = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="Invalid JSON payload.") from exc
    try:
        user = authenticate_local_user(
            email=str(body.get("email", "")),
            password=str(body.get("password", "")),
        )
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    resp = JSONResponse(status_code=200, content={"authenticated": True, "user": user})
    _attach_session_cookie(resp, request, user)
    return resp


@app.post("/api/auth/guest")
async def auth_guest_api(request: Request) -> JSONResponse:
    guest_user = {
        "id": 0,
        "email": "guest@aerosense.demo",
        "name": "Demo Guest",
        "picture": "",
        "provider": "guest",
    }
    resp = JSONResponse(status_code=200, content={"authenticated": True, "user": guest_user})
    _attach_session_cookie(resp, request, guest_user)
    return resp


@app.post("/api/auth/logout")
async def auth_logout_api() -> JSONResponse:
    resp = JSONResponse(status_code=200, content={"authenticated": False})
    resp.delete_cookie(key=SESSION_COOKIE, path="/")
    return resp


# ---------- HTML Pages ----------


@app.get("/", response_class=HTMLResponse)
async def home_page(request: Request) -> HTMLResponse:
    ctx = _common_context(request, "home", "AeroSense — Intelligent Vision. Precise Awareness.")
    ctx["featured_samples"] = list_available_samples()[:6]
    return templates.TemplateResponse(request=request, name="index.html", context=ctx)


@app.get("/analysis", response_class=HTMLResponse)
async def analysis_page(request: Request) -> HTMLResponse:
    ctx = _common_context(request, "analysis", "AI Analysis Center — AeroSense")
    ctx["image_samples"] = list_available_samples("image")
    ctx["video_samples"] = list_available_samples("video")
    ctx["recent_runs"] = get_history_summary()["runs"][:8]
    return templates.TemplateResponse(request=request, name="analysis.html", context=ctx)


@app.get("/demo", response_class=HTMLResponse)
async def demo_redirect_compat(request: Request, mode: str | None = None) -> HTMLResponse:
    """Keep /demo bookmarks working cleanly (camera mode opens Live Monitoring)."""
    if mode == "camera":
        ctx = _common_context(request, "live", "Live Monitoring — AeroSense")
        return templates.TemplateResponse(request=request, name="live.html", context=ctx)
    ctx = _common_context(request, "analysis", "AI Analysis Center — AeroSense")
    ctx["image_samples"] = list_available_samples("image")
    ctx["video_samples"] = list_available_samples("video")
    ctx["recent_runs"] = get_history_summary()["runs"][:8]
    return templates.TemplateResponse(request=request, name="analysis.html", context=ctx)


@app.get("/gallery", response_class=HTMLResponse)
async def gallery_page(request: Request) -> HTMLResponse:
    ctx = _common_context(request, "gallery", "Explore AI Demonstrations — AeroSense")
    ctx["image_samples"] = list_available_samples("image")
    ctx["video_samples"] = list_available_samples("video")
    return templates.TemplateResponse(request=request, name="gallery.html", context=ctx)


@app.get("/live", response_class=HTMLResponse)
async def live_page(request: Request) -> HTMLResponse:
    ctx = _common_context(request, "live", "Live Monitoring — AeroSense")
    ctx["aerial_samples"] = list_available_samples("video")
    return templates.TemplateResponse(request=request, name="live.html", context=ctx)


@app.get("/technology", response_class=HTMLResponse)
async def technology_page(request: Request) -> HTMLResponse:
    ctx = _common_context(request, "technology", "Technology — AeroSense")
    return templates.TemplateResponse(request=request, name="technology.html", context=ctx)


# ---------- Additional Planned Platform Pages (Zero Duplication) ----------


def _collect_jobs_summary() -> dict[str, object]:
    """Read real persisted analysis history, tracked objects, alerts, and chart data from SQLite."""
    db_summary = get_history_summary()
    mem_jobs = [j.to_dict(include_result=True) for j in job_manager.list_jobs()]
    db_summary["jobs"] = mem_jobs
    return db_summary


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page(request: Request) -> HTMLResponse:
    ctx = _common_context(request, "dashboard", "Dashboard — AeroSense")
    ctx["stats"] = _collect_jobs_summary()
    ctx["image_samples_count"] = len(list_available_samples("image"))
    ctx["video_samples_count"] = len(list_available_samples("video"))
    return templates.TemplateResponse(request=request, name="dashboard.html", context=ctx)


@app.get("/detection", response_class=HTMLResponse)
async def detection_page(request: Request) -> HTMLResponse:
    ctx = _common_context(request, "detection", "Object Detection — AeroSense")
    ctx["phone_camera_conf"] = PHONE_CAMERA_CONFIDENCE
    ctx["phone_upload_conf"] = PHONE_UPLOAD_CONFIDENCE
    ctx["image_samples"] = list_available_samples("image")[:3]
    return templates.TemplateResponse(request=request, name="detection.html", context=ctx)


@app.get("/distance", response_class=HTMLResponse)
@app.get("/calibration", response_class=HTMLResponse)
async def calibration_page(request: Request) -> HTMLResponse:
    ctx = _common_context(request, "calibration", "Calibration & Range — AeroSense")
    return templates.TemplateResponse(request=request, name="calibration.html", context=ctx)


@app.get("/tracking", response_class=HTMLResponse)
async def tracking_page(request: Request) -> HTMLResponse:
    ctx = _common_context(request, "tracking", "Object Tracking — AeroSense")
    ctx["stats"] = _collect_jobs_summary()
    return templates.TemplateResponse(request=request, name="tracking.html", context=ctx)


@app.get("/alerts", response_class=HTMLResponse)
async def alerts_page(request: Request) -> HTMLResponse:
    ctx = _common_context(request, "alerts", "Proximity Alerts — AeroSense")
    ctx["stats"] = _collect_jobs_summary()
    return templates.TemplateResponse(request=request, name="alerts.html", context=ctx)


@app.get("/reports", response_class=HTMLResponse)
@app.get("/analytics", response_class=HTMLResponse)
async def reports_page(request: Request, scope: str = "all") -> HTMLResponse:
    ctx = _common_context(request, "reports", "Analytics & Reports — AeroSense")
    uploads_only = scope == "uploads"
    ctx["scope"] = "uploads" if uploads_only else "all"
    ctx["stats"] = get_uploaded_only_summary() if uploads_only else get_history_summary()
    ctx["hidden_sample_runs"] = count_hidden_sample_runs() if uploads_only else 0
    return templates.TemplateResponse(request=request, name="reports.html", context=ctx)


@app.get("/api/runs/{run_id}")
async def get_saved_run_api(run_id: str) -> JSONResponse:
    if not SAFE_JOB_RE.match(run_id):
        raise HTTPException(status_code=400, detail="Invalid run ID.")
    saved = get_saved_run(run_id)
    if saved is None:
        raise HTTPException(status_code=404, detail="Saved analysis run not found.")
    return JSONResponse(status_code=200, content=saved)


@app.get("/api/analytics/run/{run_id}")
async def analytics_run_api(run_id: str) -> JSONResponse:
    if not SAFE_JOB_RE.match(run_id):
        raise HTTPException(status_code=400, detail="Invalid run ID.")
    data = get_run_telemetry(run_id, uploaded_only=False)
    if data is None:
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    return JSONResponse(status_code=200, content=data)


@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request) -> HTMLResponse:
    ctx = _common_context(request, "settings", "Dataset, Models & Settings — AeroSense")
    ctx["yolo_exists"] = MODEL_PATH.exists()
    ctx["yolo_size_mb"] = round(MODEL_PATH.stat().st_size / (1024 * 1024), 2) if MODEL_PATH.exists() else 0.0
    ctx["face_exists"] = FACE_MODEL_PATH.exists()
    ctx["face_size_kb"] = round(FACE_MODEL_PATH.stat().st_size / 1024, 1) if FACE_MODEL_PATH.exists() else 0.0
    ctx["image_samples_count"] = len(list_available_samples("image"))
    ctx["video_samples_count"] = len(list_available_samples("video"))
    ctx["phone_camera_conf"] = PHONE_CAMERA_CONFIDENCE
    ctx["phone_upload_conf"] = PHONE_UPLOAD_CONFIDENCE
    return templates.TemplateResponse(request=request, name="settings.html", context=ctx)


@app.get("/database", response_class=HTMLResponse)
async def database_page(request: Request) -> HTMLResponse:
    import sqlite3
    from datetime import datetime

    from app.db import DB_PATH

    ctx = _common_context(request, "settings", "Database — AeroSense")
    preferred = ["analysis_runs", "tracked_objects", "alerts", "app_settings", "users"]
    tables: dict[str, dict[str, object]] = {}
    schemas: dict[str, str] = {}
    db_size_kb = round(DB_PATH.stat().st_size / 1024, 1) if DB_PATH.exists() else 0.0

    def _fmt(col: str, val: object) -> str:
        if val is None:
            return "NULL"
        if col == "password_hash" and isinstance(val, str) and val:
            return val[:12] + "... (scrypt)"
        if col == "created_at" and isinstance(val, (int, float)):
            try:
                return datetime.fromtimestamp(val).strftime("%Y-%m-%d %H:%M:%S")
            except Exception:  # noqa: BLE001
                return str(val)
        s = str(val)
        return s[:180] + "..." if len(s) > 180 else s

    if DB_PATH.exists():
        conn = sqlite3.connect(str(DB_PATH))
        conn.row_factory = sqlite3.Row
        try:
            all_names = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name != 'sqlite_sequence' ORDER BY name"
                ).fetchall()
            ]
            ordered = [t for t in preferred if t in all_names] + [t for t in all_names if t not in preferred]
            for name in ordered:
                cur = conn.execute(f'SELECT * FROM "{name}" LIMIT 250')
                cols = [d[0] for d in cur.description] if cur.description else []
                rows = [[_fmt(c, row[c]) for c in cols] for row in cur.fetchall()]
                total_cnt = int(conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0])
                tables[name] = {"columns": cols, "rows": rows, "count": total_cnt}
                srow = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
                schemas[name] = str(srow[0]) if srow and srow[0] else ""
        finally:
            conn.close()

    ctx["table_names"] = list(tables.keys())
    ctx["tables"] = tables
    ctx["schemas"] = schemas
    ctx["db_size_kb"] = db_size_kb
    return templates.TemplateResponse(request=request, name="database.html", context=ctx)


@app.get("/api/jobs")
async def list_jobs_api() -> dict[str, object]:
    return _collect_jobs_summary()


@app.get("/api/dashboard")
async def dashboard_api() -> dict[str, object]:
    return get_history_summary()


@app.get("/api/alerts/today")
async def today_alerts_api() -> dict[str, object]:
    h = get_history_summary()
    return {
        "today_alerts_count": h["today_alerts_count"],
        "today_alerts": h["today_alerts"],
        "total_alerts": h["total_alerts"],
    }


@app.get("/api/reports/export.csv")
async def export_reports_csv() -> Response:
    csv_bytes = build_runs_csv(get_history_summary())
    return Response(
        content=csv_bytes,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="aerosense_analytics_report.csv"'},
    )


@app.get("/api/reports/export.pdf")
async def export_reports_pdf() -> Response:
    pdf_bytes = build_runs_pdf(get_history_summary())
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="aerosense_analytics_report.pdf"'},
    )


@app.delete("/api/history")
async def clear_history_api() -> dict[str, object]:
    clear_history()
    return {"status": "cleared"}


# ---------- Application Settings API ----------


@app.get("/api/settings")
async def get_settings_api() -> dict[str, object]:
    return {"settings": get_settings(), "models": get_available_models_info()}


@app.put("/api/settings")
async def update_settings_api(request: Request) -> JSONResponse:
    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="Invalid JSON payload.") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Settings payload must be a JSON object.")

    # Strict validation for key fields so invalid UI/API inputs return 400 clearly
    if "primary_color" in payload:
        pc = str(payload["primary_color"]).strip()
        if not re.match(r"^#[0-9a-fA-F]{6}$", pc):
            raise HTTPException(status_code=400, detail="primary_color must be a valid 6-digit hex color (e.g. #1d95ad).")

    if "model_name" in payload and str(payload["model_name"]) not in AVAILABLE_MODELS:
        raise HTTPException(status_code=400, detail=f"Unsupported model. Choose from: {', '.join(AVAILABLE_MODELS)}.")

    if "enabled_classes" in payload:
        if not isinstance(payload["enabled_classes"], list):
            raise HTTPException(status_code=400, detail="enabled_classes must be a list.")
        valid = [str(k) for k in payload["enabled_classes"] if str(k) in ALL_CLASS_KEYS]
        if not valid:
            raise HTTPException(status_code=400, detail="Select at least one class to detect.")

    cur = get_settings()
    try:
        vc_check = float(payload.get("zone_very_close_m", cur["zone_very_close_m"]))
        md_check = float(payload.get("zone_medium_m", cur["zone_medium_m"]))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Zone limits must be valid numbers.") from exc
    if vc_check < 0.5 or md_check < 1.0 or md_check <= vc_check:
        raise HTTPException(
            status_code=400,
            detail="Zone limits must satisfy: Medium limit > Very Close limit (Very Close ≥ 0.5 m).",
        )

    if "focal_length_px" in payload:
        try:
            fval = float(payload["focal_length_px"])
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="focal_length_px must be a number.") from exc
        if fval < MIN_FOCAL_LENGTH_PX or fval > MAX_FOCAL_LENGTH_PX:
            raise HTTPException(
                status_code=400,
                detail=f"Focal length must be between {int(MIN_FOCAL_LENGTH_PX)} and {int(MAX_FOCAL_LENGTH_PX)} px.",
            )

    if "object_widths_m" in payload:
        if not isinstance(payload["object_widths_m"], dict):
            raise HTTPException(status_code=400, detail="object_widths_m must be an object.")
        for k, v in payload["object_widths_m"].items():
            if k in ALL_CLASS_KEYS:
                try:
                    wv = float(v)
                except (TypeError, ValueError) as exc:
                    raise HTTPException(status_code=400, detail=f"Width for {k} must be a number.") from exc
                if not (0.01 <= wv <= 50.0):
                    raise HTTPException(status_code=400, detail=f"Width for {k} must be between 0.01 and 50 m.")

    updated = update_settings(payload)
    return JSONResponse(
        status_code=200,
        content={"settings": updated, "models": get_available_models_info()},
    )


@app.post("/api/settings/reset")
async def reset_settings_api() -> dict[str, object]:
    defaults = reset_settings()
    return {"settings": defaults, "models": get_available_models_info()}


# ---------- Health & Samples ----------


@app.get("/api/health")
async def health_check() -> dict[str, object]:
    s = get_settings()
    return {
        "status": "ok",
        "prototype": True,
        "version": "1.0.0",
        "model": s["model_name"],
        "face_detector": "OpenCV FaceDetectorYN (YuNet, detection only)",
        "tracker": "ByteTrack + IoU face tracker",
        "min_confidence": s["confidence_threshold"],
        "enabled_classes": s["enabled_classes"],
        "distance_unit": s["distance_unit"],
        "primary_color": s["primary_color"],
        "phone_camera_confidence": PHONE_CAMERA_CONFIDENCE,
        "phone_upload_confidence": PHONE_UPLOAD_CONFIDENCE,
        "min_continuous_frames_upload": MIN_CONTINUOUS_FRAMES,
        "min_continuous_frames_camera": CAMERA_MIN_CONTINUOUS_FRAMES,
        "smoothing_window": SMOOTHING_WINDOW,
        "classes": ["face", *[c["name"] for c in TARGET_CLASSES.values()]],
        "image_samples": len(list_available_samples("image")),
        "video_samples": len(list_available_samples("video")),
    }


@app.get("/api/samples")
async def get_samples(media_type: str | None = None) -> dict[str, object]:
    return {"samples": list_available_samples(media_type)}


# ---------- Image Analysis Endpoints ----------


@app.post("/api/analyze/image")
async def analyze_image_endpoint(
    file: UploadFile = File(...),
    focal_length_px: float | None = Form(None),
) -> JSONResponse:
    if focal_length_px is None:
        focal_length_px = float(get_settings()["focal_length_px"])
    filename = _sanitize_filename(file.filename or "image.jpg")
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported image format '{ext or 'unknown'}'. Upload JPG, JPEG, PNG, or WEBP.",
        )
    if focal_length_px < MIN_FOCAL_LENGTH_PX or focal_length_px > MAX_FOCAL_LENGTH_PX:
        raise HTTPException(
            status_code=400,
            detail=f"Focal length must be between {int(MIN_FOCAL_LENGTH_PX)} and {int(MAX_FOCAL_LENGTH_PX)} px.",
        )

    raw = await file.read()
    await file.close()
    if len(raw) == 0:
        raise HTTPException(status_code=400, detail="Uploaded image is empty.")
    if len(raw) > MAX_IMAGE_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"Image exceeds {MAX_IMAGE_UPLOAD_MB} MB limit.")

    try:
        result = analyze_image_bytes(raw, filename=filename, focal_length_px=float(focal_length_px))
        save_image_run(result, focal_length_px=float(focal_length_px))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Image analysis failed: {exc}") from exc
    return JSONResponse(status_code=200, content=result)


@app.post("/api/samples/{sample_id}/analyze-image")
async def analyze_sample_image_endpoint(
    sample_id: str,
    focal_length_px: float | None = Form(None),
) -> JSONResponse:
    if focal_length_px is None:
        focal_length_px = float(get_settings()["focal_length_px"])
    item, path = get_sample_path(sample_id)
    if item is None or item["media_type"] != "image" or path is None:
        raise HTTPException(status_code=404, detail="Sample image not found.")
    if focal_length_px < MIN_FOCAL_LENGTH_PX or focal_length_px > MAX_FOCAL_LENGTH_PX:
        raise HTTPException(status_code=400, detail="Invalid focal length.")
    try:
        result = analyze_sample_image(path, focal_length_px=float(focal_length_px))
        save_image_run(result, focal_length_px=float(focal_length_px))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Sample image analysis failed: {exc}") from exc
    return JSONResponse(status_code=200, content=result)


@app.get("/api/images/{job_id}/original")
async def get_original_image(job_id: str) -> FileResponse:
    if not SAFE_JOB_RE.match(job_id):
        raise HTTPException(status_code=400, detail="Invalid image job ID.")
    orig_path, _ = find_image_paths(job_id)
    if orig_path is None or not orig_path.exists():
        raise HTTPException(status_code=404, detail="Original image not found.")
    return FileResponse(path=str(orig_path))


@app.get("/api/images/{job_id}/annotated")
async def get_annotated_image(job_id: str, download: int = 0) -> FileResponse:
    if not SAFE_JOB_RE.match(job_id):
        raise HTTPException(status_code=400, detail="Invalid image job ID.")
    _, ann_path = find_image_paths(job_id)
    if ann_path is None or not ann_path.exists():
        raise HTTPException(status_code=404, detail="Processed image not found.")
    out_name = f"aerosense_{job_id}_annotated.png"
    headers = {"Content-Disposition": f'attachment; filename="{out_name}"'} if download else {}
    return FileResponse(
        path=str(ann_path),
        media_type="image/png",
        filename=out_name if download else None,
        headers=headers,
    )


# ---------- Video Analysis Endpoints ----------


@app.post("/api/process")
async def process_video(
    file: UploadFile = File(...),
    focal_length_px: float | None = Form(None),
) -> JSONResponse:
    if focal_length_px is None:
        focal_length_px = float(get_settings()["focal_length_px"])
    filename = _sanitize_filename(file.filename or "upload.mp4")
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported video format '{ext or 'unknown'}'. Upload MP4, AVI, MOV, or MKV.",
        )

    if focal_length_px < MIN_FOCAL_LENGTH_PX or focal_length_px > MAX_FOCAL_LENGTH_PX:
        raise HTTPException(
            status_code=400,
            detail=f"Focal length must be between {int(MIN_FOCAL_LENGTH_PX)} and {int(MAX_FOCAL_LENGTH_PX)} pixels.",
        )

    job = job_manager.create_job(
        filename=filename,
        focal_length_px=float(focal_length_px),
        input_path=UPLOADS_DIR / f"pending{ext}",
        output_video_path=OUTPUTS_DIR / "pending_annotated.mp4",
        output_csv_path=OUTPUTS_DIR / "pending_results.csv",
    )

    input_path = UPLOADS_DIR / f"{job.job_id}{ext}"
    output_video_path = OUTPUTS_DIR / f"{job.job_id}_annotated.mp4"
    output_csv_path = OUTPUTS_DIR / f"{job.job_id}_results.csv"
    job_manager.update(
        job.job_id,
        input_path=input_path,
        output_video_path=output_video_path,
        output_csv_path=output_csv_path,
    )

    total_written = 0
    try:
        with input_path.open("wb") as out_file:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_written += len(chunk)
                if total_written > MAX_UPLOAD_BYTES:
                    out_file.close()
                    input_path.unlink(missing_ok=True)
                    raise HTTPException(
                        status_code=413,
                        detail=f"File exceeds the {MAX_UPLOAD_MB} MB upload limit.",
                    )
                out_file.write(chunk)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        input_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"Failed to save upload: {exc}") from exc
    finally:
        await file.close()

    if total_written == 0:
        input_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    job_manager.start_worker(job.job_id, process_video_job)
    return JSONResponse(status_code=202, content=job.to_dict(include_result=False))


@app.post("/api/samples/{sample_id}/process-video")
async def process_sample_video(
    sample_id: str,
    focal_length_px: float | None = Form(None),
) -> JSONResponse:
    if focal_length_px is None:
        focal_length_px = float(get_settings()["focal_length_px"])
    item, path = get_sample_path(sample_id)
    if item is None or item["media_type"] != "video" or path is None:
        raise HTTPException(status_code=404, detail="Sample video not found.")
    if focal_length_px < MIN_FOCAL_LENGTH_PX or focal_length_px > MAX_FOCAL_LENGTH_PX:
        raise HTTPException(status_code=400, detail="Invalid focal length.")

    ext = path.suffix.lower()
    job = job_manager.create_job(
        filename=item["filename"],
        focal_length_px=float(focal_length_px),
        input_path=UPLOADS_DIR / f"pending{ext}",
        output_video_path=OUTPUTS_DIR / "pending_annotated.mp4",
        output_csv_path=OUTPUTS_DIR / "pending_results.csv",
        source_label="demonstration_sample",
    )
    input_path = UPLOADS_DIR / f"{job.job_id}{ext}"
    shutil.copy2(path, input_path)
    job_manager.update(
        job.job_id,
        input_path=input_path,
        output_video_path=OUTPUTS_DIR / f"{job.job_id}_annotated.mp4",
        output_csv_path=OUTPUTS_DIR / f"{job.job_id}_results.csv",
    )
    job_manager.start_worker(job.job_id, process_video_job)
    return JSONResponse(status_code=202, content=job.to_dict(include_result=False))


@app.get("/api/jobs/{job_id}")
async def get_job_status(job_id: str) -> dict[str, object]:
    job = job_manager.get_job(job_id)
    if job is not None:
        return job.to_dict(include_result=(job.status == "completed"))
    # Disk/SQLite fallback so video results survive server restarts
    saved = get_saved_run(job_id)
    if saved is not None and saved["run_type"] == "video":
        return {
            "job_id": job_id,
            "filename": saved["filename"],
            "status": "completed",
            "stage": "Complete",
            "progress": 100.0,
            "elapsed_s": saved["result"].get("metadata", {}).get("processing_time_s", 0),
            "result": saved["result"],
        }
    raise HTTPException(status_code=404, detail="Job not found.")


@app.get("/api/jobs/{job_id}/input")
async def stream_input_video(job_id: str) -> FileResponse:
    if not SAFE_JOB_RE.match(job_id):
        raise HTTPException(status_code=400, detail="Invalid job ID.")
    job = job_manager.get_job(job_id)
    if job is not None and job.input_path is not None and job.input_path.exists():
        path = job.input_path
    else:
        matches = [p for p in UPLOADS_DIR.glob(f"{job_id}.*") if p.suffix.lower() in ALLOWED_EXTENSIONS]
        if not matches:
            raise HTTPException(status_code=404, detail="Original video not found.")
        path = matches[0]
    ext = path.suffix.lower()
    media = "video/mp4" if ext == ".mp4" else "application/octet-stream"
    return FileResponse(path=str(path), media_type=media)


@app.get("/api/jobs/{job_id}/video")
async def download_video(job_id: str, download: int = 0) -> FileResponse:
    if not SAFE_JOB_RE.match(job_id):
        raise HTTPException(status_code=400, detail="Invalid job ID.")
    job = job_manager.get_job(job_id)
    if job is not None and job.output_video_path is not None and job.output_video_path.exists():
        path = job.output_video_path
        stem = Path(job.filename).stem
    else:
        disk_path = OUTPUTS_DIR / f"{job_id}_annotated.mp4"
        if not disk_path.exists():
            raise HTTPException(status_code=404, detail="Annotated video not found.")
        saved = get_saved_run(job_id)
        stem = Path(saved["filename"]).stem if saved else job_id
        path = disk_path
    out_name = f"aerosense_{stem}_annotated.mp4"
    headers = {"Content-Disposition": f'attachment; filename="{out_name}"'} if download else {}
    return FileResponse(
        path=str(path),
        media_type="video/mp4",
        filename=out_name if download else None,
        headers=headers,
    )


@app.get("/api/jobs/{job_id}/csv")
async def download_csv(job_id: str) -> FileResponse:
    if not SAFE_JOB_RE.match(job_id):
        raise HTTPException(status_code=400, detail="Invalid job ID.")
    job = job_manager.get_job(job_id)
    if job is not None and job.output_csv_path is not None and job.output_csv_path.exists():
        path = job.output_csv_path
        stem = Path(job.filename).stem
    else:
        disk_path = OUTPUTS_DIR / f"{job_id}_results.csv"
        if not disk_path.exists():
            raise HTTPException(status_code=404, detail="CSV results not found.")
        saved = get_saved_run(job_id)
        stem = Path(saved["filename"]).stem if saved else job_id
        path = disk_path
    out_name = f"aerosense_{stem}_detections.csv"
    return FileResponse(
        path=str(path),
        media_type="text/csv",
        filename=out_name,
    )


# ---------- Live Camera & Stream Endpoints (in-memory only; zero frame saving) ----------


@app.post("/api/camera/frame")
async def process_camera_frame(
    frame: UploadFile = File(...),
    session_id: str = Form(...),
    focal_length_px: float | None = Form(None),
    alert_limit_m: float = Form(DEFAULT_CAMERA_ALERT_LIMIT_M),
) -> JSONResponse:
    if focal_length_px is None:
        focal_length_px = float(get_settings()["focal_length_px"])
    if not SAFE_SESSION_RE.match(session_id or ""):
        raise HTTPException(status_code=400, detail="Invalid camera session ID.")
    if focal_length_px < MIN_FOCAL_LENGTH_PX or focal_length_px > MAX_FOCAL_LENGTH_PX:
        raise HTTPException(
            status_code=400,
            detail=f"Focal length must be between {int(MIN_FOCAL_LENGTH_PX)} and {int(MAX_FOCAL_LENGTH_PX)} pixels.",
        )
    if alert_limit_m < MIN_CAMERA_ALERT_LIMIT_M or alert_limit_m > MAX_CAMERA_ALERT_LIMIT_M:
        raise HTTPException(
            status_code=400,
            detail=f"Alert limit must be between {MIN_CAMERA_ALERT_LIMIT_M} and {MAX_CAMERA_ALERT_LIMIT_M} meters.",
        )

    image_bytes = await frame.read()
    await frame.close()
    if len(image_bytes) > 8 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Camera frame payload is too large.")

    try:
        result = analyze_camera_frame(
            session_id=session_id,
            image_bytes=image_bytes,
            focal_length_px=float(focal_length_px),
            alert_limit_m=float(alert_limit_m),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Camera frame analysis failed: {exc}") from exc
    return JSONResponse(status_code=200, content=result)


@app.post("/api/camera/aerial-frame")
async def process_aerial_frame(
    frame: UploadFile = File(...),
    session_id: str = Form(...),
    focal_length_px: float | None = Form(None),
    alert_limit_m: float = Form(5.0),
) -> JSONResponse:
    if focal_length_px is None:
        focal_length_px = float(get_settings()["focal_length_px"])
    if not SAFE_SESSION_RE.match(session_id or ""):
        raise HTTPException(status_code=400, detail="Invalid session ID.")
    if focal_length_px < MIN_FOCAL_LENGTH_PX or focal_length_px > MAX_FOCAL_LENGTH_PX:
        raise HTTPException(status_code=400, detail="Invalid focal length.")
    if alert_limit_m < MIN_CAMERA_ALERT_LIMIT_M or alert_limit_m > 50.0:
        raise HTTPException(status_code=400, detail="Alert limit must be between 0.1 and 50 m.")
    image_bytes = await frame.read()
    await frame.close()
    if len(image_bytes) > 8 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Frame payload is too large.")
    try:
        result = await asyncio.to_thread(
            analyze_aerial_frame,
            session_id=session_id,
            image_bytes=image_bytes,
            focal_length_px=float(focal_length_px),
            alert_limit_m=float(alert_limit_m),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Aerial frame analysis failed: {exc}") from exc
    return JSONResponse(status_code=200, content=result)


@app.post("/api/camera/stream/frame")
async def process_stream_frame(
    stream_url: str = Form(...),
    session_id: str = Form(...),
    focal_length_px: float | None = Form(None),
    alert_limit_m: float = Form(DEFAULT_CAMERA_ALERT_LIMIT_M),
) -> JSONResponse:
    if focal_length_px is None:
        focal_length_px = float(get_settings()["focal_length_px"])
    if not SAFE_SESSION_RE.match(session_id or ""):
        raise HTTPException(status_code=400, detail="Invalid stream session ID.")
    if focal_length_px < MIN_FOCAL_LENGTH_PX or focal_length_px > MAX_FOCAL_LENGTH_PX:
        raise HTTPException(status_code=400, detail="Invalid focal length.")
    if alert_limit_m < MIN_CAMERA_ALERT_LIMIT_M or alert_limit_m > 50.0:
        raise HTTPException(status_code=400, detail="Alert limit must be between 0.1 and 50 m.")

    try:
        result = await asyncio.to_thread(
            analyze_stream_url_frame,
            stream_url=stream_url,
            session_id=session_id,
            focal_length_px=float(focal_length_px),
            alert_limit_m=float(alert_limit_m),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Stream error: {exc}") from exc
    return JSONResponse(status_code=200, content=result)


@app.post("/api/camera/calibrate")
async def calibrate_camera(frame: UploadFile = File(...)) -> JSONResponse:
    image_bytes = await frame.read()
    await frame.close()
    if len(image_bytes) > 8 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Calibration frame payload is too large.")

    try:
        result = calibrate_from_frame(image_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Calibration failed: {exc}") from exc
    return JSONResponse(status_code=200, content=result)


@app.delete("/api/camera/session/{session_id}")
async def stop_camera_session(session_id: str) -> dict[str, object]:
    if not SAFE_SESSION_RE.match(session_id or ""):
        raise HTTPException(status_code=400, detail="Invalid camera session ID.")
    removed = camera_sessions.remove(session_id)
    return {"status": "stopped", "session_cleared": removed}

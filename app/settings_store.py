"""SQLite-persisted application settings driving live backend & frontend behaviour."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from copy import deepcopy
from typing import Any

from app.config import (
    BASE_DIR,
    DATA_DIR,
    DEFAULT_CONFIDENCE,
    DEFAULT_FOCAL_LENGTH_PX,
    FACE_META,
    TARGET_CLASSES,
    ZONE_MEDIUM_MAX_M,
    ZONE_VERY_CLOSE_MAX_M,
)

DB_PATH = DATA_DIR / "aerosense.db"
_LOCK = threading.Lock()
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

AVAILABLE_MODELS: list[str] = ["yolo11s.pt", "yolo11n.pt"]
ALL_CLASS_KEYS: list[str] = ["face", "person", "bicycle", "car", "motorcycle", "bus", "truck", "cell phone"]

DEFAULT_WIDTHS: dict[str, float] = {
    "face": float(FACE_META["real_width_m"]),
    **{str(meta["name"]): float(meta["real_width_m"]) for meta in TARGET_CLASSES.values()},
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "dark",
    "primary_color": "#8b5cf6",
    "confidence_threshold": DEFAULT_CONFIDENCE,
    "model_name": "yolo11s.pt",
    "enabled_classes": list(ALL_CLASS_KEYS),
    "focal_length_px": float(DEFAULT_FOCAL_LENGTH_PX),
    "object_widths_m": deepcopy(DEFAULT_WIDTHS),
    "distance_unit": "m",  # "m" | "ft"
    "zone_very_close_m": float(ZONE_VERY_CLOSE_MAX_M),
    "zone_medium_m": float(ZONE_MEDIUM_MAX_M),
    "beep_enabled": True,
    "beep_volume": 60,  # 0..100
    "preferred_camera_id": "",
}


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _init_table() -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.commit()
        finally:
            conn.close()


def _normalize(raw: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(DEFAULT_SETTINGS)

    if raw.get("theme") in ("dark", "light"):
        out["theme"] = raw["theme"]

    pc = str(raw.get("primary_color", "")).strip()
    if _HEX_RE.match(pc):
        out["primary_color"] = pc.lower()

    if "confidence_threshold" in raw:
        try:
            c = float(raw["confidence_threshold"])
            out["confidence_threshold"] = round(max(0.10, min(0.95, c)), 2)
        except (TypeError, ValueError):
            pass

    if raw.get("model_name") in AVAILABLE_MODELS:
        out["model_name"] = str(raw["model_name"])

    if isinstance(raw.get("enabled_classes"), list):
        valid = [str(k) for k in raw["enabled_classes"] if str(k) in ALL_CLASS_KEYS]
        if valid:
            out["enabled_classes"] = valid

    if "focal_length_px" in raw:
        try:
            f = float(raw["focal_length_px"])
            out["focal_length_px"] = round(max(50.0, min(10000.0, f)), 1)
        except (TypeError, ValueError):
            pass

    if isinstance(raw.get("object_widths_m"), dict):
        widths = deepcopy(DEFAULT_WIDTHS)
        for key in ALL_CLASS_KEYS:
            if key in raw["object_widths_m"]:
                try:
                    w = float(raw["object_widths_m"][key])
                    if 0.01 <= w <= 50.0:
                        widths[key] = round(w, 4)
                except (TypeError, ValueError):
                    pass
        out["object_widths_m"] = widths

    if raw.get("distance_unit") in ("m", "ft"):
        out["distance_unit"] = raw["distance_unit"]

    vc = out["zone_very_close_m"]
    md = out["zone_medium_m"]
    if "zone_very_close_m" in raw:
        try:
            vc = max(0.5, min(50.0, float(raw["zone_very_close_m"])))
        except (TypeError, ValueError):
            pass
    if "zone_medium_m" in raw:
        try:
            md = max(1.0, min(150.0, float(raw["zone_medium_m"])))
        except (TypeError, ValueError):
            pass
    if md <= vc:
        md = round(vc + 1.0, 2)
    out["zone_very_close_m"] = round(vc, 2)
    out["zone_medium_m"] = round(md, 2)

    if "beep_enabled" in raw:
        out["beep_enabled"] = bool(raw["beep_enabled"])

    if "beep_volume" in raw:
        try:
            out["beep_volume"] = max(0, min(100, int(raw["beep_volume"])))
        except (TypeError, ValueError):
            pass

    if "preferred_camera_id" in raw:
        out["preferred_camera_id"] = str(raw["preferred_camera_id"])[:200]

    return out


def get_settings() -> dict[str, Any]:
    _init_table()
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT payload_json FROM app_settings WHERE id = 1").fetchone()
        finally:
            conn.close()
    if row is None:
        return deepcopy(DEFAULT_SETTINGS)
    try:
        parsed = json.loads(row["payload_json"])
        if isinstance(parsed, dict):
            return _normalize(parsed)
    except json.JSONDecodeError:
        pass
    return deepcopy(DEFAULT_SETTINGS)


def update_settings(patch: dict[str, Any]) -> dict[str, Any]:
    merged = get_settings()
    for k, v in patch.items():
        if k == "object_widths_m" and isinstance(v, dict):
            cur_w = dict(merged.get("object_widths_m", DEFAULT_WIDTHS))
            cur_w.update(v)
            merged["object_widths_m"] = cur_w
        else:
            merged[k] = v
    normalized = _normalize(merged)
    _init_table()
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO app_settings (id, payload_json) VALUES (1, ?)",
                (json.dumps(normalized),),
            )
            conn.commit()
        finally:
            conn.close()
    return normalized


def reset_settings() -> dict[str, Any]:
    _init_table()
    defaults = deepcopy(DEFAULT_SETTINGS)
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO app_settings (id, payload_json) VALUES (1, ?)",
                (json.dumps(defaults),),
            )
            conn.commit()
        finally:
            conn.close()
    return defaults


def get_available_models_info() -> list[dict[str, Any]]:
    info: list[dict[str, Any]] = []
    for name in AVAILABLE_MODELS:
        p = BASE_DIR / name
        exists = p.exists()
        info.append({
            "name": name,
            "exists": exists,
            "size_mb": round(p.stat().st_size / (1024 * 1024), 2) if exists else 0.0,
        })
    return info


_init_table()

"""Automated tests for AeroSense routes, math, SQLite persistence, and CSV/PDF export."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import calibrate_focal_length_px, classify_zone, estimate_distance_m
from app.db import clear_history, get_history_summary, save_image_run
from app.main import app


def test_all_planned_routes_return_200() -> None:
    client = TestClient(app)
    routes = [
        "/",
        "/dashboard",
        "/analysis",
        "/analysis?tab=image",
        "/analysis?tab=video",
        "/live",
        "/detection",
        "/distance",
        "/tracking",
        "/alerts",
        "/reports",
        "/calibration",
        "/settings",
        "/gallery",
        "/technology",
        "/demo",
        "/api/health",
        "/api/dashboard",
        "/api/alerts/today",
    ]
    for route in routes:
        r = client.get(route)
        assert r.status_code == 200, f"{route} returned {r.status_code}"


def test_distance_and_calibration_math() -> None:
    assert abs(estimate_distance_m(800.0, 0.5, 100.0) - 4.0) < 1e-6
    assert abs(calibrate_focal_length_px(240.0) - 800.0) < 1e-6
    assert classify_zone(3.5)["key"] == "very_close"
    assert classify_zone(10.0)["key"] == "medium"
    assert classify_zone(20.0)["key"] == "far"


def test_sqlite_persistence_and_exports() -> None:
    client = TestClient(app)
    clear_history()
    empty = get_history_summary()
    assert empty["total_runs"] == 0

    fake_run = {
        "job_id": "testrun00001",
        "filename": "unit_test.jpg",
        "source_label": "upload",
        "summary": {
            "total_objects": 1,
            "nearest_distance_m": 3.8,
            "alerts_count": 1,
            "very_close_count": 1,
            "medium_count": 0,
            "far_count": 0,
            "unreliable_count": 0,
        },
        "class_counts": {"Person": 1},
        "metadata": {"processing_ms": 250.0},
        "detections": [
            {
                "id": "#1",
                "class": "person",
                "label": "Person",
                "confidence": 0.9,
                "distance_m": 3.8,
                "zone": "very_close",
                "zone_label": "Very Close",
                "is_alert": True,
            }
        ],
        "urls": {"original_url": "", "annotated_url": ""},
    }
    save_image_run(fake_run, focal_length_px=800.0)

    loaded = get_history_summary()
    assert loaded["total_runs"] == 1
    assert loaded["total_alerts"] == 1
    assert loaded["today_alerts_count"] == 1

    csv_r = client.get("/api/reports/export.csv")
    assert csv_r.status_code == 200 and "unit_test.jpg" in csv_r.text

    pdf_r = client.get("/api/reports/export.pdf")
    assert pdf_r.status_code == 200 and pdf_r.content.startswith(b"%PDF")

    alerts_r = client.get("/api/alerts/today")
    assert alerts_r.status_code == 200 and alerts_r.json()["today_alerts_count"] == 1

    # Leave DB clean (zero fake numbers!)
    clear_history()


def test_input_validation() -> None:
    client = TestClient(app)
    r_img = client.post("/api/analyze/image", files={"file": ("x.txt", b"abc", "text/plain")})
    assert r_img.status_code == 400
    r_vid = client.post("/api/process", files={"file": ("x.txt", b"abc", "text/plain")})
    assert r_vid.status_code == 400
    r_stream = client.post(
        "/api/camera/stream/frame",
        data={"stream_url": "invalid://url", "session_id": "abc123", "focal_length_px": "800", "alert_limit_m": "0.5"},
    )
    assert r_stream.status_code == 400


def test_settings_api_and_behavior() -> None:
    client = TestClient(app)

    # Reset first to guarantee clean baseline
    r_reset = client.post("/api/settings/reset")
    assert r_reset.status_code == 200
    defaults = r_reset.json()["settings"]
    assert defaults["theme"] == "dark"
    assert defaults["distance_unit"] == "m"
    assert "car" in defaults["enabled_classes"]

    # Reject invalid inputs with 400
    assert client.put("/api/settings", json={"primary_color": "not-a-hex"}).status_code == 400
    assert client.put("/api/settings", json={"enabled_classes": []}).status_code == 400
    assert client.put("/api/settings", json={"zone_very_close_m": 10, "zone_medium_m": 8}).status_code == 400
    assert client.put("/api/settings", json={"model_name": "nonexistent.pt"}).status_code == 400
    assert client.put("/api/settings", json={"focal_length_px": 10}).status_code == 400
    assert client.put("/api/settings", json={"zone_very_close_m": "bad"}).status_code == 400

    # Save valid custom settings
    patch = {
        "theme": "light",
        "primary_color": "#1D95AD",
        "confidence_threshold": 0.45,
        "focal_length_px": 950,
        "distance_unit": "ft",
        "zone_very_close_m": 3.0,
        "zone_medium_m": 10.0,
        "enabled_classes": ["car", "person"],
        "object_widths_m": {"car": 3.6},
        "beep_enabled": False,
        "beep_volume": 25,
        "preferred_camera_id": "cam_test_1",
    }
    r_put = client.put("/api/settings", json=patch)
    assert r_put.status_code == 200, r_put.text
    saved = r_put.json()["settings"]
    assert saved["theme"] == "light"
    assert saved["primary_color"] == "#1d95ad"
    assert saved["confidence_threshold"] == 0.45
    assert saved["focal_length_px"] == 950.0
    assert saved["distance_unit"] == "ft"
    assert saved["zone_very_close_m"] == 3.0
    assert saved["zone_medium_m"] == 10.0
    assert saved["enabled_classes"] == ["car", "person"]
    assert saved["object_widths_m"]["car"] == 3.6
    assert saved["beep_enabled"] is False
    assert saved["beep_volume"] == 25
    assert saved["preferred_camera_id"] == "cam_test_1"

    # Verify rendered HTML reflects dynamic settings (color + zones + focal length)
    html_analysis = client.get("/analysis").text
    assert "0–3 m" in html_analysis
    assert "3–10 m" in html_analysis
    assert "#1d95ad" in html_analysis
    assert 'value="950"' in html_analysis

    # Verify real inference respects enabled_classes (only car & person allowed)
    samples = client.get("/api/samples?media_type=image").json().get("samples", [])
    if samples:
        sid = samples[0]["id"]
        r_inf = client.post(f"/api/samples/{sid}/analyze-image", data={"focal_length_px": "950"})
        assert r_inf.status_code == 200, r_inf.text
        inf_data = r_inf.json()
        assert inf_data["metadata"]["confidence_threshold"] == 0.45
        for det in inf_data["detections"]:
            assert det["class"] in ("car", "person"), f"Disabled class leaked: {det['class']}"
        clear_history()

    # Restore clean defaults
    r_restore = client.post("/api/settings/reset")
    assert r_restore.status_code == 200
    assert r_restore.json()["settings"]["primary_color"] == "#8b5cf6"
    assert r_restore.json()["settings"]["theme"] == "dark"


def test_analytics_upload_only_filter() -> None:
    client = TestClient(app)
    clear_history()

    # Save one demonstration sample run + one uploaded run (valid 12-hex job IDs)
    sample_run = {
        "job_id": "aaaaaaaa0001",
        "filename": "sample_demo.jpg",
        "source_label": "demonstration_sample",
        "summary": {"total_objects": 2, "nearest_distance_m": 4.2, "alerts_count": 1, "very_close_count": 1, "medium_count": 1, "far_count": 0, "unreliable_count": 0},
        "class_counts": {"Car": 2},
        "metadata": {"width": 640, "height": 360, "processing_ms": 100.0},
        "detections": [{"id": "#1", "class": "car", "label": "Car", "confidence": 0.9, "box": [100, 100, 220, 200], "distance_m": 4.2, "zone": "very_close", "zone_label": "Very Close", "is_alert": True}],
        "urls": {"original_url": "", "annotated_url": ""},
    }
    upload_run = {
        "job_id": "bbbbbbbb0001",
        "filename": "my_drone_upload.jpg",
        "source_label": "uploaded",
        "summary": {"total_objects": 1, "nearest_distance_m": 6.5, "alerts_count": 0, "very_close_count": 0, "medium_count": 1, "far_count": 0, "unreliable_count": 0},
        "class_counts": {"Car": 1},
        "metadata": {"width": 800, "height": 600, "processing_ms": 120.0},
        "detections": [{"id": "#1", "class": "car", "label": "Car", "confidence": 0.92, "box": [300, 240, 420, 360], "distance_m": 6.5, "zone": "medium", "zone_label": "Medium", "is_alert": False}],
        "urls": {"original_url": "", "annotated_url": ""},
    }
    save_image_run(sample_run, focal_length_px=800.0)
    save_image_run(upload_run, focal_length_px=800.0)

    # /reports and /analytics must show ONLY my_drone_upload.jpg, NEVER sample_demo.jpg
    for url in ("/reports", "/analytics"):
        r = client.get(url)
        assert r.status_code == 200
        assert "my_drone_upload.jpg" in r.text
        assert "sample_demo.jpg" not in r.text

    # Telemetry API rejects sample run (404) and returns real radar/heatmap for uploaded run
    assert client.get("/api/analytics/run/aaaaaaaa0001").status_code == 404
    r_tel = client.get("/api/analytics/run/bbbbbbbb0001")
    assert r_tel.status_code == 200
    tel = r_tel.json()
    assert tel["counts_group"]["vehicles"] == 1
    assert len(tel["heatmap_points"]) == 1
    assert len(tel["radar_frames"]) == 1
    assert tel["radar_frames"][0]["items"][0]["distance_m"] == 6.5
    assert tel["zone_counts"]["medium"] == 1

    clear_history()


if __name__ == "__main__":
    test_all_planned_routes_return_200()
    test_distance_and_calibration_math()
    test_sqlite_persistence_and_exports()
    test_input_validation()
    test_settings_api_and_behavior()
    test_analytics_upload_only_filter()
    print("ALL TESTS PASSED.")

"""Shared configuration constants and geometric helpers for AeroSense."""

from pathlib import Path
from typing import TypedDict

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"
ASSETS_DIR = STATIC_DIR / "assets"
SAMPLES_DIR = STATIC_DIR / "samples"
MODELS_DIR = BASE_DIR / "models"
DATA_DIR = BASE_DIR / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
OUTPUTS_DIR = DATA_DIR / "outputs"

for _d in (MODELS_DIR, DATA_DIR, UPLOADS_DIR, OUTPUTS_DIR, ASSETS_DIR, SAMPLES_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# Detection & tracking models
MODEL_NAME = "yolo11s.pt"
MODEL_PATH = BASE_DIR / MODEL_NAME
TRACKER_CONFIG = "bytetrack.yaml"

FACE_MODEL_NAME = "face_detection_yunet_2023mar.onnx"
FACE_MODEL_PATH = MODELS_DIR / FACE_MODEL_NAME
FACE_MODEL_URL = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/"
    "face_detection_yunet/face_detection_yunet_2023mar.onnx"
)

# Accuracy & false-positive reduction thresholds
DEFAULT_CONFIDENCE = 0.60
IMAGE_DEFAULT_CONFIDENCE = 0.45
PHONE_CAMERA_CONFIDENCE = 0.28
PHONE_UPLOAD_CONFIDENCE = 0.32
CAMERA_DEFAULT_CONFIDENCE = 0.55
YOLO_BASE_CONFIDENCE = 0.25

MIN_CONTINUOUS_FRAMES = 5
CAMERA_MIN_CONTINUOUS_FRAMES = 2
CAMERA_MAX_MISS_GAP = 1
SMOOTHING_WINDOW = 10
EDGE_MARGIN_PX = 8
FULL_BODY_MIN_ASPECT_RATIO = 1.85


def get_min_confidence(cls_name: str, camera_mode: bool = False, image_mode: bool = False) -> float:
    """Return class-specific confidence threshold."""
    if cls_name == "cell phone":
        return PHONE_CAMERA_CONFIDENCE if camera_mode else PHONE_UPLOAD_CONFIDENCE
    if image_mode:
        return IMAGE_DEFAULT_CONFIDENCE
    return CAMERA_DEFAULT_CONFIDENCE if camera_mode else DEFAULT_CONFIDENCE


# Distance & calibration defaults
DEFAULT_FOCAL_LENGTH_PX = 800.0
MIN_FOCAL_LENGTH_PX = 50.0
MAX_FOCAL_LENGTH_PX = 10000.0

CALIBRATION_DISTANCE_M = 0.5
CALIBRATION_FACE_WIDTH_M = 0.15

DEFAULT_CAMERA_ALERT_LIMIT_M = 0.5
MIN_CAMERA_ALERT_LIMIT_M = 0.1
MAX_CAMERA_ALERT_LIMIT_M = 5.0

ALLOWED_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv"}
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_UPLOAD_MB = 250
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
MAX_IMAGE_UPLOAD_MB = 25
MAX_IMAGE_UPLOAD_BYTES = MAX_IMAGE_UPLOAD_MB * 1024 * 1024

# Assumed real-world widths (meters)
FACE_META: dict[str, object] = {
    "name": "face",
    "label": "Face",
    "real_width_m": 0.15,
}

# Target COCO classes: person, bicycle, car, motorcycle, bus, truck, cell phone
TARGET_CLASSES: dict[int, dict[str, object]] = {
    0: {"name": "person", "label": "Person", "real_width_m": 0.5},
    1: {"name": "bicycle", "label": "Bicycle", "real_width_m": 0.6},
    2: {"name": "car", "label": "Car", "real_width_m": 1.8},
    3: {"name": "motorcycle", "label": "Motorcycle", "real_width_m": 0.8},
    5: {"name": "bus", "label": "Bus", "real_width_m": 2.5},
    7: {"name": "truck", "label": "Truck", "real_width_m": 2.5},
    67: {"name": "cell phone", "label": "Phone", "real_width_m": 0.075},
}

TARGET_CLASS_IDS: list[int] = list(TARGET_CLASSES.keys())
IMAGE_CLASS_IDS: list[int] = [0, 1, 2, 3, 5, 7, 67]
CAMERA_YOLO_CLASS_IDS: list[int] = [0, 67]


class ZoneInfo(TypedDict):
    key: str
    label: str
    range_label: str
    hex: str
    bgr: tuple[int, int, int]


ZONES: dict[str, ZoneInfo] = {
    "very_close": {
        "key": "very_close",
        "label": "Very Close",
        "range_label": "0–5 m",
        "hex": "#ef4444",
        "bgr": (68, 68, 239),
    },
    "medium": {
        "key": "medium",
        "label": "Medium",
        "range_label": "5–15 m",
        "hex": "#f59e0b",
        "bgr": (11, 158, 245),
    },
    "far": {
        "key": "far",
        "label": "Far",
        "range_label": "> 15 m",
        "hex": "#10b981",
        "bgr": (129, 185, 16),
    },
    "unreliable": {
        "key": "unreliable",
        "label": "Unreliable",
        "range_label": "N/A",
        "hex": "#64748b",
        "bgr": (139, 116, 100),
    },
}

ZONE_VERY_CLOSE_MAX_M = 5.0
ZONE_MEDIUM_MAX_M = 15.0


def classify_zone(distance_m: float) -> ZoneInfo:
    """Classify an approximate distance (meters) into a proximity zone."""
    if distance_m <= ZONE_VERY_CLOSE_MAX_M:
        return ZONES["very_close"]
    if distance_m <= ZONE_MEDIUM_MAX_M:
        return ZONES["medium"]
    return ZONES["far"]


def classify_camera_zone(distance_m: float, alert_limit_m: float) -> ZoneInfo:
    """Classify camera-mode distance against an adjustable close alert threshold."""
    if distance_m <= alert_limit_m:
        return {
            **ZONES["very_close"],
            "label": "Alert",
            "range_label": f"<= {alert_limit_m:.2f} m",
        }
    if distance_m <= max(alert_limit_m * 3.0, 1.5):
        return {
            **ZONES["medium"],
            "label": "Medium",
            "range_label": f"{alert_limit_m:.2f}–{max(alert_limit_m * 3.0, 1.5):.2f} m",
        }
    return {
        **ZONES["far"],
        "label": "Far",
        "range_label": f"> {max(alert_limit_m * 3.0, 1.5):.2f} m",
    }


def estimate_distance_m(focal_length_px: float, real_width_m: float, box_width_px: float) -> float:
    """Monocular pinhole width-based distance approximation.

    distance = focal_length_px * real_width_m / box_width_px
    """
    safe_width = max(box_width_px, 1.0)
    return (focal_length_px * real_width_m) / safe_width


def calibrate_focal_length_px(face_pixel_width: float) -> float:
    """Compute focal length (px) when user holds their face at 0.5 m (0.15 m assumed width)."""
    return (face_pixel_width * CALIBRATION_DISTANCE_M) / CALIBRATION_FACE_WIDTH_M


def touches_frame_edge(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    frame_w: int,
    frame_h: int,
    margin: int = EDGE_MARGIN_PX,
) -> bool:
    """Return True if a bounding box touches or extends near the frame boundary."""
    return (
        x1 <= margin
        or y1 <= margin
        or x2 >= frame_w - margin
        or y2 >= frame_h - margin
    )


def is_full_body_person(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    frame_w: int,
    frame_h: int,
    margin: int = EDGE_MARGIN_PX,
) -> bool:
    """Heuristic full-body check for a detected person box."""
    if touches_frame_edge(x1, y1, x2, y2, frame_w, frame_h, margin=margin):
        return False
    box_w = max(x2 - x1, 1.0)
    box_h = max(y2 - y1, 1.0)
    return (box_h / box_w) >= FULL_BODY_MIN_ASPECT_RATIO


def evaluate_distance_reliability(
    cls_name: str,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    frame_w: int,
    frame_h: int,
    camera_mode: bool = False,
) -> tuple[bool, str]:
    """Check whether monocular distance estimation is reliable for a bounding box."""
    if touches_frame_edge(x1, y1, x2, y2, frame_w, frame_h):
        return False, "Distance not reliable"
    if cls_name == "person" and not is_full_body_person(x1, y1, x2, y2, frame_w, frame_h):
        if camera_mode:
            return False, "Distance not reliable (use face)"
        return False, "Distance not reliable"
    return True, ""

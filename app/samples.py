"""Sample demonstration gallery registry (locally stored aerial images & demo flyover clips)."""

from __future__ import annotations

from pathlib import Path
from typing import TypedDict

from app.config import SAMPLES_DIR


class SampleItem(TypedDict):
    id: str
    title: str
    category: str
    media_type: str  # "image" | "video"
    filename: str
    thumbnail: str
    description: str
    source_note: str


_RAW_SAMPLES: list[SampleItem] = [
    {
        "id": "aerial_road_img",
        "title": "Aerial Road with Cars",
        "category": "Traffic",
        "media_type": "image",
        "filename": "sample_aerial_road.jpg",
        "thumbnail": "/static/samples/sample_aerial_road.jpg",
        "description": "Elevated highway traffic for multi-car detection and range estimation.",
        "source_note": "Generated aerial demo image",
    },
    {
        "id": "people_outdoor_img",
        "title": "Outdoor Pedestrians",
        "category": "People",
        "media_type": "image",
        "filename": "sample_people_outdoor.jpg",
        "thumbnail": "/static/samples/sample_people_outdoor.jpg",
        "description": "Sunlit plaza walkway with full-body pedestrians for person range checks.",
        "source_note": "Generated aerial demo image",
    },
    {
        "id": "bus_truck_img",
        "title": "Buses & Cargo Trucks",
        "category": "Heavy Traffic",
        "media_type": "image",
        "filename": "sample_bus_truck.jpg",
        "thumbnail": "/static/samples/sample_bus_truck.jpg",
        "description": "City avenue with buses, trucks, and cars showing class-width scaling.",
        "source_note": "Generated aerial demo image",
    },
    {
        "id": "motorcycles_img",
        "title": "Motorcycle Traffic",
        "category": "Two-Wheelers",
        "media_type": "image",
        "filename": "sample_motorcycles.jpg",
        "thumbnail": "/static/samples/sample_motorcycles.jpg",
        "description": "Elevated road with riders on motorcycles.",
        "source_note": "Generated aerial demo image",
    },
    {
        "id": "bicycles_img",
        "title": "Bicycle Detection",
        "category": "Cycling",
        "media_type": "image",
        "filename": "sample_bicycles.jpg",
        "thumbnail": "/static/samples/sample_bicycles.jpg",
        "description": "Urban bike lane showing clearly separated cyclists.",
        "source_note": "Generated aerial demo image",
    },
    {
        "id": "mixed_scene_img",
        "title": "Mixed Vehicles & Pedestrians",
        "category": "Mixed",
        "media_type": "image",
        "filename": "sample_mixed_scene.jpg",
        "thumbnail": "/static/samples/sample_mixed_scene.jpg",
        "description": "Crosswalk intersection combining cars, bus, bicycle, and pedestrians.",
        "source_note": "Generated aerial demo image",
    },
    {
        "id": "aerial_road_vid",
        "title": "Highway Flyover Clip",
        "category": "Video · Traffic",
        "media_type": "video",
        "filename": "sample_aerial_road.mp4",
        "thumbnail": "/static/samples/sample_aerial_road.jpg",
        "description": "Simulated drone flyover motion over cars for ByteTrack testing.",
        "source_note": "Simulated motion demo video",
    },
    {
        "id": "mixed_scene_vid",
        "title": "Intersection Flyover Clip",
        "category": "Video · Mixed",
        "media_type": "video",
        "filename": "sample_mixed_scene.mp4",
        "thumbnail": "/static/samples/sample_mixed_scene.jpg",
        "description": "Simulated flyover tracking mixed vehicles and pedestrians.",
        "source_note": "Simulated motion demo video",
    },
    {
        "id": "bus_truck_vid",
        "title": "Transit Corridor Clip",
        "category": "Video · Heavy Traffic",
        "media_type": "video",
        "filename": "sample_bus_truck.mp4",
        "thumbnail": "/static/samples/sample_bus_truck.jpg",
        "description": "Simulated pass tracking buses, trucks, and proximity alerts.",
        "source_note": "Simulated motion demo video",
    },
]


def list_available_samples(media_type: str | None = None) -> list[dict[str, str]]:
    """Return sample items whose local media files exist on disk."""
    items: list[dict[str, str]] = []
    for item in _RAW_SAMPLES:
        if media_type and item["media_type"] != media_type:
            continue
        path = SAMPLES_DIR / item["filename"]
        if not path.exists():
            continue
        items.append({
            **item,
            "url": f"/static/samples/{item['filename']}",
        })
    return items


def get_sample_path(sample_id: str) -> tuple[SampleItem | None, Path | None]:
    for item in _RAW_SAMPLES:
        if item["id"] == sample_id:
            path = SAMPLES_DIR / item["filename"]
            if path.exists():
                return item, path
            return item, None
    return None, None

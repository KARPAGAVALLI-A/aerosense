---
title: AeroSense
emoji: 🚁
colorFrom: purple
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
---

# AeroSense (v1.0 Prototype)

**See It. Range It. Track It. Alert It.**

AI-powered aerial vision intelligence platform transforming ordinary drone video, images, and live camera feeds into spatial awareness through **YOLO11s** object detection, **OpenCV YuNet** face detection (detection only), **ByteTrack** persistent tracking, approximate monocular distance estimation, and real-time proximity alerts.

> **Prototype Disclaimer:** All distance values are approximate monocular estimates derived from camera focal length (default `800 px` or calibrated at `0.5 m`) and assumed object widths. Single-image depth is never exact. Camera frames are processed strictly in RAM and **never saved**. A browser webcam is not a physical drone connection. Do **not** use for flight control or safety-critical decisions.

## Platform Pages

1. **Home (`/`)** — Cinematic full-width aerial hero, tagline, capability counters, About AeroSense, *From Detection to Distance Awareness* pipeline, How It Works, Core Technologies, Key Features, Applications, Demo preview, and Project Info.
2. **AI Analysis Center (`/analysis`)** — Universal analysis workspace:
   - **A. Image Analysis**: Drag-and-drop JPG/JPEG/PNG/WEBP + 6 selectable aerial sample images, side-by-side Original vs AI-Processed comparison, Interactive Distance Visualization, detection summary, table, and processed PNG download.
   - **B. Video Analysis**: MP4/AVI/MOV/MKV upload + Play/Pause preview + 3 simulated flyover clips, frame-by-frame OpenCV + YOLO11s + ByteTrack, H.264 output, side-by-side Original vs Processed playback with Sync Play/Pause, Video Analytics Panel (tracked objects, class counts, zone counts, alerts, measured Processing FPS), Interactive Distance Visualization, Web Audio beep alerts, clickable results table, and MP4/CSV downloads.
3. **Explore AI Demonstrations (`/gallery`)** — Preloaded gallery of 6 aerial demo images and 3 simulated flyover videos (`static/samples/`). Every card loads the actual media file into real YOLO11s inference via **Analyse Now**.
4. **Live Monitoring (`/live`)** — Browser webcam (`getUserMedia`) with camera source selector, Start / Stop / Pause / Resume, configurable **Drone Stream URL** (RTSP/RTMP/HTTP MJPEG via backend OpenCV `VideoCapture` with honest failure handling), adjustable alert limit (default `0.50 m`), **0.5 m face calibration**, live processing FPS, Web Audio beep, and Interactive Distance Visualization.
5. **Technology (`/technology`)** — Pipeline diagram, pinhole & calibration formulas, interactive equation calculator, reference width/zone tables, limitations, and roadmap.
6. **Presentation Demo Mode** — Toggleable **`Demo Mode`** pill in the navbar (persisted in `localStorage`) that hides technical inputs and emphasizes results, distance visualization, and alerts for stakeholder presentations.

## Architecture

```mermaid
flowchart LR
  A["Image / Video / Camera / Stream URL"] --> B["OpenCV Frame Decoder"]
  B --> C["YOLO11s + OpenCV YuNet Face"]
  C --> D["ByteTrack / IoU Tracker"]
  D --> E["Pinhole Distance (10-frame avg)"]
  E --> F["Zone Classification & Alerts"]
  F --> G["H.264 MP4 + Annotated PNG"]
  F --> H["SQLite History (data/aerosense.db)"]
  H --> I["Chart.js Dashboard, Alerts, CSV & PDF"]
```

## Run on Windows

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000** in your browser.

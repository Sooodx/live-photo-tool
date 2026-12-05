<div align="center">

# 🎞️ Live Photo Tool

**Turn high-resolution camera & phone videos into native Apple Live Photos and Samsung / Google Motion Photos—right in your browser with real-time 60 fps 3D LUT color grading.**

100% Self-Hosted & Local · Zero Cloud Uploads · WebGL2 3D LUT Studio · One-Command Docker Launch

[简体中文](README.md) · [English](README_EN.md)

[![CI](https://github.com/Sooodx/live-photo-tool/actions/workflows/ci.yml/badge.svg)](https://github.com/Sooodx/live-photo-tool/actions/workflows/ci.yml)
[![Docker Pulls](https://img.shields.io/docker/pulls/siuux/live-photo-tool?logo=docker&label=Docker%20Hub)](https://hub.docker.com/r/siuux/live-photo-tool)
[![Docker Image Version](https://img.shields.io/docker/v/siuux/live-photo-tool/latest?logo=docker&label=image)](https://hub.docker.com/r/siuux/live-photo-tool)
[![Platforms](https://img.shields.io/badge/platform-amd64%20%7C%20arm64-blue?logo=linux)](https://hub.docker.com/r/siuux/live-photo-tool)
[![React 19 + FastAPI](https://img.shields.io/badge/stack-React%2019%20%2B%20WebGL2%20%2B%20FastAPI%20%2B%20FFmpeg-6366f1)](#tech-stack--project-structure)

<br />

<img src="assets/workspace-grading.png" alt="Live Photo Tool workspace: 4K real-time GPU split-screen grading, visual LUT swatches, and adaptive audio waveform timeline" width="100%" />

<sub>Real-time 4K WebGL2 3D LUT split-wipe grading, adaptive audio waveform timeline, and frame-accurate cover selection in the browser</sub>

</div>

---

## Why Live Photo Tool?

You just shot a gorgeous 4K clip (or flat Log footage) on a mirrorless camera, action cam, or phone, and want to turn the best 2–3 seconds into a **Live Photo / Motion Photo** for your phone gallery or social media. Existing options usually fall short:

- Mobile conversion apps aggressively **compress video quality**, add watermarks, or lock basic exports behind subscriptions.
- Almost none support custom **`.cube` 3D LUTs**, color balance, or tone curves.
- **iOS and Android / Samsung formats don't mix**—improperly packaged files show up as plain still images.
- Online converters require uploading gigabytes of personal footage to third-party servers.

**Live Photo Tool** gives you a **local, privacy-first browser studio**: your footage never leaves your machine or NAS, WebGL2 delivers silky 60 fps color grading with before/after split wipe, and FFmpeg renders full-quality exports with spec-compliant Apple and Samsung/Google metadata.

---

## 30-Second Quick Start

Pre-built multi-arch images (`linux/amd64` and `linux/arm64`—ready for x86 servers, Apple Silicon, Raspberry Pi, and NAS) are published on Docker Hub:

```bash
docker run -d --name live-photo-tool \
  -p 8080:8080 \
  -v $(pwd)/my-luts:/app/luts/user \
  siuux/live-photo-tool:latest
```

Open **`http://localhost:8080`**, drop in any `.mov` or `.mp4` video, and start grading:

<p align="center">
  <img src="assets/import-dropzone.png" alt="Drag-and-drop video import screen" width="88%" />
</p>

> For persistent workspaces, upload limits, or `docker-compose.yml` deployment, see [Docker Compose Deployment](#docker-compose-deployment).

---

## Key Features

### 🎨 Real-Time WebGL2 60 fps Color Grading
- **3D LUT Engine & Visual Swatches**: Ships with 4 CC0-licensed Rec.709 creative LUTs and supports importing any `33³` or `65³` `.cube` file (including V-Log / S-Log / F-Log conversion LUTs). Every LUT renders a live thumbnail swatch from your chosen cover frame and persists across sessions.
- **Precision Color & Tone Controls**: Fine-tune LUT intensity, white balance (temperature & tint), saturation, exposure, contrast, and an interactive 5-point **tone curve with live luma histogram**. The WebGL2 color matrix and curve match the backend FFmpeg export pipeline. Click any value to type exact numbers, double-click to reset a slider, or reset by group.
- **Instant Before / After Comparison**: Hold `B` for full-frame original bypass, or press `V` for a draggable **Split Wipe** divider.

### ✂️ Adaptive Waveform Timeline & Frame-Accurate Trimming
- **Adaptive Normalized Audio Waveform**: Applies adaptive peak normalization with perceptual nonlinear compression so even quiet ambient camera audio renders clearly for beat-accurate trimming.
- **Fluid Editing Ergonomics**: Automatic FFmpeg proxy & filmstrip thumbnails, dimmed out-of-range masks, one-click `1.5s` / `3.0s` Live Photo duration presets, cursor-anchored `Ctrl/⌘ + Wheel` zoom, horizontal wheel pan, and resizable workspace panes.

### 📱 Native Dual-Platform Export & Mute Audio
<p align="center">
  <img src="assets/export-dialog.png" alt="Export dialog featuring Apple Live Photo, Android/Samsung Motion Photo, mute export toggle, and output summary" width="88%" />
</p>

- **Apple Live Photo**: Packages a high-quality HEIC still + paired MOV clip into a ZIP with matching `apple_desktop:ContentIdentifier` XMP and `com.apple.quicktime.content.identifier` QuickTime tags—recognized natively by Apple Photos on iOS and macOS.
- **Android / Samsung Motion Photo**: Outputs a single high-quality JPEG with embedded MP4, complete **Samsung SEF v107** footer, and **Google Motion Photo Container XMP**—natively playable in Samsung Gallery, Google Photos, and supported social apps.
- **Interactive Live Preview & FFmpeg Verification**: Switch to Live Photo Preview to toggle between `Apple LIVE` and `Android MOTION` styles, press-and-hold (or hold `Space`) to test playback, and run **Exact FFmpeg Verification** before exporting.
- **Mute Export & Cancellable Progress**: Strip the audio track on export with one click (from either the timeline toolbar or export dialog), monitor real-time encoding/cover/packaging progress, and cancel mid-flight cleanly.

---

## Keyboard Shortcuts

| Shortcut | Edit Mode | Live Photo Preview |
| :--- | :--- | :--- |
| `Space` | Play / Pause | Hold to play motion; release to return to cover |
| `←` / `→` | Step 1 frame (hold `Shift` for `0.5s`) | — |
| `I` / `O` / `C` | Set In point / Out point / Cover frame | — |
| `B` (hold) | Bypass grade (view original) | — |
| `V` | Toggle Split Wipe comparison | — |
| `Ctrl` / `⌘` + Wheel | Zoom timeline around cursor | — |
| `Esc` | — | Stop preview and return to cover |

---

## Transfer Tips for Mobile Galleries

- **Apple Live Photo (ZIP)**: Unzip to get the matching `.heic` and `.mov` pair, then drag both together into macOS Photos (or transfer both via AirDrop / iCloud Photos)—Apple Photos automatically merges them into a single Live Photo.
- **Android / Samsung Motion Photo (JPG)**: **Always transfer as an original / uncompressed file** (USB, LAN transfer, cloud drive original file, or messenger "File" mode). Standard chat photo sharing recompresses JPEGs and strips the appended MP4 payload.
- **Recommended Length**: You can select any length up to the full clip, though **1.5–3.0 seconds** offers the best compatibility across iOS and Android gallery apps.

---

## Built-in Creative LUTs

Grading starts on **Original (No LUT)** and includes 4 redistributable CC0 1.0 Rec.709 SDR LUTs (*Teal & Orange*, *Portrait 400*, *Home Movie*, and *Mono Contrast*). For Log or HDR footage, import your camera's Rec.709 conversion `.cube` file. See [Built-in LUT provenance, versions, and license](backend/luts/builtin/README.md).

---

## Docker Compose Deployment

Clone the repository and start with persistent workspace and LUT volumes:

```bash
git clone https://github.com/Sooodx/live-photo-tool.git
cd live-photo-tool
docker compose up -d
```

To pull the pre-built image instead of building locally, replace `build: .` in [docker-compose.yml](docker-compose.yml) with `image: siuux/live-photo-tool:latest`.

### Volumes & Environment Variables

| Setting | Default | Description |
| :--- | :--- | :--- |
| `./workspace:/app/workspace` | — | Temporary video sessions and proxies (cleaned up automatically) |
| `./my-luts:/app/luts/user` | — | Persistent LUT library; web uploads go to `uploads/`, or drop `.cube` files directly here |
| `MAX_UPLOAD_SIZE_GB` | `4` | Maximum upload size per video (GB) |
| `SESSION_TIMEOUT_HOURS` | `1` | Idle session auto-cleanup timeout (hours) |
| `PORT` | `8080` | HTTP listening port |

---

## Local Development & Testing

Requirements: `uv`, Python 3.11, `ffmpeg`, `ffprobe`, Node.js ≥ 22.13, and `pnpm` (see `frontend/package.json`).

**Run backend & frontend with hot reload (two terminals):**

```bash
# Terminal 1: FastAPI backend (port 8080)
cd backend && uv sync && uv run uvicorn app.main:app --reload --port 8080

# Terminal 2: Vite frontend (port 5173, proxies /api -> 8080)
cd frontend && pnpm install && pnpm dev
```

**Run automated test suites:**

```bash
# Backend API integration tests (38 tests with real FFmpeg rendering, waveform, LUTs & dual-format packaging)
cd backend && uv sync --all-groups && uv run pytest -v

# Frontend type check & color/curve engine unit tests (14 tests)
cd frontend && pnpm exec tsc --noEmit && pnpm test
```

---

## Tech Stack & Project Structure

- **Frontend**: React 19 · TypeScript · Vite 7 · Tailwind CSS v4 · WebGL2 (custom 3D LUT, color matrix, 5-point tone curve shaders & luma histogram)
- **Backend**: Python 3.11 · FastAPI · Uvicorn · Pydantic v2 · `uv` · FFmpeg / FFprobe · `pillow-heif`
- **Packaging**: Multi-stage Docker build serving both Vite static assets and FastAPI from one container (`amd64` & `arm64`).

<details>
<summary>View repository structure</summary>

```text
live-photo-tool/
├── assets/                 # README showcase screenshots
├── backend/
│   ├── app/
│   │   ├── main.py         # FastAPI entry point & SPA static hosting
│   │   ├── config.py       # Environment configuration & runtime paths
│   │   ├── schemas.py      # Pydantic v2 request/response models
│   │   ├── routers/        # Session, LUT, and media preview/export routes
│   │   └── services/       # FFmpeg, Live/Motion Photo packaging, LUT & session services
│   ├── luts/builtin/       # Bundled CC0 creative LUTs & license
│   ├── luts/user/          # Local user LUT library (created at runtime)
│   └── tests/              # End-to-end FFmpeg/HEIF API tests
├── frontend/
│   ├── src/
│   │   ├── components/     # Monitor, Split Wipe, waveform timeline, grading panel & export dialog
│   │   ├── engine/         # WebGL2 3D LUT, color matrix, tone curve & .cube parser
│   │   └── hooks/          # Session, SSE progress, hotkeys & renderer hooks
│   └── package.json
├── Dockerfile
└── docker-compose.yml
```

</details>

---

If this tool streamlines your photography or social-sharing workflow, consider giving it a **Star ⭐**! Issues and PRs are always welcome.

"""Exercise the HTTP API with actual FFmpeg and HEIF output."""

import asyncio
import json
import struct
import subprocess
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Event
from uuid import UUID
from xml.etree import ElementTree
from zipfile import ZipFile

import httpx
import pillow_heif
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.main import create_app
from app.schemas import Adjustments
from app.services import ffmpeg_service
from app.services.lut_service import LutService


GRADE = {
    "lut_id": "user_Film_Grade",
    "lut_intensity": 0.5,
    "adjustments": {
        "exposure": 10, "contrast": -20, "highlights": 120,
        "shadows": -25, "whites": 12, "blacks": 10,
    },
}
CLIP = {"in_point": 0.25, "out_point": 1.25, **GRADE}


def probe(path: Path) -> dict:
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path),
    ]))


def status_events(response):
    assert response.status_code == 200, response.text
    return [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]


@pytest.fixture(scope="module")
def source_video(tmp_path_factory):
    path = tmp_path_factory.mktemp("source") / "portrait.MOV"
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-f", "lavfi", "-i", "testsrc=size=1152x2048:rate=12",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
        "-t", "4", "-c:v", "libx264", "-threads:v", "4", "-preset", "ultrafast",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-timecode", "01:00:00:00",
        "-f", "mov", str(path),
    ], check=True)
    assert any(stream.get("codec_tag_string") == "tmcd" for stream in probe(path)["streams"])
    return path


@pytest.fixture(scope="module")
def settings(tmp_path_factory):
    root = tmp_path_factory.mktemp("app")
    luts_dir = root / "luts"
    user_dir = luts_dir / "user"
    user_dir.mkdir(parents=True)
    rgb_rows = (
        f"{blue / 32:.6f} {green / 32:.6f} {red / 32:.6f}\n"
        for blue in range(33) for green in range(33) for red in range(33)
    )
    (user_dir / "Film Grade.cube").write_text("LUT_3D_SIZE 33\n" + "".join(rgb_rows), encoding="utf-8")
    (user_dir / "broken.cube").write_text("LUT_3D_SIZE 33\n0 0 0\n")
    static_dir = root / "static"
    (static_dir / "assets").mkdir(parents=True)
    (static_dir / "index.html").write_text("<title>Live Photo Tool</title>")
    (static_dir / "assets" / "app.js").write_text("export {};")
    return Settings(
        workspace_dir=root / "workspace", uploads_dir=root / "uploads",
        static_dir=static_dir, luts_dir=luts_dir,
    )


@pytest.fixture(scope="module")
def client(settings):
    with TestClient(create_app(settings)) as http:
        yield http


def upload(client, path: Path):
    with path.open("rb") as file:
        response = client.post("/api/upload", files={"file": (path.name, file, "video/quicktime")})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture(scope="module")
def session(client, source_video):
    info = upload(client, source_video)
    base = f"/api/session/{info['session_id']}"
    response = client.get(base + "/events")
    return info, base, response


@pytest.fixture(scope="module")
def neutral_video(tmp_path_factory):
    path = tmp_path_factory.mktemp("neutral") / "neutral.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-nostdin", "-y",
        "-f", "lavfi", "-i", "color=c=gray:s=160x90:r=30:d=4",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
    ], check=True)
    return path


def test_health_static_spa_and_cors(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/").text == "<title>Live Photo Tool</title>"
    assert client.get("/editor/deep-link").text == "<title>Live Photo Tool</title>"
    assert client.get("/assets/app.js").text == "export {};"
    assert client.get("/assets/missing.js").status_code == 404
    assert client.get("/api/missing").status_code == 404
    assert client.get("/api").status_code == 404
    assert "Swagger UI" in client.get("/docs").text
    assert "/api/health" in client.get("/openapi.json").json()["paths"]
    preflight = client.options("/api/upload", headers={
        "Origin": "https://frontend.example", "Access-Control-Request-Method": "POST",
    })
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == "*"


def test_mounted_luts_list_and_raw_download(client, settings):
    response = client.get("/api/luts")
    assert response.status_code == 200
    items = [item for item in response.json()["luts"] if item["source"] != "builtin"]
    assert items == [{
        "id": "user_Film_Grade", "name": "Film Grade", "description": "挂载目录 LUT",
        "source": "user", "size": 33, "raw_url": "/api/luts/user_Film_Grade/raw",
    }]
    raw = client.get(items[0]["raw_url"])
    assert raw.status_code == 200
    assert raw.headers["content-type"] == "text/plain; charset=utf-8"
    assert raw.headers["cache-control"] == "public, max-age=3600"
    assert raw.content == (settings.luts_dir / "user" / "Film Grade.cube").read_bytes()
    assert client.get("/api/luts/VLog_to_V709/raw").status_code == 404
    assert client.get("/api/luts/user_broken/raw").status_code == 404


def test_builtin_luts_list_download_and_apply_in_ffmpeg(client, session):
    _, base, _ = session
    items = [item for item in client.get("/api/luts").json()["luts"] if item["source"] == "builtin"]
    assert {item["id"] for item in items} == {
        "builtin_daedal_teal_orange", "builtin_daedal_portrait_400",
        "builtin_daedal_home_movie", "builtin_daedal_mono_contrast",
    }

    def preview_pixels(lut_id: str | None) -> bytes:
        response = client.post(base + "/preview-frame", json={"time": 0.5, "lut_id": lut_id})
        assert response.status_code == 200, response.text
        with Image.open(BytesIO(response.content)) as image:
            return image.resize((16, 16)).tobytes()

    original = preview_pixels(None)
    graded_frames = set()
    for item in items:
        assert item["size"] == 33
        assert item["builtin"]["input_color_space"] == "Rec.709 SDR"
        assert item["builtin"]["version"] == "v1"
        assert item["builtin"]["license"] == "CC0 1.0"
        raw = client.get(item["raw_url"])
        assert raw.status_code == 200
        assert raw.content.startswith(b'TITLE "DAEDAL ')
        graded = preview_pixels(item["id"])
        assert graded != original, item["id"]
        graded_frames.add(graded)
    assert len(graded_frames) == len(items)


def test_upload_progress_proxy_range_and_thumbnails(client, session, tmp_path):
    info, base, response = session
    assert info == {
        "session_id": info["session_id"], "filename": "portrait.MOV", "duration": 4.0,
        "width": 1152, "height": 2048, "fps": 12.0, "has_audio": True, "status": "processing",
    }
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"

    states = status_events(response)
    assert states[-1] == {
        "session_id": info["session_id"], "status": "ready", "proxy_progress": 100,
        "stage": "ready", "error": None,
    }
    assert any(state["stage"] == "proxy" and 0 < state["proxy_progress"] < 80 for state in states)
    assert any(state["stage"] == "thumbnails" for state in states)
    percentages = [state["proxy_progress"] for state in states]
    assert sorted(percentages) == percentages
    assert client.get(base + "/status").json() == states[-1]
    assert status_events(client.get(base + "/events")) == [states[-1]]

    proxy = client.get(base + "/proxy")
    assert proxy.status_code == 200
    assert proxy.headers["content-type"] == "video/mp4"
    chunk = client.get(base + "/proxy", headers={"Range": "bytes=0-63"})
    assert chunk.status_code == 206
    assert chunk.headers["content-range"] == f"bytes 0-63/{len(proxy.content)}"
    assert chunk.content == proxy.content[:64]
    path = tmp_path / "proxy.mp4"
    path.write_bytes(proxy.content)
    streams = probe(path)["streams"]
    assert [stream["codec_type"] for stream in streams] == ["video", "audio"]
    assert (streams[0]["width"], streams[0]["height"]) == (720, 1280)

    result = client.get(base + "/thumbnails").json()
    assert result == {
        "count": 4, "fps_sample": 1, "width": 50, "height": 90,
        "items": [
            {"index": i, "time": float(i - 1), "url": f"{base}/thumbnails/{i:04d}.jpg"}
            for i in range(1, 5)
        ],
    }
    thumbnail = client.get(result["items"][0]["url"])
    assert thumbnail.status_code == 200
    assert thumbnail.headers["content-type"] == "image/jpeg"
    assert thumbnail.headers["cache-control"] == "public, max-age=3600"
    with Image.open(BytesIO(thumbnail.content)) as image:
        assert image.size == (50, 90)
    assert client.get(base + "/thumbnails/%2e%2e%2fproxy.mp4").status_code == 404
    assert client.get(base + "/thumbnails/9999.jpg").status_code == 404


def test_audio_waveform_returns_normalized_peak_buckets(client, session, settings, tmp_path):
    info, base, _ = session
    response = client.get(base + "/waveform")
    assert response.status_code == 200, response.text
    peaks = response.json()["peaks"]
    assert len(peaks) == 120
    assert all(0 <= peak <= 1 and round(peak, 3) == peak for peak in peaks)
    assert max(peaks) > 0.1
    assert json.loads((settings.workspace_dir / info["session_id"] / "waveform.json").read_text()) == {
        "peaks": peaks,
    }

    failed = tmp_path / "failed-waveform.json"
    video = ffmpeg_service.probe(settings.workspace_dir / info["session_id"] / "original.mov")
    ffmpeg_service.generate_waveform(tmp_path / "missing.mp4", failed, video)
    assert json.loads(failed.read_text()) == {"peaks": []}


def test_uploaded_luts_survive_video_changes_and_app_restart(client, settings):
    manager = client.app.state.sessions
    with manager.new_workspace("first.mp4", ".mp4") as first:
        manager.register(first)
    base = f"/api/session/{first.session_id}"
    lut_bytes = (settings.luts_dir / "user" / "Film Grade.cube").read_bytes()
    original_luts = client.get("/api/luts").json()["luts"]
    uploaded = {}
    for endpoint, contents in (
        (base + "/lut/upload", lut_bytes),
        ("/api/luts/upload", b"# Another grade with the same filename\n" + lut_bytes),
    ):
        response = client.post(endpoint, files={"file": ("Custom.CUBE", contents)})
        assert response.status_code == 200, response.text
        item = response.json()
        assert item["name"] == "Custom.CUBE"
        assert item["size"] == 33
        assert item["valid"] is True
        assert item["lut_id"] not in uploaded
        uploaded[item["lut_id"]] = contents
        assert client.get(item["raw_url"]).content == contents

    for filename, contents in (
        ("wrong.txt", lut_bytes), ("wrong_size.cube", b"LUT_3D_SIZE 17\n"),
        ("incomplete.cube", b"LUT_3D_SIZE 33\n0 0 0\n"),
    ):
        invalid = client.post("/api/luts/upload", files={"file": (filename, contents)})
        assert invalid.status_code == 400
        assert "detail" in invalid.json()
    assert client.delete(base).json() == {"deleted": True}
    assert not first.work_dir.exists()
    with manager.new_workspace("second.mp4", ".mp4") as second:
        manager.register(second)

    def verify_library(http, params=None):
        items = http.get("/api/luts", params=params).json()["luts"]
        assert len(items) == len(original_luts) + len(uploaded)
        for item in items:
            if item["id"] in uploaded:
                assert item["name"] == "Custom.CUBE"
                assert http.get(item["raw_url"]).content == uploaded[item["id"]]
        assert uploaded.keys() <= {item["id"] for item in items}

    verify_library(client, {"session_id": second.session_id})
    with TestClient(create_app(settings)) as restarted:
        verify_library(restarted)
    assert client.delete(f"/api/session/{second.session_id}").json() == {"deleted": True}


def test_delete_custom_lut_and_reject_protected_luts(client, settings):
    contents = (settings.luts_dir / "user" / "Film Grade.cube").read_bytes()
    upload = client.post("/api/luts/upload", files={"file": ("Delete Me.cube", contents)})
    assert upload.status_code == 200, upload.text
    lut_id = upload.json()["lut_id"]
    endpoint = f"/api/luts/{lut_id}"
    assert any(item["id"] == lut_id for item in client.get("/api/luts").json()["luts"])
    removed = client.delete(endpoint)
    assert removed.status_code == 200
    assert removed.json() == {"deleted": True}
    assert not any(item["id"] == lut_id for item in client.get("/api/luts").json()["luts"])
    assert client.get(endpoint + "/raw").status_code == 404
    for missing in (lut_id, "custom_" + "0" * 32, "invalid"):
        response = client.delete(f"/api/luts/{missing}")
        assert response.status_code == 404
        assert response.json() == {"detail": "LUT 不存在"}
    for protected in ("builtin_daedal_mono_contrast", "user_Film_Grade"):
        response = client.delete(f"/api/luts/{protected}")
        assert response.status_code == 403
        assert response.json() == {"detail": "仅允许删除用户上传的自定义 LUT"}
        assert client.get(f"/api/luts/{protected}/raw").status_code == 200


def test_delete_lut_refuses_symlinked_entries_and_uploads_directory(tmp_path):
    service = LutService(tmp_path / "library")
    service.uploads_dir.mkdir(parents=True)
    lut_id = "custom_" + "0" * 32
    outside = tmp_path / "outside"
    outside.mkdir()
    entry = service.uploads_dir / lut_id
    entry.symlink_to(outside, target_is_directory=True)
    assert not service.delete(lut_id)
    assert entry.is_symlink() and outside.is_dir()

    entry.unlink()
    service.uploads_dir.rmdir()
    (outside / lut_id).mkdir()
    service.uploads_dir.symlink_to(outside, target_is_directory=True)
    assert not service.delete(lut_id)
    assert (outside / lut_id).is_dir()


def test_color_matrix_math_and_filter_order():
    matrix = ffmpeg_service.compute_color_matrix
    assert matrix({}) is None
    assert matrix({"temperature": 0.001, "tint": -0.001, "exposure": 80}) is None
    assert matrix(Adjustments().model_dump()) is None
    assert Adjustments(temperature=150, tint=-200, saturation=-150).model_dump() == {
        "temperature": 100, "tint": -100, "saturation": -100,
        "exposure": 0, "contrast": 0, "highlights": 0, "shadows": 0, "whites": 0, "blacks": 0,
    }

    luma = (0.2126, 0.7152, 0.0722)
    assert matrix({"saturation": -100}) == luma * 3
    for temperature, tint in ((100, 0), (-100, 0), (0, 50), (37, -66)):
        values = matrix({"temperature": temperature, "tint": tint, "saturation": 42})
        channels = [0.45 * sum(values[index:index + 3]) for index in (0, 3, 6)]
        assert sum(value * weight for value, weight in zip(channels, luma)) == pytest.approx(0.45, abs=1e-6)

    limit = matrix({"temperature": -100, "tint": 100, "saturation": 100})
    assert matrix({"temperature": -800, "tint": 300, "saturation": 450}) == limit
    assert limit[-1] == 2.0
    assert all(-2 <= value <= 2 for value in limit)

    graph = ffmpeg_service.build_video_filter(
        Path("style.cube"), 0.5, {"temperature": 50, "exposure": 10, "contrast": 20, "shadows": 8},
        160, 90,
    )
    filters = ("lut3d=", "blend=", "format=rgb24", "colorchannelmixer=", "exposure=", "eq=", "curves=", "scale=")
    positions = [graph.index(name) for name in filters]
    assert positions == sorted(positions)


def test_white_balance_is_applied_to_preview_and_export(client, neutral_video):
    info = upload(client, neutral_video)
    base = f"/api/session/{info['session_id']}"
    warm = {"temperature": 85, "tint": 35, "saturation": 25}

    def center_pixel(content):
        with Image.open(BytesIO(content)) as image:
            return image.convert("RGB").getpixel((80, 45))

    neutral = client.post(base + "/preview-frame", json={"time": 0.5})
    graded = client.post(base + "/preview-frame", json={"time": 0.5, "adjustments": warm})
    assert neutral.status_code == graded.status_code == 200
    r, _, b = center_pixel(neutral.content)
    assert abs(r - b) <= 2
    r, _, b = center_pixel(graded.content)
    assert r - b >= 30

    response = client.post(base + "/export", json={
        "in_point": 0, "out_point": 1, "cover_time": 0.5, "format": "samsung", "adjustments": warm,
    })
    assert response.status_code == 200, response.text
    r, _, b = center_pixel(response.content)
    assert r - b >= 30
    frame = subprocess.run([
        "ffmpeg", "-v", "error", "-i", "pipe:0", "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "pipe:1",
    ], input=samsung_embedded_video(response.content), capture_output=True, check=True).stdout
    r, _, b = center_pixel(frame)
    assert r - b >= 30
    assert client.delete(base).json() == {"deleted": True}


def test_preview_frames_with_grading_and_unique_outputs(client, session, settings):
    info, base, _ = session

    def render(timestamp):
        return client.post(base + "/preview-frame", json={"time": timestamp, **GRADE})

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(render, (0.25, 1.25))
    for response in (first, second):
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "image/jpeg"
        with Image.open(BytesIO(response.content)) as image:
            assert image.size == (720, 1280)
    assert first.content != second.content
    assert client.post(base + "/preview-frame", json={}).status_code == 200
    assert not list((settings.workspace_dir / info["session_id"] / "output").iterdir())


def test_preview_clip_keeps_audio_and_cleans_up(client, session, settings, tmp_path):
    info, base, _ = session
    response = client.post(base + "/preview-clip", json=CLIP)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "video/mp4"
    assert not list((settings.workspace_dir / info["session_id"] / "output").iterdir())
    path = tmp_path / "preview.mp4"
    path.write_bytes(response.content)
    data = probe(path)
    video, audio = data["streams"]
    assert (video["codec_type"], video["width"], video["height"]) == ("video", 720, 1280)
    assert (audio["codec_type"], audio["codec_name"]) == ("audio", "aac")
    assert float(data["format"]["duration"]) == pytest.approx(1.0, abs=0.1)


def test_apple_export_pairs_heic_xmp_with_mov_uuid(client, session, settings, tmp_path):
    info, base, _ = session
    response = client.post(
        base + "/export", json={**CLIP, "cover_time": 0.5, "output_name": "../Trip ?1"}
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"] == 'attachment; filename="Trip1.zip"'
    assert not list((settings.workspace_dir / info["session_id"] / "output").iterdir())
    with ZipFile(BytesIO(response.content)) as archive:
        assert archive.testzip() is None
        assert set(archive.namelist()) == {"Trip1.heic", "Trip1.mov"}
        mov = tmp_path / "Trip1.mov"
        mov.write_bytes(archive.read("Trip1.mov"))
        cover = pillow_heif.open_heif(archive.read("Trip1.heic"))
    assert cover.size == (1152, 2048)
    data = probe(mov)
    assert [stream["codec_type"] for stream in data["streams"]] == ["video", "audio"]
    content_id = data["format"]["tags"]["com.apple.quicktime.content.identifier"]
    assert str(UUID(content_id)).upper() == content_id
    metadata = ElementTree.fromstring(cover.info["xmp"])
    assert metadata.findtext(".//{http://ns.apple.com/namespace/1.0/}ContentIdentifier") == content_id


def test_samsung_export_has_valid_samsung_footer_and_embedded_mp4(client, session, settings, tmp_path):
    info, base, _ = session
    response = client.post(base + "/export", json={
        "in_point": 0.25, "out_point": 1.25, "cover_time": 0.5,
        "lut_id": "builtin_daedal_mono_contrast", "format": "samsung", "output_name": "???",
    })
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["content-disposition"] == 'attachment; filename="MVIMG_0001.jpg"'
    assert not list((settings.workspace_dir / info["session_id"] / "output").iterdir())

    jpeg = response.content
    assert jpeg.startswith(b"\xff\xd8")
    assert b'GCamera:MotionPhoto="1"' in jpeg
    assert b'GCamera:MotionPhotoPresentationTimestampUs="250000"' in jpeg
    with Image.open(BytesIO(jpeg)) as cover:
        assert cover.size == (1152, 2048)
        channels = cover.resize((16, 16)).convert("RGB").tobytes()
        assert max(max(rgb) - min(rgb) for rgb in zip(channels[::3], channels[1::3], channels[2::3])) <= 3
    video = samsung_embedded_video(jpeg)
    assert video[4:12] == b"ftypmp42"
    mp4 = tmp_path / "embedded.mp4"
    mp4.write_bytes(video)
    data = probe(mp4)
    assert data["format"]["tags"]["major_brand"] == "mp42"
    video_stream, audio_stream = data["streams"]
    assert (video_stream["width"], video_stream["height"]) == (1080, 1920)
    assert audio_stream["codec_type"] == "audio"


def samsung_embedded_video(jpeg: bytes) -> bytes:
    assert jpeg.endswith(b"SEFT")
    index = len(jpeg) - 8 - struct.unpack_from("<I", jpeg, len(jpeg) - 8)[0]
    assert struct.unpack_from("<4sII", jpeg, index) == (b"SEFH", 107, 3)
    marker, offset, size = struct.unpack_from("<4sII", jpeg, index + 12 + 2 * 12)
    assert marker == b"\x00\x00\x30\x0a"
    block = index - offset
    assert block + size == index
    name_size = struct.unpack_from("<I", jpeg, block + 4)[0]
    name_start = block + 8
    video_start = name_start + name_size
    assert jpeg[name_start:video_start] == b"MotionPhoto_Data"
    return jpeg[video_start:index]


def test_long_video_selection_previews_and_exports_at_full_length(client, tmp_path):
    source = tmp_path / "long.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-nostdin", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
        "-t", "11", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(source),
    ], check=True)
    info = upload(client, source)
    base = f"/api/session/{info['session_id']}"
    assert status_events(client.get(base + "/events"))[-1]["status"] == "ready"
    out_point = info["duration"]
    assert out_point == 11.0

    def assert_clip(path, contents, duration):
        path.write_bytes(contents)
        video, audio = probe(path)["streams"]
        assert video["codec_type"] == "video"
        assert audio["codec_type"] == "audio"
        assert float(video["duration"]) == pytest.approx(duration, abs=0.04)

    for duration in (5, 10):
        in_point = out_point - duration
        selection = {"in_point": in_point, "out_point": out_point}
        preview = client.post(base + "/preview-clip", json=selection)
        assert preview.status_code == 200, preview.text
        assert_clip(tmp_path / "preview.mp4", preview.content, duration)
        request = {**selection, "cover_time": in_point + duration / 2}

        apple = client.post(base + "/export", json={**request, "format": "apple"})
        assert apple.status_code == 200, apple.text
        with ZipFile(BytesIO(apple.content)) as archive:
            assert_clip(tmp_path / "apple.mov", archive.read("IMG_0001.mov"), duration)

        samsung = client.post(base + "/export", json={**request, "format": "samsung"})
        assert samsung.status_code == 200, samsung.text
        embedded = samsung_embedded_video(samsung.content)
        assert_clip(tmp_path / "samsung.mp4", embedded, duration)

    assert client.delete(base).json() == {"deleted": True}


@pytest.fixture
def pace_export_process(monkeypatch):
    def pace(readrate):
        original_popen = subprocess.Popen
        started = Event()
        processes = []

        def popen(command, *args, **kwargs):
            is_export = (
                command[0] == "ffmpeg" and "-progress" in command
                and Path(command[-1]).parent.name.startswith("export-")
            )
            if not is_export:
                return original_popen(command, *args, **kwargs)
            input_index = command.index("-i")
            command = [*command[:input_index], "-readrate", str(readrate), *command[input_index:]]
            process = original_popen(command, *args, **kwargs)
            processes.append(process)
            started.set()
            return process

        monkeypatch.setattr(ffmpeg_service.subprocess, "Popen", popen)
        return started, processes

    return pace


@pytest.mark.parametrize(("format", "filename", "media_type"), [
    ("apple", "Async.zip", "application/zip"),
    ("samsung", "MVAsync.jpg", "image/jpeg"),
])
def test_async_export_progress_and_one_time_download(
    client, neutral_video, settings, pace_export_process, format, filename, media_type,
):
    info = upload(client, neutral_video)
    base = f"/api/session/{info['session_id']}"
    assert status_events(client.get(base + "/events"))[-1]["status"] == "ready"
    started, _ = pace_export_process(2)
    response = client.post(base + "/exports", json={
        "in_point": 0, "out_point": 4, "cover_time": 0.5, "format": format, "output_name": "Async",
    })
    assert response.status_code == 200, response.text
    job = response.json()
    assert job["status"] == "running"
    export_id = job["export_id"]
    endpoint = base + f"/exports/{export_id}"
    directory = settings.workspace_dir / info["session_id"] / "output" / f"export-{export_id}"
    assert started.wait(5)
    assert client.get(endpoint + "/download").status_code == 409
    events = client.get(endpoint + "/events")
    assert events.headers["content-type"].startswith("text/event-stream")
    assert events.headers["cache-control"] == "no-cache"
    assert events.headers["x-accel-buffering"] == "no"
    states = status_events(events)
    assert all(state["export_id"] == export_id for state in states)
    assert states[0]["stage"] == "video" and states[0]["progress"] == 0
    assert any(state["stage"] == "video" and 0 < state["progress"] < 80 for state in states)
    assert [(state["stage"], state["progress"]) for state in states if state["stage"] != "video"] == [
        ("cover", 85), ("package", 92), ("ready", 100),
    ]
    assert [state["progress"] for state in states] == sorted({state["progress"] for state in states})
    assert states[-1] == {
        "export_id": export_id, "status": "ready", "stage": "ready", "progress": 100,
        "filename": filename, "error": None,
    }
    assert client.get(endpoint + "/status").json() == states[-1]
    assert client.delete(endpoint).json() == {"cancelled": False}
    assert (directory / filename).is_file()

    download = client.get(endpoint + "/download")
    assert download.status_code == 200
    assert download.headers["content-type"] == media_type
    assert download.headers["content-disposition"] == f'attachment; filename="{filename}"'
    if format == "apple":
        with ZipFile(BytesIO(download.content)) as archive:
            assert archive.testzip() is None
            assert set(archive.namelist()) == {"Async.heic", "Async.mov"}
    else:
        with Image.open(BytesIO(download.content)) as cover:
            assert cover.size == (160, 90)
        assert samsung_embedded_video(download.content)[4:12] == b"ftypmp42"
    assert not directory.exists()
    for suffix in ("/download", "/status", "/events"):
        assert client.get(endpoint + suffix).status_code == 404
    assert client.delete(endpoint).status_code == 404
    assert client.delete(base).json() == {"deleted": True}


@pytest.mark.parametrize("delete_session", [False, True])
def test_async_export_cancellation_terminates_ffmpeg_and_cleans_up(
    client, neutral_video, pace_export_process, delete_session,
):
    info = upload(client, neutral_video)
    base = f"/api/session/{info['session_id']}"
    assert status_events(client.get(base + "/events"))[-1]["status"] == "ready"
    started, processes = pace_export_process(0.2)
    created = client.post(base + "/exports", json={"in_point": 0, "out_point": 4, "cover_time": 0.5})
    assert created.status_code == 200, created.text
    export_id = created.json()["export_id"]
    endpoint = base + f"/exports/{export_id}"
    with client.app.state.sessions.borrow(info["session_id"]) as session:
        job = session.get_export(export_id)
    assert started.wait(5)
    process, = processes
    assert process.poll() is None and job.directory.is_dir()
    if delete_session:
        assert client.delete(base).json() == {"deleted": True}
        assert client.get(endpoint + "/status").status_code == 404

        async def wait_for_worker():
            await asyncio.wait_for(asyncio.shield(job.task), timeout=5)

        client.portal.call(wait_for_worker)
        assert not session.work_dir.exists()
    else:
        async def cancel_while_streaming():
            first_event = asyncio.Event()

            async def observe_stream(scope, receive, send):
                async def observe_body(message):
                    await send(message)
                    if message["type"] == "http.response.body" and message.get("more_body"):
                        first_event.set()

                await client.app(scope, receive, observe_body)

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=observe_stream), base_url="http://testserver",
            ) as http:
                stream = asyncio.create_task(http.get(endpoint + "/events"))
                await asyncio.wait_for(first_event.wait(), timeout=5)
                cancelled = await asyncio.to_thread(client.delete, endpoint)
                assert cancelled.json() == {"cancelled": True}
                return status_events(await asyncio.wait_for(stream, timeout=5))

        states = asyncio.run(cancel_while_streaming())
        assert states[0]["status"] == "running"
        state = states[-1]
        assert state["status"] == state["stage"] == "cancelled"
        assert state["filename"] is state["error"] is None
        assert client.get(endpoint + "/status").json() == state
        assert client.get(endpoint + "/download").status_code == 409
        assert client.delete(endpoint).json() == {"cancelled": False}
        assert client.delete(base).json() == {"deleted": True}
    assert process.poll() not in (None, 0)
    assert job.status.status == "cancelled"
    assert not job.directory.exists()


def test_async_export_failure_reports_error_and_cleans_up(client, session, settings, monkeypatch):
    info, base, _ = session

    def fail_render(*args, **kwargs):
        raise ffmpeg_service.FFmpegError("synthetic export failure")

    monkeypatch.setattr(ffmpeg_service, "render_clip", fail_render)
    created = client.post(base + "/exports", json={"in_point": 0, "out_point": 1, "cover_time": 0.5})
    assert created.status_code == 200, created.text
    endpoint = base + f"/exports/{created.json()['export_id']}"
    state = status_events(client.get(endpoint + "/events"))[-1]
    assert state["status"] == state["stage"] == "error"
    assert state["error"] == "导出失败"
    assert client.get(endpoint + "/status").json() == state
    assert client.get(endpoint + "/download").status_code == 409
    assert client.delete(endpoint).json() == {"cancelled": False}
    assert not list((settings.workspace_dir / info["session_id"] / "output").iterdir())


@pytest.mark.parametrize(("endpoint", "body"), [
    ("preview-clip", {"in_point": -0.25, "out_point": 3}),
    ("preview-clip", {"in_point": 1, "out_point": 1}),
    ("preview-clip", {"in_point": 0, "out_point": "invalid"}),
    ("preview-clip", {"in_point": 0, "out_point": 4.25}),
    ("export", {"in_point": 0, "out_point": 4.25, "cover_time": 1}),
    ("export", {"in_point": 0, "out_point": 2, "cover_time": 2.1}),
    ("export", {"in_point": 0, "out_point": 1, "cover_time": 0, "format": "invalid"}),
    ("exports", {"in_point": 0, "out_point": 4.25, "cover_time": 1}),
    ("exports", {"in_point": 0, "out_point": 2, "cover_time": 2.1}),
])
def test_media_validation_errors(client, session, endpoint, body):
    _, base, _ = session
    response = client.post(f"{base}/{endpoint}", json=body)
    assert response.status_code == 400
    assert "detail" in response.json()


def test_missing_session_and_lut(client):
    base = "/api/session/missing"
    for endpoint in ("/status", "/events", "/proxy", "/thumbnails", "/thumbnails/0001.jpg", "/waveform"):
        assert client.get(base + endpoint).status_code == 404
    for endpoint in ("/preview-frame", "/preview-clip", "/export"):
        assert client.post(base + endpoint, json={"in_point": 0, "out_point": 1}).status_code == 404
    assert client.post(base + "/lut/upload", files={"file": ("file.cube", b"")}).status_code == 404
    assert client.get("/api/luts/unknown/raw").status_code == 404
    assert client.delete(base).json() == {"deleted": False}


def test_bad_uploads_leave_no_workspace(client, settings):
    before = set(settings.workspace_dir.iterdir())
    assert client.post("/api/upload").status_code == 400
    for filename in ("test.txt", "broken.mp4"):
        response = client.post("/api/upload", files={"file": (filename, b"not video")})
        assert response.status_code == 400
        assert "detail" in response.json()
    assert set(settings.workspace_dir.iterdir()) == before


def test_upload_limit_removes_partial_session(tmp_path):
    settings = Settings(
        workspace_dir=tmp_path / "workspace", uploads_dir=tmp_path / "uploads",
        luts_dir=tmp_path / "luts", static_dir=tmp_path / "static",
        max_upload_size_gb=(1024 * 1024 + 16) / 1024**3,
    )
    with TestClient(create_app(settings)) as client:
        response = client.post("/api/upload", files={"file": ("large.mp4", b"x" * (1024 * 1024 + 17))})
        assert response.status_code == 413
        assert "detail" in response.json()
    assert not list(settings.workspace_dir.iterdir())


def test_processing_is_nonblocking_and_reports_failure(client, source_video, monkeypatch):
    started = Event()
    proceed = Event()

    def fail_proxy(*args):
        started.set()
        assert proceed.wait(5)
        raise ffmpeg_service.FFmpegError("synthetic failure")

    monkeypatch.setattr(ffmpeg_service, "generate_proxy", fail_proxy)
    info = upload(client, source_video)
    base = f"/api/session/{info['session_id']}"
    try:
        assert started.wait(5)
        assert client.get("/api/health").status_code == 200
        assert client.get(base + "/proxy").status_code == 404
        assert client.get(base + "/waveform").json() == {"peaks": []}
        assert client.get(base + "/status").json()["stage"] == "proxy"
    finally:
        proceed.set()
    state = status_events(client.get(base + "/events"))[-1]
    assert state["status"] == state["stage"] == "error"
    assert state["error"]


def test_delete_session_removes_workspace(client, source_video, settings):
    info = upload(client, source_video)
    base = f"/api/session/{info['session_id']}"
    assert status_events(client.get(base + "/events"))[-1]["status"] == "ready"
    directory = settings.workspace_dir / info["session_id"]
    assert directory.is_dir()
    assert client.delete(base).json() == {"deleted": True}
    assert not directory.exists()
    assert client.get(base + "/status").status_code == 404
    assert client.delete(base).json() == {"deleted": False}


def test_delete_session_closes_event_stream_and_releases_workspace(client):
    manager = client.app.state.sessions
    with manager.new_workspace("processing.mp4", ".mp4") as session:
        manager.register(session)
    base = f"/api/session/{session.session_id}"

    async def check_stream():
        first_event = asyncio.Event()

        async def observe_stream(scope, receive, send):
            async def observe_body(message):
                await send(message)
                if message["type"] == "http.response.body" and message.get("more_body"):
                    first_event.set()

            await client.app(scope, receive, observe_body)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=observe_stream), base_url="http://testserver",
        ) as http:
            stream = asyncio.create_task(http.get(base + "/events"))
            await asyncio.wait_for(first_event.wait(), timeout=5)
            assert (await http.delete(base)).json() == {"deleted": True}
            states = status_events(await asyncio.wait_for(stream, timeout=5))
            assert [state["status"] for state in states] == ["processing"]
            assert not session.work_dir.exists()

    asyncio.run(check_stream())


def test_short_silent_video_stays_small_and_supports_end_frame(client, tmp_path):
    source = tmp_path / "silent.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-nostdin", "-y",
        "-f", "lavfi", "-i", "testsrc=size=321x241:rate=10",
        "-t", "0.4", "-c:v", "libx264", "-pix_fmt", "yuv444p", str(source),
    ], check=True)
    info = upload(client, source)
    assert info["has_audio"] is False
    base = f"/api/session/{info['session_id']}"
    assert status_events(client.get(base + "/events"))[-1]["status"] == "ready"
    assert client.get(base + "/waveform").json() == {"peaks": []}
    assert client.get(base + "/thumbnails").json()["count"] == 1
    proxy = tmp_path / "proxy.mp4"
    proxy.write_bytes(client.get(base + "/proxy").content)
    video, = probe(proxy)["streams"]
    assert (video["width"], video["height"]) == (320, 240)
    frame = client.post(base + "/preview-frame", json={"time": info["duration"]})
    assert frame.status_code == 200, frame.text
    with Image.open(BytesIO(frame.content)) as image:
        assert image.size == (320, 240)


def test_waveform_adaptive_normalization_and_nonlinear_compression():
    normalize = ffmpeg_service.normalize_waveform_peaks
    assert normalize([]) == []
    assert normalize([0, 0, 0]) == [0.0, 0.0, 0.0]

    # Quiet real-world audio (peak ~0.091 full scale) adapts to 1.0 and lifts mid levels nonlinearly.
    quiet = [0, 200, 900, 1400, 2100, 2980] * 20
    peaks = normalize(quiet)
    assert len(peaks) == len(quiet)
    assert all(0 <= p <= 1 and round(p, 3) == p for p in peaks)
    assert peaks[0] == 0.0
    assert max(peaks) == 1.0
    # Nonlinear compression boosts lower levels relatively more than linear scaling.
    assert peaks[2] > 900 / 2980
    assert peaks[1] < peaks[2] < peaks[3] < peaks[4] <= peaks[5]

    # Near-silent noise floor (~-60 dBFS) stays suppressed instead of normalizing to 1.0.
    hiss = [32] * 120
    hiss_peaks = normalize(hiss)
    assert 0 < max(hiss_peaks) < 0.25

    # Single isolated transient spike does not crush normal speech buckets.
    with_spike = [2600] * 119 + [32768]
    spike_peaks = normalize(with_spike)
    assert spike_peaks[-1] == 1.0
    assert spike_peaks[0] > 0.3


def test_mute_audio_strips_audio_track_in_preview_and_exports(client, session, tmp_path):
    _, base, _ = session

    preview = client.post(base + "/preview-clip", json={**CLIP, "mute_audio": True})
    assert preview.status_code == 200, preview.text
    preview_path = tmp_path / "muted-preview.mp4"
    preview_path.write_bytes(preview.content)
    assert [s["codec_type"] for s in probe(preview_path)["streams"]] == ["video"]

    apple = client.post(base + "/export", json={
        **CLIP, "cover_time": 0.5, "format": "apple", "output_name": "MutedApple", "mute_audio": True,
    })
    assert apple.status_code == 200, apple.text
    with ZipFile(BytesIO(apple.content)) as archive:
        mov = tmp_path / "MutedApple.mov"
        mov.write_bytes(archive.read("MutedApple.mov"))
        cover = pillow_heif.open_heif(archive.read("MutedApple.heic"))
    mov_data = probe(mov)
    assert [s["codec_type"] for s in mov_data["streams"]] == ["video"]
    content_id = mov_data["format"]["tags"]["com.apple.quicktime.content.identifier"]
    metadata = ElementTree.fromstring(cover.info["xmp"])
    assert metadata.findtext(".//{http://ns.apple.com/namespace/1.0/}ContentIdentifier") == content_id

    samsung = client.post(base + "/export", json={
        **CLIP, "cover_time": 0.5, "format": "samsung", "output_name": "MutedSamsung", "mute_audio": True,
    })
    assert samsung.status_code == 200, samsung.text
    mp4 = tmp_path / "MutedSamsung.mp4"
    mp4.write_bytes(samsung_embedded_video(samsung.content))
    assert [s["codec_type"] for s in probe(mp4)["streams"]] == ["video"]

    created = client.post(base + "/exports", json={
        **CLIP, "cover_time": 0.5, "format": "apple", "output_name": "MutedAsync", "mute_audio": True,
    })
    assert created.status_code == 200, created.text
    export_id = created.json()["export_id"]
    states = status_events(client.get(f"{base}/exports/{export_id}/events"))
    assert states[-1]["status"] == "ready"
    downloaded = client.get(f"{base}/exports/{export_id}/download")
    assert downloaded.status_code == 200
    with ZipFile(BytesIO(downloaded.content)) as archive:
        async_mov = tmp_path / "MutedAsync.mov"
        async_mov.write_bytes(archive.read("MutedAsync.mov"))
    assert [s["codec_type"] for s in probe(async_mov)["streams"]] == ["video"]

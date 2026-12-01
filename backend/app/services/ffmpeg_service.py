"""FFmpeg processing and shared color grading for previews and exports."""

import json
import logging
import math
import subprocess
import sys
import tempfile
from array import array
from contextlib import contextmanager, suppress
from fractions import Fraction
from pathlib import Path
from threading import Event, Thread
from typing import Callable, Iterator, Sequence

from app.config import PROXY_MAX_EDGE, THUMBNAIL_FPS, THUMBNAIL_HEIGHT
from app.schemas import VideoMetadata
from app.services.session_manager import Session

logger = logging.getLogger(__name__)
_FFMPEG = ["ffmpeg", "-hide_banner", "-v", "error", "-nostdin", "-y"]
_MAP_VIDEO = ["-map", "0:v:0"]
_MAP_MEDIA = [*_MAP_VIDEO, "-map", "0:a:0?"]
_WAVEFORM_NOISE_FLOOR = 32768 * 0.015  # ~-36.5 dBFS: avoid amplifying digital silence/hiss
_WAVEFORM_COMPRESSION_GAMMA = 0.6      # Perceptual nonlinear compression for quiet detail


class FFmpegError(RuntimeError):
    """A media tool failed or returned invalid output."""


class FFmpegCancelled(Exception):
    """A media operation was cancelled."""


def check_cancelled(cancel_event: Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise FFmpegCancelled


def _stop_on_cancel(process: subprocess.Popen, cancel_event: Event, finished: Event) -> None:
    while not finished.is_set():
        if cancel_event.wait(0.05):
            with suppress(ProcessLookupError):
                process.terminate()
                if not finished.wait(0.5):
                    process.kill()
            return


@contextmanager
def _managed_process(
    command: list[str], cancel_event: Event | None = None, **options,
) -> Iterator[subprocess.Popen]:
    check_cancelled(cancel_event)
    try:
        process = subprocess.Popen(command, **options)
    except OSError as exc:
        raise FFmpegError(f"Cannot run {command[0]}") from exc

    with process:
        finished = Event() if cancel_event is not None else None
        watcher = None
        if finished is not None:
            watcher = Thread(target=_stop_on_cancel, args=(process, cancel_event, finished))
            watcher.start()
        try:
            yield process
        finally:
            if process.poll() is None:
                with suppress(ProcessLookupError):
                    process.kill()
            if watcher is not None:
                finished.set()
                watcher.join()


def _run(command: list[str], *, cancel_event: Event | None = None) -> str:
    with _managed_process(
        command, cancel_event, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    ) as process:
        stdout, stderr = process.communicate()
        check_cancelled(cancel_event)
        if process.returncode:
            raise FFmpegError(f"{command[0]}: {stderr.strip()[-4000:]}")
        return stdout


def probe(path: Path) -> VideoMetadata:
    output = _run([
        "ffprobe", "-v", "error",
        "-show_entries",
        "stream=codec_type,width,height,avg_frame_rate,duration:stream_side_data=rotation:format=duration",
        "-of", "json", str(path),
    ])
    try:
        data = json.loads(output)
        streams = data["streams"]
        video = next(stream for stream in streams if stream["codec_type"] == "video")
        width, height = video["width"], video["height"]
        for side_data in video.get("side_data_list", ()):
            if abs(side_data.get("rotation", 0)) % 180 == 90:
                width, height = height, width
                break
        duration_value = video.get("duration")
        if duration_value in (None, "N/A"):
            duration_value = data["format"]["duration"]
        duration = float(duration_value)
        if width < 1 or height < 1 or not math.isfinite(duration) or duration <= 0:
            raise ValueError("Invalid video dimensions or duration")
        rate = video.get("avg_frame_rate", "0/0")
        return VideoMetadata(
            width=width,
            height=height,
            fps=round(float(Fraction(rate)), 3) if rate != "0/0" else 0,
            duration=duration,
            has_audio=any(stream["codec_type"] == "audio" for stream in streams),
        )
    except (KeyError, StopIteration, TypeError, ValueError, ZeroDivisionError) as exc:
        raise FFmpegError("Invalid video metadata") from exc


def video_dimensions(video: VideoMetadata, max_edge: int | None = None) -> tuple[int, int]:
    long_edge = max(video.width, video.height)
    scale = min(1.0, max_edge / long_edge) if max_edge is not None else 1.0
    width, height = round(video.width * scale), round(video.height * scale)
    return max(2, width - width % 2), max(2, height - height % 2)


def thumbnail_width(video: VideoMetadata) -> int:
    return max(2, 2 * round(video.width * THUMBNAIL_HEIGHT / (2 * video.height)))


def _run_with_progress(
    command: list[str], duration: float, on_progress: Callable[[int], None],
    cancel_event: Event | None = None,
) -> None:
    # A file lets FFmpeg write stderr without blocking while we read stdout.
    with tempfile.TemporaryFile() as errors:
        progress = 0
        with _managed_process(
            [*_FFMPEG, "-progress", "pipe:1", "-nostats", "-stats_period", "0.05", *command],
            cancel_event, stdout=subprocess.PIPE, stderr=errors, text=True,
        ) as process:
            for line in process.stdout:
                key, _, value = line.strip().partition("=")
                # Both fields report microseconds, including the legacy out_time_ms.
                if key in {"out_time_us", "out_time_ms"} and value.lstrip("-").isdigit():
                    percent = min(100, int(int(value) / (duration * 1_000_000) * 100))
                    if percent > progress:
                        progress = percent
                        on_progress(progress)
            returncode = process.wait()
            check_cancelled(cancel_event)
            if returncode:
                errors.seek(0, 2)
                errors.seek(max(0, errors.tell() - 4000))
                raise FFmpegError(errors.read().decode(errors="replace").strip())


def generate_proxy(
    src: Path, dst: Path, video: VideoMetadata, on_progress: Callable[[int], None]
) -> None:
    width, height = video_dimensions(video, PROXY_MAX_EDGE)
    _run_with_progress([
        "-i", str(src), *_MAP_MEDIA, "-vf", f"scale={width}:{height}",
        "-c:v", "libx264", "-crf", "23", "-preset", "fast", "-tune", "fastdecode",
        "-pix_fmt", "yuv420p", "-g", "12", "-keyint_min", "12", "-sc_threshold", "0",
        "-bf", "0", "-c:a", "aac", "-b:a", "96k", "-write_tmcd", "0",
        "-movflags", "+faststart", str(dst),
    ], video.duration, on_progress)


def generate_thumbnails(
    src: Path, dst_dir: Path, video: VideoMetadata, on_progress: Callable[[int], None]
) -> None:
    dst_dir.mkdir()
    width = thumbnail_width(video)
    _run_with_progress([
        "-i", str(src), *_MAP_VIDEO,
        "-vf", f"fps={THUMBNAIL_FPS}:start_time=0:round=up,scale={width}:{THUMBNAIL_HEIGHT}",
        "-q:v", "5", str(dst_dir / "%04d.jpg"),
    ], video.duration, on_progress)


def normalize_waveform_peaks(amplitudes: Sequence[int]) -> list[float]:
    """Apply adaptive peak normalization and perceptual nonlinear compression."""
    if not amplitudes:
        return []
    peak = max(amplitudes)
    if peak <= 0:
        return [0.0] * len(amplitudes)
    # Reference a high percentile so isolated transient spikes do not flatten quieter audio,
    # while staying bounded by half the true peak and a minimum noise floor.
    ordered = sorted(amplitudes)
    percentile = ordered[min(len(ordered) - 1, int(len(ordered) * 0.98))]
    reference = max(percentile, peak * 0.5, _WAVEFORM_NOISE_FLOOR)
    return [
        round(min(1.0, amplitude / reference) ** _WAVEFORM_COMPRESSION_GAMMA, 3)
        if amplitude > 0 else 0.0
        for amplitude in amplitudes
    ]


def generate_waveform(src: Path, dst: Path, video: VideoMetadata) -> None:
    peaks = []
    if video.has_audio:
        bucket_count = max(120, min(600, round(video.duration * 20)))
        expected_samples = max(1, round(video.duration * 8000))
        amplitudes = [0] * bucket_count
        sample_index = 0
        try:
            with _managed_process([
                "ffmpeg", "-hide_banner", "-v", "error", "-nostdin", "-i", str(src),
                "-map", "0:a:0?", "-ac", "1", "-ar", "8000", "-f", "s16le", "-",
            ], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
                while chunk := process.stdout.read(16384):
                    samples = array("h", chunk[:len(chunk) - len(chunk) % 2])
                    if sys.byteorder == "big":
                        samples.byteswap()
                    for sample in samples:
                        bucket = min(bucket_count - 1, sample_index * bucket_count // expected_samples)
                        amplitudes[bucket] = max(amplitudes[bucket], abs(sample))
                        sample_index += 1
                if process.wait() == 0 and sample_index:
                    peaks = normalize_waveform_peaks(amplitudes)
        except (FFmpegError, OSError):
            logger.warning("Audio waveform decoding failed for %s", src, exc_info=True)
    dst.write_text(json.dumps({"peaks": peaks}), encoding="utf-8")


def process_session(session: Session) -> None:
    try:
        with tempfile.TemporaryDirectory(prefix="processing-", dir=session.work_dir) as temporary:
            work_dir = Path(temporary)
            proxy = work_dir / session.proxy_path.name
            thumbnails = work_dir / session.thumbnails_dir.name
            generate_proxy(
                session.original_path, proxy, session.video,
                lambda percent: session.update_status(proxy_progress=percent * 80 // 100),
            )
            proxy.replace(session.proxy_path)
            session.update_status(stage="thumbnails", proxy_progress=80)
            generate_thumbnails(
                session.original_path, thumbnails, session.video,
                lambda percent: session.update_status(proxy_progress=80 + percent * 18 // 100),
            )
            thumbnails.replace(session.thumbnails_dir)
            session.update_status(proxy_progress=98)
            waveform = work_dir / session.waveform_path.name
            try:
                generate_waveform(session.original_path, waveform, session.video)
                waveform.replace(session.waveform_path)
            except OSError:
                logger.exception("Waveform could not be saved for session %s", session.session_id)
        session.update_status(status="ready", stage="ready", proxy_progress=100)
    except Exception:
        logger.exception("Proxy or thumbnail generation failed for session %s", session.session_id)
        session.update_status(status="error", stage="error", error="代理视频或缩略图生成失败")


def render_image(
    src: Path,
    timestamp: float,
    lut_path: Path | None,
    dst: Path,
    *,
    intensity: float,
    adjustments: dict | None,
    video_duration: float,
    dimensions: tuple[int | None, int | None] = (None, None),
    cancel_event: Event | None = None,
) -> None:
    vf = build_video_filter(lut_path, intensity, adjustments, *dimensions)
    options = ["-pix_fmt", "yuvj420p", "-q:v", "2"] if dst.suffix == ".jpg" else []
    tail_start = max(0, video_duration - 1)

    def write_frame(seek: float, filters: str) -> None:
        _run([
            *_FFMPEG, "-ss", f"{seek:.6f}", "-i", str(src), *_MAP_VIDEO,
            "-vf", filters, "-frames:v", "1", *options, "-update", "1", str(dst),
        ], cancel_event=cancel_event)

    if timestamp < video_duration:
        try:
            write_frame(timestamp, vf)
        except FFmpegError:
            if timestamp < tail_start:
                raise
        else:
            if dst.is_file():
                return

    # An accurate seek after the last frame timestamp yields no frame.
    window = 1
    while True:
        write_frame(tail_start, f"reverse,{vf}")
        if dst.is_file():
            return
        if tail_start == 0:
            raise FFmpegError("No video frame at the requested time")
        window *= 2
        tail_start = max(0, video_duration - window)


def render_clip(
    src: Path,
    in_point: float,
    duration: float,
    lut_path: Path | None,
    dst: Path,
    *,
    dimensions: tuple[int, int],
    video_duration: float,
    intensity: float,
    adjustments: dict | None,
    mute_audio: bool = False,
    preview: bool = False,
    brand: str | None = None,
    cancel_event: Event | None = None,
    on_progress: Callable[[int], None] | None = None,
) -> None:
    vf = build_video_filter(lut_path, intensity, adjustments, *dimensions)
    encoding = (
        ["-crf", "23", "-preset", "fast"] if preview else
        ["-profile:v", "high", "-crf", "18", "-preset", "slow"]
    )
    audio_output = ["-an"] if mute_audio else ["-c:a", "aac", "-b:a", "96k" if preview else "128k"]
    stream_map = _MAP_VIDEO if mute_audio else _MAP_MEDIA
    seek = ["-ss", f"{in_point:.6f}", "-i", str(src)]
    encode_duration = max(duration, 0.000001)
    output = [
        "-t", f"{encode_duration:.6f}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        *encoding, *audio_output, "-write_tmcd", "0",
    ]
    if brand:
        output.extend(["-brand", brand])
    output.extend(["-movflags", "+faststart", str(dst)])

    def encode(command: list[str]) -> None:
        if on_progress is None:
            _run([*_FFMPEG, *command], cancel_event=cancel_event)
        else:
            _run_with_progress(command, encode_duration, on_progress, cancel_event)

    encode([*seek, *stream_map, "-vf", vf, *output])

    if _run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=index", "-of", "csv=p=0", str(dst),
    ], cancel_event=cancel_event).strip():
        return

    # A cut between frame timestamps can leave a file with only audio or no streams.
    with tempfile.TemporaryDirectory(dir=dst.parent) as directory:
        still = Path(directory) / "frame.png"
        render_image(
            src, in_point, lut_path, still, intensity=intensity, adjustments=adjustments,
            video_duration=video_duration, dimensions=dimensions, cancel_event=cancel_event,
        )
        fallback_audio_map = [] if mute_audio else ["-map", "1:a:0?"]
        encode(["-loop", "1", "-i", str(still), *seek, *_MAP_VIDEO, *fallback_audio_map, *output])


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def compute_color_matrix(adj: dict) -> tuple[float, ...] | None:
    if all(abs(adj.get(key, 0)) <= 1e-3 for key in ("temperature", "tint", "saturation")):
        return None

    lr, lg, lb = 0.2126, 0.7152, 0.0722
    t = _clamp(adj.get("temperature", 0) / 100.0, -1.0, 1.0)
    m = _clamp(adj.get("tint", 0) / 100.0, -1.0, 1.0)
    gr = 2.0 ** (0.35 * t + 0.12 * m)
    gg = 2.0 ** (-0.24 * m)
    gb = 2.0 ** (-0.35 * t + 0.12 * m)
    luma_norm = lr * gr + lg * gg + lb * gb
    gains = (gr / luma_norm, gg / luma_norm, gb / luma_norm)

    s = _clamp(1.0 + adj.get("saturation", 0) / 100.0, 0.0, 2.0)
    r, g, b = lr * (1 - s), lg * (1 - s), lb * (1 - s)
    saturation = ((r + s, g, b), (r, g + s, b), (r, g, b + s))
    return tuple(
        round(_clamp(coefficient * gain, -2.0, 2.0), 6)
        for row in saturation
        for coefficient, gain in zip(row, gains)
    )


def _lut3d_filter(lut_path: Path) -> str:
    """Escape the LUT path for both the filter options and the graph parser."""

    def escape(value: str, special: str) -> str:
        return "".join("\\" + char if char in special else char for char in value)

    option = escape(str(lut_path.resolve()), "\\':")
    return "lut3d=file=" + escape(option, "\\'[],;")


def _build_tone_curve(adj: dict) -> str | None:
    """根据高光/阴影/白色/黑色四个分区参数构造 curves 滤镜。

    每个参数为 -100..100（0 为中性）。通过 5 个控制点近似 Lightroom 风格的分区色调：
      黑色 → 影响最暗端，阴影 → 暗部，高光 → 亮部，白色 → 最亮端。
    最终强制单调不减，避免色调反转。
    """
    h = _clamp(adj.get("highlights", 0) / 100.0, -1.0, 1.0)
    s = _clamp(adj.get("shadows", 0) / 100.0, -1.0, 1.0)
    w = _clamp(adj.get("whites", 0) / 100.0, -1.0, 1.0)
    b = _clamp(adj.get("blacks", 0) / 100.0, -1.0, 1.0)
    if all(abs(v) < 1e-3 for v in (h, s, w, b)):
        return None

    xs = [0.0, 0.25, 0.5, 0.75, 1.0]
    ys = [
        0.00 + b * 0.10,
        0.25 + s * 0.15 + b * 0.10,
        0.50 + s * 0.05 + h * 0.05,
        0.75 + h * 0.15 + w * 0.10,
        1.00 + w * 0.10,
    ]

    pts = []
    prev = -1.0
    for x, y in zip(xs, ys):
        y = _clamp(y, 0.0, 1.0)
        if y < prev:  # 保证曲线单调不减
            y = prev
        prev = y
        pts.append(f"{x:g}/{y:.4f}")
    return "curves=all='" + " ".join(pts) + "'"


def _tone_filters(adj: dict | None) -> list[str]:
    """把调整字典转为 FFmpeg 滤镜片段（色彩矩阵 → 曝光 → 对比度 → 分区曲线）。"""
    if not adj:
        return []
    parts: list[str] = []

    matrix = compute_color_matrix(adj)
    if matrix is not None:
        channels = ("rr", "rg", "rb", "gr", "gg", "gb", "br", "bg", "bb")
        options = ":".join(f"{channel}={value:.6f}" for channel, value in zip(channels, matrix))
        parts.extend(("format=rgb24", f"colorchannelmixer={options}"))

    # 曝光：滑块 ±100 映射到 ±2 EV（exposure 滤镜以光圈级 stops 为单位）
    ev = _clamp(adj.get("exposure", 0) / 100.0 * 2.0, -3.0, 3.0)
    if abs(ev) > 1e-3:
        parts.append(f"exposure=exposure={ev:.4f}")

    # 对比度：滑块 ±100 映射到 eq contrast 0..2（1.0 为中性）
    contrast = _clamp(1.0 + adj.get("contrast", 0) / 100.0, 0.0, 2.0)
    if abs(contrast - 1.0) > 1e-3:
        parts.append(f"eq=contrast={contrast:.4f}")

    curve = _build_tone_curve(adj)
    if curve:
        parts.append(curve)

    return parts


def build_video_filter(
    lut_path: Path | None,
    intensity: float,
    adjustments: dict | None,
    scale_w: int | None,
    scale_h: int | None,
) -> str:
    """构造完整 -vf 字符串：LUT（按强度混合） → 色调调整 → 可选缩放。

    强度 1.0 直接套 LUT；0 < 强度 < 1 用 split+blend 与原图混合；强度 0 或无 LUT 时跳过 LUT。
    """
    intensity = _clamp(float(intensity), 0.0, 1.0)

    post = _tone_filters(adjustments)
    if scale_w and scale_h:
        post.append(f"scale={scale_w}:{scale_h}")
    post_str = ("," + ",".join(post)) if post else ""

    # 不套 LUT（无 LUT 或强度为 0）
    if lut_path is None or intensity <= 1e-4:
        return ",".join(post) if post else "null"

    lut = _lut3d_filter(lut_path)

    # 完全套用
    if intensity >= 1.0 - 1e-4:
        return lut + post_str

    # 部分强度：原图与套 LUT 后的画面按 opacity 混合
    #   out = original*(1-i) + luted*i
    graph = (
        "split=2[tn0][tn1];"
        f"[tn1]{lut}[tn1l];"
        f"[tn1l][tn0]blend=all_mode=normal:all_opacity={intensity:.4f}"
    )
    return graph + post_str

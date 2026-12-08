"""FFmpeg-based implementation of AnyVid profile 1."""

import asyncio
import json
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


AUDIO_BITRATE_BPS = 20_000
DEFAULT_TARGET_KIB_PER_30_SECONDS = 800
MAX_OUTPUT_BYTES = 48 * 1024 * 1024
MIN_VIDEO_BITRATE_BPS = 45_000
MAX_VIDEO_BITRATE_BPS = 2_500_000
MAX_MOTION_ANALYSIS_SECONDS = 120
MOTION_FRAME_SIZE = 96
SCALE_FILTER = (
    "scale=w='min(640,iw)':h='min(640,ih)':"
    "force_original_aspect_ratio=decrease:force_divisible_by=2"
)


class EncodingError(RuntimeError):
    """Raised when probing or encoding a video fails."""


@dataclass(frozen=True)
class VideoInfo:
    duration_seconds: float
    width: int
    height: int
    has_audio: bool
    size_bytes: int


@dataclass(frozen=True)
class BitratePlan:
    target_bytes: int
    video_bitrate_bps: int
    motion_score: Optional[float]
    motion_multiplier: float


def motion_multiplier(score: Optional[float]) -> float:
    """Return a deliberately modest size allowance for more active footage."""
    if score is None:
        return 1.0
    if score < 0.015:
        return 0.90
    if score < 0.04:
        return 0.98
    if score < 0.08:
        return 1.05
    if score < 0.14:
        return 1.12
    return 1.20


def calculate_bitrate_plan(
    duration_seconds: float,
    has_audio: bool,
    motion_score: Optional[float] = None,
    target_kib_per_30_seconds: int = DEFAULT_TARGET_KIB_PER_30_SECONDS,
) -> BitratePlan:
    """Estimate a two-pass video bitrate from a target output size.

    The default target is 800 KiB per 30 seconds. Audio and container overhead
    are reserved before assigning the remaining bitrate to the video stream.
    """
    duration = max(float(duration_seconds), 0.25)
    multiplier = motion_multiplier(motion_score)
    target_bytes = int(
        target_kib_per_30_seconds * 1024 * (duration / 30.0) * multiplier
    )
    target_bytes = min(max(target_bytes, 8 * 1024), MAX_OUTPUT_BYTES)

    total_bitrate_bps = (target_bytes * 8.0) / duration
    audio_bitrate_bps = AUDIO_BITRATE_BPS if has_audio else 0
    video_bitrate_bps = int(total_bitrate_bps * 0.97 - audio_bitrate_bps)
    video_bitrate_bps = max(MIN_VIDEO_BITRATE_BPS, video_bitrate_bps)
    video_bitrate_bps = min(MAX_VIDEO_BITRATE_BPS, video_bitrate_bps)

    return BitratePlan(
        target_bytes=target_bytes,
        video_bitrate_bps=video_bitrate_bps,
        motion_score=motion_score,
        motion_multiplier=multiplier,
    )


async def _run_process(
    *command: str,
    timeout_seconds: int = 300,
    capture_stdout: bool = True,
) -> tuple[bytes, bytes]:
    process = await asyncio.create_subprocess_exec(
        *[str(part) for part in command],
        stdout=asyncio.subprocess.PIPE if capture_stdout else asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(), timeout=timeout_seconds
        )
    except asyncio.TimeoutError as exc:
        process.kill()
        await process.communicate()
        raise EncodingError(
            f"فرایند FFmpeg پس از {timeout_seconds} ثانیه متوقف شد."
        ) from exc

    if process.returncode != 0:
        details = stderr.decode("utf-8", errors="replace").strip()
        raise EncodingError(details[-2500:] or "اجرای FFmpeg ناموفق بود.")
    return stdout or b"", stderr or b""


async def probe_video(input_path: str, ffprobe_path: str = "ffprobe") -> VideoInfo:
    stdout, _ = await _run_process(
        ffprobe_path,
        "-v", "error",
        "-show_entries",
        "format=duration,size:stream=codec_type,width,height",
        "-of", "json",
        input_path,
        timeout_seconds=60,
    )
    try:
        data = json.loads(stdout.decode("utf-8"))
        streams = data.get("streams", [])
        video_stream = next(
            stream for stream in streams if stream.get("codec_type") == "video"
        )
        audio_streams = [
            stream for stream in streams if stream.get("codec_type") == "audio"
        ]
        duration = float(data.get("format", {}).get("duration") or 0)
        width = int(video_stream.get("width") or 0)
        height = int(video_stream.get("height") or 0)
        size_bytes = int(data.get("format", {}).get("size") or 0)
    except (ValueError, TypeError, KeyError, StopIteration, json.JSONDecodeError) as exc:
        raise EncodingError("اطلاعات ویدئو قابل خواندن نیست یا ویدئو تصویر ندارد.") from exc

    if duration <= 0 or width <= 0 or height <= 0:
        raise EncodingError("مدت‌زمان یا ابعاد ویدئو معتبر نیست.")

    return VideoInfo(
        duration_seconds=duration,
        width=width,
        height=height,
        has_audio=bool(audio_streams),
        size_bytes=size_bytes,
    )


async def analyze_motion(
    input_path: str,
    ffmpeg_path: str = "ffmpeg",
    duration_seconds: float = MAX_MOTION_ANALYSIS_SECONDS,
) -> Optional[float]:
    """Estimate frame-to-frame motion from up to 120 low-resolution samples.

    This is a lightweight heuristic, not a perceptual quality metric. It is
    used only to adjust the target size modestly, never to upscale the source.
    """
    sample_duration = max(1, min(int(duration_seconds), MAX_MOTION_ANALYSIS_SECONDS))
    frame_size = MOTION_FRAME_SIZE * MOTION_FRAME_SIZE
    filter_chain = (
        "fps=1,"
        f"scale={MOTION_FRAME_SIZE}:{MOTION_FRAME_SIZE}:"
        "force_original_aspect_ratio=decrease:force_divisible_by=2,"
        f"pad={MOTION_FRAME_SIZE}:{MOTION_FRAME_SIZE}:(ow-iw)/2:(oh-ih)/2,"
        "setsar=1,format=gray"
    )
    try:
        stdout, _ = await _run_process(
            ffmpeg_path,
            "-hide_banner", "-loglevel", "error", "-nostdin",
            "-i", input_path,
            "-t", str(sample_duration),
            "-an", "-sn", "-dn",
            "-vf", filter_chain,
            "-frames:v", str(sample_duration),
            "-f", "rawvideo",
            "-pix_fmt", "gray",
            "pipe:1",
            timeout_seconds=120,
        )
    except EncodingError:
        return None

    usable_length = (len(stdout) // frame_size) * frame_size
    frame_count = usable_length // frame_size
    if frame_count < 2:
        return None

    frames = [
        memoryview(stdout)[index * frame_size:(index + 1) * frame_size]
        for index in range(frame_count)
    ]
    total_difference = 0
    total_pixels = 0
    for previous, current in zip(frames, frames[1:]):
        total_difference += sum(
            abs(a - b) for a, b in zip(previous, current)
        )
        total_pixels += frame_size

    if total_pixels == 0:
        return None
    return total_difference / (total_pixels * 255.0)


async def encode_profile1(
    input_path: str,
    output_path: str,
    ffmpeg_path: str = "ffmpeg",
    ffprobe_path: str = "ffprobe",
    target_kib_per_30_seconds: int = DEFAULT_TARGET_KIB_PER_30_SECONDS,
    use_two_pass: bool = True,
) -> tuple[VideoInfo, BitratePlan]:
    """Encode profile 1 as H.264 + Opus (20 kbps) in an MP4 container."""
    info = await probe_video(input_path, ffprobe_path=ffprobe_path)
    score = await analyze_motion(
        input_path,
        ffmpeg_path=ffmpeg_path,
        duration_seconds=info.duration_seconds,
    )
    plan = calculate_bitrate_plan(
        info.duration_seconds,
        info.has_audio,
        score,
        target_kib_per_30_seconds,
    )

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    passlog = str(output.with_suffix(".x264-pass"))
    video_bitrate_kbps = max(45, int(math.ceil(plan.video_bitrate_bps / 1000)))
    common = [
        ffmpeg_path,
        "-y",
        "-hide_banner",
        "-loglevel", "error",
        "-nostdin",
        "-i", input_path,
        "-map", "0:v:0",
        "-vf", SCALE_FILTER,
        "-c:v", "libx264",
        "-preset", "medium",
        "-b:v", f"{video_bitrate_kbps}k",
        "-pix_fmt", "yuv420p",
        "-threads", "0",
    ]

    if use_two_pass:
        await _run_process(
            *common,
            "-an",
            "-pass", "1",
            "-passlogfile", passlog,
            "-f", "null",
            os.devnull,
            timeout_seconds=1800,
            capture_stdout=False,
        )
        second_pass = common + [
            "-map", "0:a:0?",
            "-c:a", "libopus",
            "-b:a", "20k",
            "-vbr", "off",
            "-application", "audio",
            "-tag:a", "Opus",
            "-pass", "2",
            "-passlogfile", passlog,
            "-map_metadata", "0",
            "-sn", "-dn",
            "-movflags", "+faststart",
            "-metadata", "encoding_tool=AnyVid",
            "-f", "mp4",
            output_path,
        ]
        await _run_process(*second_pass, timeout_seconds=1800, capture_stdout=False)
    else:
        single_pass = common + [
            "-map", "0:a:0?",
            "-c:a", "libopus",
            "-b:a", "20k",
            "-vbr", "off",
            "-application", "audio",
            "-tag:a", "Opus",
            "-map_metadata", "0",
            "-sn", "-dn",
            "-movflags", "+faststart",
            "-metadata", "encoding_tool=AnyVid",
            "-f", "mp4",
            output_path,
        ]
        await _run_process(*single_pass, timeout_seconds=1800, capture_stdout=False)

    if not output.exists() or output.stat().st_size == 0:
        raise EncodingError("FFmpeg تمام شد اما فایل خروجی ساخته نشد.")
    if output.stat().st_size > MAX_OUTPUT_BYTES:
        raise EncodingError(
            "حجم خروجی از سقف ۴۸ مگابایت بیشتر شد؛ این ویدئو برای ارسال مستقیم "
            "با محدودیت فعلی ربات بیش از حد طولانی است."
        )

    # Verify the output container and streams before handing it to Telegram.
    result_info = await probe_video(output_path, ffprobe_path=ffprobe_path)
    if result_info.has_audio and info.has_audio is False:
        raise EncodingError("بررسی خروجی ناموفق بود: صدای غیرمنتظره در فایل دیده شد.")

    return info, plan

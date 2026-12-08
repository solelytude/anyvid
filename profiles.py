"""Encoding profile definitions for AnyVid."""

from dataclasses import dataclass


@dataclass(frozen=True)
class EncodingProfile:
    profile_id: int
    name: str
    max_dimension: int
    audio_bitrate_kbps: int
    target_kib_per_30_seconds: int


PROFILE_1 = EncodingProfile(
    profile_id=1,
    name="فشرده‌سازی بسیار شدید",
    max_dimension=640,  # 360p landscape equivalent; portrait is 360x640.
    audio_bitrate_kbps=20,
    target_kib_per_30_seconds=800,
)

PROFILES = {1: PROFILE_1}
DEFAULT_PROFILE_ID = 1

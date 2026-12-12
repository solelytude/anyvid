"""Encoding profile definitions for AnyVid."""

from dataclasses import dataclass


@dataclass(frozen=True)
class EncodingProfile:
    profile_id: int
    name: str
    max_dimension: int
    audio_bitrate_kbps: int
    target_kib_per_30_seconds: int
    use_two_pass: bool


# Both profiles intentionally share every encoding setting. Only the pass
# strategy differs, so their output can be compared fairly.
PROFILE_1 = EncodingProfile(
    profile_id=1,
    name="فشرده‌سازی بسیار شدید — تک‌گذره",
    max_dimension=640,  # 360p landscape equivalent; portrait is 360x640.
    audio_bitrate_kbps=20,
    target_kib_per_30_seconds=800,
    use_two_pass=False,
)

PROFILE_2 = EncodingProfile(
    profile_id=2,
    name="فشرده‌سازی بسیار شدید — دوگذره",
    max_dimension=640,
    audio_bitrate_kbps=20,
    target_kib_per_30_seconds=800,
    use_two_pass=True,
)

PROFILES = {
    PROFILE_1.profile_id: PROFILE_1,
    PROFILE_2.profile_id: PROFILE_2,
}
DEFAULT_PROFILE_ID = 1

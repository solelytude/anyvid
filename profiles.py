"""Encoding profile definitions for AnyVid."""
from dataclasses import dataclass


@dataclass(frozen=True)
class EncodingProfile:
    profile_id: int
    name: str
    description: str
    max_dimension: int
    audio_bitrate_kbps: int
    target_kib_per_30_seconds: int
    use_two_pass: bool
    video_codec: str = "x264"
    video_bitrate_kbps: int | None = None
    preset: str = "medium"


# The internal profile IDs are retained for saved defaults and backwards compatibility.
# The user-facing compression levels run in reverse: Level 5 is the strongest compression.
PROFILE_1 = EncodingProfile(1, "Level 5", "240p · Maximum compression · Two-pass · x265", 426, 20, 560, True, video_codec="x265")
PROFILE_2 = EncodingProfile(2, "Level 4", "360p · High compression · Single-pass · x265", 640, 20, 800, False, video_codec="x265")
PROFILE_3 = EncodingProfile(3, "Level 3", "360p · High compression · Auto bitrate reduced by 30%", 640, 20, 840, False)
PROFILE_4 = EncodingProfile(4, "Level 2", "480p · Auto bitrate reduced by 30% · Opus 20 kbps", 854, 20, 1260, False)
PROFILE_5 = EncodingProfile(5, "Level 1", "540p · Auto bitrate reduced by 30% · x265 · Opus 20 kbps", 960, 20, 1820, False, video_codec="x265")

PROFILES = {p.profile_id: p for p in (PROFILE_1, PROFILE_2, PROFILE_3, PROFILE_4, PROFILE_5)}
DEFAULT_PROFILE_ID = 2


CUSTOM_PROFILE_ID = 0


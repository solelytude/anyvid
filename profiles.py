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


# The internal profile IDs are retained for saved defaults and backwards compatibility.
# The user-facing compression levels run in reverse: Level 5 is the strongest compression.
PROFILE_1 = EncodingProfile(1, "Level 5", "360p · Maximum compression · Single-pass", 640, 20, 800, False)
PROFILE_2 = EncodingProfile(2, "Level 4", "360p · Maximum compression · Two-pass", 640, 20, 800, True)
PROFILE_3 = EncodingProfile(3, "Level 3", "480p · High compression", 854, 20, 1200, False)
PROFILE_4 = EncodingProfile(4, "Level 2", "480p · Balanced compression", 854, 40, 1800, False)
PROFILE_5 = EncodingProfile(5, "Level 1", "540p · Quality-focused", 960, 40, 2600, False)

PROFILES = {p.profile_id: p for p in (PROFILE_1, PROFILE_2, PROFILE_3, PROFILE_4, PROFILE_5)}
DEFAULT_PROFILE_ID = 1

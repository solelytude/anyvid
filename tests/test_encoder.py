import unittest

from encoder import (
    AUDIO_BITRATE_BPS,
    calculate_bitrate_plan,
    motion_multiplier,
)


class ProfileOnePlanningTests(unittest.TestCase):
    def test_default_target_is_approximately_800_kib_for_30_seconds(self):
        plan = calculate_bitrate_plan(30, has_audio=True, motion_score=0.05)
        self.assertEqual(plan.target_bytes, 800 * 1024)
        self.assertGreater(plan.video_bitrate_bps, 150_000)
        self.assertLess(plan.video_bitrate_bps, 220_000)

    def test_audio_reservation_reduces_video_bitrate(self):
        with_audio = calculate_bitrate_plan(30, has_audio=True, motion_score=0.05)
        without_audio = calculate_bitrate_plan(30, has_audio=False, motion_score=0.05)
        self.assertEqual(AUDIO_BITRATE_BPS, 20_000)
        self.assertGreater(without_audio.video_bitrate_bps, with_audio.video_bitrate_bps)

    def test_motion_increases_target_size_only_modestly(self):
        still = calculate_bitrate_plan(30, True, motion_score=0.01)
        active = calculate_bitrate_plan(30, True, motion_score=0.20)
        self.assertLess(still.target_bytes, active.target_bytes)
        self.assertLessEqual(active.motion_multiplier, 1.20)

    def test_missing_motion_score_uses_neutral_multiplier(self):
        plan = calculate_bitrate_plan(60, True, motion_score=None)
        self.assertEqual(plan.motion_multiplier, 1.0)

    def test_target_size_scales_with_duration(self):
        short = calculate_bitrate_plan(30, True, motion_score=0.05)
        long = calculate_bitrate_plan(60, True, motion_score=0.05)
        self.assertEqual(long.target_bytes, short.target_bytes * 2)

    def test_motion_multiplier_boundaries(self):
        self.assertEqual(motion_multiplier(None), 1.0)
        self.assertEqual(motion_multiplier(0.01), 0.90)
        self.assertEqual(motion_multiplier(0.05), 1.05)
        self.assertEqual(motion_multiplier(0.20), 1.20)


if __name__ == "__main__":
    unittest.main()

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from encoder import (
    AUDIO_BITRATE_BPS,
    calculate_bitrate_plan,
    encode_profile,
    motion_multiplier,
    probe_video,
)
from profiles import DEFAULT_PROFILE_ID, PROFILE_1, PROFILE_2, PROFILES


class ProfileConfigurationTests(unittest.TestCase):
    def test_profile_one_is_single_pass_and_default(self):
        self.assertEqual(DEFAULT_PROFILE_ID, 1)
        self.assertFalse(PROFILE_1.use_two_pass)

    def test_profile_two_is_two_pass(self):
        self.assertTrue(PROFILE_2.use_two_pass)

    def test_profiles_differ_only_by_pass_strategy(self):
        self.assertEqual(PROFILE_1.max_dimension, PROFILE_2.max_dimension)
        self.assertEqual(PROFILE_1.audio_bitrate_kbps, PROFILE_2.audio_bitrate_kbps)
        self.assertEqual(
            PROFILE_1.target_kib_per_30_seconds,
            PROFILE_2.target_kib_per_30_seconds,
        )
        self.assertNotEqual(PROFILE_1.use_two_pass, PROFILE_2.use_two_pass)
        self.assertEqual(set(PROFILES), {1, 2})


class BitratePlanningTests(unittest.TestCase):
    def test_default_target_is_approximately_800_kib_for_30_seconds(self):
        plan = calculate_bitrate_plan(30, has_audio=True, motion_score=None)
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


class ProfileEncodingIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def create_test_video(self, folder: Path) -> Path:
        source = folder / "source.mp4"
        process = await asyncio.create_subprocess_exec(
            "ffmpeg",
            "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=426x240:rate=24",
            "-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=48000",
            "-t", "3",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest",
            str(source),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await process.communicate()
        self.assertEqual(
            process.returncode,
            0,
            stderr.decode("utf-8", errors="replace"),
        )
        return source

    async def assert_encoded_output(self, output: Path):
        result = await probe_video(str(output))
        self.assertEqual((result.width, result.height), (426, 240))
        self.assertTrue(result.has_audio)
        self.assertGreater(output.stat().st_size, 0)

        inspect = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error",
            "-show_entries", "stream=codec_name",
            "-of", "json", str(output),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        inspect_stdout, inspect_stderr = await inspect.communicate()
        self.assertEqual(
            inspect.returncode,
            0,
            inspect_stderr.decode("utf-8", errors="replace"),
        )
        codecs = {
            stream["codec_name"]
            for stream in json.loads(inspect_stdout.decode("utf-8"))["streams"]
        }
        self.assertIn("h264", codecs)
        self.assertIn("opus", codecs)

    async def test_profile_one_single_pass_h264_opus_does_not_upscale(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            folder = Path(temporary_dir)
            source = await self.create_test_video(folder)
            output = folder / "profile1_single.mp4"

            await encode_profile(str(source), str(output), use_two_pass=False)
            await self.assert_encoded_output(output)

    async def test_profile_two_two_pass_h264_opus_does_not_upscale(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            folder = Path(temporary_dir)
            source = await self.create_test_video(folder)
            output = folder / "profile2_two.mp4"

            await encode_profile(str(source), str(output), use_two_pass=True)
            await self.assert_encoded_output(output)


if __name__ == "__main__":
    unittest.main()

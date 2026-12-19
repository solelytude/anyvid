import asyncio
import tempfile
import unittest
from unittest.mock import patch

import encoder
from encoder import EncodingError
from pathlib import Path

from encoder import calculate_bitrate_plan, encode_profile, motion_multiplier, passthrough_video, probe_video
from profiles import DEFAULT_PROFILE_ID, PROFILE_1, PROFILE_2, PROFILE_3, PROFILE_4, PROFILE_5, PROFILES


class ProfileConfigurationTests(unittest.TestCase):
    def test_default_and_pass_modes(self):
        self.assertEqual(DEFAULT_PROFILE_ID, 2)
        self.assertTrue(PROFILE_1.use_two_pass)
        self.assertFalse(PROFILE_2.use_two_pass)

    def test_all_five_profiles_are_registered(self):
        self.assertEqual(set(PROFILES), {1, 2, 3, 4, 5})

    def test_levels_four_and_five_configuration(self):
        self.assertEqual(PROFILE_2.name, "Level 4")
        self.assertEqual(PROFILE_2.max_dimension, 640)
        self.assertEqual(PROFILE_2.audio_bitrate_kbps, 20)
        self.assertEqual(PROFILE_2.target_kib_per_30_seconds, 800)
        self.assertFalse(PROFILE_2.use_two_pass)
        self.assertEqual(PROFILE_1.name, "Level 5")
        self.assertEqual(PROFILE_1.max_dimension, 426)
        self.assertEqual(PROFILE_1.audio_bitrate_kbps, 20)
        self.assertEqual(PROFILE_1.target_kib_per_30_seconds, 560)
        self.assertTrue(PROFILE_1.use_two_pass)

    def test_profile_tiers(self):
        self.assertEqual([PROFILE_1.max_dimension, PROFILE_3.max_dimension,
                          PROFILE_4.max_dimension, PROFILE_5.max_dimension],
                         [426, 640, 854, 960])
        self.assertLess(PROFILE_1.target_kib_per_30_seconds, PROFILE_2.target_kib_per_30_seconds)
        self.assertEqual(PROFILE_1.target_kib_per_30_seconds, int(PROFILE_2.target_kib_per_30_seconds * 0.7))
        self.assertEqual([p.audio_bitrate_kbps for p in PROFILES.values()], [20, 20, 20, 20, 20])


class BitratePlanningTests(unittest.TestCase):
    def test_default_target(self):
        plan = calculate_bitrate_plan(30, True)
        self.assertEqual(plan.target_bytes, 800 * 1024)
        self.assertGreater(plan.video_bitrate_bps, 150000)
        self.assertLess(plan.video_bitrate_bps, 220000)

    def test_audio_reservation(self):
        low = calculate_bitrate_plan(30, True, None, 1800, 20)
        high = calculate_bitrate_plan(30, True, None, 1800, 40)
        silent = calculate_bitrate_plan(30, False, None, 1800, 20)
        self.assertGreater(low.video_bitrate_bps, high.video_bitrate_bps)
        self.assertGreater(silent.video_bitrate_bps, low.video_bitrate_bps)

    def test_motion_adjustment(self):
        self.assertEqual(motion_multiplier(None), 1.0)
        self.assertEqual(motion_multiplier(0.01), 0.90)
        self.assertEqual(motion_multiplier(0.05), 1.05)
        self.assertEqual(motion_multiplier(0.20), 1.20)
        self.assertLess(calculate_bitrate_plan(30, True, 0.01).target_bytes,
                        calculate_bitrate_plan(30, True, 0.20).target_bytes)

    def test_target_scales_with_duration(self):
        self.assertEqual(calculate_bitrate_plan(60, True, 0.05).target_bytes,
                         2 * calculate_bitrate_plan(30, True, 0.05).target_bytes)


class ProfileEncodingIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def create_test_video(self, folder):
        source = folder / "source.mp4"
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=24",
            "-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=48000",
            "-t", "3", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-b:v", "700k", "-c:a", "aac", "-b:a", "64k", "-shortest",
            str(source), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        _, stderr = await process.communicate()
        self.assertEqual(process.returncode, 0, stderr.decode("utf-8", errors="replace"))
        return source

    async def test_each_profile_encodes_with_expected_limits_and_codecs(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = await self.create_test_video(folder)
            for profile in PROFILES.values():
                output = folder / f"profile{profile.profile_id}.mp4"
                source_info, output_info, _ = await encode_profile(
                    str(source), str(output),
                    target_kib_per_30_seconds=profile.target_kib_per_30_seconds,
                    use_two_pass=profile.use_two_pass,
                    max_dimension=profile.max_dimension,
                    audio_bitrate_kbps=profile.audio_bitrate_kbps,
                    include_audio=True)
                self.assertEqual((source_info.width, source_info.height), (1280, 720))
                self.assertLessEqual(max(output_info.width, output_info.height), profile.max_dimension)
                self.assertEqual(output_info.video_codec, "h264")
                self.assertEqual(output_info.audio_codec, "opus")
                self.assertTrue(output_info.has_audio)
                self.assertGreater(output_info.size_bytes, 0)

    async def test_custom_x265_encoding_supports_selected_bitrate_preset_and_two_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = await self.create_test_video(folder)
            for two_pass in (False, True):
                output = folder / f"custom-x265-{two_pass}.mp4"
                _, output_info, plan = await encode_profile(
                    str(source), str(output), use_two_pass=two_pass,
                    max_dimension=426, audio_bitrate_kbps=40,
                    video_codec="x265", video_bitrate_kbps=150,
                    preset="fast", include_audio=True)
                self.assertEqual(output_info.video_codec, "hevc")
                self.assertLessEqual(max(output_info.width, output_info.height), 426)
                self.assertEqual(output_info.audio_codec, "opus")
                self.assertEqual(plan.video_bitrate_bps, 150000)
                self.assertEqual(plan.used_two_pass, two_pass)

    async def test_two_pass_failure_retries_single_pass_with_same_encoder_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = await self.create_test_video(folder)
            output = folder / "fallback.mp4"
            original_run = encoder._run_process
            failed = False
            commands = []

            async def fail_first_pass(*command, **kwargs):
                nonlocal failed
                commands.append(tuple(str(part) for part in command))
                if "-pass" in command and not failed:
                    failed = True
                    raise EncodingError("synthetic two-pass failure")
                return await original_run(*command, **kwargs)

            with patch("encoder._run_process", side_effect=fail_first_pass):
                _, output_info, plan = await encode_profile(
                    str(source), str(output), use_two_pass=True,
                    max_dimension=426, audio_bitrate_kbps=20,
                    video_codec="x264", video_bitrate_kbps=150,
                    preset="fast", include_audio=True)
            self.assertTrue(failed)
            self.assertEqual(output_info.video_codec, "h264")
            self.assertFalse(plan.used_two_pass)
            self.assertTrue(any("-pass" in command for command in commands))
            self.assertTrue(any("-pass" not in command and "libx264" in command
                                and "150k" in command and "fast" in command
                                for command in commands))

    async def test_passthrough_copies_video_and_converts_audio_to_opus(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = await self.create_test_video(folder)
            output = folder / "passthrough.mp4"
            source_info, output_info, plan = await passthrough_video(
                str(source), str(output), audio_bitrate_kbps=20)
            self.assertEqual(output_info.video_codec, source_info.video_codec)
            self.assertEqual((output_info.width, output_info.height),
                             (source_info.width, source_info.height))
            self.assertEqual(output_info.audio_codec, "opus")
            self.assertTrue(output_info.has_audio)
            self.assertFalse(plan.used_two_pass)
            self.assertGreater(output_info.size_bytes, 0)

    async def test_silent_mode_removes_audio_stream(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = await self.create_test_video(folder)
            output = folder / "silent.mp4"
            _, output_info, _ = await encode_profile(
                str(source), str(output), target_kib_per_30_seconds=800,
                max_dimension=640, audio_bitrate_kbps=20, include_audio=False)
            self.assertFalse(output_info.has_audio)
            self.assertIsNone(output_info.audio_codec)


if __name__ == "__main__":
    unittest.main()

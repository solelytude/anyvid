import unittest

from bot import _profile_display_name, _resolve_profile, _status_text, parse_level_comment
from storage import SettingsStore
import tempfile


class ForwardCommentLevelTests(unittest.TestCase):
    def test_numeric_comments_select_the_matching_compression_level(self):
        self.assertEqual(
            [parse_level_comment(str(level)) for level in range(1, 6)],
            [5, 4, 3, 2, 1],
        )
        self.assertEqual(parse_level_comment("0"), 0)
        self.assertEqual(_profile_display_name(0), "0 Custom")

    def test_non_level_comments_are_ignored(self):
        for value in ("", "6", "Level 4", "4.0", "please use 4", "/cancel"):
            self.assertIsNone(parse_level_comment(value))

    def test_waiting_and_downloading_status_include_bold_source_size_before_cancel(self):
        for stage in ("waiting", "downloading"):
            message = _status_text(stage, 1_572_864)
            self.assertIn("<b>1.5 MB</b>", message)
            self.assertLess(message.index("<b>1.5 MB</b>"), message.index("/cancel"))


class CustomProfileResolutionTests(unittest.TestCase):
    def test_saved_custom_profile_resolves_to_x265_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            store = SettingsStore(f"{folder}/settings.sqlite3")
            store.save_custom_profile(123, {
                "codec": "x265", "bitrate": "270", "resolution": "720",
                "audio": "40", "preset": "slower", "two_pass": True,
            })
            profile = _resolve_profile(store, 123, 0)
            self.assertEqual(profile.profile_id, 0)
            self.assertEqual(profile.video_codec, "x265")
            self.assertEqual(profile.video_bitrate_kbps, 270)
            self.assertEqual(profile.max_dimension, 1280)
            self.assertEqual(profile.audio_bitrate_kbps, 40)
            self.assertEqual(profile.preset, "slower")
            self.assertTrue(profile.use_two_pass)
            store.close()

if __name__ == "__main__":
    unittest.main()

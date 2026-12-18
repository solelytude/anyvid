import unittest

from bot import (CUSTOM_LEVEL_ROWS, _custom_row_text, _profile_display_name,
                 _resolve_profile, _status_text, parse_level_comment)
from storage import SettingsStore
import tempfile


class ForwardCommentLevelTests(unittest.TestCase):
    def test_numeric_comments_select_the_matching_compression_level(self):
        self.assertEqual(
            [parse_level_comment(str(level)) for level in range(1, 6)],
            [5, 4, 3, 2, 1],
        )
        self.assertEqual(parse_level_comment("0"), 0)
        self.assertEqual(_profile_display_name(0), "Compression Level: 0 (Custum)")
        self.assertEqual(_profile_display_name(-1), "Passthrough")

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
            self.assertEqual(profile.video_bitrate_kbps, 243)
            self.assertEqual(profile.max_dimension, 1280)
            self.assertEqual(profile.audio_bitrate_kbps, 40)
            self.assertEqual(profile.preset, "slower")
            self.assertTrue(profile.use_two_pass)
            store.close()

    def test_custom_bitrate_labels_keep_original_names_but_values_are_reduced(self):
        options = dict(CUSTOM_LEVEL_ROWS["bitrate"][1])
        self.assertEqual(options, {
            "135": "~150kbps", "180": "~200kbps",
            "243": "~270kbps", "315": "~350kbps",
        })
        self.assertEqual(_custom_row_text("bitrate", {"bitrate": "243"}), "~270kbps")

if __name__ == "__main__":
    unittest.main()

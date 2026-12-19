import unittest

from bot import (CUSTOM_LEVEL_ROWS, LEVEL_EDITOR_ROWS, _caption, _caption_types_keyboard,
                 _custom_editor_keyboard, _custom_row_text, _level_editor_keyboard,
                 _options_keyboard, _help_keyboard, _remove_users_keyboard,
                 _profile_display_name, _resolve_profile, _status_text, profile_keyboard,
                 _encoding_levels_text, _approx_video_bitrate_kbps,
                 parse_level_comment, video_keyboard)
from encoder import VideoInfo
from profiles import EncodingProfile, PROFILES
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
        self.assertEqual(_resolve_profile(None, 1, -1).name, "Passthrough")
        buttons = video_keyboard("abc").inline_keyboard[1]
        self.assertEqual([button.text for button in buttons],
                         ["Passthrough", "Gif MQ", "Gif LQ", "0 (Custum)"])
        self.assertEqual(video_keyboard("abc").inline_keyboard[2][0].text, "❌ Cancel")
        self.assertEqual(
            [button.text for button in profile_keyboard().inline_keyboard[1] + profile_keyboard().inline_keyboard[2]],
            ["Gif LQ", "Gif MQ", "0 Custom", "Passthrough"],
        )

    def test_custom_editor_is_one_button_only_menu_with_save_row(self):
        from bot import CUSTOM_LEVEL_DEFAULTS
        keyboard = _custom_editor_keyboard("abc", dict(CUSTOM_LEVEL_DEFAULTS))
        self.assertEqual(len(keyboard.inline_keyboard), 7)
        self.assertEqual(
            [len(row) for row in keyboard.inline_keyboard],
            [2, 4, 5, 2, 5, 2, 2],
        )
        self.assertEqual(
            [button.text for button in keyboard.inline_keyboard[-1]],
            ["❌ Cancel", "💾 Save"],
        )
        self.assertTrue(all(button.callback_data for row in keyboard.inline_keyboard
                            for button in row))

    def test_levels_editor_is_button_only_and_has_no_max_size_control(self):
        self.assertNotIn("max_size", LEVEL_EDITOR_ROWS)
        config = {
            "codec": "x264", "bitrate": "auto", "resolution": "360",
            "audio": "20", "preset": "medium", "passes": "1",
        }
        keyboard = _level_editor_keyboard("abc", config)
        self.assertEqual(
            [button.text for button in keyboard.inline_keyboard[-1]],
            ["💾 Save Level", "⬅️ Back"],
        )
        self.assertNotIn("500 kbps", [button.text for row in keyboard.inline_keyboard for button in row])
        self.assertTrue(all(button.callback_data for row in keyboard.inline_keyboard
                            for button in row))
        self.assertFalse(any("KiB" in button.text for row in keyboard.inline_keyboard
                             for button in row))
        option_labels = [button.text for row in _options_keyboard().inline_keyboard for button in row]
        help_labels = [button.text for row in _help_keyboard().inline_keyboard for button in row]
        self.assertIn("Levels Editor", option_labels)
        self.assertIn("Captions Types", option_labels)
        self.assertNotIn("Levels Editor (Beta)", option_labels)
        self.assertNotIn("Levels Editor (Beta)", help_labels)
        self.assertEqual(option_labels[-1], "❌ Cancel")
        self.assertEqual(help_labels[-1], "⬅️ Back")

    def test_non_level_comments_are_ignored(self):
        for value in ("", "6", "Level 4", "4.0", "please use 4", "/cancel"):
            self.assertIsNone(parse_level_comment(value))

    def test_output_filename_preserves_original_base_name_and_uses_mp4(self):
        from bot import _output_filename
        self.assertEqual(_output_filename("holiday_clip.mov"), "holiday_clip.mp4")
        self.assertEqual(_output_filename("folder\\camera_take.mkv"), "camera_take.mp4")
        self.assertEqual(_output_filename(None), "video.mp4")

    def test_waiting_and_downloading_status_include_size_without_cancel_command(self):
        for stage in ("waiting", "downloading"):
            message = _status_text(stage, 1_572_864)
            self.assertIn("<b>1.5 MB</b>", message)
            self.assertNotIn("/cancel", message)


class CustomProfileResolutionTests(unittest.TestCase):
    def test_updated_predefined_profile_defaults(self):
        self.assertEqual([PROFILES[i].video_codec for i in range(1, 6)],
                         ["x265", "x265", "x264", "x264", "x265"])
        self.assertEqual([PROFILES[i].max_dimension for i in range(1, 6)],
                         [426, 640, 640, 854, 960])
        self.assertEqual([PROFILES[i].target_kib_per_30_seconds for i in range(1, 6)],
                         [560, 800, 863, 1230, 1790])
        self.assertEqual([PROFILES[i].audio_bitrate_kbps for i in range(1, 6)],
                         [20, 20, 20, 20, 20])
        self.assertEqual(
            [_approx_video_bitrate_kbps(PROFILES[i]) for i in range(1, 6)],
            [130, 190, 210, 310, 450],
        )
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

    def test_predefined_level_override_is_applied(self):
        with tempfile.TemporaryDirectory() as folder:
            store = SettingsStore(f"{folder}/settings.sqlite3")
            store.save_level_profile(123, 3, {
                "codec": "x265", "resolution": "720",
                "audio": "40", "preset": "slower", "passes": "2",
            })
            profile = _resolve_profile(store, 123, 3)
            self.assertEqual(profile.video_codec, "x265")
            self.assertEqual(profile.max_dimension, 1280)
            self.assertEqual(profile.target_kib_per_30_seconds, 863)
            self.assertEqual(profile.audio_bitrate_kbps, 40)
            self.assertEqual(profile.preset, "slower")
            self.assertTrue(profile.use_two_pass)
            store.close()

    def test_special_default_profiles_map_to_correct_processing_choices(self):
        from bot import _default_profile_choice
        with tempfile.TemporaryDirectory() as folder:
            store = SettingsStore(f"{folder}/settings.sqlite3")
            self.assertEqual(_default_profile_choice(store, 10, -1), (-1, True, "Passthrough"))
            self.assertEqual(_default_profile_choice(store, 10, -2), (1, False, "Gif LQ"))
            self.assertEqual(_default_profile_choice(store, 10, -3), (2, False, "Gif MQ"))
            self.assertEqual(_default_profile_choice(store, 10, 0), (0, True, "Compression Level: 0 (Custum)"))
            store.save_custom_profile(10, {
                "codec": "x264", "bitrate": "180", "resolution": "360",
                "audio": "20", "preset": "medium", "two_pass": False,
            })
            self.assertEqual(_default_profile_choice(store, 10, 0), (0, True, "Compression Level: 0 (Custum)"))
            store.close()

    def test_custom_level_uses_requested_default_profile_without_saving_first(self):
        from bot import CUSTOM_LEVEL_DEFAULTS
        self.assertEqual(CUSTOM_LEVEL_DEFAULTS, {
            "codec": "x265", "bitrate": "135", "resolution": "360",
            "audio": "20", "preset": "medium", "passes": "1",
        })
        profile = _resolve_profile(None, 123, 0)
        self.assertEqual(profile.video_codec, "x265")
        self.assertEqual(profile.video_bitrate_kbps, 135)
        self.assertEqual(profile.max_dimension, 640)
        self.assertEqual(profile.audio_bitrate_kbps, 20)
        self.assertEqual(profile.preset, "medium")
        self.assertFalse(profile.use_two_pass)

    def test_encoding_levels_help_uses_resolution_names_and_approximate_bitrates(self):
        with tempfile.TemporaryDirectory() as folder:
            store = SettingsStore(f"{folder}/settings.sqlite3")
            text = _encoding_levels_text(store, 123)
            self.assertIn("Resolution: 240p", text)
            self.assertIn("Resolution: 360p", text)
            self.assertIn("Video bitrate: ~130 kbps", text)
            self.assertIn("Video bitrate: ~190 kbps", text)
            self.assertIn("Preset: Medium  |  1-Pass", text)
            self.assertNotIn("Max size target:", text)
            self.assertNotIn("Encoding:", text)
            self.assertNotIn("Target-based", text)
            self.assertNotIn("640 px", text)
            self.assertIn("Video bitrate: ~150 kbps", text)
            store.close()

    def test_approximate_bitrate_respects_fixed_and_target_based_profiles(self):
        with tempfile.TemporaryDirectory() as folder:
            store = SettingsStore(f"{folder}/settings.sqlite3")
            self.assertEqual(_approx_video_bitrate_kbps(_resolve_profile(store, 1, 1)), 130)
            store.save_level_profile(1, 1, {
                "codec": "x265", "bitrate": "400", "resolution": "240",
                "audio": "20", "preset": "medium", "passes": "1",
            })
            self.assertEqual(_approx_video_bitrate_kbps(_resolve_profile(store, 1, 1)), 400)
            store.close()

    def test_custom_bitrate_labels_keep_original_names_but_values_are_reduced(self):
        options = dict(CUSTOM_LEVEL_ROWS["bitrate"][1])
        self.assertEqual(options, {
            "135": "~150kbps", "180": "~200kbps",
            "243": "~270kbps", "315": "~350kbps",
        })
        self.assertEqual(_custom_row_text("bitrate", {"bitrate": "243"}), "~270kbps")
        self.assertEqual(_custom_row_text("codec", {"codec": "x265"}), "x265")


    def test_passthrough_caption_omits_resolution_and_video_bitrate(self):
        profile = EncodingProfile(-1, "Passthrough", "copy", 0, 20, 0, False)
        source = VideoInfo(3.0, 1280, 720, True, 100000, "h264", 500000, "aac", 64000)
        output = VideoInfo(3.0, 1280, 720, True, 100000, "h264", 500000, "opus", 20000)
        caption = _caption(profile, source, output, "Passthrough")
        self.assertIn("Resolution:", caption)
        self.assertIn("Video:", caption)
        self.assertNotIn("Video bitrate:", caption)
        self.assertNotIn("kbps", caption)
        self.assertTrue(caption.startswith("<code>Passthrough  |  h264"))
        self.assertTrue(caption.endswith("</code>"))
        self.assertNotIn("<pre>", caption)
        self.assertEqual(caption.count("<code>"), 5)
        self.assertIn("Audio:", caption)
        self.assertIn("Size:", caption)

    def test_remove_users_keyboard_has_one_button_per_non_admin_user(self):
        with tempfile.TemporaryDirectory() as folder:
            store = SettingsStore(
                f"{folder}/settings.sqlite3",
                initial_user_ids={100, 200, 300},
                admin_user_ids={100},
            )
            keyboard = _remove_users_keyboard(store)
            self.assertEqual(
                [[button.text for button in row] for row in keyboard.inline_keyboard],
                [["200"], ["300"], ["⬅️ Back"]],
            )
            self.assertEqual(
                [button.callback_data for row in keyboard.inline_keyboard for button in row],
                ["users:remove:200", "users:remove:300", "users:panel"],
            )
            store.close()

    def test_caption_types_menu_has_three_choices_and_back(self):
        keyboard = _caption_types_keyboard("original")
        labels = [button.text for row in keyboard.inline_keyboard for button in row]
        self.assertEqual(labels, [
            "Video's Specs", "✓ Original Video's Caption", "No Caption", "⬅️ Back"
        ])
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]
        self.assertEqual(callbacks, [
            "captiontype:specs", "captiontype:original", "captiontype:none", "option:back"
        ])

    def test_two_pass_fallback_caption_uses_forced_single_pass_label(self):
        profile = EncodingProfile(1, "Level 5", "test", 426, 20, 560, True)
        source = VideoInfo(3.0, 1280, 720, True, 100000, "h264", 500000, "aac", 64000)
        output = VideoInfo(3.0, 426, 240, True, 50000, "h264", 100000, "opus", 20000)
        caption = _caption(profile, source, output, "Compression Level: 5", used_two_pass=False)
        self.assertTrue(caption.startswith("<code>Compression Level: 5  |  x2645  |  1-pass (Forced)"))
        self.assertIn("Video:", caption)
        self.assertNotIn("kbps", caption)

if __name__ == "__main__":
    unittest.main()

import tempfile
import unittest
from pathlib import Path

from storage import SettingsStore


class UserAccessStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = str(Path(self.temp.name) / "settings.sqlite3")
        self.store = SettingsStore(
            self.database,
            initial_user_ids={1159022476, 200, 300},
            admin_user_ids={1159022476},
        )

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()


    def test_new_chat_defaults_to_level_four_profile_and_specs_caption(self):
        self.assertEqual(self.store.get_default_profile(999), 2)
        self.assertEqual(self.store.get_caption_type(999), "specs")

    def test_caption_type_persists_per_chat(self):
        self.store.set_caption_type(10, "original")
        self.assertEqual(self.store.get_caption_type(10), "original")
        self.assertEqual(self.store.get_caption_type(11), "specs")
        self.store.close()
        self.store = SettingsStore(self.database, admin_user_ids={1159022476})
        self.assertEqual(self.store.get_caption_type(10), "original")

    def test_invalid_caption_type_is_rejected(self):
        with self.assertRaises(ValueError):
            self.store.set_caption_type(10, "invalid")

    def test_initial_allowlist_is_imported(self):
        self.assertEqual(self.store.list_users(), [200, 300, 1159022476])
        self.assertTrue(self.store.is_allowed(1159022476))
        self.assertTrue(self.store.is_admin(1159022476))

    def test_add_and_remove_users(self):
        self.assertTrue(self.store.add_user(400))
        self.assertFalse(self.store.add_user(400))
        self.assertTrue(self.store.is_allowed(400))
        self.assertTrue(self.store.remove_user(400))
        self.assertFalse(self.store.is_allowed(400))
        self.assertFalse(self.store.remove_user(400))

    def test_admin_cannot_be_removed(self):
        self.assertFalse(self.store.remove_user(1159022476))
        self.assertTrue(self.store.is_allowed(1159022476))

    def test_invalid_user_ids_are_rejected(self):
        self.assertFalse(self.store.add_user(0))
        self.assertFalse(self.store.add_user(-5))

    def test_users_survive_database_reopen(self):
        self.store.add_user(500)
        self.store.close()
        self.store = SettingsStore(self.database, initial_user_ids=set(),
                                   admin_user_ids={1159022476})
        self.assertTrue(self.store.is_allowed(500))
        self.assertTrue(self.store.is_allowed(1159022476))


    def test_custom_profile_persists_per_chat(self):
        config = {
            "codec": "x265", "bitrate": "350", "resolution": "720",
            "audio": "40", "preset": "placebo", "two_pass": True,
        }
        self.store.save_custom_profile(10, config)
        self.assertEqual(self.store.get_custom_profile(10), config)
        self.assertIsNone(self.store.get_custom_profile(11))
        self.store.close()
        self.store = SettingsStore(self.database, admin_user_ids={1159022476})
        self.assertEqual(self.store.get_custom_profile(10), config)

    def test_predefined_level_overrides_persist_per_chat(self):
        config = {
            "codec": "x265", "max_size": "1200", "resolution": "480",
            "audio": "40", "preset": "slow", "passes": "2",
        }
        self.store.save_level_profile(10, 3, config)
        self.assertEqual(self.store.get_level_profile(10, 3), config)
        self.assertIsNone(self.store.get_level_profile(11, 3))
        self.store.close()
        self.store = SettingsStore(self.database, admin_user_ids={1159022476})
        self.assertEqual(self.store.get_level_profile(10, 3), config)

    def test_video_queue_persists_across_database_reopen(self):
        self.store.add_video_job(
            token="job-1", chat_id=10, user_id=1159022476, file_id="telegram-file",
            file_size=1024, file_name="clip.mp4", file_unique_id="unique-clip",
            original_message_id=55, status_message_id=56, state="queued", selected_profile_id=2,
            include_audio=True, display_name="Compression Level: 4",
            caption="Original caption",
            caption_entities=[{"type": "bold", "offset": 0, "length": 8}])
        self.store.close()
        self.store = SettingsStore(self.database, admin_user_ids={1159022476})
        rows = self.store.list_video_jobs(("queued",))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["token"], "job-1")
        self.assertEqual(rows[0]["original_message_id"], 55)
        self.assertEqual(rows[0]["file_unique_id"], "unique-clip")
        self.assertEqual(rows[0]["selected_profile_id"], 2)
        self.assertEqual(rows[0]["caption"], "Original caption")
        self.assertEqual(rows[0]["caption_entities"],
                         '[{"type":"bold","offset":0,"length":8}]')

    def test_cancel_remaining_jobs_does_not_cancel_processing_job(self):
        for token, state in (("active", "processing"), ("queued", "queued"),
                             ("menu", "waiting_selection")):
            self.store.add_video_job(
                token=token, chat_id=10, user_id=1159022476, file_id=token,
                file_size=1000, file_name=f"{token}.mp4", original_message_id=1,
                state=state)
        count = self.store.cancel_video_jobs(
            chat_id=10, user_id=1159022476, include_active=False)
        self.assertEqual(count, 2)
        states = {row["token"]: row["state"] for row in self.store.list_video_jobs()}
        self.assertEqual(states["active"], "processing")
        self.assertEqual(states["queued"], "cancelled")
        self.assertEqual(states["menu"], "cancelled")

    def test_cancel_all_includes_active_and_queued_jobs(self):
        for token, state in (("active", "processing"), ("queued", "queued")):
            self.store.add_video_job(
                token=token, chat_id=10, user_id=1159022476, file_id=token,
                file_size=1000, file_name=f"{token}.mp4", original_message_id=1,
                state=state)
        count = self.store.cancel_video_jobs(
            chat_id=10, user_id=1159022476, include_active=True)
        self.assertEqual(count, 2)
        self.assertTrue(all(row["state"] == "cancelled"
                            for row in self.store.list_video_jobs()))


if __name__ == "__main__":
    unittest.main()

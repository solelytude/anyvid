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


if __name__ == "__main__":
    unittest.main()

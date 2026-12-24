import tempfile
import unittest
from types import SimpleNamespace
from delete_files import init_deletions, record, resolve_retry_source, resolve_action_source
from storage import SettingsStore


class RetrySourceTests(unittest.TestCase):
    def test_scoped_persistent_mapping(self):
        with tempfile.TemporaryDirectory() as d:
            path = d + "/test.sqlite3"
            store = SettingsStore(path)
            store.remember_original_source(10, 30, 40)
            store.remember_original_source(10, 50, 40)
            store.remember_retry_source(10, 60, 30, 40)
            store.remember_original_source(10, 70, 41)
            store.close()
            store = SettingsStore(path)
            self.assertEqual(store.latest_retry_source(10, 40), 50)
            self.assertEqual(store.latest_retry_source(10, 41), 70)
            self.assertEqual(store.retry_source(10, 60, 40), 30)
            self.assertIsNone(store.retry_source(10, 60, 41))
            self.assertIsNone(store.latest_retry_source(11, 40))
            store.close()

    def test_legacy_mapping_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            store = SettingsStore(d + "/test.sqlite3")
            store.remember_retry_source(10, 20, 30, 40)
            self.assertEqual(store.latest_retry_source(10, 40), 30)
            store.close()
    def test_caption_source_id_is_explicit_and_owner_scoped(self):
        with tempfile.TemporaryDirectory() as d:
            store = SettingsStore(d + "/test.sqlite3")
            store.remember_original_source(10, 300, 40)
            store.remember_retry_source(10, 301, 300, 40)
            self.assertEqual(resolve_action_source(store, 10, "300", 40), 300)
            self.assertIsNone(resolve_action_source(store, 10, "301", 40))
            self.assertIsNone(resolve_action_source(store, 10, "300", 41))
            self.assertIsNone(resolve_action_source(store, 10, "not-an-id", 40))
            store.close()


    def test_hidden_action_keyboard(self):
        from delete_files import action_keyboard
        buttons = action_keyboard(300, True).inline_keyboard[0]
        self.assertEqual([b.callback_data for b in buttons],
                         ["fileaction:again:300", "fileaction:recaption:300", "fileaction:delete:300"])
        self.assertEqual([b.text for b in action_keyboard(300, False).inline_keyboard[0]],
                         ["Again", "Delete"])

    def test_clean_caption_mentions(self):
        from recaption import clean_caption
        import json
        caption, entities = clean_caption("😀 @name hello", json.dumps([{"type":"bold","offset":9,"length":5}]))
        self.assertEqual(caption, "😀  hello")
        self.assertEqual(json.loads(entities)[0]["offset"], 4)

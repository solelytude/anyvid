import tempfile
import unittest
from types import SimpleNamespace
from delete_files import init_deletions, record, resolve_retry_source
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

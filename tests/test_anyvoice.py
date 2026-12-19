import tempfile
import unittest
from pathlib import Path
from anyvoice import LEVELS, VoiceStore, keyboard


class VoiceTests(unittest.TestCase):
    def test_levels_and_default(self):
        self.assertEqual(LEVELS, (15, 25, 40, 60))
        self.assertEqual([b.text for b in keyboard("default").inline_keyboard[0]],
                         ["15", "25", "40", "60"])
        with tempfile.TemporaryDirectory() as tmp:
            store = VoiceStore(Path(tmp) / "settings.sqlite3")
            self.assertEqual(store.level(123), 15)
            store.set_level(123, 40)
            self.assertEqual(store.level(123), 40)
            self.assertEqual(store.level(456), 15)
            with self.assertRaises(ValueError):
                store.set_level(123, 99)
            store.shared.close()

    def test_shared_allowlist_and_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.sqlite3"
            store = VoiceStore(path)
            store.shared.add_user(123)
            other = VoiceStore(path)
            self.assertTrue(other.shared.is_allowed(123))
            store.add(dict(id="abc", chat_id=1, user_id=123, file_id="f",
                           unique_id="u", filename="test.mp4", size=10,
                           message_id=2, status_id=3, caption="hello", entities="[]"))
            self.assertFalse(other.select("abc", 1, 999, 25))
            self.assertTrue(other.select("abc", 1, 123, 25))
            self.assertEqual(store.jobs()[0]["level"], 25)
            store.state("abc", "processing")
            self.assertFalse(other.select("abc", 1, 123, 40))
            other.shared.close()
            store.shared.close()


if __name__ == "__main__":
    unittest.main()

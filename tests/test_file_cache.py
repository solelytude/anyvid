import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from file_cache import cleanup_expired_cache, get_cached_telegram_file


class TelegramFileCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_same_unique_file_is_downloaded_only_once_within_ttl(self):
        with tempfile.TemporaryDirectory() as folder:
            payload = b"same original video"
            async def download(custom_path):
                Path(custom_path).write_bytes(payload)
            telegram_file = type("TelegramFile", (), {
                "download_to_drive": AsyncMock(side_effect=download)
            })()
            bot = type("Bot", (), {"get_file": AsyncMock(return_value=telegram_file)})()
            first, first_hit = await get_cached_telegram_file(bot, "file-id-a", "unique-id", folder)
            second, second_hit = await get_cached_telegram_file(bot, "file-id-b", "unique-id", folder)
            self.assertFalse(first_hit)
            self.assertTrue(second_hit)
            self.assertEqual(first, second)
            self.assertEqual(first.read_bytes(), payload)
            bot.get_file.assert_awaited_once()

    async def test_expired_cache_is_downloaded_again(self):
        with tempfile.TemporaryDirectory() as folder:
            async def download(custom_path):
                Path(custom_path).write_bytes(b"fresh")
            telegram_file = type("TelegramFile", (), {
                "download_to_drive": AsyncMock(side_effect=download)
            })()
            bot = type("Bot", (), {"get_file": AsyncMock(return_value=telegram_file)})()
            path, hit = await get_cached_telegram_file(bot, "file-id", "unique-id", folder, 1)
            old = time.time() - 2
            os.utime(path, (old, old))
            path2, hit2 = await get_cached_telegram_file(bot, "file-id", "unique-id", folder, 1)
            self.assertFalse(hit)
            self.assertFalse(hit2)
            self.assertEqual(path, path2)
            self.assertEqual(bot.get_file.await_count, 2)

    async def test_cleanup_removes_files_after_ttl(self):
        with tempfile.TemporaryDirectory() as folder:
            old_file = Path(folder) / "old.bin"
            new_file = Path(folder) / "new.bin"
            old_file.write_bytes(b"old")
            new_file.write_bytes(b"new")
            now = time.time()
            os.utime(old_file, (now - 1801, now - 1801))
            self.assertEqual(cleanup_expired_cache(folder, 1800, now), 1)
            self.assertFalse(old_file.exists())
            self.assertTrue(new_file.exists())


if __name__ == "__main__":
    unittest.main()

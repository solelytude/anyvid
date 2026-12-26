import asyncio
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from storage import SettingsStore
import delete_files as d


class DeleteFilesTests(unittest.TestCase):
    def test_delete_linked_messages_and_replies_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db", initial_user_ids={7})
            d.init_deletions(store)
            d.record(1, 10, 7)
            d.bind_output(store, 1, 20, 10, 7)
            d.record(1, 30, 8, 10)
            d.record(1, 40, 8, 99)
            bot = SimpleNamespace(delete_message=AsyncMock(), send_message=AsyncMock())
            msg = SimpleNamespace(message_id=50, reply_to_message=SimpleNamespace(message_id=20), reply_text=AsyncMock())
            update = SimpleNamespace(effective_message=msg, effective_chat=SimpleNamespace(id=1), effective_user=SimpleNamespace(id=7))
            ctx = SimpleNamespace(bot=bot, bot_data={"store": store})
            with patch("bot._is_authorized", return_value=True):
                asyncio.run(d.delete_command(update, ctx))
            deleted = {c.kwargs["message_id"] for c in bot.delete_message.await_args_list}
            self.assertEqual(deleted, {10, 20, 30, 50})
            self.assertIsNone(store.retry_source(1, 20, 7))
            store.close()

    def test_bulk_only_recent_bot_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db")
            d.init_deletions(store)
            for i in range(1, 31):
                d.record_bot_message(11, 1, i, 7, outgoing=True)
            d.record_bot_message(11, 1, 40, 7)
            bot = SimpleNamespace(id=11, delete_message=AsyncMock())
            q = SimpleNamespace(data="deletefiles:10", message=SimpleNamespace(message_id=30), edit_message_text=AsyncMock())
            update = SimpleNamespace(callback_query=q, effective_chat=SimpleNamespace(id=1, type="private"), effective_user=SimpleNamespace(id=7))
            ctx = SimpleNamespace(bot=bot, bot_data={"store": store})
            asyncio.run(d.delete_files_callback(update, ctx, None))
            self.assertEqual({c.kwargs["message_id"] for c in bot.delete_message.await_args_list}, ({40} | set(range(21, 30))))
            store.close()

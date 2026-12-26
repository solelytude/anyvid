import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from storage import SettingsStore
import delete_files as d


class HistoryRecoveryTests(unittest.TestCase):
    def test_single_bot_recovers_legacy_and_excludes_users(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"ANYVOICE_BOT_TOKEN": ""}):
            store = SettingsStore(tmp + "/db")
            d.init_deletions(store)
            d.record(1, 10, 7, outgoing=True)
            d.record(1, 11, 7, outgoing=False)
            d.record(1, 12, 7, outgoing=True)
            bot = SimpleNamespace(id=11, delete_messages=AsyncMock(), delete_message=AsyncMock())
            q = SimpleNamespace(data="deletefiles:10", message=SimpleNamespace(message_id=12),
                                edit_message_text=AsyncMock())
            update = SimpleNamespace(callback_query=q, effective_chat=SimpleNamespace(id=1, type="private"),
                                     effective_user=SimpleNamespace(id=7))
            ctx = SimpleNamespace(bot=bot, bot_data={"store": store})
            asyncio.run(d.delete_files_callback(update, ctx, None))
            self.assertEqual(bot.delete_messages.await_args.kwargs["message_ids"], [10])
            store.close()

    def test_multiple_bots_do_not_import_ambiguous_history(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"ANYVOICE_BOT_TOKEN": "configured"}):
            store = SettingsStore(tmp + "/db")
            d.init_deletions(store)
            d.record(1, 10, 7, outgoing=True)
            d.recover_legacy_history(11, 1)
            self.assertEqual(store._connection.execute("SELECT COUNT(*) FROM bot_message_history").fetchone()[0], 0)
            store.close()

    def test_observed_bot_reply_preserves_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db")
            d.init_deletions(store)
            d.record_bot_message(11, 1, 10, 7, True)
            msg = SimpleNamespace(from_user=SimpleNamespace(id=11), chat_id=1, message_id=10)
            d.observe_bot_message(SimpleNamespace(id=11), msg)
            self.assertEqual(store._connection.execute("SELECT owner FROM bot_message_history").fetchone(), (7,))
            store.close()

import asyncio
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from storage import SettingsStore
import delete_files as d


class HistoryRecoveryTests(unittest.TestCase):
    def test_explicit_output_binding_and_duplicate_observation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db")
            d.init_deletions(store)
            d.bind_output(store, 1, 20, 10, 7, 11)
            d.record_bot_message(11, 1, 20, 7, False)
            row = store._connection.execute(
                "SELECT owner,outgoing FROM bot_message_history WHERE bot_id=11 AND chat=1 AND message=20"
            ).fetchone()
            self.assertEqual(row, (7, 1))
            store.close()

    def test_callback_never_relabels_bot_menu(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db")
            d.init_deletions(store)
            bot = SimpleNamespace(id=11)
            msg = SimpleNamespace(chat_id=1, message_id=20, from_user=SimpleNamespace(id=11))
            update = SimpleNamespace(effective_message=msg, effective_chat=SimpleNamespace(id=1),
                                     effective_user=SimpleNamespace(id=7), callback_query=object())
            asyncio.run(d.observe(update, SimpleNamespace(bot=bot)))
            row = store._connection.execute(
                "SELECT outgoing FROM bot_message_history WHERE bot_id=11 AND chat=1 AND message=20"
            ).fetchone()
            self.assertEqual(row, (1,))
            store.close()

    def test_failed_delete_not_counted_or_forgotten(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db")
            d.init_deletions(store)
            d.record_bot_message(11, 1, 20, 7, True)
            bot = SimpleNamespace(id=11, delete_message=AsyncMock(return_value=False))
            self.assertEqual(asyncio.run(d.remove_ids(bot, 1, [20])), (0, 1))
            self.assertIsNotNone(store._connection.execute(
                "SELECT 1 FROM bot_message_history WHERE bot_id=11 AND chat=1 AND message=20"
            ).fetchone())
            store.close()

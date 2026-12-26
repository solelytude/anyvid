import asyncio
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from storage import SettingsStore
import delete_files as d


class BotHistoryTests(unittest.TestCase):
    def test_sent_messages_and_bot_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db")
            d.init_deletions(store)
            d.record_bot_message(11, 1, 5, 7, False)
            d.record_bot_message(22, 1, 6, 8, True)
            async def send(**kwargs):
                return SimpleNamespace(chat_id=1, message_id=6)
            asyncio.run(d.TrackingBot._track(SimpleNamespace(id=11), send,
                                              reply_parameters=SimpleNamespace(message_id=5)))
            rows = store._connection.execute(
                "SELECT bot_id, owner, outgoing FROM bot_message_history WHERE chat=1 AND message=6 ORDER BY bot_id"
            ).fetchall()
            self.assertEqual(rows, [(11, 7, 1), (22, 8, 1)])
            bot = SimpleNamespace(id=11, delete_messages=AsyncMock(), delete_message=AsyncMock())
            q = SimpleNamespace(data="deletefiles:10", message=SimpleNamespace(message_id=9),
                                edit_message_text=AsyncMock())
            update = SimpleNamespace(callback_query=q, effective_chat=SimpleNamespace(id=1, type="private"),
                                     effective_user=SimpleNamespace(id=7))
            ctx = SimpleNamespace(bot=bot, bot_data={"store": store})
            asyncio.run(d.delete_files_callback(update, ctx, None))
            self.assertEqual({call.kwargs["message_id"] for call in bot.delete_message.await_args_list}, {5, 6})
            self.assertEqual(store._connection.execute(
                "SELECT outgoing FROM bot_message_history WHERE bot_id=22 AND chat=1 AND message=6"
            ).fetchone(), (1,))
            store.close()

import asyncio
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from telegram.error import TelegramError
from storage import SettingsStore
import delete_files as d


class SilentDeleteTests(unittest.TestCase):
    def test_silent_missing_and_denied(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db", initial_user_ids={7})
            d.init_deletions(store)
            bot = SimpleNamespace(send_message=AsyncMock(), delete_message=AsyncMock())
            msg = SimpleNamespace(message_id=50, reply_to_message=None, reply_text=AsyncMock())
            update = SimpleNamespace(effective_message=msg, effective_chat=SimpleNamespace(id=1), effective_user=SimpleNamespace(id=7))
            ctx = SimpleNamespace(bot=bot, bot_data={"store": store}, args=["999"])
            asyncio.run(d.delete_command(update, ctx))
            update.effective_user.id = 8
            asyncio.run(d.delete_command(update, ctx))
            msg.reply_text.assert_not_awaited()
            bot.send_message.assert_not_awaited()
            store.close()

    def test_silent_on_delete_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db", initial_user_ids={7})
            d.init_deletions(store)
            d.bind_output(store, 1, 20, 10, 7)
            bot = SimpleNamespace(send_message=AsyncMock(), delete_message=AsyncMock(side_effect=TelegramError("failed")))
            msg = SimpleNamespace(message_id=50, reply_to_message=None, reply_text=AsyncMock())
            update = SimpleNamespace(effective_message=msg, effective_chat=SimpleNamespace(id=1), effective_user=SimpleNamespace(id=7))
            ctx = SimpleNamespace(bot=bot, bot_data={"store": store}, args=["10"])
            asyncio.run(d.delete_command(update, ctx))
            msg.reply_text.assert_not_awaited()
            bot.send_message.assert_not_awaited()
            store.close()

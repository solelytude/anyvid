import asyncio
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telegram import MessageEntity
from storage import SettingsStore
from recaption import remember_output, recaption_command


class RecaptionTests(unittest.TestCase):
    def test_resend_uses_original_caption_and_scoped_persistent_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = d + "/test.sqlite3"
            store = SettingsStore(path)
            sent = SimpleNamespace(chat_id=10, message_id=20,
                                   video=SimpleNamespace(file_id="encoded-id"))
            remember_output(store, sent, 40, "new tutorial",
                            [MessageEntity(type="bold", offset=0, length=3)])
            store.close()
            store = SettingsStore(path)
            bot = SimpleNamespace(send_video=AsyncMock(return_value=SimpleNamespace(
                chat_id=10, message_id=21, video=SimpleNamespace(file_id="encoded-id"))))
            msg = SimpleNamespace(message_id=30, reply_to_message=SimpleNamespace(message_id=20),
                                  reply_text=AsyncMock())
            update = SimpleNamespace(effective_message=msg, effective_chat=SimpleNamespace(id=10),
                                     effective_user=SimpleNamespace(id=40))
            ctx = SimpleNamespace(bot=bot, bot_data={"store": store})
            store.is_allowed = lambda user_id: user_id == 40
            with patch.dict("sys.modules", {}):
                asyncio.run(recaption_command(update, ctx))
                kwargs = bot.send_video.await_args.kwargs
                self.assertEqual(kwargs["video"], "encoded-id")
                self.assertEqual(kwargs["caption"], "new tutorial")
                self.assertEqual(kwargs["caption_entities"][0].type, "bold")
                update.effective_user.id = 41
                asyncio.run(recaption_command(update, ctx))
                self.assertEqual(bot.send_video.await_count, 1)
            store.close()


if __name__ == "__main__":
    unittest.main()

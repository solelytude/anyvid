"""Exercise the actual AnyVoice application builder without network access."""
import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import patch

import anyvoice
from telegram.ext import Application, CommandHandler
from telegram.request import HTTPXRequest


class VoiceStartupTest(unittest.TestCase):
    def test_build(self):
        with patch.object(anyvoice, "TOKEN", "123456:TEST"), \
             patch.object(anyvoice, "HTTPXRequest", wraps=HTTPXRequest) as request, \
             patch.object(Application, "run_polling", autospec=True) as polling:
            anyvoice.main()
        polling.assert_called_once()
        self.assertIsInstance(polling.call_args.args[0].bot, anyvoice.TrackingBot)
        request.assert_called_once_with(read_timeout=40, write_timeout=30, connect_timeout=15, pool_timeout=15)
        self.assertEqual(polling.call_args.kwargs["timeout"], 30)
        app = polling.call_args.args[0]
        commands = {
            command
            for handlers in app.handlers.values()
            for handler in handlers if isinstance(handler, CommandHandler)
            for command in handler.commands
        }
        self.assertTrue({"again", "delete", "recaption"}.issubset(commands))

    def test_voice_job_persists_root_source_message_id(self):
        with tempfile.TemporaryDirectory() as folder:
            store = anyvoice.VoiceStore(Path(folder) / "voice.sqlite3")
            store.add({
                "id": "job1", "chat_id": 10, "user_id": 20,
                "file_id": "file-id", "unique_id": "unique-id",
                "filename": "voice.mp4", "size": 1234,
                "message_id": 301, "status_id": 302,
                "caption": "original", "entities": "[]",
                "source_message_id": 300,
            })
            self.assertEqual(store.jobs()[0]["source_message_id"], 300)
            store.shared.close()

    def test_options_menu_has_close_button(self):
        async def run():
            fake_store = SimpleNamespace(level=lambda chat: 40)
            update = SimpleNamespace(
                effective_chat=SimpleNamespace(id=10),
                effective_message=SimpleNamespace(reply_text=AsyncMock()),
            )
            context = SimpleNamespace(bot_data={"voice_store": fake_store})
            with patch.object(anyvoice, "authorized", return_value=True):
                await anyvoice.options(update, context)
            keyboard = update.effective_message.reply_text.call_args.kwargs["reply_markup"]
            self.assertEqual(keyboard.inline_keyboard[-1][0].text, "❌ Close")
        import asyncio
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()

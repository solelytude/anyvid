import asyncio
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from storage import SettingsStore
from anyvoice import VoiceStore
from recaption import recaption_command


class CaptionOptionsTests(unittest.TestCase):
    def test_voice_default_and_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            store = VoiceStore(d + "/db")
            self.assertEqual(store.caption_type(1), "original")
            store.set_caption_type(1, "specs")
            self.assertEqual(store.caption_type(1), "specs")
            self.assertEqual(store.caption_type(2), "original")
            store.shared.close()

    def test_recaption_disabled_outside_specs(self):
        with tempfile.TemporaryDirectory() as d:
            store = SettingsStore(d + "/db")
            store.set_caption_type(1, "original")
            msg = SimpleNamespace(reply_text=AsyncMock(), reply_to_message=None)
            update = SimpleNamespace(effective_message=msg, effective_chat=SimpleNamespace(id=1),
                                     effective_user=SimpleNamespace(id=2))
            ctx = SimpleNamespace(bot_data={"store": store})
            with patch.object(store, "is_allowed", return_value=True):
                asyncio.run(recaption_command(update, ctx))
            self.assertIn("only", msg.reply_text.await_args.args[0])
            store.close()

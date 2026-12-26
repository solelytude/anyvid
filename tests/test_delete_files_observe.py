import asyncio
import tempfile
import unittest
from types import SimpleNamespace

import delete_files as d
from storage import SettingsStore


class IncomingUpdateTrackingTests(unittest.TestCase):
    def test_incoming_uploaded_media_is_recorded_for_delete_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db")
            d.init_deletions(store)
            bot = SimpleNamespace(id=11)
            message = SimpleNamespace(
                message_id=321,
                chat_id=777,
                from_user=SimpleNamespace(id=55),
                reply_to_message=None,
                video=object(),
                document=None,
                audio=None,
                voice=None,
                photo=None,
            )
            update = SimpleNamespace(
                effective_message=message,
                effective_user=message.from_user,
                effective_chat=SimpleNamespace(id=777, type="private"),
                callback_query=None,
            )
            context = SimpleNamespace(bot=bot)
            asyncio.run(d.observe(update, context))
            row = store._connection.execute(
                "SELECT bot_id, chat, message, owner, outgoing "
                "FROM bot_message_history WHERE bot_id=11 AND chat=777 AND message=321"
            ).fetchone()
            self.assertEqual(row, (11, 777, 321, 55, 0))
            store.close()


if __name__ == "__main__":
    unittest.main()

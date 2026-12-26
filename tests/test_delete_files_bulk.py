import asyncio
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from telegram.error import BadRequest, RetryAfter
from storage import SettingsStore
import delete_files as d


class BulkDeleteTests(unittest.TestCase):
    def test_all_limits_and_private_scope(self):
        for limit in (10, 24, 50, 100):
            with self.subTest(limit=limit), tempfile.TemporaryDirectory() as tmp:
                store = SettingsStore(tmp + "/db")
                d.init_deletions(store)
                for i in range(1, 121):
                    d.record_bot_message(11, 1, i, None, outgoing=True)
                d.record_bot_message(11, 1, 200, 7, outgoing=False)
                d.record_bot_message(11, 2, 201, 7, outgoing=True)
                d.record_bot_message(22, 1, 250, 7, outgoing=True)
                bot = SimpleNamespace(id=11, delete_messages=AsyncMock(), delete_message=AsyncMock())
                q = SimpleNamespace(data=f"deletefiles:{limit}", message=SimpleNamespace(message_id=120),
                                    edit_message_text=AsyncMock())
                update = SimpleNamespace(callback_query=q, effective_chat=SimpleNamespace(id=1, type="private"),
                                         effective_user=SimpleNamespace(id=7))
                ctx = SimpleNamespace(bot=bot, bot_data={"store": store})
                asyncio.run(d.delete_files_callback(update, ctx, None))
                self.assertEqual([c.kwargs["message_id"] for c in bot.delete_message.await_args_list],
                                 ([200] + list(range(119, 19, -1)))[:limit])
                bot.delete_messages.assert_not_awaited()
                self.assertIsNotNone(store._connection.execute(
                    "SELECT 1 FROM bot_message_history WHERE bot_id=11 AND chat=1 AND message=120").fetchone())
                self.assertIsNotNone(store._connection.execute(
                    "SELECT 1 FROM bot_message_history WHERE bot_id=11 AND chat=1 AND message=200").fetchone())
                store.close()

    def test_individual_failure_keeps_failed_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db")
            d.init_deletions(store)
            for i in (1, 2):
                d.record(1, i, 7, outgoing=True)
            async def delete_one(chat_id, message_id):
                if message_id == 1:
                    raise BadRequest("message can't be deleted")
                return True
            bot = SimpleNamespace(delete_messages=AsyncMock(side_effect=BadRequest("batch failed")),
                                  delete_message=AsyncMock(side_effect=delete_one))
            self.assertEqual(asyncio.run(d.remove_ids(bot, 1, [1, 2], bulk=True)), (1, 1))
            self.assertEqual(store._connection.execute(
                "SELECT message FROM deletion_messages WHERE chat=1").fetchall(), [(1,)])
            store.close()

    def test_group_scope_and_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db")
            d.init_deletions(store)
            d.record_bot_message(11, 1, 1, 7, outgoing=True)
            d.record_bot_message(11, 1, 2, 8, outgoing=True)
            d.record_bot_message(11, 1, 3, None, outgoing=True)
            bot = SimpleNamespace(id=11, delete_messages=AsyncMock(), delete_message=AsyncMock())
            q = SimpleNamespace(data="deletefiles:10", message=SimpleNamespace(message_id=4),
                                edit_message_text=AsyncMock())
            update = SimpleNamespace(callback_query=q, effective_chat=SimpleNamespace(id=1, type="group"),
                                     effective_user=SimpleNamespace(id=7))
            ctx = SimpleNamespace(bot=bot, bot_data={"store": store})
            asyncio.run(d.delete_files_callback(update, ctx, None))
            self.assertEqual(bot.delete_message.await_args.kwargs["message_id"], 1);
            q.data = "deletefiles:back"
            asyncio.run(d.delete_files_callback(update, ctx, "options"))
            self.assertEqual(q.edit_message_text.await_args.kwargs["reply_markup"], "options")
            store.close()

    def test_private_delete_includes_uploaded_media_and_user_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db")
            d.init_deletions(store)
            # Bot responses plus incoming messages uploaded/sent by this user.
            d.record_bot_message(11, 1, 10, None, outgoing=True)
            d.record_bot_message(11, 1, 11, 7, outgoing=False)  # uploaded video
            d.record_bot_message(11, 1, 12, 7, outgoing=False)  # uploaded document
            d.record_bot_message(11, 1, 13, 7, outgoing=False)  # text
            d.record_bot_message(11, 1, 14, 8, outgoing=False)  # another user's message
            bot = SimpleNamespace(id=11, delete_message=AsyncMock(return_value=True))
            q = SimpleNamespace(data="deletefiles:10", message=SimpleNamespace(message_id=20),
                                edit_message_text=AsyncMock())
            update = SimpleNamespace(callback_query=q, effective_chat=SimpleNamespace(id=1, type="private"),
                                     effective_user=SimpleNamespace(id=7))
            ctx = SimpleNamespace(bot=bot, bot_data={"store": store})
            asyncio.run(d.delete_files_callback(update, ctx, None))
            deleted = {call.kwargs["message_id"] for call in bot.delete_message.await_args_list}
            self.assertEqual(deleted, {10, 11, 12, 13})
            self.assertNotIn(14, deleted)
            store.close()

    def test_group_delete_includes_only_callers_uploads(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db")
            d.init_deletions(store)
            d.record_bot_message(11, -100, 10, 7, outgoing=True)
            d.record_bot_message(11, -100, 11, 7, outgoing=False)
            d.record_bot_message(11, -100, 12, 8, outgoing=False)
            bot = SimpleNamespace(id=11, delete_message=AsyncMock(return_value=True))
            q = SimpleNamespace(data="deletefiles:10", message=SimpleNamespace(message_id=20),
                                edit_message_text=AsyncMock())
            update = SimpleNamespace(callback_query=q, effective_chat=SimpleNamespace(id=-100, type="supergroup"),
                                     effective_user=SimpleNamespace(id=7))
            ctx = SimpleNamespace(bot=bot, bot_data={"store": store})
            asyncio.run(d.delete_files_callback(update, ctx, None))
            deleted = {call.kwargs["message_id"] for call in bot.delete_message.await_args_list}
            self.assertEqual(deleted, {10, 11})
            self.assertNotIn(12, deleted)
            store.close()

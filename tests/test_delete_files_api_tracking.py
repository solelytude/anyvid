import asyncio
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
import delete_files as d
from storage import SettingsStore


class FakeTrackingBot(d.TrackingBot):
    @property
    def id(self):
        return 11


class ApiBoundaryTrackingTests(unittest.TestCase):
    def test_video_and_album_api_results_are_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db")
            d.init_deletions(store)
            fake = object.__new__(FakeTrackingBot)
            response = [
                {"message_id": 41, "chat": {"id": 1}},
                {"message_id": 42, "chat": {"id": 1}},
            ]
            with patch.object(d.ExtBot, "_post", new=AsyncMock(return_value=response)):
                result = asyncio.run(fake._post(
                    "sendMediaGroup", data={"chat_id": 1, "reply_parameters": {"message_id": 30}}
                ))
            self.assertEqual(result, response)
            rows = store._connection.execute(
                "SELECT bot_id, chat, message, owner, outgoing FROM bot_message_history "
                "ORDER BY message"
            ).fetchall()
            self.assertEqual(rows, [(11, 1, 41, None, 1), (11, 1, 42, None, 1)])
            store.close()

    def test_all_chat_messages_are_selected_including_user_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp + "/db")
            d.init_deletions(store)
            for message_id, owner, outgoing in (
                (101, 5, False), (102, 6, False), (103, None, True), (104, 5, False)
            ):
                d.record_bot_message(11, -100, message_id, owner, outgoing)
            bot = type("Bot", (), {"id": 11, "delete_message": AsyncMock(return_value=True)})()
            q = type("Query", (), {
                "data": "deletefiles:10",
                "message": type("Message", (), {"message_id": 110})(),
                "edit_message_text": AsyncMock(),
            })()
            update = type("Update", (), {
                "callback_query": q,
                "effective_chat": type("Chat", (), {"id": -100, "type": "supergroup"})(),
                "effective_user": type("User", (), {"id": 5})(),
            })()
            context = type("Context", (), {"bot": bot, "bot_data": {"store": store}})()
            asyncio.run(d.delete_files_callback(update, context, None))
            self.assertEqual(
                {call.kwargs["message_id"] for call in bot.delete_message.await_args_list},
                {101, 102, 103, 104},
            )
            store.close()

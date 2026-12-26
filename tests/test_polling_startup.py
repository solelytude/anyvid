"""Regression: construct the real application before starting polling."""
import unittest
from unittest.mock import patch

import bot
from telegram import Update
from telegram.ext import Application, TypeHandler
from telegram.request import HTTPXRequest


class PollingStartupTest(unittest.TestCase):
    def test_application_builds_with_tracking_bot(self):
        with patch.object(bot, "BOT_TOKEN", "123456:TEST"), \
             patch.object(bot, "HTTPXRequest", wraps=HTTPXRequest) as request, \
             patch.object(Application, "run_polling", autospec=True) as polling:
            bot.main()
        polling.assert_called_once()
        application = polling.call_args.args[0]
        self.assertIsInstance(application.bot, bot.TrackingBot)
        self.assertTrue(any(
            isinstance(handler, TypeHandler) and handler.type is Update
            for handlers in application.handlers.values()
            for handler in handlers
        ))
        request.assert_called_once_with(read_timeout=40, write_timeout=30, connect_timeout=15, pool_timeout=15)
        self.assertEqual(polling.call_args.kwargs["timeout"], 30)


if __name__ == "__main__":
    unittest.main()

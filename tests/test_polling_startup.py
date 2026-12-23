"""Regression: construct the real application before starting polling."""
import unittest
from unittest.mock import patch

import bot
from telegram.ext import Application
from telegram.request import HTTPXRequest


class PollingStartupTest(unittest.TestCase):
    def test_application_builds_with_tracking_bot(self):
        with patch.object(bot, "BOT_TOKEN", "123456:TEST"), patch.object(Application, "run_polling", autospec=True) as polling:
            bot.main()
        polling.assert_called_once()
        application = polling.call_args.args[0]
        self.assertIsInstance(application.bot, bot.TrackingBot)
        self.assertIsInstance(application.bot.get_updates_request, HTTPXRequest)
        self.assertEqual(application.bot.get_updates_request.read_timeout, 40)
        self.assertEqual(polling.call_args.kwargs["timeout"], 30)


if __name__ == "__main__":
    unittest.main()

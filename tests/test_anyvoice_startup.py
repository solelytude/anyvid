"""Exercise the actual AnyVoice application builder without network access."""
import unittest
from unittest.mock import patch

import anyvoice
from telegram.ext import Application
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


if __name__ == "__main__":
    unittest.main()

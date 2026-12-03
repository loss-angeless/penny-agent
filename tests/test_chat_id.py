import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from urllib.error import URLError

from penny.telegram_bot import chat_id


class ChatIdTests(unittest.TestCase):
    def test_private_messages_only_and_no_duplicates(self):
        response = {"result": [
            {"message": {"chat": {"type": "private", "id": 42}}},
            {"message": {"chat": {"type": "private", "id": 42}}},
            {"message": {"chat": {"type": "group", "id": 99}}},
        ]}
        output = io.StringIO()
        with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "fake"}, clear=True), \
                patch.object(chat_id, "load_dotenv"), \
                patch.object(chat_id, "urlopen", return_value=io.BytesIO(json.dumps(response).encode())), \
                redirect_stdout(output):
            self.assertEqual(chat_id.main(), 0)
        self.assertEqual(output.getvalue().count("Private chat ID: 42"), 1)
        self.assertNotIn("99", output.getvalue())

    def test_missing_token_and_connection_errors_are_safe(self):
        output = io.StringIO()
        with patch.dict("os.environ", {}, clear=True), patch.object(chat_id, "load_dotenv"), redirect_stdout(output):
            self.assertEqual(chat_id.main(), 1)
        self.assertIn("TELEGRAM_BOT_TOKEN", output.getvalue())

        output = io.StringIO()
        with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "secret-token"}, clear=True), \
                patch.object(chat_id, "load_dotenv"), \
                patch.object(chat_id, "urlopen", side_effect=URLError("secret-token")), redirect_stdout(output):
            self.assertEqual(chat_id.main(), 1)
        self.assertNotIn("secret-token", output.getvalue())


if __name__ == "__main__":
    unittest.main()

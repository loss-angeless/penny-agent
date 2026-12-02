"""Telegram sessions use isolated data and can be reopened without a real bot."""
import asyncio
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import yaml

from penny.core.db import PennyDB
from penny.core.services import PennyService
from penny.core.session import TelegramSession, capture_terminal
from penny.telegram_bot.bot import TelegramHandlers, run


class TelegramSessionTests(unittest.TestCase):
    def test_new_resume_upload_and_log(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "output"
            session = TelegramSession.open(root, None, "A")
            db = PennyDB(session.database)
            self.assertEqual(db.connection.execute("SELECT COUNT(*) FROM profiles").fetchone()[0], 0)
            self.assertEqual(PennyService(db, "A").handle_message("/balance")["type"], "setup_required")
            db.close()

            async def download(custom_path):
                Path(custom_path).write_bytes(b"synthetic document")

            update = SimpleNamespace(effective_chat=SimpleNamespace(id=42, type="private"),
                effective_message=SimpleNamespace(document=SimpleNamespace(file_name="bill.pdf", file_id="file"),
                                                  reply_text=AsyncMock()))
            context = SimpleNamespace(bot=SimpleNamespace(get_file=AsyncMock(return_value=SimpleNamespace(download_to_drive=download))))
            asyncio.run(TelegramHandlers(session, "A", "42").file(update, context))
            uploads = list(session.uploads.iterdir())
            self.assertEqual(len(uploads), 1)
            self.assertEqual(uploads[0].read_bytes(), b"synthetic document")
            with capture_terminal(session.path / "run.log", append=True):
                print("first start")
            reopened = TelegramSession.open(root, session.path.name, "A")
            self.assertEqual(reopened.path, session.path)
            self.assertEqual(list(reopened.uploads.iterdir()), uploads)
            with capture_terminal(reopened.path / "run.log", append=True):
                print("second start")
            self.assertIn("first start", (session.path / "run.log").read_text())
            self.assertIn("second start", (session.path / "run.log").read_text())
            self.assertEqual(len(list(root.iterdir())), 1)
            with self.assertRaises(ValueError):
                TelegramSession.open(root, "missing", "A")
            with self.assertRaises(ValueError):
                TelegramSession.open(root, session.path.name, "B")
            with self.assertRaises(ValueError):
                TelegramSession.open(root, str(Path(temp)), "A")
            self.assertFalse((root / "missing").exists())

    def test_bot_run_reuses_session_with_fake_telegram(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "output"
            config = yaml.safe_load((Path(__file__).resolve().parents[1] / "config/normal.yml").read_text(encoding="utf-8"))
            config["paths"]["output"] = str(root)
            path = Path(temp) / "normal.yml"
            path.write_text(yaml.safe_dump(config), encoding="utf-8")
            app = MagicMock()
            app.run_polling.side_effect = lambda: print("fake polling")
            with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "fake", "TELEGRAM_CHAT_ID": "42"}), patch("penny.telegram_bot.bot.Application") as application:
                application.builder.return_value.token.return_value.build.return_value = app
                run(path)
                folder = next(root.iterdir())
                config["session"]["resume"] = folder.name
                path.write_text(yaml.safe_dump(config), encoding="utf-8")
                run(path)
            self.assertEqual(len(list(root.iterdir())), 1)
            self.assertEqual((folder / "run.log").read_text(encoding="utf-8").count("fake polling"), 2)
            self.assertEqual(app.run_polling.call_count, 2)


if __name__ == "__main__":
    unittest.main()

"""Telegram sessions use isolated data and can be reopened without a real bot."""
import asyncio
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import yaml

from penny.storage.db import PennyDB
from penny.core.services import PennyService
from penny.core.session import TelegramSession, capture_terminal
from penny.telegram_bot.bot import TelegramHandlers, format_response, run


class TelegramSessionTests(unittest.TestCase):
    def test_user_messages_are_readable(self):
        with tempfile.TemporaryDirectory() as temp:
            session = TelegramSession.open(Path(temp) / "output", None, "A")
            message = SimpleNamespace(text="/start", reply_text=AsyncMock())
            update = SimpleNamespace(effective_chat=SimpleNamespace(id=42, type="private"), effective_message=message)
            asyncio.run(TelegramHandlers(session, "A", "42").message(update, None))
            reply = message.reply_text.await_args.args[0]
            self.assertIn("Hello, I'm Penny", reply)
            self.assertNotIn('"type"', reply)
            self.assertEqual(format_response({"type": "balance", "balance_cents": -125, "currency": "EUR"}), "Your balance is -1.25 EUR.")
            self.assertIn("Could not import 1 rows", format_response({"type": "import", "imported": 2, "skipped_duplicates": 1, "errors": [{}]}))

    def test_dotenv_credentials_and_environment_priority(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / ".env").write_text("TELEGRAM_BOT_TOKEN=file-token\nTELEGRAM_CHAT_ID=42\n", encoding="utf-8")
            config = yaml.safe_load((Path(__file__).resolve().parents[1] / "config/normal.yml").read_text(encoding="utf-8"))
            config["paths"]["output"] = str(folder / "output")
            config_path = folder / "normal.yml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
            app = MagicMock()
            with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "environment-token"}, clear=True), \
                    patch("penny.telegram_bot.bot.ROOT", folder), \
                    patch("penny.telegram_bot.bot.Application") as application:
                application.builder.return_value.token.return_value.post_init.return_value.post_stop.return_value.post_shutdown.return_value.build.return_value = app
                run(config_path)
                application.builder.return_value.token.assert_called_with("environment-token")
                self.assertEqual(os.environ["TELEGRAM_CHAT_ID"], "42")

    def test_missing_credentials_report_names_without_values(self):
        with tempfile.TemporaryDirectory() as temp, \
                patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "private-token"}, clear=True), \
                patch("penny.telegram_bot.bot.ROOT", Path(temp)):
            config = Path(__file__).resolve().parents[1] / "config/normal.yml"
            with self.assertRaises(ValueError) as error:
                run(config)
            self.assertIn("TELEGRAM_CHAT_ID", str(error.exception))
            self.assertNotIn("private-token", str(error.exception))

    def test_unauthorized_chats_receive_no_responses_or_files(self):
        handlers = TelegramHandlers(None, "A", "42")
        for chat in (None, SimpleNamespace(id=43, type="private"), SimpleNamespace(id=42, type="group")):
            message = SimpleNamespace(text="/start", reply_text=AsyncMock())
            update = SimpleNamespace(effective_chat=chat, effective_message=message)
            context = SimpleNamespace(bot=SimpleNamespace(get_file=AsyncMock()))
            asyncio.run(handlers.message(update, context))
            asyncio.run(handlers.file(update, context))
            message.reply_text.assert_not_awaited()
            context.bot.get_file.assert_not_awaited()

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
                application.builder.return_value.token.return_value.post_init.return_value.post_stop.return_value.post_shutdown.return_value.build.return_value = app
                run(path)
                folder = next(root.iterdir())
                config["session"]["resume"] = folder.name
                path.write_text(yaml.safe_dump(config), encoding="utf-8")
                run(path)
            self.assertEqual(len(list(root.iterdir())), 1)
            self.assertEqual((folder / "run.log").read_text(encoding="utf-8").count("fake polling"), 2)
            self.assertEqual(app.run_polling.call_count, 2)

    def test_bot_lifecycle_starts_and_stops_scheduler(self):
        with tempfile.TemporaryDirectory() as temp:
            config = yaml.safe_load((Path(__file__).resolve().parents[1] / "config/normal.yml").read_text(encoding="utf-8"))
            config["paths"]["output"] = str(Path(temp) / "runs")
            path = Path(temp) / "normal.yml"
            path.write_text(yaml.safe_dump(config), encoding="utf-8")
            app = MagicMock()
            app.bot_data = {}
            with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "fake", "TELEGRAM_CHAT_ID": "42"}), \
                    patch("penny.telegram_bot.bot.Application") as application, \
                    patch("penny.telegram_bot.bot.CentralScheduler") as scheduler:
                chain = application.builder.return_value.token.return_value
                chain.post_init.return_value.post_stop.return_value.post_shutdown.return_value.build.return_value = app
                scheduler.return_value.run = AsyncMock()
                run(path)
                start = chain.post_init.call_args.args[0]
                stop = chain.post_init.return_value.post_stop.call_args.args[0]

                async def lifecycle():
                    await start(app)
                    task = app.bot_data["proactive_task"]
                    await asyncio.sleep(0)
                    await stop(app)
                    self.assertTrue(task.done())
                    self.assertNotIn("proactive_task", app.bot_data)
                asyncio.run(lifecycle())


if __name__ == "__main__":
    unittest.main()

"""Telegram adapter for Penny's session and shared service."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import uuid

from dotenv import load_dotenv
from telegram.ext import Application, CommandHandler, MessageHandler, filters

from penny.core.config import ROOT, load_config, resolve
from penny.core.db import PennyDB
from penny.core.services import PennyService
from penny.core.session import TelegramSession, capture_terminal


class TelegramHandlers:
    def __init__(self, session, account_id, authorized_chat_id):
        self.session = session
        self.account_id = account_id
        self.authorized_chat_id = authorized_chat_id

    def authorized(self, update):
        chat = update.effective_chat
        return chat is not None and str(chat.id) == self.authorized_chat_id and chat.type == "private"

    async def message(self, update, context):
        if not self.authorized(update):
            return

        db = PennyDB(self.session.database)
        try:
            response = PennyService(db, self.account_id).handle_message(update.effective_message.text)
        finally:
            db.close()

        await update.effective_message.reply_text(json.dumps(response, ensure_ascii=False))

    async def file(self, update, context):
        if not self.authorized(update):
            return

        document = update.effective_message.document
        suffix = Path(document.file_name or "").suffix.lower()
        if suffix not in (".csv", ".json", ".pdf", ".png", ".jpg", ".jpeg"):
            await update.effective_message.reply_text("Unsupported format.")
            return

        destination = self.session.uploads / (uuid.uuid4().hex + suffix)
        telegram_file = await context.bot.get_file(document.file_id)
        await telegram_file.download_to_drive(custom_path=str(destination))

        db = PennyDB(self.session.database)
        try:
            response = PennyService(db, self.account_id).handle_file(destination)
        finally:
            db.close()

        await update.effective_message.reply_text(json.dumps(response, ensure_ascii=False))


def run(config_path):
    config = load_config(config_path)
    if config["mode"] != "normal":
        raise ValueError("Telegram bot requires mode: normal")

    load_dotenv(ROOT / ".env", override=False)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    allowed = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    missing = [name for name, value in (("TELEGRAM_BOT_TOKEN", token), ("TELEGRAM_CHAT_ID", allowed)) if not value]
    if missing:
        raise ValueError(f"Set {', '.join(missing)} in .env or your environment")

    account_id = config.get("account_id")
    if not account_id:
        raise ValueError("account_id is required in normal mode")

    resume = config.get("session", {}).get("resume")
    session = TelegramSession.open(resolve(config["paths"]["output"]), resume, account_id)
    handlers = TelegramHandlers(session, account_id, allowed)

    with capture_terminal(session.path / "run.log", append=True):
        print(f"Telegram session started at {datetime.now(timezone.utc).isoformat()}: {session.path}", flush=True)
        app = Application.builder().token(token).build()
        app.add_handler(CommandHandler(["start", "help", "balance", "saldo"], handlers.message))
        app.add_handler(MessageHandler(filters.Document.ALL, handlers.file))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handlers.message))
        try:
            app.run_polling()
        finally:
            print(f"Telegram session stopped at {datetime.now(timezone.utc).isoformat()}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config/normal.yml")
    args = parser.parse_args()
    run(args.config)


if __name__ == "__main__":
    main()

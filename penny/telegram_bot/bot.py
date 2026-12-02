"""Telegram adapter for the shared service; needs a configured database."""
import argparse
import json
import os
from pathlib import Path
import uuid
from telegram.ext import Application, CommandHandler, MessageHandler, filters
from penny.core.config import load_config, resolve
from penny.core.db import PennyDB
from penny.core.services import PennyService


def run(config_path):
    config = load_config(config_path)
    if config["mode"] != "normal":
        raise ValueError("Telegram bot requires mode: normal")
    token, allowed = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not allowed:
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID")
    account_id = config.get("account_id")
    if not account_id:
        raise ValueError("account_id is required in normal mode")
    db_path = resolve(config["paths"]["database"])
    if not db_path.is_file():
        raise FileNotFoundError("Normal database not found; initialize the profile before starting the bot")
    def authorized(update):
        return update.effective_chat is not None and str(update.effective_chat.id) == allowed and update.effective_chat.type == "private"
    async def message(update, context):
        if not authorized(update): return
        db = PennyDB(db_path)
        try: response = PennyService(db, account_id).handle_message(update.effective_message.text)
        finally: db.close()
        await update.effective_message.reply_text(json.dumps(response, ensure_ascii=False))
    async def file(update, context):
        if not authorized(update): return
        document = update.effective_message.document
        suffix = Path(document.file_name or "").suffix.lower()
        if suffix not in (".csv", ".json", ".pdf", ".png", ".jpg", ".jpeg"):
            await update.effective_message.reply_text("Unsupported format.")
            return
        folder = resolve(config["paths"]["data"]) / "uploads"
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / (uuid.uuid4().hex + suffix)
        telegram_file = await context.bot.get_file(document.file_id)
        await telegram_file.download_to_drive(custom_path=str(dest))
        db = PennyDB(db_path)
        try: response = PennyService(db, account_id).handle_file(dest)
        finally: db.close()
        await update.effective_message.reply_text(json.dumps(response, ensure_ascii=False))
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler(["start", "help", "balance", "saldo"], message))
    app.add_handler(MessageHandler(filters.Document.ALL, file))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, message))
    app.run_polling()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config/normal.yml")
    args = parser.parse_args()
    run(args.config)


if __name__ == "__main__": main()

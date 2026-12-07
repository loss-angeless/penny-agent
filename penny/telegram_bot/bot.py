"""Telegram adapter for Penny's session and shared service."""
import argparse
import asyncio
from contextlib import AsyncExitStack
from contextlib import suppress
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import uuid

from dotenv import load_dotenv
from langchain_core.messages import messages_from_dict, messages_to_dict
from telegram.ext import Application, CommandHandler, MessageHandler, filters

from penny.core.config import ROOT, load_config, resolve
from penny.core.db import PennyDB
from penny.core.services import PennyService
from penny.core.session import TelegramSession, capture_terminal
from penny.core.wizard import Wizard, today
from penny.core.preferences import Preferences, MENU, unknown_command, unknown_command_message
from penny.core.proactive import ProactiveScheduler, parse_time
from penny.bank.sync import synced_bank
from penny.agent.bank_tools import bank_tools
from penny.agent.graph import Conversation, build_graph
from penny.agent.finance_tools import finance_tools


def format_response(response):
    """Turn shared service results into messages for the Telegram user."""
    if response.get("type") == "help":
        return "Hello, I'm Penny!\n\n" + MENU

    if isinstance(response.get("text"), str):
        return response["text"]

    if response.get("type") == "balance":
        amount = response["balance_cents"]
        sign = "-" if amount < 0 else ""
        return f"Your balance is {sign}{abs(amount) // 100}.{abs(amount) % 100:02d} {response['currency']}."

    if response.get("type") == "import":
        errors = response.get("errors", [])
        message = f"Imported {response['imported']} transactions. Skipped {response['skipped_duplicates']} duplicates."
        return message + (f" Could not import {len(errors)} rows." if errors else "")

    return "This feature is not available yet."


class TelegramHandlers:
    def __init__(self, session, account_id, authorized_chat_id, config=None):
        self.session = session
        self.account_id = account_id
        self.authorized_chat_id = authorized_chat_id
        self.config = config

    def authorized(self, update):
        chat = update.effective_chat
        return chat is not None and str(chat.id) == self.authorized_chat_id and chat.type == "private"

    async def message(self, update, context):
        if not self.authorized(update):
            return

        text = update.effective_message.text
        if unknown_command(text):
            await update.effective_message.reply_text(unknown_command_message())
            return
        if self.config is not None:
            wizard = Wizard(self.session, self.account_id, self.config)
            if not wizard.done:
                await update.effective_message.reply_text(await wizard.message(text))
                return
            db = PennyDB(self.session.database)
            try:
                preferences = Preferences(db, self.account_id)
                reply = preferences.handle(text, today()) if preferences.handles(text) else None
            finally:
                db.close()
            if reply is not None:
                await update.effective_message.reply_text(reply)
                return
            if not text.startswith("/") or text.strip() in ("/balance", "/saldo"):
                question = "What is my current account balance?" if text.strip() in ("/balance", "/saldo") else text
                await update.effective_message.reply_text(await self.ask_agent(question, wizard))
                return

        db = PennyDB(self.session.database)
        try:
            response = PennyService(db, self.account_id).handle_message(text)
        finally:
            db.close()

        await update.effective_message.reply_text(format_response(response))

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

        if self.config is not None:
            wizard = Wizard(self.session, self.account_id, self.config)
            if not wizard.done:
                response = wizard.receive_csv(destination) if suffix == ".csv" else wizard.prompt()
                await update.effective_message.reply_text(response)
                return

        db = PennyDB(self.session.database)
        try:
            response = PennyService(db, self.account_id).handle_file(destination)
        finally:
            db.close()

        await update.effective_message.reply_text(format_response(response))

    async def ask_agent(self, text, wizard):
        db = PennyDB(self.session.database)
        history_file = self.session.path / "conversation.json"
        history = messages_from_dict(json.loads(history_file.read_text(encoding="utf-8"))) if history_file.exists() else []
        clock = {"date": today()}
        sync_file = self.session.path / "bank_sync.json"
        last_sync = json.loads(sync_file.read_text(encoding="utf-8")).get("date") if sync_file.exists() else None

        async def answer(bank, stale=None):
            tools = [
            *bank_tools(db, bank, self.account_id, clock, stale),
            *finance_tools(db, bank, self.account_id, clock, stale),
            ]

            agent = Conversation(
                build_graph(self.config["model"], tools)
            )
            agent.history = history
            response = await agent.ask(text, clock["date"])
            history_file.write_text(json.dumps(messages_to_dict(agent.history), ensure_ascii=False, indent=2), encoding="utf-8")
            with (self.session.path / "agent_events.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps({"input": text, "model": self.config["model"], "response": response}, ensure_ascii=False) + "\n")
            return response["text"]

        try:
            if wizard.data["source"] == "csv":
                warning = "Some CSV rows were rejected; transaction history is incomplete." if wizard.data.get("rejected") else None
                reply = await answer(None, warning)
                return (warning + "\n" if warning else "") + reply
            async with AsyncExitStack() as stack:
                try:
                    mcp = await stack.enter_async_context(
                        synced_bank(self.session.path, db, self.account_id, clock["date"])
                    )
                except (OSError, RuntimeError, ValueError, ExceptionGroup):
                    warning = f"Bank unavailable; data may be out of date. Last sync: {last_sync or 'unknown'}."
                    return warning + "\n" + await answer(None, warning)
                return await answer(mcp)
        except Exception as exc:
            with (self.session.path / "agent_events.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps({"input": text, "error": type(exc).__name__}) + "\n")
            return "Penny could not answer right now. Please try again."
        finally:
            db.close()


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
    parse_time(config.get("proactive", {}).get("daily_time", "09:00"))
    session = TelegramSession.open(resolve(config["paths"]["output"]), resume, account_id)
    handlers = TelegramHandlers(session, account_id, allowed, config)

    async def start_proactive(application):
        scheduler = ProactiveScheduler(session, account_id, config, application.bot, allowed, resumed=bool(resume))
        application.bot_data["proactive_task"] = asyncio.create_task(scheduler.run())

    async def stop_proactive(application):
        task = application.bot_data.pop("proactive_task", None)
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    with capture_terminal(session.path / "run.log", append=True):
        print(f"Telegram session started at {datetime.now(timezone.utc).isoformat()}: {session.path}", flush=True)
        app = (Application.builder().token(token).post_init(start_proactive)
               .post_stop(stop_proactive).post_shutdown(stop_proactive).build())
        app.add_handler(CommandHandler(["start", "help", "balance", "saldo", "menu", "report", "budget"], handlers.message))
        app.add_handler(MessageHandler(filters.COMMAND, handlers.message))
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

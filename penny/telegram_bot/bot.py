"""Telegram adapter for Penny's session and shared service."""
import argparse
import asyncio
from contextlib import AsyncExitStack
from contextlib import suppress
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import uuid

from dotenv import load_dotenv
from langchain_core.messages import messages_from_dict, messages_to_dict
from telegram.ext import Application, CommandHandler, MessageHandler, filters

from penny.core.config import ROOT, load_config, resolve
from penny.storage.db import PennyDB
from penny.core.services import PennyService
from penny.core.session import TelegramSession, capture_terminal
from penny.core.dialogs.wizard import Wizard, today
from penny.core.dialogs.preferences import Preferences, MENU, unknown_command, unknown_command_message
from penny.core.dialogs.savings import Savings
from penny.bank.client import connect_bank
from penny.agent.tools.bank_tools import bank_tools
from penny.agent.graph import Conversation, build_graph
from penny.agent.tools.finance_tools import finance_tools
from penny.agent.tools.memory_tools import memory_tools
from penny.proactive.memory import Autonomy
from penny.proactive.cycle.scheduler import CentralScheduler
from penny.agent.tools.document_tools import document_tools
from penny.documents.ingestion.pipeline import DocumentPipeline
from penny.documents.review.dialog import DocumentReview, format_proposal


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
        # Ignore messages outside the one private chat configured for this bot.
        if not self.authorized(update):
            return

        text = update.effective_message.text
        if unknown_command(text):
            await update.effective_message.reply_text(unknown_command_message())
            return
        if text.strip().lower() == '/help':
            await update.effective_message.reply_text(MENU)
            return
        # Finish setup before routing messages to dialogs or the agent.
        if self.config is not None:
            wizard = Wizard(self.session, self.account_id, self.config)
            if not wizard.done:
                if text.strip().lower() == '/menu':
                    await update.effective_message.reply_text(MENU)
                    return
                await update.effective_message.reply_text(await wizard.message(text))
                return
            db = PennyDB(self.session.database)
            try:
                preferences = Preferences(db, self.account_id)
                review = DocumentReview(db, self.account_id)
                savings = Savings(db, self.account_id)
                from penny.proactive.commitments.dialog import CommitmentDialog
                from penny.agent.guardrails import local_model
                commitments = CommitmentDialog(db, self.account_id, local_model(self.config['model']) if self.config.get('model') else None)
                # Block conflicting drafts so "confirm" reaches the right flow.
                if review.state() and text.strip().lower() in ('/proactive', '/budget', '/savings'):
                    reply = 'Finish the current document review with confirm or cancel before changing settings.'
                elif commitments.store.draft() and text.strip().lower() in ('/proactive', '/budget', '/income', '/savings'):
                    reply = 'Finish or cancel the current commitment request before changing settings.'
                elif savings.draft() and text.strip().lower() in ('/proactive', '/budget', '/income'):
                    reply = 'Finish or cancel the current savings action before changing settings.'
                elif text.strip().lower() == '/savings' and (preferences.draft() or Autonomy(db, self.account_id).state()['wizard_step']):
                    reply = 'Finish or cancel the current configuration before opening savings.'
                elif not review.state() and not savings.draft() and not preferences.draft() and not Autonomy(db, self.account_id).state()['wizard_step'] and commitments.handles(text):
                    reply = await commitments.handle(text, today())
                elif not review.state() and not preferences.draft() and not Autonomy(db, self.account_id).state()['wizard_step'] and savings.handles(text):
                    try:
                        if text.strip().lower() == 'cancel':
                            reply = await savings.handle(text, None, today())
                        else:
                            async with connect_bank(self.session.path / 'bank.db') as bank:
                                reply = await savings.handle(text, bank, today())
                    except (OSError, RuntimeError, ValueError, ExceptionGroup):
                        reply = 'Savings operation could not be completed. Check the balance and try again, or cancel.'
                else:
                    reply = preferences.handle(text, today()) if preferences.handles(text) else None
                if reply is None:
                    reply = review.handle(text) if review.handles(text) else None
            finally:
                db.close()
            if reply is not None:
                await update.effective_message.reply_text(reply)
                return
            # Questions and /balance go through the conversational graph.
            if not text.startswith("/") or text.strip() == "/balance":
                question = "What is my current account balance?" if text.strip() == "/balance" else text
                await update.effective_message.reply_text(await self.ask_agent(question, wizard))
                return

        db = PennyDB(self.session.database)
        try:
            response = PennyService(db, self.account_id).handle_message(text)
        finally:
            db.close()

        await update.effective_message.reply_text(format_response(response))

    async def file(self, update, context):
        # Telegram photos and uploaded documents arrive through different fields.
        if not self.authorized(update):
            return

        document = getattr(update.effective_message, 'document', None)
        photos = getattr(update.effective_message, 'photo', None)
        if document is None and photos:
            suffix, file_id = '.jpg', photos[-1].file_id
        elif document is not None:
            suffix, file_id = Path(document.file_name or "").suffix.lower(), document.file_id
        else:
            return
        if suffix not in (".csv", ".json", ".pdf", ".png", ".jpg", ".jpeg"):
            await update.effective_message.reply_text("Unsupported format.")
            return

        if self.config is not None and suffix in ('.pdf', '.png', '.jpg', '.jpeg'):
            wizard = Wizard(self.session, self.account_id, self.config)
            if wizard.done:
                db = PennyDB(self.session.database)
                try:
                    if Preferences(db, self.account_id).draft():
                        await update.effective_message.reply_text('Finish or cancel the current configuration before uploading a document.')
                        return
                    if Savings(db, self.account_id).draft():
                        await update.effective_message.reply_text('Finish or cancel the savings action before uploading a document.')
                        return
                    if DocumentReview(db, self.account_id).state():
                        await update.effective_message.reply_text('Finish the current document review with confirm or cancel before uploading another document.')
                        return
                finally:
                    db.close()
        # Keep a local copy for the shared document or cash-import service.
        destination = self.session.uploads / (uuid.uuid4().hex + suffix)
        telegram_file = await context.bot.get_file(file_id)
        await telegram_file.download_to_drive(custom_path=str(destination))

        if self.config is not None:
            wizard = Wizard(self.session, self.account_id, self.config)
            if not wizard.done:
                await update.effective_message.reply_text(wizard.prompt())
                return

        db = PennyDB(self.session.database)
        try:
            if self.config is not None and suffix in ('.pdf', '.png', '.jpg', '.jpeg'):
                profile_id = db.get_account_info(self.account_id)['profile_id']
                pipeline = DocumentPipeline(db, profile_id)
                try:
                    response = PennyService(db, self.account_id, pipeline).handle_file(destination)
                except (ValueError, RuntimeError, OSError):
                    response = {'type': 'document_error', 'text': 'Could not extract this document. Check the file and OCR setup, then try again.'}
                if response.get('type') == 'document_proposal':
                    DocumentReview(db, self.account_id).start(response['document_id'])
                    response['text'] = format_proposal(response)
                elif response.get('type') == 'document_duplicate':
                    response['text'] = 'This document was already uploaded; its current status is ' + response['status'] + '.'
            else:
                response = PennyService(db, self.account_id).handle_file(destination)
        finally:
            db.close()

        await update.effective_message.reply_text(format_response(response))

    async def ask_agent(self, text, wizard):
        # Restore the conversation and build tools for this account and date.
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
            *document_tools(db, self.account_id, clock, allow_payment_updates=True),
            *memory_tools(db, self.account_id),
            ]

            agent = Conversation(
                build_graph(self.config["model"], tools, response_preference=Autonomy(db, self.account_id).state()['response_preference'])
            )
            agent.history = history
            response = await agent.ask(text, clock["date"])
            history_file.write_text(json.dumps(messages_to_dict(agent.history), ensure_ascii=False, indent=2), encoding="utf-8")
            with (self.session.path / "agent_events.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps({"input": text, "model": self.config["model"], "response": response}, ensure_ascii=False) + "\n")
            return response["text"]

        try:
            async with AsyncExitStack() as stack:
                try:
                    bank_path = self.session.path / 'bank.db'
                    if not bank_path.is_file():
                        raise FileNotFoundError('Bank database is missing')
                    mcp = await stack.enter_async_context(connect_bank(bank_path))
                except (OSError, RuntimeError, ValueError, ExceptionGroup):
                    # The local ledger can still answer, but the data may be stale.
                    warning = f"Bank unavailable; data may be out of date. Last sync: {last_sync or 'unknown'}."
                    return warning + "\n" + await answer(None, warning)
                stale = not last_sync or last_sync < (clock['date'] - timedelta(days=1)).isoformat()
                warning = f"Bank data may be out of date. Last sync: {last_sync or 'unknown'}." if stale else None
                return await answer(mcp, warning)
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
    session = TelegramSession.open(resolve(config["paths"]["output"]), resume, account_id)
    handlers = TelegramHandlers(session, account_id, allowed, config)

    async def start_proactive(application):
        scheduler = CentralScheduler(session, account_id, config, application.bot, allowed, resumed=bool(resume))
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
        app.add_handler(CommandHandler(["start", "help", "balance", "menu", "proactive", "income", "budget", "savings", "commitments"], handlers.message))
        app.add_handler(MessageHandler(filters.COMMAND, handlers.message))
        app.add_handler(MessageHandler(filters.Document.ALL, handlers.file))
        app.add_handler(MessageHandler(filters.PHOTO, handlers.file))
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

"""Find private chat IDs from pending Telegram messages."""
import json
import os
from urllib.error import URLError
from urllib.request import urlopen

from dotenv import load_dotenv

from penny.core.config import ROOT


def main():
    load_dotenv(ROOT / ".env", override=False)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("Add TELEGRAM_BOT_TOKEN to .env first.")
        return 1

    try:
        with urlopen(f"https://api.telegram.org/bot{token}/getUpdates", timeout=15) as response:
            data = json.load(response)
    except (URLError, OSError, ValueError):
        print("Could not reach Telegram. Check your token and internet connection, and stop the bot before retrying.")
        return 1

    chat_ids = set()
    for update in data.get("result", []):
        chat = update.get("message", {}).get("chat", {})
        if chat.get("type") == "private" and "id" in chat:
            chat_ids.add(chat["id"])

    if not chat_ids:
        print("No private messages found. Send /start to your bot and run this command again.")
        return 0

    for chat_id in sorted(chat_ids):
        print(f"Private chat ID: {chat_id}")
    print("Add your chat ID to TELEGRAM_CHAT_ID in .env.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

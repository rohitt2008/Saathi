"""Find the chat ID of the family Telegram group.

1. Create a bot with @BotFather, put its token in .env as TELEGRAM_BOT_TOKEN.
2. Add the bot to your family group and send any message in the group.
3. Run:  python scripts/get_telegram_chat_id.py
4. Copy the ID it prints into .env as TELEGRAM_CHAT_ID.
   Then run it with --test to send a test message.
"""

import os
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()
token = os.getenv("TELEGRAM_BOT_TOKEN")
if not token:
    sys.exit("Set TELEGRAM_BOT_TOKEN in .env first.")

base = f"https://api.telegram.org/bot{token}"

if "--test" in sys.argv:
    chat = os.getenv("TELEGRAM_CHAT_ID")
    if not chat:
        sys.exit("Set TELEGRAM_CHAT_ID in .env first.")
    r = httpx.post(f"{base}/sendMessage", json={"chat_id": chat, "text": "✅ Saathi test message"})
    print(r.status_code, r.json())
    sys.exit()

updates = httpx.get(f"{base}/getUpdates", timeout=15).json()
if not updates.get("ok"):
    sys.exit(f"Telegram said: {updates}")

chats = {}
for u in updates.get("result", []):
    msg = u.get("message") or u.get("my_chat_member") or u.get("channel_post") or {}
    chat = msg.get("chat")
    if chat:
        chats[chat["id"]] = chat.get("title") or chat.get("username") or chat.get("first_name")

if not chats:
    print("No chats found. Send a message in the group (after adding the bot) and run again.")
    print("If it's a group, you may need to turn off privacy mode in @BotFather (/setprivacy).")
for cid, name in chats.items():
    print(f"{cid}\t{name}")

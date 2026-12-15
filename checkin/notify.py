"""Sends messages to the family's Telegram group.

Needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env. Without them the message is
printed to the console instead, so the rest of the demo still works.
"""

from __future__ import annotations

import os

import httpx
from loguru import logger


def telegram_configured() -> bool:
    return bool(os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID"))


async def send_family_message(text: str) -> bool:
    """Returns True only if Telegram confirmed delivery."""
    if not telegram_configured():
        logger.warning("Telegram not configured; message NOT sent to family:\n" + text)
        return False

    url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage"
    payload = {"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text}
    for attempt in (1, 2):  # one retry: a first network failure often clears
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                r = await client.post(url, json=payload)
            if r.status_code == 200 and r.json().get("ok"):
                return True
            logger.error(f"Telegram refused message (attempt {attempt}): {r.status_code} {r.text}")
            if 400 <= r.status_code < 500:
                return False  # bad token / chat id: retrying won't help
        except httpx.HTTPError as e:
            logger.error(f"Telegram request failed (attempt {attempt}): {e}")
    return False

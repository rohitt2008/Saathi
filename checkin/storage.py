"""Where check-ins end up.

Always: one row per call in data/checkins.csv, and the full transcript in data/transcripts/.
Optionally: the same row appended to a Google Sheet, if GOOGLE_SHEET_ID and
GOOGLE_SERVICE_ACCOUNT_FILE are set in .env. The CSV is written first so a Sheets
outage never loses a check-in.
"""

from __future__ import annotations

import asyncio
import csv
import os
from pathlib import Path

from loguru import logger

COLUMNS = [
    "timestamp",
    "patient",
    "status",  # complete | partial | incomplete
    "taken",
    "missed",
    "unsure",
    "not_due_yet",
    "feeling",
    "symptoms",
    "urgent_alerts",
    "message_for_family",
    "summary",
    "transcript_file",
]

DATA_DIR = Path(os.getenv("CHECKIN_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))


def _csv_path() -> Path:
    return DATA_DIR / "checkins.csv"


def append_csv(row: dict) -> Path:
    path = _csv_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        if new_file:
            writer.writeheader()
        writer.writerow({c: row.get(c, "") for c in COLUMNS})
    return path


def _append_sheet_sync(row: dict) -> None:
    import gspread  # imported lazily so the app runs without Google set up

    gc = gspread.service_account(filename=os.environ["GOOGLE_SERVICE_ACCOUNT_FILE"])
    ws = gc.open_by_key(os.environ["GOOGLE_SHEET_ID"]).sheet1
    if not ws.row_values(1):
        ws.append_row(COLUMNS)
    ws.append_row([str(row.get(c, "")) for c in COLUMNS], value_input_option="RAW")


def sheet_configured() -> bool:
    return bool(os.getenv("GOOGLE_SHEET_ID") and os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE"))


async def save_row(row: dict) -> dict:
    """Write the row everywhere configured. Returns where it was written."""
    result = {"csv": False, "sheet": None}
    try:
        append_csv(row)
        result["csv"] = True
    except Exception as e:  # never let logging crash the call
        logger.exception(f"CSV write failed: {e}")

    if sheet_configured():
        try:
            await asyncio.to_thread(_append_sheet_sync, row)
            result["sheet"] = True
        except Exception as e:
            logger.exception(f"Google Sheet write failed: {e}")
            result["sheet"] = False
    return result


def save_transcript(stamp: str, lines: list[str]) -> str:
    folder = DATA_DIR / "transcripts"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{stamp}.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f"transcripts/{path.name}"

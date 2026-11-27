"""Telegram bot: paste a MapTap share message, it lands in a Google Sheet.

Expected message (emoji after each score are fine, link formatting is fine):

    www.maptap.gg October 27
    97 93 100 96 95
    Final score: 963
"""
import asyncio
import logging
import os
import re
from datetime import date, datetime, timedelta
from datetime import time
from zoneinfo import ZoneInfo
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

import gspread
from telegram import Update
from telegram.ext import Application, ContextTypes, MessageHandler, filters

TOKEN = os.environ["TELEGRAM_TOKEN"]
SHEET_ID = os.environ["SHEET_ID"]  # the long ID in the sheet's URL
CREDS_FILE = os.environ.get("GOOGLE_CREDS", "service_account.json")
WORKSHEET = os.environ.get("WORKSHEET", "Ryszard Zone")

HEADER = ["Date", "User", "R1", "R2", "R3", "R4", "R5", "Final score", "Logged at"]

MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
DATE_RE = re.compile(rf"\b({MONTHS})[a-z]*\.?\s+(\d{{1,2}})\b", re.I)
FINAL_RE = re.compile(r"final score:?\s*(\d{1,4})", re.I)

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("maptap-bot")

# Greetings section -----------------------------------

async def good_morning(context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=int(os.environ["CHAT_ID"]), text="Good morning Nitaj! <3")

async def good_night(context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=int(os.environ["CHAT_ID"]), text="Good night Nitaj! <3")

async def show_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text=f"Chat ID: {update.effective_chat.id}")

#-----------------------------------------------------------


def open_worksheet() -> gspread.Worksheet:
    gc = gspread.service_account(filename=CREDS_FILE)
    sh = gc.open_by_key(SHEET_ID)

    def norm(s: str) -> str:
        return " ".join(s.split()).casefold()

    log.info("Tabs in sheet: %s", [w.title for w in sh.worksheets()])
    ws = next((w for w in sh.worksheets() if norm(w.title) == norm(WORKSHEET)), None)
    if ws is None:
        ws = sh.add_worksheet(title=WORKSHEET, rows=1000, cols=len(HEADER))
    if ws.row_values(1) != HEADER:
        ws.update(range_name="A1", values=[HEADER])
    return ws


def parse_date(month: str, day: str) -> date | None:
    """The share text has no year, so assume the current one."""
    today = date.today()
    try:
        d = datetime.strptime(f"{month[:3].title()} {day} {today.year}", "%b %d %Y").date()
    except ValueError:
        return None
    # Late-December score posted just after New Year, and similar edge cases
    if d > today + timedelta(days=2):
        d = d.replace(year=today.year - 1)
    return d


def parse_maptap(text: str):
    """Return (date, [5 round scores], final) or None if this isn't a MapTap share."""
    start = text.lower().find("maptap")
    if start == -1:
        return None

    date_m = DATE_RE.search(text, start)
    final_m = FINAL_RE.search(text, start)
    if not date_m or not final_m or final_m.start() < date_m.end():
        return None

    d = parse_date(date_m.group(1), date_m.group(2))
    if d is None:
        return None

    middle = text[date_m.end():final_m.start()]
    rounds = [int(n) for n in re.findall(r"\d{1,3}", middle)]
    if len(rounds) != 5:
        return None

    return d, rounds, int(final_m.group(1))


def upsert_row(ws: gspread.Worksheet, row: list) -> str:
    """One row per user per day: re-sending the same day updates it."""
    existing = ws.get_all_values()
    for i, r in enumerate(existing[1:], start=2):
        if r[:2] == [str(row[0]), str(row[1])]:
            ws.update(range_name=f"A{i}", values=[row], value_input_option="RAW")
            return "Updated"
    ws.append_row(row, value_input_option="RAW")
    return "Saved"


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    text = msg.text or ""
    log.info("Got message: %r", text)

    parsed = parse_maptap(text)
    if not parsed:
        log.info("Ignored: not recognised as a MapTap share")
        return  # stay silent so it's safe in group chats

    d, rounds, final = parsed
    user = update.effective_user.full_name
    row = [d.isoformat(), user, *rounds, final, datetime.now().isoformat(timespec="seconds")]

    try:
        action = await asyncio.to_thread(upsert_row, context.bot_data["ws"], row)
    except Exception:
        log.exception("Sheets write failed")
        await context.bot.send_message(chat_id=msg.chat_id, text="Couldn't write to the sheet, check the bot logs.")
        return

    await context.bot.send_message(
    chat_id=msg.chat_id,
    text=f"{action} {d:%d %b}: {final} ({' '.join(map(str, rounds))})",
)


def main():
    app = (
        Application.builder()
        .token(TOKEN)
        .connect_timeout(30)
        .read_timeout(30)
        .write_timeout(30)
        .pool_timeout(30)
        .get_updates_connect_timeout(30)
        .get_updates_read_timeout(30)
        .get_updates_write_timeout(30)
        .get_updates_pool_timeout(30)
        .build()
    )
    app.bot_data["ws"] = open_worksheet()
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))

    app.add_handler(CommandHandler("id", show_id))

    app.job_queue.run_daily(good_morning, time(8, 0, tzinfo=ZoneInfo("Europe/London")))
    app.job_queue.run_daily(good_night, time(22, 0, tzinfo=ZoneInfo("Europe/London")))

    log.info("Bot started, waiting for messages...")
    app.run_polling()  # blocks until you press Ctrl+C


if __name__ == "__main__":
    main()
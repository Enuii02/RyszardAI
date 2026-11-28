"""
MapTap Telegram bot
===================

What this bot does
------------------
1. Someone pastes their MapTap share message into a Telegram chat.
2. The bot reads out the date, the five round scores and the final score.
3. It saves them as a row in a Google Sheet (one row per person per day).
4. It replies with a short confirmation.

It also sends a scheduled "good morning" and "good night" message every day.

Example of a message the bot understands (emoji after each score are fine,
and the link can be formatted however Telegram decides to format it):

    www.maptap.gg October 27
    97 93 100 96 95
    Final score: 963

How the code is organised (top to bottom)
-----------------------------------------
    1. Imports and configuration
    2. Greeting helpers (scheduled messages and the /id command)
    3. Google Sheets helpers (open the sheet, save a row)
    4. Parsing helpers (turn the message text into data)
    5. The Telegram message handler (glues everything together)
    6. main() (starts the bot)

Environment variables (see the table below) hold all secrets and settings,
so nothing private is ever written in the code itself.

    TELEGRAM_TOKEN  required  Bot token from @BotFather
    SHEET_ID        required  The long ID in the Google Sheet's URL
    CHAT_ID         required  Chat that receives the morning/night greetings
                              (send /id to the bot to find yours)
    GOOGLE_CREDS    optional  Path to the service account JSON file
                              (default: service_account.json)
    WORKSHEET       optional  Name of the tab to write to
                              (default: Ryszard Zone)
"""

# ---------------------------------------------------------------------------
# 1. IMPORTS AND CONFIGURATION
# ---------------------------------------------------------------------------

# Standard library
import asyncio
import logging
import os
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo  # lets us say "8am London time" properly

# Third-party libraries
import gspread  # talks to Google Sheets
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# Settings read from environment variables.
# os.environ["X"] crashes at startup if X is missing, which is what we want
# for required settings: better to fail loudly now than half work later.
TOKEN = os.environ["TELEGRAM_TOKEN"]
SHEET_ID = os.environ["SHEET_ID"]

# os.environ.get("X", default) uses the default if X is not set.
CREDS_FILE = os.environ.get("GOOGLE_CREDS", "service_account.json")
WORKSHEET = os.environ.get("WORKSHEET", "Ryszard Zone")

# The column titles in row 1 of the sheet. The order here is the order of
# the values we write for each score (see on_message).
HEADER = ["Date", "User", "R1", "R2", "R3", "R4", "R5", "Final score", "Logged at"]

# --- Regular expressions (patterns used to pull data out of text) ---------

# Month names are matched by their first three letters, so "Oct", "October"
# and "Oct." all work. The part after the month is the day number.
#   \b          = word boundary (avoids matching inside other words)
#   [a-z]*\.?   = the rest of the month name, plus an optional full stop
#   \s+         = one or more spaces
#   (\d{1,2})   = the day, 1 or 2 digits
MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
DATE_RE = re.compile(rf"\b({MONTHS})[a-z]*\.?\s+(\d{{1,2}})\b", re.I)

# Matches "Final score: 963" (the colon is optional, case does not matter).
FINAL_RE = re.compile(r"final score:?\s*(\d{1,4})", re.I)

# --- Logging ---------------------------------------------------------------
# Logs are printed to the terminal so you can see what the bot is doing.
logging.basicConfig(level=logging.INFO)
# The HTTP library is very chatty at INFO level, so quieten it down.
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("maptap-bot")


# ---------------------------------------------------------------------------
# 2. GREETINGS SECTION
# ---------------------------------------------------------------------------
# These functions are "jobs": the scheduler in main() calls them at set times.


async def good_morning(context: ContextTypes.DEFAULT_TYPE):
    """Send the morning greeting to the chat given by CHAT_ID."""
    await context.bot.send_message(
        chat_id=int(os.environ["CHAT_ID"]),
        text="Good morning Nitaj! <3",
    )


async def good_night(context: ContextTypes.DEFAULT_TYPE):
    """Send the night greeting to the chat given by CHAT_ID."""
    await context.bot.send_message(
        chat_id=int(os.environ["CHAT_ID"]),
        text="Good night Nitaj! <3",
    )


async def show_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle the /id command: reply with the current chat's ID.

    Use this once to find the number to put in the CHAT_ID variable.
    """
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text=f"Chat ID: {update.effective_chat.id}",
    )


# ---------------------------------------------------------------------------
# 3. GOOGLE SHEETS HELPERS
# ---------------------------------------------------------------------------


def open_worksheet() -> gspread.Worksheet:
    """Connect to Google Sheets and return the tab we write scores to.

    Steps:
      1. Log in using the service account credentials file.
      2. Open the spreadsheet by its ID.
      3. Find the tab called WORKSHEET (creating it if it doesn't exist).
      4. Make sure row 1 contains the right column headers.
    """
    gc = gspread.service_account(filename=CREDS_FILE)
    sh = gc.open_by_key(SHEET_ID)

    def norm(s: str) -> str:
        """Normalise a tab name so tiny differences don't matter.

        Collapses repeated spaces, trims the ends and ignores upper/lower
        case, so "Ryszard  Zone " matches "ryszard zone".
        """
        return " ".join(s.split()).casefold()

    log.info("Tabs in sheet: %s", [w.title for w in sh.worksheets()])

    # next(..., None) gives the first matching tab, or None if nothing matches.
    ws = next((w for w in sh.worksheets() if norm(w.title) == norm(WORKSHEET)), None)

    # No matching tab yet? Create one.
    if ws is None:
        ws = sh.add_worksheet(title=WORKSHEET, rows=1000, cols=len(HEADER))

    # Write the header row if it's missing or different from what we expect.
    if ws.row_values(1) != HEADER:
        ws.update(range_name="A1", values=[HEADER])

    return ws


def upsert_row(ws: gspread.Worksheet, row: list) -> str:
    """Save a row, but only keep ONE row per user per day.

    "Upsert" means "update if it exists, otherwise insert".
    If the same person sends a score for the same date again, their old row
    is overwritten instead of adding a duplicate.

    Returns "Updated" or "Saved" so the caller can tell the user what happened.
    """
    # Read every row currently in the sheet (a list of lists of strings).
    existing = ws.get_all_values()

    # Skip the header (existing[0]) and look at each data row.
    # start=2 because sheet rows are numbered from 1 and row 1 is the header,
    # so the first data row is sheet row 2.
    for sheet_row_number, existing_row in enumerate(existing[1:], start=2):
        # The first two columns are Date and User. Same date and user = duplicate.
        # Sheet values are always text, so we compare against str() versions.
        if existing_row[:2] == [str(row[0]), str(row[1])]:
            ws.update(
                range_name=f"A{sheet_row_number}",
                values=[row],
                value_input_option="RAW",  # store exactly what we send, no auto-formatting
            )
            return "Updated"

    # No match found, so add a new row at the bottom.
    ws.append_row(row, value_input_option="RAW")
    return "Saved"


# ---------------------------------------------------------------------------
# 4. PARSING HELPERS
# ---------------------------------------------------------------------------


def parse_date(month: str, day: str) -> date | None:
    """Turn a month name and day number into a proper date.

    The MapTap share text has no year, so we assume the current one.
    Returns None if the date is impossible (for example "Feb 30").
    """
    today = date.today()
    try:
        # Take the first 3 letters of the month ("October" -> "Oct") and let
        # Python build a date from "Oct 27 2026".
        d = datetime.strptime(f"{month[:3].title()} {day} {today.year}", "%b %d %Y").date()
    except ValueError:
        return None

    # Edge case: someone posts a late-December score just after New Year.
    # Assuming "this year" would put Dec 31 almost a year in the future,
    # so if the date is more than 2 days ahead we assume last year instead.
    if d > today + timedelta(days=2):
        d = d.replace(year=today.year - 1)

    return d


def parse_maptap(text: str):
    """Extract the data from a MapTap share message.

    Returns a tuple (date, [five round scores], final score),
    or None if the text doesn't look like a MapTap share.
    """
    # 1. The message must mention "maptap" somewhere. Everything we look for
    #    must come after that point.
    start = text.lower().find("maptap")
    if start == -1:
        return None

    # 2. Find the date ("October 27") and the final score ("Final score: 963").
    date_m = DATE_RE.search(text, start)
    final_m = FINAL_RE.search(text, start)

    # Both must exist, and the date must come BEFORE the final score.
    if not date_m or not final_m or final_m.start() < date_m.end():
        return None

    # 3. Convert the matched month and day into a real date.
    d = parse_date(date_m.group(1), date_m.group(2))
    if d is None:
        return None

    # 4. The round scores sit between the date and the final score:
    #
    #        www.maptap.gg October 27
    #        97 93 100 96 95            <-- this part ("the middle")
    #        Final score: 963
    #
    #    Grab every number (1 to 3 digits) in that stretch of text.
    middle = text[date_m.end():final_m.start()]
    rounds = [int(n) for n in re.findall(r"\d{1,3}", middle)]

    # MapTap has exactly 5 rounds. Anything else means we misread the message.
    if len(rounds) != 5:
        return None

    return d, rounds, int(final_m.group(1))


# ---------------------------------------------------------------------------
# 5. TELEGRAM MESSAGE HANDLER
# ---------------------------------------------------------------------------


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Called for every ordinary text message the bot can see.

    If the message is a MapTap share, save it and confirm.
    Otherwise do nothing at all.
    """
    msg = update.effective_message
    text = msg.text or ""  # "or ''" protects against messages with no text
    log.info("Got message: %r", text)

    # Try to read the message as a MapTap share.
    parsed = parse_maptap(text)
    if not parsed:
        log.info("Ignored: not recognised as a MapTap share")
        return  # stay silent so the bot is safe to use in group chats

    d, rounds, final = parsed
    user = update.effective_user.full_name

    # Build the row in the same order as HEADER:
    # Date, User, R1..R5, Final score, Logged at.
    row = [
        d.isoformat(),  # e.g. "2026-10-27"
        user,
        *rounds,  # the * "unpacks" the list into 5 separate values
        final,
        datetime.now().isoformat(timespec="seconds"),  # when the bot saved it
    ]

    try:
        # Google Sheets calls are slow and "blocking": they would freeze the
        # whole bot while waiting. asyncio.to_thread runs the call in a
        # background thread so the bot stays responsive.
        action = await asyncio.to_thread(upsert_row, context.bot_data["ws"], row)
    except Exception:
        # Something went wrong (network, permissions, quota...).
        # Log the full error for the developer, tell the user briefly.
        log.exception("Sheets write failed")
        await context.bot.send_message(
            chat_id=msg.chat_id,
            text="Couldn't write to the sheet, check the bot logs.",
        )
        return

    # Confirm to the user, e.g. "Saved 27 Oct: 963 (97 93 100 96 95)"
    await context.bot.send_message(
        chat_id=msg.chat_id,
        text=f"Data consumed.\n{action} {d:%d %b}: {final} ({' '.join(map(str, rounds))})",
    )


# ---------------------------------------------------------------------------
# 6. MAIN: BUILD THE BOT AND START IT
# ---------------------------------------------------------------------------


def main():
    # Build the Telegram application. The many 30 second timeouts make the
    # bot more patient on slow or flaky connections.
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

    # Connect to the Google Sheet once at startup and keep the worksheet in
    # bot_data, a shared dictionary every handler can read from.
    app.bot_data["ws"] = open_worksheet()

    # Handlers: "when X happens, run function Y".
    # 1) Any plain text message (not a /command) goes to on_message.
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))
    # 2) The /id command goes to show_id.
    app.add_handler(CommandHandler("id", show_id))

    # Scheduled jobs: run these every day at 08:00 and 22:00 London time.
    # (This needs the "job-queue" extra: pip install "python-telegram-bot[job-queue]")
    app.job_queue.run_daily(good_morning, time(8, 0, tzinfo=ZoneInfo("Europe/London")))
    app.job_queue.run_daily(good_night, time(22, 0, tzinfo=ZoneInfo("Europe/London")))

    log.info("Bot started, waiting for messages...")
    app.run_polling()  # keeps asking Telegram for new messages; stop with Ctrl+C


# This only runs when you start the file directly (python maptap_bot.py),
# not when another file imports it.
if __name__ == "__main__":
    main()
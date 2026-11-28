# MapTap Telegram Bot

A Telegram bot that reads MapTap share messages sent in a chat and logs the scores to a Google Sheet.

Paste a share message like this into a chat with the bot (or a group it is in):

```
www.maptap.gg November 23
97 93 100 96 95
Final score: 963
```

The bot parses the date, the five round scores and the final score, then writes one row to your sheet. Sending the same day again updates your existing row instead of adding a duplicate. Any message that is not a MapTap share is ignored, so it is safe to use in a group chat.

Columns written to the sheet:

| Date | User | R1 | R2 | R3 | R4 | R5 | Final score | Logged at |
|------|------|----|----|----|----|----|-------------|-----------|

## Project files

```
MapTap/
  bot.py               the bot
  requirements.txt     Python dependencies
  .env                 your secrets and settings (you create this, never commit it)
  service_account.json Google credentials (you download this, never commit it)
```

## Requirements

- Python 3.11 or newer
- A Telegram account
- A Google account

## 1. Install

From the project folder, create a virtual environment and install the dependencies.

Linux or macOS:

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
```

Windows (PowerShell):

```powershell
python -m venv venv
.\venv\Scripts\pip install -r requirements.txt
```

If you want the bot to read `.env` by itself, also install `python-dotenv` (see step 4):

```bash
./venv/bin/pip install python-dotenv
```

## 2. Create the Telegram bot and get its token

1. Open Telegram and message **@BotFather**.
2. Send `/newbot` and follow the prompts to choose a name and username.
3. BotFather replies with a token that looks like `123456789:AAH...`. Copy only the token itself. Do not include any timestamp or link formatting that your chat app may add around it.
4. If you want the bot to work in a group, send `/setprivacy` to BotFather, choose your bot, and select **Disable**. Then remove the bot from the group and add it again. Without this, a bot in a group only sees commands, not normal messages.

If you ever paste the token somewhere public, send `/revoke` to BotFather to get a new one.

## 3. Get the Google credentials JSON (service_account.json)

The bot writes to your sheet as a "service account", which is a robot Google account with its own key file.

1. Go to the [Google Cloud Console](https://console.cloud.google.com/) and create a project (or pick an existing one).
2. Open **APIs & Services**, then **Library**, search for **Google Sheets API** and click **Enable**.
3. Open **IAM & Admin**, then **Service Accounts**, and click **Create service account**. Give it any name and finish the wizard. You can skip the optional role and access steps.
4. Click the email address of the service account you just created.
5. Open the **Keys** tab, click **Add key**, then **Create new key**, choose **JSON** and click **Create**.
6. A `.json` file downloads straight away. Google does not keep a copy, so if you lose it you must create a new key.
7. Rename the file to `service_account.json` and put it in the project folder next to `bot.py`. On Windows, make sure it did not become `service_account.json.json` because file extensions are hidden.

### Share the sheet with the service account

1. Open the `service_account.json` file in a text editor and copy the value of `client_email`. It ends in `iam.gserviceaccount.com`.
2. Open your Google Sheet, click **Share**, paste that address and give it **Editor** access.

Without this step the bot gets a permission error.

### Find your sheet ID

Open the sheet in your browser and look at the address bar:

```
https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz1234567890/edit#gid=0
```

The sheet ID is only the part between `/d/` and `/edit`. Do not include the slashes or the words `spreadsheets/d/`.

## 4. Create the .env file

Create a file called `.env` in the project folder:

```
TELEGRAM_TOKEN=123456789:AAH-your-token-here
SHEET_ID=1AbCdEfGhIjKlMnOpQrStUvWxYz1234567890
WORKSHEET="Ryszard zone"
GOOGLE_CREDS=service_account.json
```

| Variable | Required | Meaning |
|----------|----------|---------|
| `TELEGRAM_TOKEN` | yes | The token from BotFather |
| `SHEET_ID` | yes | The ID from the sheet URL, nothing else |
| `WORKSHEET` | no | Name of the tab to write to. Created automatically if it does not exist. Defaults to the value set in `bot.py` |
| `GOOGLE_CREDS` | no | Path to the credentials file. Defaults to `service_account.json` in the folder you run the bot from |
| `CHAT_ID` | only for scheduled messages | The chat the morning and night messages are sent to. Group IDs are negative numbers |
| `LLM_URL`, `LLM_KEY`, `LLM_MODEL` | only for the optional `/ask` command | Endpoint, key and model name of the language model provider |

Notes:

- No spaces around the `=`.
- Put quotes around any value that contains a space, such as `WORKSHEET="Ryszard zone"`.
- Keep one line per variable and do not repeat a variable.

### Loading the .env file

Python does not read `.env` on its own. Pick one of these:

**Option A: python-dotenv (works on every system).** Install it as shown in step 1, then add these two lines near the top of `bot.py`, before the line that reads `TELEGRAM_TOKEN`:

```python
from dotenv import load_dotenv
load_dotenv()
```

**Option B: load it in your shell before running.**

Linux or macOS:

```bash
set -a; source .env; set +a
```

Windows PowerShell has no equivalent, so set each variable by hand in the same window you run the bot from:

```powershell
$env:TELEGRAM_TOKEN="123456789:AAH-your-token-here"
$env:SHEET_ID="1AbCdEfGhIjKlMnOpQrStUvWxYz1234567890"
```

Variables set this way only last for that terminal window.

## 5. Run it

Linux or macOS:

```bash
./venv/bin/python bot.py
```

Windows (PowerShell):

```powershell
.\venv\Scripts\python.exe bot.py
```

You should see `Bot started, waiting for messages...` and the terminal will stay busy. That is normal, because the bot keeps running and waiting for messages. Stop it with Ctrl+C.

## 6. Test it

Open your bot in Telegram, press **Start** and send the example message from the top of this file. The bot replies with something like `Saved 23 Nov: 963 (97 93 100 96 95)`, and a new row appears in your sheet's tab.

## Troubleshooting

| Problem | Likely cause and fix |
|---------|----------------------|
| `KeyError: 'TELEGRAM_TOKEN'` | The environment variables are not loaded. See "Loading the .env file". |
| `FileNotFoundError: service_account.json` | The file is not in the folder you run the bot from, or it is named `service_account.json.json`. |
| `404 Not Found` or `InvalidToken` | The token is wrong, has extra characters on the end, or has been revoked. Copy it again from BotFather. |
| Google "Page not found" or `APIError [-1]` | `SHEET_ID` contains more than the ID. Use only the part between `/d/` and `/edit`. |
| Permission error (403) from Google | The sheet is not shared with the `client_email` as an Editor. |
| "A sheet with the name ... already exists" | The tab exists with slightly different capitalisation or spacing. Rename the tab to match `WORKSHEET` exactly. |
| `429 Too Many Requests` from Telegram | Telegram is rate limiting the token. Stop every running copy of the bot, wait a few minutes, and make sure only one copy uses the token. |
| Bot runs but never replies in a group | Privacy mode is still on. Disable it in BotFather and re-add the bot to the group. |
| Nothing happens when you send a message | Check the terminal for `Got message:` lines. If there are none, the bot is not receiving messages. If the line appears with no reply, the message was not recognised as a MapTap share. |

## Security

Never commit `.env` or `service_account.json` to git. Add this `.gitignore` to the project:

```
.env
service_account.json
venv/
__pycache__/
```

The bot logs request details. If you share logs or screenshots, check that your token is not visible first. Adding `logging.getLogger("httpx").setLevel(logging.WARNING)` after `logging.basicConfig(...)` in `bot.py` stops the token appearing in the logs.

## Running it permanently

To keep the bot running after you close the terminal and start it automatically at boot, run it as a service. On Linux this is a systemd unit that points at `venv/bin/python bot.py` and loads `.env` with `EnvironmentFile=`. Use `Restart=always` so it comes back after a crash.

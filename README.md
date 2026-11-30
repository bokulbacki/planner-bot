# Telegram Planner Bot

A personal task agent that texts you on Telegram:

- **☀️ Every morning:** your numbered list (overdue, today, anytime)
- **🌙 Every evening:** what you finished, plus what's left, with an option to roll it to tomorrow
- **💬 Anytime:** reply in plain English to add, finish, move, rename, prioritize or delete tasks

```
☀️ Good morning! Here's today:

⚠️ Overdue
1. renew registration · Fri

📅 Today (Mon Nov 30)
2. 🔴 finish Q4 report
3. call dentist

🗂 Anytime
4. groceries

You:  done 3, report in progress, push 1 to thursday, add gym tonight

Bot:  ✅ call dentist
      🔄 finish Q4 report: in progress
      📅 renew registration → Thu
      ➕ gym · today
      (…updated list…)
```

Everything is free and open source: Python, SQLite, [python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot) (LGPL), and optionally [Ollama](https://ollama.com) for a local AI model. No public URL or webhook is needed, because the bot polls Telegram.

---

## Setup (about 15 minutes)

**1. Create the bot.** In Telegram, message **@BotFather** → `/newbot` → pick a name. It gives you a token like `123456789:AA…`. Keep it private.

**2. Install** (Python 3.10+):
```bash
cd planner-bot
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                    # then paste your token into .env
```

**3. Run it and say hi:**
```bash
python bot.py
```
Open your bot in Telegram and send `/start`. It replies with your **user id**. Put that in `ALLOWED_USER_IDS` in `.env` so nobody else can use your bot, then restart.

**4. Test it** (optional): `python -m unittest test_core.py`

---

## What you can say

| You type | It does |
|---|---|
| `add call dentist tomorrow` | New task due tomorrow |
| `add finish report fri !` | `!` or `urgent` or `high priority` = 🔴 |
| `add eggs, milk, bread` | Three tasks |
| `water plants` | Unrecognized text becomes a new task |
| `done 2` · `done 1-3` · `done 1, 4` · `report done` · `finished the report` | Complete |
| `start 3` · `report in progress` | 🔄 In progress |
| `move 2 to friday` · `push 4` | Reschedule (`push` with no date means tomorrow) |
| `rename 2 to call Dr. Lee` | Edit the title |
| `prioritize 3` · `2 low priority` | Change priority |
| `undo 2` | Reopen a finished task |
| `delete 5` | Remove |
| `list` · `all` · `recap` · `roll` · `help` · `stop` | Views and controls |

Dates: `today`, `tonight`, `tomorrow`, `mon`–`sun`, `next fri`, `in 3 days`, `next week`, `weekend`, `12/15`, `2026-12-15`.

Chain commands with commas or "and": `done 1 and 3, push 2 to thu, add gym`.

**Numbers always refer to the last list the bot showed you.** Every change re-sends the updated list, so the numbers stay in sync with what's on your screen.

## Optional: smarter understanding with a free local AI

The built-in parser covers the phrasings above. For looser messages ("knocked out the dentist thing, also need milk tmrw"), you can plug in a free open-source model running on your own machine:

```bash
# install Ollama from https://ollama.com, then:
ollama pull llama3.2
```
Set `OLLAMA_MODEL=llama3.2` in `.env`. The bot asks the model only when the built-in rules can't understand a message, and it still checks the model's output against its own parser before changing anything.

## Hosting it free in the cloud (24/7)

The bot has to stay running to send scheduled messages, so avoid hosts that put free apps to sleep. A free always-on VM works well:

1. Create a Google Cloud account (a card is required to verify identity) and go to **Compute Engine → VM instances → Create instance**.
2. Choose region **us-central1**, **us-east1** or **us-west1**, machine type **e2-micro**, and a **Debian** boot disk with the **standard persistent disk** type. That combination is covered by Google's Always Free tier. Also set a budget alert under Billing as a safety net.
3. Click **SSH** next to the new VM and paste:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/bokulbacki/planner-bot/main/deploy/setup.sh | bash
   ```
   It asks for your bot token and times, installs everything, and starts the bot as a service that survives reboots. Re-run the same command anytime to pull updates.

The same script works on an Oracle Cloud Always Free VM (Ubuntu) or a Raspberry Pi.

### Manual service setup

If you'd rather set it up by hand on Linux, create `/etc/systemd/system/planner-bot.service`:
```ini
[Unit]
Description=Telegram planner bot
After=network-online.target

[Service]
WorkingDirectory=/home/YOU/planner-bot
ExecStart=/home/YOU/planner-bot/.venv/bin/python bot.py
Restart=always

[Install]
WantedBy=multi-user.target
```
```bash
sudo systemctl enable --now planner-bot
journalctl -u planner-bot -f      # logs
```

Your tasks live in `tasks.db` (SQLite). Back up that one file and you've backed up everything.

## Files

- `bot.py`: Telegram connection and the morning/evening schedule
- `core.py`: task storage, the plain-English parser and message formatting (standard library only)
- `test_core.py`: tests for the parser and task flows

## Ideas for later

Recurring tasks ("every monday"), reminders at a specific time, a weekly review, Google Calendar sync, and a switch to SMS. To move to SMS, swap `bot.py` for a small Twilio webhook. `core.handle_message()` stays exactly the same.

# Telegram Planner Bot

A personal to-do agent that lives in Telegram. **For users, getting started is one tap:** open the bot's link, press **Start**, and that's it. There's no app to install, no account to create and no setup.

- **☀️ Every morning:** your numbered list (overdue, today, anytime)
- **🌙 Every evening:** what you finished, plus anything left, with an option to roll it to tomorrow
- **💬 Anytime:** reply in plain English to add, finish, move, rename, prioritize or delete tasks
- **🌎 Your own schedule:** each user sets their own time zone and message times

```
☀️ Good morning! Here's today:

⚠️ Overdue
1. renew registration · Fri

📅 Today (Mon Nov 30)
2. 🔴 finish Q4 report
3. call dentist

You:  done 3, report in progress, push 1 to thursday, add gym tonight

Bot:  ✅ call dentist
      🔄 finish Q4 report: in progress
      📅 renew registration → Thu
      ➕ gym · today
```

---

## Owner setup (one time)

First, **create the bot in Telegram:** message **@BotFather** → `/newbot` → choose a name and a username (e.g. `MyPlannerBot`).
It gives you a **token**. Keep it private. Your users' link is `https://t.me/<username>`.

Then pick where it runs:

| | **Option A: Railway** | **Option B: Vercel + Supabase** |
|---|---|---|
| Cost | About $5/month | Free |
| Accounts | 1 | 3 (Vercel, Supabase, cron-job.org) |
| Setup | About 10 min | About 20 min |
| How it works | One program running 24/7 | Telegram calls Vercel per message; cron-job.org calls it every minute for scheduled messages |

### Option A: Deploy on Railway
Railway runs the bot 24/7 and keeps the database. You never manage a server, and every push to GitHub redeploys automatically. It costs about $5/month on the Hobby plan, which includes $5 of usage. A new account also comes with a free trial credit.

1. Sign in at **railway.com** with GitHub.
2. **New Project → Deploy from GitHub repo →** `planner-bot`.
3. Open the service → **Variables** → add `TELEGRAM_BOT_TOKEN` = your token.
4. **Add a volume** (right-click the project canvas → Volume, or ⌘K → "volume"), attach it to the service, and set the mount path to `/data`. This is where everyone's tasks are stored. The bot finds the volume on its own.
5. The service redeploys. When the logs show `Planner bot running`, open your bot link and press **Start**.

That's it. Share `https://t.me/<username>` with anyone you want to use it.

**Optional variables:**

| Variable | Default | Meaning |
|---|---|---|
| `TIMEZONE` | `America/Chicago` | Default time zone for new users (each user can change their own) |
| `MORNING_TIME` / `EVENING_TIME` | `07:00` / `20:00` | Default message times for new users |
| `ALLOWED_USER_IDS` | *(blank = open to anyone)* | Comma-separated Telegram user ids to make the bot private |

> Run only one copy of the bot per token. If it's running on Railway, don't also run `python bot.py` on your laptop, or Telegram will reject one of them.

### Option B: Vercel + Supabase (free)

**1. Database: Supabase**
1. Sign up at **supabase.com** → **New project**. Pick a region near you and set a database password (save it).
2. When the project is ready, click **Connect** → copy the **Transaction pooler** connection string. It ends in `:6543/postgres`.
3. Replace `[YOUR-PASSWORD]` in it with your database password. This is your `DATABASE_URL`.

The bot creates its own tables on first run, so there's nothing else to set up in Supabase.

**2. A secret:** make up a long random string, 32+ letters and numbers (a password manager's generator is perfect). This is your `APP_SECRET`. It protects the bot's private web addresses.

**3. App: Vercel**
1. Sign in at **vercel.com** with GitHub → **Add New → Project** → import `planner-bot`.
2. Before deploying, open **Environment Variables** and add:
   - `TELEGRAM_BOT_TOKEN`: from BotFather
   - `DATABASE_URL`: from Supabase
   - `APP_SECRET`: your secret
   - optional: `TIMEZONE`, `MORNING_TIME`, `EVENING_TIME`, `ALLOWED_USER_IDS` (same as the Railway table above)
3. Click **Deploy**. When it's done, note your address, e.g. `https://planner-bot-xyz.vercel.app`.

**4. Connect Telegram:** in your browser, open
```
https://<your-address>.vercel.app/api/setup?key=<your APP_SECRET>
```
You should see `"webhook_connected": true`, your `bot_link`, and a `cron_url`.

**5. Morning and evening messages: cron-job.org**
1. Sign up at **cron-job.org** (free) → **Create cronjob**.
2. URL: paste the `cron_url` from step 4.
3. Schedule: **every 1 minute** → **Create**.

**6. Done:** open your `bot_link` in Telegram and press **Start**.

**Troubleshooting**
- Open `https://<your-address>.vercel.app/`. `"configured": true` means all three variables are set.
- Bot doesn't reply: re-open the setup URL from step 4 and check `webhook_error`.
- No morning message: check the job's history in cron-job.org. It should show status 200 every minute.
- After changing variables in Vercel, **redeploy** (Deployments → ⋯ → Redeploy).

> Switching between options: stop one before starting the other. Running `bot.py` (Railway) automatically disconnects the Vercel webhook. To go back to Vercel, stop Railway and re-open the setup URL. Railway can also use Supabase: set `DATABASE_URL` there too, and both options share the same tasks.

---

## What users can say

| You type | It does |
|---|---|
| `add call dentist tomorrow` | New task due tomorrow |
| `add finish report fri !` | `!`, `urgent` or `high priority` = 🔴 |
| `add eggs, milk, bread` | Three tasks |
| `water plants` | Unrecognized text becomes a new task |
| `done 2` · `done 1-3` · `report done` · `finished the report` | Complete |
| `start 3` · `report in progress` | 🔄 In progress |
| `move 2 to friday` · `push 4` | Reschedule (`push` with no date means tomorrow) |
| `rename 2 to call Dr. Lee` | Edit the title |
| `prioritize 3` · `2 low priority` | Change priority |
| `undo 2` | Reopen a finished task |
| `log ran 4 miles` · `log legs yesterday` | Record something you already did |
| `delete 5` | Remove |
| `list` · `all` · `recap` · `roll` · `help` | Views; `roll` moves today's leftovers to tomorrow |
| `timezone eastern` · `morning 6:30am` · `evening off` · `settings` | Personal settings |
| `stop` · `start` | Pause or resume daily messages (tasks are kept) |

Dates: `today`, `tonight`, `tomorrow`, `mon`–`sun`, `next fri`, `in 3 days`, `next week`, `weekend`, `12/15`.
Chain commands with commas or "and": `done 1 and 3, push 2 to thu, add gym`.
Numbers always refer to the last list the bot showed you, and every change re-sends the updated list.

**Tap buttons:** every list comes with three buttons: **✅ Complete a task ▾** opens a ✅ button for each task (and **▴ Hide** folds them away), **📋 Show all** switches to everything (and back to the Today view), and **⚙️ Settings** has a pause/resume button. Tapping updates the same message in place.

---

## Other ways to run it

**On your own computer** (for trying it out; there are no messages while it's asleep):
```bash
pip install -r requirements.txt
cp .env.example .env        # paste your token
python bot.py
```

**Free Google Cloud VM** (always-free e2-micro in us-central1, us-east1 or us-west1, with a Debian boot disk and a standard persistent disk). Click **SSH** on the VM and paste:
```bash
curl -fsSL https://raw.githubusercontent.com/bokulbacki/planner-bot/main/deploy/setup.sh | bash
```
It installs everything and runs the bot as a service that survives reboots. Re-run the same command to update.

**Optional local AI:** set `OLLAMA_MODEL` (e.g. `llama3.2`) to have a free local [Ollama](https://ollama.com) model interpret messages that the built-in rules don't understand.

## AI interpreter (optional): Claude

With a Claude key set, Claude reads every message except exact commands on list numbers (`done 2`, `move 3 to friday`, `delete 1`, `list`), which the rules handle instantly. Claude turns natural messages ("I need to memorize the verse for tomorrow morning, 6:30 workout before group") into the bot's own commands (`add Memorize the verse 2026-12-01`, ...), cleaning up titles, working out dates and splitting several tasks. If a message is unclear, Claude asks a short question ("Do you mean the window repair or the donations?") and reads your answer together with the original message. Questions that aren't about the list get a brief answer; for live information such as weather or news, it says it can't check that rather than guessing. Those commands still go through the normal rules, so Claude can only do what you could type yourself. If Claude is slow or unavailable, the bot simply behaves as it does without it.

1. Go to **platform.claude.com**, add a little prepaid credit under **Billing**, and set a low monthly spend limit.
2. Under **API Keys**, create a key (e.g. `planner-bot`).
3. Add it as `ANTHROPIC_API_KEY` in Vercel (or Railway / `.env`) and redeploy.

The health page (`/`) shows `"ai_interpreter": "claude"` once it's on. It uses Claude Haiku 5.5 by default (set `CLAUDE_MODEL` to change it). Each message Claude reads is sent together with your current list; a typical month costs a few cents. Logs record only whether Claude was used, succeeded or failed, never message text.

## Your data and its history

**Ask about your past.** "What workout did I do Monday?", "How many miles did I run this week?", "When did I last do legs?" Claude asks the bot for your completed tasks (last 180 days, with dates) only when a question needs them, then answers from that history, and says so if something isn't there.

**Log what you did.** "Did legs today, squats 3x8 at 185" or `log ran 4.2 miles yesterday` is saved as already done on that date, with the details (muscle groups, sets, weights, distances, times) kept in the title so you can ask about them later.

Nothing is ever erased. Deleting a task hides it from your lists but keeps it in the database (`status = 'deleted'`, with `deleted_at`), and `undo` brings it back. Every change to every task (added, finished, started, reopened, moved, renamed, priority, deleted) is recorded in the `task_events` table, with what changed from and to, and when.

Task titles are tidied as they're saved: Claude fixes spelling, grammar and capitalization, and even without Claude the bot trims spacing, drops a trailing period and capitalizes the first letter (leaving words like "iPhone" alone).

## Development

- `core.py`: storage (SQLite file or Postgres URL), plain-English parser, per-user settings and scheduling
- `bot.py`: always-on mode (Railway, your computer); polls Telegram and checks the schedule every minute
- `webhook.py` + `app.py`: serverless mode (Vercel); same logic, triggered by Telegram and cron-job.org
- Tests: `python -m unittest test_core.py test_webhook.py`. GitHub Actions runs them on every push, against both SQLite and a real Postgres database.

If the bot was offline at someone's message time, it catches up within 3 hours. After that, it skips to the next day. Each scheduled message is claimed in the database before it's sent, so overlapping runs never send it twice.

Telegram sometimes delivers the same webhook update twice (for example when a reply is slow). Each update id is recorded, so a message is only ever applied once. Edited messages are ignored, since re-running an edited `add` or `done 2` would add a duplicate or change the wrong task.

To switch to SMS later, add a Twilio endpoint next to `/api/telegram`; `core.handle_message()` stays the same.

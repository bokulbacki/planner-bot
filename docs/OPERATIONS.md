# Planner bot: operations handoff

The single place to pick up this project: what it is, where everything lives, how to change
and run it, and what's still open. **No secrets in this file**: values live only in Vercel.

_Last updated: 2026-12-01_

---

## What it is

A personal to-do and activity-log agent on Telegram (`@planner_gh_vrc_bot`, private to its owner).

- Morning list at 7:00 AM and evening check-in at 8:00 PM (America/Chicago), each user's own time zone
- Plain-English messages, interpreted by Claude: add tasks with dates, finish, move, rename, delete
- `log` for things already done (workouts, runs), kept with details for later questions
- Questions about history ("what workout did I do Monday?") answered from completed tasks
- Tap buttons: **✅ Complete a task ▾** (opens per-task buttons), **📋 Show all**, **⚙️ Settings**
- Nothing is ever erased: deletes are hidden (`status = 'deleted'`) and every change is logged

## Architecture

```
You ──► Telegram ──► Vercel /api/telegram ──► exact command? ── yes ──► rule parser ──► Supabase
                         │  (secret header,          │                     ▲             (tasks + history)
                         │   allowed user ID)        no ──► Claude Haiku ──┘ commands
                         │                                   └── asks / answers / requests history
cron-job.org ─(every minute)─► Vercel /api/tick ──► Supabase (who is due?) ──► Telegram sendMessage
GitHub (push to main) ──► GitHub Actions tests + Vercel auto-deploy
```

| Piece | Where | Notes |
|---|---|---|
| Code | GitHub `bokulbacki/planner-bot` (public), branch `main` | Source of truth. No secrets in history (checked). |
| App | Vercel project `planner-bot` (team `bk-7b86`), https://planner-bot-ten.vercel.app | Flask app in `app.py`; auto-deploys on push to `main`. Standard Deployment Protection (production domain public). |
| Database | Supabase project `planner-bot`, ref `urbquxxnsvcfmmmkraos`, region us-west-2, Free plan | Tables `tasks`, `task_events`, `chats`, `shown`; row-level security on all, with no policies (blocks the public REST API; the bot connects as owner). |
| AI | Claude API (platform.claude.com), model `claude-haiku-5-5` | Only for non-exact messages. ≈ $0.0001 per message. |
| Scheduler | cron-job.org, one job, every 1 minute | Opens the `cron_url` shown by the setup page. |
| Chat | Telegram bot `@planner_gh_vrc_bot` | Created with @BotFather. |
| Always-on alternative | `bot.py` + `Dockerfile` / `railway.json` / `deploy/setup.sh` | Same logic, polling mode (Railway or a VM). Don't run both modes with one token. |

### Code map

| File | What's in it |
|---|---|
| `core.py` | Storage (SQLite or Postgres), plain-English parser, list layout, buttons, scheduling, Claude interpreter + prompt |
| `webhook.py` | Serverless mode: Telegram updates, button taps, every-minute tick, setup, secrets |
| `app.py` | Flask routes for Vercel: `/`, `/api/telegram`, `/api/tick`, `/api/setup` |
| `bot.py` | Always-on mode (python-telegram-bot) |
| `test_core.py`, `test_webhook.py` | 65 tests; CI runs them on SQLite and real Postgres |

## Settings (Vercel → planner-bot → Settings → Environment Variables)

Names only. Setting names are matched in any capitalization, and the database URL and Claude
key are also found by their value, so the slightly odd names below work.

| Name in Vercel | Holds | Sensitive |
|---|---|---|
| `Telegram_Bot_Token` | Bot token from @BotFather | yes |
| `Supabase_Key` | Supabase **Transaction pooler** connection string (`…:6543/postgres`) | yes |
| `APP_SECRET` | Protects `/api/setup`; webhook and cron keys are derived from it | yes |
| `Anthhropic_api_key` | Claude API key (`sk-ant-…`) | yes |
| `ALLOWED_USER_IDS` | `9148352232` (owner's Telegram ID); comma-separate to add people | no |
| optional: `TIMEZONE`, `MORNING_TIME`, `EVENING_TIME`, `CLAUDE_MODEL` | Defaults for new users / model override | no |

**After changing any setting, redeploy** (Deployments → ⋯ → Redeploy), or the app keeps the old value.

## Common tasks

| Task | How |
|---|---|
| Check health | Open https://planner-bot-ten.vercel.app/: expect `"configured": true`, `"ai_interpreter": "claude"` |
| Read logs | Vercel → planner-bot → Logs. Look for `ai: ok`, `ai: replied`, `ai: asked to clarify`, or `ai: Claude API returned HTTP …` |
| Ship a change | Push to `main` → tests run in GitHub Actions → Vercel deploys in ~1 min |
| Re-connect Telegram | Open `https://planner-bot-ten.vercel.app/api/setup?key=<APP_SECRET>`; expect `"webhook_connected": true`. Needed after changing `APP_SECRET` or when Telegram should send new update types. |
| Rotate `APP_SECRET` | Change in Vercel → redeploy → open the setup URL → paste the new `cron_url` into the cron-job.org job |
| Change Claude model | Set `CLAUDE_MODEL` in Vercel → redeploy. Note: newer models reject a custom `temperature` (don't add one). |
| Add a user | Append their Telegram ID to `ALLOWED_USER_IDS` → redeploy |
| Inspect data | Supabase → Table editor, or SQL: `select * from tasks order by id;` / `select * from task_events order by id;` |
| Back up data | Supabase → export tables (monthly, and before schema changes) |
| Schema changes | The app adds missing columns at startup; also apply them in Supabase (SQL editor / migration) |

## Bot commands (for reference)

`add …` · `log …` · `done 2` · `start 3` · `move 2 to friday` · `push 4` · `rename 2 to …` ·
`prioritize 3` · `undo …` · `delete 5` · `list` · `all` · `recap` · `roll` · `settings` ·
`timezone eastern` · `morning 6:30am` · `evening off` · `stop` / `start` · `help`.
Anything else is interpreted by Claude.

## Open items

- [ ] **Stronger `APP_SECRET`** (currently short and guessable): ~40 random letters and numbers, then re-run setup and update cron-job.org
- [ ] **Reset the Supabase database password** if not done since it was shared in chat; update `Supabase_Key`, redeploy
- [ ] **Set a monthly spend limit** in the Claude Console
- [ ] Optional: per-user daily limit on Claude calls (cost safety net)
- [ ] Optional: setup without the secret in the URL (keeps it out of logs)
- [ ] Optional: automatic weekly data export
- Ideas: recurring tasks ("every monday"), reminders at a time, weekly review, Telegram Mini App, SMS via Twilio (only `bot.py`/`webhook.py` change; `core.handle_message()` stays)

## Known decisions and gotchas

- Exact commands on list numbers skip Claude (instant, free); everything else goes to Claude first, with the rules as fallback if Claude fails.
- Claude's answers are parsed one command per line and still pass through the rule parser, so the AI can't do anything a user couldn't type.
- Numbers always refer to the last list the user saw (`shown` table).
- Scheduled messages are claimed in the database before sending, so overlapping runs never double-send; missed ones catch up within 3 hours.
- Vercel can't rename sensitive variables, hence the odd names above; delete and re-add to rename.
- Supabase Free pauses after 7 idle days; the every-minute tick keeps it active.
- Tasks deleted before 2026-11-30 ~2:30 PM were hard-deleted under old code and are gone.

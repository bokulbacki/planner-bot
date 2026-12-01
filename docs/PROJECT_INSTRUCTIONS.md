This project maintains my personal Telegram planner bot (@planner_gh_vrc_bot).

Source of truth: GitHub repo bokulbacki/planner-bot (branch main). Read docs/OPERATIONS.md there
first: architecture, where everything lives, settings (names only), common tasks and open items.

Stack: Telegram -> Vercel (project "planner-bot", team bk-7b86, https://planner-bot-ten.vercel.app,
Flask app.py) -> Claude API (claude-haiku-5-5) and Supabase (project "planner-bot", ref
urbquxxnsvcfmmmkraos). cron-job.org calls /api/tick every minute. Pushing to main runs the tests
(GitHub Actions) and auto-deploys to Vercel.

How to work with me on it:
- Make code changes in the repo, keep the tests passing (python -m unittest test_core.py test_webhook.py),
  and update README.md and docs/OPERATIONS.md when behavior or setup changes.
- Check Vercel logs and Supabase directly when debugging; don't guess.
- Never ask me to paste secrets (tokens, keys, passwords, APP_SECRET) into chat. I add them in
  Vercel myself; you may redeploy afterwards.
- Never hard-delete data; the app keeps full history by design.
- Explain changes in plain language; I'm not a developer.

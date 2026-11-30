#!/usr/bin/env bash
# One-command installer for a fresh Debian/Ubuntu server
# (e.g. a Google Cloud e2-micro or Oracle Cloud Always Free VM).
#
#   curl -fsSL https://raw.githubusercontent.com/bokulbacki/planner-bot/main/deploy/setup.sh | bash
#
# Re-running it updates the code and restarts the bot; your .env and tasks.db are kept.
set -euo pipefail

REPO="https://github.com/bokulbacki/planner-bot.git"
DIR="$HOME/planner-bot"
SERVICE="planner-bot"

echo "==> Installing system packages"
sudo apt-get update -qq
sudo apt-get install -y -qq git python3 python3-venv tzdata >/dev/null

echo "==> Getting the code"
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" pull --ff-only
else
  git clone -q "$REPO" "$DIR"
fi
cd "$DIR"

echo "==> Installing Python packages"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

if [ ! -f .env ]; then
  echo
  echo "==> First-time setup"
  cp .env.example .env
  read -r -p "Paste your Telegram bot token from @BotFather: " TOKEN < /dev/tty
  read -r -p "Your time zone [America/Chicago]: " TZNAME < /dev/tty
  read -r -p "Morning message time, 24h HH:MM [07:00]: " MORN < /dev/tty
  read -r -p "Evening check-in time, HH:MM, or 'off' [20:00]: " EVE < /dev/tty
  TZNAME=${TZNAME:-America/Chicago}; MORN=${MORN:-07:00}; EVE=${EVE:-20:00}
  [ "$EVE" = "off" ] && EVE=""
  sed -i "s|^TELEGRAM_BOT_TOKEN=.*|TELEGRAM_BOT_TOKEN=$TOKEN|" .env
  sed -i "s|^TIMEZONE=.*|TIMEZONE=$TZNAME|" .env
  sed -i "s|^MORNING_TIME=.*|MORNING_TIME=$MORN|" .env
  sed -i "s|^EVENING_TIME=.*|EVENING_TIME=$EVE|" .env
  chmod 600 .env
fi

echo "==> Setting up the always-on service"
sudo tee /etc/systemd/system/$SERVICE.service >/dev/null <<EOF
[Unit]
Description=Telegram planner bot
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$DIR
ExecStart=$DIR/.venv/bin/python bot.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable -q $SERVICE
sudo systemctl restart $SERVICE
sleep 3

if systemctl is-active --quiet $SERVICE; then
  echo
  echo "✅ Bot is running. It restarts automatically after reboots or crashes."
  echo
  echo "Next: open your bot in Telegram and send /start."
  echo "It replies with your user id. Lock the bot to you with:"
  echo "   nano $DIR/.env          # set ALLOWED_USER_IDS=<your id>"
  echo "   sudo systemctl restart $SERVICE"
  echo
  echo "Logs:    journalctl -u $SERVICE -f"
  echo "Update:  re-run this same command"
else
  echo "❌ The bot didn't start. Recent logs:"
  sudo journalctl -u $SERVICE -n 30 --no-pager
  exit 1
fi

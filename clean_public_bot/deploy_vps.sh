#!/usr/bin/env bash
# ========================================================
# Salary Tracker Telegram Bot - 1-Click VPS Automated Setup
# Works on: Ubuntu 20.04+, Debian 11+, Debian 12
# ========================================================

set -e

echo "🚀 Starting automated Salary Tracker Bot server setup..."

# Check if running as root
if [ "$EUID" -ne 0 ]; then
  echo "❌ Please run as root (or use: sudo bash deploy_vps.sh)"
  exit 1
fi

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

# 1. Update and install dependencies
echo "📦 Installing system dependencies..."
apt-get update -y
apt-get install -y python3 python3-pip python3-venv libfreetype6-dev libpng-dev

# 2. Setup Python virtual environment
echo "🐍 Setting up Python virtual environment..."
if [ ! -d "venv" ]; then
    python3 -m venv venv
fi

# 3. Install Python requirements
echo "📚 Installing Python packages..."
"$APP_DIR/venv/bin/pip" install --upgrade pip
"$APP_DIR/venv/bin/pip" install -r "$APP_DIR/requirements.txt"

# 4. Check .env file
if [ ! -f "$APP_DIR/.env" ]; then
    echo "⚠️ .env file not found. Creating from .env.example..."
    cp "$APP_DIR/.env.example" "$APP_DIR/.env"
    echo "❗ IMPORTANT: Edit $APP_DIR/.env and add your TELEGRAM_BOT_TOKEN before starting!"
fi

# 5. Create Systemd Service for 24/7 Auto-Start & Auto-Restart
SERVICE_FILE="/etc/systemd/system/salary-bot.service"
echo "⚙️ Creating 24/7 background system service at $SERVICE_FILE..."

cat <<EOF > "$SERVICE_FILE"
[Unit]
Description=Salary Tracker Telegram Bot (24/7 Automated Service)
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/venv/bin/python $APP_DIR/bot.py
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF

# 6. Enable and Start Service
echo "🔄 Reloading systemd and enabling service on boot..."
systemctl daemon-reload
systemctl enable salary-bot.service
systemctl restart salary-bot.service

echo ""
echo "========================================================"
echo "✅ DEPLOYMENT COMPLETE! Bot is now running 24/7!"
echo "========================================================"
echo "Commands to manage your bot:"
echo "• Check status:  systemctl status salary-bot"
echo "• View live log: journalctl -u salary-bot -f"
echo "• Restart bot:   systemctl restart salary-bot"
echo "• Stop bot:      systemctl stop salary-bot"
echo "========================================================"

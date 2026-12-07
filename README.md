---
title: Salary Tracker
emoji: 💼
colorFrom: indigo
colorTo: green
sdk: docker
app_port: 7860
pinned: false
---

# 💼 Salary & Expense Tracker (Web App + PWA + Telegram Bot)

A full-stack personal finance assistant designed around **customizable monthly salary cycles** (any payday from Day 1–28, with optional Sat/Sun or Fri/Sat weekend business-day shifts), combining a **mobile-first Web App / installable Phone PWA** and a **24/7 Telegram Bot + Mini App** synced to the same database (PostgreSQL on Neon/cloud or local SQLite).

---

## 🌟 Key Features

1. **Flexible Salary Cycle & Optional Weekend Adjustment**
   - Choose any salary cycle start day (**Day 1–28**) right inside **Cycle Setup** or **Settings** (defaults to **Day 1**).
   - Pick your region's weekend calendar (**Sat/Sun**, **Fri/Sat**, or **Exact Calendar Date Only**) and choose whether paydays falling on a weekend stay on the **exact date**, shift to the **previous business day**, or shift to the **following business day**.

2. **Cycle Setup, Fixed Expenses & Fixed Monthly Saving**
   - Enter your monthly salary, **Fixed Monthly Saving**, and itemized **Fixed Expenses** (`Rent`, `Gamyaa`, `Settlement`, `Internet`, etc.).
   - **1-Tap Copy Previous Month**: Carries over your fixed expenses and fixed saving into the new cycle automatically.
   - Prevents duplicate counting if you have a `"Saving"` row in Fixed Expenses alongside `Fixed Monthly Saving`.

3. **💳 Card vs. 💵 Cash Wallets + 🔄 ATM Transfers**
   - Track whether every expense or credit happened on **Card / Bank** or **Cash Money**.
   - Use **🔄 ATM** (`atm 2000` in Telegram) to move money between Card and Cash without counting transfers as spending.

4. **🏦 Cumulative Savings Vault**
   - Automatically accumulates your **Fixed Monthly Saving** across every month.
   - **Optional Remaining Balance Sweep**: Optionally move leftover monthly balances from past or current months into your vault, make manual deposits/withdrawals, and track a **🎯 Savings Goal** progress bar.

5. **🎯 Category Budget Caps & Warning Alerts**
   - Set monthly spending limits per category (`Food & Groceries`, `Shopping`, etc.).
   - Instant alerts when a category reaches **80% (`⚠️`)** or exceeds **100% (`🚨`)**.

6. **📆 Installments & Countdown Tracker**
   - Add recurring installments (e.g., `Phone ValU 1500/mo for 12 months`, starting at any month `#`).
   - Tracks remaining months (`Month 3 of 12 · 9 left`), deducts from each active cycle, and automatically stops once paid off.

7. **🤝 Money Lent & Borrowed (IOU Tracker)**
   - Track money you lent (`📤`) or borrowed (`📥`) via Card or Cash, with **1-tap `✅ Settled`**.
   - Reflected accurately in your Card/Cash balances, `Total Spent` / `Credits`, and Dashboard without skewing expense categories.

8. **🤖 AI Financial Summary & 📷 Receipt / 🎤 Voice Scanning**
   - **AI Summary**: Generates personalized cashflow pace, burn rate, top spending leak, month-over-month comparison, and actionable savings steps (powered by **Google Gemini** or **OpenAI** if configured, with a **built-in Smart Analyzer** fallback requiring zero API keys).
   - **Receipt & Voice Logging**: Snap/upload a receipt photo (`📷 Scan` in Web App or send a photo/voice note in Telegram) to auto-extract amount, merchant note, category, and Card/Cash via Gemini.

9. **📊 Interactive Dashboards, 6-Month Trends & Statements**
   - **Expense Breakdown**: Switch between **All** (including Fixed Bills, Installments, & Lent IOUs) and **Daily** spending in the Donut Chart & progress bars.
   - **📈 6-Month Trend Chart**: Compare Salary, Total Spent, and Total Saved across cycles.
   - **📜 Detailed Statement & 📥 CSV Export**: Filter by Expense, Credit, Card, Cash, or ATM transfers, and export any cycle to CSV.

10. **🌍 English & Arabic (RTL), Account Switcher, Custom Workspace, Guided Tour & Ask AI**
   - **Account Switcher (`👥`)**: Save multiple accounts on one device and switch between them in 1 tap.
   - **Language Selection**: Full **English** and **العربية (RTL)** UI switching.
   - **Workspace Customization & 5-Step Tour**: Every user can choose visible tabs and features at startup, followed by an interactive explanation tour.
   - **✨ Ask AI & Feedback Notes + Separate `/admin` Owner Dashboard**: Ask AI explains any tab and automatically saves user edit/feature requests and bug reports into PostgreSQL/SQLite for review at `/admin` (protected by `ADMIN_PASSWORD`).

---

## 🚀 Quick Setup

### Web App / Phone PWA (Vercel + Neon PostgreSQL — 100% Free)
See [HOSTING_GUIDE.md](HOSTING_GUIDE.md) for the full 2-minute Vercel + Neon setup.

### Local Run (Web App or Telegram Bot)
1. Copy `.env.example` to `.env` and fill in your values:
   ```env
   PORT=8080
   WEB_APP_SECRET=change-this-to-a-long-random-secret
   DATABASE_URL=                  # Optional PostgreSQL URL; leave empty for local SQLite
   DEFAULT_CURRENCY=USD
   DEFAULT_LANGUAGE=en
   CYCLE_DAY=1
   WEEKEND_RULE=sat_sun
   WEEKEND_SHIFT=none
   ADMIN_PASSWORD=your-secret-admin-password
   NOTIFICATION_HOUR=9
   NOTIFICATION_MINUTE=0

   # Optional: Telegram Bot & Gemini AI
   TELEGRAM_BOT_TOKEN=
   ALLOWED_USER_ID=
   WEB_APP_URL=
   GEMINI_API_KEY=
   ```
2. Install dependencies:
   - Web App only: `pip install -r requirements.txt`
   - Web App + Telegram Bot: `pip install -r requirements-bot.txt`
3. Start:
   - Web App only: `python web_app.py` (or `run_app.bat`)
   - Telegram Bot + embedded Web App: `python bot.py` (or `run_bot.bat`)

---

## ⌨️ Telegram Bot Quick Inputs & Commands

| Input / Command | Action |
| :--- | :--- |
| `50 coffee` | Log 50 expense on 💳 Card (auto-categorized) |
| `50 cash coffee` | Log 50 expense from 💵 Cash |
| `atm 2000` | Transfer 2,000 from 💳 Card → 💵 Cash |
| `+500 bonus` | Log 500 credit / income |
| `lent Ahmed 500 cash` | Log IOU (lent 500 cash to Ahmed) |
| 📷 Photo / 🎤 Voice | AI scans receipt or voice note and logs it |
| `/balance` | View Remaining, Card, and Cash balances |
| `/dashboard` | View full cycle dashboard & breakdown |
| `/trend` | Send 6-month Salary vs. Spent vs. Saved chart |
| `/savings` | Open Cumulative Savings Vault |
| `/budgets` / `/budget Food 3000` | View or set monthly category spending caps |
| `/installments` / `/installment Phone 1500 12` | View or add monthly installments |
| `/ious` / `/lent` / `/borrowed` | Manage lent & borrowed money |
| `/aisummary` | Generate AI financial summary & savings plan |
| `/statement` | View paginated transaction statement |
| `/export` | Download current cycle CSV file |
| `/newcycle` | Configure monthly salary, fixed saving & bills |
| `/app` / `/pin 1234` | Open Web App / set browser PIN |
| `/settings` | Change currency, cycle day, weekend shift, alerts |

---

## 📁 Project Architecture

```
salary_tracker_bot/
├── api/index.py             # Vercel serverless HTTP entrypoint
├── handlers/
│   ├── start.py             # /start, /help, /app, /pin & authorization
│   ├── cycle_setup.py       # Salary, fixed monthly saving & fixed expenses setup
│   ├── transactions.py      # Quick text parser, Card/Cash/ATM, budget alerts, undo
│   ├── dashboard.py         # Monthly dashboard, 6-month trend & AI summary
│   ├── savings.py           # Cumulative savings vault & goal tracking
│   ├── extras.py            # Receipt/voice AI, budgets, installments & IOUs
│   ├── statement.py         # Paginated ledger & CSV export
│   └── settings.py          # Currency, cycle day, weekend shift & alert time
├── static/
│   ├── index.html           # Mobile-first Web App / PWA / Telegram Mini App UI
│   ├── admin.html           # Separate Owner Dashboard (/admin) for online users & feedback
│   ├── manifest.json        # PWA manifest
│   ├── sw.js                # Service worker
│   └── icon.svg             # App icon
├── ai_summary.py            # AI Summary engine (Gemini / OpenAI + Smart Analyzer)
├── ai_media.py              # Gemini multimodal receipt photo & voice parser
├── categories.py            # Expense categories & keyword auto-detection
├── charts.py                # Matplotlib donut, flow & multi-month trend charts
├── config.py                # Environment configuration loader
├── cycle_manager.py         # Customizable salary cycle & weekend shift math
├── database.py              # PostgreSQL & SQLite unified data layer
├── keyboards.py             # Telegram reply & inline keyboards
├── scheduler.py             # Automated cycle-start & end-of-cycle alerts
├── web_app.py               # Embedded HTTP server & REST API
├── bot.py                   # Telegram bot entrypoint
├── test_tracker.py          # Automated unit & API test suite
├── requirements.txt         # Web/Vercel dependencies
├── requirements-bot.txt     # Full Telegram bot + chart dependencies
├── vercel.json              # Vercel deployment configuration
├── render.yaml              # Render deployment blueprint
├── railway.json             # Railway deployment configuration
├── Dockerfile               # Docker / Hugging Face Spaces container
└── HOSTING_GUIDE.md         # Free Vercel + Neon cloud hosting guide
```

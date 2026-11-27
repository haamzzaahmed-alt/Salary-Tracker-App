# 💼 Automated Salary & Expense Tracker Telegram Bot

A modern, fast, personal finance assistant for Telegram designed around monthly salary cycles with automated weekend adjustments, instant remaining balance recalculations, and visual analytics.

---

## 🌟 Key Features

* **Smart Salary Cycle (Day 5 Rule)**:
  * Automatically calculates your monthly cycle starting on the 5th.
  * If Day 5 falls on a Friday or Saturday (Weekend), it shifts to **Sunday** (the next business day).
* **Automated Cycle Start Setup**:
  * On cycle day, prompts for salary and itemized fixed expenses (Rent, Bills, Savings).
  * 1-Click "Copy Last Month's Fixed Expenses" feature.
  * Calculates your exact discretionary spending budget (`Salary - Fixed Expenses`).
* **Ultra-Fast Daily Tracking**:
  * Just text naturally in Telegram:
    * `50 coffee` ➔ Logs 50 expense (*🍔 Food & Groceries*)
    * `-120 groceries` ➔ Logs 120 expense
    * `+500 bonus` ➔ Logs 500 income/credit
* **Instant Balance Recalculation**:
  * Every entry immediately shows:
    * Current Remaining Balance
    * % of budget spent
    * Days left & safe daily spending allowance
    * `[❌ Undo]` button to delete typos with one tap.
* **Monthly Dashboard & Savings Tips**:
  * Visual Donut and Flow charts generated and sent directly to Telegram using Matplotlib.
  * Highlights your **#1 Highest Category** with tailored tips to cut spending.
* **Detailed Statement & CSV Export**:
  * Paginated statement ledger and 1-click CSV download.

---

## 🚀 1-Click Cloud Deployment (24/7 Online)

### Option 1: Render.com
1. Fork or push this repository to GitHub.
2. Go to [render.com](https://render.com) and create a **Web Service** or **Background Worker**.
3. Select your repository.
4. Add Environment Variables:
   * `TELEGRAM_BOT_TOKEN`: Your token from `@BotFather`
   * `DEFAULT_CURRENCY`: `EGP` (or USD, SAR, AED, EUR)
   * `CYCLE_DAY`: `5`
   * `WEEKEND_SHIFT`: `next`
5. Click **Deploy**!

### Option 2: Altare (`altare.gg`) / Pterodactyl
1. Create a free **Python** server slot on Altare.
2. In the **File Manager**, upload these files (or clone from Git in the Startup tab).
3. Create a `.env` file with your `TELEGRAM_BOT_TOKEN`.
4. Click **Start**! The bot will auto-install dependencies and initialize its database.

---

## 🔒 Privacy & Architecture
* SQLite database file is generated automatically on first run (`salary_tracker.db`).
* Multi-user isolated architecture: all cycles, fixed expenses, and transactions are keyed by Telegram `user_id`.

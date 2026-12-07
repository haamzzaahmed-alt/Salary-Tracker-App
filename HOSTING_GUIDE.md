# 🌐 100% Free, Zero-Credit-Card Permanent Hosting Guide

Your Salary Tracker is a **completely independent Web App & Installable Phone App (PWA)** with its own **Username & Password** login and sign-up system.

---

## 🏆 Recommended Stack: Vercel + Neon (100% Free, Zero Credit Card)

1. **Database (Free, No Card):** [Neon.tech](https://neon.tech) — Permanent PostgreSQL storage so all user accounts, salary cycles, and expenses never get lost.
2. **App Hosting (Free, No Card):** [Vercel.com](https://vercel.com) (Hobby plan) — Connects to GitHub, deploys automatically with zero credit card, never expires, and gives you a fast permanent `https://...vercel.app` URL.

### Step-by-Step Deployment (2 Minutes)

1. **Copy your Neon Database URL:**
   - Open your `salary-tracker` project in [Neon.tech](https://neon.tech).
   - Click **Connect** and copy the **Connection string** (`postgresql://...`).

2. **Deploy on Vercel:**
   - Go to [vercel.com](https://vercel.com) and sign in with **Continue with GitHub** (zero credit card needed).
   - Click **Add New... → Project**.
   - Find **`haamzzaahmed-alt/salary-expense-tracker-telegram-bot`** (or your fork) and click **Import**.
   - Open **Environment Variables** and add:
     - `DATABASE_URL` = *(paste your Neon `postgresql://...` connection string)*
     - `WEB_APP_SECRET` = *(type any long random password/text)*
     - `ADMIN_PASSWORD` = *(set a strong password to access `/admin` Owner Dashboard for online users & feedback)*
     - `DEFAULT_CURRENCY` = `USD` (or `EUR`, `GBP`, `EGP`, `SAR`, etc.)
     - `DEFAULT_LANGUAGE` = `en` (`en` or `ar`)
     - `CYCLE_DAY` = `1` (any start day `1`–`28`; users can change this anytime in Setup or Settings)
     - `WEEKEND_RULE` = `sat_sun` (`sat_sun`, `fri_sat`, or `none`)
     - `WEEKEND_SHIFT` = `none` (`none`, `previous`, or `next`)
   - Click **Deploy**.

3. **Done!**
   - In ~30 seconds Vercel gives you a permanent HTTPS link like `https://salary-tracker-bot.vercel.app`.

---

## 📱 Install on Any Phone Like a Native App
1. Share your `https://...vercel.app` link with anyone.
2. Each person taps **Create Account** to set up their own username and password.
3. On iPhone (**Safari → Share → Add to Home Screen**) or Android (**Chrome → ⋮ → Install App**), it installs onto the home screen like a real app!

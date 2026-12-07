import hashlib
import hmac
import json
import os
import time
import unittest
import urllib.request
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

# Set temporary DB for testing
test_db_path = Path(__file__).resolve().parent / "test_salary.db"
if test_db_path.exists():
    os.remove(test_db_path)

import config
config.DB_PATH = test_db_path
config.DATABASE_URL = ""  # Force SQLite for local unit tests

from cycle_manager import (
    get_cycle_start_date,
    get_cycle_range,
    get_active_cycle,
    get_cycle_progress
)
from database import (
    init_db,
    get_or_create_user_settings,
    update_user_setting,
    set_user_web_pin,
    verify_user_web_pin,
    register_or_login_web_user,
    get_or_create_cycle,
    update_cycle_salary,
    update_cycle_fixed_saving,
    add_fixed_expense,
    get_fixed_expenses,
    copy_fixed_expenses,
    add_transaction,
    add_wallet_transfer,
    get_cycle_summary,
    delete_transaction,
    delete_wallet_transfer,
    export_cycle_transactions_csv,
    add_savings_entry,
    delete_savings_entry,
    get_savings_overview,
    collect_cycle_savings,
    collect_all_months_savings,
    set_category_budget,
    add_installment,
    get_installments_for_cycle,
    add_iou,
    settle_iou,
    get_ious,
    get_multi_month_trends
)
from handlers.transactions import parse_quick_text, parse_quick_text_with_method, detect_category
from charts import generate_monthly_chart, generate_trend_chart
from ai_summary import generate_ai_summary
from ai_media import parse_receipt_or_voice_with_gemini
from web_app import (
    create_session_token,
    verify_session_token,
    verify_telegram_init_data,
    start_web_server_in_background
)


class TestSalaryTracker(unittest.TestCase):

    def setUp(self):
        init_db()
        from database import get_connection
        with get_connection() as conn:
            conn.execute("DELETE FROM ious;")
            conn.execute("DELETE FROM installments;")
            conn.execute("DELETE FROM category_budgets;")
            conn.execute("DELETE FROM wallet_transfers;")
            conn.execute("DELETE FROM savings;")
            conn.execute("DELETE FROM transactions;")
            conn.execute("DELETE FROM fixed_expenses;")
            conn.execute("DELETE FROM cycles;")
            conn.execute("DELETE FROM user_settings;")
            conn.execute("DELETE FROM web_users;")

    def tearDown(self):
        for p in [test_db_path, Path(str(test_db_path) + "-wal"), Path(str(test_db_path) + "-shm")]:
            if p.exists():
                try:
                    os.remove(p)
                except Exception:
                    pass

    def test_cycle_dates_calculation(self):
        """Verify customizable cycle start day with Sat/Sun, Fri/Sat, and exact-date rules."""
        # Exact calendar date (default shift='none')
        self.assertEqual(get_cycle_start_date(2024, 6, cycle_day=1, weekend_rule="sat_sun", shift_direction="none"), date(2024, 6, 1))
        self.assertEqual(get_cycle_start_date(2024, 6, cycle_day=1, weekend_rule="none", shift_direction="next"), date(2024, 6, 1))

        # Sat/Sun weekend rule (Saturday 2024-06-01 -> Fri 2024-05-31 or Mon 2024-06-03)
        self.assertEqual(get_cycle_start_date(2024, 6, cycle_day=1, weekend_rule="sat_sun", shift_direction="previous"), date(2024, 5, 31))
        self.assertEqual(get_cycle_start_date(2024, 6, cycle_day=1, weekend_rule="sat_sun", shift_direction="next"), date(2024, 6, 3))

        # Fri/Sat weekend rule (e.g., Day 5)
        self.assertEqual(get_cycle_start_date(2024, 5, cycle_day=5, weekend_rule="fri_sat", shift_direction="previous"), date(2024, 5, 5))
        self.assertEqual(get_cycle_start_date(2024, 7, cycle_day=5, weekend_rule="fri_sat", shift_direction="previous"), date(2024, 7, 4))
        self.assertEqual(get_cycle_start_date(2024, 10, cycle_day=5, weekend_rule="fri_sat", shift_direction="previous"), date(2024, 10, 3))
        self.assertEqual(get_cycle_start_date(2024, 10, cycle_day=5, weekend_rule="fri_sat", shift_direction="next"), date(2024, 10, 6))

        # Per-user custom cycle day (e.g. Day 15)
        d_custom = get_cycle_start_date(2026, 12, shift_direction="previous", cycle_day=15, weekend_rule="fri_sat")
        self.assertEqual(d_custom, date(2026, 12, 15))

    def test_quick_text_parser(self):
        self.assertEqual(parse_quick_text("50 coffee"), ('expense', 50.0, 'Food & Groceries', 'coffee'))
        self.assertEqual(parse_quick_text("-120 uber ride"), ('expense', 120.0, 'Transportation', 'uber ride'))
        self.assertEqual(parse_quick_text("expense 300 medicine"), ('expense', 300.0, 'Health & Medical', 'medicine'))
        self.assertEqual(parse_quick_text("+500 freelance task"), ('credit', 500.0, 'Income / Credit', 'freelance task'))
        self.assertEqual(parse_quick_text("credit 200 refund"), ('credit', 200.0, 'Income / Credit', 'refund'))

    def test_database_and_balance_flow(self):
        user_id = 999999
        cycle = get_or_create_cycle(user_id, "2026-11", "2026-11-05", "2026-12-03", salary=15000.0)
        cycle_id = cycle['id']

        add_fixed_expense(cycle_id, "Rent", 4000.0)
        add_fixed_expense(cycle_id, "Internet", 350.0)
        add_fixed_expense(cycle_id, "Gym", 500.0)

        summary = get_cycle_summary(cycle_id)
        self.assertEqual(summary['salary'], 15000.0)
        self.assertEqual(summary['total_fixed'], 4850.0)
        self.assertEqual(summary['remaining_after_fixed'], 10150.0)
        self.assertEqual(summary['remaining_balance'], 10150.0)

        add_transaction(cycle_id, user_id, 'expense', 150.0, 'Food & Groceries', 'Supermarket')
        add_transaction(cycle_id, user_id, 'expense', 50.0, 'Food & Groceries', 'Coffee')
        add_transaction(cycle_id, user_id, 'expense', 100.0, 'Transportation', 'Uber')
        add_transaction(cycle_id, user_id, 'credit', 500.0, 'Income / Credit', 'Bonus')

        summary2 = get_cycle_summary(cycle_id)
        self.assertEqual(summary2['total_variable'], 300.0)
        self.assertEqual(summary2['total_credits'], 500.0)
        self.assertEqual(summary2['remaining_balance'], 10350.0)
        self.assertEqual(summary2['highest_category']['category'], 'Food & Groceries')
        self.assertEqual(summary2['highest_category']['total'], 200.0)

        last_tx = add_transaction(cycle_id, user_id, 'expense', 1000.0, 'Shopping', 'Wrong item')
        delete_transaction(last_tx, user_id)
        summary_after = get_cycle_summary(cycle_id)
        self.assertEqual(summary_after['remaining_balance'], 10350.0)

    def test_multi_user_isolation(self):
        u1, u2 = 111111, 222222
        update_user_setting(u1, "currency", "EUR")
        update_user_setting(u2, "currency", "USD")
        update_user_setting(u2, "cycle_day", 15)

        c1 = get_or_create_cycle(u1, "2026-12", "2026-12-03", "2027-01-04", salary=10000.0)
        c2 = get_or_create_cycle(u2, "2026-12", "2026-12-15", "2027-01-14", salary=5000.0)

        add_transaction(c1['id'], u1, 'expense', 200.0, 'Food & Groceries', 'Coffee')
        add_transaction(c2['id'], u2, 'expense', 50.0, 'Transportation', 'Taxi')

        s1 = get_cycle_summary(c1['id'])
        s2 = get_cycle_summary(c2['id'])
        self.assertEqual(s1['remaining_balance'], 9800.0)
        self.assertEqual(s2['remaining_balance'], 4950.0)
        self.assertEqual(get_or_create_user_settings(u1)['currency'], "EUR")
        self.assertEqual(get_or_create_user_settings(u2)['currency'], "USD")
        self.assertEqual(get_or_create_user_settings(u2)['cycle_day'], 15)

    def test_web_auth_and_http_api(self):
        import web_app
        orig_allowed = web_app.ALLOWED_USER_ID
        orig_token = web_app.TELEGRAM_BOT_TOKEN
        orig_admin_pw = web_app.ADMIN_PASSWORD
        web_app.ALLOWED_USER_ID = None
        web_app.TELEGRAM_BOT_TOKEN = "12345:TEST_TOKEN"
        web_app.ADMIN_PASSWORD = "owner_secret_pw"

        try:
            # 1. Verify Telegram Mini App HMAC validation
            user_payload = json.dumps({"id": 777777, "first_name": "Alex"})
            auth_date = str(int(time.time()))
            pairs = sorted([f"auth_date={auth_date}", f"user={user_payload}"])
            secret_key = hmac.new(b"WebAppData", b"12345:TEST_TOKEN", hashlib.sha256).digest()
            check_hash = hmac.new(secret_key, "\n".join(pairs).encode("utf-8"), hashlib.sha256).hexdigest()
            init_data = urlencode({"auth_date": auth_date, "user": user_payload, "hash": check_hash})
            self.assertEqual(verify_telegram_init_data(init_data), 777777)

            # 2. Verify PIN & standalone web registration
            set_user_web_pin(777777, "4321")
            self.assertTrue(verify_user_web_pin(777777, "4321"))
            self.assertFalse(verify_user_web_pin(777777, "0000"))

            web_uid = register_or_login_web_user("alex_web", "9999", allow_register=True)
            self.assertIsNotNone(web_uid)
            self.assertLess(web_uid, 0)
            self.assertEqual(register_or_login_web_user("alex_web", "9999", allow_register=False), web_uid)
            self.assertIsNone(register_or_login_web_user("alex_web", "wrong", allow_register=False))

            # 3. Verify live HTTP server endpoints
            server, _ = start_web_server_in_background(0)
            port = server.server_address[1]
            try:
                base = f"http://127.0.0.1:{port}"
                with urllib.request.urlopen(f"{base}/health") as r:
                    health = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(health["status"], "ok")

                session_tok = create_session_token(777777)
                self.assertEqual(verify_session_token(session_tok), 777777)

                # 3b. Register + Login + Password change via HTTP endpoints
                reg_req = urllib.request.Request(
                    f"{base}/api/auth/register",
                    data=json.dumps({"username": "ali_app", "password": "secret123"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(reg_req) as r:
                    reg_data = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(reg_data["username"], "ali_app")
                    ali_token = reg_data["token"]

                # Login with new account
                login_req = urllib.request.Request(
                    f"{base}/api/auth/login",
                    data=json.dumps({"username": "ali_app", "password": "secret123"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(login_req) as r:
                    login_data = json.loads(r.read().decode("utf-8"))
                    ali_token = login_data["token"]

                # Change password
                pw_req = urllib.request.Request(
                    f"{base}/api/auth/password",
                    data=json.dumps({"current_password": "secret123", "new_password": "newpass456"}).encode("utf-8"),
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(pw_req) as r:
                    self.assertEqual(json.loads(r.read().decode("utf-8"))["status"], "ok")

                # Verify bootstrap includes username & needs_cycle_setup
                req = urllib.request.Request(
                    f"{base}/api/bootstrap",
                    headers={"Authorization": f"Bearer {ali_token}"}
                )
                with urllib.request.urlopen(req) as r:
                    boot = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(boot["username"], "ali_app")
                    self.assertEqual(boot["settings"]["currency"], config.DEFAULT_CURRENCY)
                    self.assertEqual(boot["settings"]["cycle_day"], config.CYCLE_DAY)
                    self.assertEqual(boot["settings"]["weekend_rule"], config.WEEKEND_RULE)
                    self.assertEqual(boot["settings"]["weekend_shift"], config.WEEKEND_SHIFT)
                    self.assertTrue(boot["needs_cycle_setup"])
                    cycle_id = boot["selected_cycle"]["id"]

                # Setup cycle via API (customizing cycle_day=10, weekend_rule='fri_sat', weekend_shift='previous', and fixed_saving=2000)
                setup_req = urllib.request.Request(
                    f"{base}/api/cycle/setup",
                    data=json.dumps({
                        "cycle_id": cycle_id,
                        "cycle_day": 10,
                        "currency": "EUR",
                        "weekend_rule": "fri_sat",
                        "weekend_shift": "previous",
                        "salary": 20000,
                        "fixed_saving": 2000,
                        "fixed_expenses": [{"title": "Rent", "amount": 5000}]
                    }).encode("utf-8"),
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(setup_req) as r:
                    after_setup = json.loads(r.read().decode("utf-8"))
                    # Verify updated user schedule & currency returned from /api/cycle/setup
                    self.assertEqual(after_setup["settings"]["cycle_day"], 10)
                    self.assertEqual(after_setup["settings"]["currency"], "EUR")
                    self.assertEqual(after_setup["settings"]["weekend_rule"], "fri_sat")
                    self.assertEqual(after_setup["settings"]["weekend_shift"], "previous")
                    cycle_id = after_setup["selected_cycle"]["id"]
                    # 20000 - 5000 (fixed) - 2000 (fixed_saving) = 13000; remaining NOT auto-added
                    self.assertEqual(after_setup["summary"]["fixed_saving"], 2000.0)
                    self.assertEqual(after_setup["summary"]["remaining_balance"], 13000.0)
                    self.assertEqual(after_setup["savings"]["total_fixed_savings"], 2000.0)
                    self.assertEqual(after_setup["savings"]["cumulative_balance"], 2000.0)
                    self.assertFalse(after_setup["needs_cycle_setup"])

                # Update settings via API to exact calendar day 15
                set_req = urllib.request.Request(
                    f"{base}/api/settings",
                    data=json.dumps({
                        "cycle_day": 15,
                        "weekend_rule": "none",
                        "weekend_shift": "none",
                        "currency": "USD"
                    }).encode("utf-8"),
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(set_req) as r:
                    after_set = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(after_set["settings"]["cycle_day"], 15)
                    self.assertEqual(after_set["settings"]["weekend_rule"], "none")
                    self.assertEqual(after_set["settings"]["weekend_shift"], "none")
                    self.assertEqual(after_set["settings"]["currency"], "USD")

                # Add transaction via API (auto-category)
                tx_req = urllib.request.Request(
                    f"{base}/api/transactions",
                    data=json.dumps({
                        "cycle_id": cycle_id,
                        "type": "expense",
                        "amount": 100,
                        "note": "coffee",
                        "category": "auto",
                        "payment_method": "card"
                    }).encode("utf-8"),
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(tx_req) as r:
                    after_tx = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(after_tx["summary"]["remaining_balance"], 12900.0)
                    self.assertEqual(after_tx["summary"]["card_balance"], 12900.0)
                    self.assertEqual(after_tx["summary"]["cash_balance"], 0.0)
                    self.assertEqual(after_tx["transactions"][0]["category"], "Food & Groceries")

                # ATM Withdrawal transfer (2000 Card -> Cash) + Cash expense (300)
                atm_req = urllib.request.Request(
                    f"{base}/api/transfers",
                    data=json.dumps({
                        "cycle_id": cycle_id,
                        "from_method": "card",
                        "to_method": "cash",
                        "amount": 2000,
                        "note": "ATM"
                    }).encode("utf-8"),
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(atm_req) as r:
                    after_atm = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(after_atm["summary"]["remaining_balance"], 12900.0)
                    self.assertEqual(after_atm["summary"]["card_balance"], 10900.0)
                    self.assertEqual(after_atm["summary"]["cash_balance"], 2000.0)
                    tr_id = after_atm["created_transfer_id"]

                cash_tx_req = urllib.request.Request(
                    f"{base}/api/transactions",
                    data=json.dumps({
                        "cycle_id": cycle_id,
                        "type": "expense",
                        "amount": 300,
                        "note": "groceries",
                        "category": "auto",
                        "payment_method": "cash"
                    }).encode("utf-8"),
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(cash_tx_req) as r:
                    after_cash = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(after_cash["summary"]["remaining_balance"], 12600.0)
                    self.assertEqual(after_cash["summary"]["card_balance"], 10900.0)
                    self.assertEqual(after_cash["summary"]["cash_balance"], 1700.0)

                # Undo ATM transfer restores Card/Cash cleanly
                del_tr_req = urllib.request.Request(
                    f"{base}/api/transfers/{tr_id}?cycle_id={cycle_id}",
                    headers={"Authorization": f"Bearer {ali_token}"},
                    method="DELETE"
                )
                with urllib.request.urlopen(del_tr_req) as r:
                    after_del_tr = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(after_del_tr["summary"]["card_balance"], 12900.0)
                    self.assertEqual(after_del_tr["summary"]["cash_balance"], -300.0)

                # Re-apply ATM 300 cash to keep balances clean for remaining assertions (12600 remaining)
                re_atm_req = urllib.request.Request(
                    f"{base}/api/transfers",
                    data=json.dumps({"cycle_id": cycle_id, "from_method": "card", "to_method": "cash", "amount": 300}).encode("utf-8"),
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(re_atm_req) as r:
                    pass

                # AI Summary via API
                ai_req = urllib.request.Request(
                    f"{base}/api/ai-summary",
                    data=json.dumps({"cycle_id": cycle_id}).encode("utf-8"),
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(ai_req) as r:
                    ai_res = json.loads(r.read().decode("utf-8"))
                    self.assertIn("summary_text", ai_res)
                    self.assertIn("Food & Groceries", ai_res["summary_text"])

                # Language & UI Customization via /api/settings
                cust_req = urllib.request.Request(
                    f"{base}/api/settings",
                    data=json.dumps({
                        "language": "ar",
                        "ui_prefs": {
                            "tabs": ["home", "savings"],
                            "widgets": ["card_cash", "ious"],
                            "onboarding_done": True,
                            "tour_done": True,
                        }
                    }).encode("utf-8"),
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(cust_req) as r:
                    cust_boot = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(cust_boot["settings"]["language"], "ar")
                    self.assertEqual(cust_boot["settings"]["ui_prefs"]["tabs"], ["home", "savings"])
                    self.assertTrue(cust_boot["settings"]["ui_prefs"]["onboarding_done"])
                    self.assertTrue(cust_boot["settings"]["ui_prefs"]["tour_done"])

                # Heartbeat ping
                ping_req = urllib.request.Request(
                    f"{base}/api/ping",
                    data=b"{}",
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(ping_req) as r:
                    self.assertTrue(json.loads(r.read().decode("utf-8"))["ok"])

                # Ask AI (tab explanation without feedback + feature request captured as feedback)
                import ai_assistant
                orig_g = ai_assistant.GEMINI_API_KEY
                orig_o = ai_assistant.OPENAI_API_KEY
                ai_assistant.GEMINI_API_KEY = ""
                ai_assistant.OPENAI_API_KEY = ""
                try:
                    ask_q_req = urllib.request.Request(
                        f"{base}/api/ai-ask",
                        data=json.dumps({
                            "question": "Explain this tab",
                            "tab_context": "savings",
                            "language": "ar",
                            "cycle_id": cycle_id
                        }).encode("utf-8"),
                        headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                        method="POST"
                    )
                    with urllib.request.urlopen(ask_q_req) as r:
                        ask_q_res = json.loads(r.read().decode("utf-8"))
                        self.assertFalse(ask_q_res["feedback_saved"])
                        self.assertIn("خزنة", ask_q_res["answer"])

                    ask_fb_req = urllib.request.Request(
                        f"{base}/api/ai-ask",
                        data=json.dumps({
                            "question": "Please add dark green theme option in settings",
                            "tab_context": "home",
                            "language": "en",
                            "cycle_id": cycle_id
                        }).encode("utf-8"),
                        headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                        method="POST"
                    )
                    with urllib.request.urlopen(ask_fb_req) as r:
                        ask_fb_res = json.loads(r.read().decode("utf-8"))
                        self.assertTrue(ask_fb_res["feedback_saved"])
                        self.assertEqual(ask_fb_res["feedback_category"], "feature")
                        fb_id = ask_fb_res["feedback_id"]
                finally:
                    ai_assistant.GEMINI_API_KEY = orig_g
                    ai_assistant.OPENAI_API_KEY = orig_o

                # Separate /admin page + Admin Auth + Overview + Mark feedback reviewed
                with urllib.request.urlopen(f"{base}/admin") as r:
                    admin_html = r.read().decode("utf-8")
                    self.assertIn("Owner Admin Dashboard", admin_html)

                adm_login_req = urllib.request.Request(
                    f"{base}/api/admin/login",
                    data=json.dumps({"password": "owner_secret_pw"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(adm_login_req) as r:
                    admin_tok = json.loads(r.read().decode("utf-8"))["token"]

                adm_ov_req = urllib.request.Request(
                    f"{base}/api/admin/overview",
                    headers={"Authorization": f"Bearer {admin_tok}"}
                )
                with urllib.request.urlopen(adm_ov_req) as r:
                    ov = json.loads(r.read().decode("utf-8"))
                    self.assertGreaterEqual(ov["total_users"], 1)
                    self.assertGreaterEqual(ov["online_now_count"], 1)
                    self.assertGreaterEqual(ov["open_feedback_count"], 1)
                    self.assertTrue(any(f["id"] == fb_id and f["username"] == "ali_app" for f in ov["feedback"]))

                adm_fb_req = urllib.request.Request(
                    f"{base}/api/admin/feedback",
                    data=json.dumps({"feedback_id": fb_id, "status": "done"}).encode("utf-8"),
                    headers={"Authorization": f"Bearer {admin_tok}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(adm_fb_req) as r:
                    ov2 = json.loads(r.read().decode("utf-8"))
                    self.assertTrue(any(f["id"] == fb_id and f["status"] == "done" for f in ov2["feedback"]))

                # Savings Vault API: optional collect_cycle, custom deposit, goal, and delete
                sav_req = urllib.request.Request(
                    f"{base}/api/savings",
                    data=json.dumps({
                        "action": "collect_cycle",
                        "cycle_id": cycle_id,
                        "amount": 600
                    }).encode("utf-8"),
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(sav_req) as r:
                    sav_res = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(sav_res["summary"]["remaining_balance"], 12000.0)
                    self.assertEqual(sav_res["summary"]["total_saved"], 2600.0)
                    self.assertEqual(sav_res["savings"]["cumulative_balance"], 2600.0)
                    sav_id = sav_res["savings"]["entries"][0]["id"]

                # Goal update
                goal_req = urllib.request.Request(
                    f"{base}/api/savings",
                    data=json.dumps({"action": "goal", "goal": 5200, "cycle_id": cycle_id}).encode("utf-8"),
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(goal_req) as r:
                    g_res = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(g_res["savings"]["savings_goal"], 5200.0)
                    self.assertEqual(g_res["savings"]["goal_progress_pct"], 50.0)

                # Delete optional savings entry restores cycle remaining balance while fixed_saving stays
                del_req = urllib.request.Request(
                    f"{base}/api/savings/{sav_id}?cycle_id={cycle_id}",
                    headers={"Authorization": f"Bearer {ali_token}"},
                    method="DELETE"
                )
                with urllib.request.urlopen(del_req) as r:
                    d_res = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(d_res["summary"]["remaining_balance"], 12600.0)
                    self.assertEqual(d_res["savings"]["cumulative_balance"], 2000.0)

                # Category Budget API (Food spent = 100, cap = 100 -> 100% alert)
                bud_req = urllib.request.Request(
                    f"{base}/api/budgets",
                    data=json.dumps({"category": "Food & Groceries", "limit": 100, "cycle_id": cycle_id}).encode("utf-8"),
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(bud_req) as r:
                    b_res = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(b_res["summary"]["budgets"]["Food & Groceries"], 100.0)
                    self.assertEqual(b_res["summary"]["budget_alerts"][0]["status"], "over")

                # Installment API
                inst_req = urllib.request.Request(
                    f"{base}/api/installments",
                    data=json.dumps({
                        "cycle_id": cycle_id,
                        "title": "Laptop",
                        "monthly_amount": 600,
                        "total_months": 6,
                        "current_installment": 2,
                        "payment_method": "card"
                    }).encode("utf-8"),
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(inst_req) as r:
                    i_res = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(i_res["summary"]["total_installments"], 600.0)
                    self.assertEqual(i_res["summary"]["remaining_balance"], 12000.0)
                    self.assertEqual(i_res["installments"][0]["current_month_num"], 2)

                # IOU API (Lent 400 cash -> remaining 11600, then settle -> 12000)
                iou_req = urllib.request.Request(
                    f"{base}/api/ious",
                    data=json.dumps({
                        "action": "create",
                        "cycle_id": cycle_id,
                        "direction": "lent",
                        "person": "Sara",
                        "amount": 400,
                        "payment_method": "cash"
                    }).encode("utf-8"),
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(iou_req) as r:
                    io_res = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(io_res["summary"]["remaining_balance"], 11600.0)
                    self.assertEqual(io_res["ious"]["total_lent_open"], 400.0)
                    iou_id = io_res["created_iou_id"]

                settle_req = urllib.request.Request(
                    f"{base}/api/ious",
                    data=json.dumps({"action": "settle", "iou_id": iou_id, "cycle_id": cycle_id}).encode("utf-8"),
                    headers={"Authorization": f"Bearer {ali_token}", "Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(settle_req) as r:
                    st_res = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(st_res["summary"]["remaining_balance"], 12000.0)
                    self.assertEqual(st_res["ious"]["total_lent_open"], 0.0)
            finally:
                server.shutdown()
                server.server_close()
        finally:
            web_app.ALLOWED_USER_ID = orig_allowed
            web_app.TELEGRAM_BOT_TOKEN = orig_token
            web_app.ADMIN_PASSWORD = orig_admin_pw

    def test_chart_generation(self):
        user_id = 999999
        cycle = get_or_create_cycle(user_id, "2026-11", "2026-11-05", "2026-12-03", salary=15000.0)
        add_fixed_expense(cycle['id'], "Rent", 4000.0)
        add_transaction(cycle['id'], user_id, 'expense', 500.0, 'Food & Groceries', 'Groceries')
        summary = get_cycle_summary(cycle['id'])

        buf = generate_monthly_chart(summary, currency="USD")
        self.assertIsNotNone(buf)
        data = buf.getvalue()
        self.assertGreater(len(data), 1000)
        self.assertTrue(data.startswith(b'\x89PNG'))

    def test_csv_export(self):
        user_id = 999999
        cycle = get_or_create_cycle(user_id, "2026-11", "2026-11-05", "2026-12-03", salary=15000.0)
        add_transaction(cycle['id'], user_id, 'expense', 25.0, 'Food & Groceries', 'Tea')
        csv_text = export_cycle_transactions_csv(cycle['id'])
        self.assertIn("ID,Date & Time,Type,Category,Amount,Note", csv_text)
        self.assertIn("Tea", csv_text)
        self.assertIn("25.00", csv_text)

    def test_ai_summary_smart_analyzer(self):
        user_id = 888888
        prev = get_or_create_cycle(user_id, "2026-10", "2026-10-05", "2026-11-04", salary=15000.0)
        add_transaction(prev["id"], user_id, "expense", 400.0, "Food & Groceries", "Groceries")

        curr = get_or_create_cycle(user_id, "2026-11", "2026-11-05", "2026-12-03", salary=15000.0)
        add_fixed_expense(curr["id"], "Rent", 5000.0)
        add_transaction(curr["id"], user_id, "expense", 60.0, "Food & Groceries", "Coffee")
        add_transaction(curr["id"], user_id, "expense", 65.0, "Food & Groceries", "Coffee")
        add_transaction(curr["id"], user_id, "expense", 500.0, "Shopping", "Jacket")

        import ai_summary
        orig_gemini = ai_summary.GEMINI_API_KEY
        orig_openai = ai_summary.OPENAI_API_KEY
        try:
            ai_summary.GEMINI_API_KEY = ""
            ai_summary.OPENAI_API_KEY = ""
            res = generate_ai_summary(user_id, curr["id"], currency="USD", today=date(2026, 11, 20))
            self.assertEqual(res["provider"], "smart_local")
            self.assertIn("Shopping", res["summary_text"])
            self.assertIn("Coffee", res["summary_text"])
            self.assertIn("October 2026", res["summary_text"])
            self.assertEqual(res["metrics"]["remaining_balance"], 9375.0)
        finally:
            ai_summary.GEMINI_API_KEY = orig_gemini
            ai_summary.OPENAI_API_KEY = orig_openai

    def test_cumulative_savings_across_months(self):
        user_id = 777777
        oct_c = get_or_create_cycle(user_id, "2026-10", "2026-10-05", "2026-11-04", salary=10000.0)
        add_fixed_expense(oct_c["id"], "Rent", 4000.0)
        add_transaction(oct_c["id"], user_id, "expense", 3500.0, "Shopping", "Clothes")
        # Oct remaining = 2500

        nov_c = get_or_create_cycle(user_id, "2026-11", "2026-11-05", "2026-12-04", salary=12000.0)
        add_fixed_expense(nov_c["id"], "Rent", 4000.0)
        add_transaction(nov_c["id"], user_id, "expense", 5000.0, "Food & Groceries", "Food")
        # Nov remaining = 3000

        dec_c = get_or_create_cycle(user_id, "2026-12", "2026-12-05", "2027-01-04", salary=12000.0)
        add_fixed_expense(dec_c["id"], "Rent", 4000.0)
        # Dec (active) remaining = 8000

        # Collect all past months excluding current active (Dec)
        res = collect_all_months_savings(user_id, exclude_cycle_id=dec_c["id"])
        self.assertEqual(res["collected_count"], 2)
        self.assertEqual(res["total_collected"], 5500.0)

        # Sweeping again should not double-count Oct/Nov
        res_again = collect_all_months_savings(user_id, exclude_cycle_id=dec_c["id"])
        self.assertEqual(res_again["collected_count"], 0)
        self.assertEqual(res_again["total_collected"], 0.0)

        # Partial save from active Dec + external deposit + withdrawal
        collect_cycle_savings(user_id, dec_c["id"], amount=2000.0, note="Early Dec save")
        add_savings_entry(user_id, "deposit", 1000.0, "Existing stash", cycle_id=None, deduct_from_cycle=False)
        add_savings_entry(user_id, "withdraw", 500.0, "Emergency", cycle_id=None, deduct_from_cycle=False)

        ov = get_savings_overview(user_id, active_cycle_id=dec_c["id"])
        # 5500 + 2000 + 1000 - 500 = 8000
        self.assertEqual(ov["cumulative_balance"], 8000.0)
        self.assertEqual(ov["contributing_months"], 3)
        self.assertEqual(get_cycle_summary(dec_c["id"])["remaining_balance"], 6000.0)
        self.assertEqual(ov["total_collectible_past"], 0.0)
        self.assertEqual(ov["total_collectible_all"], 6000.0)

    def test_fixed_monthly_saving_cumulative(self):
        user_id = 666666
        oct_c = get_or_create_cycle(user_id, "2026-10", "2026-10-05", "2026-11-04", salary=15000.0)
        update_cycle_fixed_saving(oct_c["id"], 2000.0)
        add_fixed_expense(oct_c["id"], "Rent", 4000.0)
        add_transaction(oct_c["id"], user_id, "expense", 3000.0, "Shopping", "Clothes")
        # Oct remaining = 15000 - 4000 - 2000 - 3000 = 6000

        nov_c = get_or_create_cycle(user_id, "2026-11", "2026-11-05", "2026-12-04", salary=15000.0)
        update_cycle_fixed_saving(nov_c["id"], 2500.0)
        add_fixed_expense(nov_c["id"], "Rent", 4000.0)
        # Nov remaining = 15000 - 4000 - 2500 = 8500

        # Without adding remaining balance, cumulative savings ALREADY equals 2000 + 2500 = 4500!
        ov = get_savings_overview(user_id, active_cycle_id=nov_c["id"])
        self.assertEqual(ov["total_fixed_savings"], 4500.0)
        self.assertEqual(ov["cumulative_balance"], 4500.0)
        self.assertEqual(ov["contributing_months"], 2)
        self.assertEqual(get_cycle_summary(oct_c["id"])["remaining_balance"], 6000.0)
        self.assertEqual(get_cycle_summary(nov_c["id"])["remaining_balance"], 8500.0)

        # Remaining balances are optional to add
        collect_cycle_savings(user_id, oct_c["id"], amount=1000.0)
        ov2 = get_savings_overview(user_id, active_cycle_id=nov_c["id"])
        self.assertEqual(ov2["cumulative_balance"], 5500.0)
        self.assertEqual(get_cycle_summary(oct_c["id"])["remaining_balance"], 5000.0)

        # Also recognize fixed_expenses rows titled "Saving" / "Savings" / "توفير"
        dec_c = get_or_create_cycle(user_id, "2026-12", "2026-12-05", "2027-01-04", salary=15000.0)
        add_fixed_expense(dec_c["id"], "Rent", 4000.0)
        add_fixed_expense(dec_c["id"], "Saving", 1500.0)
        dec_sum = get_cycle_summary(dec_c["id"])
        self.assertEqual(dec_sum["total_fixed"], 4000.0)
        self.assertEqual(dec_sum["fixed_saving"], 1500.0)
        self.assertEqual(dec_sum["remaining_balance"], 9500.0)
        ov3 = get_savings_overview(user_id, active_cycle_id=dec_c["id"])
        self.assertEqual(ov3["total_fixed_savings"], 6000.0)
        self.assertEqual(ov3["cumulative_balance"], 7000.0)

        # Ensure having BOTH fixed_saving=1500 AND a legacy "Saving 1500" row does NOT double-count
        update_cycle_fixed_saving(dec_c["id"], 1500.0)
        dec_sum_dedup = get_cycle_summary(dec_c["id"])
        self.assertEqual(dec_sum_dedup["fixed_saving"], 1500.0)
        self.assertEqual(dec_sum_dedup["remaining_balance"], 9500.0)
        self.assertEqual(len(dec_sum_dedup["fixed_expenses"]), 1)  # Only Rent remains visible

    def test_cash_and_card_wallet_split(self):
        self.assertEqual(
            parse_quick_text_with_method("50 cash coffee"),
            ("expense", 50.0, "Food & Groceries", "coffee", "cash"),
        )
        self.assertEqual(
            parse_quick_text_with_method("atm 2000"),
            ("transfer_c2cash", 2000.0, "Transfer", "ATM Cash Withdrawal", "card"),
        )

        user_id = 555555
        cyc = get_or_create_cycle(user_id, "2026-12", "2026-12-05", "2027-01-04", salary=10000.0)
        update_cycle_fixed_saving(cyc["id"], 1000.0)
        add_fixed_expense(cyc["id"], "Rent", 3000.0)
        # Card starts at 10000 - 3000 - 1000 = 6000; Cash = 0

        add_wallet_transfer(cyc["id"], user_id, "card", "cash", 1500.0, "ATM")
        add_transaction(cyc["id"], user_id, "expense", 400.0, "Food & Groceries", "Dinner", payment_method="card")
        add_transaction(cyc["id"], user_id, "expense", 250.0, "Transportation", "Taxi", payment_method="cash")
        add_transaction(cyc["id"], user_id, "credit", 100.0, "Income / Credit", "Cashback", payment_method="cash")

        s = get_cycle_summary(cyc["id"])
        self.assertEqual(s["card_balance"], 4100.0)   # 6000 - 1500 - 400
        self.assertEqual(s["cash_balance"], 1350.0)   # 1500 + 100 - 250
        self.assertEqual(s["remaining_balance"], 5450.0)
        self.assertEqual(s["card_balance"] + s["cash_balance"], s["remaining_balance"])

    def test_budgets_installments_ious_and_trends(self):
        user_id = 444444
        oct_c = get_or_create_cycle(user_id, "2026-10", "2026-10-05", "2026-11-04", salary=15000.0)
        nov_c = get_or_create_cycle(user_id, "2026-11", "2026-11-05", "2026-12-04", salary=15000.0)
        dec_c = get_or_create_cycle(user_id, "2026-12", "2026-12-05", "2027-01-04", salary=15000.0)
        jan_c = get_or_create_cycle(user_id, "2027-01", "2027-01-05", "2027-02-04", salary=15000.0)

        # 1. Category Budgets & Alerts
        set_category_budget(user_id, "Food & Groceries", 1000.0)
        set_category_budget(user_id, "Shopping", 500.0)
        add_transaction(dec_c["id"], user_id, "expense", 850.0, "Food & Groceries", "Groceries")  # 85% -> warning
        add_transaction(dec_c["id"], user_id, "expense", 600.0, "Shopping", "Shoes")            # 120% -> over

        # 2. Installments & Countdown (starts Oct, 3 months total -> Oct=1/3, Nov=2/3, Dec=3/3, Jan=paid off)
        add_installment(user_id, "Phone ValU", 1000.0, 3, "2026-10", current_installment=1, payment_method="card")
        dec_inst = get_installments_for_cycle(user_id, "2026-12")[0]
        jan_inst = get_installments_for_cycle(user_id, "2027-01")[0]
        self.assertTrue(dec_inst["is_active_in_cycle"])
        self.assertEqual(dec_inst["current_month_num"], 3)
        self.assertEqual(dec_inst["remaining_months"], 0)
        self.assertFalse(jan_inst["is_active_in_cycle"])
        self.assertTrue(jan_inst["is_completed"])

        # 3. IOUs (Lent 500 cash in Dec, Borrowed 200 card in Dec, settle Lent in Dec to card)
        lent_id = add_iou(user_id, dec_c["id"], "lent", "Ahmed", 500.0, payment_method="cash", note="Dinner")
        add_iou(user_id, dec_c["id"], "borrowed", "Omar", 200.0, payment_method="card")
        dec_s = get_cycle_summary(dec_c["id"])
        self.assertEqual(dec_s["total_installments"], 1000.0)
        # Card = 15000 - 1000(inst) - 850 - 600 + 200(borrowed) = 12750; Cash = -500(lent)
        self.assertEqual(dec_s["card_balance"], 12750.0)
        self.assertEqual(dec_s["cash_balance"], -500.0)
        self.assertEqual(len(dec_s["budget_alerts"]), 2)

        settle_iou(lent_id, user_id, dec_c["id"], settled_method="card")
        dec_s2 = get_cycle_summary(dec_c["id"])
        self.assertEqual(dec_s2["card_balance"], 13250.0)  # +500 repaid to card
        self.assertEqual(get_ious(user_id)["total_lent_open"], 0.0)
        self.assertEqual(get_ious(user_id)["total_borrowed_open"], 200.0)

        # Jan has 0 installments since Phone ValU finished in Dec!
        jan_s = get_cycle_summary(jan_c["id"])
        self.assertEqual(jan_s["total_installments"], 0.0)

        # 4. Multi-Month Trends & Chart
        trends = get_multi_month_trends(user_id, limit=6)
        self.assertEqual(len(trends), 4)
        buf = generate_trend_chart(trends, currency="USD")
        self.assertTrue(buf.getvalue().startswith(b"\x89PNG"))

        # 5. AI Media Parser (missing key fallback check)
        import ai_media
        orig_key = ai_media.GEMINI_API_KEY
        try:
            ai_media.GEMINI_API_KEY = ""
            res = parse_receipt_or_voice_with_gemini(b"fake", "image/jpeg", "USD")
            self.assertTrue(res.get("missing_key"))
        finally:
            ai_media.GEMINI_API_KEY = orig_key


if __name__ == "__main__":
    unittest.main()

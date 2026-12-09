import os
import re
import csv
import io
import hmac
import hashlib
import json
import sqlite3
import threading
import contextlib
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Dict, Any
from config import (
    DB_PATH,
    DATABASE_URL,
    DEFAULT_CURRENCY,
    DEFAULT_LANGUAGE,
    CYCLE_DAY,
    WEEKEND_RULE,
    WEEKEND_SHIFT,
    NOTIFICATION_HOUR,
    NOTIFICATION_MINUTE,
)

def is_postgres() -> bool:
    """Return True if DATABASE_URL is configured for PostgreSQL."""
    import config
    url = getattr(config, "DATABASE_URL", "") or os.getenv("DATABASE_URL", "")
    return url.startswith("postgres://") or url.startswith("postgresql://")

def _get_db_url() -> str:
    import config
    return getattr(config, "DATABASE_URL", "") or os.getenv("DATABASE_URL", "")

def _get_sqlite_path():
    import config
    return config.DB_PATH

def _adapt_sql(sql: str, pg: bool) -> str:
    """Convert '?' placeholders to '%s' when running on PostgreSQL."""
    return sql.replace("?", "%s") if pg else sql

def _row_to_dict(row: Any) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    d = dict(row)
    for k, v in d.items():
        if isinstance(v, datetime):
            d[k] = v.strftime("%Y-%m-%d %H:%M:%S")
    return d

_DB_TLS = threading.local()

def _get_or_open_pg_conn(url: str, validate_if_cached: bool = False):
    """Reuse a thread-local warm PostgreSQL connection (reconnecting transparently if dropped)."""
    import psycopg
    from psycopg.rows import dict_row

    cached = getattr(_DB_TLS, "pg_conn", None)
    cached_url = getattr(_DB_TLS, "pg_url", None)
    if cached is not None and cached_url == url and not getattr(cached, "closed", True):
        try:
            if cached.info.transaction_status == psycopg.pq.TransactionStatus.INERROR:
                cached.rollback()
            if validate_if_cached:
                cached.execute("SELECT 1")
                cached.commit()
            return cached
        except Exception:
            try:
                cached.close()
            except Exception:
                pass
            _DB_TLS.pg_conn = None

    conn = psycopg.connect(url, row_factory=dict_row, connect_timeout=10)
    _DB_TLS.pg_conn = conn
    _DB_TLS.pg_url = url
    return conn

@contextlib.contextmanager
def db_session():
    """Request-scoped DB connection session reusing a single connection across all queries."""
    existing = getattr(_DB_TLS, "active_conn", None)
    if existing is not None:
        yield existing
        return

    if is_postgres():
        conn = _get_or_open_pg_conn(_get_db_url(), validate_if_cached=True)
        _DB_TLS.active_conn = conn
        try:
            yield conn
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            if getattr(conn, "closed", False):
                _DB_TLS.pg_conn = None
            raise
        finally:
            _DB_TLS.active_conn = None
    else:
        db_path = _get_sqlite_path()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_path, check_same_thread=False, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        _DB_TLS.active_conn = conn
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            _DB_TLS.active_conn = None
            conn.close()

@contextlib.contextmanager
def get_connection():
    """Context manager yielding a DB connection (reuses active db_session or cached Postgres socket)."""
    active = getattr(_DB_TLS, "active_conn", None)
    if active is not None:
        yield active
        return

    if is_postgres():
        conn = _get_or_open_pg_conn(_get_db_url(), validate_if_cached=True)
        try:
            yield conn
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            if getattr(conn, "closed", False):
                _DB_TLS.pg_conn = None
            raise
    else:
        db_path = _get_sqlite_path()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_path, check_same_thread=False, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

def _execute(cursor, sql: str, params: tuple = ()):
    pg = is_postgres()
    cursor.execute(_adapt_sql(sql, pg), params)

def _insert_returning_id(cursor, sql: str, params: tuple = ()) -> int:
    pg = is_postgres()
    if pg:
        cursor.execute(_adapt_sql(sql, True) + " RETURNING id", params)
        row = cursor.fetchone()
        return int(row["id"])
    else:
        cursor.execute(sql, params)
        return int(cursor.lastrowid)

def init_db():
    """Create database tables if they do not exist and run safe column migrations."""
    pg = is_postgres()
    pk = "SERIAL PRIMARY KEY" if pg else "INTEGER PRIMARY KEY AUTOINCREMENT"

    with get_connection() as conn:
        cursor = conn.cursor()

        if pg:
            cursor.execute("""
                SELECT column_name FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'user_settings'
            """)
            cols = {r["column_name"] for r in cursor.fetchall()}
            if {"ui_prefs", "last_seen_at", "language", "weekend_rule", "savings_goal"}.issubset(cols):
                cursor.execute("SELECT to_regclass('public.user_feedback') AS t")
                fb = cursor.fetchone()
                if fb and fb.get("t"):
                    return

        # User Settings Table
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id BIGINT PRIMARY KEY,
                currency TEXT NOT NULL DEFAULT 'USD',
                language TEXT NOT NULL DEFAULT 'en',
                cycle_day INTEGER NOT NULL DEFAULT 1,
                weekend_rule TEXT NOT NULL DEFAULT 'sat_sun',
                weekend_shift TEXT NOT NULL DEFAULT 'none',
                notification_hour INTEGER NOT NULL DEFAULT 9,
                notification_minute INTEGER NOT NULL DEFAULT 0,
                web_pin_hash TEXT DEFAULT NULL,
                last_prompted_cycle TEXT DEFAULT NULL,
                last_wrapup_cycle TEXT DEFAULT NULL,
                savings_goal REAL NOT NULL DEFAULT 0.0,
                ui_prefs TEXT NOT NULL DEFAULT '',
                last_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Standalone Web Accounts (optional username + PIN login outside Telegram)
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS web_users (
                id {pk},
                username TEXT NOT NULL UNIQUE,
                pin_hash TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Cycles Table
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS cycles (
                id {pk},
                user_id BIGINT NOT NULL,
                month_key TEXT NOT NULL,
                cycle_start TEXT NOT NULL,
                cycle_end TEXT NOT NULL,
                salary REAL NOT NULL DEFAULT 0.0,
                fixed_saving REAL NOT NULL DEFAULT 0.0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, month_key)
            );
        """)

        # Fixed Expenses Table
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS fixed_expenses (
                id {pk},
                cycle_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                amount REAL NOT NULL,
                category TEXT DEFAULT 'Fixed Expense',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (cycle_id) REFERENCES cycles(id) ON DELETE CASCADE
            );
        """)

        # Transactions Table
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS transactions (
                id {pk},
                cycle_id INTEGER NOT NULL,
                user_id BIGINT NOT NULL,
                type TEXT NOT NULL CHECK(type IN ('expense', 'credit')),
                amount REAL NOT NULL,
                category TEXT NOT NULL,
                note TEXT NOT NULL,
                payment_method TEXT NOT NULL DEFAULT 'card',
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (cycle_id) REFERENCES cycles(id) ON DELETE CASCADE
            );
        """)

        # Wallet Transfers Table (ATM Withdrawals / Card <-> Cash)
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS wallet_transfers (
                id {pk},
                cycle_id INTEGER NOT NULL,
                user_id BIGINT NOT NULL,
                from_method TEXT NOT NULL CHECK(from_method IN ('card', 'cash')),
                to_method TEXT NOT NULL CHECK(to_method IN ('card', 'cash')),
                amount REAL NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (cycle_id) REFERENCES cycles(id) ON DELETE CASCADE
            );
        """)

        # Cumulative Savings Vault Table
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS savings (
                id {pk},
                user_id BIGINT NOT NULL,
                cycle_id INTEGER DEFAULT NULL,
                type TEXT NOT NULL CHECK(type IN ('deposit', 'withdraw')),
                amount REAL NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                deduct_from_cycle INTEGER NOT NULL DEFAULT 1,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (cycle_id) REFERENCES cycles(id) ON DELETE SET NULL
            );
        """)

        # Category Monthly Budget Caps
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS category_budgets (
                id {pk},
                user_id BIGINT NOT NULL,
                category TEXT NOT NULL,
                monthly_limit REAL NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, category)
            );
        """)

        # Installments & Countdown Tracker
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS installments (
                id {pk},
                user_id BIGINT NOT NULL,
                title TEXT NOT NULL,
                monthly_amount REAL NOT NULL,
                total_months INTEGER NOT NULL,
                start_month_key TEXT NOT NULL,
                payment_method TEXT NOT NULL DEFAULT 'card',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Money Lent / Borrowed (IOUs)
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS ious (
                id {pk},
                user_id BIGINT NOT NULL,
                cycle_id INTEGER NOT NULL,
                direction TEXT NOT NULL CHECK(direction IN ('lent', 'borrowed')),
                person TEXT NOT NULL,
                amount REAL NOT NULL,
                payment_method TEXT NOT NULL DEFAULT 'cash',
                note TEXT NOT NULL DEFAULT '',
                affect_balance INTEGER NOT NULL DEFAULT 1,
                settled INTEGER NOT NULL DEFAULT 0,
                settled_cycle_id INTEGER DEFAULT NULL,
                settled_method TEXT DEFAULT NULL,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                settled_at TIMESTAMP DEFAULT NULL,
                FOREIGN KEY (cycle_id) REFERENCES cycles(id) ON DELETE CASCADE
            );
        """)

        # User Feedback & AI Feature Notes Table
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS user_feedback (
                id {pk},
                user_id BIGINT NOT NULL,
                username TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT 'feedback',
                tab_context TEXT NOT NULL DEFAULT 'home',
                user_message TEXT NOT NULL,
                ai_note TEXT NOT NULL DEFAULT '',
                ai_reply TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Safe migrations for existing databases created before upgrades
        if pg:
            cursor.execute("ALTER TABLE user_settings ADD COLUMN IF NOT EXISTS weekend_rule TEXT NOT NULL DEFAULT 'sat_sun';")
            cursor.execute("ALTER TABLE user_settings ADD COLUMN IF NOT EXISTS language TEXT NOT NULL DEFAULT 'en';")
            cursor.execute("ALTER TABLE user_settings ADD COLUMN IF NOT EXISTS ui_prefs TEXT NOT NULL DEFAULT '';")
            cursor.execute("ALTER TABLE user_settings ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP;")
            cursor.execute("ALTER TABLE user_settings ADD COLUMN IF NOT EXISTS savings_goal REAL NOT NULL DEFAULT 0.0;")
            cursor.execute("ALTER TABLE cycles ADD COLUMN IF NOT EXISTS fixed_saving REAL NOT NULL DEFAULT 0.0;")
            cursor.execute("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS payment_method TEXT NOT NULL DEFAULT 'card';")
        else:
            cursor.execute("PRAGMA table_info(user_settings)")
            existing_cols = {row["name"] for row in cursor.fetchall()}
            migrations = {
                "weekend_rule": "TEXT NOT NULL DEFAULT 'sat_sun'",
                "language": "TEXT NOT NULL DEFAULT 'en'",
                "ui_prefs": "TEXT NOT NULL DEFAULT ''",
                "last_seen_at": "TIMESTAMP DEFAULT CURRENT_TIMESTAMP",
                "web_pin_hash": "TEXT DEFAULT NULL",
                "last_prompted_cycle": "TEXT DEFAULT NULL",
                "last_wrapup_cycle": "TEXT DEFAULT NULL",
                "savings_goal": "REAL NOT NULL DEFAULT 0.0",
            }
            for col, col_def in migrations.items():
                if col not in existing_cols:
                    cursor.execute(f"ALTER TABLE user_settings ADD COLUMN {col} {col_def};")

            cursor.execute("PRAGMA table_info(cycles)")
            cycle_cols = {row["name"] for row in cursor.fetchall()}
            if "fixed_saving" not in cycle_cols:
                cursor.execute("ALTER TABLE cycles ADD COLUMN fixed_saving REAL NOT NULL DEFAULT 0.0;")

            cursor.execute("PRAGMA table_info(transactions)")
            tx_cols = {row["name"] for row in cursor.fetchall()}
            if "payment_method" not in tx_cols:
                cursor.execute("ALTER TABLE transactions ADD COLUMN payment_method TEXT NOT NULL DEFAULT 'card';")

        # Performance indexes for per-user and per-cycle lookups
        for idx_sql in (
            "CREATE INDEX IF NOT EXISTS idx_cycles_user_month ON cycles(user_id, month_key)",
            "CREATE INDEX IF NOT EXISTS idx_fixed_cycle ON fixed_expenses(cycle_id)",
            "CREATE INDEX IF NOT EXISTS idx_tx_cycle ON transactions(cycle_id, id)",
            "CREATE INDEX IF NOT EXISTS idx_tx_user ON transactions(user_id)",
            "CREATE INDEX IF NOT EXISTS idx_wt_cycle ON wallet_transfers(cycle_id)",
            "CREATE INDEX IF NOT EXISTS idx_sav_user_cycle ON savings(user_id, cycle_id)",
            "CREATE INDEX IF NOT EXISTS idx_ious_user ON ious(user_id, settled)",
            "CREATE INDEX IF NOT EXISTS idx_inst_user ON installments(user_id)",
        ):
            cursor.execute(idx_sql)

        conn.commit()

# --- PASSWORD / PIN HASHING & AUTH HELPERS ---

def hash_pin(pin: str) -> str:
    """Hash a password or PIN with a random 16-byte salt using PBKDF2-HMAC-SHA256."""
    salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", pin.strip().encode("utf-8"), salt.encode("ascii"), 100_000).hex()
    return f"pbkdf2${salt}${dk}"

def verify_hashed_secret(pin: str, stored: str) -> bool:
    """Verify password/PIN against stored PBKDF2 hash (with legacy SHA-256 fallback)."""
    if not stored:
        return False
    if stored.startswith("pbkdf2$"):
        parts = stored.split("$", 2)
        if len(parts) != 3:
            return False
        _, salt, expected_dk = parts
        dk = hashlib.pbkdf2_hmac("sha256", pin.strip().encode("utf-8"), salt.encode("ascii"), 100_000).hex()
        return hmac.compare_digest(dk, expected_dk)
    legacy = hashlib.sha256(f"salary_tracker_pin_v1:{pin.strip()}".encode("utf-8")).hexdigest()
    return hmac.compare_digest(stored, legacy)

def set_user_web_pin(user_id: int, pin: str):
    get_or_create_user_settings(user_id)
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "UPDATE user_settings SET web_pin_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE user_id = ?", (hash_pin(pin), user_id))

def verify_user_web_pin(user_id: int, pin: str) -> bool:
    settings = get_or_create_user_settings(user_id)
    return verify_hashed_secret(pin, settings.get("web_pin_hash") or "")

def register_web_user(username: str, password: str):
    """Register a standalone app user. Returns (user_id, None) or (None, error_message)."""
    clean_name = username.strip().lower()
    if len(clean_name) < 3:
        return None, "Username must be at least 3 characters."
    if len(password.strip()) < 4:
        return None, "Password must be at least 4 characters."

    pw_hash = hash_pin(password)
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT id FROM web_users WHERE username = ?", (clean_name,))
        if cursor.fetchone():
            return None, "Username is already taken."
        new_id = _insert_returning_id(
            cursor,
            "INSERT INTO web_users (username, pin_hash) VALUES (?, ?)",
            (clean_name, pw_hash)
        )
        uid = -new_id
    get_or_create_user_settings(uid)
    return uid, None

def authenticate_web_user(username: str, password: str):
    """Authenticate a standalone app user. Returns (user_id, None) or (None, error_message)."""
    clean_name = username.strip().lower()
    if not clean_name or not password.strip():
        return None, "Please enter both username and password."
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT id, pin_hash FROM web_users WHERE username = ?", (clean_name,))
        row = cursor.fetchone()
        if not row or not verify_hashed_secret(password, row["pin_hash"]):
            return None, "Invalid username or password."
        return -int(row["id"]), None

def get_web_username(user_id: int) -> Optional[str]:
    """Return the standalone username for negative web user IDs, else None."""
    if user_id >= 0:
        return None
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT username FROM web_users WHERE id = ?", (-int(user_id),))
        row = cursor.fetchone()
        return row["username"] if row else None

def change_web_password(user_id: int, current_password: str, new_password: str):
    """Update password for a standalone web user. Returns (True, None) or (False, error_message)."""
    if user_id >= 0:
        return False, "Password change is only for standalone app accounts."
    if len(new_password.strip()) < 4:
        return False, "New password must be at least 4 characters."
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT id, pin_hash FROM web_users WHERE id = ?", (-int(user_id),))
        row = cursor.fetchone()
        if not row or not verify_hashed_secret(current_password, row["pin_hash"]):
            return False, "Current password is incorrect."
        _execute(cursor, "UPDATE web_users SET pin_hash = ? WHERE id = ?", (hash_pin(new_password), -int(user_id)))
        return True, None

def register_or_login_web_user(username: str, pin: str, allow_register: bool = True) -> Optional[int]:
    """Backward-compatible helper to sign in or register a standalone web user."""
    uid, _ = authenticate_web_user(username, pin)
    if uid is not None:
        return uid
    if not allow_register:
        return None
    # Only register if username does not already exist
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT id FROM web_users WHERE username = ?", (username.strip().lower(),))
        if cursor.fetchone():
            return None
    new_uid, _ = register_web_user(username, pin)
    return new_uid

# --- USER SETTINGS ---

def get_or_create_user_settings(user_id: int) -> Dict[str, Any]:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT * FROM user_settings WHERE user_id = ?", (user_id,))
        row = cursor.fetchone()
        if not row:
            _execute(
                cursor,
                """
                INSERT INTO user_settings (user_id, currency, language, cycle_day, weekend_rule, weekend_shift, notification_hour, notification_minute, last_seen_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    DEFAULT_CURRENCY,
                    DEFAULT_LANGUAGE,
                    CYCLE_DAY,
                    WEEKEND_RULE,
                    WEEKEND_SHIFT,
                    NOTIFICATION_HOUR,
                    NOTIFICATION_MINUTE,
                    datetime.now(timezone.utc).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S"),
                )
            )
            conn.commit()
            _execute(cursor, "SELECT * FROM user_settings WHERE user_id = ?", (user_id,))
            row = cursor.fetchone()
        return _row_to_dict(row)

def get_all_users() -> List[Dict[str, Any]]:
    """Return all registered users (positive Telegram IDs for notifications)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT * FROM user_settings WHERE user_id > 0")
        return [_row_to_dict(r) for r in cursor.fetchall()]

def update_user_settings(user_id: int, updates: Dict[str, Any]):
    """Batch-update multiple user settings in a single query."""
    allowed_keys = {
        'currency',
        'language',
        'cycle_day',
        'weekend_rule',
        'weekend_shift',
        'notification_hour',
        'notification_minute',
        'last_prompted_cycle',
        'last_wrapup_cycle',
        'savings_goal',
        'ui_prefs',
    }
    clean = {k: v for k, v in updates.items() if k in allowed_keys}
    if not clean:
        return
    get_or_create_user_settings(user_id)
    set_clauses = ", ".join(f"{k} = ?" for k in clean)
    params = tuple(clean.values()) + (user_id,)
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, f"UPDATE user_settings SET {set_clauses}, updated_at = CURRENT_TIMESTAMP WHERE user_id = ?", params)

def update_user_setting(user_id: int, key: str, value: Any):
    if key not in (
        'currency', 'language', 'cycle_day', 'weekend_rule', 'weekend_shift',
        'notification_hour', 'notification_minute', 'last_prompted_cycle',
        'last_wrapup_cycle', 'savings_goal', 'ui_prefs',
    ):
        raise ValueError(f"Invalid setting key: {key}")
    update_user_settings(user_id, {key: value})

# --- CYCLES ---

def get_or_create_cycle(user_id: int, month_key: str, cycle_start: str, cycle_end: str, salary: float = 0.0) -> Dict[str, Any]:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT * FROM cycles WHERE user_id = ? AND month_key = ?", (user_id, month_key))
        row = cursor.fetchone()
        if not row:
            cycle_id = _insert_returning_id(
                cursor,
                """
                INSERT INTO cycles (user_id, month_key, cycle_start, cycle_end, salary)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, month_key, cycle_start, cycle_end, salary)
            )
            conn.commit()
            _execute(cursor, "SELECT * FROM cycles WHERE id = ?", (cycle_id,))
            row = cursor.fetchone()
        return _row_to_dict(row)

def update_cycle_salary(cycle_id: int, salary: float):
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "UPDATE cycles SET salary = ? WHERE id = ?", (salary, cycle_id))

def update_cycle_fixed_saving(cycle_id: int, fixed_saving: float):
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "UPDATE cycles SET fixed_saving = ? WHERE id = ?", (max(0.0, float(fixed_saving)), cycle_id))

def update_cycle_dates(cycle_id: int, cycle_start: str, cycle_end: str):
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "UPDATE cycles SET cycle_start = ?, cycle_end = ? WHERE id = ?", (cycle_start, cycle_end, cycle_id))

def get_cycle_by_id(cycle_id: int) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT * FROM cycles WHERE id = ?", (cycle_id,))
        return _row_to_dict(cursor.fetchone())

def get_cycle_by_month(user_id: int, month_key: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT * FROM cycles WHERE user_id = ? AND month_key = ?", (user_id, month_key))
        return _row_to_dict(cursor.fetchone())

def get_all_cycles(user_id: int) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT * FROM cycles WHERE user_id = ? ORDER BY month_key DESC", (user_id,))
        return [_row_to_dict(r) for r in cursor.fetchall()]

def get_previous_cycle(user_id: int, current_cycle_id: int) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(
            cursor,
            """
            SELECT * FROM cycles
            WHERE user_id = ? AND id != ? AND month_key < (SELECT month_key FROM cycles WHERE id = ?)
            ORDER BY month_key DESC LIMIT 1
            """,
            (user_id, current_cycle_id, current_cycle_id)
        )
        return _row_to_dict(cursor.fetchone())

# --- FIXED EXPENSES ---

def add_fixed_expense(cycle_id: int, title: str, amount: float, category: str = "Fixed Expense") -> int:
    with get_connection() as conn:
        cursor = conn.cursor()
        return _insert_returning_id(
            cursor,
            """
            INSERT INTO fixed_expenses (cycle_id, title, amount, category)
            VALUES (?, ?, ?, ?)
            """,
            (cycle_id, title.strip(), amount, category)
        )

def delete_fixed_expense(fixed_id: int):
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "DELETE FROM fixed_expenses WHERE id = ?", (fixed_id,))

def clear_fixed_expenses(cycle_id: int):
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "DELETE FROM fixed_expenses WHERE cycle_id = ?", (cycle_id,))

def get_fixed_expenses(cycle_id: int) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT * FROM fixed_expenses WHERE cycle_id = ? ORDER BY amount DESC", (cycle_id,))
        return [_row_to_dict(r) for r in cursor.fetchall()]

def copy_fixed_expenses(source_cycle_id: int, target_cycle_id: int) -> int:
    source_items = get_fixed_expenses(source_cycle_id)
    with get_connection() as conn:
        cursor = conn.cursor()
        count = 0
        for item in source_items:
            _execute(
                cursor,
                """
                INSERT INTO fixed_expenses (cycle_id, title, amount, category)
                VALUES (?, ?, ?, ?)
                """,
                (target_cycle_id, item['title'], item['amount'], item['category'])
            )
            count += 1
        return count

# --- TRANSACTIONS ---

def add_transaction(
    cycle_id: int,
    user_id: int,
    trans_type: str,
    amount: float,
    category: str,
    note: str,
    payment_method: str = "card",
) -> int:
    method = payment_method.strip().lower()
    if method not in ("card", "cash"):
        method = "card"
    with get_connection() as conn:
        cursor = conn.cursor()
        return _insert_returning_id(
            cursor,
            """
            INSERT INTO transactions (cycle_id, user_id, type, amount, category, note, payment_method)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (cycle_id, user_id, trans_type.lower(), amount, category.strip(), note.strip(), method)
        )


def add_wallet_transfer(
    cycle_id: int,
    user_id: int,
    from_method: str,
    to_method: str,
    amount: float,
    note: str = "",
) -> int:
    fm = from_method.strip().lower()
    tm = to_method.strip().lower()
    if fm not in ("card", "cash") or tm not in ("card", "cash") or fm == tm:
        raise ValueError("Invalid transfer direction")
    clean_note = note.strip() or ("ATM Cash Withdrawal" if fm == "card" else "Cash Deposit to Card")
    with get_connection() as conn:
        cursor = conn.cursor()
        return _insert_returning_id(
            cursor,
            """
            INSERT INTO wallet_transfers (cycle_id, user_id, from_method, to_method, amount, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (cycle_id, user_id, fm, tm, float(amount), clean_note),
        )


def delete_wallet_transfer(transfer_id: int, user_id: int) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "DELETE FROM wallet_transfers WHERE id = ? AND user_id = ?", (transfer_id, user_id))
        return cursor.rowcount > 0


def get_cycle_transfers(cycle_id: int, limit: int = 100) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(
            cursor,
            "SELECT * FROM wallet_transfers WHERE cycle_id = ? ORDER BY timestamp DESC, id DESC LIMIT ?",
            (cycle_id, limit),
        )
        return [_row_to_dict(r) for r in cursor.fetchall()]

def delete_transaction(transaction_id: int, user_id: int) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "DELETE FROM transactions WHERE id = ? AND user_id = ?", (transaction_id, user_id))
        return cursor.rowcount > 0

def get_last_transaction(user_id: int) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT * FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,))
        return _row_to_dict(cursor.fetchone())

def get_cycle_transactions(cycle_id: int, limit: Optional[int] = None, offset: int = 0) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        query = "SELECT * FROM transactions WHERE cycle_id = ? ORDER BY timestamp DESC, id DESC"
        params: List[Any] = [cycle_id]
        if limit is not None:
            query += " LIMIT ? OFFSET ?"
            params.extend([limit, offset])
        _execute(cursor, query, tuple(params))
        return [_row_to_dict(r) for r in cursor.fetchall()]

def count_cycle_transactions(cycle_id: int) -> int:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT COUNT(*) as count FROM transactions WHERE cycle_id = ?", (cycle_id,))
        row = cursor.fetchone()
        return int(row['count']) if row else 0

# --- SUMMARY & ANALYTICS ---

_FIXED_SAVING_RE = re.compile(r'(?i)(?:\bsavings?\b|\bvault\b|ادخار|توفير|تحويش)')


def is_fixed_saving_item(item: Dict[str, Any]) -> bool:
    """Return True if a fixed item represents monthly savings rather than a bill/expense."""
    if str(item.get("category", "")).strip().lower() == "fixed saving":
        return True
    return bool(_FIXED_SAVING_RE.search(str(item.get("title", ""))))


def get_cycle_summary(
    cycle_id: int,
    cycle: Optional[Dict[str, Any]] = None,
    budgets_map: Optional[Dict[str, float]] = None,
    all_installments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    cycle = cycle or get_cycle_by_id(cycle_id)
    if not cycle:
        return {}

    fixed_list = get_fixed_expenses(cycle_id)
    fixed_saving_col = float(cycle.get('fixed_saving') or 0.0)
    total_fixed = 0.0
    fixed_saving_items = 0.0
    deduped_fixed = []
    for item in fixed_list:
        amt = float(item['amount'])
        is_sav = is_fixed_saving_item(item)
        item['is_saving'] = is_sav
        if is_sav:
            if fixed_saving_col > 0:
                # Prevent double-counting when Fixed Monthly Saving is already set
                continue
            fixed_saving_items += amt
        else:
            total_fixed += amt
        deduped_fixed.append(item)

    fixed_list = deduped_fixed
    salary = float(cycle['salary'])
    user_id = int(cycle['user_id'])
    month_key = cycle['month_key']
    fixed_saving = fixed_saving_col if fixed_saving_col > 0 else fixed_saving_items

    installments_list = get_installments_for_cycle(user_id, month_key, rows=all_installments)
    active_installments = [inst for inst in installments_list if inst['is_active_in_cycle']]
    installments_card = sum(inst['monthly_amount'] for inst in active_installments if inst['payment_method'] != 'cash')
    installments_cash = sum(inst['monthly_amount'] for inst in active_installments if inst['payment_method'] == 'cash')
    total_installments = installments_card + installments_cash

    remaining_after_fixed = salary - total_fixed - fixed_saving - total_installments

    with get_connection() as conn:
        cursor = conn.cursor()

        _execute(
            cursor,
            """
            SELECT
                COALESCE(SUM(CASE WHEN type = 'expense' AND COALESCE(payment_method, 'card') = 'card' THEN amount ELSE 0 END), 0.0) as card_exp,
                COALESCE(SUM(CASE WHEN type = 'expense' AND payment_method = 'cash' THEN amount ELSE 0 END), 0.0) as cash_exp,
                COALESCE(SUM(CASE WHEN type = 'credit' AND COALESCE(payment_method, 'card') = 'card' THEN amount ELSE 0 END), 0.0) as card_cred,
                COALESCE(SUM(CASE WHEN type = 'credit' AND payment_method = 'cash' THEN amount ELSE 0 END), 0.0) as cash_cred
            FROM transactions
            WHERE cycle_id = ?
            """,
            (cycle_id,),
        )
        m_row = cursor.fetchone()
        card_expenses = float(m_row["card_exp"])
        cash_expenses = float(m_row["cash_exp"])
        card_credits = float(m_row["card_cred"])
        cash_credits = float(m_row["cash_cred"])
        total_variable = card_expenses + cash_expenses
        total_credits = card_credits + cash_credits

        _execute(
            cursor,
            """
            SELECT
                COALESCE(SUM(CASE WHEN from_method = 'card' AND to_method = 'cash' THEN amount ELSE 0 END), 0.0) as c2cash,
                COALESCE(SUM(CASE WHEN from_method = 'cash' AND to_method = 'card' THEN amount ELSE 0 END), 0.0) as cash2c
            FROM wallet_transfers
            WHERE cycle_id = ?
            """,
            (cycle_id,),
        )
        t_row = cursor.fetchone()
        transfers_card_to_cash = float(t_row["c2cash"])
        transfers_cash_to_card = float(t_row["cash2c"])

        _execute(
            cursor,
            """
            SELECT
                COALESCE(SUM(CASE WHEN cycle_id = ? AND direction = 'borrowed' AND COALESCE(payment_method, 'cash') = 'card' THEN amount ELSE 0 END), 0.0) -
                COALESCE(SUM(CASE WHEN cycle_id = ? AND direction = 'lent' AND COALESCE(payment_method, 'cash') = 'card' THEN amount ELSE 0 END), 0.0) +
                COALESCE(SUM(CASE WHEN settled = 1 AND settled_cycle_id = ? AND direction = 'lent' AND COALESCE(settled_method, payment_method) = 'card' THEN amount ELSE 0 END), 0.0) -
                COALESCE(SUM(CASE WHEN settled = 1 AND settled_cycle_id = ? AND direction = 'borrowed' AND COALESCE(settled_method, payment_method) = 'card' THEN amount ELSE 0 END), 0.0) as iou_card,
                COALESCE(SUM(CASE WHEN cycle_id = ? AND direction = 'borrowed' AND COALESCE(payment_method, 'cash') = 'cash' THEN amount ELSE 0 END), 0.0) -
                COALESCE(SUM(CASE WHEN cycle_id = ? AND direction = 'lent' AND COALESCE(payment_method, 'cash') = 'cash' THEN amount ELSE 0 END), 0.0) +
                COALESCE(SUM(CASE WHEN settled = 1 AND settled_cycle_id = ? AND direction = 'lent' AND COALESCE(settled_method, payment_method) = 'cash' THEN amount ELSE 0 END), 0.0) -
                COALESCE(SUM(CASE WHEN settled = 1 AND settled_cycle_id = ? AND direction = 'borrowed' AND COALESCE(settled_method, payment_method) = 'cash' THEN amount ELSE 0 END), 0.0) as iou_cash
            FROM ious
            WHERE affect_balance = 1 AND (cycle_id = ? OR settled_cycle_id = ?)
            """,
            (cycle_id, cycle_id, cycle_id, cycle_id, cycle_id, cycle_id, cycle_id, cycle_id, cycle_id, cycle_id),
        )
        iou_row = cursor.fetchone()
        iou_net_card = float(iou_row["iou_card"])
        iou_net_cash = float(iou_row["iou_cash"])
        iou_net = iou_net_card + iou_net_cash
        iou_inflow = max(0.0, iou_net)
        iou_outflow = max(0.0, -iou_net)

        _execute(
            cursor,
            """
            SELECT
                COALESCE(SUM(CASE WHEN type = 'deposit' THEN amount ELSE 0 END), 0.0) -
                COALESCE(SUM(CASE WHEN type = 'withdraw' THEN amount ELSE 0 END), 0.0) as net_saved
            FROM savings
            WHERE cycle_id = ? AND deduct_from_cycle = 1
            """,
            (cycle_id,),
        )
        extra_saved = float(cursor.fetchone()['net_saved'])
        total_saved = fixed_saving + extra_saved

        remaining_balance = (salary + total_credits + iou_net) - (total_fixed + fixed_saving + total_installments + total_variable + extra_saved)
        card_balance = (salary + card_credits + transfers_cash_to_card + iou_net_card) - (total_fixed + fixed_saving + installments_card + card_expenses + extra_saved + transfers_card_to_cash)
        cash_balance = (cash_credits + transfers_card_to_cash + iou_net_cash) - (installments_cash + cash_expenses + transfers_cash_to_card)

        _execute(
            cursor,
            """
            SELECT category, SUM(amount) as cat_total, COUNT(*) as cat_count
            FROM transactions
            WHERE cycle_id = ? AND type = 'expense'
            GROUP BY category
            ORDER BY cat_total DESC
            """,
            (cycle_id,)
        )

        cats_raw = cursor.fetchall()
        if budgets_map is None:
            budgets_map = get_category_budgets(user_id)
        category_breakdown = []
        budget_alerts = []
        highest_category = None

        for idx, row in enumerate(cats_raw):
            cat_name = row['category']
            cat_total = float(row['cat_total'])
            pct = (cat_total / total_variable * 100.0) if total_variable > 0 else 0.0
            limit_val = budgets_map.get(cat_name)
            budget_pct = (cat_total / limit_val * 100.0) if (limit_val and limit_val > 0) else None
            budget_status = None
            if budget_pct is not None:
                budget_status = "over" if budget_pct >= 100.0 else ("warning" if budget_pct >= 80.0 else "ok")
                if budget_status in ("over", "warning"):
                    budget_alerts.append({
                        "category": cat_name,
                        "spent": round(cat_total, 2),
                        "limit": round(limit_val, 2),
                        "percentage": round(budget_pct, 1),
                        "status": budget_status,
                    })

            cat_data = {
                'category': cat_name,
                'total': cat_total,
                'count': int(row['cat_count']),
                'percentage': pct,
                'budget_limit': round(limit_val, 2) if limit_val else None,
                'budget_pct': round(budget_pct, 1) if budget_pct is not None else None,
                'budget_status': budget_status,
            }
            category_breakdown.append(cat_data)
            if idx == 0:
                highest_category = cat_data

        return {
            'cycle': cycle,
            'salary': salary,
            'fixed_expenses': fixed_list,
            'total_fixed': total_fixed,
            'installments_list': installments_list,
            'active_installments': active_installments,
            'total_installments': round(total_installments, 2),
            'remaining_after_fixed': remaining_after_fixed,
            'total_variable': total_variable,
            'total_credits': total_credits,
            'total_inflow': salary + total_credits + iou_inflow,
            'total_outflow': total_fixed + total_installments + total_variable + iou_outflow,
            'fixed_saving': fixed_saving,
            'extra_saved': extra_saved,
            'total_saved': total_saved,
            'iou_net': round(iou_net, 2),
            'iou_inflow': round(iou_inflow, 2),
            'iou_outflow': round(iou_outflow, 2),
            'remaining_balance': remaining_balance,
            'card_balance': round(card_balance, 2),
            'cash_balance': round(cash_balance, 2),
            'card_expenses': round(card_expenses, 2),
            'cash_expenses': round(cash_expenses, 2),
            'card_credits': round(card_credits, 2),
            'cash_credits': round(cash_credits, 2),
            'transfers_card_to_cash': round(transfers_card_to_cash, 2),
            'transfers_cash_to_card': round(transfers_cash_to_card, 2),
            'budgets': budgets_map,
            'budget_alerts': budget_alerts,
            'category_breakdown': category_breakdown,
            'highest_category': highest_category
        }


# --- CUMULATIVE SAVINGS VAULT ---

def add_savings_entry(
    user_id: int,
    entry_type: str,
    amount: float,
    note: str = "",
    cycle_id: Optional[int] = None,
    deduct_from_cycle: bool = True,
) -> int:
    clean_type = entry_type.strip().lower()
    if clean_type not in ("deposit", "withdraw"):
        raise ValueError("Invalid savings entry type")
    deduct_flag = 1 if (deduct_from_cycle and cycle_id is not None) else 0
    with get_connection() as conn:
        cursor = conn.cursor()
        return _insert_returning_id(
            cursor,
            """
            INSERT INTO savings (user_id, cycle_id, type, amount, note, deduct_from_cycle)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, cycle_id, clean_type, float(amount), note.strip(), deduct_flag),
        )


def delete_savings_entry(savings_id: int, user_id: int) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "DELETE FROM savings WHERE id = ? AND user_id = ?", (savings_id, user_id))
        return cursor.rowcount > 0


def get_last_savings_entry(user_id: int) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT * FROM savings WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,))
        return _row_to_dict(cursor.fetchone())


def get_savings_entries(user_id: int, limit: int = 100) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(
            cursor,
            """
            SELECT s.*, c.month_key
            FROM savings s
            LEFT JOIN cycles c ON s.cycle_id = c.id
            WHERE s.user_id = ?
            ORDER BY s.timestamp DESC, s.id DESC
            LIMIT ?
            """,
            (user_id, limit),
        )
        return [_row_to_dict(r) for r in cursor.fetchall()]


def get_savings_overview(
    user_id: int,
    active_cycle_id: Optional[int] = None,
    cycles: Optional[List[Dict[str, Any]]] = None,
    cycle_summaries: Optional[Dict[int, Dict[str, Any]]] = None,
    settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Return cumulative savings balance, goal progress, per-month history, and collectible surplus."""
    settings = settings or get_or_create_user_settings(user_id)
    savings_goal = float(settings.get("savings_goal") or 0.0)
    entries = get_savings_entries(user_id, limit=100)

    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(
            cursor,
            """
            SELECT
                COALESCE(SUM(CASE WHEN type = 'deposit' THEN amount ELSE 0 END), 0.0) as deposited,
                COALESCE(SUM(CASE WHEN type = 'withdraw' THEN amount ELSE 0 END), 0.0) as withdrawn
            FROM savings
            WHERE user_id = ?
            """,
            (user_id,),
        )
        totals = cursor.fetchone()
        manual_deposited = float(totals["deposited"])
        total_withdrawn = float(totals["withdrawn"])

        # Saved per linked cycle (all entries linked to a cycle_id, even if not deducted from cycle)
        _execute(
            cursor,
            """
            SELECT
                cycle_id,
                COALESCE(SUM(CASE WHEN type = 'deposit' THEN amount ELSE 0 END), 0.0) -
                COALESCE(SUM(CASE WHEN type = 'withdraw' THEN amount ELSE 0 END), 0.0) as net_saved
            FROM savings
            WHERE user_id = ? AND cycle_id IS NOT NULL
            GROUP BY cycle_id
            """,
            (user_id,),
        )
        saved_by_cycle = {int(r["cycle_id"]): float(r["net_saved"]) for r in cursor.fetchall()}

    if cycles is None:
        cycles = get_all_cycles(user_id)
    if cycle_summaries is None:
        cycle_summaries = {}
    budgets_map = get_category_budgets(user_id)
    all_installments = get_installments_raw(user_id)
    monthly_breakdown: List[Dict[str, Any]] = []
    collectible_cycles: List[Dict[str, Any]] = []
    total_fixed_savings = 0.0
    total_collectible_past = 0.0
    total_collectible_all = 0.0
    contributing_months = 0

    for c in cycles:
        cid = int(c["id"])
        summary = cycle_summaries.get(cid)
        if summary is None:
            summary = get_cycle_summary(cid, cycle=c, budgets_map=budgets_map, all_installments=all_installments)
            cycle_summaries[cid] = summary
        rem = float(summary.get("remaining_balance", 0.0))
        fixed_sav = float(summary.get("fixed_saving", 0.0))
        extra_sav = saved_by_cycle.get(cid, 0.0)
        saved_amt = fixed_sav + extra_sav
        total_fixed_savings += fixed_sav
        is_active = (active_cycle_id is not None and cid == int(active_cycle_id))

        if saved_amt > 0:
            contributing_months += 1

        row_data = {
            "cycle_id": cid,
            "month_key": c["month_key"],
            "cycle_start": c["cycle_start"],
            "cycle_end": c["cycle_end"],
            "salary": float(c["salary"]),
            "fixed_saving": round(fixed_sav, 2),
            "extra_saved": round(extra_sav, 2),
            "saved_amount": round(saved_amt, 2),
            "remaining_balance": round(rem, 2),
            "is_active": is_active,
        }
        if saved_amt != 0 or rem > 0:
            monthly_breakdown.append(row_data)

        if rem > 0.005:
            collectible_cycles.append(row_data)
            total_collectible_all += rem
            if not is_active:
                total_collectible_past += rem

    total_deposited = total_fixed_savings + manual_deposited
    cumulative_balance = total_deposited - total_withdrawn

    goal_progress_pct = (
        min(100.0, max(0.0, (cumulative_balance / savings_goal) * 100.0))
        if savings_goal > 0
        else 0.0
    )

    return {
        "cumulative_balance": round(cumulative_balance, 2),
        "total_fixed_savings": round(total_fixed_savings, 2),
        "manual_deposited": round(manual_deposited, 2),
        "total_deposited": round(total_deposited, 2),
        "total_withdrawn": round(total_withdrawn, 2),
        "savings_goal": round(savings_goal, 2),
        "goal_progress_pct": round(goal_progress_pct, 1),
        "contributing_months": contributing_months,
        "monthly_breakdown": monthly_breakdown,
        "collectible_cycles": collectible_cycles,
        "total_collectible_past": round(total_collectible_past, 2),
        "total_collectible_all": round(total_collectible_all, 2),
        "entries": entries,
    }


def collect_cycle_savings(
    user_id: int,
    cycle_id: int,
    amount: Optional[float] = None,
    note: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Transfer available remaining balance (or custom amount) from a cycle into cumulative savings."""
    cycle = get_cycle_by_id(cycle_id)
    if not cycle or int(cycle["user_id"]) != int(user_id):
        return None

    summary = get_cycle_summary(cycle_id)
    available = float(summary.get("remaining_balance", 0.0))
    save_amount = available if amount is None else float(amount)

    if save_amount <= 0 or available <= 0:
        return None

    # Cap to available remaining balance if sweeping or saving from cycle
    if amount is None:
        save_amount = available

    entry_note = (note or "").strip() or f"Saved surplus from {cycle['month_key']}"
    entry_id = add_savings_entry(
        user_id=user_id,
        entry_type="deposit",
        amount=round(save_amount, 2),
        note=entry_note,
        cycle_id=cycle_id,
        deduct_from_cycle=True,
    )
    return {
        "entry_id": entry_id,
        "cycle_id": cycle_id,
        "month_key": cycle["month_key"],
        "amount": round(save_amount, 2),
    }


def collect_all_months_savings(
    user_id: int,
    exclude_cycle_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Sweep remaining positive balance from all cycles (or all past cycles) into cumulative savings."""
    cycles = get_all_cycles(user_id)
    collected: List[Dict[str, Any]] = []
    total_collected = 0.0

    for c in reversed(cycles):  # Chronological order
        cid = int(c["id"])
        if exclude_cycle_id is not None and cid == int(exclude_cycle_id):
            continue
        res = collect_cycle_savings(user_id, cid)
        if res:
            collected.append(res)
            total_collected += res["amount"]

    return {
        "collected_count": len(collected),
        "total_collected": round(total_collected, 2),
        "months": collected,
    }

def export_cycle_transactions_csv(cycle_id: int) -> str:
    """Generate a clean CSV string of all transactions for the cycle."""
    cycle = get_cycle_by_id(cycle_id)
    if not cycle:
        return ""

    txs = get_cycle_transactions(cycle_id)
    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow(["ID", "Date & Time", "Type", "Category", "Amount", "Note", "Method"])
    for t in reversed(txs):
        writer.writerow([
            t['id'],
            t['timestamp'],
            t['type'].upper(),
            t['category'],
            f"{float(t['amount']):.2f}",
            t['note'],
            (t.get('payment_method') or 'card').upper(),
        ])
    return output.getvalue()


# --- CATEGORY BUDGET CAPS ---

def set_category_budget(user_id: int, category: str, monthly_limit: float):
    clean_cat = category.strip()
    limit_val = float(monthly_limit)
    if limit_val <= 0:
        delete_category_budget(user_id, clean_cat)
        return
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT id FROM category_budgets WHERE user_id = ? AND category = ?", (user_id, clean_cat))
        row = cursor.fetchone()
        if row:
            _execute(
                cursor,
                "UPDATE category_budgets SET monthly_limit = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (limit_val, row["id"]),
            )
        else:
            _execute(
                cursor,
                "INSERT INTO category_budgets (user_id, category, monthly_limit) VALUES (?, ?, ?)",
                (user_id, clean_cat, limit_val),
            )


def delete_category_budget(user_id: int, category: str):
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "DELETE FROM category_budgets WHERE user_id = ? AND category = ?", (user_id, category.strip()))


def get_category_budgets(user_id: int) -> Dict[str, float]:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT category, monthly_limit FROM category_budgets WHERE user_id = ?", (user_id,))
        return {r["category"]: float(r["monthly_limit"]) for r in cursor.fetchall()}


# --- INSTALLMENTS & COUNTDOWN TRACKER ---

def _month_diff(start_key: str, target_key: str) -> int:
    y1, m1 = [int(x) for x in start_key.split("-")]
    y2, m2 = [int(x) for x in target_key.split("-")]
    return (y2 - y1) * 12 + (m2 - m1)


def _add_months(month_key: str, offset: int) -> str:
    y, m = [int(x) for x in month_key.split("-")]
    total = (y * 12 + (m - 1)) + offset
    ny, nm = divmod(total, 12)
    return f"{ny:04d}-{nm + 1:02d}"


def add_installment(
    user_id: int,
    title: str,
    monthly_amount: float,
    total_months: int,
    active_month_key: str,
    current_installment: int = 1,
    payment_method: str = "card",
) -> int:
    curr_idx = max(1, min(int(total_months), int(current_installment)))
    start_month_key = _add_months(active_month_key, -(curr_idx - 1))
    method = payment_method.strip().lower()
    if method not in ("card", "cash"):
        method = "card"
    with get_connection() as conn:
        cursor = conn.cursor()
        return _insert_returning_id(
            cursor,
            """
            INSERT INTO installments (user_id, title, monthly_amount, total_months, start_month_key, payment_method)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, title.strip(), float(monthly_amount), int(total_months), start_month_key, method),
        )


def delete_installment(installment_id: int, user_id: int) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "DELETE FROM installments WHERE id = ? AND user_id = ?", (installment_id, user_id))
        return cursor.rowcount > 0


def get_installments_raw(user_id: int) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT * FROM installments WHERE user_id = ? ORDER BY id DESC", (user_id,))
        return [_row_to_dict(r) for r in cursor.fetchall()]


def get_installments_for_cycle(user_id: int, month_key: str, rows: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    if rows is None:
        rows = get_installments_raw(user_id)

    result: List[Dict[str, Any]] = []
    for r in rows:
        total_m = int(r["total_months"])
        m_num = _month_diff(r["start_month_key"], month_key) + 1
        is_active = (1 <= m_num <= total_m)
        is_completed = (m_num > total_m)
        rem_months = max(0, total_m - max(0, m_num))
        end_month_key = _add_months(r["start_month_key"], total_m - 1)
        result.append({
            **r,
            "monthly_amount": float(r["monthly_amount"]),
            "total_months": total_m,
            "current_month_num": m_num,
            "remaining_months": rem_months,
            "end_month_key": end_month_key,
            "is_active_in_cycle": is_active,
            "is_completed": is_completed,
            "just_finished": (m_num == total_m + 1),
        })
    return result


# --- MONEY LENT / BORROWED (IOU TRACKER) ---

def add_iou(
    user_id: int,
    cycle_id: int,
    direction: str,
    person: str,
    amount: float,
    payment_method: str = "cash",
    note: str = "",
    affect_balance: bool = True,
) -> int:
    clean_dir = direction.strip().lower()
    if clean_dir not in ("lent", "borrowed"):
        raise ValueError("Invalid IOU direction")
    method = payment_method.strip().lower()
    if method not in ("card", "cash"):
        method = "cash"
    with get_connection() as conn:
        cursor = conn.cursor()
        return _insert_returning_id(
            cursor,
            """
            INSERT INTO ious (user_id, cycle_id, direction, person, amount, payment_method, note, affect_balance)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, cycle_id, clean_dir, person.strip(), float(amount), method, note.strip(), 1 if affect_balance else 0),
        )


def settle_iou(
    iou_id: int,
    user_id: int,
    settled_cycle_id: int,
    settled_method: Optional[str] = None,
) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT * FROM ious WHERE id = ? AND user_id = ? AND settled = 0", (iou_id, user_id))
        row = cursor.fetchone()
        if not row:
            return False
        method = (settled_method or row["payment_method"] or "cash").strip().lower()
        if method not in ("card", "cash"):
            method = "cash"
        _execute(
            cursor,
            """
            UPDATE ious
            SET settled = 1, settled_cycle_id = ?, settled_method = ?, settled_at = CURRENT_TIMESTAMP
            WHERE id = ? AND user_id = ?
            """,
            (settled_cycle_id, method, iou_id, user_id),
        )
        return cursor.rowcount > 0


def delete_iou(iou_id: int, user_id: int) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "DELETE FROM ious WHERE id = ? AND user_id = ?", (iou_id, user_id))
        return cursor.rowcount > 0


def get_ious(user_id: int) -> Dict[str, Any]:
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT * FROM ious WHERE user_id = ? ORDER BY settled ASC, id DESC", (user_id,))
        entries = [_row_to_dict(r) for r in cursor.fetchall()]

    total_lent_open = sum(float(e["amount"]) for e in entries if e["direction"] == "lent" and not e["settled"])
    total_borrowed_open = sum(float(e["amount"]) for e in entries if e["direction"] == "borrowed" and not e["settled"])
    return {
        "entries": entries,
        "total_lent_open": round(total_lent_open, 2),
        "total_borrowed_open": round(total_borrowed_open, 2),
        "net_open": round(total_lent_open - total_borrowed_open, 2),
    }


# --- MULTI-MONTH TRENDS ---

def get_multi_month_trends(
    user_id: int,
    limit: int = 6,
    cycles: Optional[List[Dict[str, Any]]] = None,
    cycle_summaries: Optional[Dict[int, Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    source_cycles = (cycles if cycles is not None else get_all_cycles(user_id))[:limit]
    summaries = cycle_summaries if cycle_summaries is not None else {}
    trends: List[Dict[str, Any]] = []
    for c in reversed(source_cycles):  # Chronological order
        cid = int(c["id"])
        s = summaries.get(cid)
        if s is None:
            s = get_cycle_summary(cid)
            summaries[cid] = s
        total_spent = float(s.get("total_fixed", 0.0)) + float(s.get("total_installments", 0.0)) + float(s.get("total_variable", 0.0))
        trends.append({
            "cycle_id": int(c["id"]),
            "month_key": c["month_key"],
            "salary": round(float(s.get("salary", 0.0)), 2),
            "total_fixed": round(float(s.get("total_fixed", 0.0)), 2),
            "total_installments": round(float(s.get("total_installments", 0.0)), 2),
            "total_variable": round(float(s.get("total_variable", 0.0)), 2),
            "total_spent": round(total_spent, 2),
            "total_saved": round(float(s.get("total_saved", 0.0)), 2),
            "remaining_balance": round(float(s.get("remaining_balance", 0.0)), 2),
        })
    return trends


# --- ACTIVITY TRACKING, FEEDBACK NOTES & OWNER ANALYTICS ---

def _utc_now_str() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")


def _parse_utc_ts(val: Any) -> Optional[datetime]:
    if not val:
        return None
    if isinstance(val, datetime):
        return val.replace(tzinfo=None)
    s = str(val).strip().replace("T", " ")
    for fmt_str in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:26], fmt_str)
        except ValueError:
            continue
    return None


def touch_user_activity(user_id: int):
    """Record latest activity timestamp for online presence tracking."""
    now_str = _utc_now_str()
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "UPDATE user_settings SET last_seen_at = ? WHERE user_id = ?", (now_str, user_id))
        if cursor.rowcount == 0:
            get_or_create_user_settings(user_id)


def add_user_feedback(
    user_id: int,
    username: str,
    category: str,
    tab_context: str,
    user_message: str,
    ai_note: str = "",
    ai_reply: str = "",
) -> int:
    clean_cat = (category or "feedback").strip().lower()
    if clean_cat not in ("feature", "bug", "feedback", "question"):
        clean_cat = "feedback"
    with get_connection() as conn:
        cursor = conn.cursor()
        return _insert_returning_id(
            cursor,
            """
            INSERT INTO user_feedback (user_id, username, category, tab_context, user_message, ai_note, ai_reply, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?)
            """,
            (
                int(user_id),
                (username or f"User {user_id}").strip(),
                clean_cat,
                (tab_context or "home").strip()[:40],
                user_message.strip(),
                ai_note.strip(),
                ai_reply.strip(),
                _utc_now_str(),
            ),
        )


def list_user_feedback(status_filter: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        if status_filter and status_filter in ("open", "reviewed", "done"):
            _execute(
                cursor,
                "SELECT * FROM user_feedback WHERE status = ? ORDER BY id DESC LIMIT ?",
                (status_filter, int(limit)),
            )
        else:
            _execute(cursor, "SELECT * FROM user_feedback ORDER BY id DESC LIMIT ?", (int(limit),))
        return [_row_to_dict(r) for r in cursor.fetchall()]


def update_feedback_status(feedback_id: int, status: str) -> bool:
    clean = (status or "").strip().lower()
    if clean not in ("open", "reviewed", "done"):
        raise ValueError("Invalid feedback status")
    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "UPDATE user_feedback SET status = ? WHERE id = ?", (clean, int(feedback_id)))
        return cursor.rowcount > 0


def get_admin_overview(online_window_minutes: int = 5) -> Dict[str, Any]:
    """Return user counts, live online status, usage totals, and recorded AI feedback."""
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    online_cutoff = now_utc - timedelta(minutes=online_window_minutes)
    day_cutoff = now_utc - timedelta(hours=24)

    with get_connection() as conn:
        cursor = conn.cursor()
        _execute(cursor, "SELECT user_id, currency, language, cycle_day, last_seen_at, updated_at FROM user_settings ORDER BY updated_at DESC")
        settings_rows = [_row_to_dict(r) for r in cursor.fetchall()]

        _execute(cursor, "SELECT id, username, created_at FROM web_users")
        web_map = {-int(r["id"]): dict(r) for r in cursor.fetchall()}

        _execute(cursor, "SELECT user_id, COUNT(*) AS cnt FROM cycles GROUP BY user_id")
        cycle_counts = {int(r["user_id"]): int(r["cnt"]) for r in cursor.fetchall()}

        _execute(cursor, "SELECT user_id, COUNT(*) AS cnt FROM transactions GROUP BY user_id")
        tx_counts = {int(r["user_id"]): int(r["cnt"]) for r in cursor.fetchall()}

        _execute(cursor, "SELECT COUNT(*) AS cnt FROM cycles")
        total_cycles = int(cursor.fetchone()["cnt"])

        _execute(cursor, "SELECT COUNT(*) AS cnt FROM transactions")
        total_transactions = int(cursor.fetchone()["cnt"])

    feedback_list = list_user_feedback(limit=150)
    open_feedback_count = sum(1 for f in feedback_list if f.get("status") == "open")

    users_summary: List[Dict[str, Any]] = []
    seen_uids = set()
    online_now = 0
    active_24h = 0

    for row in settings_rows:
        uid = int(row["user_id"])
        seen_uids.add(uid)
        last_dt = _parse_utc_ts(row.get("last_seen_at")) or _parse_utc_ts(row.get("updated_at"))
        is_online = bool(last_dt and last_dt >= online_cutoff)
        is_24h = bool(last_dt and last_dt >= day_cutoff)
        if is_online:
            online_now += 1
        if is_24h:
            active_24h += 1
        web_info = web_map.get(uid)
        users_summary.append({
            "user_id": uid,
            "username": web_info["username"] if web_info else f"Telegram #{uid}",
            "account_type": "web" if uid < 0 else "telegram",
            "currency": row.get("currency", DEFAULT_CURRENCY),
            "language": row.get("language", DEFAULT_LANGUAGE),
            "cycle_day": int(row.get("cycle_day", CYCLE_DAY)),
            "is_online": is_online,
            "last_seen_at": str(row.get("last_seen_at") or row.get("updated_at") or ""),
            "cycles_count": cycle_counts.get(uid, 0),
            "transactions_count": tx_counts.get(uid, 0),
        })

    for uid, w in web_map.items():
        if uid not in seen_uids:
            users_summary.append({
                "user_id": uid,
                "username": w["username"],
                "account_type": "web",
                "currency": DEFAULT_CURRENCY,
                "language": DEFAULT_LANGUAGE,
                "cycle_day": CYCLE_DAY,
                "is_online": False,
                "last_seen_at": str(w.get("created_at") or ""),
                "cycles_count": cycle_counts.get(uid, 0),
                "transactions_count": tx_counts.get(uid, 0),
            })

    users_summary.sort(key=lambda u: (not u["is_online"], u["last_seen_at"]))
    web_count = sum(1 for u in users_summary if u["account_type"] == "web")
    tg_count = sum(1 for u in users_summary if u["account_type"] == "telegram")

    return {
        "total_users": len(users_summary),
        "web_users_count": web_count,
        "telegram_users_count": tg_count,
        "online_now_count": online_now,
        "active_24h_count": active_24h,
        "online_window_minutes": online_window_minutes,
        "total_cycles": total_cycles,
        "total_transactions": total_transactions,
        "open_feedback_count": open_feedback_count,
        "total_feedback_count": len(feedback_list),
        "users": users_summary,
        "feedback": feedback_list,
    }

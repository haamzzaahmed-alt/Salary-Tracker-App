import sqlite3
import csv
import io
import contextlib
from datetime import datetime, date
from typing import Optional, List, Dict, Any, Tuple
from config import DB_PATH, DEFAULT_CURRENCY, CYCLE_DAY, WEEKEND_SHIFT, NOTIFICATION_HOUR, NOTIFICATION_MINUTE

@contextlib.contextmanager
def get_connection():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()

def init_db():
    """Create database tables if they do not exist."""
    with get_connection() as conn:
        cursor = conn.cursor()
        
        # User Settings Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id INTEGER PRIMARY KEY,
                currency TEXT NOT NULL DEFAULT 'EGP',
                cycle_day INTEGER NOT NULL DEFAULT 5,
                weekend_shift TEXT NOT NULL DEFAULT 'previous',
                notification_hour INTEGER NOT NULL DEFAULT 9,
                notification_minute INTEGER NOT NULL DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Cycles Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS cycles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                month_key TEXT NOT NULL,
                cycle_start TEXT NOT NULL,
                cycle_end TEXT NOT NULL,
                salary REAL NOT NULL DEFAULT 0.0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, month_key)
            );
        """)

        # Fixed Expenses Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS fixed_expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cycle_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                amount REAL NOT NULL,
                category TEXT DEFAULT 'Fixed Expense',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (cycle_id) REFERENCES cycles(id) ON DELETE CASCADE
            );
        """)

        # Transactions Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cycle_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                type TEXT NOT NULL CHECK(type IN ('expense', 'credit')),
                amount REAL NOT NULL,
                category TEXT NOT NULL,
                note TEXT NOT NULL,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (cycle_id) REFERENCES cycles(id) ON DELETE CASCADE
            );
        """)
        conn.commit()

# --- USER SETTINGS ---

def get_or_create_user_settings(user_id: int) -> Dict[str, Any]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM user_settings WHERE user_id = ?", (user_id,))
        row = cursor.fetchone()
        if not row:
            cursor.execute("""
                INSERT INTO user_settings (user_id, currency, cycle_day, weekend_shift, notification_hour, notification_minute)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (user_id, DEFAULT_CURRENCY, CYCLE_DAY, WEEKEND_SHIFT, NOTIFICATION_HOUR, NOTIFICATION_MINUTE))
            conn.commit()
            cursor.execute("SELECT * FROM user_settings WHERE user_id = ?", (user_id,))
            row = cursor.fetchone()
        return dict(row)

def update_user_setting(user_id: int, key: str, value: Any):
    allowed_keys = ['currency', 'cycle_day', 'weekend_shift', 'notification_hour', 'notification_minute']
    if key not in allowed_keys:
        raise ValueError(f"Invalid setting key: {key}")
    with get_connection() as conn:
        cursor = conn.cursor()
        get_or_create_user_settings(user_id)  # Ensure row exists
        cursor.execute(f"UPDATE user_settings SET {key} = ?, updated_at = CURRENT_TIMESTAMP WHERE user_id = ?", (value, user_id))
        conn.commit()

# --- CYCLES ---

def get_or_create_cycle(user_id: int, month_key: str, cycle_start: str, cycle_end: str, salary: float = 0.0) -> Dict[str, Any]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM cycles WHERE user_id = ? AND month_key = ?", (user_id, month_key))
        row = cursor.fetchone()
        if not row:
            cursor.execute("""
                INSERT INTO cycles (user_id, month_key, cycle_start, cycle_end, salary)
                VALUES (?, ?, ?, ?, ?)
            """, (user_id, month_key, cycle_start, cycle_end, salary))
            conn.commit()
            cycle_id = cursor.lastrowid
            cursor.execute("SELECT * FROM cycles WHERE id = ?", (cycle_id,))
            row = cursor.fetchone()
        return dict(row)

def update_cycle_salary(cycle_id: int, salary: float):
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("UPDATE cycles SET salary = ? WHERE id = ?", (salary, cycle_id))
        conn.commit()

def get_cycle_by_id(cycle_id: int) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM cycles WHERE id = ?", (cycle_id,))
        row = cursor.fetchone()
        return dict(row) if row else None

def get_cycle_by_month(user_id: int, month_key: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM cycles WHERE user_id = ? AND month_key = ?", (user_id, month_key))
        row = cursor.fetchone()
        return dict(row) if row else None

def get_all_cycles(user_id: int) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM cycles WHERE user_id = ? ORDER BY month_key DESC", (user_id,))
        return [dict(r) for r in cursor.fetchall()]

def get_previous_cycle(user_id: int, current_cycle_id: int) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM cycles 
            WHERE user_id = ? AND id != ? AND created_at < (SELECT created_at FROM cycles WHERE id = ?)
            ORDER BY created_at DESC LIMIT 1
        """, (user_id, current_cycle_id, current_cycle_id))
        row = cursor.fetchone()
        return dict(row) if row else None

# --- FIXED EXPENSES ---

def add_fixed_expense(cycle_id: int, title: str, amount: float, category: str = "Fixed Expense") -> int:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO fixed_expenses (cycle_id, title, amount, category)
            VALUES (?, ?, ?, ?)
        """, (cycle_id, title.strip(), amount, category))
        conn.commit()
        return cursor.lastrowid

def delete_fixed_expense(fixed_id: int):
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM fixed_expenses WHERE id = ?", (fixed_id,))
        conn.commit()

def clear_fixed_expenses(cycle_id: int):
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM fixed_expenses WHERE cycle_id = ?", (cycle_id,))
        conn.commit()

def get_fixed_expenses(cycle_id: int) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM fixed_expenses WHERE cycle_id = ? ORDER BY amount DESC", (cycle_id,))
        return [dict(r) for r in cursor.fetchall()]

def copy_fixed_expenses(source_cycle_id: int, target_cycle_id: int) -> int:
    source_items = get_fixed_expenses(source_cycle_id)
    with get_connection() as conn:
        cursor = conn.cursor()
        count = 0
        for item in source_items:
            cursor.execute("""
                INSERT INTO fixed_expenses (cycle_id, title, amount, category)
                VALUES (?, ?, ?, ?)
            """, (target_cycle_id, item['title'], item['amount'], item['category']))
            count += 1
        conn.commit()
        return count

# --- TRANSACTIONS ---

def add_transaction(cycle_id: int, user_id: int, trans_type: str, amount: float, category: str, note: str) -> int:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO transactions (cycle_id, user_id, type, amount, category, note)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (cycle_id, user_id, trans_type.lower(), amount, category.strip(), note.strip()))
        conn.commit()
        return cursor.lastrowid

def delete_transaction(transaction_id: int, user_id: int) -> bool:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM transactions WHERE id = ? AND user_id = ?", (transaction_id, user_id))
        conn.commit()
        return cursor.rowcount > 0

def get_last_transaction(user_id: int) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,))
        row = cursor.fetchone()
        return dict(row) if row else None

def get_cycle_transactions(cycle_id: int, limit: Optional[int] = None, offset: int = 0) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        query = "SELECT * FROM transactions WHERE cycle_id = ? ORDER BY timestamp DESC, id DESC"
        params: List[Any] = [cycle_id]
        if limit is not None:
            query += " LIMIT ? OFFSET ?"
            params.extend([limit, offset])
        cursor.execute(query, params)
        return [dict(r) for r in cursor.fetchall()]

def count_cycle_transactions(cycle_id: int) -> int:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) as count FROM transactions WHERE cycle_id = ?", (cycle_id,))
        row = cursor.fetchone()
        return row['count'] if row else 0

# --- SUMMARY & ANALYTICS ---

def get_cycle_summary(cycle_id: int) -> Dict[str, Any]:
    cycle = get_cycle_by_id(cycle_id)
    if not cycle:
        return {}

    fixed_list = get_fixed_expenses(cycle_id)
    total_fixed = sum(item['amount'] for item in fixed_list)
    salary = cycle['salary']
    remaining_after_fixed = salary - total_fixed

    with get_connection() as conn:
        cursor = conn.cursor()
        
        # Variable expenses sum
        cursor.execute("SELECT COALESCE(SUM(amount), 0.0) as total FROM transactions WHERE cycle_id = ? AND type = 'expense'", (cycle_id,))
        total_variable = cursor.fetchone()['total']

        # Credits sum
        cursor.execute("SELECT COALESCE(SUM(amount), 0.0) as total FROM transactions WHERE cycle_id = ? AND type = 'credit'", (cycle_id,))
        total_credits = cursor.fetchone()['total']

        # Current available remaining balance
        # Formula: (Salary + Total Credits) - (Fixed Expenses + Variable Expenses)
        remaining_balance = (salary + total_credits) - (total_fixed + total_variable)

        # Categories breakdown for variable expenses
        cursor.execute("""
            SELECT category, SUM(amount) as cat_total, COUNT(*) as cat_count
            FROM transactions 
            WHERE cycle_id = ? AND type = 'expense'
            GROUP BY category
            ORDER BY cat_total DESC
        """, (cycle_id,))
        
        cats_raw = cursor.fetchall()
        category_breakdown = []
        highest_category = None

        for idx, row in enumerate(cats_raw):
            pct = (row['cat_total'] / total_variable * 100.0) if total_variable > 0 else 0.0
            cat_data = {
                'category': row['category'],
                'total': row['cat_total'],
                'count': row['cat_count'],
                'percentage': pct
            }
            category_breakdown.append(cat_data)
            if idx == 0:
                highest_category = cat_data

        return {
            'cycle': cycle,
            'salary': salary,
            'fixed_expenses': fixed_list,
            'total_fixed': total_fixed,
            'remaining_after_fixed': remaining_after_fixed,
            'total_variable': total_variable,
            'total_credits': total_credits,
            'total_inflow': salary + total_credits,
            'total_outflow': total_fixed + total_variable,
            'remaining_balance': remaining_balance,
            'category_breakdown': category_breakdown,
            'highest_category': highest_category
        }

def export_cycle_transactions_csv(cycle_id: int) -> str:
    """Generate a clean CSV string of all transactions for the cycle."""
    cycle = get_cycle_by_id(cycle_id)
    if not cycle:
        return ""

    txs = get_cycle_transactions(cycle_id)
    output = io.StringIO()
    writer = csv.writer(output)
    
    # Headers
    writer.writerow(["ID", "Date & Time", "Type", "Category", "Amount", "Note"])
    for t in reversed(txs):  # Chronological order
        writer.writerow([
            t['id'],
            t['timestamp'],
            t['type'].upper(),
            t['category'],
            f"{t['amount']:.2f}",
            t['note']
        ])
    return output.getvalue()

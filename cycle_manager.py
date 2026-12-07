from datetime import date, timedelta
from typing import Tuple, List, Optional
import calendar
from config import CYCLE_DAY, WEEKEND_DAYS, WEEKEND_SHIFT

def get_cycle_start_date(year: int, month: int, shift_direction: str = WEEKEND_SHIFT, cycle_day: int = CYCLE_DAY) -> date:
    """
    Calculate the actual salary date for a given year and month.
    Defaults to Day 5 of the month, adjusted if it falls on Friday (4) or Saturday (5).
    """
    # Max days in this month
    _, max_days = calendar.monthrange(year, month)
    target_day = max(1, min(int(cycle_day), max_days))
    target_date = date(year, month, target_day)

    # Check if target_date falls on weekend (Friday=4, Saturday=5)
    weekday = target_date.weekday()
    if weekday in WEEKEND_DAYS:
        if shift_direction == "previous":
            # Shift back to Thursday
            if weekday == 4:  # Friday -> Thursday (-1 day)
                target_date = target_date - timedelta(days=1)
            elif weekday == 5:  # Saturday -> Thursday (-2 days)
                target_date = target_date - timedelta(days=2)
        else:
            # Shift forward to Sunday
            if weekday == 4:  # Friday -> Sunday (+2 days)
                target_date = target_date + timedelta(days=2)
            elif weekday == 5:  # Saturday -> Sunday (+1 day)
                target_date = target_date + timedelta(days=1)

    return target_date

def get_next_month(year: int, month: int) -> Tuple[int, int]:
    """Return (year, month) for the next month."""
    if month == 12:
        return year + 1, 1
    return year, month + 1

def get_prev_month(year: int, month: int) -> Tuple[int, int]:
    """Return (year, month) for the previous month."""
    if month == 1:
        return year - 1, 12
    return year, month - 1

def get_cycle_range(year: int, month: int, shift_direction: str = WEEKEND_SHIFT, cycle_day: int = CYCLE_DAY) -> Tuple[date, date, str]:
    """
    Get (start_date, end_date, cycle_key) for a given cycle month.
    The cycle runs from this month's salary date until the day before next month's salary date.
    Cycle key is formatted as 'YYYY-MM'.
    """
    start_date = get_cycle_start_date(year, month, shift_direction, cycle_day)
    next_y, next_m = get_next_month(year, month)
    next_start_date = get_cycle_start_date(next_y, next_m, shift_direction, cycle_day)
    end_date = next_start_date - timedelta(days=1)
    cycle_key = f"{year:04d}-{month:02d}"
    return start_date, end_date, cycle_key

def get_active_cycle(target_date: Optional[date] = None, shift_direction: str = WEEKEND_SHIFT, cycle_day: int = CYCLE_DAY) -> Tuple[date, date, str]:
    """
    Determine the active cycle for any given date (default today).
    If target_date is before this month's salary date, it belongs to last month's cycle.
    """
    if target_date is None:
        target_date = date.today()

    current_month_start = get_cycle_start_date(target_date.year, target_date.month, shift_direction, cycle_day)
    
    if target_date < current_month_start:
        # Belongs to previous month's cycle
        prev_y, prev_m = get_prev_month(target_date.year, target_date.month)
        return get_cycle_range(prev_y, prev_m, shift_direction, cycle_day)
    else:
        # Belongs to current month's cycle
        return get_cycle_range(target_date.year, target_date.month, shift_direction, cycle_day)

def get_cycle_progress(start_date: date, end_date: date, today: Optional[date] = None) -> Tuple[int, int, int, float]:
    """
    Returns (days_passed, days_remaining, total_days, percentage_completed).
    """
    if today is None:
        today = date.today()

    total_days = (end_date - start_date).days + 1
    if today < start_date:
        days_passed = 0
    elif today > end_date:
        days_passed = total_days
    else:
        days_passed = (today - start_date).days + 1

    days_remaining = max(0, total_days - days_passed)
    percentage = (days_passed / total_days) * 100.0 if total_days > 0 else 0.0
    return days_passed, days_remaining, total_days, percentage

def format_date_human(d: date) -> str:
    """e.g. '05 Nov 2026' or 'Thu, 04 Dec 2026'"""
    return d.strftime("%a, %d %b %Y")

def get_month_name(month_key: str) -> str:
    """Convert '2026-11' to 'November 2026'"""
    parts = month_key.split("-")
    if len(parts) == 2:
        y, m = int(parts[0]), int(parts[1])
        return f"{calendar.month_name[m]} {y}"
    return month_key

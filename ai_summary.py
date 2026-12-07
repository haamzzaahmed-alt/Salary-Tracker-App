import asyncio
import json
import logging
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from config import GEMINI_API_KEY, GEMINI_MODEL, OPENAI_API_KEY, OPENAI_MODEL, get_gemini_models
from cycle_manager import get_cycle_progress, get_month_name
from database import (
    get_cycle_summary,
    get_cycle_transactions,
    get_previous_cycle,
)

logger = logging.getLogger(__name__)


def _build_financial_context(
    user_id: int,
    cycle_id: int,
    currency: str,
    today: Optional[date] = None,
) -> Optional[Dict[str, Any]]:
    """Collect structured financial metrics for a cycle and previous-cycle comparison."""
    summary = get_cycle_summary(cycle_id)
    if not summary:
        return None

    cycle = summary["cycle"]
    start_d = date.fromisoformat(cycle["cycle_start"])
    end_d = date.fromisoformat(cycle["cycle_end"])
    days_passed, days_remaining, total_days, pct_time = get_cycle_progress(start_d, end_d, today=today)

    salary = float(summary["salary"])
    total_fixed = float(summary["total_fixed"])
    fixed_saving = float(summary.get("fixed_saving") or 0.0)
    total_variable = float(summary["total_variable"])
    total_credits = float(summary["total_credits"])
    remaining_balance = float(summary["remaining_balance"])
    discretionary_budget = float(summary["remaining_after_fixed"]) + total_credits

    burn_rate = (total_variable / days_passed) if days_passed > 0 else 0.0
    safe_daily = (remaining_balance / days_remaining) if days_remaining > 0 and remaining_balance > 0 else 0.0
    projected_end_balance = remaining_balance - (burn_rate * days_remaining)
    fixed_ratio_pct = (total_fixed / salary * 100.0) if salary > 0 else 0.0
    variable_used_pct = (total_variable / discretionary_budget * 100.0) if discretionary_budget > 0 else 0.0

    transactions = get_cycle_transactions(cycle_id, limit=150)
    expense_txs = [t for t in transactions if t["type"] == "expense"]
    credit_txs = [t for t in transactions if t["type"] == "credit"]

    top_expenses = sorted(expense_txs, key=lambda t: float(t["amount"]), reverse=True)[:5]

    # Group repeated notes (case-insensitive) to highlight frequent small leaks
    note_totals: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"label": "", "count": 0, "total": 0.0})
    for t in expense_txs:
        raw_note = str(t.get("note", "")).strip()
        key = raw_note.lower()
        if not key:
            continue
        if not note_totals[key]["label"]:
            note_totals[key]["label"] = raw_note
        note_totals[key]["count"] += 1
        note_totals[key]["total"] += float(t["amount"])

    repeated_habits = sorted(
        [v for v in note_totals.values() if v["count"] >= 2],
        key=lambda x: x["total"],
        reverse=True,
    )[:3]

    # Previous cycle comparison
    prev_comparison: Optional[Dict[str, Any]] = None
    prev_cycle = get_previous_cycle(user_id, cycle_id)
    if prev_cycle:
        prev_sum = get_cycle_summary(prev_cycle["id"])
        if prev_sum:
            prev_var = float(prev_sum["total_variable"])
            diff = total_variable - prev_var
            diff_pct = ((diff / prev_var) * 100.0) if prev_var > 0 else None
            prev_comparison = {
                "month_name": get_month_name(prev_cycle["month_key"]),
                "salary": float(prev_sum["salary"]),
                "total_fixed": float(prev_sum["total_fixed"]),
                "total_variable": prev_var,
                "remaining_balance": float(prev_sum["remaining_balance"]),
                "highest_category": prev_sum.get("highest_category"),
                "variable_diff": diff,
                "variable_diff_pct": diff_pct,
            }

    return {
        "month_name": get_month_name(cycle["month_key"]),
        "cycle_start": cycle["cycle_start"],
        "cycle_end": cycle["cycle_end"],
        "currency": currency,
        "days_passed": days_passed,
        "days_remaining": days_remaining,
        "total_days": total_days,
        "pct_time": round(pct_time, 1),
        "salary": salary,
        "total_fixed": total_fixed,
        "fixed_saving": fixed_saving,
        "fixed_ratio_pct": round(fixed_ratio_pct, 1),
        "fixed_expenses": [
            {"title": f["title"], "amount": float(f["amount"])}
            for f in summary["fixed_expenses"][:10]
        ],
        "total_credits": total_credits,
        "credit_count": len(credit_txs),
        "total_variable": total_variable,
        "expense_count": len(expense_txs),
        "discretionary_budget": discretionary_budget,
        "variable_used_pct": round(variable_used_pct, 1),
        "remaining_balance": remaining_balance,
        "burn_rate": round(burn_rate, 2),
        "safe_daily": round(safe_daily, 2),
        "projected_end_balance": round(projected_end_balance, 2),
        "category_breakdown": summary["category_breakdown"],
        "highest_category": summary["highest_category"],
        "top_expenses": [
            {
                "amount": float(t["amount"]),
                "category": t["category"],
                "note": t["note"],
            }
            for t in top_expenses
        ],
        "repeated_habits": repeated_habits,
        "previous_cycle": prev_comparison,
    }


def _build_llm_prompt(ctx: Dict[str, Any]) -> str:
    """Create a concise, data-rich prompt for LLM financial summarization."""
    payload = json.dumps(ctx, ensure_ascii=False, indent=2)
    return (
        "You are a concise, practical personal finance coach inside a Telegram salary tracker.\n"
        "Analyze the user's monthly salary cycle data below and write a crisp, helpful AI Summary.\n\n"
        "Strict rules:\n"
        "- Only use numbers and facts present in the JSON data. Never invent transactions or numbers.\n"
        "- Use clean plain text with light bullet points and emojis (no Markdown tables, no # headings, no **bold** syntax clutter — keep it readable on mobile).\n"
        "- Structure into 4 short sections:\n"
        "  1) Overall Verdict & Cashflow Pace (balance, daily burn vs safe daily allowance, projected end-of-cycle balance)\n"
        "  2) Where Your Money Went (top spending category, fixed expenses load, and any notable large or repeated expenses)\n"
        "  3) Month-over-Month Trend (only if previous_cycle is present; otherwise skip)\n"
        "  4) 2-3 Actionable Steps to Save More Before Cycle End (specific targets with numbers in the user's currency)\n"
        "- Keep total response under 1,200 characters.\n\n"
        f"Financial Data JSON:\n{payload}"
    )


def _call_gemini_api(prompt: str) -> Optional[Tuple[str, str]]:
    """Call Google Gemini REST API using stdlib urllib. Returns (text, model) or None."""
    if not GEMINI_API_KEY:
        return None

    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.4,
            "maxOutputTokens": 700,
        },
    }).encode("utf-8")

    last_err = None
    for model_name in get_gemini_models():
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_name}:generateContent?key={GEMINI_API_KEY}"
        )
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            candidates = data.get("candidates") or []
            if not candidates:
                continue
            parts = candidates[0].get("content", {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts).strip()
            if text:
                return text, model_name
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code == 404:
                continue
            raise
    if last_err:
        raise last_err
    return None


def _call_openai_api(prompt: str) -> Optional[Tuple[str, str]]:
    """Call OpenAI Chat Completions REST API using stdlib urllib. Returns (text, model) or None."""
    if not OPENAI_API_KEY:
        return None

    url = "https://api.openai.com/v1/chat/completions"
    body = json.dumps({
        "model": OPENAI_MODEL,
        "temperature": 0.4,
        "max_tokens": 700,
        "messages": [
            {"role": "system", "content": "You are a concise, practical personal finance coach."},
            {"role": "user", "content": prompt},
        ],
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {OPENAI_API_KEY}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    choices = data.get("choices") or []
    if not choices:
        return None
    text = (choices[0].get("message", {}).get("content") or "").strip()
    if not text:
        return None
    return text, OPENAI_MODEL


def _build_smart_local_summary(ctx: Dict[str, Any]) -> str:
    """Deterministic, insightful financial summary when no LLM API key is configured."""
    curr = ctx["currency"]
    salary = ctx["salary"]
    fixed = ctx["total_fixed"]
    variable = ctx["total_variable"]
    credits = ctx["total_credits"]
    remaining = ctx["remaining_balance"]
    days_left = ctx["days_remaining"]
    days_passed = ctx["days_passed"]
    burn = ctx["burn_rate"]
    safe_daily = ctx["safe_daily"]
    projected = ctx["projected_end_balance"]

    lines: List[str] = []

    # 1. Verdict & Pace
    if salary == 0 and variable == 0 and fixed == 0:
        return (
            f"📌 No financial data recorded yet for {ctx['month_name']}.\n\n"
            f"Start by setting your salary & fixed expenses (⚙️ Cycle Setup), then log a few daily expenses to unlock personalized spending insights!"
        )

    if remaining <= 0:
        verdict = f"🔴 Over budget by {abs(remaining):,.2f} {curr}."
    elif days_left > 0 and burn > safe_daily * 1.15 and variable > 0:
        verdict = f"🟡 Watch your pace — spending {burn:,.0f} {curr}/day vs. safe limit {safe_daily:,.0f} {curr}/day."
    else:
        verdict = f"🟢 On track with {remaining:,.2f} {curr} remaining."

    lines.append("1️⃣ Cashflow & Pace")
    lines.append(f"• Status: {verdict}")
    if days_passed > 0 and variable > 0:
        lines.append(f"• Burn rate: {burn:,.2f} {curr}/day over {days_passed} day(s).")
    if days_left > 0:
        lines.append(f"• Safe allowance: {safe_daily:,.2f} {curr}/day for the next {days_left} day(s).")
        proj_label = "surplus" if projected >= 0 else "shortfall"
        lines.append(f"• Projected cycle-end {proj_label}: {abs(projected):,.2f} {curr}.")

    # 2. Where Money Went
    lines.append("")
    lines.append("2️⃣ Spending Breakdown")
    if salary > 0:
        lines.append(f"• Fixed commitments consume {ctx['fixed_ratio_pct']:.1f}% of salary ({fixed:,.2f} {curr}).")
    if credits > 0:
        lines.append(f"• Extra credits added +{credits:,.2f} {curr} across {ctx['credit_count']} entry/entries.")

    highest = ctx.get("highest_category")
    if highest:
        lines.append(
            f"• Top category: {highest['category']} at {highest['total']:,.2f} {curr} "
            f"({highest['percentage']:.1f}% of variable spend, {highest['count']} entries)."
        )
    else:
        lines.append("• No variable expenses logged yet in this cycle.")

    if ctx["top_expenses"]:
        top_tx = ctx["top_expenses"][0]
        lines.append(f"• Biggest single expense: {top_tx['amount']:,.2f} {curr} on \"{top_tx['note']}\" ({top_tx['category']}).")

    if ctx["repeated_habits"]:
        habit = ctx["repeated_habits"][0]
        lines.append(
            f"• Repeated habit: \"{habit['label']}\" logged {habit['count']}x totaling {habit['total']:,.2f} {curr}."
        )

    # 3. Month-over-Month
    prev = ctx.get("previous_cycle")
    if prev and (prev["total_variable"] > 0 or variable > 0):
        lines.append("")
        lines.append(f"3️⃣ vs. {prev['month_name']}")
        diff = prev["variable_diff"]
        if prev["variable_diff_pct"] is not None:
            direction = "higher" if diff > 0 else "lower"
            lines.append(
                f"• Variable spending is {abs(prev['variable_diff_pct']):.1f}% {direction} "
                f"({abs(diff):,.2f} {curr} difference vs. {prev['total_variable']:,.2f} {curr})."
            )
        else:
            lines.append(f"• Previous cycle variable spend was {prev['total_variable']:,.2f} {curr}.")

    # 4. Actionable Steps
    lines.append("")
    lines.append("4️⃣ Action Plan")
    if highest:
        cut_20 = highest["total"] * 0.20
        lines.append(f"• Target a 20% trim in {highest['category']} to save ~{cut_20:,.0f} {curr}.")
    if days_left > 0 and remaining > 0:
        lines.append(f"• Cap daily spending at {safe_daily:,.0f} {curr}/day until {ctx['cycle_end']}.")
    elif remaining <= 0:
        lines.append("• Pause non-essential spending until the next salary cycle starts.")
    if ctx["fixed_ratio_pct"] > 55 and salary > 0:
        lines.append("• Fixed costs exceed 55% of salary — review subscriptions or recurring bills next cycle.")

    return "\n".join(lines)


def generate_ai_summary(
    user_id: int,
    cycle_id: int,
    currency: str = "USD",
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Generate an AI-powered financial summary for the given cycle.
    Uses Gemini API or OpenAI API if configured, with an automatic Smart Analyzer fallback.
    """
    ctx = _build_financial_context(user_id, cycle_id, currency, today=today)
    if not ctx:
        return {
            "summary_text": "Cycle not found.",
            "provider": "smart_local",
            "model": "Built-in Analyzer",
            "month_name": "",
            "metrics": {},
        }

    prompt = _build_llm_prompt(ctx)
    provider = "smart_local"
    model_used = "Built-in Smart Analyzer"
    summary_text = ""

    if GEMINI_API_KEY:
        try:
            res = _call_gemini_api(prompt)
            if res:
                summary_text, model_used = res
                provider = "gemini"
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as e:
            logger.warning(f"Gemini API call failed, falling back: {e}")
        except Exception as e:
            logger.warning(f"Unexpected Gemini error, falling back: {e}")

    if not summary_text and OPENAI_API_KEY:
        try:
            res = _call_openai_api(prompt)
            if res:
                summary_text, model_used = res
                provider = "openai"
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as e:
            logger.warning(f"OpenAI API call failed, falling back: {e}")
        except Exception as e:
            logger.warning(f"Unexpected OpenAI error, falling back: {e}")

    if not summary_text:
        summary_text = _build_smart_local_summary(ctx)

    return {
        "summary_text": summary_text,
        "provider": provider,
        "model": model_used,
        "month_name": ctx["month_name"],
        "metrics": {
            "remaining_balance": ctx["remaining_balance"],
            "burn_rate": ctx["burn_rate"],
            "safe_daily": ctx["safe_daily"],
            "projected_end_balance": ctx["projected_end_balance"],
        },
    }


async def generate_ai_summary_async(
    user_id: int,
    cycle_id: int,
    currency: str = "USD",
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """Async wrapper so Telegram handlers don't block the event loop."""
    return await asyncio.to_thread(generate_ai_summary, user_id, cycle_id, currency, today)

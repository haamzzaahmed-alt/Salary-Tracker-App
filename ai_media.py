import asyncio
import base64
import json
import logging
import re
import urllib.error
import urllib.request
from typing import Any, Dict

from categories import CATEGORIES, detect_category
from config import GEMINI_API_KEY, GEMINI_MODEL, get_gemini_models

logger = logging.getLogger(__name__)

VALID_CATEGORIES = [c[1] for c in CATEGORIES]


def _normalize_category(raw_cat: str, note: str) -> str:
    clean = (raw_cat or "").strip()
    for valid in VALID_CATEGORIES:
        if clean.lower() == valid.lower():
            return valid
    return detect_category(note)


def parse_receipt_or_voice_with_gemini(
    data_bytes: bytes,
    mime_type: str,
    currency: str = "USD",
) -> Dict[str, Any]:
    """
    Use Gemini Multimodal API to extract a transaction from a receipt image or voice note.
    Returns dict with keys: type, amount, category, note, payment_method (or error).
    """
    if not GEMINI_API_KEY:
        return {
            "error": "GEMINI_API_KEY is not configured. Add a free Gemini API key in .env / Vercel env vars to enable Receipt & Voice scanning.",
            "missing_key": True,
        }

    b64_data = base64.b64encode(data_bytes).decode("ascii")
    cat_list = ", ".join(VALID_CATEGORIES)
    prompt = (
        f"Extract the financial transaction from this receipt image or voice audio (default currency: {currency}).\n"
        f"Return ONLY a valid JSON object (no markdown fences) with these exact keys:\n"
        f'- "type": "expense" or "credit"\n'
        f'- "amount": positive number (total paid or received)\n'
        f'- "category": one of [{cat_list}] (or "Income / Credit" if credit)\n'
        f'- "note": short 2-5 word merchant/description\n'
        f'- "payment_method": "card" or "cash" (infer from receipt/audio, default "card")\n'
        f'If unreadable or no amount found, return {{"error": "Could not detect transaction amount"}}.'
    )

    payload = json.dumps({
        "contents": [{
            "parts": [
                {"text": prompt},
                {
                    "inline_data": {
                        "mime_type": mime_type,
                        "data": b64_data,
                    }
                },
            ]
        }],
        "generationConfig": {
            "temperature": 0.1,
            "maxOutputTokens": 300,
        },
    }).encode("utf-8")

    raw_resp = None
    used_model = GEMINI_MODEL
    last_http_err = None
    for model_name in get_gemini_models():
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_name}:generateContent?key={GEMINI_API_KEY}"
        )
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw_resp = json.loads(resp.read().decode("utf-8"))
                used_model = model_name
                break
        except urllib.error.HTTPError as e:
            last_http_err = e
            err_body = e.read().decode("utf-8", errors="ignore")
            logger.warning(f"Gemini media ({model_name}) HTTP error {e.code}: {err_body[:200]}")
            if e.code == 404:
                continue
            return {"error": f"Gemini API error ({e.code}). Check your GEMINI_API_KEY."}
        except Exception as e:
            logger.warning(f"Gemini media request failed: {e}")
            return {"error": f"Could not reach Gemini API: {e}"}

    if raw_resp is None:
        code = last_http_err.code if last_http_err else 404
        return {"error": f"Gemini API error ({code}). Check your GEMINI_API_KEY / GEMINI_MODEL."}

    candidates = raw_resp.get("candidates") or []
    if not candidates:
        return {"error": "No response from Gemini."}

    parts = candidates[0].get("content", {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts).strip()
    # Strip optional markdown code fences
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text, flags=re.IGNORECASE).strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r'\{.*\}', text, re.DOTALL)
        if not m:
            return {"error": "Could not parse receipt/voice output."}
        try:
            parsed = json.loads(m.group(0))
        except json.JSONDecodeError:
            return {"error": "Could not parse receipt/voice JSON."}

    if parsed.get("error"):
        return {"error": str(parsed["error"])}

    try:
        amount = float(str(parsed.get("amount", 0)).replace(",", ""))
        if amount <= 0:
            raise ValueError
    except (TypeError, ValueError):
        return {"error": "Could not detect a positive transaction amount."}

    trans_type = str(parsed.get("type", "expense")).strip().lower()
    if trans_type not in ("expense", "credit"):
        trans_type = "expense"

    note = str(parsed.get("note", "")).strip() or ("Receipt Expense" if trans_type == "expense" else "Credit")
    category = "Income / Credit" if trans_type == "credit" else _normalize_category(str(parsed.get("category", "")), note)
    method = str(parsed.get("payment_method", "card")).strip().lower()
    if method not in ("card", "cash"):
        method = "card"

    return {
        "type": trans_type,
        "amount": round(amount, 2),
        "category": category,
        "note": note,
        "payment_method": method,
        "model": used_model,
    }


async def parse_receipt_or_voice_async(
    data_bytes: bytes,
    mime_type: str,
    currency: str = "USD",
) -> Dict[str, Any]:
    return await asyncio.to_thread(parse_receipt_or_voice_with_gemini, data_bytes, mime_type, currency)

import base64
import gzip
import hashlib
import hmac
import json
import logging
import os
import re
import threading
import time
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

from config import (
    ADMIN_PASSWORD,
    ALLOWED_USER_ID,
    BASE_DIR,
    CYCLE_DAY,
    DEFAULT_LANGUAGE,
    PORT,
    TELEGRAM_BOT_TOKEN,
    WEB_APP_SECRET,
    WEEKEND_RULE,
    WEEKEND_SHIFT,
)
from cycle_manager import get_active_cycle, get_cycle_progress, get_month_name
from database import (
    add_fixed_expense,
    add_installment,
    add_iou,
    add_savings_entry,
    add_transaction,
    add_wallet_transfer,
    authenticate_web_user,
    change_web_password,
    clear_fixed_expenses,
    collect_all_months_savings,
    collect_cycle_savings,
    copy_fixed_expenses,
    db_session,
    delete_installment,
    delete_iou,
    delete_savings_entry,
    delete_transaction,
    delete_wallet_transfer,
    export_cycle_transactions_csv,
    get_admin_overview,
    get_all_cycles,
    get_category_budgets,
    get_cycle_by_id,
    get_cycle_summary,
    get_cycle_transactions,
    get_cycle_transfers,
    get_ious,
    get_multi_month_trends,
    get_or_create_cycle,
    get_or_create_user_settings,
    get_previous_cycle,
    get_savings_overview,
    get_web_username,
    init_db,
    is_fixed_saving_item,
    is_postgres,
    register_web_user,
    set_category_budget,
    settle_iou,
    touch_user_activity,
    update_cycle_dates,
    update_cycle_fixed_saving,
    update_cycle_salary,
    update_feedback_status,
    update_user_setting,
    update_user_settings,
    verify_user_web_pin,
)
from categories import detect_category
from ai_summary import generate_ai_summary
from ai_media import parse_receipt_or_voice_with_gemini
from ai_assistant import ask_app_ai

logger = logging.getLogger(__name__)
STATIC_DIR = BASE_DIR / "static"
_DB_INIT_LOCK = threading.Lock()
_DB_INITIALIZED = False


def _ensure_db_ready():
    """Ensure DB tables exist (safe for serverless cold starts)."""
    global _DB_INITIALIZED
    if _DB_INITIALIZED:
        return
    with _DB_INIT_LOCK:
        if not _DB_INITIALIZED:
            with db_session():
                init_db()
            _DB_INITIALIZED = True


def _get_signing_secret() -> bytes:
    """Stable HMAC signing secret across restarts and serverless invocations."""
    import tempfile
    secret = WEB_APP_SECRET or TELEGRAM_BOT_TOKEN or os.getenv("DATABASE_URL", "")
    if secret:
        return hashlib.sha256(f"salary_tracker_web:{secret}".encode("utf-8")).digest()

    for candidate_dir in (BASE_DIR, Path(tempfile.gettempdir())):
        fallback_file = candidate_dir / ".app_secret"
        try:
            if fallback_file.exists():
                return fallback_file.read_text(encoding="utf-8").strip().encode("utf-8")
            generated = hashlib.sha256(os.urandom(32)).hexdigest()
            fallback_file.write_text(generated, encoding="utf-8")
            return generated.encode("utf-8")
        except OSError:
            continue
    return hashlib.sha256(b"salary_tracker_ephemeral_fallback").digest()


def create_session_token(user_id: int, ttl_seconds: int = 30 * 86400) -> str:
    """Create a stateless HMAC-SHA256 signed session token."""
    exp = int(time.time()) + ttl_seconds
    payload = json.dumps({"uid": int(user_id), "exp": exp}, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    sig = hmac.new(_get_signing_secret(), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_session_token(token: str) -> Optional[int]:
    """Verify session token and return user_id if valid and not expired."""
    if not token or "." not in token:
        return None
    try:
        b64, sig = token.strip().split(".", 1)
        expected_sig = hmac.new(_get_signing_secret(), b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        padded = b64 + "=" * (-len(b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        uid = int(data["uid"])
        if uid > 0 and ALLOWED_USER_ID is not None and uid != ALLOWED_USER_ID:
            return None
        return uid
    except Exception:
        return None


def verify_telegram_init_data(init_data: str) -> Optional[int]:
    """
    Cryptographically verify Telegram Mini App initData using TELEGRAM_BOT_TOKEN.
    Returns Telegram user_id if valid, else None.
    """
    if not init_data or not TELEGRAM_BOT_TOKEN:
        return None
    try:
        parsed = parse_qs(init_data, strict_parsing=True)
        hash_vals = parsed.get("hash")
        if not hash_vals:
            return None
        received_hash = hash_vals[0]

        pairs = []
        for k, v in parsed.items():
            if k != "hash":
                pairs.append(f"{k}={v[0]}")
        pairs.sort()
        data_check_string = "\n".join(pairs)

        secret_key = hmac.new(b"WebAppData", TELEGRAM_BOT_TOKEN.encode("utf-8"), hashlib.sha256).digest()
        computed_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()

        if not hmac.compare_digest(computed_hash, received_hash):
            return None

        auth_date = int(parsed.get("auth_date", ["0"])[0])
        if time.time() - auth_date > 86400:
            return None

        user_json = parsed.get("user", ["{}"])[0]
        user_obj = json.loads(unquote(user_json))
        uid = int(user_obj["id"])
        if ALLOWED_USER_ID is not None and uid != ALLOWED_USER_ID:
            return None
        return uid
    except Exception as e:
        logger.warning(f"Telegram initData verification failed: {e}")
        return None


def create_admin_token(ttl_seconds: int = 12 * 3600) -> str:
    """Create a separate HMAC-SHA256 signed token for Owner / Admin Dashboard."""
    exp = int(time.time()) + ttl_seconds
    payload = json.dumps({"admin": True, "exp": exp}, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    sig = hmac.new(_get_signing_secret(), b"admin:" + b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_admin_token(token: str) -> bool:
    if not token or "." not in token:
        return False
    try:
        b64, sig = token.strip().split(".", 1)
        expected_sig = hmac.new(_get_signing_secret(), b"admin:" + b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return False
        padded = b64 + "=" * (-len(b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        return bool(data.get("admin")) and int(data.get("exp", 0)) >= int(time.time())
    except Exception:
        return False


DEFAULT_UI_TABS = ["home", "dashboard", "statement", "savings"]
DEFAULT_UI_WIDGETS = ["card_cash", "receipt_scan", "fixed_expenses", "budgets", "installments", "ious", "ai_summary", "trends"]


def _parse_ui_prefs(raw: Any) -> Dict[str, Any]:
    base = {
        "tabs": list(DEFAULT_UI_TABS),
        "widgets": list(DEFAULT_UI_WIDGETS),
        "onboarding_done": False,
        "tour_done": False,
    }
    if not raw:
        return base
    try:
        obj = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(obj, dict):
            return base
        tabs = [t for t in obj.get("tabs", DEFAULT_UI_TABS) if t in DEFAULT_UI_TABS]
        if "home" not in tabs:
            tabs.insert(0, "home")
        widgets = [w for w in obj.get("widgets", DEFAULT_UI_WIDGETS) if w in DEFAULT_UI_WIDGETS]
        return {
            "tabs": tabs,
            "widgets": widgets,
            "onboarding_done": bool(obj.get("onboarding_done", False)),
            "tour_done": bool(obj.get("tour_done", False)),
        }
    except Exception:
        return base


def _resolve_active_cycle(user_id: int, settings: Optional[Dict[str, Any]] = None) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Load user settings and return (settings, active_cycle) using user's cycle_day & weekend rules."""
    if settings is None:
        settings = get_or_create_user_settings(user_id)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)
    start_date, end_date, active_month_key = get_active_cycle(
        shift_direction=shift_dir,
        cycle_day=cycle_day,
        weekend_rule=weekend_rule,
    )
    active_cycle = get_or_create_cycle(
        user_id,
        active_month_key,
        start_date.isoformat(),
        end_date.isoformat(),
    )
    return settings, active_cycle


def _apply_cycle_preferences(user_id: int, body: Dict[str, Any]) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """Update user cycle/account preferences in one batch UPDATE and refresh active cycle dates if changed."""
    updates: Dict[str, Any] = {}
    schedule_changed = False
    if "currency" in body:
        curr = str(body["currency"]).strip().upper()[:6]
        if curr:
            updates["currency"] = curr
    if "language" in body and str(body["language"]).lower() in ("en", "ar"):
        updates["language"] = str(body["language"]).lower()
    if "ui_prefs" in body and isinstance(body["ui_prefs"], dict):
        clean_prefs = _parse_ui_prefs(body["ui_prefs"])
        updates["ui_prefs"] = json.dumps(clean_prefs, separators=(",", ":"))
    if "weekend_rule" in body and str(body["weekend_rule"]).lower() in ("none", "sat_sun", "fri_sat"):
        updates["weekend_rule"] = str(body["weekend_rule"]).lower()
        schedule_changed = True
    if "weekend_shift" in body and str(body["weekend_shift"]).lower() in ("none", "previous", "next"):
        updates["weekend_shift"] = str(body["weekend_shift"]).lower()
        schedule_changed = True
    if "cycle_day" in body:
        try:
            updates["cycle_day"] = max(1, min(28, int(body["cycle_day"])))
            schedule_changed = True
        except (TypeError, ValueError):
            pass
    if "notification_hour" in body:
        try:
            updates["notification_hour"] = max(0, min(23, int(body["notification_hour"])))
        except (TypeError, ValueError):
            pass

    if updates:
        update_user_settings(user_id, updates)

    if not schedule_changed:
        return False, None

    settings = get_or_create_user_settings(user_id)
    s_d, e_d, m_k = get_active_cycle(
        shift_direction=settings.get("weekend_shift", WEEKEND_SHIFT),
        cycle_day=int(settings.get("cycle_day", CYCLE_DAY)),
        weekend_rule=settings.get("weekend_rule", WEEKEND_RULE),
    )
    active_c = get_or_create_cycle(user_id, m_k, s_d.isoformat(), e_d.isoformat())
    update_cycle_dates(active_c["id"], s_d.isoformat(), e_d.isoformat())
    return True, get_cycle_by_id(active_c["id"])


def build_bootstrap_payload(user_id: int, requested_cycle_id: Optional[int] = None) -> Dict[str, Any]:
    """Assemble full app state for a user (reusing cached summaries & single DB session)."""
    touch_user_activity(user_id)
    settings = get_or_create_user_settings(user_id)
    settings, active_cycle = _resolve_active_cycle(user_id, settings=settings)

    cycles = get_all_cycles(user_id)
    selected_cycle = None
    if requested_cycle_id:
        candidate = get_cycle_by_id(requested_cycle_id)
        if candidate and int(candidate["user_id"]) == int(user_id):
            selected_cycle = candidate

    if not selected_cycle:
        selected_cycle = active_cycle

    summary = get_cycle_summary(selected_cycle["id"])
    cycle_summaries: Dict[int, Dict[str, Any]] = {int(selected_cycle["id"]): summary}

    sel_start = date.fromisoformat(selected_cycle["cycle_start"])
    sel_end = date.fromisoformat(selected_cycle["cycle_end"])
    days_passed, days_remaining, total_days, pct_time = get_cycle_progress(sel_start, sel_end)
    transactions = get_cycle_transactions(selected_cycle["id"], limit=200)
    transfers = get_cycle_transfers(selected_cycle["id"], limit=100)

    formatted_cycles = []
    for c in cycles:
        formatted_cycles.append({
            **c,
            "month_name": get_month_name(c["month_key"]),
            "is_active": c["id"] == active_cycle["id"],
        })

    savings_data = get_savings_overview(
        user_id,
        active_cycle_id=active_cycle["id"],
        cycles=cycles,
        cycle_summaries=cycle_summaries,
        settings=settings,
    )
    for item in savings_data["monthly_breakdown"]:
        item["month_name"] = get_month_name(item["month_key"])
    for item in savings_data["collectible_cycles"]:
        item["month_name"] = get_month_name(item["month_key"])
    for entry in savings_data["entries"]:
        entry["month_name"] = get_month_name(entry["month_key"]) if entry.get("month_key") else "General Vault"

    ious_data = get_ious(user_id)
    trends_data = get_multi_month_trends(
        user_id,
        limit=6,
        cycles=cycles,
        cycle_summaries=cycle_summaries,
    )
    for t in trends_data:
        t["month_name"] = get_month_name(t["month_key"])
    for inst in summary["installments_list"]:
        inst["end_month_name"] = get_month_name(inst["end_month_key"])

    return {
        "user_id": user_id,
        "username": get_web_username(user_id) or f"User {user_id}",
        "is_standalone": user_id < 0,
        "needs_cycle_setup": (selected_cycle["id"] == active_cycle["id"] and float(summary["salary"]) == 0.0),
        "settings": {
            "currency": settings["currency"],
            "language": settings.get("language") or DEFAULT_LANGUAGE,
            "cycle_day": int(settings["cycle_day"]),
            "weekend_rule": settings.get("weekend_rule", WEEKEND_RULE),
            "weekend_shift": settings["weekend_shift"],
            "notification_hour": int(settings["notification_hour"]),
            "savings_goal": float(settings.get("savings_goal") or 0.0),
            "has_pin": bool(settings.get("web_pin_hash")),
            "ui_prefs": _parse_ui_prefs(settings.get("ui_prefs", "")),
        },
        "active_cycle_id": active_cycle["id"],
        "selected_cycle": {
            **selected_cycle,
            "month_name": get_month_name(selected_cycle["month_key"]),
            "is_active": selected_cycle["id"] == active_cycle["id"],
        },
        "progress": {
            "days_passed": days_passed,
            "days_remaining": days_remaining,
            "total_days": total_days,
            "pct_time": round(pct_time, 1),
        },
        "cycles": formatted_cycles,
        "summary": {
            "salary": summary["salary"],
            "total_fixed": summary["total_fixed"],
            "remaining_after_fixed": summary["remaining_after_fixed"],
            "total_variable": summary["total_variable"],
            "total_credits": summary["total_credits"],
            "total_outflow": summary["total_outflow"],
            "fixed_saving": summary["fixed_saving"],
            "extra_saved": summary["extra_saved"],
            "total_saved": summary["total_saved"],
            "remaining_balance": summary["remaining_balance"],
            "card_balance": summary["card_balance"],
            "cash_balance": summary["cash_balance"],
            "card_expenses": summary["card_expenses"],
            "cash_expenses": summary["cash_expenses"],
            "card_credits": summary["card_credits"],
            "cash_credits": summary["cash_credits"],
            "transfers_card_to_cash": summary["transfers_card_to_cash"],
            "transfers_cash_to_card": summary["transfers_cash_to_card"],
            "total_installments": summary["total_installments"],
            "iou_net": summary["iou_net"],
            "iou_inflow": summary["iou_inflow"],
            "iou_outflow": summary["iou_outflow"],
            "budgets": summary["budgets"],
            "budget_alerts": summary["budget_alerts"],
            "fixed_expenses": summary["fixed_expenses"],
            "category_breakdown": summary["category_breakdown"],
            "highest_category": summary["highest_category"],
        },
        "installments": summary["installments_list"],
        "ious": ious_data,
        "trends": trends_data,
        "savings": savings_data,
        "transactions": transactions,
        "transfers": transfers,
    }


class SalaryAppHTTPHandler(BaseHTTPRequestHandler):
    """Lightweight HTTP & API handler serving the PWA, Telegram Mini App, and healthcheck."""

    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        logger.debug("HTTP %s - %s", self.address_string(), format % args)

    def _send_bytes(self, status: int, content_type: str, body: bytes, extra_headers: Optional[Dict[str, str]] = None):
        accept_enc = (self.headers.get("Accept-Encoding") or "").lower() if hasattr(self, "headers") else ""
        skip_gzip = content_type.startswith("application/vnd.android") or content_type.startswith("application/octet-stream")
        use_gzip = (not skip_gzip) and ("gzip" in accept_enc) and len(body) > 512 and status not in (HTTPStatus.NOT_MODIFIED, HTTPStatus.NO_CONTENT)
        out_body = gzip.compress(body, compresslevel=6) if use_gzip else body

        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(out_body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if out_body:
            self.wfile.write(out_body)

    def _send_json(self, status: int, data: Dict[str, Any]):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", body)

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 5_000_000:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _serve_static(self, filename: str, content_type: str):
        file_path = STATIC_DIR / filename
        if not file_path.exists():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "File not found"})
            return
        raw_bytes = file_path.read_bytes()
        etag = f'"{hashlib.sha1(raw_bytes).hexdigest()[:16]}"'
        if_none = (self.headers.get("If-None-Match") or "").strip() if hasattr(self, "headers") else ""
        if if_none == etag:
            self.send_response(HTTPStatus.NOT_MODIFIED)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache, must-revalidate")
            self.end_headers()
            return
        self._send_bytes(
            HTTPStatus.OK,
            content_type,
            raw_bytes,
            extra_headers={
                "ETag": etag,
                "Cache-Control": "no-cache, must-revalidate",
            },
        )

    def _authenticate(self, query_params: Optional[Dict[str, list]] = None) -> Optional[int]:
        auth_header = self.headers.get("Authorization", "")
        token = ""
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
        elif query_params and "token" in query_params:
            token = query_params["token"][0]
        return verify_session_token(token)

    def _authenticate_admin(self) -> bool:
        auth_header = self.headers.get("Authorization", "")
        token = auth_header[7:].strip() if auth_header.startswith("Bearer ") else ""
        return verify_admin_token(token)

    def do_OPTIONS(self):
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _parse_request_path(self) -> Tuple[str, Dict[str, list]]:
        """Extract original path & query params across both local HTTP and Vercel rewrites."""
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query, keep_blank_values=True)
        if "__path" in qs:
            raw_p = qs.pop("__path")[0]
            path = "/" + raw_p.lstrip("/")
        elif parsed.path == "/api/index":
            path = "/"
        else:
            path = parsed.path
        return path, qs

    def do_GET(self):
        path, qs = self._parse_request_path()

        if path == "/health":
            _ensure_db_ready()
            self._send_json(HTTPStatus.OK, {
                "status": "ok",
                "database": "postgresql" if is_postgres() else "sqlite",
            })
            return

        if path == "/" or path == "/index.html":
            self._serve_static("index.html", "text/html; charset=utf-8")
            return
        if path == "/admin" or path == "/admin.html":
            self._serve_static("admin.html", "text/html; charset=utf-8")
            return
        if path == "/manifest.json":
            self._serve_static("manifest.json", "application/manifest+json; charset=utf-8")
            return
        if path == "/sw.js":
            self._serve_static("sw.js", "application/javascript; charset=utf-8")
            return
        if path == "/icon.svg":
            self._serve_static("icon.svg", "image/svg+xml; charset=utf-8")
            return
        if path in ("/download/SalaryTracker.apk", "/download/apk"):
            apk_url = "https://github.com/haamzzaahmed-alt/Salary-Tracker-App/releases/latest/download/SalaryTracker.apk"
            try:
                import urllib.request
                req = urllib.request.Request(apk_url, headers={"User-Agent": "SalaryTracker-Server/1.0"})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    apk_bytes = resp.read(4_500_001)
                if 10_000 < len(apk_bytes) <= 4_400_000:
                    self._send_bytes(
                        HTTPStatus.OK,
                        "application/vnd.android.package-archive",
                        apk_bytes,
                        extra_headers={
                            "Content-Disposition": 'attachment; filename="SalaryTracker.apk"',
                            "X-Content-Type-Options": "nosniff",
                        },
                    )
                    return
            except Exception as e:
                logger.warning("APK proxy fallback to redirect: %s", e)
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", apk_url)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        _ensure_db_ready()
        with db_session():
            if path == "/api/admin/overview":
                if not self._authenticate_admin():
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Admin unauthorized"})
                    return
                self._send_json(HTTPStatus.OK, get_admin_overview(online_window_minutes=5))
                return

            if path == "/api/bootstrap":
                uid = self._authenticate(qs)
                if uid is None:
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                    return
                req_cycle = None
                if "cycle_id" in qs and qs["cycle_id"][0].isdigit():
                    req_cycle = int(qs["cycle_id"][0])
                self._send_json(HTTPStatus.OK, build_bootstrap_payload(uid, req_cycle))
                return

            if path == "/api/export":
                uid = self._authenticate(qs)
                if uid is None:
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                    return
                cid_str = qs.get("cycle_id", [""])[0]
                if not cid_str.isdigit():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing cycle_id"})
                    return
                cycle = get_cycle_by_id(int(cid_str))
                if not cycle or int(cycle["user_id"]) != int(uid):
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Cycle not found"})
                    return
                csv_text = export_cycle_transactions_csv(cycle["id"])
                self._send_bytes(
                    HTTPStatus.OK,
                    "text/csv; charset=utf-8",
                    csv_text.encode("utf-8-sig"),
                    extra_headers={"Content-Disposition": f'attachment; filename="salary_statement_{cycle["month_key"]}.csv"'},
                )
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self):
        path, _ = self._parse_request_path()
        try:
            body = self._read_json()
        except Exception:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON"})
            return
        _ensure_db_ready()
        with db_session():
            self._handle_post(path, body)

    def _handle_post(self, path: str, body: Dict[str, Any]):

        if path == "/api/admin/login":
            if not ADMIN_PASSWORD:
                self._send_json(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    {"error": "ADMIN_PASSWORD is not configured on the server. Set ADMIN_PASSWORD in .env or hosting environment variables."},
                )
                return
            pw = str(body.get("password", "")).strip()
            if not pw or not hmac.compare_digest(pw, ADMIN_PASSWORD):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Invalid admin password"})
                return
            self._send_json(HTTPStatus.OK, {"token": create_admin_token()})
            return

        if path == "/api/admin/feedback":
            if not self._authenticate_admin():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Admin unauthorized"})
                return
            fid = body.get("feedback_id")
            status_val = str(body.get("status", "")).strip().lower()
            if not fid or status_val not in ("open", "reviewed", "done"):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid feedback_id or status"})
                return
            if not update_feedback_status(int(fid), status_val):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Feedback not found"})
                return
            self._send_json(HTTPStatus.OK, get_admin_overview(online_window_minutes=5))
            return

        if path == "/api/auth/telegram":
            uid = verify_telegram_init_data(str(body.get("initData", "")))
            if uid is None:
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Invalid Telegram Mini App session"})
                return
            token = create_session_token(uid)
            self._send_json(HTTPStatus.OK, {"token": token, "user_id": uid})
            return

        if path == "/api/auth/magic":
            uid = verify_session_token(str(body.get("token", "")))
            if uid is None:
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Login link expired or invalid. Run /app in Telegram for a fresh link."})
                return
            fresh_token = create_session_token(uid)
            self._send_json(HTTPStatus.OK, {"token": fresh_token, "user_id": uid})
            return

        if path == "/api/auth/register":
            username = str(body.get("username", "")).strip()
            password = str(body.get("password", "")).strip()
            if not re.match(r"^[A-Za-z0-9_.-]{3,32}$", username):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Username must be 3-32 characters (letters, numbers, ., _, -)."})
                return
            uid, err = register_web_user(username, password)
            if err or uid is None:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": err or "Registration failed"})
                return
            self._send_json(HTTPStatus.OK, {
                "token": create_session_token(uid),
                "user_id": uid,
                "username": username.lower(),
            })
            return

        if path == "/api/auth/login":
            username = str(body.get("username", body.get("identifier", ""))).strip()
            password = str(body.get("password", body.get("pin", ""))).strip()
            if not username or not password:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Enter your username and password."})
                return

            # Support optional numeric Telegram ID + PIN if someone links from bot
            if username.isdigit():
                uid = int(username)
                if ALLOWED_USER_ID is not None and uid != ALLOWED_USER_ID:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Access restricted."})
                    return
                if not verify_user_web_pin(uid, password):
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Invalid credentials."})
                    return
                self._send_json(HTTPStatus.OK, {"token": create_session_token(uid), "user_id": uid})
                return

            uid, err = authenticate_web_user(username, password)
            if err or uid is None:
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": err or "Invalid username or password."})
                return
            self._send_json(HTTPStatus.OK, {
                "token": create_session_token(uid),
                "user_id": uid,
                "username": username.lower(),
            })
            return

        # All routes below require valid auth token
        uid = self._authenticate()
        if uid is None:
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
            return

        if path == "/api/ping":
            touch_user_activity(uid)
            self._send_json(HTTPStatus.OK, {"ok": True})
            return

        if path == "/api/ai-ask":
            touch_user_activity(uid)
            question = str(body.get("question", "")).strip()
            tab_ctx = str(body.get("tab_context", "home")).strip().lower()
            lang = str(body.get("language", "")).strip().lower()
            force_fb = bool(body.get("force_feedback", False))
            cid_raw = body.get("cycle_id")
            cid = int(cid_raw) if cid_raw and str(cid_raw).isdigit() else None
            uname = get_web_username(uid) or f"Telegram #{uid}"
            result = ask_app_ai(
                user_id=uid,
                username=uname,
                question=question,
                tab_context=tab_ctx,
                language=lang,
                force_feedback=force_fb,
                cycle_id=cid,
            )
            self._send_json(HTTPStatus.OK, result)
            return

        if path == "/api/auth/password":
            cur_pw = str(body.get("current_password", ""))
            new_pw = str(body.get("new_password", ""))
            ok, err = change_web_password(uid, cur_pw, new_pw)
            if not ok:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": err or "Could not update password."})
                return
            self._send_json(HTTPStatus.OK, {"status": "ok"})
            return

        if path == "/api/transactions":
            trans_type = str(body.get("type", "expense")).lower()
            if trans_type not in ("expense", "credit"):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid type"})
                return
            try:
                amount = float(body.get("amount", 0))
                if amount <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Amount must be positive"})
                return

            note = str(body.get("note", "")).strip() or ("Expense" if trans_type == "expense" else "Credit")
            category = str(body.get("category", "")).strip()
            if trans_type == "credit":
                category = "Income / Credit"
            elif not category or category.lower() == "auto":
                category = detect_category(note)

            cycle_id = body.get("cycle_id")
            cycle = get_cycle_by_id(int(cycle_id)) if cycle_id else None
            if not cycle or int(cycle["user_id"]) != int(uid):
                _, cycle = _resolve_active_cycle(uid)

            payment_method = str(body.get("payment_method", "card")).strip().lower()
            if payment_method not in ("card", "cash"):
                payment_method = "card"

            tx_id = add_transaction(cycle["id"], uid, trans_type, amount, category, note, payment_method=payment_method)
            payload = build_bootstrap_payload(uid, cycle["id"])
            payload["created_transaction_id"] = tx_id
            self._send_json(HTTPStatus.OK, payload)
            return

        if path == "/api/transfers":
            from_m = str(body.get("from_method", "card")).strip().lower()
            to_m = str(body.get("to_method", "cash")).strip().lower()
            if from_m not in ("card", "cash") or to_m not in ("card", "cash") or from_m == to_m:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Transfer must be between card and cash"})
                return
            try:
                amount = float(body.get("amount", 0))
                if amount <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Amount must be positive"})
                return
            note = str(body.get("note", "")).strip()
            cycle_id = body.get("cycle_id")
            cycle = get_cycle_by_id(int(cycle_id)) if cycle_id else None
            if not cycle or int(cycle["user_id"]) != int(uid):
                _, cycle = _resolve_active_cycle(uid)
            tr_id = add_wallet_transfer(cycle["id"], uid, from_m, to_m, amount, note)
            payload = build_bootstrap_payload(uid, cycle["id"])
            payload["created_transfer_id"] = tr_id
            self._send_json(HTTPStatus.OK, payload)
            return

        if path == "/api/cycle/setup":
            cycle_id = body.get("cycle_id")
            if not cycle_id:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing cycle_id"})
                return
            cycle = get_cycle_by_id(int(cycle_id))
            if not cycle or int(cycle["user_id"]) != int(uid):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Cycle not found"})
                return

            schedule_changed, updated_active = _apply_cycle_preferences(uid, body)
            if schedule_changed and updated_active and float(cycle.get("salary") or 0.0) == 0.0:
                cycle = updated_active

            if body.get("copy_previous"):
                prev = get_previous_cycle(uid, cycle["id"])
                if prev:
                    clear_fixed_expenses(cycle["id"])
                    copy_fixed_expenses(prev["id"], cycle["id"])
                    update_cycle_fixed_saving(cycle["id"], float(prev.get("fixed_saving") or 0.0))
                self._send_json(HTTPStatus.OK, build_bootstrap_payload(uid, cycle["id"]))
                return

            try:
                salary = float(body.get("salary", cycle["salary"]))
                if salary < 0:
                    raise ValueError
            except (TypeError, ValueError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid salary"})
                return

            update_cycle_salary(cycle["id"], salary)

            if "fixed_saving" in body:
                try:
                    fixed_saving = float(body.get("fixed_saving") or 0.0)
                    if fixed_saving < 0:
                        raise ValueError
                except (TypeError, ValueError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid fixed saving"})
                    return
                update_cycle_fixed_saving(cycle["id"], fixed_saving)
            effective_fixed_saving = float(body.get("fixed_saving", cycle.get("fixed_saving") or 0.0))
            if "fixed_expenses" in body and isinstance(body["fixed_expenses"], list):
                clear_fixed_expenses(cycle["id"])
                for item in body["fixed_expenses"]:
                    title = str(item.get("title", "")).strip()
                    try:
                        amt = float(item.get("amount", 0))
                    except (TypeError, ValueError):
                        amt = 0.0
                    if title and amt > 0:
                        if effective_fixed_saving > 0 and is_fixed_saving_item({"title": title}):
                            continue
                        add_fixed_expense(cycle["id"], title, amt)

            self._send_json(HTTPStatus.OK, build_bootstrap_payload(uid, cycle["id"]))
            return

        if path == "/api/settings":
            _apply_cycle_preferences(uid, body)
            self._send_json(HTTPStatus.OK, build_bootstrap_payload(uid))
            return

        if path == "/api/ai-summary":
            settings = get_or_create_user_settings(uid)
            cycle_id = body.get("cycle_id")
            cycle = get_cycle_by_id(int(cycle_id)) if cycle_id else None
            if not cycle or int(cycle["user_id"]) != int(uid):
                settings, cycle = _resolve_active_cycle(uid)
            result = generate_ai_summary(uid, cycle["id"], settings["currency"])
            self._send_json(HTTPStatus.OK, result)
            return

        if path == "/api/savings":
            action = str(body.get("action", "entry")).lower()
            req_cycle = body.get("selected_cycle_id") or body.get("cycle_id")
            req_cycle_id = int(req_cycle) if req_cycle and str(req_cycle).isdigit() else None

            if action == "goal":
                try:
                    goal = max(0.0, float(body.get("goal", 0)))
                except (TypeError, ValueError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid goal amount"})
                    return
                update_user_setting(uid, "savings_goal", goal)
                self._send_json(HTTPStatus.OK, build_bootstrap_payload(uid, req_cycle_id))
                return

            if action == "collect_cycle":
                cid = body.get("cycle_id")
                if not cid:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing cycle_id"})
                    return
                amt_raw = body.get("amount")
                amt_val = None
                if amt_raw is not None and str(amt_raw).strip() != "":
                    try:
                        amt_val = float(amt_raw)
                        if amt_val <= 0:
                            raise ValueError
                    except (TypeError, ValueError):
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Amount must be positive"})
                        return
                cycle = get_cycle_by_id(int(cid))
                if not cycle or int(cycle["user_id"]) != int(uid):
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Cycle not found"})
                    return
                cyc_summary = get_cycle_summary(cycle["id"])
                avail = float(cyc_summary.get("remaining_balance", 0.0))
                if avail <= 0:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "No positive remaining balance to save from this month."})
                    return
                if amt_val is not None and amt_val > avail + 0.005:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Amount exceeds this month's remaining balance."})
                    return
                res = collect_cycle_savings(uid, cycle["id"], amount=amt_val, note=body.get("note"))
                if not res:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Nothing available to save from this cycle."})
                    return
                payload = build_bootstrap_payload(uid, req_cycle_id or cycle["id"])
                payload["savings_action_result"] = res
                self._send_json(HTTPStatus.OK, payload)
                return

            if action == "collect_all":
                include_current = bool(body.get("include_current", False))
                _, active_c = _resolve_active_cycle(uid)
                exclude_id = None if include_current else active_c["id"]
                res = collect_all_months_savings(uid, exclude_cycle_id=exclude_id)
                if res["collected_count"] == 0:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "No unsaved monthly surplus available to collect."})
                    return
                payload = build_bootstrap_payload(uid, req_cycle_id)
                payload["savings_action_result"] = res
                self._send_json(HTTPStatus.OK, payload)
                return

            # Custom deposit / withdraw
            entry_type = str(body.get("type", "deposit")).lower()
            if entry_type not in ("deposit", "withdraw"):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid savings type"})
                return
            try:
                amount = float(body.get("amount", 0))
                if amount <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Amount must be positive"})
                return

            note = str(body.get("note", "")).strip() or ("Savings deposit" if entry_type == "deposit" else "Savings withdrawal")
            deduct = bool(body.get("deduct_from_cycle", False))
            target_cid = None
            if deduct and body.get("cycle_id"):
                cand = get_cycle_by_id(int(body["cycle_id"]))
                if cand and int(cand["user_id"]) == int(uid):
                    target_cid = cand["id"]
                    if entry_type == "deposit":
                        avail = float(get_cycle_summary(target_cid).get("remaining_balance", 0.0))
                        if amount > avail + 0.005:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Amount exceeds selected month's remaining balance."})
                            return

            if entry_type == "withdraw":
                ov = get_savings_overview(uid)
                if amount > float(ov["cumulative_balance"]) + 0.005:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Withdrawal exceeds cumulative savings balance."})
                    return

            sid = add_savings_entry(
                user_id=uid,
                entry_type=entry_type,
                amount=amount,
                note=note,
                cycle_id=target_cid,
                deduct_from_cycle=deduct,
            )
            payload = build_bootstrap_payload(uid, req_cycle_id)
            payload["created_savings_id"] = sid
            self._send_json(HTTPStatus.OK, payload)
            return

        if path == "/api/budgets":
            category = str(body.get("category", "")).strip()
            if not category:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing category"})
                return
            try:
                limit_val = float(body.get("limit", 0))
                if limit_val < 0:
                    raise ValueError
            except (TypeError, ValueError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid limit"})
                return
            set_category_budget(uid, category, limit_val)
            req_cycle = body.get("cycle_id")
            req_cid = int(req_cycle) if req_cycle and str(req_cycle).isdigit() else None
            self._send_json(HTTPStatus.OK, build_bootstrap_payload(uid, req_cid))
            return

        if path == "/api/installments":
            title = str(body.get("title", "")).strip()
            if not title:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Installment title required"})
                return
            try:
                monthly_amount = float(body.get("monthly_amount", 0))
                total_months = int(body.get("total_months", 0))
                current_installment = int(body.get("current_installment", 1))
                if monthly_amount <= 0 or total_months <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Amount and months must be positive"})
                return
            method = str(body.get("payment_method", "card")).strip().lower()
            req_cycle = body.get("cycle_id")
            cycle = get_cycle_by_id(int(req_cycle)) if req_cycle and str(req_cycle).isdigit() else None
            if not cycle or int(cycle["user_id"]) != int(uid):
                _, cycle = _resolve_active_cycle(uid)
            inst_id = add_installment(
                uid, title, monthly_amount, total_months, cycle["month_key"],
                current_installment=current_installment, payment_method=method,
            )
            payload = build_bootstrap_payload(uid, cycle["id"])
            payload["created_installment_id"] = inst_id
            self._send_json(HTTPStatus.OK, payload)
            return

        if path == "/api/ious":
            action = str(body.get("action", "create")).strip().lower()
            req_cycle = body.get("cycle_id")
            cycle = get_cycle_by_id(int(req_cycle)) if req_cycle and str(req_cycle).isdigit() else None
            if not cycle or int(cycle["user_id"]) != int(uid):
                _, cycle = _resolve_active_cycle(uid)

            if action == "settle":
                iou_id = body.get("iou_id")
                if not iou_id:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing iou_id"})
                    return
                settled_method = body.get("settled_method")
                ok = settle_iou(int(iou_id), uid, cycle["id"], settled_method=settled_method)
                if not ok:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "IOU not found or already settled"})
                    return
                self._send_json(HTTPStatus.OK, build_bootstrap_payload(uid, cycle["id"]))
                return

            direction = str(body.get("direction", "lent")).strip().lower()
            person = str(body.get("person", "")).strip()
            if direction not in ("lent", "borrowed") or not person:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Enter person name and direction"})
                return
            try:
                amount = float(body.get("amount", 0))
                if amount <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Amount must be positive"})
                return
            method = str(body.get("payment_method", "cash")).strip().lower()
            note = str(body.get("note", "")).strip()
            affect = bool(body.get("affect_balance", True))
            iou_id = add_iou(uid, cycle["id"], direction, person, amount, payment_method=method, note=note, affect_balance=affect)
            payload = build_bootstrap_payload(uid, cycle["id"])
            payload["created_iou_id"] = iou_id
            self._send_json(HTTPStatus.OK, payload)
            return

        if path == "/api/ai-parse-media":
            b64 = str(body.get("data_base64", "")).strip()
            mime = str(body.get("mime_type", "image/jpeg")).strip()
            if not b64:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing media data"})
                return
            if "," in b64 and b64.startswith("data:"):
                b64 = b64.split(",", 1)[1]
            try:
                raw_bytes = base64.b64decode(b64)
            except Exception:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid base64 media"})
                return

            settings = get_or_create_user_settings(uid)
            parsed = parse_receipt_or_voice_with_gemini(raw_bytes, mime, currency=settings["currency"])
            if parsed.get("error"):
                status = HTTPStatus.SERVICE_UNAVAILABLE if parsed.get("missing_key") else HTTPStatus.BAD_REQUEST
                self._send_json(status, parsed)
                return

            auto_save = bool(body.get("auto_save", False))
            if auto_save:
                req_cycle = body.get("cycle_id")
                cycle = get_cycle_by_id(int(req_cycle)) if req_cycle and str(req_cycle).isdigit() else None
                if not cycle or int(cycle["user_id"]) != int(uid):
                    _, cycle = _resolve_active_cycle(uid)
                tx_id = add_transaction(
                    cycle["id"], uid, parsed["type"], parsed["amount"],
                    parsed["category"], parsed["note"], payment_method=parsed["payment_method"],
                )
                payload = build_bootstrap_payload(uid, cycle["id"])
                payload["created_transaction_id"] = tx_id
                payload["parsed"] = parsed
                self._send_json(HTTPStatus.OK, payload)
                return

            self._send_json(HTTPStatus.OK, {"parsed": parsed})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_DELETE(self):
        _ensure_db_ready()
        path, qs = self._parse_request_path()
        with db_session():
            self._handle_delete(path, qs)

    def _handle_delete(self, path: str, qs: Dict[str, list]):
        uid = self._authenticate(qs)
        if uid is None:
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
            return

        m = re.match(r"^/api/transactions/(\d+)$", path)
        if m:
            tx_id = int(m.group(1))
            deleted = delete_transaction(tx_id, uid)
            if not deleted:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Transaction not found"})
                return
            req_cycle = int(qs["cycle_id"][0]) if ("cycle_id" in qs and qs["cycle_id"][0].isdigit()) else None
            self._send_json(HTTPStatus.OK, build_bootstrap_payload(uid, req_cycle))
            return

        ms = re.match(r"^/api/savings/(\d+)$", path)
        if ms:
            sid = int(ms.group(1))
            deleted = delete_savings_entry(sid, uid)
            if not deleted:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Savings entry not found"})
                return
            req_cycle = int(qs["cycle_id"][0]) if ("cycle_id" in qs and qs["cycle_id"][0].isdigit()) else None
            self._send_json(HTTPStatus.OK, build_bootstrap_payload(uid, req_cycle))
            return

        mt = re.match(r"^/api/transfers/(\d+)$", path)
        if mt:
            tr_id = int(mt.group(1))
            deleted = delete_wallet_transfer(tr_id, uid)
            if not deleted:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Transfer not found"})
                return
            req_cycle = int(qs["cycle_id"][0]) if ("cycle_id" in qs and qs["cycle_id"][0].isdigit()) else None
            self._send_json(HTTPStatus.OK, build_bootstrap_payload(uid, req_cycle))
            return

        mi = re.match(r"^/api/installments/(\d+)$", path)
        if mi:
            inst_id = int(mi.group(1))
            if not delete_installment(inst_id, uid):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Installment not found"})
                return
            req_cycle = int(qs["cycle_id"][0]) if ("cycle_id" in qs and qs["cycle_id"][0].isdigit()) else None
            self._send_json(HTTPStatus.OK, build_bootstrap_payload(uid, req_cycle))
            return

        mio = re.match(r"^/api/ious/(\d+)$", path)
        if mio:
            iou_id = int(mio.group(1))
            if not delete_iou(iou_id, uid):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "IOU not found"})
                return
            req_cycle = int(qs["cycle_id"][0]) if ("cycle_id" in qs and qs["cycle_id"][0].isdigit()) else None
            self._send_json(HTTPStatus.OK, build_bootstrap_payload(uid, req_cycle))
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})


def start_web_server_in_background(port: int = PORT) -> Tuple[ThreadingHTTPServer, threading.Thread]:
    """Start the embedded web app server in a background daemon thread."""
    server = ThreadingHTTPServer(("0.0.0.0", port), SalaryAppHTTPHandler)
    thread = threading.Thread(target=server.serve_forever, name="WebAppServer", daemon=True)
    thread.start()
    logger.info(f"🌐 Web App & Mini App server listening on http://0.0.0.0:{port}")
    return server, thread


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    init_db()
    srv, _ = start_web_server_in_background(PORT)
    print(f"🌐 Standalone Salary Tracker Web App running at http://localhost:{PORT}")
    print("Press Ctrl+C to stop.")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        srv.shutdown()

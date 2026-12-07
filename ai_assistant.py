import json
import logging
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple

from config import GEMINI_API_KEY, GEMINI_MODEL, OPENAI_API_KEY, OPENAI_MODEL, get_gemini_models
from database import add_user_feedback, get_cycle_summary, get_or_create_user_settings

logger = logging.getLogger(__name__)

TAB_GUIDE_EN: Dict[str, str] = {
    "home": (
        "🏠 **Home Tab Guide**\n"
        "• **Remaining Balance Card**: Shows what's left to spend this cycle, your **Safe Daily Spend**, and your split between **💳 Card** and **💵 Cash**.\n"
        "• **⚡ Quick Log**: Record expenses, credits (`+`), or ATM transfers (`Card ↔ Cash`). Leave category on Auto-detect or pick one manually.\n"
        "• **📷 Scan**: Upload or snap a receipt photo so AI extracts amount, note, and category.\n"
        "• **💵 Cycle Setup** (top icon): Set your Salary, Fixed Monthly Saving, Fixed Expenses (Rent, Bills), or Copy Previous Month."
    ),
    "dashboard": (
        "📊 **Dashboard Tab Guide**\n"
        "• **Spending Spotlight & AI Summary**: Highlights your #1 expense category and generates a personalized cashflow analysis (`✨ Analyze`).\n"
        "• **💳 Card vs 💵 Cash Wallet**: Compare money remaining and spent across Card and Cash.\n"
        "• **Expense Breakdown & Budget Caps (`🎯 Caps`)**: Switch between **All** and **Daily** spending and cap each category.\n"
        "• **Installments & Lent/Borrowed (IOUs)**: Track monthly payment countdowns and money owed to/from friends."
    ),
    "statement": (
        "📜 **Statement Tab Guide**\n"
        "• View every transaction and ATM transfer in chronological order for the selected cycle.\n"
        "• Use filter chips (**All, Expenses, Credits, Card, Cash, ATM**) to narrow down entries.\n"
        "• Tap **📥 CSV** to export the cycle's ledger for Excel or Google Sheets."
    ),
    "savings": (
        "🏦 **Savings Vault Tab Guide**\n"
        "• **Cumulative Balance**: Automatically collects your **Fixed Monthly Saving** from every cycle.\n"
        "• **Add Remaining Balance**: Optionally sweep unspent surplus from past months or the active cycle.\n"
        "• **🎯 Set Goal & Manual Deposit/Withdraw**: Track progress toward a target amount and log manual deposits or withdrawals."
    ),
    "settings": (
        "⚙️ **Settings & Customization Guide**\n"
        "• Customize your **Language (English / العربية)**, **Currency**, **Salary Cycle Start Day (1–28)**, and **Weekend Adjustment Rule**.\n"
        "• Open **🎨 Customize Tabs & Features** anytime to choose which tabs and cards appear in your workspace, or **❓ Replay Tour**."
    ),
}

TAB_GUIDE_AR: Dict[str, str] = {
    "home": (
        "🏠 **دليل تبويب الرئيسية**\n"
        "• **بطاقة الرصيد المتبقي**: تعرض المبلغ المتاح للصرف، و**الحد اليومي الآمن**، وتقسيم رصيدك بين **💳 الكارت/البنك** و**💵 الكاش**.\n"
        "• **⚡ تسجيل سريع**: أضف مصروفاً، أو دخلاً إضافياً (`+`)، أو سحب ATM (تحويل بين الكارت والكاش).\n"
        "• **📷 مسح الفاتورة**: التقط صورة فاتورة ليقرأها الذكاء الاصطناعي تلقائياً.\n"
        "• **💵 إعداد الدورة** (الأيقونة بالأعلى): حدد راتبك، الادخار الثابت، والمصاريف الثابتة أو انسخ الشهر السابق."
    ),
    "dashboard": (
        "📊 **دليل تبويب لوحة التحليل**\n"
        "• **ملخص الذكاء الاصطناعي**: يحلل سرعة صرفك وأعلى فئة إنفاق ويعطيك نصائح عملية (`✨ تحليل`).\n"
        "• **💳 الكارت مقابل 💵 الكاش**: يوضح المتبقي والمصروف من كل محفظة.\n"
        "• **توزيع المصاريف والحدود (`🎯 حدود الفئات`)**: قارن بين المصاريف اليومية والكلية وحدد سقفاً شهرياً لكل فئة.\n"
        "• **الأقساط والديون (سلف/استلاف)**: تابع الأقساط الشهرية والمبالغ التي أقرضتها أو استلفتها."
    ),
    "statement": (
        "📜 **دليل تبويب كشف الحساب**\n"
        "• يعرض جميع المعاملات وتحويلات ATM بالترتيب الزمني للشهر المحدد.\n"
        "• استخدم أزرار الفلترة (**الكل، مصاريف، دخل، كارت، كاش، ATM**).\n"
        "• اضغط **📥 CSV** لتصدير كشف الحساب لملف Excel."
    ),
    "savings": (
        "🏦 **دليل خزنة الادخار التراكمي**\n"
        "• **الرصيد التراكمي**: يجمع تلقائياً **الادخار الشهري الثابت** من كل دورة راتب.\n"
        "• **إضافة الفائض المتبقي**: يمكنك تحويل الفائض من الشهور السابقة أو الشهر الحالي إلى خزنة الادخار.\n"
        "• **🎯 هدف الادخار**: حدد هدفاً وتابع نسبة الإنجاز، مع إمكانية الإيداع أو السحب اليدوي."
    ),
    "settings": (
        "⚙️ **دليل الإعدادات والتخصيص**\n"
        "• يمكنك تغيير **اللغة (العربية / English)**، **العملة**، **يوم بداية الراتب (1–28)**، و**قاعدة عطلة نهاية الأسبوع**.\n"
        "• افتح **🎨 تخصيص التبويبات والأدوات** في أي وقت لاختيار ما يظهر في حسابك، أو إعادة جولة الشرح."
    ),
}

FEATURE_KEYWORDS = (
    "add ", "change ", "edit ", "modify ", "feature", "suggest", "suggestion",
    "wish", "should have", "would be nice", "could you", "can you add", "please add",
    "support ", "missing", "feedback", "improve", "improvement", "option", "customize",
    "اضافة", "إضافة", "تعديل", "تغيير", "اقتراح", "اقترح", "ميزة", "ياريت", "عايز",
    "محتاج", "ملاحظة", "تطوير", "تحسين", "ناقص",
)
BUG_KEYWORDS = (
    "bug", "issue", "problem", "error", "broken", "doesn't work", "not working",
    "crash", "wrong", "stuck", "fail", "glitch", "fix",
    "مشكلة", "عطل", "خطأ", "لا يعمل", "مش شغال", "باظ", "غلط", "توقف", "إصلاح", "تصليح",
)


def detect_feedback_intent(question: str) -> Tuple[bool, str]:
    """Return (is_feedback, category) based on EN/AR keywords."""
    q = (question or "").strip().lower()
    if any(k in q for k in BUG_KEYWORDS):
        return True, "bug"
    if any(k in q for k in FEATURE_KEYWORDS):
        return True, "feature"
    return False, "question"


def _local_answer(question: str, tab_context: str, language: str) -> str:
    q = (question or "").strip().lower()
    is_ar = (language or "en").lower() == "ar"
    guide_map = TAB_GUIDE_AR if is_ar else TAB_GUIDE_EN

    if any(p in q for p in ("explain this tab", "about this tab", "what is this tab", "اشرح", "شرح التبويب", "هذا التبويب")):
        return guide_map.get(tab_context, guide_map["home"])

    # Topic-specific quick matches
    if any(w in q for w in ("card", "cash", "atm", "كاش", "كارت", "محفظة", "تحويل")):
        if is_ar:
            return (
                "💳 **نظام الكارت مقابل الكاش:**\n"
                "عند تسجيل أي مصروف أو دخل، اختر **💳 الكارت** أو **💵 الكاش**.\n"
                "وإذا سحبت أموالاً من ماكينة الصراف (ATM)، استخدم تبويب **🔄 ATM** لنقل المبلغ من الكارت إلى الكاش بدون حسابه كمصروف."
            )
        return (
            "💳 **Card vs. Cash Wallets:**\n"
            "Choose **💳 Card** or **💵 Cash** whenever logging an expense or credit.\n"
            "When you withdraw cash from an ATM, use the **🔄 ATM** option to move funds between Card and Cash without counting the transfer as spending."
        )

    if any(w in q for w in ("cycle", "day", "weekend", "salary", "دورة", "راتب", "بداية", "عطلة")):
        if is_ar:
            return (
                "📆 **تخصيص دورة الراتب:**\n"
                "من **💵 إعداد الدورة** أو **⚙️ الإعدادات** يمكنك اختيار أي يوم لبداية راتبك (**1 إلى 28**)، واختيار عطلة نهاية الأسبوع (**السبت/الأحد** أو **الجمعة/السبت**)، وهل يتحرك الموعد أم يبقى في نفس اليوم."
            )
        return (
            "📆 **Custom Salary Cycle:**\n"
            "In **💵 Cycle Setup** or **⚙️ Settings**, pick any start day (**1–28**), your weekend calendar (**Sat/Sun**, **Fri/Sat**, or **Exact Date**), and whether weekend paydays shift to the previous/next business day."
        )

    if any(w in q for w in ("iou", "lent", "borrow", "سلف", "استلاف", "ديون", "قرض")):
        if is_ar:
            return (
                "🤝 **تتبع السلف والديون (IOUs):**\n"
                "من لوحة التحليل يمكنك تسجيل أي مبلغ **أقرضته** أو **استلفته** (كاش أو كارت). يتعدل رصيدك فوراً، وعند السداد اضغط **✅ تسوية**."
            )
        return (
            "🤝 **Lent & Borrowed (IOUs):**\n"
            "Log money you **lent** or **borrowed** in Dashboard (Card or Cash). Your balance updates immediately, and tapping **✅ Settle** records repayment in the right wallet."
        )

    if any(w in q for w in ("account", "switch", "language", "custom", "حساب", "تبديل", "لغة", "تخصيص")):
        if is_ar:
            return (
                "👥 **تبديل الحسابات وتخصيص الواجهة:**\n"
                "• اضغط على زر **👥 الحساب** في الأعلى للتبديل السريع بين حساباتك المحفوظة أو إضافة حساب جديد.\n"
                "• من **⚙️ الإعدادات → 🎨 تخصيص التبويبات** يمكنك إظهار أو إخفاء أي تبويب أو أداة حسب احتياجك وتغيير اللغة في أي وقت."
            )
        return (
            "👥 **Account Switching & Custom UI:**\n"
            "• Tap the **👥 Account** button in the header to switch between saved accounts on this device or sign into another.\n"
            "• Open **⚙️ Settings → 🎨 Customize Tabs & Features** anytime to toggle which tabs and cards are shown, or switch between **English** and **العربية**."
        )

    return guide_map.get(tab_context, guide_map["home"])


def _call_llm_assistant(
    question: str,
    tab_context: str,
    language: str,
    context_note: str,
) -> Optional[Dict[str, Any]]:
    lang_label = "Arabic" if (language or "en").lower() == "ar" else "English"
    system_prompt = (
        f"You are the friendly in-app AI guide for Salary Tracker (Web App + PWA).\n"
        f"User is currently viewing tab: '{tab_context}'. Preferred reply language: {lang_label}.\n"
        f"App features:\n"
        f"- Home: remaining balance, safe daily spend, Card vs Cash wallets, Quick Log (expense/credit/ATM), Receipt scan, Cycle Setup.\n"
        f"- Dashboard: spending spotlight, AI financial summary, Card vs Cash wallet totals, Donut chart (All/Daily), Category Caps, 6-Month Trend, Installments countdown, Lent/Borrowed IOUs, Fixed Expenses.\n"
        f"- Statement: transaction & ATM ledger with filters & CSV export.\n"
        f"- Savings: cumulative vault, auto fixed monthly savings, optional remaining-balance sweep, manual deposit/withdraw, goal tracking.\n"
        f"- Customization & Settings: Language (English/Arabic), Cycle start day (1-28), Weekend rules, Custom tab/widget visibility, Guided tour, Account Switcher.\n"
        f"{context_note}\n\n"
        f"User message: {question}\n\n"
        f"Reply with ONLY valid JSON (no markdown fences) with keys:\n"
        f'  "answer": string (clear concise helpful answer in {lang_label}, under 120 words),\n'
        f'  "is_feedback": boolean (true if the user asks to add, edit, change, remove, improve something, or reports a bug/issue),\n'
        f'  "feedback_category": "feature" | "bug" | "feedback" | "question",\n'
        f'  "feedback_summary": string (short English 1-sentence note summarizing what the user wants added/changed/fixed for the app owner, empty if question only)'
    )

    if GEMINI_API_KEY:
        payload = json.dumps({
            "contents": [{"parts": [{"text": system_prompt}]}],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": 450},
        }).encode("utf-8")
        for model_name in get_gemini_models():
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={GEMINI_API_KEY}"
                req = urllib.request.Request(
                    url,
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                text = body["candidates"][0]["content"]["parts"][0]["text"].strip()
                if text.startswith("```"):
                    text = text.strip("`").lstrip("json").strip()
                parsed = json.loads(text)
                if isinstance(parsed, dict) and parsed.get("answer"):
                    return parsed
            except urllib.error.HTTPError as e:
                logger.warning(f"Gemini assistant ({model_name}) HTTP {e.code}")
                if e.code == 404:
                    continue
                break
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError, Exception) as e:
                logger.warning(f"Gemini assistant fallback: {e}")
                break

    if OPENAI_API_KEY:
        try:
            payload = {
                "model": OPENAI_MODEL,
                "messages": [{"role": "user", "content": system_prompt}],
                "temperature": 0.3,
                "max_tokens": 450,
            }
            req = urllib.request.Request(
                "https://api.openai.com/v1/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {OPENAI_API_KEY}",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            text = body["choices"][0]["message"]["content"].strip()
            if text.startswith("```"):
                text = text.strip("`").lstrip("json").strip()
            parsed = json.loads(text)
            if isinstance(parsed, dict) and parsed.get("answer"):
                return parsed
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, Exception) as e:
            logger.warning(f"OpenAI assistant fallback: {e}")

    return None


def ask_app_ai(
    user_id: int,
    username: str,
    question: str,
    tab_context: str = "home",
    language: str = "en",
    force_feedback: bool = False,
    cycle_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Answer user question about any tab/feature and log feedback notes for the owner."""
    clean_q = (question or "").strip()
    if not clean_q:
        clean_q = "Explain this tab"

    settings = get_or_create_user_settings(user_id)
    lang = (language or settings.get("language") or "en").lower()
    tab = (tab_context or "home").strip().lower()

    context_note = f"User currency={settings.get('currency', 'USD')}, cycle_day={settings.get('cycle_day', 1)}."
    if cycle_id:
        cyc = get_cycle_summary(int(cycle_id))
        if cyc:
            context_note += (
                f" Active cycle salary={cyc['salary']}, fixed={cyc['total_fixed']}, "
                f"spent={cyc['total_variable']}, remaining={cyc['remaining_balance']}."
            )

    llm_res = _call_llm_assistant(clean_q, tab, lang, context_note)
    if llm_res:
        answer = str(llm_res["answer"]).strip()
        is_feedback = bool(llm_res.get("is_feedback")) or bool(force_feedback)
        category = str(llm_res.get("feedback_category") or "feedback").lower()
        ai_note = str(llm_res.get("feedback_summary") or clean_q[:200]).strip()
    else:
        answer = _local_answer(clean_q, tab, lang)
        detected_fb, detected_cat = detect_feedback_intent(clean_q)
        is_feedback = detected_fb or bool(force_feedback)
        category = detected_cat if detected_fb else ("feedback" if force_feedback else "question")
        ai_note = f"[{tab}] User requested ({category}): {clean_q[:220]}"

    if force_feedback and category == "question":
        category = "feedback"

    feedback_id = None
    if is_feedback:
        feedback_id = add_user_feedback(
            user_id=user_id,
            username=username,
            category=category,
            tab_context=tab,
            user_message=clean_q,
            ai_note=ai_note or clean_q[:220],
            ai_reply=answer,
        )
        if lang == "ar":
            answer += "\n\n📝 تم حفظ ملاحظتك/اقتراحك وإرسالها لمالك التطبيق لمراجعتها."
        else:
            answer += "\n\n📝 Saved as feedback for the app owner to review!"

    return {
        "answer": answer,
        "feedback_saved": bool(feedback_id),
        "feedback_id": feedback_id,
        "feedback_category": category,
        "tab_context": tab,
    }

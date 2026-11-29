"""21-day TrueHold Wellness reorder check-in.

A check-in is not proof the client is due for another product. Do not assume a
refill, do not pitch NAD+ or Semax, and do not treat YES as payment or as
permission to prepare an order. Health updates stay off the general client
tracker.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from wellness_agent.envfile import PACKAGE_ROOT
from wellness_agent.stamp import STAMP_FROM_ENV, _smtp_send, _smtp_settings, pacific_now
from wellness_agent.telegram_copy import SHOP_URL, TEAM_EMAIL

PACIFIC = ZoneInfo("America/Los_Angeles")
CHECKIN_DAYS = 21
INVOICES_ENV = "WELLNESS_INVOICES_PATH"
LOG_ENV = "WELLNESS_CHECKIN_LOG_PATH"
PRIVATE_ENV = "WELLNESS_CHECKIN_PRIVATE_PATH"
SMS_WEBHOOK_ENV = "WELLNESS_SMS_WEBHOOK_URL"

EXCLUDED_STATUSES = frozenset({"draft", "void", "cancelled", "canceled"})
ACCEPTED_STATUSES = frozenset({"accepted", "issued", "paid", "fulfilled"})
TEST_CLIENT_MARKERS = (
    "-demo",
    "demo-",
    "test-client",
    "shop-test",
    "thw-alice",
    "thw-katie",
    "thw-sheila",
)
FORBIDDEN_COPY = (
    "it is time to refill",
    "we will prepare",
    "we'll prepare",
    "nad+",
    "semax",
    "feeling tired",
    "feeling foggy",
    "not medical advice",
    "we keep track of anything you wish to report",
)
YES_RE = re.compile(r"^\s*(yes|y|yes please|yes,? refill)\s*[.!?]?\s*$", re.I)
STOP_RE = re.compile(r"^\s*(stop|unsubscribe|opt out|opt-out)\s*[.!?]?\s*$", re.I)
SNOOZE_RE = re.compile(
    r"^\s*(later|not now|no thanks|check back later|please check back later)\s*[.!?]?\s*$",
    re.I,
)


def invoices_path() -> Path:
    override = os.environ.get(INVOICES_ENV)
    if override:
        return Path(override)
    return PACKAGE_ROOT / "data" / "invoices.json"


def checkin_log_path() -> Path:
    override = os.environ.get(LOG_ENV)
    if override:
        return Path(override)
    return PACKAGE_ROOT / "data" / "checkin_log.jsonl"


def private_reply_path() -> Path:
    override = os.environ.get(PRIVATE_ENV)
    if override:
        return Path(override)
    return PACKAGE_ROOT / "data" / "checkin_private.jsonl"


def invoice_by_id(invoice_id: str) -> dict[str, Any] | None:
    wanted = str(invoice_id or "").strip()
    if not wanted:
        return None
    for row in load_invoices():
        if str(row.get("invoice_id") or "").strip() == wanted:
            return row
    return None


def load_invoices() -> list[dict[str, Any]]:
    path = invoices_path()
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    rows = payload.get("invoices") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def load_checkin_log() -> list[dict[str, Any]]:
    path = checkin_log_path()
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict):
            rows.append(entry)
    return rows


def _append_jsonl(path: Path, entry: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def append_checkin_log(entry: dict[str, Any]) -> Path:
    path = checkin_log_path()
    _append_jsonl(path, entry)
    return path


def append_private_reply(entry: dict[str, Any]) -> Path:
    """Staff-only note. Never merge this into clients_roster.json."""
    path = private_reply_path()
    _append_jsonl(path, entry)
    return path


def _as_date(value: Any) -> date | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        if "T" in text:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(PACIFIC).date()
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def first_name_of(invoice: dict[str, Any]) -> str:
    return str(invoice.get("first_name") or "").strip()


def product_of(invoice: dict[str, Any]) -> str:
    return str(invoice.get("product") or "").strip()


def is_test_client(invoice: dict[str, Any]) -> bool:
    if invoice.get("test_client") is True:
        return True
    client_id = str(invoice.get("client_id") or "").strip().lower()
    name = str(invoice.get("name") or "").strip().lower()
    blob = f"{client_id} {name}"
    return any(marker in blob for marker in TEST_CLIENT_MARKERS)


def email_subject(*, product: str) -> str:
    return f"Ready to reorder {product}?"


def format_email(*, first_name: str, product: str) -> str:
    return (
        "TrueHold Wellness\n"
        "\n"
        f"Hi {first_name},\n"
        "\n"
        f"It’s been about three weeks since your last {product} order, so we’re checking in. "
        "Would you like to reorder, or would you prefer we check back later?\n"
        "\n"
        "Reply YES to request a refill. We’ll confirm availability, your total, and pickup or "
        "delivery details before preparing anything.\n"
        "\n"
        "Have a question or an update for us? Just reply—we’re happy to help.\n"
        "\n"
        "Thank you for supporting TrueHold Wellness.\n"
        "\n"
        "James T. Rupe\n"
        "TrueHold Wellness\n"
        f"{SHOP_URL.replace('https://', '')}\n"
        f"{TEAM_EMAIL}\n"
        "(702) 879-8783 · (702) 879-TRUE\n"
        "\n"
        "Prefer not to receive reorder reminders? Reply STOP.\n"
    )


def format_sms(*, first_name: str, product: str) -> str:
    return (
        f"Hi {first_name}, James with TrueHold Wellness. "
        f"It’s been about three weeks since your {product} order. "
        "Would you like to reorder or have us check back later? "
        "Reply YES to request a refill—we’ll confirm availability, price, and pickup/delivery "
        "before preparing it. Reply STOP to opt out."
    )


def assert_copy_is_checkin(text: str) -> None:
    lower = text.lower()
    for phrase in FORBIDDEN_COPY:
        if phrase in lower:
            raise ValueError(f"check-in copy must not include {phrase!r}")


def classify_reply(text: str) -> str | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    if YES_RE.match(raw):
        return "reorder_request"
    if STOP_RE.match(raw):
        return "opt_out"
    if SNOOZE_RE.match(raw):
        return "snooze"
    return "question"


def _channel(invoice: dict[str, Any]) -> str:
    return str(invoice.get("channel") or "").strip().lower()


def skip_reason(
    invoice: dict[str, Any],
    *,
    log: list[dict[str, Any]] | None = None,
    today: date | None = None,
    invoices: list[dict[str, Any]] | None = None,
) -> str | None:
    """Why this invoice must not get a check-in. None means it is eligible."""
    today = today or pacific_now().date()
    log = log if log is not None else load_checkin_log()
    invoices = invoices if invoices is not None else load_invoices()
    status = str(invoice.get("status") or "").strip().lower()
    invoice_id = str(invoice.get("invoice_id") or "").strip()
    client_id = str(invoice.get("client_id") or "").strip()
    if not invoice_id:
        return "missing_invoice_id"
    if status in EXCLUDED_STATUSES:
        return f"excluded_status:{status}"
    if status not in ACCEPTED_STATUSES:
        return f"not_accepted:{status or 'missing'}"
    if is_test_client(invoice):
        return "test_client"
    accepted = _as_date(invoice.get("accepted_at") or invoice.get("invoice_date"))
    if accepted is None:
        return "missing_accepted_date"
    if today < accepted + timedelta(days=CHECKIN_DAYS):
        return "too_soon"
    if not first_name_of(invoice):
        return "missing_first_name"
    if not product_of(invoice):
        return "missing_product"
    channel = _channel(invoice)
    if channel not in {"email", "sms"}:
        return "missing_consent_channel"
    if channel == "email" and not str(invoice.get("email") or "").strip():
        return "missing_email"
    if channel == "sms" and not str(invoice.get("phone") or invoice.get("sms") or "").strip():
        return "missing_phone"
    if invoice.get("active_reorder") is True:
        return "active_reorder_conversation"
    if client_id:
        for other in invoices:
            other_id = str(other.get("invoice_id") or "").strip()
            if other_id == invoice_id:
                continue
            if str(other.get("client_id") or "").strip() != client_id:
                continue
            other_status = str(other.get("status") or "").strip().lower()
            if other_status in EXCLUDED_STATUSES or other_status not in ACCEPTED_STATUSES:
                continue
            other_date = _as_date(other.get("accepted_at") or other.get("invoice_date"))
            if other_date and other_date > accepted:
                return "newer_order"
        for entry in log:
            if str(entry.get("client_id") or "") != client_id:
                continue
            if entry.get("status") in {"reorder_request", "conversation_open"}:
                return "active_reorder_conversation"
            if entry.get("status") == "opt_out":
                return "opted_out"
    for entry in log:
        if str(entry.get("invoice_id") or "") == invoice_id and entry.get("status") in {
            "sent",
            "reorder_request",
            "opt_out",
            "snooze",
        }:
            return "already_reminded"
    return None


def due_invoices(*, today: date | None = None) -> list[dict[str, Any]]:
    log = load_checkin_log()
    today = today or pacific_now().date()
    invoices = load_invoices()
    due: list[dict[str, Any]] = []
    for invoice in invoices:
        if skip_reason(invoice, log=log, today=today, invoices=invoices) is None:
            due.append(invoice)
    return due


def preview_checkin(invoice: dict[str, Any]) -> dict[str, Any]:
    first_name = first_name_of(invoice)
    product = product_of(invoice)
    channel = _channel(invoice)
    if channel == "sms":
        body = format_sms(first_name=first_name, product=product)
        subject = ""
    else:
        body = format_email(first_name=first_name, product=product)
        subject = email_subject(product=product)
    assert_copy_is_checkin(body)
    if subject:
        assert_copy_is_checkin(subject)
    return {
        "kind": "truehold-wellness-checkin",
        "invoice_id": invoice.get("invoice_id"),
        "client_id": invoice.get("client_id"),
        "first_name": first_name,
        "product": product,
        "channel": channel,
        "to": str(invoice.get("email") if channel == "email" else invoice.get("phone") or invoice.get("sms") or ""),
        "subject": subject,
        "body": body,
        "note": "21-day check-in, not proof the client is due for another product.",
    }


def send_checkin(
    invoice: dict[str, Any],
    *,
    dry_run: bool = False,
    opener: Any = None,
    sms_opener: Any = None,
) -> dict[str, Any]:
    reason = skip_reason(invoice)
    preview = preview_checkin(invoice) if first_name_of(invoice) and product_of(invoice) else {
        "kind": "truehold-wellness-checkin",
        "invoice_id": invoice.get("invoice_id"),
        "client_id": invoice.get("client_id"),
        "channel": _channel(invoice),
        "body": "",
        "subject": "",
        "to": "",
    }
    result = {
        "ok": reason is None,
        **preview,
        "status": "skipped" if reason else "dry_run",
        "delivered": False,
        "skip_reason": reason,
    }
    if reason:
        append_checkin_log(
            {
                "at": pacific_now().isoformat(),
                "invoice_id": invoice.get("invoice_id"),
                "client_id": invoice.get("client_id"),
                "channel": _channel(invoice),
                "status": "skipped",
                "reason": reason,
            }
        )
        return result
    if dry_run:
        append_checkin_log(
            {
                "at": pacific_now().isoformat(),
                "invoice_id": invoice.get("invoice_id"),
                "client_id": invoice.get("client_id"),
                "channel": preview["channel"],
                "status": "dry_run",
                "to": preview["to"],
            }
        )
        return result
    channel = preview["channel"]
    if channel == "email":
        settings = _smtp_settings()
        if settings is None:
            result["status"] = "queued_no_smtp"
            result["error"] = "No WELLNESS_SMTP_PASSWORD configured. Check-in was logged; email was not sent."
            append_checkin_log(
                {
                    "at": pacific_now().isoformat(),
                    "invoice_id": invoice.get("invoice_id"),
                    "client_id": invoice.get("client_id"),
                    "channel": "email",
                    "status": "queued_no_smtp",
                    "to": preview["to"],
                }
            )
            return result
        message = EmailMessage()
        sender = os.environ.get(STAMP_FROM_ENV, os.environ.get("WELLNESS_SMTP_USERNAME", TEAM_EMAIL)).strip() or TEAM_EMAIL
        message["From"] = sender
        message["To"] = preview["to"]
        message["Subject"] = preview["subject"]
        message.set_content(preview["body"])
        send = opener or _smtp_send
        send(settings, message)
        result["status"] = "sent"
        result["delivered"] = True
        result["from"] = sender
    elif channel == "sms":
        webhook = os.environ.get(SMS_WEBHOOK_ENV, "").strip()
        send_sms = sms_opener
        if send_sms is None and not webhook:
            result["status"] = "queued_no_sms"
            result["error"] = "No WELLNESS_SMS_WEBHOOK_URL configured. Check-in was logged; text was not sent."
            append_checkin_log(
                {
                    "at": pacific_now().isoformat(),
                    "invoice_id": invoice.get("invoice_id"),
                    "client_id": invoice.get("client_id"),
                    "channel": "sms",
                    "status": "queued_no_sms",
                    "to": preview["to"],
                }
            )
            return result
        if send_sms is not None:
            send_sms(preview["to"], preview["body"])
        result["status"] = "sent"
        result["delivered"] = True
    append_checkin_log(
        {
            "at": pacific_now().isoformat(),
            "invoice_id": invoice.get("invoice_id"),
            "client_id": invoice.get("client_id"),
            "channel": channel,
            "status": result["status"],
            "to": preview["to"],
            "telegram_chat_id": invoice.get("telegram_chat_id") or "",
        }
    )
    return result


def run_due_checkins(*, dry_run: bool = False, opener: Any = None, sms_opener: Any = None) -> dict[str, Any]:
    results = [
        send_checkin(invoice, dry_run=dry_run, opener=opener, sms_opener=sms_opener)
        for invoice in due_invoices()
    ]
    return {
        "ok": True,
        "count": len(results),
        "results": results,
        "note": "21-day check-in is a reminder, not proof someone is due for another product.",
    }


def open_checkin_for_chat(chat_id: str) -> dict[str, Any] | None:
    chat_id = str(chat_id or "").strip()
    if not chat_id:
        return None
    for invoice in load_invoices():
        if str(invoice.get("telegram_chat_id") or "").strip() == chat_id:
            for entry in reversed(load_checkin_log()):
                if str(entry.get("invoice_id") or "") != str(invoice.get("invoice_id") or ""):
                    continue
                if entry.get("status") in {"sent", "queued_no_smtp", "queued_no_sms", "dry_run"}:
                    return invoice
                if entry.get("status") in {"reorder_request", "opt_out", "snooze"}:
                    return None
    for entry in reversed(load_checkin_log()):
        if str(entry.get("telegram_chat_id") or "") == chat_id and entry.get("status") in {
            "sent",
            "queued_no_smtp",
            "queued_no_sms",
            "dry_run",
        }:
            invoice_id = str(entry.get("invoice_id") or "")
            for invoice in load_invoices():
                if str(invoice.get("invoice_id") or "") == invoice_id:
                    return invoice
    return None


def record_reply(invoice: dict[str, Any], text: str, *, chat_id: str = "") -> dict[str, Any]:
    kind = classify_reply(text) or "question"
    entry = {
        "at": pacific_now().isoformat(),
        "invoice_id": invoice.get("invoice_id"),
        "client_id": invoice.get("client_id"),
        "channel": _channel(invoice),
        "status": kind,
        "telegram_chat_id": chat_id,
        "prepared": False,
        "paid": False,
    }
    if kind == "reorder_request":
        entry["note"] = "YES is a refill request. Confirm availability, total, and pickup/delivery before preparing."
        append_checkin_log(entry)
        try:
            from wellness_agent.reflex import fire_reflex

            fire_reflex(
                "order",
                (
                    "Reorder REQUEST from 21-day check-in "
                    f"{invoice.get('invoice_id')} / {invoice.get('client_id')} / {product_of(invoice)}. "
                    "Not payment. Do not prepare until availability, total, and pickup or delivery are confirmed."
                ),
                require_destination=False,
            )
        except Exception:
            pass
        client_text = (
            f"Thanks — we have your refill request for {product_of(invoice)}. "
            "We’ll confirm availability, your total, and pickup or delivery details before preparing anything."
        )
        return {"ok": True, "status": kind, "client_text": client_text, "prepared": False}
    if kind == "opt_out":
        append_checkin_log(entry)
        return {
            "ok": True,
            "status": kind,
            "client_text": "You’re opted out of reorder reminders. If you still want to order, just reply anytime.",
        }
    if kind == "snooze":
        append_checkin_log(entry)
        return {
            "ok": True,
            "status": kind,
            "client_text": "No problem — we’ll check back later. If you want to order sooner, reply YES.",
        }
    append_private_reply(
        {
            **entry,
            "text": text,
            "note": "Do not copy this reply onto the general client tracker.",
        }
    )
    append_checkin_log({**entry, "status": "question", "private": True})
    try:
        from wellness_agent.reflex import fire_reflex

        fire_reflex(
            "peptide",
            (
                f"Check-in reply (keep off the general client tracker) for {invoice.get('invoice_id')}: "
                "client sent an update. Staff should read the private check-in log, not the roster."
            ),
            require_destination=False,
        )
    except Exception:
        pass
    return {
        "ok": True,
        "status": "question",
        "client_text": "Thanks — we received your note and a teammate will follow up.",
        "private": True,
    }


def maybe_handle_inbound_reply(text: str, *, telegram: Any, chat_id: str) -> dict[str, Any] | None:
    invoice = open_checkin_for_chat(chat_id)
    if invoice is None or not str(text or "").strip():
        return None
    from wellness_agent.greetings import is_crew_request, is_salutation

    kind = classify_reply(text)
    if kind in {"reorder_request", "opt_out", "snooze"}:
        pass
    elif is_salutation(text) or is_crew_request(text):
        return None
    result = record_reply(invoice, text, chat_id=chat_id)
    telegram.send_message(chat_id, result["client_text"])
    return {
        "ok": True,
        "action": f"checkin-{result['status']}",
        "chat_id": chat_id,
        "invoice_id": invoice.get("invoice_id"),
        "prepared": False,
        "private": bool(result.get("private")),
    }

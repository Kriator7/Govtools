import json
from datetime import timedelta
from email.message import EmailMessage

from wellness_agent.checkin import (
    FORBIDDEN_COPY,
    classify_reply,
    due_invoices,
    email_subject,
    format_email,
    format_sms,
    record_reply,
    send_checkin,
    skip_reason,
)
from wellness_agent.cli import main
from wellness_agent.stamp import pacific_now
from wellness_agent.telegram_inbound import handle_telegram_update


def _accepted_at(*, days_ago: int) -> str:
    return (pacific_now().date() - timedelta(days=days_ago)).isoformat()


def _invoice(tmp_path, **overrides):
    row = {
        "invoice_id": "THW-INV-KLOW-1",
        "status": "accepted",
        "accepted_at": _accepted_at(days_ago=21),
        "client_id": "THW-028",
        "first_name": "Chris",
        "product": "KLOW",
        "channel": "email",
        "email": "chris@example.com",
        "phone": "7025550100",
        "telegram_chat_id": "88",
        "test_client": False,
        "active_reorder": False,
    }
    row.update(overrides)
    path = tmp_path / "invoices.json"
    existing = []
    if path.is_file():
        existing = json.loads(path.read_text(encoding="utf-8")).get("invoices") or []
    existing = [item for item in existing if item.get("invoice_id") != row["invoice_id"]]
    existing.append(row)
    path.write_text(json.dumps({"invoices": existing}), encoding="utf-8")
    return row


def test_checkin_copy_asks_does_not_assume_refill_or_pitch_nad_semax():
    email = format_email(first_name="Chris", product="KLOW")
    sms = format_sms(first_name="Chris", product="KLOW")
    subject = email_subject(product="KLOW")
    assert subject == "Ready to reorder KLOW?"
    assert "Hi Chris," in email
    assert "about three weeks since your last KLOW order" in email
    assert "Would you like to reorder, or would you prefer we check back later?" in email
    assert "Reply YES to request a refill." in email
    assert "before preparing anything" in email
    assert "Reply STOP" in email
    assert "Hi Chris, James with TrueHold Wellness." in sms
    assert "Reply YES to request a refill" in sms
    blob = f"{subject}\n{email}\n{sms}".lower()
    for phrase in FORBIDDEN_COPY:
        assert phrase not in blob
    assert "it is time to refill" not in blob
    assert "nad+" not in blob
    assert "semax" not in blob


def test_due_only_after_21_days_on_accepted_invoices(tmp_path):
    fresh = _invoice(
        tmp_path,
        invoice_id="THW-INV-FRESH",
        client_id="THW-FRESH",
        accepted_at=_accepted_at(days_ago=20),
    )
    draft = _invoice(tmp_path, invoice_id="THW-INV-DRAFT", client_id="THW-DRAFT", status="draft")
    voided = _invoice(tmp_path, invoice_id="THW-INV-VOID", client_id="THW-VOID", status="void")
    cancelled = _invoice(
        tmp_path, invoice_id="THW-INV-CANCEL", client_id="THW-CANCEL", status="cancelled"
    )
    demo = _invoice(tmp_path, invoice_id="THW-INV-DEMO", client_id="THW-ALICE-DEMO", test_client=True)
    due = _invoice(tmp_path, invoice_id="THW-INV-DUE", client_id="THW-DUE")
    assert skip_reason(fresh) == "too_soon"
    assert skip_reason(draft) == "excluded_status:draft"
    assert skip_reason(voided) == "excluded_status:void"
    assert skip_reason(cancelled) == "excluded_status:cancelled"
    assert skip_reason(demo) == "test_client"
    assert skip_reason(due) is None
    ids = {row["invoice_id"] for row in due_invoices()}
    assert ids == {"THW-INV-DUE"}


def test_never_guess_missing_name_product_or_channel(tmp_path):
    nameless = _invoice(tmp_path, invoice_id="THW-INV-NONAME", first_name="")
    productless = _invoice(tmp_path, invoice_id="THW-INV-NOPRODUCT", product="")
    both = _invoice(tmp_path, invoice_id="THW-INV-BOTH", channel="")
    assert skip_reason(nameless) == "missing_first_name"
    assert skip_reason(productless) == "missing_product"
    assert skip_reason(both) == "missing_consent_channel"


def test_suppress_newer_order_and_active_conversation(tmp_path):
    old = _invoice(tmp_path, invoice_id="THW-INV-OLD", accepted_at=_accepted_at(days_ago=40))
    _invoice(
        tmp_path,
        invoice_id="THW-INV-NEW",
        accepted_at=_accepted_at(days_ago=5),
        client_id="THW-028",
    )
    assert skip_reason(old) == "newer_order"
    talking = _invoice(tmp_path, invoice_id="THW-INV-TALK", client_id="THW-099", active_reorder=True)
    assert skip_reason(talking) == "active_reorder_conversation"


def test_one_channel_only_and_no_second_send(tmp_path, monkeypatch):
    invoice = _invoice(tmp_path, channel="email")
    sent: list[EmailMessage] = []

    def fake_send(settings, message):
        sent.append(message)

    monkeypatch.setenv("WELLNESS_SMTP_USERNAME", "cardanomint@gmail.com")
    monkeypatch.setenv("WELLNESS_SMTP_PASSWORD", "app-password")
    first = send_checkin(invoice, opener=fake_send)
    assert first["delivered"] is True
    assert first["channel"] == "email"
    assert sent[0]["To"] == "chris@example.com"
    assert sent[0]["Subject"] == "Ready to reorder KLOW?"
    assert "NAD+" not in sent[0].get_content()
    second = send_checkin(invoice, opener=fake_send)
    assert second["skip_reason"] == "already_reminded"
    assert len(sent) == 1


def test_yes_is_request_not_prepare_or_payment(tmp_path):
    invoice = _invoice(tmp_path)
    result = record_reply(invoice, "YES")
    assert result["status"] == "reorder_request"
    assert result["prepared"] is False
    assert "before preparing anything" in result["client_text"]
    log = (tmp_path / "checkin_log.jsonl").read_text(encoding="utf-8")
    assert "reorder_request" in log
    assert '"paid": false' in log
    assert classify_reply("STOP") == "opt_out"
    assert classify_reply("check back later") == "snooze"


def test_sensitive_reply_stays_off_roster(tmp_path):
    invoice = _invoice(tmp_path)
    result = record_reply(invoice, "I've been tired and want NAD+")
    assert result["private"] is True
    private = (tmp_path / "checkin_private.jsonl").read_text(encoding="utf-8")
    assert "tired" in private
    roster = tmp_path / "clients_roster.json"
    if roster.is_file():
        assert "tired" not in roster.read_text(encoding="utf-8")
        assert "NAD+" not in roster.read_text(encoding="utf-8")


def test_checkin_cli_dry_run(tmp_path, capsys):
    _invoice(tmp_path)
    assert main(["checkin", "--invoice-id", "THW-INV-KLOW-1", "--dry-run"]) == 0
    captured = capsys.readouterr()
    assert "Hi Chris," in captured.out
    assert "NAD+" not in captured.out
    assert "dry-run" in captured.err


def test_telegram_yes_on_open_checkin(tmp_path):
    _invoice(tmp_path, telegram_chat_id="88")
    (tmp_path / "checkin_log.jsonl").write_text(
        json.dumps(
            {
                "invoice_id": "THW-INV-KLOW-1",
                "client_id": "THW-028",
                "status": "sent",
                "telegram_chat_id": "88",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    class _FakeTelegram:
        def __init__(self) -> None:
            self.sent = []

        def send_message(self, chat_id, text, reply_markup=None, parse_mode=None):
            self.sent.append({"chat_id": chat_id, "text": text})
            return {"ok": True}

        def send_photo(self, *args, **kwargs):
            return {"ok": True}

        def send_document(self, *args, **kwargs):
            return {"ok": True}

        def answer_callback_query(self, *args, **kwargs):
            return {"ok": True}

    tg = _FakeTelegram()
    result = handle_telegram_update(
        {
            "message": {
                "text": "YES",
                "chat": {"id": 88, "type": "private"},
                "from": {"id": 88},
            }
        },
        tg,
    )
    assert result["action"] == "checkin-reorder_request"
    assert result["prepared"] is False
    assert "before preparing anything" in tg.sent[-1]["text"]

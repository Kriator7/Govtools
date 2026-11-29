from pathlib import Path

from wellness_agent.drive_ledger import BUSINESS_EMAIL, MAC_DRIVE_ROOT, ledger_help
from wellness_agent.telegram_inbound import handle_telegram_update
from wellness_agent.tracker import (
    MISSING,
    find_clients,
    format_lookup,
    import_csv_file,
    parse_csv,
)


FIXTURE = Path(__file__).resolve().parent / "fixtures" / "client_tracker_demo.csv"


class _FakeTelegram:
    def __init__(self) -> None:
        self.sent = []

    def send_message(self, chat_id, text, reply_markup=None, parse_mode=None):
        self.sent.append({"chat_id": chat_id, "text": text})
        return {"ok": True}

    def send_document(self, chat_id, path, caption="", reply_markup=None, filename=None):
        return {"ok": True}

    def send_photo(self, chat_id, path, caption="", reply_markup=None, parse_mode=None, message_effect_id=None):
        return {"ok": True}

    def answer_callback_query(self, callback_query_id, text=None):
        return {"ok": True}


def _msg(text, chat_id=99, user_id=None, chat_type="private"):
    return {
        "message": {
            "text": text,
            "chat": {"id": chat_id, "type": chat_type},
            "from": {"id": user_id if user_id is not None else chat_id},
        }
    }


def test_ledger_is_truehold_wellness_drive():
    assert BUSINESS_EMAIL == "trueholdwellness@gmail.com"
    assert "GoogleDrive-trueholdwellness@gmail.com" in MAC_DRIVE_ROOT
    assert "trueholdwellness@gmail.com" in ledger_help()
    assert "cardanomint" not in ledger_help().lower()


def test_import_and_lookup_uses_aliases_not_silent_merge():
    rows = import_csv_file(FIXTURE)
    assert [row["client_id"] for row in rows] == [
        "THW-DEMO-CASEY",
        "THW-DEMO-CASEY-B",
        "THW-DEMO-LEE",
    ]
    casey = find_clients("Casey")
    assert len(casey) == 2
    assert "not merged" in format_lookup("Casey").lower() or "Multiple matches" in format_lookup("Casey")
    one = find_clients("THW-DEMO-LEE")
    assert len(one) == 1
    card = format_lookup("Lee Sample")
    assert "THW-DEMO-LEE" in card
    assert "Last purchase date: " + MISSING in card
    assert "Do not invent" in card


def test_customer_cannot_read_tracker():
    import_csv_file(FIXTURE)
    tg = _FakeTelegram()
    result = handle_telegram_update(_msg("/client Casey", chat_id=99), tg)
    assert result["action"] == "staff-denied"
    assert not any("THW-DEMO-CASEY" in (item.get("text") or "") for item in tg.sent)


def test_staff_can_lookup_and_list(monkeypatch):
    monkeypatch.setenv("WELLNESS_OPERATOR_USER_IDS", "42")
    import_csv_file(FIXTURE)
    tg = _FakeTelegram()
    listed = handle_telegram_update(_msg("/clients", chat_id=42, user_id=42), tg)
    assert listed["action"] == "clients"
    assert any("THW-DEMO-CASEY" in (item.get("text") or "") for item in tg.sent)
    tg.sent.clear()
    found = handle_telegram_update(_msg("/client THW-DEMO-LEE", chat_id=42, user_id=42), tg)
    assert found["action"] == "client"
    text = "\n".join(item.get("text") or "" for item in tg.sent)
    assert "THW-DEMO-LEE" in text
    assert MISSING in text


def test_staff_tracker_denied_in_group(monkeypatch):
    monkeypatch.setenv("WELLNESS_OPERATOR_USER_IDS", "42")
    import_csv_file(FIXTURE)
    tg = _FakeTelegram()
    result = handle_telegram_update(
        _msg("/clients", chat_id=-100, user_id=42, chat_type="supergroup"),
        tg,
    )
    assert result["action"] == "staff-denied"


def test_parse_csv_skips_markdown_title():
    text = "## TrueHold Wellness — Clients\n" + FIXTURE.read_text(encoding="utf-8")
    rows = parse_csv(text)
    assert rows[0]["client_id"] == "THW-DEMO-CASEY"

"""Staff client tracker for TrueHold Wellness.

Source of truth is the business Google Drive under trueholdwellness@gmail.com.
This module searches an imported CSV/JSON copy. Missing fields stay blank.
Name collisions are returned as a list — they are never silently merged.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
from pathlib import Path
from typing import Any

from wellness_agent.drive_ledger import TRACKER_COLUMNS, ledger_help
from wellness_agent.envfile import PACKAGE_ROOT

MISSING = "not on file"


def tracker_path() -> Path:
    override = os.environ.get("WELLNESS_CLIENT_TRACKER_PATH")
    if override:
        return Path(override)
    return PACKAGE_ROOT / "data" / "client_tracker.json"


def _blank_row() -> dict[str, str]:
    return {key: "" for key in TRACKER_COLUMNS}


def _cell(value: object) -> str:
    return str(value or "").strip()


def _normalize(value: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value.lower()).split())


def parse_client_id(text: str) -> str | None:
    raw = _cell(text).upper().replace(" ", "")
    if re.fullmatch(r"THW-[A-Z0-9-]+", raw):
        return raw
    if re.fullmatch(r"[A-Z0-9-]+", raw) and raw.startswith("THW"):
        return raw
    return None


def _aliases(row: dict[str, str]) -> list[str]:
    names = [row.get("name") or "", row.get("client_id") or ""]
    names.extend(part.strip() for part in (row.get("aliases") or "").split(","))
    return [item for item in names if item]


def parse_csv(text: str) -> list[dict[str, str]]:
    payload = text.lstrip()
    if payload.startswith("##"):
        payload = payload.split("\n", 1)[-1]
    reader = csv.DictReader(io.StringIO(payload))
    rows: list[dict[str, str]] = []
    for raw in reader:
        if not isinstance(raw, dict):
            continue
        row = _blank_row()
        for key in TRACKER_COLUMNS:
            row[key] = _cell(raw.get(key))
        if parse_client_id(row["client_id"]):
            row["client_id"] = parse_client_id(row["client_id"]) or row["client_id"]
            rows.append(row)
    return rows


def load_tracker() -> dict[str, Any]:
    path = tracker_path()
    if not path.is_file():
        return {"clients": []}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"clients": []}
    rows = payload.get("clients") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return {"clients": []}
    clients: list[dict[str, str]] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        row = _blank_row()
        for key in TRACKER_COLUMNS:
            row[key] = _cell(item.get(key))
        if parse_client_id(row["client_id"]):
            row["client_id"] = parse_client_id(row["client_id"]) or row["client_id"]
            clients.append(row)
    return {"clients": clients}


def save_tracker(clients: list[dict[str, str]]) -> Path:
    path = tracker_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"clients": clients}, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def import_csv_file(path: Path) -> list[dict[str, str]]:
    rows = parse_csv(path.read_text(encoding="utf-8"))
    save_tracker(rows)
    return rows


def list_clients() -> list[dict[str, str]]:
    rows = list(load_tracker()["clients"])
    rows.sort(
        key=lambda row: (
            0 if row.get("due_for") else 1,
            (row.get("name") or row.get("client_id") or "").lower(),
        )
    )
    return rows


def find_clients(query: str) -> list[dict[str, str]]:
    needle = _cell(query)
    if not needle:
        return []
    client_id = parse_client_id(needle)
    rows = list_clients()
    if client_id:
        exact = [row for row in rows if row["client_id"] == client_id]
        if exact:
            return exact
    norm = _normalize(needle)
    if not norm:
        return []
    query_tokens = set(norm.split())
    matches: list[dict[str, str]] = []
    for row in rows:
        aliases = [_normalize(name) for name in _aliases(row) if _normalize(name)]
        tokens: set[str] = set()
        for alias in aliases:
            tokens.update(alias.split())
        if norm in aliases or (query_tokens and query_tokens <= tokens):
            matches.append(row)
    return matches


def field_or_missing(value: str) -> str:
    text = _cell(value)
    return text if text else MISSING


def format_client(row: dict[str, str]) -> str:
    lines = [
        f"{row['client_id']}  {field_or_missing(row.get('name') or '')}",
        f"Status: {field_or_missing(row.get('status') or '')}",
        f"Plan / last protocol: {field_or_missing(row.get('last_purchase') or '')}",
        f"Last purchase date: {field_or_missing(row.get('last_purchase_date') or '')}",
        f"Due: {field_or_missing(row.get('due_for') or '')}",
        f"Phone: {field_or_missing(row.get('phone') or row.get('sms') or '')}",
        f"Email: {field_or_missing(row.get('email') or '')}",
        f"Las Vegas: {field_or_missing(row.get('las_vegas_resident') or '')}",
        f"Area: {field_or_missing(row.get('area') or '')}",
        f"Contact gaps: {field_or_missing(row.get('contact_gaps') or '')}",
        f"Source: {field_or_missing(row.get('source') or '')}",
        f"Notes: {field_or_missing(row.get('notes') or '')}",
        "",
        "Missing fields stay blank. Do not invent contact, dose, or lot.",
    ]
    return "\n".join(lines)


def format_client_list(rows: list[dict[str, str]] | None = None) -> str:
    rows = list_clients() if rows is None else rows
    if not rows:
        return "No clients imported.\n" + ledger_help()
    lines = ["TrueHold Wellness client tracker", ""]
    for row in rows[:30]:
        due = row.get("due_for") or MISSING
        lines.append(f"• {row['client_id']} {row.get('name') or MISSING} — due: {due}")
    if len(rows) > 30:
        lines.append(f"… {len(rows) - 30} more")
    lines.extend(["", "Lookup: /client <name or THW-id>", ledger_help()])
    return "\n".join(lines)


def format_lookup(query: str) -> str:
    matches = find_clients(query)
    if not matches:
        return (
            f"No TrueHold Wellness client matched {query!r}. "
            "Do not invent a row. Import the Drive CSV, or add the client in the ledger.\n"
            + ledger_help()
        )
    if len(matches) > 1:
        names = ", ".join(f"{row['client_id']} ({row['name'] or MISSING})" for row in matches)
        return (
            f"Multiple matches for {query!r}: {names}. "
            "Pick the THW-id. Similar names are not merged."
        )
    return format_client(matches[0])


CLIENT_USAGE = (
    "Staff client tracker (trueholdwellness@gmail.com Drive):\n"
    "/clients — list\n"
    "/client <name or THW-id> — profile (plan, last purchase, due)\n"
    "Import CSV: python -m wellness_agent client-import <file.csv>"
)

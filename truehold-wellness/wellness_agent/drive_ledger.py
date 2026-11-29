"""Canonical TrueHold Wellness client/order ledger on the business Google Drive.

Finder on the Mac (Google Drive for desktop):
/Users/castlerok/Library/CloudStorage/GoogleDrive-trueholdwellness@gmail.com/My Drive

Native Google Sheets in that folder are Drive files, not local CSV. Staff lookup
uses an imported CSV/JSON copy. Do not invent missing contact or purchase fields.
This package does not use CardanoMint mail for Wellness tracking or orders.
"""

from __future__ import annotations

BUSINESS_EMAIL = "trueholdwellness@gmail.com"

MAC_DRIVE_ROOT = (
    "/Users/castlerok/Library/CloudStorage/"
    "GoogleDrive-trueholdwellness@gmail.com/My Drive"
)

DRIVE_FOLDER_NAME = "TrueHold Wellness — Client Tracker"
DRIVE_FOLDER_ID = "1aX9HPNuM66H_fFsBPw99oIrFz_Z_w0BC"
DRIVE_FOLDER_URL = "https://drive.google.com/drive/folders/1aX9HPNuM66H_fFsBPw99oIrFz_Z_w0BC"

CLIENTS_SHEET_NAME = "TrueHold Wellness — Clients"
CLIENTS_SHEET_ID = "1niUSQktI__cWVPCzMGl-w2FAKmzABY1adV13b3sY9Qc"
CLIENTS_SHEET_URL = (
    "https://docs.google.com/spreadsheets/d/"
    "1niUSQktI__cWVPCzMGl-w2FAKmzABY1adV13b3sY9Qc/edit"
)

CLIENTS_SNAPSHOT_NAME = "TrueHold Wellness — Clients 2026-11-24"
CLIENTS_SNAPSHOT_SHEET_ID = "1SaXE0HgPj8OwrSTd17dorWPZItwV0xTnahLXRME-kso"

INVENTORY_LOTS_SHEET_ID = "1tYJT_-DKGpkZSJy0c-JJwh6VYFi2fKKMa3QzoCK9OII"

TRACKER_COLUMNS = (
    "client_id",
    "name",
    "aliases",
    "email",
    "email_alt",
    "phone",
    "sms",
    "las_vegas_resident",
    "area",
    "last_purchase",
    "last_purchase_date",
    "due_for",
    "contact_gaps",
    "status",
    "source",
    "notes",
)


def ledger_help() -> str:
    return (
        f"TrueHold Wellness ledger is {BUSINESS_EMAIL}.\n"
        f"Mac: {MAC_DRIVE_ROOT}\n"
        f"Folder: {DRIVE_FOLDER_URL}\n"
        f"Clients: {CLIENTS_SHEET_URL}\n"
        "Import a CSV download with: python -m wellness_agent client-import <file.csv>"
    )

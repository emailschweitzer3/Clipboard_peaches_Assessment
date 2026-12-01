from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_env() -> None:
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()

CRM_BASE_URL = os.environ.get(
    "CRM_BASE_URL", "https://analyst-assessment-production.up.railway.app"
).rstrip("/")
CRM_TOKEN = os.environ.get("CRM_TOKEN", "")
DB_PATH = Path(os.environ.get("REVIEW_DB", ROOT / "data" / "review.db"))
BELLHAVEN_PARENT_NAME = "Bellhaven Senior Living (Parent Account)"
USER_AGENT = "bellhaven-crm-sync/1.0 (ownership reconciliation)"

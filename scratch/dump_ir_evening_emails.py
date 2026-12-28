"""Diagnostic dump of Outlook emails for IR Evening investigation."""
import dataclasses
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from infrastructure.outlook.reader import OutlookReader


def _json_default(o):
    if isinstance(o, datetime):
        return o.isoformat(sep=" ")
    return str(o)


def main():
    date_from = sys.argv[1] if len(sys.argv) > 1 else "2026-12-01 00:00"
    date_to = sys.argv[2] if len(sys.argv) > 2 else "2026-12-10 23:59"
    scope = sys.argv[3] if len(sys.argv) > 3 else "inbox_sent"
    out = Path(sys.argv[4]) if len(sys.argv) > 4 else ROOT / "scratch" / "ir_evening_emails_dump.json"

    reader = OutlookReader()
    res = reader.read_date_scope_with_stats(date_from, date_to, scope=scope)
    emails = res["emails"]
    rows = [dataclasses.asdict(e) for e in emails]
    out.write_text(
        json.dumps(
            {
                "date_from": date_from,
                "date_to": date_to,
                "scope": scope,
                "account": res.get("account"),
                "folder_stats": res.get("folder_stats"),
                "emails": rows,
            },
            ensure_ascii=False,
            indent=1,
            default=_json_default,
        ),
        encoding="utf-8",
    )
    print(f"account={res.get('account')} folders={res.get('folder_stats')}")
    print(f"total emails={len(rows)} -> {out}")
    for i, e in enumerate(rows, 1):
        print(f"{i:3d} | {e.get('received_time')} | {e.get('folder_name')} | {str(e.get('subject'))[:110]}")


if __name__ == "__main__":
    main()

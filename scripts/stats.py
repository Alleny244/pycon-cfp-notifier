"""Show subscriber stats (owner only).

    python scripts/stats.py

Reads the web app URL and private key from .signup/state.json (written by setup_signup.py),
or from the SIGNUP_URL / SUBSCRIBERS_KEY environment variables. Nothing here is public:
the numbers come from your private Google Sheet, which also has a live "Stats" tab.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

STATE = Path(__file__).resolve().parent.parent / ".signup" / "state.json"

LABELS = [
    ("confirmed", "Active subscribers (confirmed)"),
    ("pending", "Waiting for confirmation"),
    ("unsubscribed", "Unsubscribed"),
    ("total_signups", "All signups ever"),
    (None, ""),
    ("signups_7d", "Signups, last 7 days"),
    ("new_confirmed_7d", "Newly confirmed, last 7 days"),
    ("new_confirmed_30d", "Newly confirmed, last 30 days"),
    ("unsubscribed_30d", "Unsubscribed, last 30 days"),
    (None, ""),
    ("email_quota_left_today", "Confirmation emails left today"),
]


def main() -> None:
    url, key = os.environ.get("SIGNUP_URL", ""), os.environ.get("SUBSCRIBERS_KEY", "")
    if (not url or not key) and STATE.exists():
        s = json.loads(STATE.read_text())
        url = url or f"https://script.google.com/macros/s/{s['deployment_id']}/exec"
        key = key or s["list_key"]
    if not url or not key:
        sys.exit("No signup backend found. Run scripts/setup_signup.py, or set SIGNUP_URL and SUBSCRIBERS_KEY.")

    req = urllib.request.Request(f"{url}?{urllib.parse.urlencode({'action': 'stats', 'key': key})}",
                                 headers={"User-Agent": "cfp-stats"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode())
    if not data.get("ok"):
        sys.exit(f"The backend refused: {data.get('error', data)}")

    width = max(len(label) for _, label in LABELS)
    print("\n🐍 PyCon CFP alerts: subscribers\n")
    for k, label in LABELS:
        print(f"  {label:<{width}}  {data.get(k, '—')}" if k else "")
    total = data["confirmed"] + data["pending"] + data["unsubscribed"]
    if total:
        print(f"\n  Confirmation rate: {data['confirmed'] / total:.0%}")
    print()


if __name__ == "__main__":
    main()

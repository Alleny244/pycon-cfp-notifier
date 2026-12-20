"""Read confirmed email subscribers from the Google Apps Script signup backend."""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from dataclasses import dataclass


@dataclass
class Recipient:
    email: str
    unsubscribe_url: str = ""  # empty for addresses set by the owner in EMAIL_TO


def owner_recipients() -> list[Recipient]:
    return [Recipient(a.strip()) for a in os.getenv("EMAIL_TO", "").split(",") if a.strip()]


def fetch_subscribers(signup_url: str, key: str, timeout: int = 30) -> list[Recipient]:
    url = signup_url + ("&" if "?" in signup_url else "?") + urllib.parse.urlencode({"action": "list", "key": key})
    req = urllib.request.Request(url, headers={"User-Agent": "pycon-cfp-notifier/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # follows Google's redirect
        data = json.loads(resp.read().decode("utf-8"))
    if not data.get("ok"):
        raise RuntimeError(f"signup backend refused the list request: {data.get('error', 'unknown error')}")
    return [Recipient(s["email"], s.get("unsubscribe_url", "")) for s in data.get("subscribers", [])]


def public_count() -> int | None:
    """Confirmed signups, for the number shown on the website. None if unknown (never fails the build)."""
    signup_url, key = os.getenv("SIGNUP_URL"), os.getenv("SUBSCRIBERS_KEY")
    if not (signup_url and key):
        return None
    try:
        return len(fetch_subscribers(signup_url, key))
    except Exception as exc:  # noqa: BLE001 - the site should still build
        print(f"warning: couldn't count subscribers: {exc}")
        return None


def all_recipients() -> list[Recipient]:
    """Owner addresses plus confirmed signups, without duplicates. Raises if the signup list can't be read."""
    people = owner_recipients()
    signup_url, key = os.getenv("SIGNUP_URL"), os.getenv("SUBSCRIBERS_KEY")
    if signup_url and key:
        people += fetch_subscribers(signup_url, key)
    seen, unique = set(), []
    for r in people:
        if r.email.lower() not in seen:
            seen.add(r.email.lower())
            unique.append(r)
    return unique

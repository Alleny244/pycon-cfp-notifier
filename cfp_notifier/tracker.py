"""Decide what to notify about, using a small JSON state file committed to the repo."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from .sources import Cfp

REMINDERS = (("7d", timedelta(days=7)), ("1d", timedelta(days=1)))
FORGET_AFTER = timedelta(days=60)


@dataclass
class Event:
    kind: str  # "new" | "extended" | "7d" | "1d"
    cfp: Cfp


def load_state(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text())
    return {"cfps": {}}


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


def open_cfps(cfps: list[Cfp], now: datetime) -> list[Cfp]:
    return sorted((c for c in cfps if c.deadline > now), key=lambda c: c.deadline)


def diff(cfps: list[Cfp], state: dict, now: datetime | None = None,
         is_open: Callable[[Cfp], bool] = lambda c: True) -> tuple[list[Event], dict]:
    """Return the events to announce and the updated state (input is not mutated).

    `is_open` is the live page check: a CFP that fails it is skipped entirely
    (nothing sent, nothing recorded), so it is announced once its page confirms it.
    """
    now = now or datetime.now(timezone.utc)
    seen = {k: dict(v, sent=list(v.get("sent", []))) for k, v in state.get("cfps", {}).items()}
    events: list[Event] = []

    for c in open_cfps(cfps, now):
        if not is_open(c):
            continue
        deadline_iso = c.deadline.astimezone(timezone.utc).isoformat()
        entry = seen.get(c.key)
        if entry is None:
            entry = seen[c.key] = {"first_seen": now.isoformat(), "deadline": deadline_iso, "sent": []}
            events.append(Event("new", c))
        elif datetime.fromisoformat(entry["deadline"]) < c.deadline:
            entry["deadline"] = deadline_iso
            entry["sent"] = []
            events.append(Event("extended", c))
        else:
            entry["deadline"] = deadline_iso  # an earlier correction: just track it

        left = c.deadline - now
        due = [name for name, span in REMINDERS if left <= span and name not in entry["sent"]]
        if due:
            # Only announce the most urgent reminder, and never on top of a "new"/"extended" alert.
            if not events or events[-1].cfp is not c:
                events.append(Event(due[-1], c))
            entry["sent"] += due

    # Forget conferences whose deadline passed long ago, so the file stays small.
    for key in [k for k, v in seen.items() if datetime.fromisoformat(v["deadline"]) < now - FORGET_AFTER]:
        del seen[key]

    new_state = dict(state, cfps=seen)
    # A weekly heartbeat commit stops GitHub from pausing the schedule after 60 idle days.
    new_state["heartbeat"] = now.strftime("%G-W%V")
    return events, new_state

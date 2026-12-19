"""Open each CFP page and check that the call is really open right now.

Statuses:
  open     — the page says submissions are open: safe to announce
  not_open — the page says it is closed, or that it opens later
  unknown  — the page couldn't be read or gives no clear signal

Only "open" CFPs are announced; everything else is checked again on the next run.
"""
from __future__ import annotations

import html
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime

from .sources import Cfp

USER_AGENT = "Mozilla/5.0 (compatible; pycon-cfp-notifier/1.0; +https://github.com/python-organizers/conferences)"

OPEN, NOT_OPEN, UNKNOWN = "open", "not_open", "unknown"

CALL = r"(?:call for (?:proposals|papers|speakers|talks|participation|presentations)|cfp|cfps|submissions?|proposals)"

# Hosted CFP platforms use fixed wording, so they can be read reliably.
PLATFORM_RULES = {
    "sessionize": (
        [r"\bis closed\b", r"\bfinished \d+ \w+ ago\b", r"\bnot (?:yet )?open\b", r"\bopens? in \d+"],
        [r"\bopen, \d+ (?:days?|hours?|minutes?) left\b"],
    ),
    "pretalx": (
        [r"\bproposals are closed\b", r"\bsubmissions closed on\b", r"\bcfp is closed\b", r"\bnot (?:yet )?open\b"],
        [r"\bgo to submission form\b", r"\bsubmit a proposal\b", r"\bsubmissions are open\b"],
    ),
}

GENERIC_CLOSED = [
    rf"\b{CALL}\s*(?:is|are|has|have)\s*(?:now\s*|been\s*)*closed\b",
    rf"\b{CALL}\s*[:\-–]\s*closed\b",
    rf"\b{CALL}\s+(?:will\s+)?(?:opens?|open)\s+(?:soon|later|shortly)\b",
    rf"\b{CALL}\s*(?:is|are)\s*not\s*(?:yet\s*)?open\b",
    rf"\b{CALL}\s*(?:is|are)\s*coming soon\b",
    r"\bno longer accepting (?:proposals|submissions|talks)\b",
    r"\bclosed for submissions\b",
]
GENERIC_OPEN = [
    rf"\b{CALL}\s*(?:is|are)?\s*(?:now\s*)?open\b(?!\s*(?:source|data|science|menu|to\s+all|in\s+\d{{4}}))",
    rf"\b{CALL}\s+open\s+(?:until|through|till)\b",
    r"\bopen (?:until|through|till) (?:\d|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)",
    r"\bsubmit (?:a|your) (?:proposal|talk|session|abstract)\b",
    r"\bsubmit a (?:talk|session)\b",
    r"\bnow accepting (?:proposals|submissions|talks)\b",
]

MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
DATE_PATTERNS = [
    (rf"(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MON},?\s+(\d{{4}})", ("d", "m", "y")),
    (rf"{_MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})", ("m", "d", "y")),
    (r"(\d{4})-(\d{2})-(\d{2})", ("y", "mn", "d")),
]


@dataclass
class Check:
    status: str
    reason: str


def page_text(raw_html: str) -> str:
    """Visible text only, lower-cased, whitespace collapsed."""
    body = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", raw_html)
    body = re.sub(r"<[^>]+>", " ", body)
    return re.sub(r"\s+", " ", html.unescape(body)).strip().lower()


def _dates(fragment: str) -> list[date]:
    found = []
    for pattern, order in DATE_PATTERNS:
        for m in re.finditer(pattern, fragment):
            parts = dict(zip(order, m.groups()))
            try:
                month = int(parts["mn"]) if "mn" in parts else MONTHS[parts["m"][:3]]
                found.append(date(int(parts["y"]), month, int(parts["d"])))
            except (ValueError, KeyError):
                pass
    return found


def _date_at(fragment: str, at_end: bool) -> date | None:
    """The date directly touching one end of the fragment (only spaces, ':' or dashes between)."""
    for pattern, _ in DATE_PATTERNS:
        anchored = rf"{pattern}[\s:\-–|]*$" if at_end else rf"^[\s:\-–|]*(?:on\s+)?{pattern}"
        if m := re.search(anchored, fragment):
            found = _dates(m.group(0))
            if found:
                return found[0]
    return None


def opens_later(text: str, today: date) -> date | None:
    """Spot "CFP opens on 1 Feb 2027" (or timeline style "1 Feb 2027 CFP opens") with a future date."""
    for m in re.finditer(rf"{CALL}\s+(?:opens|will open|opening)\b", text):
        # Timelines put the date before the label ("Jul 15, 2026 CFP opens  Jan 13, 2027 CFP closes"),
        # so a date right before wins; otherwise take the date right after.
        d = _date_at(text[max(0, m.start() - 30):m.start()], at_end=True) \
            or _date_at(text[m.end():m.end() + 30], at_end=False)
        if d and d > today:
            return d
    return None


def classify(text: str, url: str, today: date) -> Check:
    host = url.lower()
    for platform, (closed, opened) in PLATFORM_RULES.items():
        if platform in host or (platform == "pretalx" and "powered by pretalx" in text):
            if hit := next((p for p in closed if re.search(p, text)), None):
                return Check(NOT_OPEN, f"{platform}: page says closed")
            if next((p for p in opened if re.search(p, text)), None):
                return Check(OPEN, f"{platform}: page says open")
            return Check(UNKNOWN, f"{platform}: no open/closed marker")

    if later := opens_later(text, today):
        return Check(NOT_OPEN, f"page says the CFP opens on {later:%d %b %Y}")
    closed = next((m.group(0) for p in GENERIC_CLOSED if (m := re.search(p, text))), None)
    if closed:
        return Check(NOT_OPEN, f'page says "{closed}"')
    opened = next((m.group(0) for p in GENERIC_OPEN if (m := re.search(p, text))), None)
    if opened:
        return Check(OPEN, f'page says "{opened}"')
    return Check(UNKNOWN, "page gives no clear open/closed signal")


def fetch(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(2_000_000).decode(resp.headers.get_content_charset() or "utf-8", "replace")


def check(c: Cfp, today: date | None = None) -> Check:
    url = c.cfp_url or c.website
    if not url:
        return Check(UNKNOWN, "no link to check")
    try:
        raw = fetch(url)
    except urllib.error.HTTPError as e:
        return Check(UNKNOWN, f"page returned HTTP {e.code}")
    except Exception as e:  # noqa: BLE001 — DNS errors, timeouts, TLS problems...
        return Check(UNKNOWN, f"could not load page ({type(e).__name__})")
    return classify(page_text(raw), url, today or datetime.now().date())


def check_all(cfps: list[Cfp], today: date | None = None, workers: int = 8) -> dict[str, Check]:
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = pool.map(lambda c: check(c, today), cfps)
    return {c.key: r for c, r in zip(cfps, results)}

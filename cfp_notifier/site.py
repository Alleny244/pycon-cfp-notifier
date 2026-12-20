"""Build the static website (GitHub Pages): dashboard, RSS feed, iCal calendar and JSON."""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path

from . import page
from .sources import Cfp
from .verify import Check

e = html.escape


def _first_seen(c: Cfp, state: dict, now: datetime) -> datetime:
    v = state.get("cfps", {}).get(c.key, {}).get("first_seen")
    return datetime.fromisoformat(v) if v else now


def render_index(cfps: list[Cfp], checks: dict[str, Check], state: dict, now: datetime,
                 ntfy_topic: str = "", ntfy_server: str = "https://ntfy.sh", signup_url: str = "",
                 subscriber_count: int | None = None) -> str:
    return page.render(cfps, checks, state, now, ntfy_topic, ntfy_server, signup_url, subscriber_count)


def with_analytics(page_html: str, goatcounter: str) -> str:
    """Add the free, cookie-less GoatCounter visitor counter (dashboard private to the owner).

    Only on the main page: subscription.html carries emails in its URL, so it is never counted.
    """
    code = re.sub(r"[^a-z0-9-]", "", goatcounter.lower())
    if not code:
        return page_html
    tag = (f'<script data-goatcounter="https://{code}.goatcounter.com/count" '
           'async src="https://gc.zgo.at/count.js"></script>\n')
    return page_html.replace("</head>", tag + "</head>", 1)


def render_rss(cfps: list[Cfp], state: dict, now: datetime, site_url: str) -> str:
    """Only CFPs already announced (i.e. confirmed open) go in the feed."""
    items = []
    announced = [c for c in cfps if c.key in state.get("cfps", {})]
    for c in sorted(announced, key=lambda c: _first_seen(c, state, now), reverse=True):
        dl = c.deadline.astimezone(timezone.utc)
        items.append(
            "<item>"
            f"<title>{e(f'CFP open: {c.name} {c.year}')}</title>"
            f"<link>{e(c.link)}</link>"
            f'<guid isPermaLink="false">{e(c.key)}</guid>'
            f"<pubDate>{format_datetime(_first_seen(c, state, now))}</pubDate>"
            f"<description>{e(f'{c.place} · deadline {dl:%d %b %Y %H:%M} UTC')}</description>"
            "</item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
        f"<title>Open PyCon CFPs</title><link>{e(site_url)}</link>"
        "<description>New calls for proposals at Python conferences</description>"
        f"<lastBuildDate>{format_datetime(now)}</lastBuildDate>" + "".join(items) + "</channel></rss>\n"
    )


def _fold(line: str) -> str:
    """iCal lines must be at most 75 octets; continuation lines start with a space."""
    out, cur = [], b""
    for ch in line:
        b = ch.encode()
        if len(cur) + len(b) > (75 if not out else 74):
            out.append(cur.decode())
            cur = b""
        cur += b
    out.append(cur.decode())
    return "\r\n ".join(out)


def _ics_text(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def render_ics(cfps: list[Cfp], now: datetime) -> str:
    stamp = now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//pycon-cfp-notifier//EN", "X-WR-CALNAME:PyCon CFP deadlines"]
    for c in cfps:
        t = c.deadline.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        lines += [
            "BEGIN:VEVENT",
            f"UID:{c.key}@pycon-cfp-notifier",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{t}",
            f"DTEND:{t}",
            f"SUMMARY:{_ics_text(f'CFP closes: {c.name} {c.year}')}",
            f"URL:{c.link}",
            f"DESCRIPTION:{_ics_text(f'{c.place}{chr(10)}{c.link}')}",
            "BEGIN:VALARM", "TRIGGER:-P3D", "ACTION:DISPLAY", "DESCRIPTION:CFP closes in 3 days", "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(l) for l in lines) + "\r\n"


def build(out_dir: Path, cfps: list[Cfp], checks: dict[str, Check], state: dict, now: datetime,
          site_url: str = "", ntfy_topic: str = "", ntfy_server: str = "https://ntfy.sh",
          signup_url: str = "", goatcounter: str = "", subscriber_count: int | None = None) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    index = render_index(cfps, checks, state, now, ntfy_topic, ntfy_server, signup_url, subscriber_count)
    (out_dir / "index.html").write_text(with_analytics(index, goatcounter))
    if signup_url:
        (out_dir / "subscription.html").write_text(page.render_subscription(signup_url))
    (out_dir / "feed.xml").write_text(render_rss(cfps, state, now, site_url))
    (out_dir / "cfps.ics").write_text(render_ics(cfps, now), newline="")
    (out_dir / "cfps.json").write_text(json.dumps(
        {"updated": now.isoformat(),
         "cfps": [dict(c.to_dict(), status=checks[c.key].status, status_reason=checks[c.key].reason) for c in cfps]},
        indent=2) + "\n")

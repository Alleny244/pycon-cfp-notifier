"""Send one digest per run over free channels: email (SMTP), ntfy.sh push and Telegram.

Every channel is optional and configured with environment variables; with none
configured, the digest is printed to stdout.
"""
from __future__ import annotations

import html
import json
import os
import smtplib
import ssl
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from . import subscribers
from .tracker import Event

HEADINGS = {
    "new": "🎉 New CFPs open",
    "extended": "⏳ Deadline extended",
    "7d": "📅 Closing within a week",
    "1d": "🚨 Closing within 24 hours",
}
ORDER = ("1d", "new", "extended", "7d")


def fmt_deadline(deadline: datetime) -> str:
    tz = deadline.strftime("%Z")
    return deadline.strftime("%a %d %b %Y %H:%M ") + ("AoE" if tz == "-12" else tz)


def _left(deadline: datetime, now: datetime) -> str:
    secs = (deadline - now).total_seconds()
    days, hours = int(secs // 86400), int(secs % 86400 // 3600)
    return f"{days}d {hours}h left" if days else f"{hours}h left"


def _grouped(events: list[Event]):
    for kind in ORDER:
        items = [e.cfp for e in events if e.kind == kind]
        if items:
            yield kind, sorted(items, key=lambda c: c.deadline)


def subject(events: list[Event]) -> str:
    counts = {k: sum(e.kind == k for e in events) for k in ORDER}
    parts = []
    if counts["new"]:
        parts.append(f"{counts['new']} new CFP{'s' * (counts['new'] > 1)} open")
    if counts["extended"]:
        parts.append(f"{counts['extended']} extended")
    soon = counts["7d"] + counts["1d"]
    if soon:
        parts.append(f"{soon} closing soon")
    return "🐍 PyCon CFPs: " + " · ".join(parts)


def text_body(events: list[Event], site_url: str, now: datetime) -> str:
    lines = []
    for kind, cfps in _grouped(events):
        lines.append(HEADINGS[kind])
        for c in cfps:
            where = f" ({c.place})" if c.place else ""
            lines.append(f"• {c.name} {c.year}{where}")
            lines.append(f"  Deadline {fmt_deadline(c.deadline)} — {_left(c.deadline, now)}")
            lines.append(f"  {c.link}")
        lines.append("")
    lines.append("✅ Each CFP above was checked on its own page just now and is accepting proposals.")
    if site_url:
        lines.append(f"All open CFPs: {site_url}")
    return "\n".join(lines).strip()


# Email design: same palette as the website, table layout + inline styles for email clients.
_FONT = "Inter,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
_KIND_COLOR = {"new": "#4f46e5", "extended": "#4f46e5", "7d": "#c2410c", "1d": "#c2410c"}
FOOTER_MARK = "<!--footer-->"


def html_body(events: list[Event], site_url: str, now: datetime) -> str:
    e = html.escape
    rows = []
    for kind, cfps in _grouped(events):
        rows.append(
            f'<tr><td style="padding:28px 0 10px;font:600 12px/1 {_FONT};letter-spacing:.06em;'
            f'text-transform:uppercase;color:{_KIND_COLOR[kind]}">{e(HEADINGS[kind])}</td></tr>')
        for c in cfps:
            urgent = c.deadline - now <= timedelta(days=7)
            chip_bg, chip_fg = ("#fff4ec", "#c2410c") if urgent else ("#f8f9fb", "#475569")
            place = f'{e(c.place)}<br>' if c.place else ""
            rows.append(f"""<tr><td style="padding:0 0 10px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border:1px solid #e9edf3;border-radius:12px;background:#ffffff">
<tr><td style="padding:18px 20px">
  <a href="{e(c.website or c.link)}" style="font:600 16px/1.35 {_FONT};color:#0f172a;text-decoration:none">{e(c.name)} {c.year}</a>
  <div style="font:400 13.5px/1.6 {_FONT};color:#64748b;margin-top:4px">{place}Closes {fmt_deadline(c.deadline)}</div>
  <table role="presentation" cellpadding="0" cellspacing="0" style="margin-top:14px"><tr>
    <td style="padding:0 12px 0 0"><span style="display:inline-block;font:600 13px/1 {_FONT};color:{chip_fg};background:{chip_bg};border-radius:99px;padding:7px 12px">{_left(c.deadline, now)}</span></td>
    <td><a href="{e(c.link)}" style="display:inline-block;font:600 14px/1 {_FONT};color:#ffffff;background:#4f46e5;border-radius:8px;padding:10px 16px;text-decoration:none">Submit a talk &rarr;</a></td>
  </tr></table>
</td></tr></table></td></tr>""")
    site_link = (f'<a href="{e(site_url)}" style="color:#4f46e5;font-weight:600;text-decoration:none">'
                 f'See all open calls &rarr;</a>') if site_url else ""
    return f"""<!DOCTYPE html><html><body style="margin:0;padding:0;background:#f8f9fb">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f8f9fb"><tr><td align="center" style="padding:32px 16px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px">
<tr><td style="padding:0 0 8px;font:700 15px/1 {_FONT};color:#0f172a">🐍&nbsp; PyCon CFPs</td></tr>
{''.join(rows)}
<tr><td style="padding:12px 0 0;font:400 13.5px/1.6 {_FONT};color:#64748b">
  <span style="color:#047857">&#10003;</span> Every call above was checked on its own page just now and is accepting proposals.
</td></tr>
<tr><td style="padding:16px 0 0;font:400 14px/1.6 {_FONT}">{site_link}</td></tr>
<tr><td style="padding:28px 0 0;border-bottom:1px solid #e9edf3"></td></tr>
<tr><td style="padding:16px 0 0;font:400 12.5px/1.6 {_FONT};color:#94a3b8">{FOOTER_MARK}</td></tr>
</table></td></tr></table></body></html>"""


def _with_footer(text: str, html_text: str, unsubscribe_url: str) -> tuple[str, str]:
    if unsubscribe_url:
        text += f"\n\n—\nYou signed up for PyCon CFP alerts. Unsubscribe: {unsubscribe_url}"
        note = (f'You signed up for PyCon CFP alerts. '
                f'<a href="{html.escape(unsubscribe_url)}" style="color:#64748b">Unsubscribe</a>')
    else:
        note = "You're receiving this because you set up PyCon CFP alerts."
    if FOOTER_MARK in html_text:
        return text, html_text.replace(FOOTER_MARK, note)
    return text, html_text + f"<p>{note}</p>"


def send_email(subj: str, text: str, html_text: str) -> bool | None:
    """One message per recipient, so each subscriber gets a personal unsubscribe link."""
    user, password = os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD")
    if not (user and password):
        return None
    recipients = subscribers.all_recipients()  # raises if the signup list can't be read
    if not recipients:
        return None
    sender = os.getenv("EMAIL_FROM") or user
    host = os.getenv("SMTP_HOST") or "smtp.gmail.com"
    port = int(os.getenv("SMTP_PORT") or "465")
    failed = []
    with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=30) as s:
        s.login(user, password)
        for r in recipients:
            body, body_html = _with_footer(text, html_text, r.unsubscribe_url)
            msg = EmailMessage()
            msg["Subject"], msg["From"], msg["To"] = subj, sender, r.email
            if r.unsubscribe_url:
                msg["List-Unsubscribe"] = f"<{r.unsubscribe_url}>"
            msg.set_content(body)
            msg.add_alternative(body_html, subtype="html")
            try:
                s.send_message(msg)
            except smtplib.SMTPException as exc:
                failed.append(f"{r.email}: {exc}")
    print(f"[email] sent to {len(recipients) - len(failed)} of {len(recipients)} recipient(s)")
    if failed:
        raise RuntimeError("some emails failed: " + "; ".join(failed))
    return True


def _post_json(url: str, payload: dict) -> None:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()


def send_ntfy(subj: str, text: str, site_url: str) -> bool | None:
    topic = os.getenv("NTFY_TOPIC")
    if not topic:
        return None
    server = (os.getenv("NTFY_SERVER") or "https://ntfy.sh").rstrip("/")
    payload = {"topic": topic, "title": subj, "message": text[:3900], "tags": ["snake"]}
    if site_url:
        payload["click"] = site_url
    _post_json(server, payload)
    return True


def send_telegram(subj: str, text: str) -> bool | None:
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not (token and chat):
        return None
    _post_json(
        f"https://api.telegram.org/bot{token}/sendMessage",
        {"chat_id": chat, "text": f"{subj}\n\n{text}"[:4000], "disable_web_page_preview": True},
    )
    return True


def send_all(events: list[Event], site_url: str = "", now: datetime | None = None) -> dict[str, bool]:
    """Send the digest everywhere configured. Returns {channel: succeeded}."""
    now = now or datetime.now(timezone.utc)
    subj, text = subject(events), text_body(events, site_url, now)
    channels = {
        "email": lambda: send_email(subj, text, html_body(events, site_url, now)),
        "ntfy": lambda: send_ntfy(subj, text, site_url),
        "telegram": lambda: send_telegram(subj, text),
    }
    results: dict[str, bool] = {}
    for name, send in channels.items():
        try:
            sent = send()
        except Exception as exc:  # noqa: BLE001 — report and keep trying other channels
            print(f"[{name}] failed: {exc}")
            results[name] = False
            continue
        if sent:
            results[name] = True
            print(f"[{name}] sent")
    if not results:
        print("No notification channel configured; digest follows.\n")
        print(subj + "\n\n" + text)
    return results

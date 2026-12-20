"""The website's main page: a light, modern list of open CFPs, soonest deadline first."""
from __future__ import annotations

import html
import json
from datetime import date, datetime, timedelta, timezone

from .sources import Cfp
from .verify import OPEN, Check

e = html.escape

GROUPS = [(7, "Closing this week", "urgent"), (30, "Closing this month", ""), (None, "Closing later", "")]


def _group(c: Cfp, now: datetime) -> tuple:
    left = c.deadline - now
    return next(g for g in GROUPS if g[0] is None or left <= timedelta(days=g[0]))


def time_left(deadline: datetime, now: datetime) -> str:
    secs = (deadline - now).total_seconds()
    if secs <= 0:
        return "Closed"
    days, hours = int(secs // 86400), int(secs // 3600)
    if days >= 2:
        return f"{days} days left"
    if hours >= 1:
        return f"{hours} hour{'s' * (hours != 1)} left"
    return "Under an hour left"


def event_dates(start: str, end: str) -> str:
    """'2027-04-14', '2027-04-16' → '14–16 Apr 2027'."""
    try:
        s = date.fromisoformat(start[:10])
    except ValueError:
        return ""
    try:
        t = date.fromisoformat(end[:10])
    except ValueError:
        t = s
    if s == t:
        return f"{s.day} {s:%b %Y}"
    if (s.year, s.month) == (t.year, t.month):
        return f"{s.day}–{t.day} {s:%b %Y}"
    if s.year == t.year:
        return f"{s.day} {s:%b} – {t.day} {t:%b %Y}"
    return f"{s.day} {s:%b %Y} – {t.day} {t:%b %Y}"


ICONS = {
    "pin": '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 14s5-4.3 5-8A5 5 0 0 0 3 6c0 3.7 5 8 5 8Z"/><circle cx="8" cy="6" r="1.8"/></svg>',
    "cal": '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="2.5" y="3.5" width="11" height="10" rx="2"/><path d="M2.5 7h11M5.5 2v3M10.5 2v3"/></svg>',
    "arrow": '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8h10M9 4l4 4-4 4"/></svg>',
    "search": '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="4.5"/><path d="m10.5 10.5 3 3"/></svg>',
    "mail": '<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="2.5" y="4.5" width="15" height="11" rx="2"/><path d="m3 5.5 7 5.5 7-5.5"/></svg>',
    "phone": '<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="5.5" y="2.5" width="9" height="15" rx="2"/><path d="M9 15h2"/></svg>',
    "calendar": '<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="3" y="4" width="14" height="13" rx="2"/><path d="M3 8.5h14M7 2.5v3M13 2.5v3"/></svg>',
    "rss": '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 4.5a11.5 11.5 0 0 1 11.5 11.5M4 9a7 7 0 0 1 7 7"/><circle cx="5" cy="15" r="1.2"/></svg>',
    "collect": '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3 5.5h14M3 10h14M3 14.5h9"/></svg>',
    "check": '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7.5"/><path d="m6.8 10.2 2.2 2.2 4.2-4.6"/></svg>',
    "bell": '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 13.5V9a5 5 0 0 1 10 0v4.5l1.5 1.5h-13L5 13.5ZM8.2 17a2 2 0 0 0 3.6 0"/></svg>',
}


def _card(c: Cfp, now: datetime, is_new: bool) -> str:
    dl = c.deadline.astimezone(timezone.utc)
    new = '<span class="pill new">New</span>' if is_new else ""
    submit = c.cfp_url or c.website
    meta = []
    if c.place:
        meta.append(f'<span>{ICONS["pin"]}{e(c.place)}</span>')
    if dates := event_dates(c.start, c.end):
        meta.append(f'<span>{ICONS["cal"]}{dates}</span>')
    return f"""
<article class="card" data-deadline="{dl.isoformat()}" data-search="{e((c.name + ' ' + c.place).lower())}">
  <div class="tile" aria-hidden="true"><span class="tile-m">{dl:%b}</span><span class="tile-d">{dl.day}</span></div>
  <div class="info">
    <h3><a href="{e(c.website or submit)}" target="_blank" rel="noopener">{e(c.name)} {c.year}</a>{new}</h3>
    <p class="meta">{''.join(meta)}</p>
  </div>
  <div class="when">
    <span class="chip">{time_left(c.deadline, now)}</span>
    <span class="date">Closes <time datetime="{dl.isoformat()}">{dl:%a %d %b, %H:%M} UTC</time></span>
  </div>
  <a class="btn btn-soft" href="{e(submit)}" target="_blank" rel="noopener">Submit a talk{ICONS["arrow"]}</a>
</article>"""


def render(cfps: list[Cfp], checks: dict[str, Check], state: dict, now: datetime,
           ntfy_topic: str = "", ntfy_server: str = "https://ntfy.sh", signup_url: str = "",
           subscriber_count: int | None = None) -> str:
    cfps = sorted(cfps, key=lambda c: c.deadline)  # soonest closing first
    confirmed = [c for c in cfps if checks[c.key].status == OPEN]
    pending = [c for c in cfps if checks[c.key].status != OPEN]

    announced = state.get("cfps", {})
    seen = [datetime.fromisoformat(v["first_seen"]) for v in announced.values() if v.get("first_seen")]
    first_run = min(seen) if seen else now

    def is_new(c: Cfp) -> bool:
        # Found in the last 7 days, but not part of the very first batch (then everything is "new").
        v = announced.get(c.key, {}).get("first_seen")
        if not v:
            return False
        found = datetime.fromisoformat(v)
        return found - first_run > timedelta(hours=1) and now - found < timedelta(days=7)

    # Cards, with a heading per deadline group (the script keeps these current).
    parts, last = [], None
    for c in confirmed:
        g = _group(c, now)
        if g is not last:
            parts.append(f'<h2 class="group {g[2]}">{g[1]}</h2>')
            last = g
        parts.append(_card(c, now, is_new(c)))
    cards = "".join(parts)

    week = sum(c.deadline - now <= timedelta(days=7) for c in confirmed)
    next_left = time_left(confirmed[0].deadline, now).replace(" left", "") if confirmed else "—"
    count = len(confirmed)

    pending_html = ""
    if pending:
        items = "".join(
            f'<li><a href="{e(c.link)}" target="_blank" rel="noopener">{e(c.name)} {c.year}</a>'
            f'<span>{e(checks[c.key].reason)}</span></li>' for c in pending)
        n = len(pending)
        pending_html = f"""
<details class="pending">
  <summary><span>{n} more conference{'s' * (n != 1)} listed but not confirmed open yet</span>
  <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m4 6 4 4 4-4"/></svg></summary>
  <p>They appear in conference lists, but their own page doesn't say the call is open yet.
  We check again every 6 hours and add them here once confirmed.</p>
  <ul>{items}</ul>
</details>"""

    if signup_url:
        hero_action = f"""
<form id="signup" class="signup" action="{e(signup_url)}" method="post">
  <label class="sr-only" for="signup-email">Email address</label>
  <input id="signup-email" type="email" name="email" required placeholder="you@example.com" autocomplete="email">
  <input type="text" name="website" tabindex="-1" autocomplete="off" class="hp" aria-hidden="true">
  <button class="btn btn-primary" type="submit">Get alerts</button>
</form>
<p id="signup-msg" class="hint" role="status" aria-live="polite">Free · confirmed calls only · unsubscribe anytime</p>"""
    else:
        hero_action = f'<a class="btn btn-primary btn-lg" href="#calls">Browse open calls{ICONS["arrow"]}</a>'

    channels = []
    if signup_url:
        channels.append(("mail", "Email", "One email when a call opens, plus reminders 7 days and 1 day before.",
                         '<a class="link" href="#top" data-focus-signup>Sign up above</a>'))
    if ntfy_topic:
        url = ntfy_server.rstrip("/") + "/" + ntfy_topic
        channels.append(("phone", "Phone notifications",
                         f'Install the free ntfy app and subscribe to <code>{e(ntfy_topic)}</code>.',
                         f'<a class="link" href="{e(url)}" target="_blank" rel="noopener">Open topic</a>'))
    channels.append(("calendar", "Calendar", "Every deadline in Google, Apple or Outlook Calendar, with a reminder.",
                     '<a class="link" href="cfps.ics">Subscribe</a>'))
    channels.append(("rss", "RSS feed", "Follow new calls in any feed reader.",
                     '<a class="link" href="feed.xml">Open feed</a>'))
    channel_html = "".join(
        f'<div class="channel"><div class="icon">{ICONS[i]}</div><h3>{t}</h3><p>{d}</p>{a}</div>'
        for i, t, d, a in channels)

    nav_cta = ('<a class="btn btn-primary btn-sm" href="#top" data-focus-signup>Get alerts</a>' if signup_url
               else '<a class="btn btn-primary btn-sm" href="#alerts">Get alerts</a>')

    return (TEMPLATE
            .replace("__ICON_SEARCH__", ICONS["search"])
            .replace("__ICON_COLLECT__", ICONS["collect"])
            .replace("__ICON_CHECK__", ICONS["check"])
            .replace("__ICON_BELL__", ICONS["bell"])
            .replace("__NAV_CTA__", nav_cta)
            .replace("__HERO_ACTION__", hero_action)
            .replace("__COUNT__", str(count))
            .replace("__COUNT_LABEL__", f"open call{'s' * (count != 1)}")
            .replace("__WEEK__", str(week))
            .replace("__SUBSCRIBERS_STAT__", "" if subscriber_count is None else
                     f'<div class="stat"><span class="stat-v">{subscriber_count:,}</span>'
                     f'<span class="stat-l">email subscriber{"s" * (subscriber_count != 1)}</span></div>')
            .replace("__NEXT__", next_left)
            .replace("__CARDS__", cards)
            .replace("__EMPTY_HIDDEN__", "" if not confirmed else "hidden")
            .replace("__PENDING__", pending_html)
            .replace("__CHANNELS__", channel_html)
            .replace("__UPDATED_ISO__", now.isoformat())
            .replace("__UPDATED__", f"{now:%d %b %Y, %H:%M} UTC")
            .replace("__SIGNUP_JS__", SIGNUP_JS if signup_url else ""))


SIGNUP_JS = """
const form = document.getElementById('signup');
form.addEventListener('submit', async ev => {
  ev.preventDefault();
  const msg = document.getElementById('signup-msg'), btn = form.querySelector('button');
  btn.disabled = true; msg.className = 'hint'; msg.textContent = 'Sending…';
  try {
    const r = await fetch(form.action, {method: 'POST', body: new URLSearchParams(new FormData(form))});
    const d = await r.json();
    msg.textContent = d.message; msg.classList.add(d.ok ? 'ok' : 'err');
    if (d.ok) form.reset();
  } catch (err) {
    msg.textContent = 'Something went wrong. Please try again in a minute.'; msg.classList.add('err');
  }
  btn.disabled = false;
});
document.querySelectorAll('[data-focus-signup]').forEach(a => a.addEventListener('click', ev => {
  ev.preventDefault();
  window.scrollTo({top: 0, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
  setTimeout(() => document.getElementById('signup-email').focus({preventScroll: true}), 300);
}));"""

TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<meta name="theme-color" content="#ffffff">
<title>PyCon CFPs: speak at a Python conference</title>
<meta name="description" content="Every open call for proposals at Python conferences, verified and sorted by deadline. Get an alert when a new one opens.">
<link rel="alternate" type="application/rss+xml" title="Open PyCon CFPs" href="feed.xml">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>🐍</text></svg>">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
:root {
  color-scheme: light;
  --bg: #ffffff; --bg-soft: #f8f9fb; --surface: #ffffff;
  --text: #0f172a; --text-2: #475569; --text-3: #64748b; --text-4: #94a3b8;
  --line: #e9edf3; --line-strong: #d9dfe8;
  --brand: #4f46e5; --brand-hover: #4338ca; --brand-soft: #eef0ff; --brand-ring: rgba(79, 70, 229, .22);
  --urgent: #c2410c; --urgent-soft: #fff4ec;
  --new: #047857; --new-soft: #e8f7f0;
  --r-sm: 8px; --r: 12px; --r-lg: 16px;
  --shadow-sm: 0 1px 2px rgba(15, 23, 42, .04);
  --shadow: 0 1px 2px rgba(15, 23, 42, .04), 0 4px 16px -6px rgba(15, 23, 42, .08);
  --ease: cubic-bezier(.2, .7, .2, 1);
}
*, *::before, *::after { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; scroll-padding-top: 80px; }
body {
  margin: 0; background: var(--bg); color: var(--text);
  font: 15px/1.6 Inter, ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  font-feature-settings: "cv11", "ss01"; -webkit-font-smoothing: antialiased; text-rendering: optimizeLegibility;
}
a { color: inherit; text-decoration: none; }
svg { width: 1em; height: 1em; fill: none; stroke: currentColor; stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; flex: none; }
code { font: 500 .85em ui-monospace, SFMono-Regular, Menlo, monospace; background: var(--bg-soft); border: 1px solid var(--line); padding: 1px 6px; border-radius: 6px; }
.container { width: 100%; max-width: 880px; margin: 0 auto; padding-inline: 24px; }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
.hp { position: absolute; left: -9999px; }
:focus-visible { outline: 2px solid var(--brand); outline-offset: 2px; border-radius: 6px; }

/* Buttons: primary (solid), soft (tinted), ghost (text) */
.btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 8px;
  height: 40px; padding: 0 16px; border-radius: var(--r-sm); border: 1px solid transparent;
  font: 600 14px/1 inherit; font-family: inherit; cursor: pointer; white-space: nowrap;
  transition: background-color .15s var(--ease), color .15s var(--ease), box-shadow .15s var(--ease), transform .15s var(--ease);
}
.btn svg { font-size: 15px; transition: transform .15s var(--ease); }
.btn:hover svg { transform: translateX(2px); }
.btn:active { transform: translateY(1px); }
.btn-primary { background: var(--brand); color: #fff; box-shadow: 0 1px 2px rgba(79, 70, 229, .25), inset 0 1px 0 rgba(255, 255, 255, .12); }
.btn-primary:hover { background: var(--brand-hover); }
.btn-primary:disabled { opacity: .6; cursor: progress; }
.btn-soft { background: var(--brand-soft); color: var(--brand); }
.btn-soft:hover { background: var(--brand); color: #fff; }
.btn-sm { height: 34px; padding: 0 14px; font-size: 13.5px; }
.btn-lg { height: 46px; padding: 0 20px; font-size: 15px; }
.link { color: var(--brand); font-weight: 600; font-size: 14px; }
.link:hover { text-decoration: underline; text-underline-offset: 3px; }

/* Top bar */
.nav { position: sticky; top: 0; z-index: 10; background: rgba(255, 255, 255, .82); backdrop-filter: saturate(180%) blur(12px); -webkit-backdrop-filter: saturate(180%) blur(12px); border-bottom: 1px solid transparent; transition: border-color .2s; }
.nav.scrolled { border-bottom-color: var(--line); }
.nav .container { display: flex; align-items: center; gap: 28px; height: 60px; }
.logo { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 15px; letter-spacing: -.01em; }
.logo-mark { width: 28px; height: 28px; border-radius: 8px; display: grid; place-items: center; background: var(--brand-soft); font-size: 16px; }
.nav-links { display: flex; gap: 22px; margin-left: auto; }
.nav-links a { color: var(--text-3); font-size: 14px; font-weight: 500; transition: color .15s; }
.nav-links a:hover { color: var(--text); }

/* Hero */
.hero { padding: 72px 0 40px; background: linear-gradient(180deg, var(--bg-soft), var(--bg)); border-bottom: 1px solid var(--line); }
.eyebrow { display: inline-flex; align-items: center; gap: 8px; padding: 4px 12px 4px 8px; border-radius: 99px; background: var(--surface); border: 1px solid var(--line); box-shadow: var(--shadow-sm); color: var(--text-2); font-size: 13px; font-weight: 500; margin-bottom: 24px; }
.dot { width: 8px; height: 8px; border-radius: 50%; background: #10b981; box-shadow: 0 0 0 3px rgba(16, 185, 129, .18); }
h1 { font-size: clamp(2.2rem, 5.2vw, 3.4rem); line-height: 1.08; letter-spacing: -.035em; font-weight: 700; margin: 0 0 16px; max-width: 14em; }
h1 span { color: var(--brand); }
.lead { font-size: 1.125rem; color: var(--text-2); margin: 0 0 32px; max-width: 36em; }
.signup { display: flex; gap: 8px; max-width: 440px; }
.signup input[type=email] {
  flex: 1; min-width: 0; height: 46px; padding: 0 14px; font: inherit; font-size: 15px; color: var(--text);
  background: var(--surface); border: 1px solid var(--line-strong); border-radius: var(--r-sm); box-shadow: var(--shadow-sm);
  transition: border-color .15s, box-shadow .15s;
}
.signup input[type=email]::placeholder { color: var(--text-4); }
.signup input[type=email]:hover { border-color: #c5cdd9; }
.signup input[type=email]:focus { outline: none; border-color: var(--brand); box-shadow: 0 0 0 4px var(--brand-ring); }
.signup .btn { height: 46px; padding: 0 20px; }
.hint { color: var(--text-3); font-size: 13px; margin: 12px 0 0; min-height: 1.5em; }
.hint.ok { color: var(--new); font-weight: 500; } .hint.err { color: var(--urgent); font-weight: 500; }

.stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin-top: 48px; }
.stat { background: var(--surface); border: 1px solid var(--line); border-radius: var(--r); padding: 16px 18px; box-shadow: var(--shadow-sm); }
.stat-v { display: block; font-size: 1.6rem; font-weight: 700; letter-spacing: -.02em; line-height: 1.2; font-variant-numeric: tabular-nums; }
.stat-l { color: var(--text-3); font-size: 13px; }
.stat.warn .stat-v { color: var(--urgent); }

/* Section headings */
section { padding: 56px 0 0; }
.section-head { display: flex; align-items: end; justify-content: space-between; gap: 16px; flex-wrap: wrap; margin-bottom: 20px; }
h2.title { font-size: 1.375rem; letter-spacing: -.02em; margin: 0; }
.sub { color: var(--text-3); margin: 4px 0 0; font-size: 14px; }

/* Toolbar */
.toolbar { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-bottom: 8px; }
.tabs { display: inline-flex; padding: 3px; gap: 2px; background: var(--bg-soft); border: 1px solid var(--line); border-radius: 10px; }
.tab { height: 32px; padding: 0 14px; border: 0; background: transparent; border-radius: 7px; font: 500 13.5px inherit; font-family: inherit; color: var(--text-3); cursor: pointer; transition: background-color .15s, color .15s, box-shadow .15s; }
.tab:hover { color: var(--text); }
.tab[aria-pressed=true] { background: var(--surface); color: var(--text); box-shadow: 0 1px 2px rgba(15, 23, 42, .08), 0 0 0 1px var(--line); }
.tab .n { color: var(--text-4); margin-left: 4px; font-variant-numeric: tabular-nums; }
.search { position: relative; flex: 1 1 220px; }
.search svg { position: absolute; left: 12px; top: 50%; transform: translateY(-50%); color: var(--text-4); font-size: 15px; }
.search input {
  width: 100%; height: 40px; padding: 0 12px 0 36px; font: inherit; font-size: 14px; color: var(--text);
  background: var(--surface); border: 1px solid var(--line-strong); border-radius: 10px; transition: border-color .15s, box-shadow .15s;
}
.search input::placeholder { color: var(--text-4); }
.search input:focus { outline: none; border-color: var(--brand); box-shadow: 0 0 0 4px var(--brand-ring); }

/* Groups and cards */
h2.group { display: flex; align-items: center; gap: 10px; font-size: 12px; font-weight: 600; letter-spacing: .06em; text-transform: uppercase; color: var(--text-4); margin: 28px 0 10px; }
h2.group::after { content: ""; flex: 1; height: 1px; background: var(--line); }
h2.group.urgent { color: var(--urgent); }
.card {
  display: grid; grid-template-columns: auto 1fr auto auto; gap: 6px 20px; align-items: center;
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--r); padding: 16px 18px 16px 16px; margin-bottom: 10px;
  box-shadow: var(--shadow-sm); transition: box-shadow .2s var(--ease), border-color .2s var(--ease), transform .2s var(--ease);
}
.card:hover { box-shadow: var(--shadow); border-color: var(--line-strong); transform: translateY(-1px); }
.tile { width: 52px; height: 56px; border-radius: 10px; border: 1px solid var(--line); background: var(--bg-soft); display: flex; flex-direction: column; align-items: center; justify-content: center; line-height: 1; }
.tile-m { font-size: 10.5px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: var(--text-3); }
.tile-d { font-size: 20px; font-weight: 700; margin-top: 4px; font-variant-numeric: tabular-nums; }
.card.urgent .tile { background: var(--urgent-soft); border-color: #fbdcc8; }
.card.urgent .tile-m, .card.urgent .tile-d { color: var(--urgent); }
.info { min-width: 0; }
.card h3 { font-size: 15.5px; font-weight: 600; letter-spacing: -.01em; margin: 0; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.card h3 a:hover { color: var(--brand); }
.meta { display: flex; gap: 4px 16px; flex-wrap: wrap; color: var(--text-3); font-size: 13.5px; margin: 4px 0 0; }
.meta span { display: inline-flex; align-items: center; gap: 6px; }
.meta svg { color: var(--text-4); font-size: 13px; }
.pill { font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 99px; letter-spacing: .01em; }
.pill.new { background: var(--new-soft); color: var(--new); }
.when { display: flex; flex-direction: column; align-items: flex-end; gap: 4px; white-space: nowrap; }
.chip { font-size: 13px; font-weight: 600; padding: 3px 10px; border-radius: 99px; background: var(--bg-soft); color: var(--text-2); border: 1px solid var(--line); font-variant-numeric: tabular-nums; }
.card.urgent .chip { background: var(--urgent-soft); color: var(--urgent); border-color: #fbdcc8; }
.date { color: var(--text-4); font-size: 12px; }
.card.closed { opacity: .5; }
.card.closed:hover { transform: none; box-shadow: var(--shadow-sm); }
.empty { text-align: center; padding: 56px 24px; border: 1px dashed var(--line-strong); border-radius: var(--r); color: var(--text-3); margin-top: 16px; }
.empty strong { display: block; color: var(--text); font-size: 16px; margin-bottom: 4px; }

/* Not-yet-confirmed list */
.pending { margin-top: 24px; border: 1px solid var(--line); border-radius: var(--r); background: var(--bg-soft); }
.pending summary { list-style: none; cursor: pointer; display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 14px 18px; color: var(--text-2); font-size: 14px; font-weight: 500; }
.pending summary::-webkit-details-marker { display: none; }
.pending summary svg { color: var(--text-4); transition: transform .2s var(--ease); }
.pending[open] summary svg { transform: rotate(180deg); }
.pending p { margin: 0 18px 8px; color: var(--text-3); font-size: 13.5px; }
.pending ul { list-style: none; margin: 0; padding: 0 18px 8px; }
.pending li { display: flex; justify-content: space-between; gap: 16px; padding: 10px 0; border-top: 1px solid var(--line); font-size: 14px; }
.pending li a { font-weight: 500; }
.pending li a:hover { color: var(--brand); }
.pending li span { color: var(--text-3); text-align: right; font-size: 13px; }

/* How it works + alert channels */
.steps, .channels { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
.channels { grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); }
.step, .channel { border: 1px solid var(--line); border-radius: var(--r); padding: 20px; background: var(--surface); }
.channel { display: flex; flex-direction: column; transition: border-color .2s, box-shadow .2s; }
.channel:hover { border-color: var(--line-strong); box-shadow: var(--shadow); }
.channel p { flex: 1; }
.icon { width: 36px; height: 36px; border-radius: 10px; display: grid; place-items: center; background: var(--brand-soft); color: var(--brand); font-size: 19px; margin-bottom: 14px; }
.step h3, .channel h3 { font-size: 15px; margin: 0 0 4px; letter-spacing: -.01em; }
.step p, .channel p { color: var(--text-3); font-size: 14px; margin: 0 0 12px; }
.step p { margin: 0; }

footer { margin-top: 72px; border-top: 1px solid var(--line); background: var(--bg-soft); }
footer .container { display: flex; justify-content: space-between; gap: 16px; flex-wrap: wrap; padding-block: 28px; color: var(--text-3); font-size: 13px; }
footer a { color: var(--text-2); font-weight: 500; }
footer a:hover { color: var(--brand); }

@media (max-width: 760px) {
  .nav-links { display: none; }
  .nav .btn { margin-left: auto; }
  .hero { padding: 48px 0 32px; }
  .stats { gap: 8px; margin-top: 36px; grid-template-columns: repeat(2, 1fr); }
  .stat { padding: 12px 14px; }
  .stat-v { font-size: 1.3rem; }
  .steps { grid-template-columns: 1fr; }
  .card { grid-template-columns: auto 1fr; gap: 14px; padding: 16px; }
  .when { grid-column: 1 / -1; flex-direction: row; align-items: center; justify-content: space-between; }
  .card .btn { grid-column: 1 / -1; height: 42px; }
}
@media (max-width: 480px) {
  .container { padding-inline: 16px; }
  .signup { flex-direction: column; }
  .stat-l { font-size: 12px; }
  .stat-v { font-size: 1.15rem; white-space: nowrap; }
  .tabs { width: 100%; } .tab { flex: 1; padding: 0 8px; }
  .pending li { flex-direction: column; gap: 2px; } .pending li span { text-align: left; }
}
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { transition: none !important; scroll-behavior: auto !important; }
}
</style>
</head>
<body id="top">
<header class="nav">
  <div class="container">
    <a class="logo" href="#top"><span class="logo-mark">🐍</span>PyCon CFPs</a>
    <nav class="nav-links" aria-label="Sections">
      <a href="#calls">Open calls</a><a href="#how">How it works</a><a href="#alerts">Alerts</a>
    </nav>
    __NAV_CTA__
  </div>
</header>

<main>
<div class="hero">
  <div class="container">
    <span class="eyebrow"><span class="dot"></span><span>Updated <time id="updated" datetime="__UPDATED_ISO__">__UPDATED__</time></span></span>
    <h1>Speak at a <span>Python</span> conference.</h1>
    <p class="lead">Every open call for proposals in one place, soonest deadline first.
    Each one is checked on the conference's own page, so you only see calls that are really open.</p>
    __HERO_ACTION__
    <div class="stats">
      <div class="stat"><span class="stat-v">__COUNT__</span><span class="stat-l">__COUNT_LABEL__</span></div>
      <div class="stat warn"><span class="stat-v">__WEEK__</span><span class="stat-l">closing this week</span></div>
      <div class="stat"><span class="stat-v" id="next">__NEXT__</span><span class="stat-l">until the next deadline</span></div>
      __SUBSCRIBERS_STAT__
    </div>
  </div>
</div>

<section id="calls" class="container" aria-labelledby="calls-title">
  <div class="section-head">
    <div><h2 class="title" id="calls-title">Open calls</h2><p class="sub">Sorted by closing date, soonest deadline first. <span id="tz">Times are in UTC.</span></p></div>
  </div>
  <div class="toolbar">
    <div class="tabs" role="group" aria-label="Filter by deadline">
      <button class="tab" type="button" data-days="0" aria-pressed="true">All<span class="n"></span></button>
      <button class="tab" type="button" data-days="7" aria-pressed="false">This week<span class="n"></span></button>
      <button class="tab" type="button" data-days="30" aria-pressed="false">This month<span class="n"></span></button>
    </div>
    <label class="search"><span class="sr-only">Search conferences</span>__ICON_SEARCH__<input id="q" type="search" placeholder="Search by name or country"></label>
  </div>
  <div id="list">__CARDS__</div>
  <div class="empty" id="empty" __EMPTY_HIDDEN__><strong>No open calls match</strong><span id="empty-text">No calls are open right now. Check back soon.</span></div>
  __PENDING__
</section>

<section id="how" class="container" aria-labelledby="how-title">
  <div class="section-head"><div><h2 class="title" id="how-title">How it works</h2><p class="sub">Updated automatically every 6 hours.</p></div></div>
  <div class="steps">
    <div class="step"><div class="icon">__ICON_COLLECT__</div><h3>Collect</h3><p>Deadlines come from community-maintained lists of Python conferences.</p></div>
    <div class="step"><div class="icon">__ICON_CHECK__</div><h3>Verify</h3><p>Each conference's CFP page is opened to confirm it's accepting proposals right now.</p></div>
    <div class="step"><div class="icon">__ICON_BELL__</div><h3>Notify</h3><p>You hear about new calls once, plus reminders before deadlines.</p></div>
  </div>
</section>

<section id="alerts" class="container" aria-labelledby="alerts-title">
  <div class="section-head"><div><h2 class="title" id="alerts-title">Never miss a call</h2><p class="sub">Pick whichever way suits you. All free.</p></div></div>
  <div class="channels">__CHANNELS__</div>
</section>
</main>

<footer>
  <div class="container">
    <span>Data from <a href="https://pythondeadlin.es">pythondeadlin.es</a> and <a href="https://github.com/python-organizers/conferences">python-organizers</a></span>
    <span><a href="cfps.json">JSON</a> · <a href="feed.xml">RSS</a> · <a href="cfps.ics">Calendar</a></span>
  </div>
</footer>

<script>
const list = document.getElementById('list');
const cards = [...list.querySelectorAll('.card')];
const q = document.getElementById('q');
const tabs = [...document.querySelectorAll('.tab')];
const empty = document.getElementById('empty'), emptyText = document.getElementById('empty-text');
const DAY = 864e5;
const GROUPS = [[7, 'Closing this week', 'urgent'], [30, 'Closing this month', ''], [Infinity, 'Closing later', '']];
let windowDays = 0;

function timeLeft(ms) {
  if (ms <= 0) return 'Closed';
  const d = Math.floor(ms / DAY), h = Math.floor(ms / 36e5);
  if (d >= 2) return d + ' days left';
  if (h >= 1) return h + (h === 1 ? ' hour left' : ' hours left');
  return 'Under an hour left';
}
function ago(ms) {
  const m = Math.round(ms / 6e4);
  if (m < 2) return 'just now';
  if (m < 60) return m + ' minutes ago';
  const h = Math.round(m / 60);
  return h < 48 ? h + (h === 1 ? ' hour ago' : ' hours ago') : Math.round(h / 24) + ' days ago';
}

// Show dates in the visitor's own time zone, labelled with that zone (e.g. "IST", "GMT+5:30")
// so nobody mistakes it for the conference's zone. Hover shows the UTC time too.
const fmtClose = new Intl.DateTimeFormat([], {weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZoneName: 'short'});
// Zone label for each card: a real abbreviation (IST, PST, CET) if the browser has one,
// otherwise the city from the zone id ("Kolkata time") instead of a bare "GMT+5:30".
function closeLabel(d) {
  const parts = fmtClose.formatToParts(d);
  const tz = parts.find(x => x.type === 'timeZoneName');
  let when = parts.filter(x => x.type !== 'timeZoneName').map(x => x.value).join('').trim();
  if (tz && /^[A-Z]{2,5}$/.test(tz.value)) return when + ' ' + tz.value;
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || '';
  const city = zone.includes('/') ? zone.split('/').pop().replace(/_/g, ' ').replace('Calcutta', 'Kolkata') : '';
  return city ? when + ' ' + city + ' time' : when + (tz ? ' ' + tz.value : '');
}
const fmtUtc = new Intl.DateTimeFormat([], {weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'UTC', timeZoneName: 'short'});
const fmtMonth = new Intl.DateTimeFormat([], {month: 'short'});
{
  // Name the visitor's zone in full once, e.g. "India Standard Time (Asia/Kolkata)".
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const long = new Intl.DateTimeFormat([], {timeZoneName: 'long'}).formatToParts(new Date())
    .find(x => x.type === 'timeZoneName');
  document.getElementById('tz').textContent = 'Times are in your time zone: '
    + (long && zone ? long.value + ' (' + zone + ')' : zone || 'local time') + '.';
}
for (const card of cards) {
  const d = new Date(card.dataset.deadline);
  const t = card.querySelector('.date time');
  t.textContent = closeLabel(d);
  t.title = fmtUtc.format(d);
  card.querySelector('.tile-m').textContent = fmtMonth.format(d);
  card.querySelector('.tile-d').textContent = d.getDate();
}

function render() {
  const now = Date.now(), term = q.value.trim().toLowerCase();
  list.querySelectorAll('h2.group').forEach(h => h.remove());
  const counts = {0: 0, 7: 0, 30: 0};
  let last = null, shown = 0;
  for (const card of cards) {
    const ms = new Date(card.dataset.deadline) - now;
    const open = ms > 0;
    if (open) { counts[0]++; if (ms <= 7 * DAY) counts[7]++; if (ms <= 30 * DAY) counts[30]++; }
    card.querySelector('.chip').textContent = timeLeft(ms);
    card.classList.toggle('urgent', open && ms <= 7 * DAY);
    card.classList.toggle('closed', !open);
    card.hidden = (term && !card.dataset.search.includes(term)) || (windowDays && ms > windowDays * DAY);
    if (card.hidden) continue;
    shown++;
    const group = GROUPS.find(([days]) => ms <= days * DAY);
    if (group !== last) {
      const h = document.createElement('h2');
      h.className = 'group ' + group[2]; h.textContent = group[1];
      card.before(h); last = group;
    }
  }
  tabs.forEach(t => { t.querySelector('.n').textContent = counts[t.dataset.days]; });
  empty.hidden = shown > 0;
  emptyText.textContent = cards.length === 0 ? 'No calls are open right now. Check back soon.'
    : term ? `Nothing matches “${q.value.trim()}”. Try a different name or country.`
    : 'No calls close in this period. Try “All”.';
  const next = cards.map(c => new Date(c.dataset.deadline) - now).find(ms => ms > 0);
  document.getElementById('next').textContent = next ? timeLeft(next).replace(' left', '') : '—';
  const upd = document.getElementById('updated');
  upd.textContent = ago(now - new Date(upd.dateTime));
}

tabs.forEach(t => t.addEventListener('click', () => {
  windowDays = +t.dataset.days;
  tabs.forEach(x => x.setAttribute('aria-pressed', x === t));
  render();
}));
q.addEventListener('input', render);
const nav = document.querySelector('.nav');
addEventListener('scroll', () => nav.classList.toggle('scrolled', scrollY > 8), {passive: true});
render();
setInterval(render, 60000);
__SIGNUP_JS__
</script>
</body>
</html>
"""


def render_subscription(signup_url: str) -> str:
    """subscription.html: where confirm/unsubscribe links in emails land.

    It calls the Apps Script backend in the background (format=json). Opening the Apps Script
    URL directly fails for people signed in to several Google accounts (Google rewrites it to
    /macros/u/N/... and shows "Sorry, unable to open the file").
    """
    return SUBSCRIPTION_TEMPLATE.replace("__SIGNUP_URL__", json.dumps(signup_url))


SUBSCRIPTION_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>PyCon CFP alerts</title>
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>🐍</text></svg>">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&display=swap" rel="stylesheet">
<style>
:root { color-scheme: light; --bg: #f8f9fb; --text: #0f172a; --text-2: #475569; --line: #e9edf3; --brand: #4f46e5; --brand-hover: #4338ca; }
body { margin: 0; background: var(--bg); color: var(--text); font: 15px/1.6 Inter, -apple-system, "Segoe UI", Roboto, sans-serif; -webkit-font-smoothing: antialiased; }
.wrap { min-height: 100vh; display: grid; place-items: center; padding: 24px 16px; box-sizing: border-box; }
.card { width: 100%; max-width: 440px; background: #fff; border: 1px solid var(--line); border-radius: 16px; padding: 36px 32px; box-sizing: border-box;
  box-shadow: 0 1px 2px rgba(15,23,42,.04), 0 8px 24px -12px rgba(15,23,42,.12); }
.logo { font-weight: 700; font-size: 14px; color: var(--text-2); margin-bottom: 28px; }
.icon { width: 44px; height: 44px; border-radius: 12px; display: grid; place-items: center; margin-bottom: 18px; background: #eef0ff; color: var(--brand); }
.icon.ok { background: #e8f7f0; color: #047857; } .icon.warn { background: #fff4ec; color: #c2410c; }
.icon svg { width: 22px; height: 22px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.icon.busy svg { animation: spin 1s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .icon.busy svg { animation: none; } }
h1 { font-size: 24px; letter-spacing: -.02em; line-height: 1.25; margin: 0 0 8px; }
p { color: var(--text-2); margin: 0; }
.btn { display: inline-block; margin-top: 28px; background: var(--brand); color: #fff; font-weight: 600; font-size: 14px; padding: 12px 18px; border-radius: 8px; text-decoration: none; }
.btn:hover { background: var(--brand-hover); }
</style>
</head>
<body>
<main class="wrap"><div class="card" role="status" aria-live="polite">
  <div class="logo">🐍&nbsp; PyCon CFPs</div>
  <div class="icon busy" id="icon"><svg viewBox="0 0 20 20" id="glyph"><path d="M10 3a7 7 0 1 0 7 7"/></svg></div>
  <h1 id="title">One moment…</h1>
  <p id="msg">Updating your subscription.</p>
  <a class="btn" href="./">Browse open calls &rarr;</a>
</div></main>
<script>
const SIGNUP_URL = __SIGNUP_URL__;
const GLYPHS = {ok: '<path d="m6.5 10.5 2.5 2.5 5-5.5"/>', warn: '<path d="M10 6.5v4.5M10 13.8v.2"/>',
  info: '<path d="M5 13.5V9a5 5 0 0 1 10 0v4.5l1.5 1.5h-13L5 13.5ZM8.2 17a2 2 0 0 0 3.6 0"/>'};
function show(title, message, tone) {
  document.getElementById('title').textContent = title;
  document.getElementById('msg').textContent = message;
  document.title = title + ' · PyCon CFP alerts';
  const icon = document.getElementById('icon');
  icon.className = 'icon ' + (GLYPHS[tone] ? tone : 'info');
  document.getElementById('glyph').innerHTML = GLYPHS[tone] || GLYPHS.info;
}
(async () => {
  const p = new URLSearchParams(location.search);
  if (!SIGNUP_URL || !p.get('action') || !p.get('email') || !p.get('token')) {
    return show('Link not valid', 'Please sign up again on the website.', 'warn');
  }
  const q = new URLSearchParams({action: p.get('action'), email: p.get('email'), token: p.get('token'), format: 'json'});
  try {
    // credentials: 'omit' keeps the visitor's Google login out of it, so multiple accounts don't matter.
    const r = await fetch(SIGNUP_URL + '?' + q, {credentials: 'omit'});
    const d = await r.json();
    show(d.title, d.message, d.tone);
  } catch (err) {
    show('Something went wrong', 'Please try the link again in a minute.', 'warn');
  }
})();
</script>
</body>
</html>
"""

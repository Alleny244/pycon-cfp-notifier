"""The website's main page: one clean card per open CFP, soonest deadline first."""
from __future__ import annotations

import html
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


def _card(c: Cfp, now: datetime, is_new: bool) -> str:
    dl = c.deadline.astimezone(timezone.utc)
    meta = " · ".join(x for x in (e(c.place), event_dates(c.start, c.end)) if x)
    new = '<span class="pill new">New</span>' if is_new else ""
    submit = c.cfp_url or c.website
    return f"""
<article class="card" data-deadline="{dl.isoformat()}" data-search="{e((c.name + ' ' + c.place).lower())}">
  <div class="info">
    <h3><a href="{e(c.website or submit)}" target="_blank" rel="noopener">{e(c.name)} {c.year}</a>{new}</h3>
    <p class="meta">{meta}</p>
  </div>
  <div class="when">
    <span class="left">{time_left(c.deadline, now)}</span>
    <span class="date">Closes <time datetime="{dl.isoformat()}">{dl:%a %d %b, %H:%M} UTC</time></span>
  </div>
  <a class="btn" href="{e(submit)}" target="_blank" rel="noopener">Submit a talk <span aria-hidden="true">→</span></a>
</article>"""


def render(cfps: list[Cfp], checks: dict[str, Check], state: dict, now: datetime,
           ntfy_topic: str = "", ntfy_server: str = "https://ntfy.sh", signup_url: str = "") -> str:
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

    # Cards, with a heading for each deadline group (the script keeps these current).
    parts, last = [], None
    for c in confirmed:
        g = _group(c, now)
        if g is not last:
            parts.append(f'<h2 class="group {g[2]}">{g[1]}</h2>')
            last = g
        parts.append(_card(c, now, is_new(c)))
    cards = "".join(parts) or '<p class="empty">No open calls right now. Check back soon!</p>'

    pending_html = ""
    if pending:
        items = "".join(
            f'<li><a href="{e(c.link)}" target="_blank" rel="noopener">{e(c.name)} {c.year}</a>'
            f'<span>{e(checks[c.key].reason)}</span></li>' for c in pending)
        n = len(pending)
        pending_html = f"""
<details class="pending">
  <summary>{n} more conference{'s' * (n != 1)} listed but not confirmed open yet</summary>
  <p>These appear in conference lists, but their page doesn't say the call is open yet. We check again every 6 hours.</p>
  <ul>{items}</ul>
</details>"""

    signup = ""
    if signup_url:
        signup = f"""
<form id="signup" class="signup" action="{e(signup_url)}" method="post">
  <input type="email" name="email" required placeholder="Your email" aria-label="Your email" autocomplete="email">
  <input type="text" name="website" tabindex="-1" autocomplete="off" class="hp" aria-hidden="true">
  <button type="submit">Get alerts</button>
</form>
<p id="signup-msg" class="signup-msg" role="status" aria-live="polite">Free. One email when a call opens, plus deadline reminders.</p>"""

    links = ['<a href="feed.xml">RSS</a>', '<a href="cfps.ics">Calendar</a>']
    if ntfy_topic:
        links.append(f'<a href="{e(ntfy_server.rstrip("/") + "/" + ntfy_topic)}" '
                     f'title="Subscribe to topic {e(ntfy_topic)} in the free ntfy app">Phone alerts</a>')

    count = len(confirmed)
    return (TEMPLATE
            .replace("__COUNT__", f"{count} call{'s' * (count != 1)} for proposals")
            .replace("__SIGNUP__", signup)
            .replace("__CARDS__", cards)
            .replace("__PENDING__", pending_html)
            .replace("__LINKS__", " · ".join(links))
            .replace("__UPDATED__", f'<time datetime="{now.isoformat()}">{now:%d %b %Y, %H:%M} UTC</time>')
            .replace("__SIGNUP_JS__", SIGNUP_JS if signup_url else ""))


SIGNUP_JS = """
const form = document.getElementById('signup');
form.addEventListener('submit', async ev => {
  ev.preventDefault();
  const msg = document.getElementById('signup-msg'), btn = form.querySelector('button');
  btn.disabled = true; msg.className = 'signup-msg'; msg.textContent = 'Sending…';
  try {
    const r = await fetch(form.action, {method: 'POST', body: new URLSearchParams(new FormData(form))});
    const d = await r.json();
    msg.textContent = d.message; msg.classList.add(d.ok ? 'ok' : 'err');
    if (d.ok) form.reset();
  } catch (err) {
    msg.textContent = 'Something went wrong. Please try again in a minute.'; msg.classList.add('err');
  }
  btn.disabled = false;
});"""

TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Open PyCon CFPs: speak at a Python conference</title>
<meta name="description" content="Every open call for proposals at Python conferences, soonest deadline first.">
<link rel="alternate" type="application/rss+xml" title="Open PyCon CFPs" href="feed.xml">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>🐍</text></svg>">
<style>
:root {
  --bg: #f6f7f9; --card: #ffffff; --text: #14161a; --soft: #5f6672; --faint: #8a909a;
  --line: #e6e8ec; --brand: #2563eb; --brand-ink: #ffffff; --brand-soft: #eaf1ff;
  --urgent: #c2410c; --urgent-soft: #fff1e8; --new: #047857; --new-soft: #e6f6ef;
  --radius: 14px; --shadow: 0 1px 2px rgba(16,24,40,.04), 0 1px 3px rgba(16,24,40,.06);
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0e1013; --card: #171a1f; --text: #eef0f3; --soft: #a3a9b3; --faint: #737a85;
    --line: #262a31; --brand: #6ea0ff; --brand-ink: #0b1220; --brand-soft: #18233a;
    --urgent: #ff9a5c; --urgent-soft: #2c1a10; --new: #4ade9b; --new-soft: #10291f;
    --shadow: none;
  }
}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body {
  margin: 0; background: var(--bg); color: var(--text);
  font: 16px/1.55 ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  -webkit-font-smoothing: antialiased;
}
a { color: inherit; }
.wrap { max-width: 760px; margin: 0 auto; padding-inline: 20px; }

/* Hero */
header { padding-block: 72px 8px; }
.brand { font-weight: 600; color: var(--soft); font-size: .95rem; margin: 0 0 20px; }
h1 { font-size: clamp(2rem, 5vw, 2.75rem); line-height: 1.1; letter-spacing: -.02em; margin: 0 0 12px; }
.lead { color: var(--soft); font-size: 1.125rem; margin: 0 0 28px; max-width: 34em; }
.lead strong { color: var(--text); font-weight: 600; }

/* Signup */
.signup { display: flex; gap: 8px; max-width: 460px; }
.signup input[type=email] {
  flex: 1; min-width: 0; padding: 12px 14px; font: inherit; color: var(--text);
  background: var(--card); border: 1px solid var(--line); border-radius: 10px;
}
.signup input[type=email]:focus { outline: 2px solid var(--brand); outline-offset: 1px; border-color: transparent; }
.signup button {
  padding: 12px 18px; font: inherit; font-weight: 600; border: 0; border-radius: 10px;
  background: var(--brand); color: var(--brand-ink); cursor: pointer; white-space: nowrap;
}
.signup button:disabled { opacity: .6; cursor: wait; }
.hp { position: absolute; left: -9999px; }
.signup-msg { color: var(--faint); font-size: .875rem; margin: 10px 0 0; min-height: 1.4em; }
.signup-msg.ok { color: var(--new); } .signup-msg.err { color: var(--urgent); }

/* Search */
.search {
  width: 100%; padding: 11px 14px 11px 40px; font: inherit; color: var(--text); margin: 40px 0 4px;
  background: var(--card) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' fill='none' stroke='%238a909a' stroke-width='2' stroke-linecap='round'%3E%3Ccircle cx='7' cy='7' r='5'/%3E%3Cpath d='m11 11 3.5 3.5'/%3E%3C/svg%3E") no-repeat 14px center;
  border: 1px solid var(--line); border-radius: 10px;
}
.search:focus { outline: 2px solid var(--brand); outline-offset: 1px; border-color: transparent; }

/* Groups and cards */
h2.group {
  font-size: .8rem; font-weight: 600; letter-spacing: .06em; text-transform: uppercase;
  color: var(--faint); margin: 36px 0 12px;
}
h2.group.urgent { color: var(--urgent); }
.card {
  display: grid; grid-template-columns: 1fr auto auto; gap: 8px 24px; align-items: center;
  background: var(--card); border: 1px solid var(--line); border-radius: var(--radius);
  padding: 18px 20px; margin-bottom: 10px; box-shadow: var(--shadow);
  transition: border-color .15s, transform .15s;
}
.card:hover { border-color: color-mix(in srgb, var(--brand) 35%, var(--line)); }
.card h3 { font-size: 1.075rem; margin: 0; letter-spacing: -.005em; }
.card h3 a { text-decoration: none; }
.card h3 a:hover { text-decoration: underline; text-underline-offset: 3px; }
.meta { color: var(--soft); font-size: .9rem; margin: 2px 0 0; }
.pill { font-size: .7rem; font-weight: 600; padding: 2px 8px; border-radius: 99px; margin-left: 8px; vertical-align: 2px; }
.pill.new { background: var(--new-soft); color: var(--new); }
.when { text-align: right; white-space: nowrap; }
.left { display: block; font-weight: 600; font-variant-numeric: tabular-nums; }
.date { display: block; color: var(--faint); font-size: .8rem; }
.card.urgent .left { color: var(--urgent); }
.btn {
  display: inline-block; padding: 9px 14px; border-radius: 10px; font-weight: 600; font-size: .9rem;
  text-decoration: none; background: var(--brand-soft); color: var(--brand); white-space: nowrap;
}
.btn:hover { background: var(--brand); color: var(--brand-ink); }
.card.closed { opacity: .45; }
.empty { color: var(--soft); text-align: center; padding: 48px 0; }

/* Not-yet-confirmed list */
.pending { margin: 40px 0 0; color: var(--soft); font-size: .9rem; }
.pending summary { cursor: pointer; }
.pending p { margin: 10px 0; }
.pending ul { list-style: none; padding: 0; margin: 0; }
.pending li { padding: 8px 0; border-top: 1px solid var(--line); display: flex; justify-content: space-between; gap: 16px; }
.pending li span { color: var(--faint); text-align: right; }

footer { color: var(--faint); font-size: .85rem; padding-block: 48px 56px; }
footer p { margin: 4px 0; }
footer a { color: var(--soft); }

@media (max-width: 640px) {
  header { padding-block: 40px 0; }
  .card { grid-template-columns: 1fr; gap: 10px; padding: 16px; }
  .when { text-align: left; }
  .btn { text-align: center; padding: 11px 14px; }
  .signup { flex-direction: column; }
}
</style>
</head>
<body>
<header class="wrap">
  <p class="brand">🐍 PyCon CFPs</p>
  <h1>Speak at a Python conference</h1>
  <p class="lead"><strong>__COUNT__</strong> open right now, soonest deadline first.
  Each one is checked on the conference's own page.</p>
  __SIGNUP__
</header>

<main class="wrap">
  <input class="search" id="q" type="search" placeholder="Search by name or country" aria-label="Search conferences">
  <div id="list">__CARDS__</div>
  __PENDING__
</main>

<footer class="wrap">
  <p>Follow along: __LINKS__</p>
  <p>Updated __UPDATED__ · Data from <a href="https://pythondeadlin.es">pythondeadlin.es</a>
  and <a href="https://github.com/python-organizers/conferences">python-organizers</a></p>
</footer>

<script>
const list = document.getElementById('list');
const cards = [...list.querySelectorAll('.card')];
const q = document.getElementById('q');
const DAY = 864e5;
const GROUPS = [[7, 'Closing this week', 'urgent'], [30, 'Closing this month', ''], [Infinity, 'Closing later', '']];
const fmtDate = new Intl.DateTimeFormat([], {weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});

function timeLeft(ms) {
  if (ms <= 0) return 'Closed';
  const d = Math.floor(ms / DAY), h = Math.floor(ms / 36e5);
  if (d >= 2) return d + ' days left';
  if (h >= 1) return h + (h === 1 ? ' hour left' : ' hours left');
  return 'Under an hour left';
}

function render() {
  const now = Date.now(), term = q.value.trim().toLowerCase();
  list.querySelectorAll('h2.group').forEach(h => h.remove());
  let last = null;
  for (const card of cards) {
    const ms = new Date(card.dataset.deadline) - now;
    const group = GROUPS.find(([days]) => ms <= days * DAY);
    card.querySelector('.left').textContent = timeLeft(ms);
    card.classList.toggle('urgent', ms > 0 && ms <= 7 * DAY);
    card.classList.toggle('closed', ms <= 0);
    card.hidden = term !== '' && !card.dataset.search.includes(term);
    if (!card.hidden && group !== last) {
      const h = document.createElement('h2');
      h.className = 'group ' + group[2]; h.textContent = group[1];
      card.before(h); last = group;
    }
  }
}

document.querySelectorAll('.card time').forEach(t => { t.textContent = fmtDate.format(new Date(t.dateTime)); });
q.addEventListener('input', render);
render();
setInterval(render, 60000);
__SIGNUP_JS__
</script>
</body>
</html>
"""

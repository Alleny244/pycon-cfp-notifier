"""Build the static website (GitHub Pages): dashboard, RSS feed, iCal calendar and JSON."""
from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path

from .sources import Cfp
from .verify import OPEN, Check

e = html.escape


def _first_seen(c: Cfp, state: dict, now: datetime) -> datetime:
    v = state.get("cfps", {}).get(c.key, {}).get("first_seen")
    return datetime.fromisoformat(v) if v else now


def _rows(cfps: list[Cfp], state: dict, now: datetime, checks: dict[str, Check] | None = None) -> str:
    rows = []
    for c in cfps:
        new = c.key in state.get("cfps", {}) and (now - _first_seen(c, state, now)).days < 7
        badge = '<span class="badge new">new</span>' if new else ""
        dl = c.deadline.astimezone(timezone.utc)
        rows.append(
            f'<tr data-search="{e((c.name + " " + c.place).lower())}" data-deadline="{dl.isoformat()}" '
            f'data-added="{_first_seen(c, state, now).isoformat()}">'
            f'<td><a href="{e(c.link)}" target="_blank" rel="noopener"><b>{e(c.name)} {c.year}</b></a>{badge}'
            f'<div class="muted">{e(c.place)}{" · " + e(c.start) if c.start else ""}</div></td>'
            f'<td><time datetime="{dl.isoformat()}">{dl:%d %b %Y %H:%M} UTC</time></td>'
            f'<td class="left" data-deadline="{dl.isoformat()}"></td>'
            + (f'<td class="muted">{e(checks[c.key].reason)}</td>' if checks else
               f'<td>{"<a href=" + chr(34) + e(c.cfp_url) + chr(34) + " target=_blank rel=noopener>Submit →</a>" if c.cfp_url else ""}</td>')
            + "</tr>"
        )
    return "\n".join(rows)


SIGNUP_FORM = """<section class="signup"><h2>📬 Get an email when a PyCon CFP opens</h2>
<p class="muted">Only CFPs confirmed open on their own page, plus reminders 7 days and 1 day before each deadline.
Free, no spam, unsubscribe with one click.</p>
<form id="signup" action="{url}" method="post">
<input type="email" name="email" required placeholder="you@example.com" aria-label="Email address" autocomplete="email">
<input type="text" name="website" tabindex="-1" autocomplete="off" class="hp" aria-hidden="true">
<button type="submit">Subscribe</button>
</form><p id="signup-msg" role="status" aria-live="polite"></p></section>"""

SIGNUP_JS = """
const form=document.getElementById('signup');
if(form){form.addEventListener('submit',async ev=>{
  ev.preventDefault();const msg=document.getElementById('signup-msg'),btn=form.querySelector('button');
  btn.disabled=true;msg.className='';msg.textContent='Sending…';
  try{
    const r=await fetch(form.action,{method:'POST',body:new URLSearchParams(new FormData(form))});
    const d=await r.json();msg.textContent=d.message;msg.className=d.ok?'ok':'err';if(d.ok)form.reset();
  }catch(e){msg.textContent='Something went wrong. Please try again in a minute.';msg.className='err'}
  btn.disabled=false;
})}"""


def render_index(cfps: list[Cfp], checks: dict[str, Check], state: dict, now: datetime,
                 ntfy_topic: str, ntfy_server: str, signup_url: str = "") -> str:
    signup = SIGNUP_FORM.format(url=e(signup_url)) if signup_url else ""
    cfps = sorted(cfps, key=lambda c: c.deadline)  # soonest closing first
    confirmed = [c for c in cfps if checks[c.key].status == OPEN]
    pending = [c for c in cfps if checks[c.key].status != OPEN]
    table = _rows(confirmed, state, now) or '<tr><td colspan="4">No confirmed open CFPs right now.</td></tr>'
    pending_html = ""
    if pending:
        pending_html = (
            "<h2>Listed, but not confirmed open</h2>"
            '<p class="muted">These appear in the conference lists, but their CFP page doesn\'t say it is '
            "accepting proposals yet (or couldn't be read). They're checked again every 6 hours and announced "
            "only once confirmed.</p>"
            "<table><thead><tr><th>Conference</th><th>Listed deadline</th><th>Time left</th><th>Why</th></tr></thead>"
            f"<tbody>{_rows(pending, state, now, checks)}</tbody></table>"
        )
    ntfy = ""
    if ntfy_topic:
        url = f"{ntfy_server.rstrip('/')}/{ntfy_topic}"
        ntfy = (
            f'<li><b>Phone push</b> — install the free <a href="https://ntfy.sh">ntfy</a> app and subscribe to '
            f'topic <code>{e(ntfy_topic)}</code> (or open <a href="{e(url)}">{e(url)}</a>).</li>'
        )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Open PyCon CFPs</title>
<link rel="alternate" type="application/rss+xml" title="Open PyCon CFPs" href="feed.xml">
<style>
:root{{--bg:#fbfaf7;--fg:#1d1d1b;--muted:#6b6a64;--line:#e4e1d8;--accent:#2f6b4f;--warn:#b4471c}}
@media (prefers-color-scheme:dark){{:root{{--bg:#151614;--fg:#ecebe6;--muted:#9a998f;--line:#2c2d29;--accent:#7cc39c;--warn:#f08a5d}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}}
main{{max-width:980px;margin:0 auto;padding:40px 20px}}h1{{font-size:2rem;margin:0 0 4px}}h2{{font-size:1.2rem;margin:40px 0 4px}}
a{{color:var(--accent)}}.muted{{color:var(--muted);font-size:.875rem}}
.controls{{display:flex;gap:8px;margin:20px 0 8px;flex-wrap:wrap}}
input,select{{padding:10px 12px;font:inherit;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:inherit}}
input{{flex:1 1 240px}}
tr.group td{{padding:20px 8px 6px;font-size:.8rem;font-weight:600;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);border-bottom:2px solid var(--line)}}
tr.group.urgent td{{color:var(--warn)}}tr.gone{{opacity:.45}}
table{{width:100%;border-collapse:collapse}}th,td{{text-align:left;padding:12px 8px;border-bottom:1px solid var(--line);vertical-align:top}}
th{{font-size:.75rem;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}}
td.left{{font-variant-numeric:tabular-nums;white-space:nowrap}}td.left.soon{{color:var(--warn);font-weight:600}}
.badge{{font-size:.7rem;padding:2px 6px;border-radius:99px;margin-left:6px;vertical-align:2px}}.new{{background:var(--accent);color:var(--bg)}}
section{{margin-top:40px;padding:20px;border:1px solid var(--line);border-radius:12px}}section h2{{margin-top:0;font-size:1.1rem}}
.signup{{margin:24px 0 8px}}.signup p{{margin:4px 0 12px}}#signup{{display:flex;gap:8px;flex-wrap:wrap}}
#signup input[type=email]{{flex:1 1 240px}}.hp{{position:absolute;left:-9999px}}
button{{padding:10px 18px;font:inherit;font-weight:600;border:0;border-radius:8px;background:var(--accent);color:var(--bg);cursor:pointer}}
button:disabled{{opacity:.6;cursor:wait}}#signup-msg{{margin:8px 0 0;min-height:1.5em}}#signup-msg.ok{{color:var(--accent)}}#signup-msg.err{{color:var(--warn)}}
@media (max-width:640px){{th:nth-child(2),td:nth-child(2){{display:none}}}}
</style></head><body><main>
<h1>🐍 Open PyCon CFPs</h1>
<p class="muted">{len(confirmed)} calls for proposals confirmed open on their own pages · updated {now:%d %b %Y %H:%M} UTC ·
data from <a href="https://pythondeadlin.es">pythondeadlin.es</a> and
<a href="https://github.com/python-organizers/conferences">python-organizers</a></p>
{signup}
<div class="controls">
<input id="q" type="search" placeholder="Filter by name or country…" aria-label="Filter conferences">
<select id="sort" aria-label="Sort order">
<option value="soonest">Closing date: soonest first</option>
<option value="latest">Closing date: latest first</option>
<option value="added">Recently opened</option>
</select></div>
<table><thead><tr><th>Conference</th><th>Closes</th><th>Time left</th><th></th></tr></thead>
<tbody id="rows">{table}</tbody></table>
{pending_html}
<section><h2>Other ways to get notified</h2><ul>
{ntfy}
<li><b>RSS</b> — <a href="feed.xml">feed.xml</a> (works in any feed reader, or forward it to email with a free RSS-to-email service).</li>
<li><b>Calendar</b> — subscribe to <a href="cfps.ics">cfps.ics</a> to see every deadline in Google/Apple Calendar.</li>
<li><b>JSON</b> — <a href="cfps.json">cfps.json</a> for your own scripts.</li>
</ul></section>
</main><script>
const q=document.getElementById('q'),sortSel=document.getElementById('sort'),tbody=document.getElementById('rows');
const mainRows=[...tbody.querySelectorAll('tr[data-search]')],allRows=[...document.querySelectorAll('tr[data-search]')];
const DAY=86400000,GROUPS=[[7,'Closing this week','urgent'],[30,'Closing within 30 days',''],[Infinity,'Closing later','']];
function render(){{
  const v=q.value.toLowerCase(),now=Date.now(),mode=sortSel.value;
  allRows.forEach(r=>r.hidden=!r.dataset.search.includes(v));
  if(!mainRows.length)return;
  const dl=r=>new Date(r.dataset.deadline).getTime(),added=r=>new Date(r.dataset.added).getTime();
  const sorted=[...mainRows].sort(mode==='latest'?(a,b)=>dl(b)-dl(a):mode==='added'?(a,b)=>added(b)-added(a):(a,b)=>dl(a)-dl(b));
  tbody.replaceChildren();
  let last=null;
  for(const r of sorted){{
    r.classList.toggle('gone',dl(r)<=now);
    if(mode==='soonest'&&!r.hidden){{
      const g=GROUPS.find(([d])=>dl(r)-now<=d*DAY);
      if(g!==last){{const h=document.createElement('tr');h.className='group '+g[2];h.innerHTML='<td colspan="4"></td>';
        h.firstChild.textContent=g[1];tbody.append(h);last=g}}
    }}
    tbody.append(r);
  }}
}}
q.addEventListener('input',render);sortSel.addEventListener('change',render);render();setInterval(render,600000);
function tick(){{const now=Date.now();document.querySelectorAll('td.left').forEach(td=>{{
const s=(new Date(td.dataset.deadline)-now)/1000;if(s<=0){{td.textContent='closed';return}}
const d=Math.floor(s/86400),h=Math.floor(s%86400/3600),m=Math.floor(s%3600/60);
td.textContent=d?`${{d}}d ${{h}}h`:`${{h}}h ${{m}}m`;td.classList.toggle('soon',d<7)}})}}
document.querySelectorAll('time').forEach(t=>t.textContent=new Date(t.dateTime).toLocaleString([], {{dateStyle:'medium',timeStyle:'short'}}));
tick();setInterval(tick,60000);{SIGNUP_JS if signup_url else ""}
</script></body></html>
"""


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
          signup_url: str = "") -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.html").write_text(render_index(cfps, checks, state, now, ntfy_topic, ntfy_server, signup_url))
    (out_dir / "feed.xml").write_text(render_rss(cfps, state, now, site_url))
    (out_dir / "cfps.ics").write_text(render_ics(cfps, now), newline="")
    (out_dir / "cfps.json").write_text(json.dumps(
        {"updated": now.isoformat(),
         "cfps": [dict(c.to_dict(), status=checks[c.key].status, status_reason=checks[c.key].reason) for c in cfps]},
        indent=2) + "\n")

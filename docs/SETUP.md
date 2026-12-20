# Setup guide

Get notified when a Python conference opens its Call for Proposals, plus reminders
7 days and 1 day before each deadline. **Runs entirely on free services; no server needed.**

| Piece | Free service |
|---|---|
| Scheduler (checks every 6 h) | GitHub Actions cron |
| Website: open CFPs, RSS, iCal, JSON | GitHub Pages |
| Email | Gmail SMTP with an App Password (~500 emails/day) |
| Email signup form | Google Apps Script + a private Google Sheet |
| Phone push | [ntfy.sh](https://ntfy.sh) (no account needed) |
| Chat (optional) | Telegram bot |
| Data | [pythondeadlin.es](https://pythondeadlin.es) + [python-organizers/conferences](https://github.com/python-organizers/conferences) |
| Storage | `data/state.json`, committed back to the repo |

## How it works

```
GitHub Actions (every 6h)
  └─ python -m cfp_notifier
       1. download CFP data from both sources, merge duplicates
       2. VERIFY: open each CFP page and check it is really accepting proposals
            ✅ open      → can be announced
            ❌ not open  → closed, or "opens on <future date>": held back
            ❓ unknown   → page unreadable / no clear signal: held back
          held CFPs are re-checked every run and announced once confirmed
       3. compare the confirmed ones with data/state.json:
            new CFP with a future deadline → "🎉 New CFP open"
            deadline moved later           → "⏳ Deadline extended"
            ≤ 7 days / ≤ 1 day left        → reminder (each sent once)
       4. send ONE digest to every configured channel
       5. save state.json, build the website → GitHub Pages
```

**Nothing is sent unless the CFP's own page confirms it is open.** The lists alone
aren't trusted: for example, PyCon Russia 2027 is listed with a future deadline, but its
page says proposals are accepted only from 1 February, so it's held back until then.
Reminders are verified too, so a CFP that closed early gets no "closing soon" alert.

How a page is judged (`cfp_notifier/verify.py`):
- **Sessionize / Pretalx:** their fixed wording ("open, 27 days left", "proposals are
  closed", …) is read directly. These are reliable.
- **Other sites:** phrases like "call for proposals open", "submit your proposal",
  "CFP is closed", "CFP opens on 1 Feb 2027". "Closed" always wins over "open".
- Pages that can't be read, aren't in English, or say nothing clear are **held**, never
  sent. They're listed on the website under "Listed, but not confirmed open" with the reason.

The very first run sends one digest of every CFP that is confirmed open at that moment.

## Setup (about 10 minutes)

1. **Create a public GitHub repo** and push this folder to its `main` branch.
   Public repos get unlimited Actions minutes and free Pages.
2. **Turn on Pages:** *Settings → Pages → Build and deployment → Source: GitHub Actions*.
3. **Add your settings** under *Settings → Secrets and variables → Actions*:

   | Name | Kind | Value |
   |---|---|---|
   | `SMTP_USER` | secret | your Gmail address |
   | `SMTP_PASSWORD` | secret | a Gmail [App Password](https://myaccount.google.com/apppasswords) (needs 2-Step Verification) |
   | `EMAIL_TO` | secret | comma-separated recipients (sent as Bcc) |
   | `EMAIL_FROM` | variable | optional, e.g. `PyCon CFP Alerts <you@gmail.com>` |
   | `NTFY_TOPIC` | variable | a hard-to-guess name, e.g. `pycon-cfps-x7k2q` |
   | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | secrets | optional |

   Each channel you leave out is simply skipped.
4. **Run it once:** *Actions → Check PyCon CFPs → Run workflow*. Your site will be at
   `https://<user>.github.io/<repo>/`.

## Email signup form (optional, free)

Visitors enter their email on the website, get a confirmation email, click it, and from
then on receive every alert. Each alert has a personal one-click unsubscribe link.
Emails are stored only in **your private Google Sheet**, never in the public repo.

```
website form ──POST──▶ Apps Script ──▶ Google Sheet (pending)
                            └──▶ confirmation email ──click──▶ Sheet: confirmed
GitHub Action ──GET ?action=list&key=…──▶ confirmed emails + unsubscribe links
             └──▶ one email per subscriber (Gmail SMTP)
```

**Automatic setup (recommended):** one command does everything below, including the
GitHub settings. You only sign in to Google, click *Allow* once, and sign in to GitHub.
Needs Node.js and the GitHub CLI (`gh`).

```bash
python scripts/setup_signup.py
```

Run it again whenever `apps-script/Code.gs` changes: it updates the same script and keeps
the same URL. Its keys are kept in `.signup/` (git-ignored, keep it private).

Manual setup (one time, ~5 minutes):
1. Create a new Google Sheet (any name). Open **Extensions → Apps Script**.
2. Replace the editor's contents with [`apps-script/Code.gs`](../apps-script/Code.gs) and save.
3. Pick `setup` in the function menu and click **Run**. Approve the permissions
   (Google warns that the app is unverified, because it's your own script:
   *Advanced → Go to project*). The log shows a **LIST_KEY**: copy it.
4. **Deploy → New deployment →** type *Web app*, *Execute as: Me*,
   *Who has access: Anyone* → **Deploy**. Copy the URL ending in `/exec`.
5. In Apps Script, under **Project Settings → Script properties**, add:
   `WEBAPP_URL` = the `/exec` URL, and `SITE_URL` = your GitHub Pages URL.
6. In GitHub, add the variable `SIGNUP_URL` = the `/exec` URL and the secret
   `SUBSCRIBERS_KEY` = the LIST_KEY. The form appears on the site after the next run.

Protection built in: double opt-in, a hidden anti-bot field, at most one confirmation
email per address per 24 h, and at most 50 confirmation emails a day.
Limits: Apps Script sends ~100 confirmation emails/day and Gmail ~500 alert emails/day,
so this suits up to a few hundred subscribers. If you change `Code.gs` later, use
**Deploy → Manage deployments → Edit → New version** to keep the same URL.

### Subscriber stats (only you)
- **In the Sheet:** open your private "PyCon CFP subscribers" Sheet → **Stats** tab: active
  subscribers, pending, unsubscribed, signups over the last 7/30 days. Updates live.
- **In the terminal:** `python scripts/stats.py` (uses the private key in `.signup/`).

### Website visitor stats (only you)
GitHub Pages doesn't count visitors, so the site can use [GoatCounter](https://www.goatcounter.com)
(free for non-commercial use, no cookies, private dashboard):
1. Sign up at goatcounter.com and pick a code, e.g. `pyconcfps` → dashboard at `https://pyconcfps.goatcounter.com`.
2. In GitHub add the variable `GOATCOUNTER_CODE` = that code, then run the workflow.

### Other ways people can subscribe (still free)
- **Push:** they install the ntfy app and subscribe to your topic (shown on the site).
- **RSS:** `feed.xml`; any free RSS-to-email service turns it into emails.
- **Calendar:** subscribe to `cfps.ics` in Google or Apple Calendar.
- **Email, added by you:** put their address in the `EMAIL_TO` secret (no unsubscribe link).

The ntfy topic is public: anyone who knows the name can read it. That's fine
here, because the alerts only contain public conference data.

## Run locally

```bash
pip install -r requirements-dev.txt
pytest
python -m cfp_notifier --dry-run          # print what would be sent; changes nothing
cp .env.example .env                      # fill in, then:
python -m cfp_notifier --state /tmp/state.json --site /tmp/site
```

Without a `--state` path, a local run updates `data/state.json`, so the next GitHub run
won't re-send those alerts.

## Notes
- If every channel fails, the state file is not saved, so the next run tries again. If only
  some fail, the run is marked failed in GitHub, which emails you about it.
- On public repos, GitHub pauses scheduled workflows after 60 days without commits.
  A weekly heartbeat in `state.json` keeps the schedule running.
- A missing or wrong CFP should be fixed upstream in
  [pythondeadlin.es](https://github.com/JesperDramsch/python-deadlines), which helps everyone.

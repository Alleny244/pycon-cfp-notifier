/**
 * PyCon CFP Notifier: free email-signup backend (Google Apps Script + Google Sheet).
 *
 * What it does:
 *   POST  {email}                    → store as "pending", send a confirmation email
 *   GET   ?action=confirm&email&token → mark "confirmed" (add &format=json for a JSON answer)
 *   GET   ?action=unsubscribe&...     → mark "unsubscribed"
 *   GET   ?action=stats&key=LIST_KEY  → subscriber counts (owner only; see scripts/stats.py)
 *   GET   ?action=list&key=LIST_KEY   → confirmed subscribers + their unsubscribe links,
 *                                       read by the GitHub Action before it sends alerts
 *
 * Subscriber emails live only in your private Google Sheet; nothing is public.
 * Automatic setup: python scripts/setup_signup.py   (manual steps: docs/SETUP.md, "Email signup form").
 */

const SHEET_NAME = 'Subscribers';
const HEADERS = ['email', 'status', 'created', 'confirmed', 'last_confirmation_sent', 'unsubscribed'];
const STATS_SHEET = 'Stats';
const RESEND_AFTER_HOURS = 24;        // don't re-send a confirmation to the same address sooner
const MAX_CONFIRMATIONS_PER_DAY = 50; // keeps abuse from burning your Gmail quota

/** Run once from the editor: creates the secrets and the sheet, and asks for permissions. */
function setup() {
  const props = PropertiesService.getScriptProperties();
  if (cfg_('LIST_KEY') && cfg_('SECRET') && !props.getProperty('LIST_KEY')) {
    // Installed by scripts/setup_signup.py: settings come from Config.gs, just ask for permissions.
    sheet_();
    MailApp.getRemainingDailyQuota();
    Logger.log('Permissions granted. You can close this tab; the setup command continues on its own.');
    return;
  }
  if (!props.getProperty('SECRET')) props.setProperty('SECRET', Utilities.getUuid() + Utilities.getUuid());
  if (!props.getProperty('LIST_KEY')) props.setProperty('LIST_KEY', Utilities.getUuid().replace(/-/g, ''));
  sheet_();
  MailApp.getRemainingDailyQuota(); // triggers the "send email" permission prompt now
  Logger.log('LIST_KEY (put this in the GitHub secret SUBSCRIBERS_KEY): ' + props.getProperty('LIST_KEY'));
  Logger.log('Optional script properties: SITE_URL (your GitHub Pages URL), SITE_NAME.');
}

function doPost(e) {
  const p = (e && e.parameter) || {};
  if (p.website) return json_({ ok: true, message: 'Thanks!' }); // honeypot field filled → a bot
  const email = String(p.email || '').trim().toLowerCase();
  if (!/^[^\s@<>,;"]+@[^\s@<>,;"]+\.[a-z]{2,}$/i.test(email) || email.length > 254) {
    return json_({ ok: false, message: 'Please enter a valid email address.' });
  }

  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const sh = sheet_();
    const row = findRow_(sh, email);
    const now = new Date();
    if (row && row.status === 'confirmed') {
      return json_({ ok: true, message: "You're already subscribed. 🎉" });
    }
    if (row && row.lastSent && now - row.lastSent < RESEND_AFTER_HOURS * 3600e3) {
      return json_({ ok: true, message: 'We already sent you a confirmation link. Check your inbox (and spam folder).' });
    }
    if (confirmationsToday_(sh, now) >= MAX_CONFIRMATIONS_PER_DAY || MailApp.getRemainingDailyQuota() < 5) {
      return json_({ ok: false, message: 'Too many signups today. Please try again tomorrow.' });
    }
    if (row) {
      sh.getRange(row.index, 2).setValue('pending');
      sh.getRange(row.index, 5).setValue(now);
    } else {
      sh.appendRow([email, 'pending', now, '', now]);
    }
    sendConfirmation_(email);
    return json_({ ok: true, message: 'Almost done! Check your inbox and click the confirmation link.' });
  } finally {
    lock.releaseLock();
  }
}

function doGet(e) {
  const p = (e && e.parameter) || {};

  if (p.action === 'list') {
    if (!p.key || p.key !== cfg_('LIST_KEY')) return json_({ ok: false, error: 'forbidden' });
    const subscribers = rows_(sheet_())
      .filter(r => r.status === 'confirmed')
      .map(r => ({ email: r.email, unsubscribe_url: link_('unsubscribe', r.email) }));
    return json_({ ok: true, subscribers: subscribers });
  }

  if (p.action === 'stats') {
    if (!p.key || p.key !== cfg_('LIST_KEY')) return json_({ ok: false, error: 'forbidden' });
    return json_(Object.assign({ ok: true }, stats_(sheet_())));
  }

  // Confirm/unsubscribe links in emails open subscription.html on the website, which calls
  // here with format=json. (Opening this URL directly breaks for people signed in to several
  // Google accounts: Google rewrites it to /macros/u/N/... and shows an error page.)
  if (!p.action) return page_('PyCon CFP alerts', 'Sign up on the website to get alerts.');
  const r = handleLink_(p);
  return p.format === 'json' ? json_(r) : page_(r.title, r.message, r.tone);
}

function handleLink_(p) {
  const email = String(p.email || '').trim().toLowerCase();
  if (!((p.action === 'confirm' || p.action === 'unsubscribe') && email && p.token === token_(email))) {
    return { ok: false, title: 'Link not valid', message: 'Please sign up again on the website.', tone: 'warn' };
  }
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const sh = sheet_();
    const row = findRow_(sh, email);
    if (p.action === 'confirm') {
      if (!row) return { ok: false, title: 'Link expired', message: 'Please sign up again on the website.', tone: 'warn' };
      sh.getRange(row.index, 2).setValue('confirmed');
      if (!row.confirmed) sh.getRange(row.index, 4).setValue(new Date());
      return { ok: true, title: "You're subscribed", tone: 'ok',
        message: "You'll get an email when a Python conference opens its call for proposals, plus reminders before deadlines." };
    }
    if (row) {
      sh.getRange(row.index, 2).setValue('unsubscribed');
      sh.getRange(row.index, 6).setValue(new Date());
    }
    return { ok: true, title: 'Unsubscribed', tone: 'info',
      message: "You won't get any more emails. You can sign up again any time on the website." };
  } finally {
    lock.releaseLock();
  }
}

/* ---------- helpers ---------- */

/** A setting: from Config.gs (written by scripts/setup_signup.py) if present, else a script property. */
function cfg_(name) {
  const c = typeof CONFIG === 'object' && CONFIG ? CONFIG : {};
  return c[name] || PropertiesService.getScriptProperties().getProperty(name) || '';
}

function sheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(SHEET_NAME);
  if (!sh) {
    sh = ss.insertSheet(SHEET_NAME);
    sh.appendRow(HEADERS);
    sh.setFrozenRows(1);
  } else if (sh.getRange(1, HEADERS.length).getValue() === '') {
    sh.getRange(1, 1, 1, HEADERS.length).setValues([HEADERS]); // sheets made before a column was added
  }
  if (!ss.getSheetByName(STATS_SHEET)) statsSheet_(ss);
  return sh;
}

function rows_(sh) {
  const values = sh.getDataRange().getValues();
  return values.slice(1).map((v, i) => ({
    index: i + 2, email: String(v[0]).toLowerCase(), status: v[1],
    created: v[2] ? new Date(v[2]) : null, confirmed: v[3] ? new Date(v[3]) : null,
    lastSent: v[4] ? new Date(v[4]) : null, unsubscribed: v[5] ? new Date(v[5]) : null,
  }));
}

function findRow_(sh, email) {
  return rows_(sh).find(r => r.email === email) || null;
}

/** Owner-only numbers. The sheet is private, so only the owner (and the LIST_KEY holder) sees them. */
function stats_(sh) {
  const rows = rows_(sh), now = new Date(), day = 24 * 3600e3;
  const within = (d, days) => d instanceof Date && now - d <= days * day;
  const count = f => rows.filter(f).length;
  return {
    confirmed: count(r => r.status === 'confirmed'),
    pending: count(r => r.status === 'pending'),
    unsubscribed: count(r => r.status === 'unsubscribed'),
    total_signups: rows.length,
    new_confirmed_7d: count(r => r.status === 'confirmed' && within(r.confirmed, 7)),
    new_confirmed_30d: count(r => r.status === 'confirmed' && within(r.confirmed, 30)),
    unsubscribed_30d: count(r => within(r.unsubscribed, 30)),
    signups_7d: count(r => within(r.created, 7)),
    email_quota_left_today: MailApp.getRemainingDailyQuota(),
  };
}

/** A "Stats" tab of live formulas over the Subscribers tab: open the Sheet to see current numbers. */
function statsSheet_(ss) {
  const st = ss.insertSheet(STATS_SHEET, 0);
  const S = "'" + SHEET_NAME + "'!";
  const rows = [
    ['Subscriber stats', 'updates live'],
    ['Active subscribers (confirmed)', '=COUNTIF(' + S + 'B2:B,"confirmed")'],
    ['Waiting for confirmation', '=COUNTIF(' + S + 'B2:B,"pending")'],
    ['Unsubscribed', '=COUNTIF(' + S + 'B2:B,"unsubscribed")'],
    ['All signups ever', '=COUNTA(' + S + 'A2:A)'],
    ['Confirmation rate', '=IFERROR(B2/(B2+B3+B4),0)'],
    ['', ''],
    ['Signups, last 7 days', '=COUNTIF(' + S + 'C2:C,">="&(NOW()-7))'],
    ['Signups, last 30 days', '=COUNTIF(' + S + 'C2:C,">="&(NOW()-30))'],
    ['Confirmed, last 30 days', '=COUNTIF(' + S + 'D2:D,">="&(NOW()-30))'],
    ['Unsubscribed, last 30 days', '=COUNTIF(' + S + 'F2:F,">="&(NOW()-30))'],
  ];
  st.getRange(1, 1, rows.length, 2).setValues(rows);
  st.getRange('A1:B1').setFontWeight('bold').setFontSize(13);
  st.getRange('B6').setNumberFormat('0%');
  st.setColumnWidth(1, 260);
  st.setColumnWidth(2, 120);
}

function confirmationsToday_(sh, now) {
  return rows_(sh).filter(r => r.lastSent && now - r.lastSent < 24 * 3600e3).length;
}

function token_(email) {
  const secret = cfg_('SECRET');
  const sig = Utilities.computeHmacSha256Signature(email, secret);
  return Utilities.base64EncodeWebSafe(sig).replace(/=+$/, '');
}

function webAppUrl_() {
  return cfg_('WEBAPP_URL') || ScriptApp.getService().getUrl();
}

function link_(action, email) {
  // Prefer the website's subscription.html (see doGet); fall back to this web app's own URL.
  const site = cfg_('SITE_URL');
  const base = site ? site.replace(/\/?$/, '/') + 'subscription.html' : webAppUrl_();
  return base + '?action=' + action + '&email=' + encodeURIComponent(email) + '&token=' + token_(email);
}

const FONT_ = "Inter,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif";

function sendConfirmation_(email) {
  const name = cfg_('SITE_NAME') || 'PyCon CFP Alerts';
  const site = cfg_('SITE_URL');
  const url = link_('confirm', email);
  MailApp.sendEmail({
    to: email,
    name: name,
    subject: 'Confirm your PyCon CFP alerts',
    body: 'Click to confirm your subscription:\n' + url +
      '\n\nIf you did not sign up, ignore this email and nothing will happen.' + (site ? '\n\n' + site : ''),
    // Same look as the website and the alert emails: light, one clear button.
    htmlBody:
      '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f8f9fb"><tr>' +
      '<td align="center" style="padding:40px 16px">' +
      '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:480px;background:#ffffff;' +
      'border:1px solid #e9edf3;border-radius:16px"><tr><td style="padding:32px">' +
      '<div style="font:700 15px/1 ' + FONT_ + ';color:#0f172a">🐍&nbsp; PyCon CFPs</div>' +
      '<h1 style="font:700 24px/1.25 ' + FONT_ + ';letter-spacing:-.02em;color:#0f172a;margin:28px 0 8px">One click to confirm</h1>' +
      '<p style="font:400 15px/1.6 ' + FONT_ + ';color:#475569;margin:0 0 24px">Confirm your email and you\'ll hear ' +
      'whenever a Python conference opens its call for proposals, plus reminders before deadlines.</p>' +
      '<a href="' + url + '" style="display:inline-block;font:600 15px/1 ' + FONT_ + ';color:#ffffff;background:#4f46e5;' +
      'border-radius:8px;padding:14px 22px;text-decoration:none">Confirm subscription</a>' +
      '<p style="font:400 13px/1.6 ' + FONT_ + ';color:#94a3b8;margin:28px 0 0">If you didn\'t sign up, ignore this ' +
      'email and nothing will happen.</p>' +
      '</td></tr></table></td></tr></table>',
  });
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

/** The pages people land on after clicking confirm/unsubscribe: styled like the website. */
function page_(title, message, tone) {
  const site = cfg_('SITE_URL');
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const icons = {
    ok: ['#e8f7f0', '#047857', '<path d="m6.5 10.5 2.5 2.5 5-5.5"/>'],
    warn: ['#fff4ec', '#c2410c', '<path d="M10 6.5v4.5M10 13.8v.2"/>'],
    info: ['#eef0ff', '#4f46e5', '<path d="M5 13.5V9a5 5 0 0 1 10 0v4.5l1.5 1.5h-13L5 13.5ZM8.2 17a2 2 0 0 0 3.6 0"/>'],
  };
  const [bg, fg, path] = icons[tone] || icons.info;
  const html =
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>' +
    '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&display=swap" rel="stylesheet">' +
    '<style>' +
    'body{margin:0;background:#f8f9fb;color:#0f172a;font:15px/1.6 Inter,-apple-system,"Segoe UI",Roboto,sans-serif;-webkit-font-smoothing:antialiased}' +
    '.wrap{min-height:100vh;display:grid;place-items:center;padding:24px;box-sizing:border-box}' +
    '.card{width:100%;max-width:440px;background:#fff;border:1px solid #e9edf3;border-radius:16px;padding:36px 32px;' +
    'box-shadow:0 1px 2px rgba(15,23,42,.04),0 8px 24px -12px rgba(15,23,42,.12);box-sizing:border-box}' +
    '.logo{font-weight:700;font-size:14px;color:#475569;margin-bottom:28px}' +
    '.icon{width:44px;height:44px;border-radius:12px;display:grid;place-items:center;margin-bottom:18px}' +
    '.icon svg{width:22px;height:22px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}' +
    'h1{font-size:24px;letter-spacing:-.02em;line-height:1.25;margin:0 0 8px}p{color:#475569;margin:0}' +
    '.btn{display:inline-block;margin-top:28px;background:#4f46e5;color:#fff;font-weight:600;font-size:14px;' +
    'padding:12px 18px;border-radius:8px;text-decoration:none;transition:background .15s}.btn:hover{background:#4338ca}' +
    '</style>' +
    '<div class="wrap"><div class="card">' +
    '<div class="logo">🐍&nbsp; PyCon CFPs</div>' +
    '<div class="icon" style="background:' + bg + ';color:' + fg + '"><svg viewBox="0 0 20 20">' + path + '</svg></div>' +
    '<h1>' + esc(title) + '</h1><p>' + esc(message) + '</p>' +
    (site ? '<a class="btn" href="' + esc(site) + '" target="_top">Browse open calls &rarr;</a>' : '') +
    '</div></div>';
  return HtmlService.createHtmlOutput(html)
    .setTitle(title)
    .addMetaTag('viewport', 'width=device-width, initial-scale=1');
}

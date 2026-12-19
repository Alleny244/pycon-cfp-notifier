/**
 * PyCon CFP Notifier: free email-signup backend (Google Apps Script + Google Sheet).
 *
 * What it does:
 *   POST  {email}                    → store as "pending", send a confirmation email
 *   GET   ?action=confirm&email&token → mark "confirmed"
 *   GET   ?action=unsubscribe&...     → mark "unsubscribed"
 *   GET   ?action=list&key=LIST_KEY   → confirmed subscribers + their unsubscribe links,
 *                                       read by the GitHub Action before it sends alerts
 *
 * Subscriber emails live only in your private Google Sheet; nothing is public.
 * Setup steps are in docs/SETUP.md ("Email signup form").
 */

const SHEET_NAME = 'Subscribers';
const HEADERS = ['email', 'status', 'created', 'confirmed', 'last_confirmation_sent'];
const RESEND_AFTER_HOURS = 24;        // don't re-send a confirmation to the same address sooner
const MAX_CONFIRMATIONS_PER_DAY = 50; // keeps abuse from burning your Gmail quota

/** Run once from the editor: creates the secrets and the sheet, and asks for permissions. */
function setup() {
  const props = PropertiesService.getScriptProperties();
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
  const props = PropertiesService.getScriptProperties();

  if (p.action === 'list') {
    if (!p.key || p.key !== props.getProperty('LIST_KEY')) return json_({ ok: false, error: 'forbidden' });
    const subscribers = rows_(sheet_())
      .filter(r => r.status === 'confirmed')
      .map(r => ({ email: r.email, unsubscribe_url: link_('unsubscribe', r.email) }));
    return json_({ ok: true, subscribers: subscribers });
  }

  const email = String(p.email || '').trim().toLowerCase();
  if ((p.action === 'confirm' || p.action === 'unsubscribe') && email && p.token === token_(email)) {
    const lock = LockService.getScriptLock();
    lock.waitLock(10000);
    try {
      const sh = sheet_();
      const row = findRow_(sh, email);
      if (p.action === 'confirm') {
        if (!row) return page_('Link expired', 'Please sign up again on the website.');
        sh.getRange(row.index, 2).setValue('confirmed');
        if (!row.confirmed) sh.getRange(row.index, 4).setValue(new Date());
        return page_("You're subscribed 🎉",
          "You'll get an email when a Python conference opens its call for proposals, plus reminders before deadlines.");
      }
      if (row) sh.getRange(row.index, 2).setValue('unsubscribed');
      return page_('Unsubscribed', "You won't get any more emails. You can sign up again any time on the website.");
    } finally {
      lock.releaseLock();
    }
  }
  return page_('PyCon CFP alerts', 'Sign up on the website to get alerts.');
}

/* ---------- helpers ---------- */

function sheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(SHEET_NAME);
  if (!sh) {
    sh = ss.insertSheet(SHEET_NAME);
    sh.appendRow(HEADERS);
    sh.setFrozenRows(1);
  }
  return sh;
}

function rows_(sh) {
  const values = sh.getDataRange().getValues();
  return values.slice(1).map((v, i) => ({
    index: i + 2, email: String(v[0]).toLowerCase(), status: v[1],
    confirmed: v[3], lastSent: v[4] ? new Date(v[4]) : null,
  }));
}

function findRow_(sh, email) {
  return rows_(sh).find(r => r.email === email) || null;
}

function confirmationsToday_(sh, now) {
  return rows_(sh).filter(r => r.lastSent && now - r.lastSent < 24 * 3600e3).length;
}

function token_(email) {
  const secret = PropertiesService.getScriptProperties().getProperty('SECRET');
  const sig = Utilities.computeHmacSha256Signature(email, secret);
  return Utilities.base64EncodeWebSafe(sig).replace(/=+$/, '');
}

function webAppUrl_() {
  return PropertiesService.getScriptProperties().getProperty('WEBAPP_URL') || ScriptApp.getService().getUrl();
}

function link_(action, email) {
  return webAppUrl_() + '?action=' + action + '&email=' + encodeURIComponent(email) + '&token=' + token_(email);
}

function sendConfirmation_(email) {
  const props = PropertiesService.getScriptProperties();
  const name = props.getProperty('SITE_NAME') || 'PyCon CFP Alerts';
  const site = props.getProperty('SITE_URL') || '';
  const url = link_('confirm', email);
  MailApp.sendEmail({
    to: email,
    name: name,
    subject: 'Confirm your PyCon CFP alerts',
    body: 'Click to confirm your subscription:\n' + url +
      '\n\nIf you did not sign up, ignore this email and nothing will happen.' + (site ? '\n\n' + site : ''),
    htmlBody:
      '<div style="font-family:system-ui,sans-serif;max-width:520px">' +
      '<h2>🐍 One click to go</h2>' +
      "<p>Confirm and you'll get an email whenever a Python conference opens its call for proposals.</p>" +
      '<p><a href="' + url + '" style="display:inline-block;background:#2f6b4f;color:#fff;padding:10px 18px;' +
      'border-radius:8px;text-decoration:none">Confirm subscription</a></p>' +
      '<p style="color:#6b6a64;font-size:13px">If you did not sign up, ignore this email and nothing will happen.</p>' +
      '</div>',
  });
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

function page_(title, message) {
  const site = PropertiesService.getScriptProperties().getProperty('SITE_URL');
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  return HtmlService.createHtmlOutput(
    '<div style="font-family:system-ui,sans-serif;max-width:520px;margin:60px auto;padding:0 20px">' +
    '<h1>' + esc(title) + '</h1><p>' + esc(message) + '</p>' +
    (site ? '<p><a href="' + esc(site) + '">← Back to open CFPs</a></p>' : '') + '</div>'
  ).setTitle(title);
}

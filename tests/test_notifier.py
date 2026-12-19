from datetime import datetime, timedelta, timezone

from cfp_notifier import notify, site, verify
from cfp_notifier.sources import Cfp, merge, parse_deadlines_yaml, parse_organizers_csv
from cfp_notifier.tracker import diff

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)


def cfp(name="PyCon Test", days=30, **kw):
    return Cfp(name=name, year=2027, deadline=NOW + timedelta(days=days), **kw)


CSV = """Subject,Start Date,End Date,Location,Country,Venue,Tutorial Deadline,Talk Deadline,Website URL,Proposal URL,Sponsorship URL
PyCon DE,2027-04-14,2027-04-16,"Heidelberg, Germany",DEU,,,2026-12-20,https://pycon.de,https://pycon.de/cfp,
PyCon Nowhere,2027-02-20,2027-02-27,"X",NAM,,,,https://na.pycon.org,,
"""

YAML = """
- conference: PyCon Germany
  year: 2027
  link: https://pycon.de/
  cfp_link: https://pycon.de/cfp
  cfp: '2026-12-20 23:59:00'
  cfp_ext: '2027-01-05 23:59:00'
  timezone: Europe/Berlin
  place: Heidelberg, Germany
  start: 2027-04-14
  end: 2027-04-16
- conference: PyCon TBA
  year: 2027
  link: https://tba.example
  cfp: TBA
  place: Somewhere
  start: 2027-06-01
  end: 2027-06-02
"""


def test_parse_csv_skips_rows_without_deadline_and_uses_aoe():
    items = parse_organizers_csv(CSV)
    assert [c.name for c in items] == ["PyCon DE"]
    assert items[0].deadline.utcoffset() == timedelta(hours=-12)


def test_parse_yaml_prefers_extended_deadline_and_skips_tba():
    items = parse_deadlines_yaml(YAML)
    assert len(items) == 1
    assert items[0].deadline.isoformat() == "2027-01-05T23:59:00+01:00"


def test_merge_matches_same_conference_with_different_names():
    merged = merge(parse_deadlines_yaml(YAML), parse_organizers_csv(CSV))
    assert len(merged) == 1
    assert merged[0].sources == ["pythondeadlin.es", "python-organizers"]


def test_merge_keeps_different_conferences_on_the_same_cfp_platform():
    a = cfp("PyCon A", cfp_url="https://sessionize.com/pycon-a")
    b = cfp("PyCon B", cfp_url="https://sessionize.com/pycon-b")
    assert len(merge([a], [b])) == 2


def test_new_cfp_announced_once():
    events, state = diff([cfp()], {"cfps": {}}, NOW)
    assert [e.kind for e in events] == ["new"]
    events, _ = diff([cfp()], state, NOW + timedelta(hours=6))
    assert events == []


def test_closed_cfps_are_ignored():
    events, state = diff([cfp(days=-1)], {"cfps": {}}, NOW)
    assert events == [] and state["cfps"] == {}


def test_reminders_fire_once_each():
    _, state = diff([cfp(days=30)], {"cfps": {}}, NOW)
    c = cfp(days=30)
    kinds = []
    for days_later in (20, 23.5, 23.6, 29.2, 29.5):
        events, state = diff([c], state, NOW + timedelta(days=days_later))
        kinds += [e.kind for e in events]
    assert kinds == ["7d", "1d"]


def test_new_cfp_closing_soon_gets_single_alert():
    events, state = diff([cfp(days=0.5)], {"cfps": {}}, NOW)
    assert [e.kind for e in events] == ["new"]
    events, _ = diff([cfp(days=0.5)], state, NOW + timedelta(hours=1))
    assert events == []


def test_extension_is_announced_and_resets_reminders():
    _, state = diff([cfp(days=3)], {"cfps": {}}, NOW)
    events, state = diff([cfp(days=20)], state, NOW)
    assert [e.kind for e in events] == ["extended"]
    assert state["cfps"][cfp().key]["sent"] == []


def test_old_entries_are_forgotten():
    _, state = diff([cfp(days=1)], {"cfps": {}}, NOW)
    _, state = diff([], state, NOW + timedelta(days=90))
    assert state["cfps"] == {}


def test_digest_text_and_site_render():
    events, state = diff([cfp(place="Berlin", website="https://x.example")], {"cfps": {}}, NOW)
    assert "1 new CFP open" in notify.subject(events)
    body = notify.text_body(events, "https://site.example/", NOW)
    assert "PyCon Test 2027 (Berlin)" in body and "https://x.example" in body
    checks = {cfp().key: verify.Check(verify.OPEN, "ok"), cfp("Held").key: verify.Check(verify.UNKNOWN, "unclear")}
    html = site.render_index([cfp(), cfp("Held")], checks, state, NOW, "my-topic", "https://ntfy.sh")
    assert "PyCon Test 2027" in html and "my-topic" in html
    assert "not confirmed open yet" in html and "unclear" in html
    ics = site.render_ics([cfp(name="A very long conference name " * 4)], NOW)
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    assert "<rss" in site.render_rss([cfp()], state, NOW, "https://site.example/")


# --- live page verification -------------------------------------------------
TODAY = NOW.date()


def status(text, url="https://example.org/cfp"):
    return verify.classify(text.lower(), url, TODAY).status


def test_sessionize_open_and_closed():
    assert status("Call for Speakers open, 27 days left Submit a session", "https://sessionize.com/x") == "open"
    assert status("Call for Papers Call for Papers is closed finished 10 months ago", "https://sessionize.com/x") == "not_open"


def test_pretalx_open_and_closed():
    assert status("edit or view your proposals submit a proposal powered by pretalx") == "open"
    assert status("please submit a proposal! edit or view your proposals proposals are closed powered by pretalx") == "not_open"
    assert status("submissions closed on 2025-03-31 23:59 powered by pretalx") == "not_open"


def test_generic_pages():
    assert status("Call for proposals open until 17 January 2027 Submit a proposal") == "open"
    assert status("Good ideas take time. Submit your proposal early.") == "open"
    assert status("The call for proposals is now closed. Thanks to everyone!") == "not_open"
    assert status("Our CFP opens on 1 February 2027") == "not_open"
    assert status("Welcome to our conference about Python.") == "unknown"


def test_other_calls_closed_does_not_hide_open_talk_cfp():
    # Seen on pycon.de: masterclass call closed while the talk CFP is open.
    assert status("Submit a proposal. Other calls: call for masterclasses: closed") == "open"


def test_timeline_layout_uses_date_before_label():
    # Seen on pycon.lt: "<date> CFP opens  <date> CFP closes"
    text = "call for papers open jul 15, 2026 cfp opens jan 13, 2027 cfp closes feb 01, 2027 speakers notified"
    assert status(text) == "open"
    assert status("feb 01, 2027 cfp opens mar 13, 2027 cfp closes") == "not_open"


def test_menu_label_is_not_an_open_signal():
    assert status("pycon cz cfp open menu home sponsorship") == "unknown"


def test_unverified_cfp_is_held_then_announced_when_confirmed():
    events, state = diff([cfp()], {"cfps": {}}, NOW, is_open=lambda c: False)
    assert events == [] and state["cfps"] == {}
    events, state = diff([cfp()], state, NOW + timedelta(hours=6), is_open=lambda c: True)
    assert [e.kind for e in events] == ["new"]


def test_reminder_not_sent_if_cfp_closed_early():
    _, state = diff([cfp(days=30)], {"cfps": {}}, NOW)
    events, _ = diff([cfp(days=30)], state, NOW + timedelta(days=25), is_open=lambda c: False)
    assert events == []


def test_dashboard_lists_open_cfps_by_closing_date():
    later, sooner, middle = cfp("PyCon Later", days=40), cfp("PyCon Sooner", days=2), cfp("PyCon Middle", days=15)
    checks = {c.key: verify.Check(verify.OPEN, "ok") for c in (later, sooner, middle)}
    html = site.render_index([later, sooner, middle], checks, {"cfps": {}}, NOW, "", "https://ntfy.sh")
    assert html.index("PyCon Sooner") < html.index("PyCon Middle") < html.index("PyCon Later")
    assert "soonest deadline first" in html
    # Cards are grouped by how soon they close.
    assert html.index("Closing this week") < html.index("PyCon Sooner")
    assert html.index("PyCon Sooner") < html.index("Closing this month") < html.index("PyCon Middle")
    assert html.index("PyCon Middle") < html.index("Closing later") < html.index("PyCon Later")


def test_friendly_dates_and_time_left():
    from cfp_notifier.page import event_dates, time_left
    assert event_dates("2027-04-14", "2027-04-16") == "14–16 Apr 2027"
    assert event_dates("2027-04-30", "2027-05-02") == "30 Apr – 2 May 2027"
    assert event_dates("2027-06-01", "") == "1 Jun 2027"
    assert time_left(NOW + timedelta(days=3, hours=5), NOW) == "3 days left"
    assert time_left(NOW + timedelta(hours=18), NOW) == "18 hours left"
    assert time_left(NOW - timedelta(minutes=1), NOW) == "Closed"


def test_new_badge_skips_the_first_batch():
    first, later = cfp("PyCon First"), cfp("PyCon Later")
    state = {"cfps": {
        first.key: {"first_seen": (NOW - timedelta(days=3)).isoformat()},
        later.key: {"first_seen": (NOW - timedelta(days=1)).isoformat()},
    }}
    checks = {c.key: verify.Check(verify.OPEN, "ok") for c in (first, later)}
    html = site.render_index([first, later], checks, state, NOW)
    first_card = html[html.index("PyCon First"):html.index("PyCon Later")]
    assert "pill new" not in first_card
    assert "pill new" in html[html.index("PyCon Later"):]

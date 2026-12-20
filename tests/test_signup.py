import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from cfp_notifier import notify, site, subscribers, verify
from tests.test_notifier import NOW, cfp


class FakeBackend(BaseHTTPRequestHandler):
    """Stands in for the Apps Script web app's ?action=list endpoint."""
    def do_GET(self):
        q = parse_qs(urlsplit(self.path).query)
        if q.get("key") == ["right-key"]:
            body = {"ok": True, "subscribers": [
                {"email": "a@example.com", "unsubscribe_url": "https://u.example/?email=a"},
                {"email": "Owner@Example.com", "unsubscribe_url": "https://u.example/?email=o"},
            ]}
        else:
            body = {"ok": False, "error": "forbidden"}
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture
def backend():
    srv = HTTPServer(("127.0.0.1", 0), FakeBackend)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/exec"
    srv.shutdown()


def test_recipients_merge_owner_and_signups_without_duplicates(backend, monkeypatch):
    monkeypatch.setenv("EMAIL_TO", "owner@example.com")
    monkeypatch.setenv("SIGNUP_URL", backend)
    monkeypatch.setenv("SUBSCRIBERS_KEY", "right-key")
    people = subscribers.all_recipients()
    assert [(p.email, bool(p.unsubscribe_url)) for p in people] == [("owner@example.com", False), ("a@example.com", True)]


def test_wrong_key_raises_so_the_run_is_not_marked_sent(backend, monkeypatch):
    monkeypatch.setenv("SIGNUP_URL", backend)
    monkeypatch.setenv("SUBSCRIBERS_KEY", "wrong")
    with pytest.raises(RuntimeError, match="forbidden"):
        subscribers.all_recipients()


class FakeSMTP:
    sent = []

    def __init__(self, *a, **kw):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def login(self, user, pw):
        pass

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)


def test_each_subscriber_gets_own_email_with_unsubscribe_link(backend, monkeypatch):
    FakeSMTP.sent = []
    monkeypatch.setattr(notify.smtplib, "SMTP_SSL", FakeSMTP)
    for k, v in {"SMTP_USER": "me@gmail.com", "SMTP_PASSWORD": "x", "EMAIL_TO": "me@gmail.com",
                 "SIGNUP_URL": backend, "SUBSCRIBERS_KEY": "right-key"}.items():
        monkeypatch.setenv(k, v)
    assert notify.send_email("Subj", "body", "<div>body</div>") is True
    by_to = {m["To"]: m for m in FakeSMTP.sent}
    assert set(by_to) == {"me@gmail.com", "a@example.com", "Owner@Example.com"}
    sub = by_to["a@example.com"]
    assert sub["List-Unsubscribe"] == "<https://u.example/?email=a>"
    assert "Unsubscribe" in sub.get_body(("html",)).get_content()
    assert "Unsubscribe" not in by_to["me@gmail.com"].get_body(("plain",)).get_content()


def test_signup_form_only_shown_when_configured():
    checks = {cfp().key: verify.Check(verify.OPEN, "ok")}
    with_form = site.render_index([cfp()], checks, {"cfps": {}}, NOW, "", "https://ntfy.sh", "https://script.example/exec")
    without = site.render_index([cfp()], checks, {"cfps": {}}, NOW, "", "https://ntfy.sh")
    assert 'action="https://script.example/exec"' in with_form and "{{" not in with_form
    assert 'id="signup"' not in without


def test_subscription_page_only_built_with_signup_url(tmp_path):
    from datetime import datetime, timezone
    from cfp_notifier import site
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    site.build(tmp_path / "a", [], {}, {}, now)
    assert not (tmp_path / "a" / "subscription.html").exists()
    site.build(tmp_path / "b", [], {}, {}, now, signup_url="https://script.example/exec")
    html = (tmp_path / "b" / "subscription.html").read_text()
    assert 'const SIGNUP_URL = "https://script.example/exec";' in html
    assert "credentials: 'omit'" in html


def test_goatcounter_added_only_when_configured():
    from cfp_notifier.site import with_analytics
    page = "<html><head></head><body></body></html>"
    assert with_analytics(page, "") == page
    out = with_analytics(page, "PyconCFPs")
    assert 'data-goatcounter="https://pyconcfps.goatcounter.com/count"' in out
    assert out.index("goatcounter") < out.index("</head>")


def test_subscriber_count_shown_only_when_known(tmp_path):
    from datetime import datetime, timezone
    from cfp_notifier import site
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert "email subscriber" not in site.render_index([], {}, {}, now)
    assert '<span class="stat-v">1</span><span class="stat-l">email subscriber</span>' in site.render_index([], {}, {}, now, subscriber_count=1)
    assert '1,234</span><span class="stat-l">email subscribers' in site.render_index([], {}, {}, now, subscriber_count=1234)

"""Entry point: python -m cfp_notifier [--dry-run] [--state PATH] [--site DIR]"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import notify, site, sources, subscribers, tracker, verify


def load_dotenv(path: Path = Path(".env")) -> None:
    """Minimal .env support for local runs; real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def site_url_from_env() -> str:
    if os.getenv("SITE_URL"):
        return os.environ["SITE_URL"]
    repo = os.getenv("GITHUB_REPOSITORY", "")  # "owner/name", set by GitHub Actions
    if "/" in repo:
        owner, name = repo.split("/", 1)
        if name.lower() == f"{owner.lower()}.github.io":
            return f"https://{owner.lower()}.github.io/"
        return f"https://{owner.lower()}.github.io/{name}/"
    return ""


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="cfp_notifier", description="Notify when Python conference CFPs open.")
    p.add_argument("--state", type=Path, default=Path("data/state.json"))
    p.add_argument("--site", type=Path, default=Path("_site"), help="where to write the static website")
    p.add_argument("--dry-run", action="store_true", help="print the digest; send nothing, save nothing")
    args = p.parse_args(argv)
    load_dotenv()

    now = datetime.now(timezone.utc)
    cfps, errors = sources.fetch_all(now.date())
    for err in errors:
        print(f"warning: {err}", file=sys.stderr)

    open_now = tracker.open_cfps(cfps, now)
    # Open every CFP page: only calls the page itself confirms as open get announced.
    checks = verify.check_all(open_now, now.date())
    for c in open_now:
        print(f"  {checks[c.key].status:9} {c.name} {c.year}: {checks[c.key].reason}")

    state = tracker.load_state(args.state)
    events, new_state = tracker.diff(cfps, state, now, is_open=lambda c: checks[c.key].status == verify.OPEN)
    url = site_url_from_env()
    confirmed = sum(ch.status == verify.OPEN for ch in checks.values())
    print(f"{len(open_now)} listed, {confirmed} confirmed open, {len(events)} event(s) to announce")

    if args.dry_run:
        if events:
            print("\n" + notify.subject(events) + "\n\n" + notify.text_body(events, url, now))
        return 0

    partial_failure = False
    if events:
        results = notify.send_all(events, url, now)
        if results and not any(results.values()):
            # Nothing got through: keep the old state so the next run retries.
            print("error: every notification channel failed; state not saved", file=sys.stderr)
            return 1
        partial_failure = not all(results.values())

    tracker.save_state(args.state, new_state)
    site.build(args.site, open_now, checks, new_state, now, url,
               os.getenv("NTFY_TOPIC", ""), os.getenv("NTFY_SERVER") or "https://ntfy.sh",
               os.getenv("SIGNUP_URL", ""), os.getenv("GOATCOUNTER_CODE", ""),
               subscribers.public_count())
    print(f"site written to {args.site}/")
    if partial_failure:
        # Exit non-zero so GitHub marks the run failed and emails the repo owner.
        print("error: some notification channels failed (see above)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Fetch Python-conference CFP data from community-maintained sources.

Sources (both free, open data on GitHub):
  * python-organizers/conferences  — one CSV per year
  * JesperDramsch/python-deadlines — the YAML behind https://pythondeadlin.es
"""
from __future__ import annotations

import csv
import io
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

ORGANIZERS_CSV = "https://raw.githubusercontent.com/python-organizers/conferences/main/{year}.csv"
DEADLINES_YAML = "https://raw.githubusercontent.com/JesperDramsch/python-deadlines/main/_data/conferences.yml"

# Deadlines without a timezone are treated as "Anywhere on Earth" (UTC-12),
# the convention pythondeadlin.es uses.
AOE = ZoneInfo("Etc/GMT+12")
USER_AGENT = "pycon-cfp-notifier/1.0"


@dataclass
class Cfp:
    name: str
    year: int
    deadline: datetime  # timezone-aware
    website: str = ""
    cfp_url: str = ""
    place: str = ""
    start: str = ""
    end: str = ""
    sources: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return conf_key(self.name, self.year)

    @property
    def link(self) -> str:
        return self.cfp_url or self.website

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "name": self.name,
            "year": self.year,
            "deadline": self.deadline.astimezone(timezone.utc).isoformat(),
            "website": self.website,
            "cfp_url": self.cfp_url,
            "place": self.place,
            "start": self.start,
            "end": self.end,
            "sources": self.sources,
        }


def conf_key(name: str, year: int) -> str:
    """Normalise a conference name so the same event matches across sources."""
    slug = re.sub(r"\b(19|20)\d{2}\b", "", name.lower())
    slug = re.sub(r"[^a-z0-9]+", "", slug)
    return f"{slug}-{year}"


def _get(url: str, timeout: int = 30) -> str | None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def _parse_deadline(value, tz_name: str | None = None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime(value.year, value.month, value.day, 23, 59)
    else:
        text = str(value).strip()
        if not re.match(r"^\d{4}-\d{2}-\d{2}", text):
            return None  # "TBA", "None", "Cancelled", ...
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
        if len(text) == 10:  # date only
            dt = dt.replace(hour=23, minute=59)
    if dt.tzinfo is None:
        tz = AOE
        if tz_name:
            try:
                tz = ZoneInfo(tz_name)
            except (ZoneInfoNotFoundError, ValueError):
                pass
        dt = dt.replace(tzinfo=tz)
    return dt


def parse_organizers_csv(text: str) -> list[Cfp]:
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        deadline = _parse_deadline(row.get("Talk Deadline") or row.get("Tutorial Deadline"))
        start = (row.get("Start Date") or "").strip()
        if not deadline or not start:
            continue
        out.append(Cfp(
            name=row["Subject"].strip(),
            year=int(start[:4]),
            deadline=deadline,
            website=(row.get("Website URL") or "").strip(),
            cfp_url=(row.get("Proposal URL") or "").strip(),
            place=(row.get("Location") or "").strip(),
            start=start,
            end=(row.get("End Date") or "").strip(),
            sources=["python-organizers"],
        ))
    return out


def parse_deadlines_yaml(text: str) -> list[Cfp]:
    out = []
    for c in yaml.safe_load(text) or []:
        tz = c.get("timezone")
        # An extended deadline (cfp_ext) replaces the original one.
        deadline = _parse_deadline(c.get("cfp_ext"), tz) or _parse_deadline(c.get("cfp"), tz)
        if not deadline or not c.get("conference") or not c.get("year"):
            continue
        out.append(Cfp(
            name=str(c["conference"]).strip(),
            year=int(c["year"]),
            deadline=deadline,
            website=c.get("link") or "",
            cfp_url=c.get("cfp_link") or "",
            place=c.get("place") or "",
            start=str(c.get("start") or ""),
            end=str(c.get("end") or ""),
            sources=["pythondeadlin.es"],
        ))
    return out


def _url_key(url: str, year: int) -> str | None:
    """Same site + same year identifies a conference even when sources name it differently."""
    parts = urllib.parse.urlsplit(url.strip().lower())
    host = parts.netloc.removeprefix("www.")
    return f"{host}{parts.path.rstrip('/')}-{year}" if host else None


def merge(*lists: list[Cfp]) -> list[Cfp]:
    """Merge entries for the same conference; earlier lists take priority."""
    merged: dict[str, Cfp] = {}
    by_url: dict[str, Cfp] = {}
    for items in lists:
        for c in items:
            have = merged.get(c.key) or next(
                (by_url[k] for u in (c.website, c.cfp_url) if (k := _url_key(u, c.year)) in by_url), None)
            if have is None:
                merged[c.key] = c
                for u in (c.website, c.cfp_url):
                    if k := _url_key(u, c.year):
                        by_url.setdefault(k, c)
                continue
            for attr in ("website", "cfp_url", "place", "start", "end"):
                if not getattr(have, attr):
                    setattr(have, attr, getattr(c, attr))
            for s in c.sources:
                if s not in have.sources:
                    have.sources.append(s)
    return list(merged.values())


def fetch_all(today: date | None = None) -> tuple[list[Cfp], list[str]]:
    """Return (cfps, errors). Raises only if every source failed."""
    today = today or date.today()
    errors: list[str] = []
    yaml_items: list[Cfp] = []
    csv_items: list[Cfp] = []
    ok = 0

    try:
        text = _get(DEADLINES_YAML)
        if text:
            yaml_items = parse_deadlines_yaml(text)
            ok += 1
    except Exception as e:  # noqa: BLE001 — one bad source must not stop the run
        errors.append(f"pythondeadlin.es: {e}")

    for year in (today.year, today.year + 1):
        try:
            text = _get(ORGANIZERS_CSV.format(year=year))
            if text:
                csv_items += parse_organizers_csv(text)
                ok += 1
        except Exception as e:  # noqa: BLE001
            errors.append(f"python-organizers {year}: {e}")

    if ok == 0:
        raise RuntimeError("All data sources failed: " + "; ".join(errors))
    # pythondeadlin.es first: it carries time zones and extended deadlines.
    return merge(yaml_items, csv_items), errors

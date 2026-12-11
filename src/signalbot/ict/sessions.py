"""Trading sessions (DST handled by zoneinfo) and the high-impact news calendar."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx

log = logging.getLogger(__name__)

DHAKA = ZoneInfo("Asia/Dhaka")
CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
CALENDAR_SOURCE = "ForexFactory weekly calendar (nfs.faireconomy.media)"


@dataclass(frozen=True)
class Session:
    name: str
    tz: str
    open: time
    close: time


SESSIONS = (
    Session("Sydney", "Australia/Sydney", time(7), time(16)),
    Session("Tokyo", "Asia/Tokyo", time(9), time(18)),
    Session("London", "Europe/London", time(8), time(17)),
    Session("New York", "America/New_York", time(8), time(17)),
)


def opens_on(session: Session, day: date) -> datetime:
    return datetime.combine(day, session.open, ZoneInfo(session.tz)).astimezone(UTC)


def upcoming_opens(now: datetime, within: timedelta) -> list[tuple[Session, datetime]]:
    """Sessions opening in (now, now + within], weekends included (crypto trades 24/7)."""
    out = []
    for s in SESSIONS:
        local = now.astimezone(ZoneInfo(s.tz)).date()
        for d in (local - timedelta(days=1), local, local + timedelta(days=1)):
            t = opens_on(s, d)
            if now < t <= now + within:
                out.append((s, t))
    return sorted(out, key=lambda x: x[1])


def active_sessions(now: datetime) -> list[str]:
    names = []
    for s in SESSIONS:
        local = now.astimezone(ZoneInfo(s.tz))
        if s.open <= local.time() < s.close:
            names.append(s.name)
    return names


def dhaka(t: datetime) -> str:
    return t.astimezone(DHAKA).strftime("%d %b %H:%M") + " Dhaka"


@dataclass(frozen=True)
class Event:
    title: str
    country: str
    at: datetime
    impact: str


class Calendar:
    """High-impact USD events. Refreshed every 3 hours; failures leave it 'unknown'."""

    def __init__(self, fetch=None) -> None:
        self._fetch = fetch or self._download
        self.events: list[Event] = []
        self.loaded_at: datetime | None = None
        self.error: str | None = None

    @staticmethod
    def _download() -> list[dict]:
        r = httpx.get(CALENDAR_URL, timeout=20, headers={"User-Agent": "signal-research-bot"})
        r.raise_for_status()
        return r.json()

    def refresh(self, now: datetime) -> None:
        if self.loaded_at and now - self.loaded_at < timedelta(hours=3):
            return
        try:
            raw = self._fetch()
            self.events = [
                Event(e["title"], e["country"], datetime.fromisoformat(e["date"]).astimezone(UTC), e["impact"])
                for e in raw
                if e.get("impact") == "High" and e.get("country") == "USD"
            ]
            self.loaded_at = now
            self.error = None
        except Exception as error:  # noqa: BLE001
            self.error = type(error).__name__
            log.warning("calendar refresh failed: %s", self.error)
            if self.loaded_at and now - self.loaded_at > timedelta(hours=24):
                self.events, self.loaded_at = [], None

    @property
    def known(self) -> bool:
        return self.loaded_at is not None

    def blocking(self, now: datetime) -> Event | None:
        """A high-impact USD event from 45 min ahead to 30 min ago blocks new signals."""
        for e in self.events:
            if now - timedelta(minutes=30) <= e.at <= now + timedelta(minutes=45):
                return e
        return None

    def next_events(self, now: datetime, hours: int = 24) -> list[Event]:
        return [e for e in self.events if now <= e.at <= now + timedelta(hours=hours)]

"""Периоды (день/неделя/месяц/год) в часовом поясе владельца."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from app.config import get_settings

Period = Literal["day", "week", "month", "year"]


def tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def now_local() -> datetime:
    return datetime.now(tz())


def today_local() -> date:
    return now_local().date()


@dataclass(frozen=True)
class Range:
    start: date  # включительно
    end: date  # не включительно

    @property
    def start_dt(self) -> datetime:
        return datetime.combine(self.start, time.min, tz())

    @property
    def end_dt(self) -> datetime:
        return datetime.combine(self.end, time.min, tz())

    @property
    def days(self) -> int:
        return (self.end - self.start).days


def _add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)


def period_range(period: Period, anchor: date) -> Range:
    if period == "day":
        return Range(anchor, anchor + timedelta(days=1))
    if period == "week":
        s = anchor - timedelta(days=anchor.weekday())
        return Range(s, s + timedelta(days=7))
    if period == "month":
        s = anchor.replace(day=1)
        return Range(s, _add_months(s, 1))
    if period == "year":
        return Range(date(anchor.year, 1, 1), date(anchor.year + 1, 1, 1))
    raise ValueError(period)


def previous_range(period: Period, r: Range) -> Range:
    return period_range(period, r.start - timedelta(days=1))


def month_start(d: date) -> date:
    return d.replace(day=1)


def next_month(d: date) -> date:
    return _add_months(d, 1)

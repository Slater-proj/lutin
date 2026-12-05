"""A small cron parser for scheduled tasks (V2 LEARNING-010). Standard library only, no clock, no file.

A rule is the classic five fields `minute hour day-of-month month day-of-week`:
- `*`, a number, a range `a-b`, a step `*/n` or `a-b/n` (`a/n` runs from `a` to the end of the field), and lists of those
  separated by commas;
- the months by name (`jan`..`dec`) and the days by name (`sun`..`sat`), in any case, also in ranges;
- the day of the week is 0 to 7, Sunday being 0 or 7;
- when BOTH the day of the month and the day of the week are restricted (neither starts with `*`), a day matches when
  either does (the classic rule); when one is `*` the other alone decides;
- the aliases `@hourly`, `@daily`, `@weekly`, `@monthly`, `@yearly`.

Times are the machine's local time, without time zone: a minute skipped or repeated by a change of summer time is not
handled (a run planned in the skipped hour starts at the next minute the scheduler looks). A rule that never matches
(the 31st of February) is valid and has no moment; the search is bounded, never a loop.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from itertools import pairwise

from .i18n import t as _t

MAX_LENGTH = 100
# How far a search looks: a leap day that falls on a given weekday comes back within nine years.
HORIZON_DAYS = 366 * 9
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
DAYS = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")
ALIASES = {
    "@hourly": "0 * * * *",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@weekly": "0 0 * * 0",
    "@monthly": "0 0 1 * *",
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
}


class CronError(ValueError):
    """A rule that cannot be read; the message says which field and why."""


# (name, lowest, highest, names)
_FIELDS = (
    ("minute", 0, 59, ()),
    ("hour", 0, 23, ()),
    ("day of month", 1, 31, ()),
    ("month", 1, 12, MONTHS),
    ("day of week", 0, 7, DAYS),
)


def _number(token: str, low: int, high: int, names, label: str) -> int:
    lowered = token.lower()
    if names and lowered in names:
        return names.index(lowered) + (low if names is MONTHS else 0)
    if not token.isascii() or not token.isdigit() or len(token) > 3:
        raise CronError(_t("Cron, champ « {} » : « {} » n'est pas une valeur permise.").format(label, token[:20]))
    value = int(token)
    if not low <= value <= high:
        raise CronError(_t("Cron, champ « {} » : {} n'est pas entre {} et {}.").format(label, value, low, high))
    return value


def _expand(text: str, low: int, high: int, names, label: str) -> set[int]:
    values: set[int] = set()
    for part in text.split(","):
        if not part:
            raise CronError(_t("Cron, champ « {} » : une liste a un élément vide.").format(label))
        body, _, step_text = part.partition("/")
        if "/" in part and (not step_text.isascii() or not step_text.isdigit() or not 1 <= int(step_text) <= high):
            raise CronError(_t("Cron, champ « {} » : le pas « {} » n'est pas permis.").format(label, step_text[:20]))
        step = int(step_text) if step_text else 1
        if body == "*":
            # A star never reaches 7: Sunday is already 0
            first, last = low, (6 if label == "day of week" else high)
        elif "-" in body:
            start_text, _, end_text = body.partition("-")
            first = _number(start_text, low, high, names, label)
            last = _number(end_text, low, high, names, label)
            if first > last:
                raise CronError(_t("Cron, champ « {} » : l'intervalle {} est à l'envers.").format(label, body[:20]))
        else:
            first = _number(body, low, high, names, label)
            last = high if step_text else first
        values.update(range(first, last + 1, step))
    if label == "day of week" and 7 in values:
        values.discard(7)
        values.add(0)
    return values


@dataclass(frozen=True)
class Rule:
    """A parsed rule: the allowed values of each field, sorted."""

    minutes: tuple
    hours: tuple
    days: tuple
    months: tuple
    weekdays: tuple
    # which of the two day fields is restricted (does not start with a star)
    day_restricted: bool = True
    weekday_restricted: bool = True
    text: str = field(default="", compare=False)

    def _day_ok(self, day: date) -> bool:
        if day.month not in self.months:
            return False
        in_month = day.day in self.days
        in_week = (day.weekday() + 1) % 7 in self.weekdays
        if self.day_restricted and self.weekday_restricted:
            return in_month or in_week
        return in_month and in_week

    def matches(self, moment: datetime) -> bool:
        return moment.minute in self.minutes and moment.hour in self.hours and self._day_ok(moment.date())

    def next_after(self, moment: datetime) -> datetime | None:
        """The first moment strictly after `moment` (seconds ignored), or None when the rule never matches."""
        start = moment.replace(second=0, microsecond=0) + timedelta(minutes=1)
        for offset in range(HORIZON_DAYS):
            day = start.date() + timedelta(days=offset)
            if not self._day_ok(day):
                continue
            for hour in self.hours:
                for minute in self.minutes:
                    if offset == 0 and (hour, minute) < (start.hour, start.minute):
                        continue
                    return datetime(day.year, day.month, day.day, hour, minute)
        return None

    def previous(self, moment: datetime) -> datetime | None:
        """The last moment at or before `moment` (seconds ignored), or None when the rule never matches."""
        start = moment.replace(second=0, microsecond=0)
        for offset in range(HORIZON_DAYS):
            day = start.date() - timedelta(days=offset)
            if not self._day_ok(day):
                continue
            for hour in reversed(self.hours):
                for minute in reversed(self.minutes):
                    if offset == 0 and (hour, minute) > (start.hour, start.minute):
                        continue
                    return datetime(day.year, day.month, day.day, hour, minute)
        return None

    def between(self, after: datetime, until: datetime, limit: int = 1000) -> list[datetime]:
        """The moments strictly after `after` up to `until` included, at most `limit` of them."""
        found: list[datetime] = []
        moment = self.next_after(after)
        while moment is not None and moment <= until and len(found) < limit:
            found.append(moment)
            moment = self.next_after(moment)
        return found

    def smallest_gap(self, start: datetime, count: int = 40) -> timedelta | None:
        """The shortest time between two of the next `count` moments after `start`; None with fewer than two."""
        moments, moment = [], start
        for _ in range(count):
            moment = self.next_after(moment)
            if moment is None:
                break
            moments.append(moment)
        if len(moments) < 2:
            return None
        return min(later - earlier for earlier, later in pairwise(moments))


def parse(text) -> Rule:
    """The rule written in `text`, or CronError."""
    if not isinstance(text, str):
        raise CronError(_t("Une règle cron est un texte de cinq champs."))
    text = " ".join(text.split())
    if not text or len(text) > MAX_LENGTH:
        raise CronError(_t("Une règle cron est un texte de cinq champs ({} caractères au plus).").format(MAX_LENGTH))
    expanded = ALIASES.get(text.lower()) if text.startswith("@") else text
    if expanded is None:
        raise CronError(_t("Alias cron inconnu : {}.").format(text[:20]))
    parts = expanded.split(" ")
    if len(parts) != 5:
        raise CronError(_t("Une règle cron a cinq champs (minute, heure, jour, mois, jour de la semaine)."))
    values = [
        _expand(part, low, high, names, label) for part, (label, low, high, names) in zip(parts, _FIELDS, strict=True)
    ]
    return Rule(
        tuple(sorted(values[0])),
        tuple(sorted(values[1])),
        tuple(sorted(values[2])),
        tuple(sorted(values[3])),
        tuple(sorted(values[4])),
        day_restricted=not parts[2].startswith("*"),
        weekday_restricted=not parts[4].startswith("*"),
        text=text if not text.startswith("@") else expanded,
    )

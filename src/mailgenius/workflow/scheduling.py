"""Meeting-request date, time, duration, and conferencing-link extraction."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable

from mailgenius.workflow.base import WorkflowMessage

_MEETING_CUE_RE = re.compile(
    r"\b(?:meet|meeting|call|sync|chat|catch up|demo|interview|calendar invite|zoom|teams|google meet|huddle)\b",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"\b(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})\b")
_MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_MONTH_DAY_RE = re.compile(
    r"\b(?P<mon>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?\b",
    re.IGNORECASE,
)
_WEEKDAYS = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5, "sunday": 6, "sun": 6,
}
_WEEKDAY_RE = re.compile(
    r"\b(?:next\s+)?(?P<day>monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|wed|thu|fri|sat|sun)\b",
    re.IGNORECASE,
)
_TIME_RE = re.compile(
    r"\b(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<ampm>am|pm)\b|\b(?P<h24>[01]?\d|2[0-3]):(?P<m24>[0-5]\d)\b",
    re.IGNORECASE,
)
_DURATION_RE = re.compile(
    r"\b(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>min(?:ute)?s?|hr(?:s)?|hour(?:s)?)\b",
    re.IGNORECASE,
)
_TZ_RE = re.compile(r"\b(UTC|GMT|EST|EDT|CST|CDT|MST|MDT|PST|PDT|CET|CEST|IST|JST)\b")
_MEETING_URL_RE = re.compile(
    r"https?://(?:[\w.-]*(?:zoom\.us|meet\.google\.com|teams\.microsoft\.com|webex\.com|cal\.com|calendly\.com)/\S+)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class TimeSlot:
    """Proposed meeting time slot extracted from text."""

    start: datetime
    end: datetime
    timezone_label: str
    raw_text: str


@dataclass(frozen=True)
class MeetingProposal:
    """Structured meeting request extracted from an email message."""

    message_id: str
    thread_id: str
    subject: str
    organizer: str
    slots: tuple[TimeSlot, ...]
    duration_minutes: int
    meeting_urls: tuple[str, ...]
    is_meeting_request: bool
    confidence: float


class MeetingExtractor:
    """Detect meeting requests and extract candidate dates, times, and links."""

    def __init__(self, *, default_duration_minutes: int = 30) -> None:
        if default_duration_minutes <= 0:
            raise ValueError("default_duration_minutes must be positive")
        self.default_duration_minutes = default_duration_minutes

    def extract(self, message: WorkflowMessage) -> MeetingProposal:
        """Analyze a WorkflowMessage and return a MeetingProposal."""
        combined = f"{message.subject}\n{message.body}"
        has_cue = bool(_MEETING_CUE_RE.search(combined))
        urls = tuple(dict.fromkeys(_MEETING_URL_RE.findall(combined)))
        duration = self.parse_duration(combined)
        slots = self._extract_slots(combined, reference=message.timestamp)

        confidence = 0.0
        if has_cue:
            confidence += 0.45
        if slots:
            confidence += 0.35
        if urls:
            confidence += 0.2
        confidence = round(min(confidence, 1.0), 3)
        is_request = confidence >= 0.5 or (bool(urls) and bool(slots))

        return MeetingProposal(
            message_id=message.message_id,
            thread_id=message.thread_id,
            subject=message.subject,
            organizer=message.sender,
            slots=tuple(slots),
            duration_minutes=duration,
            meeting_urls=urls,
            is_meeting_request=is_request,
            confidence=confidence,
        )

    def extract_requests(self, messages: Iterable[WorkflowMessage]) -> list[MeetingProposal]:
        """Return only messages identified as meeting requests."""
        return [proposal for msg in messages if (proposal := self.extract(msg)).is_meeting_request]

    def parse_duration(self, text: str) -> int:
        """Extract meeting duration in minutes, falling back to default."""
        match = _DURATION_RE.search(text)
        if not match:
            return self.default_duration_minutes
        value = float(match.group("val"))
        unit = match.group("unit").lower()
        minutes = int(round(value * 60)) if unit.startswith("h") else int(round(value))
        return max(5, min(minutes, 480))

    def _extract_slots(self, text: str, *, reference: datetime) -> list[TimeSlot]:
        ref_date = reference.date()
        tz = reference.tzinfo or timezone.utc
        duration = timedelta(minutes=self.parse_duration(text))
        slots: list[TimeSlot] = []
        seen: set[tuple[datetime, datetime]] = set()

        for line in text.splitlines():
            clean = line.strip()
            if not clean or clean.startswith(">"):
                continue
            parsed_date = self._parse_date(clean, ref_date)
            parsed_time = self._parse_time(clean)
            if parsed_date is None and parsed_time is None:
                continue
            slot_date = parsed_date or ref_date
            if parsed_time is None:
                continue
            tz_match = _TZ_RE.search(clean)
            tz_label = tz_match.group(1) if tz_match else "UTC"
            start = datetime.combine(slot_date, parsed_time, tzinfo=tz)
            if parsed_date is None and start <= reference:
                start += timedelta(days=1)
            end = start + duration
            key = (start, end)
            if key in seen:
                continue
            seen.add(key)
            slots.append(TimeSlot(start=start, end=end, timezone_label=tz_label, raw_text=clean[:200]))
        slots.sort(key=lambda s: s.start)
        return slots

    @staticmethod
    def _parse_date(text: str, reference: date) -> date | None:
        iso = _ISO_DATE_RE.search(text)
        if iso:
            try:
                return date(int(iso.group("y")), int(iso.group("m")), int(iso.group("d")))
            except ValueError:
                pass
        lower = text.lower()
        if "tomorrow" in lower:
            return reference + timedelta(days=1)
        if "today" in lower:
            return reference
        mon_match = _MONTH_DAY_RE.search(text)
        if mon_match:
            month = _MONTH_MAP[mon_match.group("mon").lower()]
            day = int(mon_match.group("day"))
            year = reference.year
            try:
                candidate = date(year, month, day)
                if candidate < reference - timedelta(days=1):
                    candidate = date(year + 1, month, day)
                return candidate
            except ValueError:
                pass
        wk = _WEEKDAY_RE.search(text)
        if wk:
            target = _WEEKDAYS[wk.group("day").lower()]
            delta = (target - reference.weekday()) % 7
            if delta == 0 and "next" in wk.group(0).lower():
                delta = 7
            return reference + timedelta(days=delta)
        return None

    @staticmethod
    def _parse_time(text: str) -> time | None:
        match = _TIME_RE.search(text)
        if not match:
            return None
        if match.group("ampm"):
            hour = int(match.group("hour"))
            minute = int(match.group("minute") or 0)
            ampm = match.group("ampm").lower()
            if not (1 <= hour <= 12 and 0 <= minute <= 59):
                return None
            if ampm == "pm" and hour != 12:
                hour += 12
            elif ampm == "am" and hour == 12:
                hour = 0
            return time(hour, minute)
        return time(int(match.group("h24")), int(match.group("m24")))

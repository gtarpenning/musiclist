"""Calendars a venue publishes as an iCal subscription feed (.ics).

Calendar services (Tockify, Google Calendar, CalendarWiz, ...) give each public
calendar a "subscribe" link for calendar apps; this reads that feed. The config
entry names the feed, and its calendar path is the page people see, used as the
link for events that carry none: `ICalScraper.for_feed("https://.../elriosf2")`.
Titles are kept whole (bar calendars name parties, not lineups). Used for El
Rio (Tockify). Asking a venue for its feed link is the cheapest way to add one.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Iterator, List, Optional, Tuple

from models import Event

from .base import BaseScraper

HORIZON = timedelta(days=180)
PRICE_NOTE = re.compile(
    r"\s*\((?:[^()]*\$\d[^()]*|free[^()]*)\)\s*$", re.I
)  # "($10 cover)", "(Free)"
Props = Dict[str, Tuple[List[str], str]]


def unescape(value: str) -> str:
    return re.sub(r"\\([\\,;nN])", lambda m: "\n" if m[1] in "nN" else m[1], value)


def vevents(text: str) -> Iterator[Props]:
    """Each VEVENT's properties: name -> (parameters, value); long lines unfolded."""
    text = re.sub(r"\r?\n[ \t]", "", text)
    for block in re.findall(r"BEGIN:VEVENT\r?\n(.*?)\r?\nEND:VEVENT", text, re.S):
        props: Props = {}
        for line in block.splitlines():
            name, sep, value = line.partition(":")
            if sep:
                key, *params = name.split(";")
                props.setdefault(key.upper(), (params, value))
        yield props


def start_stamp(params: List[str], value: str) -> str:
    """DTSTART as ISO: UTC ('...Z'), floating or TZID local (taken as the venue's), or a bare date."""
    value = value.strip()
    if "VALUE=DATE" in params or len(value) == 8:
        return f"{value[:4]}-{value[4:6]}-{value[6:8]}"
    if value.endswith("Z"):
        moment = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        return moment.isoformat()
    return datetime.strptime(value[:15], "%Y%m%dT%H%M%S").isoformat()


class ICalScraper(BaseScraper):
    FEED_URL: Optional[str] = None

    @classmethod
    def for_feed(cls, feed_url: str):
        name = re.sub(r"\W", "", feed_url.rstrip("/").rsplit("/", 1)[-1])
        return type(f"ICal{name}Scraper", (cls,), {"FEED_URL": feed_url})

    def scrape(self) -> List[Event]:
        # feeds repeat a weekly night for years ahead (El Rio's ran to 2031)
        today = date.today()
        last = today + HORIZON
        events = self.parse_events(self.fetch_page(self.FEED_URL))
        return self.dedupe_events(e for e in events if e and today <= e.date <= last)

    def parse_events(self, html_content: str) -> List[Event]:
        events = []
        for props in vevents(html_content):
            if props.get("STATUS", ([], ""))[1].strip().upper() == "CANCELLED":
                continue
            if "DTSTART" not in props:
                continue
            title = self.clean_text(unescape(props.get("SUMMARY", ([], ""))[1]))
            description = unescape(props.get("DESCRIPTION", ([], ""))[1])
            cost = self.extract_price_from_text(title) or self.extract_price_from_text(
                description
            )
            title = PRICE_NOTE.sub("", title)
            event_date, event_time = self.parse_iso_datetime(
                start_stamp(*props["DTSTART"])
            )
            url = props.get("URL", ([], ""))[1].strip() or self.venue.calendar_url
            events.append(self.make_event(event_date, event_time, [title], url, cost))
        return events

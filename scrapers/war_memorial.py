"""The city's War Memorial halls: Davies Symphony Hall and Herbst Theatre.

sfwarmemorial.org/calendar/ carries the booking calendar for every stage the
War Memorial runs, as one JSON array in the page (`var eventsData=[...]`): date
and time, the stage (`room_name`), the presenter, a genre ("Music", "Dance",
"Film", ...) and the presenter's own ticket page (`calendar_url`). The SF
Symphony's site sends automated visitors to a waiting room and its robots.txt
disallows everything, so this is the Symphony's schedule from the building's
owner instead. Each config entry picks a stage and the genres to keep:
`WarMemorialScraper.for_stage("DSH Stage", MUSIC | {"Film"})`.
"""

import json
import re
from datetime import date
from typing import FrozenSet, Iterable, List, Optional

from models import Event

from .base import BaseScraper, ScrapeError
from .yoshis import recase

EVENTS = re.compile(r"var\s+eventsData\s*=\s*\[")
MUSIC = frozenset({"Music", "Opera"})


class WarMemorialScraper(BaseScraper):
    STAGE: Optional[str] = None
    GENRES: FrozenSet[str] = MUSIC

    @classmethod
    def for_stage(cls, stage: str, genres: Iterable[str] = MUSIC):
        attrs = {"STAGE": stage, "GENRES": frozenset(genres)}
        name = re.sub(r"\W", "", stage)  # no backslash inside an f-string before 3.12
        return type(f"WarMemorial{name}Scraper", (cls,), attrs)

    def scrape(self) -> List[Event]:
        # the array holds the whole season so far; a matinee and an evening
        # show of one program are one listing
        today = date.today()
        upcoming = (e for e in super().scrape() if e.date >= today)
        return self.first_set_each_night(upcoming)

    def parse_events(self, html_content: str) -> List[Event]:
        match = EVENTS.search(html_content)
        if not match:
            raise ScrapeError("War Memorial calendar: no eventsData in the page")
        items, _ = json.JSONDecoder().raw_decode(html_content, match.end() - 1)
        events = []
        for item in items:
            if (
                item.get("room_name") != self.STAGE
                or item.get("genre") not in self.GENRES
            ):
                continue
            stamp = (item.get("date_time") or "").replace(" ", "T")
            event_date, event_time = self.parse_iso_datetime(stamp)
            # titles are in capitals ("HANDEL MESSIAH"); kept whole, since
            # "Disney and Pixar's Up: In Concert" is one program, not two acts
            title = recase(self.clean_text(item.get("activity_detail") or ""))
            url = item.get("calendar_url") or self.venue.calendar_url
            events.append(self.make_event(event_date, event_time, [title], url))
        return events

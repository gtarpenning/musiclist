"""Live Nation venue sites (The Fillmore, The Masonic).

Events sit in the page's Next.js data, with support acts; /shows also has them as
JSON-LD, without, which is the fallback. /shows stops at PAGE_LIMIT events, so a venue
with more than that is read on through its month pages, /shows/calendar/YYYY-MM.
"""

import json
import re
from datetime import date
from typing import List

from dateutil.relativedelta import relativedelta

from models import Event

from .base import HEADER_PROFILES, ScrapeError
from .jsonld import JsonLdScraper

PAGE_LIMIT = 36
MONTHS_AHEAD = 12
EMPTY_MONTHS = 2  # this many in a row is the end of the calendar

_CHUNK = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')


class LiveNationScraper(JsonLdScraper):
    def scrape(self) -> List[Event]:
        page = self.fetch_page()
        events = self.dedupe_events(self.parse_events(page))
        records = max(page.count("event_data_type"), page.count('"startDate"'))
        if not events or records < PAGE_LIMIT:
            return events
        listed = {e.url for e in events}
        month = max(e.date for e in events).replace(day=1)
        empty = 0
        for offset in range(MONTHS_AHEAD):
            try:
                found = self.parse_next_data(
                    self.fetch_month(month + relativedelta(months=offset))
                )
            except ScrapeError as e:
                # the site has a bot check; if it says no, keep what /shows gave us
                print(f"{self.venue.name}: later months unavailable ({e})")
                break
            events.extend(e for e in found if e.url not in listed)
            empty = 0 if found else empty + 1
            if empty == EMPTY_MONTHS:
                break
        return self.dedupe_events(events)

    def fetch_month(self, month: date) -> str:
        url = f"{self.find_calendar_url().rstrip('/')}/calendar/{month:%Y-%m}"
        cached = None if self.force_refresh else self.cache.get(self.venue.name, url)
        if cached:
            return cached
        content = self._get(url, headers=HEADER_PROFILES[0]).text
        self.cache.set(self.venue.name, url, content)
        return content

    def parse_events(self, html_content: str) -> List[Event]:
        return self.parse_next_data(html_content) or super().parse_events(html_content)

    def parse_next_data(self, html_content: str) -> List[Event]:
        data = "".join(json.loads(chunk) for chunk in _CHUNK.findall(html_content))
        decoder = json.JSONDecoder()
        events = []
        for m in re.finditer(r'"data":(?=\[\{"event_data_type")', data):
            try:
                records, _ = decoder.raw_decode(data, m.end())
            except json.JSONDecodeError:
                continue
            for record in records:
                event = self._to_event(self._as_jsonld(record))
                if event:
                    events.append(event)
        return events

    @staticmethod
    def _as_jsonld(record: dict) -> dict:
        cancelled = str(record.get("status_code", "")).lower().startswith("cancel")
        return {
            "name": record.get("name"),
            "startDate": record.get("datetime_local") or record.get("start_date_local"),
            "url": record.get("url"),
            "performer": record.get("artists"),
            "eventStatus": "EventCancelled" if cancelled else "",
        }

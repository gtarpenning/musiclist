"""WordPress calendars built on The Events Calendar, read through its REST API.

The plugin serves /wp-json/tribe/events/v1/events: upcoming events with start
time, cost and page, 50 at a time. Used for Mr. Tipple's, which lists each set
as its own event (kept once a night, at the first set).
"""

import html
import re
from typing import List
from urllib.parse import urljoin

from models import Event

from .base import BaseScraper

PATH = "/wp-json/tribe/events/v1/events"
PER_PAGE = 50
MAX_PAGES = 6
CANCELLED = re.compile(r"\b(cancel+ed|postponed)\b", re.I)


class TribeEventsScraper(BaseScraper):
    def scrape(self) -> List[Event]:
        url = urljoin(self.venue.base_url, PATH)
        events, page, pages = [], 1, 1
        while page <= min(pages, MAX_PAGES):
            data = self.fetch_json(url, params={"per_page": PER_PAGE, "page": page})
            events.extend(self.parse_items(data.get("events") or []))
            pages = data.get("total_pages") or 1
            page += 1
        return self.first_set_each_night(self.dedupe_events(e for e in events if e))

    def parse_items(self, items: list) -> List[Event]:
        events = []
        for item in items:
            title = self.clean_text(html.unescape(item.get("title") or ""))
            if not title or CANCELLED.search(title):
                continue
            stamp = (item.get("start_date") or "").replace(" ", "T")
            event_date, event_time = self.parse_iso_datetime(stamp)
            if item.get("all_day"):
                event_time = None
            cost = self.extract_price_from_text(html.unescape(item.get("cost") or ""))
            artists = self.split_lineup(title) or [title]
            events.append(
                self.make_event(event_date, event_time, artists, item.get("url"), cost)
            )
        return events

    def parse_events(
        self, html_content: str
    ) -> List[Event]:  # scrape() reads JSON instead
        return []

"""The Midway (themidwaysf.com/events): server-rendered rows, one per show.

Each `li[data-cr-event-item]` has its full date, a "Room / 9:00 PM / 21+"
stamp, the name and a "From $30" price. The site dropped its Event JSON-LD in
a December 2026 redesign. The Midway also promotes shows elsewhere: the Pier 80
warehouse next door stays listed here (as the site does), with the place in
its name; the SF Mint, across town, is left out.
"""

import re
from typing import List
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from models import Event

from .base import BaseScraper

ELSEWHERE = re.compile(r"\bmint\b", re.I)
NEXT_DOOR = "Pier 80 Warehouse"


class MidwayScraper(BaseScraper):
    def parse_events(self, html_content: str) -> List[Event]:
        soup = BeautifulSoup(html_content, "lxml")
        events = []
        for row in soup.select("li[data-cr-event-item]"):
            room = row.get("data-cr-room") or ""
            link = row.select_one(".event-row__name a[href]")
            if not link or ELSEWHERE.search(room):
                continue
            title = self.clean_text(link.get_text(" "))
            # "Daily Bread - Vanishing Point Tour" -> the act
            title = re.sub(r"\s+-\s+[^-]*\btour\b.*$", "", title, flags=re.I)
            if room == NEXT_DOOR:
                title = f"{title} (at {NEXT_DOOR})"
            event = self.make_event(
                self.parse_date_text(self._text(row, ".event-row__full-date")),
                self.parse_time_ampm(self._text(row, ".event-row__stamp")),
                [title],
                urljoin(self.venue.base_url, link["href"]),
                self.extract_price_from_text(self._text(row, ".event-price")),
            )
            if event:
                events.append(event)
        return events

    def _text(self, row, selector: str) -> str:
        found = row.select_one(selector)
        return self.clean_text(found.get_text(" ")) if found else ""

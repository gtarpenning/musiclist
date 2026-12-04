"""Turntable Tickets storefronts (<venue>.turntabletickets.com), read through the call the page makes.

The storefront's calendar asks /api/performance/?booking=true&pagination=false
for every upcoming performance: a UTC start time, and the show's name and blurb
(which carries the prices). Each performance has its own ticket page at
/p/<id>. Used for Black Cat, which sells each set as its own performance (kept
once a night, at the first set).
"""

from typing import List
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from models import Event

from .base import BaseScraper

PATH = "/api/performance/"


class TurntableScraper(BaseScraper):
    def scrape(self) -> List[Event]:
        data = self.fetch_json(
            urljoin(self.venue.base_url, PATH),
            params={"booking": "true", "pagination": "false"},
            headers={"Accept": "application/json"},
        )
        items = (data.get("results") or []) if isinstance(data, dict) else data
        events = self.parse_performances(items)
        return self.first_set_each_night(self.dedupe_events(e for e in events if e))

    def parse_performances(self, items: list) -> List[Event]:
        events = []
        for item in items:
            show = item.get("show") or {}
            title = self.clean_text(show.get("name") or "")
            event_date, event_time = self.parse_iso_datetime(item.get("datetime") or "")
            url = (
                urljoin(self.venue.base_url, f"/p/{item['id']}")
                if item.get("id")
                else None
            )
            blurb = BeautifulSoup(show.get("description") or "", "lxml").get_text(" ")
            artists = self.split_lineup(title) or [title]
            events.append(
                self.make_event(
                    event_date,
                    event_time,
                    artists,
                    url,
                    self.extract_price_from_text(blurb),
                )
            )
        return events

    def parse_events(
        self, html_content: str
    ) -> List[Event]:  # scrape() reads JSON instead
        return []

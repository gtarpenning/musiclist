"""The UC Theatre (Berkeley): a Webflow site listing each show as a tile.

theuctheatre.org/events has one `.shows-collection-item` per show: the month
and day in `.date-div` ("Dec" / "04", no year), `.name-listing` (headliner),
`.support-listing`, "Show: 7:30 pm", and the price on the ticket button's
`data-ucbase` ("$30.00 + Fees").
"""

import re
from typing import List
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from models import Event

from .base import BaseScraper

SHOW = re.compile(r"Show:\s*(\d{1,2}(?::\d{2})?\s*[ap]m)", re.I)
DOORS = re.compile(r"Doors:\s*(\d{1,2}(?::\d{2})?\s*[ap]m)", re.I)


class UCTheatreScraper(BaseScraper):
    def parse_events(self, html_content: str) -> List[Event]:
        soup = BeautifulSoup(html_content, "lxml")
        tiles = []
        for tile in soup.select(".shows-collection-item"):
            when = [h.get_text(strip=True) for h in tile.select(".date-div h1")]
            parts = self.parse_month_day(" ".join(when[:2])) if len(when) >= 2 else None
            if parts:
                tiles.append((tile, parts))
        # the listing is in date order, so years resolve across the Dec -> Jan wrap
        dates = self.assign_years_in_order([parts for _, parts in tiles])
        events = []
        for (tile, _), event_date in zip(tiles, dates):
            name = tile.select_one(".name-listing")
            link = tile.select_one("a[href*='/shows/']")
            if not (name and link):
                continue
            text = tile.get_text(" ", strip=True)
            clock = SHOW.search(text) or DOORS.search(text)
            support = tile.select_one(".support-listing")
            artists = [self.clean_text(name.get_text(" "))]
            if support:
                artists += self.split_lineup(support.get_text(" "))
            price = tile.select_one("[data-ucbase]")
            cost = self.extract_price_from_text(price["data-ucbase"]) if price else None
            events.append(
                self.make_event(
                    event_date,
                    self.parse_time_ampm(clock[1]) if clock else None,
                    artists,
                    urljoin(self.venue.base_url, link["href"]),
                    cost,
                )
            )
        return events

"""WordPress.com calendars made with the Simple Events plugin, read through the REST API.

The plugin keeps each show as an `se-event` post. /wp-json/wp/v2/se-event lists
them newest post first, with the show's start in `meta.se_event_date_start`
(Unix seconds). Shows are posted a few weeks ahead, so the newest 100 posts hold
every upcoming one (Keys had 30 of them among its newest 63 of 634, Dec 2026).
Used for Keys Jazz Bistro.
"""

import html
import re
from datetime import date, datetime, timezone
from typing import List
from urllib.parse import urljoin

from models import Event

from .base import BaseScraper

PATH = "/wp-json/wp/v2/se-event"
SET_LABEL = re.compile(r"^(?:early|late)\s+(?:set|show)\s*:\s*", re.I)


class SimpleEventsScraper(BaseScraper):
    def scrape(self) -> List[Event]:
        posts = self.fetch_json(
            urljoin(self.venue.base_url, PATH),
            params={
                "per_page": 100,
                "orderby": "date",
                "order": "desc",
                "_fields": "title,link,meta",
            },
        )
        today = date.today()
        events = self.parse_posts(posts if isinstance(posts, list) else [])
        return self.dedupe_events(e for e in events if e and e.date >= today)

    def parse_posts(self, posts: list) -> List[Event]:
        events = []
        for post in posts:
            meta = post.get("meta") or {}
            try:
                start = int(meta.get("se_event_date_start") or 0)
            except (TypeError, ValueError):
                continue
            if not start:
                continue
            stamp = datetime.fromtimestamp(start, timezone.utc).isoformat()
            event_date, event_time = self.parse_iso_datetime(stamp)
            if meta.get("se_event_hide_start_time"):
                event_time = None
            rendered = (post.get("title") or {}).get("rendered") or ""
            # "Late Set: Simon Rowe Organ Trio" is the trio's own show
            title = SET_LABEL.sub("", self.clean_text(html.unescape(rendered)))
            artists = self.split_lineup(title) or [title]
            events.append(
                self.make_event(event_date, event_time, artists, post.get("link"))
            )
        return events

    def parse_events(
        self, html_content: str
    ) -> List[Event]:  # scrape() reads JSON instead
        return []

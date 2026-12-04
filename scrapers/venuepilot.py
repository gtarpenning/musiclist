"""VenuePilot calendars, read through the public GraphQL query their widget makes.

A venue's site embeds VenuePilot's calendar widget with its account id
(`accountIds: [1228]` in the page); the widget asks www.venuepilot.co/graphql
for that account's upcoming events, with no key. Used for Ashkenaz and the
Ivy Room. Each config entry names its account: `VenuePilotScraper.for_account(1228)`.
"""

import json
from datetime import date
from typing import List, Optional

import requests

from models import Event

from .base import HEADER_PROFILES, REQUEST_TIMEOUT, BaseScraper, ScrapeError

API = "https://www.venuepilot.co/graphql"
QUERY = """query ($accountIds: [Int!]!, $startDate: String!, $page: Int) {
  paginatedEvents(arguments: {accountIds: $accountIds, startDate: $startDate, page: $page}) {
    collection { name date doorTime startTime support ticketsUrl status artists { name } }
    metadata { totalPages }
  }
}"""
MAX_PAGES = 5
CONNECTORS = {"and", "the", "of", "&", "y", "de", "la", "n'", "w/", "with", "x"}


def looks_like_name(text: str) -> bool:
    """'Joe Rut', 'Bobby Joe Ebola and the Children MacNuggits' yes; 'genre - garage', 'original art' no."""
    words = text.split()
    return 0 < len(words) <= 8 and all(
        w[0].isupper() or w[0].isdigit() or w.lower() in CONNECTORS for w in words
    )


class VenuePilotScraper(BaseScraper):
    ACCOUNT_ID: Optional[int] = None
    # whether the event's "support" line names acts (the Ivy Room) or is a
    # subtitle ("A Grateful Dead Night" at Ashkenaz)
    SUPPORT_ACTS = True

    @classmethod
    def for_account(cls, account_id: int, support_acts: bool = True):
        attrs = {"ACCOUNT_ID": account_id, "SUPPORT_ACTS": support_acts}
        return type(f"VenuePilot{account_id}Scraper", (cls,), attrs)

    def scrape(self) -> List[Event]:
        events, page, pages = [], 1, 1
        while page <= min(pages, MAX_PAGES):
            data = self._query(page)
            events.extend(self.parse_collection(data.get("collection") or []))
            pages = (data.get("metadata") or {}).get("totalPages") or 1
            page += 1
        return self.dedupe_events(e for e in events if e)

    def _query(self, page: int) -> dict:
        variables = {
            "accountIds": [self.ACCOUNT_ID],
            "startDate": date.today().isoformat(),
            "page": page,
        }
        key = f"{API}?{json.dumps(variables, sort_keys=True)}"
        cached = None if self.force_refresh else self.cache.get(self.venue.name, key)
        if cached:
            body = cached
        else:
            headers = dict(HEADER_PROFILES[0], **{"Content-Type": "application/json"})
            try:
                response = requests.post(
                    API,
                    json={"query": QUERY, "variables": variables},
                    headers=headers,
                    timeout=REQUEST_TIMEOUT,
                )
                response.raise_for_status()
            except requests.RequestException as e:
                raise ScrapeError(f"Failed to fetch {API}: {e}")
            body = response.text
            self.cache.set(self.venue.name, key, body)
        payload = json.loads(body)
        if payload.get("errors"):
            raise ScrapeError(f"VenuePilot: {payload['errors'][0].get('message')}")
        return (payload.get("data") or {}).get("paginatedEvents") or {}

    def parse_collection(self, items: list) -> List[Event]:
        events = []
        for item in items:
            if "cancel" in (item.get("status") or "").lower():
                continue
            event_date, _ = self.parse_iso_datetime(item.get("date") or "")
            clock = item.get("startTime") or item.get("doorTime") or ""
            _, event_time = self.parse_iso_datetime(f"{item.get('date')}T{clock}")
            names = [a["name"] for a in item.get("artists") or [] if a.get("name")]
            title = self.clean_text(item.get("name") or "")
            artists = (names or [title]) + self.support_acts(item.get("support") or "")
            events.append(
                self.make_event(event_date, event_time, artists, item.get("ticketsUrl"))
            )
        return events

    def support_acts(self, text: str) -> List[str]:
        """The support line, when it lists acts; venues also put a genre line or a blurb there."""
        acts = self.split_lineup(text.replace("•", ",")) if self.SUPPORT_ACTS else []
        if acts and all(looks_like_name(a) for a in acts):
            return acts
        return []

    def parse_events(
        self, html_content: str
    ) -> List[Event]:  # scrape() reads JSON instead
        return []

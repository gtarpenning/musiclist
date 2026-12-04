"""Yoshi's (Oakland jazz club): its own CMS, no feed or JSON-LD.

/events lists each night as `ul.eventListings > li` (a `p.date` "November 28,
2026" and the act in capitals, linking to the show's page); a run of nights
shares one page. Each show page has the set times and prices: one
`li.event-indv` per set (an h3 date, "Doors: 7:00 PM / Show: 7:30 PM", a
price), or for a single set `.event-meat`'s `p.bigdate` and `h2.bigtime`
and the price under "Buy Tickets". A night with two sets is one event at the first set's time.
"""

import re
from datetime import date, time
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from models import Event

from .base import BaseScraper, ScrapeError

SHOW_TIME = re.compile(r"Show:\s*(\d{1,2}(?::\d{2})?\s*[AP]M)", re.I)
# words left alone when a name in capitals is recased ("DJ", "II"), and small words
# lowercased inside one ("Sylvia Anderson feat Darrel Walls and ...")
KEEP_CAPS = {"DJ", "MC", "II", "III", "IV", "USA", "UK", "NYC", "SF", "R&B", "BBQ"}
SMALL_WORDS = {"a", "an", "and", "at", "by", "feat", "feat.", "for", "in", "of", "on", "the", "to", "with", "w/"}  # fmt: skip


LETTERS = re.compile(
    r"[^\W\d_]+(?:['’][^\W\d_]+)?"
)  # "JETÉ", "MELBA'S", "SEUSS’S", each part of "JEAN-LUC"


def recase(name: str) -> str:
    """'SHEILA E.' -> 'Sheila E.'; names that aren't all capitals are left as written."""
    if not name.isupper():
        return name
    words = []
    for i, word in enumerate(name.split()):
        if word in KEEP_CAPS:
            words.append(word)
        elif i and word.lower() in SMALL_WORDS:
            words.append(word.lower())
        else:
            word = LETTERS.sub(
                lambda m: m[0].capitalize(), word
            )  # "Melba's", "O'brien"
            words.append(
                re.sub(r"\b(O'|Mc)([a-z])", lambda m: m[1] + m[2].upper(), word)
            )
    return " ".join(words)


class YoshisScraper(BaseScraper):
    def scrape(self) -> List[Event]:
        events = self.parse_events(self.fetch_page())
        sets: Dict[str, Dict[date, Tuple[Optional[time], Optional[str]]]] = {}
        for url in dict.fromkeys(e.url for e in events):
            try:
                sets[url] = self.parse_sets(self.fetch_page(url))
            except ScrapeError:
                sets[url] = {}  # keep the night, without a time
        for e in events:
            e.time, e.cost = sets[e.url].get(e.date, (None, None))
        return events

    def parse_events(self, html_content: str) -> List[Event]:
        """Each night on the list page, without set times (scrape() adds them)."""
        soup = BeautifulSoup(html_content, "lxml")
        events = []
        for li in soup.select("ul.eventListings > li"):
            when, link = li.select_one("p.date"), li.select_one("h2 a[href]")
            if not when or not link:
                continue
            name = recase(self.clean_text(link.get_text(" ")))
            url = urljoin(self.venue.base_url, link["href"])
            events.append(
                self.make_event(
                    self.parse_date_text(when.get_text(" ")), None, [name], url
                )
            )
        return self.dedupe_events(e for e in events if e)

    def parse_sets(
        self, html_content: str
    ) -> Dict[date, Tuple[Optional[time], Optional[str]]]:
        """date -> (first set's start, its price) from a show page."""
        soup = BeautifulSoup(html_content, "lxml")
        rows = [
            (li.select_one("h3"), li.select_one(".topline"), li.select_one(".price"))
            for li in soup.select("li.event-indv")
        ]
        if not rows:
            tix = soup.select_one(".buy-tix")
            price = next(
                (p for p in tix.find_all("p") if "$" in p.get_text()), None
            ) if tix else None  # fmt: skip
            # scoped: the mailing-list sign-up is a p.bigdate too
            rows = [
                (
                    soup.select_one(".event-meat .bigdate"),
                    soup.select_one(".event-meat .bigtime"),
                    price,
                )
            ]
        found = {}
        for day_el, time_el, price_el in rows:
            day = self.parse_date_text(day_el.get_text(" ")) if day_el else None
            m = SHOW_TIME.search(time_el.get_text(" ")) if time_el else None
            start = self.parse_time_ampm(m[1]) if m else None
            price = (
                self.extract_price_from_text(price_el.get_text(" "))
                if price_el
                else None
            )
            if day and (
                day not in found
                or (start and (found[day][0] is None or start < found[day][0]))
            ):
                found[day] = (start, price)
        return found

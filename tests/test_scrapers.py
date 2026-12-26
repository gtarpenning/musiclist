"""Offline tests for the shared scrapers, date logic, pruning and numbering.

Fixtures are small hand-written snippets that mirror each platform's
markup (TicketWeb, SeeTickets, JSON-LD, DICE, Café du Nord, Gray Area),
so these run without the network. `music doctor` covers the live sites.
"""

import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, time, timedelta
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from models import Event, Venue
from scrapers.base import BaseScraper
from scrapers.bill_graham import AnotherPlanetScraper
from scrapers.cafe_du_nord import CafeDuNordScraper, SwedishAmericanHallScraper
from scrapers.dice import DiceScraper
from scrapers.gray_area import GrayAreaScraper
from scrapers.jsonld import JsonLdScraper
from scrapers.livenation import PAGE_LIMIT, LiveNationScraper
from scrapers.seetickets import SeeTicketsScraper
from scrapers.midway import MidwayScraper
from scrapers.squarespace import SquarespaceScraper
from scrapers.ticketweb import TicketWebScraper
from scrapers.uc_theatre import UCTheatreScraper
from scrapers.ical import ICalScraper
from scrapers.simple_events import SimpleEventsScraper
from scrapers.tribe_events import TribeEventsScraper
from scrapers.turntable import TurntableScraper
from scrapers.venuepilot import VenuePilotScraper
from scrapers.war_memorial import MUSIC as WAR_MEMORIAL_MUSIC, WarMemorialScraper
from scrapers.base import ScrapeError
from scrapers.yoshis import YoshisScraper, recase
from storage.database import Database


def venue(name="Test Venue", base="https://example.com"):
    return Venue(name=name, base_url=base, calendar_path="/calendar/")


class PlainScraper(BaseScraper):
    def parse_events(self, html_content):
        return []


class DateLogicTest(unittest.TestCase):
    def setUp(self):
        self.s = PlainScraper(venue())
        self.today = date(2026, 11, 15)

    def order(self, pairs, previous=None):
        return self.s.assign_years_in_order(
            [(m, d, None) for m, d in pairs], previous=previous, today=self.today
        )

    def test_parse_month_day_formats(self):
        p = self.s.parse_month_day
        self.assertEqual(p("11.15"), (11, 15, None))
        self.assertEqual(p("Sun, Nov 15"), (11, 15, None))
        self.assertEqual(p("Tuesday, November 17, 2026"), (11, 17, 2026))
        self.assertEqual(p("15 Nov 2026"), (11, 15, 2026))
        self.assertEqual(p("2027-01-04"), (1, 4, 2027))
        self.assertEqual(p("11/15/26"), (11, 15, 2026))
        self.assertIsNone(p("TBA"))
        self.assertIsNone(p("13.40"))

    def test_series_that_started_recently_stays_this_year(self):
        # A weekly night listed from two weeks ago must not jump to next year
        self.assertEqual(
            self.order([(11, 1), (11, 8), (11, 15)]),
            [date(2026, 11, d) for d in (1, 8, 15)],
        )

    def test_listing_wraps_into_next_year(self):
        got = self.order([(11, 20), (12, 31), (1, 2), (10, 20)])
        self.assertEqual(
            got,
            [
                date(2026, 11, 20),
                date(2026, 12, 31),
                date(2027, 1, 2),
                date(2027, 10, 20),
            ],
        )

    def test_first_entry_months_ago_means_next_year(self):
        self.assertEqual(self.order([(5, 20)]), [date(2027, 5, 20)])

    def test_new_year_lookback(self):
        s = self.s.assign_years_in_order(
            [(12, 28, None), (1, 5, None)], today=date(2027, 1, 3)
        )
        self.assertEqual(s, [date(2026, 12, 28), date(2027, 1, 5)])

    def test_small_backstep_is_not_a_wrap(self):
        # Interleaved lists step back a few days; that must not add a year
        self.assertEqual(
            self.order([(11, 20), (11, 18)]), [date(2026, 11, 20), date(2026, 11, 18)]
        )

    def test_explicit_year_wins_and_carries(self):
        got = self.s.assign_years_in_order(
            [(3, 1, 2027), (3, 5, None)], today=self.today
        )
        self.assertEqual(got, [date(2027, 3, 1), date(2027, 3, 5)])

    def test_previous_carries_across_pages(self):
        self.assertEqual(
            self.order([(1, 9)], previous=date(2026, 12, 30)), [date(2027, 1, 9)]
        )

    def test_parse_iso_datetime_converts_to_pacific(self):
        d, t = self.s.parse_iso_datetime("2026-11-21T04:00:00Z")
        self.assertEqual((d, t), (date(2026, 11, 20), time(20, 0)))
        d, t = self.s.parse_iso_datetime("2026-11-20T00:00:00-08:00")
        self.assertEqual((d, t), (date(2026, 11, 20), None))  # midnight = no time given

    def test_split_lineup(self):
        split = self.s.split_lineup
        self.assertEqual(
            split("Armored Saint/ Metal Church, Livekill"),
            ["Armored Saint", "Metal Church", "Livekill"],
        )
        self.assertEqual(split("AC/DC"), ["AC/DC"])
        self.assertEqual(split("Simon & Garfunkel"), ["Simon & Garfunkel"])
        self.assertEqual(split("with Foo + Bar"), ["Foo", "Bar"])

    def test_dedupe_artists_cleans_lineups(self):
        dedupe = self.s.dedupe_artists
        # plugin field labels are dropped
        self.assertEqual(
            dedupe(["Margaret Glaspy", "Supporting Talent: Anna Tivel"]),
            ["Margaret Glaspy", "Anna Tivel"],
        )
        # a "support" entry that only restates the headliner is dropped
        self.assertEqual(dedupe(["Starpine", "Starpine : LIVE"]), ["Starpine"])
        self.assertEqual(dedupe(["KAUFMANN", "Kaufmann (DE)"]), ["KAUFMANN"])
        self.assertEqual(
            dedupe(["Chelsea Cutler", "Chelsea Cutler - IS THIS THE END? Tour"]),
            ["Chelsea Cutler"],
        )
        self.assertEqual(dedupe(["Bob", "Bob Mould"]), ["Bob", "Bob Mould"])
        # comma-joined entries dedupe the way storage will split them
        self.assertEqual(
            dedupe(["HUG", "Devendra Banhart, Noah Georgeson", "Noah Georgeson"]),
            ["HUG", "Devendra Banhart", "Noah Georgeson"],
        )

    def test_parse_time_and_price(self):
        self.assertEqual(self.s.parse_time_ampm("Show 8pm"), time(20, 0))
        self.assertEqual(self.s.parse_time_ampm("7:30 PM"), time(19, 30))
        self.assertEqual(self.s.extract_price_from_text("$15 - $25"), "$15 - $25")
        self.assertEqual(self.s.extract_price_from_text("FREE w/ RSVP"), "Free")


TICKETWEB_PAGE = """
<div class="tw-section"><div class="tw-event-date">11.29</div>
  <div class="tw-name"><a href="/tm-event/headliner/">Headliner</a></div>
  <div class="tw-attractions"><span>Opener One</span><span>Opener Two</span></div>
  <span class="tw-event-time">Show: 8:00 pm</span><span class="tw-price">$20.00</span></div>
<div class="tw-section"><div class="tw-event-date">12.31</div>
  <div class="tw-name"><a href="/tm-event/nye/">NYE Party</a></div>
  <span class="tw-event-door-time">Doors: 9:00 pm</span></div>
<div class="tw-section"><div class="tw-event-date">01.02</div>
  <div class="tw-name"><a href="/tm-event/jan/">January Band</a></div></div>
<a class="next page-numbers" href="/calendar/page/2/">Next</a>
"""


class TicketWebTest(unittest.TestCase):
    def test_parse_sections_and_year_wrap(self):
        s = TicketWebScraper(venue())
        with patch.object(
            BaseScraper,
            "anchor_date",
            staticmethod(lambda m, d, today=None: date(2026, m, d)),
        ):
            events = s.parse_events(TICKETWEB_PAGE)
        self.assertEqual(
            [e.date for e in events],
            [date(2026, 11, 29), date(2026, 12, 31), date(2027, 1, 2)],
        )
        first = events[0]
        self.assertEqual(first.artists, ["Headliner", "Opener One", "Opener Two"])
        self.assertEqual(first.url, "https://example.com/tm-event/headliner/")
        self.assertEqual(first.time, time(20, 0))
        self.assertEqual(first.cost, "$20.00")
        self.assertEqual(events[1].time, time(21, 0))  # door time fallback

    def test_next_page(self):
        s = TicketWebScraper(venue())
        nxt = s._next_page(TICKETWEB_PAGE, "https://example.com/calendar/")
        self.assertEqual(nxt, "https://example.com/calendar/page/2/")


SEETICKETS_PAGE = """
<div class="seetickets-list-event-container">
  <p class="event-title"><a href="https://wl.seetickets.us/event/big-show/1">Big Show</a></p>
  <p class="headliners">Big Show</p><p class="supporting-talent">Small Band, Tiny Band</p>
  <p class="event-date">Fri Dec 4</p><span class="see-showtime">8:00PM</span>
  <span class="ages-price">21+ | $25.00</span></div>
<div class="seetickets-calendar-year-month-container">December 2026</div>
<table class="seetickets-calendar"><tr>
 <td><div class="date-number">04</div>
   <div class="seetickets-calendar-event-container">
     <div class="seetickets-calendar-event-title"><a href="https://wl.seetickets.us/event/big-show/1">Big Show</a></div>
     <div class="seetickets-calendar-event-date">Show 8:00PM</div></div>
   <div class="seetickets-calendar-event-container">
     <div class="seetickets-calendar-event-title"><a href="https://wl.seetickets.us/event/private/2">Private Event</a></div></div></td>
 <td><div class="date-number">05</div>
   <div class="seetickets-calendar-event-container">
     <div class="seetickets-calendar-event-title"><a href="https://wl.seetickets.us/event/grid/3">Grid Act/ Other Act, Third</a></div>
     <div class="seetickets-calendar-event-date">Show 7:00PM</div></div>
   <div class="seetickets-calendar-event-container">
     <div class="seetickets-calendar-event-title"><a href="https://wl.seetickets.us/event/x/4">*CANCELLED* Gone Band</a></div></div></td>
</tr></table>
"""


class SeeTicketsTest(unittest.TestCase):
    def test_grid_merged_with_list_details(self):
        events = SeeTicketsScraper(venue()).parse_events(SEETICKETS_PAGE)
        self.assertEqual(len(events), 2)  # private + cancelled skipped
        big, grid = events
        self.assertEqual(big.date, date(2026, 12, 4))
        self.assertEqual(big.artists, ["Big Show", "Small Band", "Tiny Band"])
        self.assertEqual(big.cost, "$25.00")
        self.assertEqual(big.time, time(20, 0))
        self.assertEqual(grid.artists, ["Grid Act", "Other Act", "Third"])
        self.assertEqual(grid.time, time(19, 0))


JSONLD_PAGE = """<script type="application/ld+json">%s</script>""" % json.dumps(
    {
        "@graph": [
            {
                "@type": "MusicEvent",
                "name": "Star Act - The Big World Tour",
                "startDate": "2026-12-12T20:00:00-08:00",
                "url": "https://example.com/e/star",
                "performer": [{"name": "Star Act"}, {"name": "Support Act"}],
                "offers": [{"price": "45.00"}, {"price": "89.50"}],
            },
            {
                "@type": "Event",
                "name": "Parking: Star Act",
                "startDate": "2026-12-12T18:00:00-08:00",
                "url": "/p",
            },
            {
                "@type": "Event",
                "name": "Star Act - SIX (6) Show Ticket",
                "startDate": "2026-12-12T18:00:00-08:00",
                "url": "/6",
            },
            {
                "@type": "MusicEvent",
                "name": "Rapper: The Joyrider Tour",
                "startDate": "2026-12-14T20:00:00-08:00",
                "url": "/r",
            },
            {
                "@type": "Event",
                "name": "Cancelled Act",
                "startDate": "2026-12-13T20:00:00-08:00",
                "url": "/c",
                "eventStatus": "https://schema.org/EventCancelled",
            },
        ]
    }
)


class JsonLdTest(unittest.TestCase):
    def test_events_skip_upsells_and_cancellations(self):
        events = JsonLdScraper(venue()).parse_events(JSONLD_PAGE)
        self.assertEqual([e.artists[0] for e in events], ["Star Act", "Rapper"])
        e = events[0]
        self.assertEqual(e.artists, ["Star Act", "Support Act"])
        self.assertEqual((e.date, e.time), (date(2026, 12, 12), time(20, 0)))
        self.assertEqual(e.cost, "$45-$89.50")


class LiveNationTest(unittest.TestCase):
    @staticmethod
    def month_page(*shows):
        records = [
            {
                "event_data_type": "discovery",
                "name": name,
                "url": f"https://tm.example/{name}",
                "datetime_local": f"{day}T{clock}-07:00",
                "status_code": status,
                "artists": [{"name": a} for a in acts],
            }
            for name, day, clock, status, acts in shows
        ]
        data = '1f:["$",{"data":%s}]' % json.dumps(records, separators=(",", ":"))
        # Next.js splits its data across pushes at arbitrary points
        cut = len(data) // 2
        return "".join(
            f"<script>self.__next_f.push([1,{json.dumps(part)}])</script>"
            for part in (data[:cut], data[cut:])
        )

    def scraper(self, listed, months):
        s = LiveNationScraper(venue())
        items = [
            {
                "@type": "MusicEvent",
                "name": f"Act {i}",
                "startDate": "2027-04-22T20:00:00",
                "url": f"https://tm.example/Act {i}",
            }
            for i in range(listed)
        ]
        page = f'<script type="application/ld+json">{json.dumps(items)}</script>'
        s.fetch_page = lambda url=None: page
        self.asked = []

        def fetch_month(month):
            self.asked.append(f"{month:%Y-%m}")
            if month not in months:
                return ""
            if months[month] is None:
                raise ScrapeError("HTTP 429")
            return months[month]

        s.fetch_month = fetch_month
        return s

    def test_month_page(self):
        page = self.month_page(
            (
                "An Evening with Wilco - 5 Show Ticket",
                "2027-05-09",
                "00:00:01",
                "onsale",
                ["Wilco"],
            ),
            (
                "DIIV: ZIRP! The World ",
                "2027-05-02",
                "20:00:00",
                "onsale",
                ["DIIV", "deer park"],
            ),
            ("Off", "2027-05-03", "20:00:00", "cancelled", ["Off"]),
        )
        (e,) = LiveNationScraper(venue()).parse_events(page)
        self.assertEqual((e.date, e.time), (date(2027, 5, 2), time(20, 0)))
        self.assertEqual(e.artists, ["DIIV", "deer park"])

    def test_full_listing_continues_into_later_months(self):
        april = self.month_page(
            ("Act 0", "2027-04-22", "20:00:00", "onsale", ["Act 0", "Opener"])
        )
        june = self.month_page(("Later", "2027-06-02", "20:00:00", "onsale", ["Later"]))
        s = self.scraper(PAGE_LIMIT, {date(2027, 4, 1): april, date(2027, 6, 1): june})
        events = s.scrape()
        self.assertEqual(len(events), PAGE_LIMIT + 1)  # Act 0 isn't doubled
        self.assertEqual(events[-1].artists, ["Later"])
        self.assertEqual(self.asked[-1], "2027-08")  # two empty months end it

    def test_short_listing_or_refusal_keeps_the_listing(self):
        self.assertEqual(len(self.scraper(5, {}).scrape()), 5)
        self.assertEqual(self.asked, [])
        s = self.scraper(PAGE_LIMIT, {date(2027, 4, 1): None})
        self.assertEqual(len(s.scrape()), PAGE_LIMIT)
        self.assertEqual(self.asked, ["2027-04"])


class DiceTest(unittest.TestCase):
    def test_widget_config_and_event(self):
        s = DiceScraper(venue())
        page = "<script>DiceEventListWidget.create({&quot;apiKey&quot;:&quot;k123&quot;,&quot;venues&quot;:[&quot;Kilowatt&quot;]})</script>"
        self.assertEqual(s.widget_config(page)["apiKey"], "k123")
        item = {
            "name": "Loud Band",
            "date": "2026-12-02T03:30:00Z",
            "url": "https://dice.fm/event/abc",
            "artists": ["Loud Band", "Quiet Band"],
            "ticket_types": [{"price": {"total": 1500}}, {"price": {"total": 2000}}],
        }
        e = s._to_event(item)
        self.assertEqual(e.artists, ["Loud Band", "Quiet Band"])
        self.assertEqual((e.date, e.time), (date(2026, 12, 1), time(19, 30)))
        self.assertEqual(e.cost, "$15-$20")
        self.assertIsNone(s._to_event({**item, "flags": ["cancelled"]}))
        linkout = {**item, "url": None, "external_url": "https://tixr.com/e/1"}
        self.assertEqual(s._to_event(linkout).url, "https://tixr.com/e/1")


CAFE_PAGE = """
<li class="bill-card" data-room="cdn"><time class="bill-card__date" datetime="2026-11-20T20:00:00-08:00"></time>
  <h3 class="bill-card__name"><a href="/shows/a">Room Act</a></h3>
  <div class="bill-card__support"><span class="act">Opener</span></div></li>
<li class="bill-card" data-room="sah"><time class="bill-card__date" datetime="2026-11-21T19:00:00-08:00"></time>
  <h3 class="bill-card__name"><a href="/shows/b">Hall Act</a></h3></li>
"""


MIDWAY_PAGE = """
<li data-cr-event-item data-cr-room="RiDE"><time class="event-row__full-date">Feb 26, 2027</time>
  <p class="event-row__stamp">RiDE / 9:00 PM / 21+</p>
  <h3 class="event-row__name"><a href="/events/daily-bread">Daily Bread - Vanishing Point Tour</a></h3>
  <span class="event-price">From $32.35</span></li>
<li data-cr-event-item data-cr-room="Pier 80 Warehouse"><time class="event-row__full-date">Dec 31, 2026</time>
  <p class="event-row__stamp">Pier 80 Warehouse / 5:00 PM / 18+</p>
  <h3 class="event-row__name"><a href="/events/kali">Kali Uchis NYE</a></h3></li>
<li data-cr-event-item data-cr-room="The SF Mint"><time class="event-row__full-date">May 29, 2027</time>
  <h3 class="event-row__name"><a href="/events/mk">MK @ The SF Mint</a></h3></li>
"""


class MidwayTest(unittest.TestCase):
    def test_rows_and_rooms_elsewhere(self):
        s = MidwayScraper(venue("The Midway", "https://themidwaysf.com"))
        bread, kali = s.parse_events(MIDWAY_PAGE)
        self.assertEqual(bread.artists, ["Daily Bread"])
        self.assertEqual((bread.date, bread.time), (date(2027, 2, 26), time(21, 0)))
        self.assertEqual(bread.cost, "$32.35")
        self.assertEqual(bread.url, "https://themidwaysf.com/events/daily-bread")
        self.assertEqual(kali.artists, ["Kali Uchis NYE (at Pier 80 Warehouse)"])
        self.assertIsNone(kali.cost)


class NotAShowTest(unittest.TestCase):
    def test_placeholders_are_dropped(self):
        s = PlainScraper(venue())
        make = lambda t: s.make_event(date(2027, 1, 1), None, [t], "https://x.example")
        for title in (
            "Closed for the Holiday",
            "CLOSED - Merry Christmas",
            "Closed",
            "** Private Event **",
            "strongboi – MOVED TO CASTRO THEATRE",
            "Two Gallants: Two-Day Pass",
            "*2-DAY PASS* JONATHAN RICHMAN",
            "An Evening With They Might Be Giants: 3 Show Ticket",
        ):
            self.assertIsNone(make(title), title)
        for title in ("Closed Casket", "Closed Eye Visuals", "The Moved", "Day Pass"):
            self.assertIsNotNone(make(title), title)

    def test_one_show_on_sale_twice_is_kept_once(self):
        s = PlainScraper(venue())
        make = lambda hour, url: s.make_event(
            date(2027, 1, 15), time(hour, 30) if hour else None, ["Act"], url
        )
        kept = s.dedupe_events(
            [make(21, "/1"), make(21, "/2"), make(18, "/early"), make(None, "/3")]
        )
        self.assertEqual([e.url for e in kept], ["/1", "/early", "/3"])


class CafeDuNordTest(unittest.TestCase):
    def test_rooms_are_split(self):
        cdn = CafeDuNordScraper(venue("Café du Nord")).parse_events(CAFE_PAGE)
        sah = SwedishAmericanHallScraper(venue("Swedish American Hall")).parse_events(
            CAFE_PAGE
        )
        self.assertEqual([e.artists for e in cdn], [["Room Act", "Opener"]])
        self.assertEqual([e.artists for e in sah], [["Hall Act"]])
        self.assertEqual(cdn[0].time, time(20, 0))


GRAY_AREA_PAGE = """
<section class="p2 featured-items"><div class="wrap">
  <div class="item"><a class="item-link" href="/event/one/"></a><div class="date">12/01</div><h5 class="item-title">Talk One</h5></div>
  <div class="item"><a class="item-link" href="/event/two/"></a><div class="date">01/14</div><h5 class="item-title">SOLD OUT! Concert with Guest</h5></div>
</div></section>
<section class="p2 featured-items"><h3>Past</h3><div class="wrap">
  <div class="item"><a class="item-link" href="/event/old/"></a><div class="date">11/10</div><h5 class="item-title">Old Thing</h5></div>
</div></section>
"""


class GrayAreaTest(unittest.TestCase):
    def test_skips_past_section(self):
        with patch.object(
            BaseScraper,
            "anchor_date",
            staticmethod(lambda m, d, today=None: date(2026, m, d)),
        ):
            events = GrayAreaScraper(
                venue("Gray Area", "https://grayarea.org")
            ).parse_events(GRAY_AREA_PAGE)
        self.assertEqual(
            [e.date for e in events], [date(2026, 12, 1), date(2027, 1, 14)]
        )
        self.assertEqual(events[1].artists, ["CONCERT", "GUEST"])
        self.assertEqual(events[1].cost, "Sold Out")
        self.assertEqual(events[0].url, "https://grayarea.org/event/one/")


class SquarespaceTest(unittest.TestCase):
    def test_upcoming_items(self):
        s = SquarespaceScraper(venue("Sound Room", "https://www.soundroom.org"))
        items = [
            {
                # 2026-11-29 00:00 UTC = 4pm in Oakland
                "title": "Jules Leyhe &amp; The Family Jules  ",
                "startDate": 1795910400000,
                "fullUrl": "/events/jules",
                "excerpt": "<p>$25 at the door</p>",
            },
            {
                "title": "** Private Event **",
                "startDate": 1795910400000,
                "fullUrl": "/p",
            },
            {"title": "No Date"},
        ]
        events = [e for e in s.parse_items(items) if e]
        self.assertEqual(len(events), 1)
        e = events[0]
        self.assertEqual(e.artists, ["Jules Leyhe & The Family Jules"])
        self.assertEqual((e.date, e.time), (date(2026, 11, 28), time(16, 0)))
        self.assertEqual(e.url, "https://www.soundroom.org/events/jules")
        self.assertEqual(e.cost, "$25")

    def test_day_prefix_and_non_shows(self):
        s = SquarespaceScraper(venue("Swig", "https://www.swigbar.com"))
        titles = [
            "SATURDAY: CSHAY",
            "SUNDAY: Blues Jam",
            "Sunday Swing Band",
            "CLOSED FOR A PRIVATE EVENT",
            "SUNDAY: CLOSING EXHIBIT",
            "Opening Reception: Interior Motives by Dylan Clendenin",
            "Dirty Donny Book Signing & Poster Pop-Up",
        ]
        items = [
            {"title": t, "startDate": 1795910400000, "fullUrl": f"/entertainment/{i}"}
            for i, t in enumerate(titles)
        ]
        self.assertEqual(
            [e.artists for e in s.parse_items(items) if e],
            [["CSHAY"], ["Blues Jam"], ["Sunday Swing Band"]],
        )


YOSHIS_LIST = """
<ul class="eventListings">
  <li><div class="desc"><p class="date">December 4, 2026</p>
    <h2><a href="https://yoshis.com/events/sold-out/run-1/detail">MELBA'S KITCHEN </a></h2></div></li>
  <li><div class="desc"><p class="date">December 4, 2026</p>
    <h2><a href="https://yoshis.com/events/sold-out/run-1/detail">MELBA'S KITCHEN </a></h2></div></li>
  <li><div class="desc"><p class="date">December 5, 2026</p>
    <h2><a href="https://yoshis.com/events/sold-out/run-1/detail">MELBA'S KITCHEN </a></h2></div></li>
  <li><div class="desc"><p class="date">December 24, 2026</p>
    <h2><a href="/events/buy-tickets/one/detail">Already Mixed Case</a></h2></div></li>
</ul>
"""
YOSHIS_RUN = """
<p class="bigdate">Sign Up for Yoshi's Weekly Mailing List</p>
<ul class="event-full-list">
  <li class="event-indv"><h3> December 4, 2026</h3><p class="topline">Doors: 9:15 PM / Show: 9:30 PM</p>
    <p class="price"><b>$79</b></p></li>
  <li class="event-indv"><h3> December 4, 2026</h3><p class="topline">Doors: 7:00 PM / Show: 7:30 PM</p>
    <p class="price"><b>$79 - $134</b></p></li>
  <li class="event-indv"><h3> December 5, 2026</h3><p class="topline">Doors: 7:30 PM / Show: 8:00 PM</p>
    <p class="price"><b>$54</b></p></li>
</ul>
"""
YOSHIS_ONE = """
<p class="bigdate">Sign Up for Yoshi's Weekly Mailing List</p>
<div class="event-meat"><p class="bigdate"> Thu December 24, 2026</p>
  <h2 class="bigtime">Doors: 7:00 PM &nbsp; Show: 7:30 PM</h2></div>
<div class="buy-tix"><p><a class="btn" href="https://www.etix.com/x">Buy Tickets</a></p><p>$30 - $49</p></div>
"""


class YoshisTest(unittest.TestCase):
    def test_nights_get_their_first_set_and_its_price(self):
        s = YoshisScraper(venue("Yoshi's", "https://yoshis.com"))
        pages = {
            None: YOSHIS_LIST,
            "https://yoshis.com/events/sold-out/run-1/detail": YOSHIS_RUN,
            "https://yoshis.com/events/buy-tickets/one/detail": YOSHIS_ONE,
        }
        with patch.object(
            YoshisScraper, "fetch_page", lambda self, url=None: pages[url]
        ):
            events = s.scrape()
        self.assertEqual(
            [(e.date, e.time, e.cost, e.artists) for e in events],
            [
                (date(2026, 12, 4), time(19, 30), "$79 - $134", ["Melba's Kitchen"]),
                (date(2026, 12, 5), time(20, 0), "$54", ["Melba's Kitchen"]),
                (date(2026, 12, 24), time(19, 30), "$30 - $49", ["Already Mixed Case"]),
            ],
        )

    def test_recase(self):
        cases = {
            "SHEILA E.": "Sheila E.",
            "RAQUEL JETÉ": "Raquel Jeté",
            "ANDY MCKEE": "Andy McKee",
            "JEAN-LUC O'BRIEN": "Jean-Luc O'Brien",
            "DJ QUIK WITH BAND": "DJ Quik with Band",
            "DR. SEUSS’S THE GRINCH": "Dr. Seuss’s the Grinch",
            "The Cookers": "The Cookers",
        }
        for listed, want in cases.items():
            self.assertEqual(recase(listed), want, listed)


CASTRO_PAGE = """
<article class="event qtip" id="1"><div class="event-wrapper">
<header><a href="https://thecastro.com/events/frost-children-261208">
<div class="topline">The Tour</div><h2 class="attraction_title show-title" itemprop="name">Frost Children</h2></a></header>
<p class="event__start-date mar-0b" itemprop="startDate" content="2026-12-08 20:00">Tue Dec 08</p>
<p class="time-show mar-0">Doors: <span class="event__doors-open">7:00 pm</span>
<span class="event__start-time">Show: 8:30 pm</span></p>
</div></article>
"""

BILL_GRAHAM_PAGE = """
<div class="content-information">
<a href="https://billgrahamcivic.com/events/illenium-261230"><h2 class="show-title">ILLENIUM</h2></a>
<span class="date-show" content="December 30, 2026 8:00pm">Wed, Dec 30</span>
</div>
"""


class AnotherPlanetTest(unittest.TestCase):
    def test_both_builds_of_the_theme(self):
        for page, name, base, want in [
            (
                CASTRO_PAGE,
                "Castro Theatre",
                "https://thecastro.com",
                (
                    date(2026, 12, 8),
                    time(20, 30),
                    ["Frost Children"],
                    "https://thecastro.com/events/frost-children-261208",
                ),
            ),
            (
                BILL_GRAHAM_PAGE,
                "Bill Graham Civic Auditorium",
                "https://billgrahamcivic.com",
                (
                    date(2026, 12, 30),
                    time(20, 0),
                    ["ILLENIUM"],
                    "https://billgrahamcivic.com/events/illenium-261230",
                ),
            ),
        ]:
            events = AnotherPlanetScraper(venue(name, base)).parse_events(page)
            self.assertEqual(
                [(e.date, e.time, e.artists, e.url) for e in events], [want], name
            )


UC_THEATRE_PAGE = """
<div role="listitem" class="shows-collection-item w-dyn-item"><div class="shows-grid">
<div class="date-div"><h1 class="heading-2">Dec</h1><h1 class="heading-3">04</h1><div class="text-block-75">Fri</div></div>
<a data-ucbase="$30.00 + Fees" data-ucprice="$40.52" href="/shows/amorphis-insomnium-04-dec" class="uui-button-18">
<div class="text-block-90">$30.00 + Fees</div></a>
<div class="show-tile-1"><div class="genre">Metal</div><h1 class="heading-9 name-listing">Amorphis &amp; Insomnium</h1>
<h1 class="support-listing">Hinayana</h1></div>
<div class="show-tile-2"><div class="text-block-81">Doors: </div><div class="text-block-82">6:30 pm</div>
<div class="bracket">|</div><div class="text-block-83">Show: </div><div class="text-block-84">7:30 pm</div></div>
</div></div>
"""


class UCTheatreTest(unittest.TestCase):
    def test_tile(self):
        s = UCTheatreScraper(venue("UC Theatre", "https://www.theuctheatre.org"))
        [e] = s.parse_events(UC_THEATRE_PAGE)
        self.assertEqual(
            ((e.date.month, e.date.day), e.time, e.cost, e.artists, e.url),
            (
                (12, 4),
                time(19, 30),
                "$30.00",
                ["Amorphis & Insomnium", "Hinayana"],
                "https://www.theuctheatre.org/shows/amorphis-insomnium-04-dec",
            ),
        )


VENUEPILOT_ITEMS = [
    {
        "name": "HAROLD RAY & EAST SIDE DYNAMITE + THE SEAGULLS",
        "date": "2026-12-05",
        "startTime": "20:00:00",
        "doorTime": "19:00:00",
        "support": "genre - garage, rock, soul",
        "ticketsUrl": "https://tickets.venuepilot.com/e/a",
        "status": "active",
        "artists": [
            {"name": "Harold Ray & East Side Dynamite"},
            {"name": "The Seagulls"},
        ],
    },
    {
        "name": "Benefit w The Dogweeds",
        "date": "2026-12-03",
        "startTime": "19:30:00",
        "support": "Joe Rut, Maurice Tani • Cindy Emch",
        "ticketsUrl": "https://tickets.venuepilot.com/e/b",
        "status": "active",
        "artists": [],
    },
    {
        "name": "Winter Bazaar",
        "date": "2026-12-06",
        "startTime": "",
        "doorTime": "",
        "support": "Maker's Market feat. original art, jewelry & more!",
        "ticketsUrl": "https://tickets.venuepilot.com/e/c",
        "status": "active",
        "artists": [],
    },
    {
        "name": "Called Off",
        "date": "2026-12-07",
        "startTime": "20:00:00",
        "support": "",
        "ticketsUrl": "https://tickets.venuepilot.com/e/d",
        "status": "cancelled",
        "artists": [],
    },
]


class VenuePilotTest(unittest.TestCase):
    def test_support_line_is_used_only_when_it_names_acts(self):
        s = VenuePilotScraper.for_account(992)(venue("Ivy Room"))
        self.assertEqual(
            [
                (e.date, e.time, e.artists)
                for e in s.parse_collection(VENUEPILOT_ITEMS)
                if e
            ],
            [
                (
                    date(2026, 12, 5),
                    time(20, 0),
                    ["Harold Ray & East Side Dynamite", "The Seagulls"],
                ),
                (
                    date(2026, 12, 3),
                    time(19, 30),
                    ["Benefit w The Dogweeds", "Joe Rut", "Maurice Tani", "Cindy Emch"],
                ),
                (date(2026, 12, 6), None, ["Winter Bazaar"]),
            ],
        )

    def test_a_venue_whose_support_line_is_a_subtitle(self):
        cls = VenuePilotScraper.for_account(1228, support_acts=False)
        self.assertEqual((cls.ACCOUNT_ID, VenuePilotScraper.ACCOUNT_ID), (1228, None))
        events = cls(venue("Ashkenaz")).parse_collection(VENUEPILOT_ITEMS[1:2])
        self.assertEqual(events[0].artists, ["Benefit w The Dogweeds"])

    def test_reads_every_page(self):
        pages = {
            1: {"collection": VENUEPILOT_ITEMS[:1], "metadata": {"totalPages": 2}},
            2: {"collection": VENUEPILOT_ITEMS[1:2], "metadata": {"totalPages": 2}},
        }
        s = VenuePilotScraper.for_account(992)(venue("Ivy Room"))
        with patch.object(VenuePilotScraper, "_query", lambda self, page: pages[page]):
            self.assertEqual(len(s.scrape()), 2)


WAR_MEMORIAL_PAGE = """<script>var todayInFormat="x"; var eventsData=[
{"date_time":"2099-12-04 14:00:00","room_name":"DSH Stage","genre":"Music","activity_detail":"HANDEL MESSIAH","calendar_url":"https://www.sfsymphony.org/Messiah"},
{"date_time":"2099-12-04 19:30:00","room_name":"DSH Stage","genre":"Music","activity_detail":"HANDEL MESSIAH","calendar_url":"https://www.sfsymphony.org/Messiah"},
{"date_time":"2099-12-11 19:30:00","room_name":"DSH Stage","genre":"Film","activity_detail":"DR. SEUSS’S THE GRINCH","calendar_url":""},
{"date_time":"2099-12-14 10:00:00","room_name":"DSH Stage","genre":"Special Event","activity_detail":"CAMPUS TOUR","calendar_url":""},
{"date_time":"2099-12-08 19:30:00","room_name":"Herbst Stage","genre":"Music","activity_detail":"BROOKLYN RIDER","calendar_url":"https://sfperformances.org/brooklyn-rider"},
{"date_time":"2020-09-08 19:30:00","room_name":"DSH Stage","genre":"Music","activity_detail":"SAMARA JOY","calendar_url":"https://www.sfsymphony.org/Samara-Joy"}
]; var more=[1];</script>"""


class WarMemorialTest(unittest.TestCase):
    def scrape(self, cls, page=WAR_MEMORIAL_PAGE):
        with patch.object(
            WarMemorialScraper, "fetch_page", lambda self, url=None: page
        ):
            events = cls(venue("Davies Symphony Hall")).scrape()
        return [(e.date, e.time, e.artists, e.url) for e in events]

    def test_one_stage_its_genres_from_today_and_one_listing_a_day(self):
        cls = WarMemorialScraper.for_stage("DSH Stage", WAR_MEMORIAL_MUSIC | {"Film"})
        self.assertEqual(
            self.scrape(cls),
            [
                (
                    date(2099, 12, 4),
                    time(14, 0),
                    ["Handel Messiah"],
                    "https://www.sfsymphony.org/Messiah",
                ),
                (
                    date(2099, 12, 11),
                    time(19, 30),
                    ["Dr. Seuss’s the Grinch"],
                    "https://example.com/calendar/",
                ),
            ],
        )

    def test_another_stage(self):
        events = self.scrape(WarMemorialScraper.for_stage("Herbst Stage"))
        self.assertEqual([e[2] for e in events], [["Brooklyn Rider"]])

    def test_a_page_without_the_calendar_is_an_error(self):
        with self.assertRaises(ScrapeError):
            self.scrape(WarMemorialScraper.for_stage("DSH Stage"), page="<html></html>")


TRIBE_ITEMS = [
    {
        "title": "Sami Stevens!",
        "start_date": "2099-12-04 19:30:00",
        "cost": "$15 – $30",
        "url": "https://t.example/sami/2",
    },
    {
        "title": "Sami Stevens!",
        "start_date": "2099-12-04 18:00:00",
        "cost": "$15 – $30",
        "url": "https://t.example/sami/1",
    },
    {
        "title": "Big Knuckles",
        "start_date": "2099-12-04 21:00:00",
        "cost": "",
        "url": "https://t.example/knuckles",
    },
    {
        "title": "CANCELLED: The Heeters",
        "start_date": "2099-12-06 18:00:00",
        "cost": "",
        "url": "https://t.example/heeters",
    },
    {
        "title": "Members&#8217; Night",
        "start_date": "2099-12-07 00:00:00",
        "all_day": True,
        "cost": "",
        "url": "https://t.example/members",
    },
]


class TribeEventsTest(unittest.TestCase):
    def test_first_set_each_night_across_pages(self):
        pages = {
            1: {"events": TRIBE_ITEMS[:3], "total_pages": 2},
            2: {"events": TRIBE_ITEMS[3:], "total_pages": 2},
        }
        fake = lambda self, url, params=None, headers=None: pages[
            params["page"]
        ]  # noqa: E731
        with patch.object(TribeEventsScraper, "fetch_json", fake):
            events = TribeEventsScraper(venue("Mr. Tipple's")).scrape()
        self.assertEqual(
            [(e.date, e.time, e.artists, e.url, e.cost) for e in events],
            [
                (
                    date(2099, 12, 4),
                    time(18, 0),
                    ["Sami Stevens!"],
                    "https://t.example/sami/1",
                    "$15 – $30",
                ),
                (
                    date(2099, 12, 4),
                    time(21, 0),
                    ["Big Knuckles"],
                    "https://t.example/knuckles",
                    None,
                ),
                (
                    date(2099, 12, 7),
                    None,
                    ["Members’ Night"],
                    "https://t.example/members",
                    None,
                ),
            ],
        )


TURNTABLE_PERFORMANCES = [
    {
        "id": 49795,
        "datetime": "2099-12-05T05:15:00Z",
        "show": {
            "name": "The Fault Line Trio with Jay Sanders",
            "description": "<p>Tickets: $20 , $30 , $40</p>",
        },
    },
    {
        "id": 49794,
        "datetime": "2099-12-05T03:00:00Z",
        "show": {
            "name": "The Fault Line Trio with Jay Sanders",
            "description": "<p>Tickets: $20 , $30 , $40</p>",
        },
    },
    {
        "id": 50410,
        "datetime": "2099-12-06T03:00:00Z",
        "show": {
            "name": "A CHARLIE BROWN CHRISTMAS: Vince Guaraldi Tribute",
            "description": "",
        },
    },
]


class TurntableTest(unittest.TestCase):
    def test_performances_in_local_time_once_a_night(self):
        base = "https://blackcatsf.turntabletickets.com"
        fake = lambda self, url, params=None, headers=None: {
            "results": TURNTABLE_PERFORMANCES
        }  # noqa: E731
        with patch.object(TurntableScraper, "fetch_json", fake):
            events = TurntableScraper(venue("Black Cat", base)).scrape()
        self.assertEqual(
            [(e.date, e.time, e.artists, e.url, e.cost) for e in events],
            [
                (
                    date(2099, 12, 4),
                    time(19, 0),
                    ["The Fault Line Trio", "Jay Sanders"],
                    f"{base}/p/49794",
                    "$20",
                ),
                (
                    date(2099, 12, 5),
                    time(19, 0),
                    ["A CHARLIE BROWN CHRISTMAS: Vince Guaraldi Tribute"],
                    f"{base}/p/50410",
                    None,
                ),
            ],
        )


def pacific_stamp(*parts) -> str:
    from zoneinfo import ZoneInfo

    return str(
        int(datetime(*parts, tzinfo=ZoneInfo("America/Los_Angeles")).timestamp())
    )


class SimpleEventsTest(unittest.TestCase):
    def test_upcoming_posts_with_their_start(self):
        posts = [
            {
                "title": {"rendered": "Late Set: Simon Rowe Organ Trio"},
                "link": "https://k.example/rowe/",
                "meta": {"se_event_date_start": pacific_stamp(2099, 12, 5, 22, 30)},
            },
            {
                "title": {"rendered": "Faye Carol &amp; Friends"},
                "link": "https://k.example/carol/",
                "meta": {
                    "se_event_date_start": pacific_stamp(2099, 12, 6, 19, 0),
                    "se_event_hide_start_time": True,
                },
            },
            {
                "title": {"rendered": "Last Year"},
                "link": "https://k.example/old/",
                "meta": {"se_event_date_start": "1600000000"},
            },
            {
                "title": {"rendered": "Draft"},
                "link": "https://k.example/draft/",
                "meta": {"se_event_date_start": ""},
            },
        ]
        with patch.object(
            SimpleEventsScraper,
            "fetch_json",
            lambda self, url, params=None, headers=None: posts,
        ):
            events = SimpleEventsScraper(venue("Keys Jazz Bistro")).scrape()
        self.assertEqual(
            [(e.date, e.time, e.artists) for e in events],
            [
                (date(2099, 12, 5), time(22, 30), ["Simon Rowe Organ Trio"]),
                (date(2099, 12, 6), None, ["Faye Carol & Friends"]),
            ],
        )


def ics(*events: str) -> str:
    body = "".join(f"BEGIN:VEVENT\r\n{e}\r\nEND:VEVENT\r\n" for e in events)
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n{body}END:VCALENDAR\r\n"


class ICalTest(unittest.TestCase):
    def test_reads_the_feed(self):
        feed = ics(
            # a long line folded onto the next, starting with a space
            "DTSTART:20991205T050000Z\r\nURL:https://tockify.com/elriosf2/detail/1\r\n"
            "SUMMARY:Get Busy with DJs Baysik\\, Cold SF\\, and ZMO ($10 cove\r\n r)",
            "DTSTART;TZID=America/Los_Angeles:20991206T150000\r\nSUMMARY:Latinas 4Ever (Free)",
            "DTSTART;VALUE=DATE:20991207\r\nSUMMARY:Krampus Run\r\nDESCRIPTION:Tickets $10 - $20",
            "DTSTART:20991208T050000Z\r\nSTATUS:CANCELLED\r\nSUMMARY:Gone",
        )
        events = ICalScraper.for_feed("https://f.example/feed")(
            venue("El Rio")
        ).parse_events(feed)
        self.assertEqual(
            [(e.date, e.time, e.artists, e.url, e.cost) for e in events],
            [
                # storage splits a lineup at ", ", so make_event already does
                (
                    date(2099, 12, 4),
                    time(21, 0),
                    ["Get Busy with DJs Baysik", "Cold SF", "and ZMO"],
                    "https://tockify.com/elriosf2/detail/1",
                    "$10",
                ),
                (
                    date(2099, 12, 6),
                    time(15, 0),
                    ["Latinas 4Ever"],
                    "https://example.com/calendar/",
                    "Free",
                ),
                (
                    date(2099, 12, 7),
                    None,
                    ["Krampus Run"],
                    "https://example.com/calendar/",
                    "$10 - $20",
                ),
            ],
        )

    def test_keeps_the_next_six_months(self):
        def day(offset):
            return (date.today() + timedelta(days=offset)).strftime("%Y%m%d")

        feed = ics(
            *(
                f"DTSTART;VALUE=DATE:{day(n)}\r\nSUMMARY:Night {n}\r\nURL:https://f.example/{n}"
                for n in (-2, 3, 400)
            )
        )
        cls = ICalScraper.for_feed("https://f.example/feed")
        self.assertEqual(cls.FEED_URL, "https://f.example/feed")
        with patch.object(ICalScraper, "fetch_page", lambda self, url=None: feed):
            events = cls(venue("El Rio")).scrape()
        self.assertEqual([e.artists for e in events], [["Night 3"]])


class DatabaseBehaviourTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "test.db"))
        self.db.save_venue(
            Venue(
                name="The Chapel",
                base_url="https://thechapelsf.com",
                calendar_path="/calendar/",
            )
        )
        self.soon = date.today() + timedelta(days=1)

    def tearDown(self):
        self.tmp.cleanup()

    def ev(self, name, days=1):
        return Event(
            date=date.today() + timedelta(days=days),
            time=None,
            artists=[name],
            venue="The Chapel",
            url=f"https://x/{name}",
        )

    def names(self):
        return sorted(
            e.artists_display for e in self.db.get_events(venues=["The Chapel"])
        )

    def test_prune_drops_vanished_unpinned_but_keeps_pins(self):
        self.db.save_events([self.ev("keep"), self.ev("gone"), self.ev("pinned")])
        pinned = next(e for e in self.db.get_events() if e.artists_display == "pinned")
        self.db.pin_event(pinned.id)

        self.db.save_events([self.ev("keep"), self.ev("new")], prune_missing=True)
        self.assertEqual(self.names(), ["keep", "new", "pinned"])

    def test_resave_preserves_pin(self):
        self.db.save_events([self.ev("act")])
        e = self.db.get_events()[0]
        self.db.pin_event(e.id)
        self.db.save_events([self.ev("act")], prune_missing=True)
        self.assertTrue(self.db.get_events()[0].pinned)

    def test_starring_unscraped_venue(self):
        from venues_config import star_venue, get_starred_venues

        # Kilowatt has no venues row yet; starring must create one rather than fail
        with patch("storage.Database", return_value=self.db):
            ok, _ = star_venue("kilowatt")
            self.assertTrue(ok)
            self.assertIn("Kilowatt", get_starred_venues())

    def test_numbers_match_display_order(self):
        from ui.calendar import display_order, event_numbers, numbered_calendar_events

        today = date.today()
        # Keep both events inside the calendar window (this month and next)
        self.db.save_events([self.ev("later", 0), self.ev("sooner", 0)])
        self.db.save_events(
            [
                Event(
                    date=today,
                    time=time(21, 0),
                    artists=["late"],
                    venue="The Chapel",
                    url="https://x/late",
                )
            ]
        )
        ordered = numbered_calendar_events(self.db)
        self.assertEqual(ordered, display_order(ordered))
        numbers = event_numbers(self.db)
        self.assertEqual(sorted(numbers.values()), list(range(1, len(ordered) + 1)))
        self.assertEqual(numbers[ordered[0].id], 1)
        self.assertEqual(
            ordered[0].artists_display, "late"
        )  # timed show sorts after untimed on the same day


class CliShortcutTest(unittest.TestCase):
    def test_bare_venue_name_becomes_venue_command(self):
        import cli

        parser = cli.setup_parser()
        self.assertEqual(
            cli.venue_shortcut(["great", "american"], parser),
            ["venue", "great american"],
        )
        self.assertEqual(
            cli.venue_shortcut(["kilowatt", "--force-refresh"], parser),
            ["venue", "kilowatt", "--force-refresh"],
        )
        for argv in (["pin", "5"], ["doctor"], ["--list-venues"], []):
            self.assertEqual(cli.venue_shortcut(argv, parser), argv)

    def test_tls_hint_only_for_old_openssl_403s(self):
        import cli
        from utils.parallel import VenueResult

        blocked = {
            "Rickshaw Stop": VenueResult(
                "Rickshaw Stop", "error", error="Failed to fetch x: HTTP 403"
            )
        }
        self.assertIn(
            "Rickshaw Stop", cli.tls_hint(blocked, "OpenSSL 1.1.1w  11 Sep 2023")
        )
        self.assertIsNone(cli.tls_hint(blocked, "OpenSSL 3.6.3 9 Jun 2026"))
        timeout = {"X": VenueResult("X", "error", error="Read timed out")}
        self.assertIsNone(cli.tls_hint(timeout, "OpenSSL 1.1.1w  11 Sep 2023"))


if __name__ == "__main__":
    unittest.main()

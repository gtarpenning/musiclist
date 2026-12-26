from .base import BaseScraper, ScrapeError

# Shared platform scrapers (one class, many venues)
from .ticketweb import TicketWebScraper
from .seetickets import SeeTicketsScraper
from .jsonld import JsonLdScraper
from .livenation import LiveNationScraper
from .dice import DiceScraper
from .rockhouse import RockhouseScraper
from .squarespace import SquarespaceScraper
from .venuepilot import VenuePilotScraper
from .tribe_events import TribeEventsScraper
from .turntable import TurntableScraper
from .simple_events import SimpleEventsScraper
from .ical import ICalScraper

# Venue-specific scrapers
from .warfield import WarfieldScraper
from .regency_ballroom import RegencyBallroomScraper
from .bottom_of_hill import BottomOfTheHillScraper
from .audio_nightclub import AudioNightclubScraper
from .public_works import PublicWorksScraper
from .gray_area import GrayAreaScraper
from .cafe_du_nord import CafeDuNordScraper, SwedishAmericanHallScraper
from .bill_graham import AnotherPlanetScraper
from .folsom_1015 import Folsom1015Scraper
from .dna_lounge import DnaLoungeScraper
from .midway import MidwayScraper
from .nineteenhz import NineteenHzScraper
from .yoshis import YoshisScraper
from .uc_theatre import UCTheatreScraper
from .war_memorial import WarMemorialScraper

__all__ = [
    "BaseScraper",
    "ScrapeError",
    "TicketWebScraper",
    "SeeTicketsScraper",
    "JsonLdScraper",
    "LiveNationScraper",
    "DiceScraper",
    "RockhouseScraper",
    "SquarespaceScraper",
    "VenuePilotScraper",
    "TribeEventsScraper",
    "TurntableScraper",
    "SimpleEventsScraper",
    "ICalScraper",
    "WarfieldScraper",
    "RegencyBallroomScraper",
    "BottomOfTheHillScraper",
    "AudioNightclubScraper",
    "PublicWorksScraper",
    "GrayAreaScraper",
    "CafeDuNordScraper",
    "SwedishAmericanHallScraper",
    "AnotherPlanetScraper",
    "Folsom1015Scraper",
    "DnaLoungeScraper",
    "MidwayScraper",
    "NineteenHzScraper",
    "YoshisScraper",
    "UCTheatreScraper",
    "WarMemorialScraper",
]

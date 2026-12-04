from .base import BaseScraper, ScrapeError

# Shared platform scrapers (one class, many venues)
from .ticketweb import TicketWebScraper
from .seetickets import SeeTicketsScraper
from .jsonld import JsonLdScraper
from .dice import DiceScraper
from .rockhouse import RockhouseScraper
from .squarespace import SquarespaceScraper
from .venuepilot import VenuePilotScraper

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
from .nineteenhz import NineteenHzScraper
from .yoshis import YoshisScraper
from .uc_theatre import UCTheatreScraper

__all__ = [
    "BaseScraper",
    "ScrapeError",
    "TicketWebScraper",
    "SeeTicketsScraper",
    "JsonLdScraper",
    "DiceScraper",
    "RockhouseScraper",
    "SquarespaceScraper",
    "VenuePilotScraper",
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
    "NineteenHzScraper",
    "YoshisScraper",
    "UCTheatreScraper",
]

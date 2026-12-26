# LLM Context - SF Music Calendar

## Project Overview
Multi-venue music event scraper for San Francisco (plus a few East Bay venues). Scrapes 57 venues → SQLite → Rich terminal UI with date filtering, event pinning and venue starring. Pip package (`sf-music-calendar`) with a global `music` command.

## Architecture

### Core Components
- **venues_config.py**: `VENUES_CONFIG`, one dict per venue (name, base_url, calendar_path, scraper_class), plus star/lookup helpers (`fold()` makes matching accent- and case-insensitive)
- **cli.py**: argparse front end; `music <words>` that isn't a subcommand is treated as `music venue "<words>"`
- **models/**: `Event` and `Venue` dataclasses
- **scrapers/**: shared platform scrapers plus a few venue-specific ones, all on `BaseScraper`
- **storage/**: SQLite (`database.py`), page cache (`cache.py`), data dir (`paths.py`)
- **utils/parallel.py**: `refresh_venues()` scrapes venues concurrently and reports a `VenueResult` per venue
- **ui/**: `calendar.py` (views + canonical event numbering), `terminal.py` (Rich tables)
- **tests/**: offline parser/date/DB tests (`test_scrapers.py`), pin/star tests, CSV snapshot round-trips

### Data location
Everything lives in `~/.musiclist` (`MUSICLIST_HOME` overrides): `musiclist.db` and `cache/`. On first run, stars and future pins are imported from a legacy `./musiclist.db` in the working directory.

### Refresh semantics
- A venue is re-scraped when its `last_scraped` is older than 24h (or `--force-refresh`).
- A successful scrape upserts events and prunes that venue's *future, unpinned* events that disappeared from the listing (cancelled or renamed shows).
- A fetch failure or an empty parse keeps the existing rows and is flagged in the venue summary ("Fetch failed" / "Nothing parsed").
- Pins and stars always survive refreshes.

### Event numbering
`ui.calendar.numbered_calendar_events()` is the single numbered list behind `music pin <n>`: all configured venues, this month + next, in display order (reverse chronological, so the next show sits right above the prompt). Every view shows these same numbers.

## CLI Commands
```bash
music                    # Calendar view (this month + next)
music calendar --force-refresh
music kilowatt           # Venue view (same as: music venue kilowatt)
music scrape             # All upcoming events, force fetched
music doctor [venue]     # Live scrape, nothing saved; table of counts, time%/price% coverage; exit 1 on failure
music pin 5 | pin "Artist" | unpin 3 | pinned
music star warfield | unstar warfield | starred
music --list-venues
```

## Database Schema
```sql
venues: id, name, base_url, calendar_path, starred, last_scraped
events: id, venue_id, date, time, artists, url, cost, pinned, created_at
UNIQUE: (venue_id, date, artists, url)
```

## Scrapers

### Shared platform scrapers (most venues)
| Scraper | Platform | Notes |
| --- | --- | --- |
| `TicketWebScraper` | TicketWeb WP plugin (`div.tw-section`) | follows `a.next.page-numbers`; yearless dates resolved in listing order |
| `SeeTicketsScraper` | SeeTickets WP plugin | month grids are the full source; list cards add price/support; skips private and cancelled |
| `JsonLdScraper` | schema.org Event JSON-LD | skips parking/upgrades/cancelled; `location_filter` attribute available |
| `LiveNationScraper` | Next.js data on `/shows` (JSON-LD fallback), then `/shows/calendar/YYYY-MM` | `/shows` stops at 36 events; month pages are read only when it is full, and one refusal ends them |
| `DiceScraper` | DICE event-list widget | reads the widget config embedded in the venue page, then pages the same partner API the widget calls |
| `RockhouseScraper` | Rockhouse Partners WP plugin | |
| `SquarespaceScraper` | Squarespace events collection | `?format=json`; skips private events, art receptions and book signings; drops a "SATURDAY:" prefix |
| `TurntableScraper` | Turntable Tickets storefront | `/api/performance/?booking=true&pagination=false`, the call the storefront makes; links to `/p/<id>`; sets kept once a night |
| `TribeEventsScraper` | WordPress + The Events Calendar | `/wp-json/tribe/events/v1/events`, 50 a page; sets kept once a night |
| `SimpleEventsScraper` | WordPress.com + Simple Events | `/wp-json/wp/v2/se-event`, newest 100 posts; start in `meta.se_event_date_start` (Unix) |
| `ICalScraper` | any iCal subscribe feed | `for_feed(url)`; calendar_path is the human page (link fallback); 180-day horizon; titles kept whole |
| `WarMemorialScraper` | sfwarmemorial.org/calendar/ | `for_stage(room_name, genres)`: the page's `var eventsData=[...]`; Davies = "DSH Stage", Herbst = "Herbst Stage" |
| `VenuePilotScraper` | VenuePilot calendar widget | `for_account(id, support_acts=)`: the widget's public GraphQL query; the account id is in the venue page (`accountIds: [1228]`) |

Venue-specific: Café du Nord / Swedish American Hall (one page, `data-room`), Another Planet (`bill_graham.py`; also the Castro's newer `article.event` build), 1015 Folsom, DNA Lounge (monthly calendar pages), Public Works, Warfield, Regency, Bottom of the Hill, Audio, Gray Area, The Midway (server-rendered rows; SF Mint shows left out, Pier 80 ones marked), UC Theatre (Webflow tiles), Yoshi's.

`nineteenhz.py` reads 19hz.info's Bay Area listing (one volunteer-run page; `NineteenHzScraper.fetch_page` fetches it once per process, shared by every caller). `NineteenHzScraper` gives twelve SF clubs (The Great Northern, Monarch, F8, Underground SF, The Foundry, ...) their dated shows (config `home_url` is what the site links to; a venue named differently on 19hz needs an `ALIASES` entry, e.g. "Underground"). A party listed twice in different words (same night, half the distinctive title words shared) is kept once. `fill_prices()` prices shows our scrapers found without one: same venue (named rooms count), same night (a listing starting before 6am also covers the night before), then a unique best match on distinctive title words, or each side having exactly one show that night. Weekly nights need the title match. `fill_times()` does the same for start times.

### BaseScraper helpers
- `scrape()` raises `ScrapeError` on fetch failure; `get_events()` swallows it and returns `[]`
- `_get()` walks `HEADER_PROFILES` for `FETCH_ROUNDS` rounds with backoff (Cloudflare scores some UAs as bots, intermittently)
- `fetch_page()` / `fetch_json()` go through the page cache unless `force_refresh`
- `make_event()` drops incomplete listings and `NOT_A_SHOW` entries (closed, moved to another room, multi-day passes), and dedupes artists (`dedupe_artists()` also strips "Supporting Talent:" labels and drops a support entry that just restates the headliner)
- Dates: `parse_month_day()` (no year), `parse_date_text()`, `parse_iso_datetime()` (converts to America/Los_Angeles; midnight = no time)
- **Yearless dates**: use `assign_years_in_order()` for any listing in date order. The first entry is anchored at most 90 days back; later entries only move forward (a step back of more than 45 days is a year wrap). `infer_year()` (7-day grace) is only for isolated dates.
- Text: `split_lineup()` (keeps "Simon & Garfunkel" and "AC/DC" intact), `parse_time_ampm()`, `extract_price_from_text()`

## Adding New Venues
1. Check the venue's calendar page source for a known platform: `tw-section` (TicketWeb), `seetickets-calendar` (SeeTickets), `application/ld+json` with Events, `DiceEventListWidget`, `rhpSingleEvent` (Rockhouse).
2. If it matches, add a `VENUES_CONFIG` entry pointing at the shared scraper, with a `kind` (`VENUE_KINDS`: bar, club, small ≤~500, mid ~500–1,500, large, arena, other) and a `city` if it isn't San Francisco (`CITIES`). `tests/test_site_build.py` fails on a missing or unknown kind/city. Done.
3. Otherwise write a scraper with `parse_events(html) -> List[Event]` using the base helpers, and add a fixture test in `tests/test_scrapers.py`.
4. Run `music doctor <venue>`: shows, last date, and time/price coverage should look right.

## Website (`site/`)
- `site/build.py`: scrapes all venues (parallel, then one sequential retry pass for failures) into its own `MUSICLIST_HOME` (default `~/.musiclist-site`, separate from the CLI's pins and stars), fills missing prices from 19hz.info (skipped if it's down), exports `dist/events.json` (venues with `area`/`stale`, events pointing at venues by index, prices tidied), copies `site/public/` and stamps a content hash on asset URLs. `--deploy` publishes to the Cloudflare Pages project `sf-music-calendar` with `npx wrangler@4 pages deploy`, but only when ≥60% of venues refreshed and ≥150 shows exist; otherwise the live site keeps last week's build.
- `site/public/`: static page in the typewriter design system (`typewriter.css` vendored from ez-gz/styles; `site.css` is the page layer). `app.js` does all filtering client-side in America/Los_Angeles dates; filters are mirrored into the URL (`q`, `when`, `date`, `city`, `kinds`, `venues`), and the city/kind/venue choices are remembered in localStorage. The city scopes everything (SF by default; status counts are within it); unticking a kind or city drops any picked venue it hides. `KINDS` in app.js must list the same keys as `VENUE_KINDS` (a test checks).
- `site/weekly.sh` + `site/install-weekly.sh`: LaunchAgent `local.musiclist-site` (Sundays 9:00) keeps a managed clone in `~/.musiclist-site/repo`, a venv from pyenv 3.13.2 (OpenSSL 3, needed for Rickshaw Stop), and logs to `~/.musiclist-site/weekly.log`. A failed run posts a macOS notification.
- A venue that fails keeps its previous rows (the DB only prunes on success) and is listed as "not refreshed" on the page.

## Testing
```bash
make test                       # everything, offline
python -m unittest tests.test_scrapers
music doctor                    # live: catches site drift the offline tests can't
```

## Dependencies
requests, beautifulsoup4, lxml, rich, python-dateutil (pyproject.toml). Python ≥ 3.9.

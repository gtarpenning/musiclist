# Musiclist

Multi-venue music event scraper for San Francisco.

<img width="1006" height="770" alt="cal" src="https://github.com/user-attachments/assets/21fdbe58-750b-474e-a623-557c9f027281" />

<img width="599" height="348" alt="venue" src="https://github.com/user-attachments/assets/a2e352e8-72ea-4366-9fb6-e52295858e7d" />



## Install
```bash
pip install sf-music-calendar
```

Use Python 3.12 or newer: some venue sites sit behind Cloudflare, which
rejects the OpenSSL 1.1 TLS stack older Pythons ship with (`music doctor`
says so when it happens).


## Usage
```bash
music                 # Events for this month + next
music kilowatt        # One venue (fuzzy: "music great american", "music cafe du nord")
music pin 5           # Pin event #5 (or: music pin "Artist Name")
music star rickshaw   # Star a venue; "music starred" shows only starred venues
music scrape          # Every upcoming show, freshly fetched
music doctor          # Live-check every scraper, exits 1 if one broke
music --help          # Full options
```

Data (events, pins, stars, page cache) lives in `~/.musiclist`; set
`MUSICLIST_HOME` to put it elsewhere. Venues refresh at most once a day.

## Venues

57 venues (48 in San Francisco, 9 in the East Bay), most read through the ticketing
platform the venue's own site uses:

| Platform | Venues |
| --- | --- |
| TicketWeb plugin | The Independent, August Hall, Brick & Mortar, Neck of the Woods, Bimbo's 365 Club |
| SeeTickets plugin | The Chapel, Rickshaw Stop, Hotel Utah Saloon, Great American Music Hall, Thee Stork Club (Oakland) |
| schema.org JSON-LD | Cornerstone (Berkeley, its Prekindle page) |
| Live Nation (page data, then month pages) | The Fillmore, The Masonic |
| DICE widget | Kilowatt, The Knockout, Halcyon |
| Another Planet | Bill Graham Civic, Castro Theatre, Fox Theater (Oakland), Greek Theatre (Berkeley) |
| Squarespace JSON | Biscuits & Blues, Swig, Sound Room (Oakland) |
| VenuePilot | Ashkenaz (Berkeley), Ivy Room (Albany) |
| Turntable Tickets | Black Cat |
| The Events Calendar (WordPress) | Mr. Tipple's |
| Simple Events (WordPress) | Keys Jazz Bistro |
| iCal feed | El Rio (its Tockify calendar's subscribe link) |
| SF War Memorial calendar | Davies Symphony Hall, Herbst Theatre |
| Venue sites | Café du Nord, Swedish American Hall, The Warfield, The Regency Ballroom, Bottom of the Hill, Public Works, 1015 Folsom, DNA Lounge, Audio, Boom Boom Room, Gray Area, The Midway, Yoshi's (Oakland), UC Theatre (Berkeley) |
| [19hz.info](https://19hz.info/eventlisting_BayArea.php) | The Great Northern, Monarch, F8, Underground SF, The Foundry, Cat Club, The Stud, Madarae, Hawthorn, 715 Harrison, Arcana, Phonobar (clubs with no scrapable calendar of their own) |

The website also takes prices and start times from 19hz.info for shows whose venue page lists none
(Public Works sells through Tixr, which blocks scripts; DNA Lounge and The Independent
keep prices on their ticketing sites).

Where a venue's own site turns scripts away, the scraper reads the data its calendar
loads from somewhere else: Black Cat's ticketing storefront, the WordPress APIs behind
Mr. Tipple's and Keys, and, for the SF Symphony, the city's War Memorial calendar, which
lists every concert at Davies with a link to the Symphony's ticket page.

Not covered: SFJAZZ and Freight & Salvage sit behind Cloudflare's bot check, which a
scraper shouldn't try to get past. JamBase lists both, but its terms forbid scripted
access; its paid API would be the way. Club Deluxe's domain has lapsed, and the
California Jazz Conservatory's concert page is mostly student recitals.

The venue list was last checked against three show listings (The List, 19hz.info and
Songkick's Bay Area calendar) in December 2026. Rooms they list that are still missing:
924 Gilman (a Wix site with tickets on ShowSlinger), Make-Out Room (its calendar sits
behind CalendarWiz's browser check, and its home page runs only a few days ahead), Thee
Parkside (stopped posting to its VenuePilot calendar in April 2026), The New Parish (its
calendar lists no shows), the Paramount (its events page refuses scripts; the home page
shows about seven) and the Oakland Arena (Ticketmaster). A venue's iCal subscribe link
would add any of them as one `ICalScraper.for_feed(url)` entry. The rest are one-off warehouse and pier parties and bars
with a show or two a month.

## Website

The same listings as a static page: **https://sf-music-calendar.pages.dev**. Search, a
when filter (tonight, weekend, or a day picked from a calendar), a city picker (SF by
default; tick Oakland or Berkeley to add them), a venue-type filter (bars, clubs, small,
mid-size and large venues, other), a genre filter and a venue picker. The filters live in the URL, so a
view can be bookmarked or shared.

A LaunchAgent on the Mac rebuilds and redeploys it every Sunday at 9:00:

```bash
site/install-weekly.sh                              # install or update (tracks main)
launchctl kickstart gui/$(id -u)/local.musiclist-site   # run it now
tail -f ~/.musiclist-site/weekly.log
site/install-weekly.sh --uninstall
```

Working on the page itself:

```bash
python site/build.py              # scrape every venue into ~/.musiclist-site, write site/dist/
python site/build.py --no-scrape  # rebuild from the last scrape
python -m http.server -d site/dist 8791
python site/build.py --deploy     # publish (refuses if the scrape looks broken)
```

## Development
```bash
pip install -e .

make test         # Offline tests (parsers run on fixtures, no network)
music doctor      # The live check: did any venue's site change?
make format       # Format code
```

Adding a venue on a platform above is a single entry in `venues_config.py`
pointing at the shared scraper; see `LLM_CONTEXT.md`.

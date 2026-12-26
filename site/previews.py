"""A Deezer song for each headliner the weekly Spotify playlist didn't match, so its
show gets a play button too.

The playlist (site/playlist.py) only searches acts playing in the next few weeks, since
Spotify caps searches; Deezer's public API needs no key and covers every date. An act is
matched by exact name, which alone would give "Porter", a DJ at a goth club, the songs
of a Mexican rock band. So a fair share of the artist's albums must also be in the show's
genre, and a show with no genre (comedy, films, theme nights) gets no button.

Lookups are cached in the data dir (deezer-previews.json); misses are looked up again
after a few weeks. A build spends at most LOOKUP_BUDGET seconds on new ones.
"""

from __future__ import annotations

import json
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import genres as gn  # noqa: E402
import playlist as pl  # noqa: E402

CACHE_NAME = "deezer-previews.json"
LOOKUP_BUDGET = 360  # seconds per build; the first one has every act to look up
WORKERS = 6
PAUSE = 0.6  # before each call, per worker: within Deezer's 50 calls per 5 seconds
MIN_SHARE = (
    0.25  # of an artist's albums in the show's genre (right ones measured 0.4 up)
)
NAMESAKES = 3  # artists sharing the name to try, most fans first
# nights named for their theme ("Project X: 2010s Dance Party"), not for an act
THEME = re.compile(r"\b(party|rave|tribute|(?:19|20)?\d0['’]?s)\b", re.I)


def client() -> gn.Deezer:
    """Made here so its LookupFailed is the one this module catches."""
    return gn.Deezer(pause=PAUSE)


def act(event, genre: str | None) -> str | None:
    """The name to look up for a show, or None if it shouldn't get a button."""
    if not genre or not event.artists or THEME.search(event.artists[0]):
        return None
    if gn.NOT_MUSIC.search(" ".join(event.artists)):
        return None
    return gn.act_name(event.artists[0])


def find_song(deezer: gn.Deezer, name: str, genre: str) -> dict:
    """The top playable song of the artist called `name` who makes `genre`; {} if none."""
    artists = deezer.artists(name)
    for artist in artists[:NAMESAKES]:
        buckets = Counter()
        for g, n in deezer.album_genres(artist).items():
            buckets[gn.bucket(g)] += n
        del buckets[None]
        # an artist whose albums carry no genre is trusted only when the name is theirs alone
        if buckets and buckets[genre] < MIN_SHARE * sum(buckets.values()):
            continue
        if not buckets and len(artists) > 1:
            continue
        for track in deezer.top(artist):
            if track.get("preview"):
                return {
                    "id": track["id"],
                    "song": track["title"],
                    "artist": artist["name"],
                }
    return {}


def songs(
    events, genres, have, path: Path, deezer=None, budget=LOOKUP_BUDGET, log=print
) -> dict:
    """Headliner -> Deezer track id, for headliners not in `have`. Looks acts up only when
    given a client, so offline builds and tests use the cache alone."""
    try:
        cache = json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        cache = {}
    wanted = {}  # headliner -> (cache key, name, genre)
    for e, genre in zip(events, genres):
        name = act(e, genre)
        if name and e.artists[0] not in have:
            wanted.setdefault(e.artists[0], (f"{pl.norm(name)}|{genre}", name, genre))

    today = date.today()

    def due(key: str) -> bool:
        hit = cache.get(key)
        if hit is None:
            return True
        age = today - date.fromisoformat(hit["checked"])
        return not hit.get("id") and age.days >= gn.RECHECK_MISS_DAYS

    todo = {key: (name, genre) for key, name, genre in wanted.values() if due(key)}
    if deezer is not None and todo:
        deadline = time.monotonic() + budget
        failures = []

        def look(item):
            key, (name, genre) = item
            if time.monotonic() > deadline or len(failures) >= gn.MAX_FAILURES:
                return None
            try:
                found = find_song(deezer, name, genre)
            except gn.LookupFailed as e:
                failures.append(e)
                return None
            return key, {"name": name, "checked": today.isoformat(), **found}

        with ThreadPoolExecutor(WORKERS) as pool:
            done = dict(filter(None, pool.map(look, todo.items())))
        cache.update(done)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, indent=1, sort_keys=True, ensure_ascii=False))
        tmp.replace(path)
        left = len(todo) - len(done)
        log(
            f"previews: looked up {len(done)} acts on Deezer, "
            f"{sum(1 for d in done.values() if d.get('id'))} have a song"
            + (f", {left} left for next build" if left else "")
            + (f" (last error: {failures[-1]})" if failures else "")
        )
    return {
        head: cache[key]["id"]
        for head, (key, _, _) in wanted.items()
        if cache.get(key, {}).get("id")
    }

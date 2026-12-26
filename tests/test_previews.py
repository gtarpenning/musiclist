"""Deezer songs for headliners the Spotify playlist didn't match (site/previews.py)."""

import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import date, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from models import Event  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "site_previews", ROOT / "site" / "previews.py"
)
pv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pv)


def show(*artists):
    return Event(
        venue="Cat Club",
        date=date(2026, 12, 26),
        time=time(21),
        artists=list(artists),
        url="https://x",
    )


class FakeDeezer:
    """name -> [(artist id, {genre: albums}, [(track id, has a clip)])], most fans first"""

    def __init__(self, known, fail=()):
        self.known, self.fail, self.asked = known, fail, []

    def artists(self, name):
        self.asked.append(name)
        if name in self.fail:
            raise pv.gn.LookupFailed("quota")
        return [
            {"id": i, "name": name, "genres": g, "top": t}
            for i, g, t in self.known.get(name, [])
        ]

    def album_genres(self, artist):
        return artist["genres"]

    def top(self, artist):
        return [
            {"id": i, "title": "Song", "preview": "https://clip" if clip else ""}
            for i, clip in artist["top"]
        ]


class PreviewsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "deezer-previews.json"

    def songs(self, shows, deezer=None, have=(), **kw):
        events, genres = zip(*shows)
        return pv.songs(
            events, genres, have, self.path, deezer, log=lambda m: None, **kw
        )

    def test_artist_must_make_the_shows_genre(self):
        rock = (1, {"Alternative": 30, "Dance": 1}, [(11, True)])
        house = (2, {"Dance": 1}, [(21, False), (22, True)])
        porter = [(show("Porter"), "electronic")]
        self.assertEqual(self.songs(porter, FakeDeezer({"Porter": [rock]})), {})
        self.path.unlink()
        # a namesake with fewer fans is taken when the genre is theirs; so is the
        # first of their songs with a clip
        self.assertEqual(
            self.songs(porter, FakeDeezer({"Porter": [rock, house]})), {"Porter": 22}
        )

    def test_artist_without_genres_needs_the_name_to_themselves(self):
        a, b = (1, {}, [(11, True)]), (2, {}, [(21, True)])
        self.assertEqual(
            self.songs(
                [(show("Solo"), "folk"), (show("Shared"), "folk")],
                FakeDeezer({"Solo": [a], "Shared": [a, b]}),
            ),
            {"Solo": 11},
        )

    def test_theme_nights_comedy_and_matched_acts_are_not_looked_up(self):
        deezer = FakeDeezer({})
        self.songs(
            [
                (show("Project X: 2010s Dance Party"), "hip-hop"),
                (show("Jimmy Carr"), None),
                (show("Ali Wong", "Comedy Show"), "pop"),
                (show("Chuck Prophet"), "indie"),
            ],
            deezer,
            have={"Chuck Prophet": ["id", "isrc"]},
        )
        self.assertEqual(deezer.asked, [])

    def test_cache_failures_and_rechecks(self):
        shows = [(show("DJ Quik with Band"), "hip-hop"), (show("Nobody"), "rock")]
        quik = {"DJ Quik with Band": [(1, {"Rap/Hip Hop": 5}, [(11, True)])]}
        self.assertEqual(
            self.songs(shows, FakeDeezer(quik, fail=("Nobody",))),
            {"DJ Quik with Band": 11},
        )
        self.assertEqual(len(json.loads(self.path.read_text())), 1)  # failure not kept
        again = FakeDeezer(quik)
        self.songs(shows, again)
        self.assertEqual(again.asked, ["Nobody"])
        self.assertEqual(self.songs(shows), {"DJ Quik with Band": 11})  # offline
        cache = json.loads(self.path.read_text())
        for hit in cache.values():
            hit["checked"] = (date.today() - timedelta(days=30)).isoformat()
        self.path.write_text(json.dumps(cache))
        later = FakeDeezer(quik)
        self.songs(shows, later)
        self.assertEqual(later.asked, ["Nobody"])  # only misses are looked up again

    def test_time_budget(self):
        deezer = FakeDeezer({})
        self.songs([(show("Act"), "rock")], deezer, budget=-1)
        self.assertEqual(deezer.asked, [])

    def test_client_raises_the_failure_this_module_catches(self):
        self.assertIsInstance(pv.client(), pv.gn.Deezer)


if __name__ == "__main__":
    unittest.main()

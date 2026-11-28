"""Offline tests for site/cloud_weekly.py: state packing and the per-city flow,
with a fake KV and fake build/playlist steps (no network, no deploy)."""

import importlib.util
import io
import json
import sqlite3
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent


def load_runner():
    # "site" is also a stdlib module name, so load the script by path.
    spec = importlib.util.spec_from_file_location(
        "site_cloud_weekly", ROOT / "site" / "cloud_weekly.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cw = load_runner()


class FakeKV:
    def __init__(self, data=None, fail_get=False):
        self.data = dict(data or {})
        self.fail_get = fail_get
        self.puts = []

    def get(self, key):
        if self.fail_get:
            raise OSError("network down")
        return self.data.get(key)

    def put(self, key, value):
        self.puts.append(key)
        self.data[key] = value


class FakeSteps:
    """Stands in for build.py and playlist.py; records what ran."""

    def __init__(
        self, repo, shows=500, build_exit=0, rotate=False, stale=(), quota=False
    ):
        self.repo, self.shows, self.build_exit, self.quota = (
            repo,
            shows,
            build_exit,
            quota,
        )
        self.rotate, self.stale, self.ran, self.cmds = rotate, stale, [], []

    def __call__(self, cmd, log, env=None, cwd=None):
        script = Path(str(cmd[1])).name
        self.ran.append(script)
        self.cmds.append([str(c) for c in cmd])
        if script == "build.py":
            dist = self.repo / "site" / "dist"
            dist.mkdir(parents=True, exist_ok=True)
            venues = [{"name": "A", "stale": False}] + [
                {"name": n, "stale": True} for n in self.stale
            ]
            data = {"generated": "2026-11-29T09:01-08:00", "venues": venues}
            (dist / "events.json").write_text(json.dumps(data))
            db = Path(env["MUSICLIST_HOME"]) / "musiclist.db"
            sqlite3.connect(db).execute(
                "create table if not exists t (x)"
            ).connection.commit()
            out = f"{self.shows} upcoming shows, 30/32 venues refreshed\n"
            if "--hydrate" in self.cmds[-1]:
                out = "filled in 1 venues from the other scrape: The Fillmore\n" + out
            if self.build_exit:
                out += "NOT deploying: scrape looks broken\n"
            return self.build_exit, out
        if self.rotate:
            Path(env["SPOTIFY_TOKEN_FILE"]).write_text('{"refresh_token": "new"}')
        quota = (
            "Spotify API quota exceeded: stopping after 3 searches\n"
            if self.quota
            else ""
        )
        return (
            0,
            quota
            + "playlist 'SF Music Calendar': 140 songs for 300 artists over 28 days "
            "(3 new searches, 120 ranked by Deezer fans) -> https://open.spotify.com/x\n",
        )


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.repo = self.tmp / "repo"
        patcher = patch.object(cw, "WORK", self.tmp / "work")
        patcher.start()
        self.addCleanup(patcher.stop)

    def refresh(self, kv, steps, live=True):
        return cw.refresh_city(
            "sf",
            kv,
            run=steps,
            checkout=lambda city, log: self.repo,
            python_env=lambda repo, log: Path("python"),
            wait_until_live=lambda project, generated: (
                None if live else "it serves the old build"
            ),
        )

    def seeded(self, shows=None):
        home = self.tmp / "seed"
        home.mkdir(exist_ok=True)
        if shows:
            (home / "last-run.json").write_text(json.dumps({"shows": shows}))
        return {
            "sf/state.tgz": cw.pack(home),
            "spotify-login": b'{"refresh_token": "old"}',
        }

    def test_good_week_is_ok_and_saves_state_but_not_an_unchanged_login(self):
        kv, steps = FakeKV(self.seeded(shows=480)), FakeSteps(self.repo, stale=["B"])
        lines, result = self.refresh(kv, steps)
        self.assertEqual(result, "RESULT: OK")
        self.assertEqual(steps.ran, ["build.py", "playlist.py"])
        self.assertIn("sf: 500 shows (last week 480), 30/32 venues refreshed", lines)
        self.assertIn("sf: stale (kept last good scrape): B", lines)
        self.assertIn(
            "sf: playlist 140 songs for 300 artists (3 new searches, 120 ranked by Deezer fans)",
            lines,
        )
        self.assertEqual(kv.puts, ["sf/state.tgz"])
        restored = self.tmp / "restored"
        cw.unpack(kv.data["sf/state.tgz"], restored)
        self.assertEqual(
            sorted(p.name for p in restored.iterdir()),
            ["last-run.json", "musiclist.db"],
        )
        self.assertEqual(
            json.loads((restored / "last-run.json").read_text())["shows"], 500
        )

    def test_the_macs_scrape_is_handed_to_the_build_but_never_written_back(self):
        mac = self.tmp / "mac"
        mac.mkdir()
        sqlite3.connect(mac / "musiclist.db").close()
        (mac / "._musiclist.db").write_bytes(
            b"Mac OS X"
        )  # what a Mac tar adds; sorts first
        buf = io.BytesIO()  # packed like mac_hydrate.sh's tar, not cw.pack
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for f in sorted(mac.iterdir()):
                tar.add(f, arcname=f.name)
        kv = FakeKV({**self.seeded(), "sf/hydrate.tgz": buf.getvalue()})
        steps = FakeSteps(self.repo)
        lines, result = self.refresh(kv, steps)
        build = steps.cmds[0]
        self.assertEqual(Path(build[build.index("--hydrate") + 1]).name, "musiclist.db")
        self.assertIn(
            "sf: filled in 1 venues from the other scrape: The Fillmore (the Mac)",
            lines,
        )
        self.assertNotIn("sf/hydrate.tgz", kv.puts)
        self.assertEqual(result, "RESULT: OK")

    def test_spotify_quota_running_out_warns(self):
        _, result = self.refresh(
            FakeKV(self.seeded()), FakeSteps(self.repo, quota=True)
        )
        self.assertEqual(
            result, "RESULT: WARN: Spotify's quota ran out, so new artists wait a week"
        )

    def test_live_check_says_what_it_saw(self):
        forbidden = cw.urllib.error.HTTPError("u", 403, "Forbidden", None, None)
        with patch.object(cw, "live_generated", side_effect=[forbidden, "new"]):
            self.assertIsNone(cw.wait_until_live("p", "new", tries=2, pause=0))
        with patch.object(cw, "live_generated", side_effect=[forbidden, "old"]):
            self.assertEqual(
                cw.wait_until_live("p", "new", tries=2, pause=0),
                "it serves the old build",
            )
        with patch.object(cw, "live_generated", side_effect=forbidden):
            self.assertIn("403", cw.wait_until_live("p", "new", tries=1, pause=0))

    def test_no_mac_scrape_builds_without_it(self):
        steps = FakeSteps(self.repo)
        self.refresh(FakeKV(self.seeded()), steps)
        self.assertNotIn("--hydrate", steps.cmds[0])

    def test_rotated_login_is_pushed_back(self):
        kv = FakeKV(self.seeded())
        self.refresh(kv, FakeSteps(self.repo, rotate=True))
        self.assertEqual(kv.data["spotify-login"], b'{"refresh_token": "new"}')

    def test_unreadable_kv_fails_without_overwriting_it(self):
        kv = FakeKV(fail_get=True)
        steps = FakeSteps(self.repo)
        _, result = self.refresh(kv, steps)
        self.assertTrue(result.startswith("RESULT: FAIL: couldn't read saved data"))
        self.assertEqual((steps.ran, kv.puts), ([], []))

    def test_refused_deploy_fails_skips_playlist_and_still_saves_the_database(self):
        kv, steps = FakeKV(self.seeded()), FakeSteps(self.repo, build_exit=1)
        lines, result = self.refresh(kv, steps)
        self.assertIn("scrape looked broken, not deployed", result)
        self.assertEqual(steps.ran, ["build.py"])
        self.assertEqual(kv.puts, ["sf/state.tgz"])

    def test_site_not_serving_the_new_build_fails(self):
        _, result = self.refresh(
            FakeKV(self.seeded()), FakeSteps(self.repo), live=False
        )
        self.assertIn("isn't serving this build", result)

    def test_big_drop_in_shows_warns(self):
        _, result = self.refresh(
            FakeKV(self.seeded(shows=1000)), FakeSteps(self.repo, shows=500)
        )
        self.assertEqual(result, "RESULT: WARN: shows fell from 1000 to 500")

    def test_missing_state_and_login_warn(self):
        steps = FakeSteps(self.repo)
        _, result = self.refresh(FakeKV(), steps)
        self.assertIn("no saved data in KV", result)
        self.assertIn("no Spotify login in KV", result)
        self.assertEqual(steps.ran, ["build.py"])

    def test_pack_folds_the_wal_into_the_database(self):
        home = self.tmp / "h"
        home.mkdir()
        con = sqlite3.connect(home / "musiclist.db")
        con.execute("pragma journal_mode=wal")
        con.execute("create table t (x)")
        con.execute("insert into t values (42)")
        con.commit()  # left open: the row may live only in the -wal file
        blob = cw.pack(home)
        con.close()
        out = self.tmp / "out"
        cw.unpack(blob, out)
        self.assertEqual([p.name for p in out.iterdir()], ["musiclist.db"])
        self.assertEqual(
            sqlite3.connect(out / "musiclist.db").execute("select x from t").fetchall(),
            [(42,)],
        )


class KVTest(unittest.TestCase):
    def test_missing_settings_are_named(self):
        with self.assertRaisesRegex(
            RuntimeError, "CLOUDFLARE_ACCOUNT_ID, MUSIC_STATE_KV"
        ):
            cw.KV({"CLOUDFLARE_API_TOKEN": "t"})


if __name__ == "__main__":
    unittest.main()

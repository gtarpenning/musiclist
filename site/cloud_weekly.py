#!/usr/bin/env python3
"""Weekly refresh of both music calendars, run by a Claude cloud scheduled task.

    python3 site/cloud_weekly.py sf
    python3 site/cloud_weekly.py boston

The task checks out musiclist and boston-music-calendar side by side. A cloud run
starts on an empty machine, so for one city this:
  1. pulls the city's data (event database, Spotify caches) and the shared
     Spotify login from Cloudflare KV,
  2. runs the city's usual build (scrape, export, deploy) and playlist refresh,
  3. checks the live site now serves this build,
  4. pushes the data, and the login if Spotify rotated it, back to KV.
It prints a few summary lines, the last one "RESULT: OK", "RESULT: WARN: ..." or
"RESULT: FAIL: ...". Each step's full output is in /tmp/music-weekly/<city>.log.

Needs CLOUDFLARE_API_TOKEN (Cloudflare Pages: Edit and Workers KV Storage: Edit),
CLOUDFLARE_ACCOUNT_ID and MUSIC_STATE_KV (the KV namespace id) in the cloud
environment; scheduled tasks can't carry variables themselves. Standard library
only, so it runs before the city's own packages are installed.

A few venue sites refuse cloud IPs (Live Nation's 429s, Cloudflare 403s). The
Mac scrapes every venue when it's awake (site/mac_hydrate.sh) and leaves that
database in KV as <city>/hydrate.tgz; build.py takes those venues from it when
it's newer. Without a recent Mac scrape they show as stale with their last
good listings.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = Path(os.environ.get("MUSIC_WEEKLY_DIR", "/tmp/music-weekly"))
# Each city's repo is checked out side by side (the scheduled task lists both).
CITIES = {
    "sf": {
        "repo": "musiclist",
        "home_var": "MUSICLIST_HOME",
        "project": "sf-music-calendar",
    },
    "boston": {
        "repo": "boston-music-calendar",
        "home_var": "BOSMUSIC_HOME",
        "project": "boston-music-calendar",
    },
}
KEEP = (
    "*.db",
    "spotify-tracks.json",
    "spotify-playlist.json",
    "artist-genres.json",
    "deezer-previews.json",
    "last-run.json",
)
LOGIN_KEY = "spotify-login"
DROP_WARN = 0.7  # warn when a week has fewer than this share of last week's shows
TZ = "America/Los_Angeles"  # what "today" meant when this ran on the Mac
SHOWS_RE = re.compile(r"(\d+) upcoming shows, (\d+)/(\d+) venues refreshed")
FILLED_RE = re.compile(r"filled in \d+ venues from the other scrape: .*")
PLAYLIST_RE = re.compile(
    r"playlist '.*?': (\d+) songs for (\d+) artists(?: over \d+ days \((.*?)\))?"
)
# pages.dev (Cloudflare) answers urllib's default "Python-urllib" agent with a 403
USER_AGENT = "music-calendars-weekly/1.0 (+https://github.com/gtarpenning/musiclist)"


class KV:
    """Cloudflare Workers KV over its REST API."""

    def __init__(self, env=os.environ):
        missing = [
            k
            for k in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "MUSIC_STATE_KV")
            if not env.get(k)
        ]
        if missing:
            raise RuntimeError(
                f"not set in the cloud environment: {', '.join(missing)}"
            )
        self.token = env["CLOUDFLARE_API_TOKEN"]
        self.base = (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{env['CLOUDFLARE_ACCOUNT_ID']}/storage/kv/namespaces/"
            f"{env['MUSIC_STATE_KV']}/values/"
        )

    def _call(self, method: str, key: str, data: bytes | None = None) -> bytes:
        req = urllib.request.Request(
            self.base + urllib.parse.quote(key, safe=""),
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/octet-stream",
            },
        )
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read()

    def get(self, key: str) -> bytes | None:
        try:
            return self._call("GET", key)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise

    def put(self, key: str, data: bytes) -> None:
        self._call("PUT", key, data)


def pack(home: Path) -> bytes:
    """The files worth keeping from a city's data dir, as a .tar.gz."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for pattern in KEEP:
            for f in sorted(home.glob(pattern)):
                if f.suffix == ".db":  # fold the WAL in, so the .db alone is complete
                    con = sqlite3.connect(f)
                    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    con.close()
                tar.add(f, arcname=f.name)
    return buf.getvalue()


def unpack(blob: bytes, home: Path) -> None:
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        tar.extractall(home, filter="data")


def run(cmd, log: Path, **kw) -> tuple[int, str]:
    """Run a step, append its output to the city's log, return (exit code, output)."""
    p = subprocess.run(
        [str(c) for c in cmd],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        **kw,
    )
    with log.open("a") as f:
        f.write(f"\n$ {' '.join(map(str, cmd))}\n{p.stdout}")
    return p.returncode, p.stdout


def checkout(city: dict, log: Path) -> Path:
    if city["repo"] == "musiclist":
        return ROOT
    repo = ROOT.parent / city["repo"]
    if not (repo / "site" / "build.py").exists():
        raise RuntimeError(
            f"{city['repo']} isn't checked out next to musiclist: add "
            f"github.com/gtarpenning/{city['repo']} to the scheduled task's repositories"
        )
    return repo


def python_env(repo: Path, log: Path) -> Path:
    venv = WORK / "venv"
    if not (venv / "bin" / "python").exists():
        run([sys.executable, "-m", "venv", venv], log)
    code, out = run(
        [venv / "bin" / "python", "-m", "pip", "install", "--quiet",
         "--disable-pip-version-check", "-r", repo / "requirements.txt"],
        log,
    )  # fmt: skip
    if code:
        raise RuntimeError(f"pip install failed: {out.strip()[-200:]}")
    return venv / "bin" / "python"


def live_generated(project: str) -> str | None:
    url = f"https://{project}.pages.dev/events.json?check={uuid.uuid4().hex}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r).get("generated")


def wait_until_live(
    project: str, generated: str, tries: int = 6, pause: float = 10
) -> str | None:
    """None once the live site serves `generated`, else what the last check got."""
    for attempt in range(tries):
        try:
            seen = live_generated(project)
            if seen == generated:
                return None
            last = f"it serves the {seen} build"
        except (urllib.error.URLError, ValueError, TimeoutError) as e:
            last = f"checking it failed: {e}"
        if attempt < tries - 1:
            time.sleep(pause)
    return last


def refresh_city(key: str, kv, run=run, checkout=checkout, python_env=python_env,
                 wait_until_live=wait_until_live) -> tuple[list[str], str]:  # fmt: skip
    """Do one city's weekly refresh; return (summary lines, RESULT line)."""
    city = CITIES[key]
    WORK.mkdir(parents=True, exist_ok=True)
    log = WORK / f"{key}.log"
    log.write_text("")
    home = WORK / f"{key}-home"
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir()
    login_file = WORK / "spotify.json"
    lines, fails, warns = [], [], []

    # 1. Saved data. If it can't be read, stop: pushing later would overwrite it.
    try:
        state = kv.get(f"{key}/state.tgz")
        login = kv.get(LOGIN_KEY)  # the other city may have rotated it minutes ago
        mac = kv.get(f"{key}/hydrate.tgz")  # the Mac's latest scrape, if any
        if state:
            unpack(state, home)
        mac_db = None
        if mac:
            shutil.rmtree(WORK / f"{key}-mac", ignore_errors=True)
            unpack(mac, WORK / f"{key}-mac")
            # skip "._x.db": macOS tar can add these metadata files beside the real one
            dbs = sorted((WORK / f"{key}-mac").glob("*.db"))
            mac_db = next((p for p in dbs if not p.name.startswith("._")), None)
    except Exception as e:
        return lines, f"RESULT: FAIL: couldn't read saved data from Cloudflare KV ({e})"
    if not state:
        warns.append("no saved data in KV, started from an empty database")
    if login:
        login_file.write_bytes(login)
        os.chmod(login_file, 0o600)
    else:
        warns.append("no Spotify login in KV, playlist not refreshed")
    try:
        last = json.loads((home / "last-run.json").read_text())
    except (FileNotFoundError, ValueError):
        last = {}

    try:
        repo = checkout(city, log)
        py = python_env(repo, log)
        env = {
            **os.environ,
            city["home_var"]: str(home),
            "SPOTIFY_TOKEN_FILE": str(login_file),
            "TZ": TZ,
        }

        # 2. Build and deploy (build.py itself refuses to deploy a broken scrape).
        build = [py, repo / "site" / "build.py", "--deploy"]
        code, out = run(
            build + (["--hydrate", mac_db] if mac_db else []), log, env=env, cwd=repo
        )
        m = SHOWS_RE.search(out)
        shows = int(m.group(1)) if m else 0
        dist = repo / "site" / "dist" / "events.json"
        data = json.loads(dist.read_text()) if dist.exists() else {}
        if m:
            was = f" (last week {last['shows']})" if last.get("shows") else ""
            lines.append(
                f"{key}: {shows} shows{was}, {m.group(2)}/{m.group(3)} venues refreshed"
            )
        filled = FILLED_RE.search(out)
        if filled:
            lines.append(f"{key}: {filled.group(0)} (the Mac)")
        stale = [v["name"] for v in data.get("venues", []) if v.get("stale")]
        if stale:
            lines.append(f"{key}: stale (kept last good scrape): {', '.join(stale)}")
        if code:
            why = (
                "scrape looked broken, not deployed"
                if "NOT deploying" in out
                else "build failed"
            )
            fails.append(f"{why} (exit {code})")
            lines.append(
                f"{key}: build output ends:\n"
                + "\n".join(out.strip().splitlines()[-12:])
            )
        elif problem := wait_until_live(city["project"], data.get("generated")):
            fails.append(
                f"deployed, but https://{city['project']}.pages.dev isn't serving this build ({problem})"
            )
        else:
            lines.append(
                f"{key}: deployed, https://{city['project']}.pages.dev serves this build"
            )
        if m and last.get("shows") and shows < DROP_WARN * last["shows"]:
            warns.append(f"shows fell from {last['shows']} to {shows}")
        if not code:
            (home / "last-run.json").write_text(
                json.dumps({"shows": shows, "generated": data.get("generated")})
            )

        # 3. Playlist (only after a good build: it reads this week's events.json).
        if login and not code:
            pcode, pout = run(
                [py, repo / "site" / "playlist.py"], log, env=env, cwd=repo
            )
            pm = PLAYLIST_RE.search(pout)
            if pcode or not pm:
                fails.append("playlist refresh failed")
                lines.append(
                    f"{key}: playlist output ends:\n"
                    + "\n".join(pout.strip().splitlines()[-8:])
                )
            else:
                detail = f" ({pm.group(3)})" if pm.group(3) else ""
                lines.append(
                    f"{key}: playlist {pm.group(1)} songs for {pm.group(2)} artists{detail}"
                )
                if "quota exceeded" in pout:
                    warns.append("Spotify's quota ran out, so new artists wait a week")
    except Exception as e:
        fails.append(str(e))
    finally:
        # 4. Save what this run learned, even after a failure (the database only grows).
        try:
            kv.put(f"{key}/state.tgz", pack(home))
            if login_file.exists() and login_file.read_bytes() != login:
                kv.put(LOGIN_KEY, login_file.read_bytes())
        except Exception as e:
            fails.append(f"couldn't save data to Cloudflare KV ({e})")

    if fails:
        return lines, "RESULT: FAIL: " + "; ".join(fails + warns)
    if warns:
        return lines, "RESULT: WARN: " + "; ".join(warns)
    return lines, "RESULT: OK"


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in CITIES:
        print(f"usage: cloud_weekly.py {{{'|'.join(CITIES)}}}")
        return 2
    started = time.time()
    try:
        lines, result = refresh_city(argv[0], KV())
    except RuntimeError as e:  # setup problems, e.g. a missing environment variable
        lines, result = [], f"RESULT: FAIL: {e}"
    print("\n".join(lines + [f"{argv[0]}: took {time.time() - started:.0f}s", result]))
    return 1 if result.startswith("RESULT: FAIL") else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

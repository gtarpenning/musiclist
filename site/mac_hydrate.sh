#!/bin/bash
# Scrape both calendars from this Mac and leave the results for the Sunday cloud run.
#
# A few venues refuse cloud IPs (Live Nation's rooms, Rickshaw Stop, The Midway).
# When this Mac is awake, this scrapes every venue of both cities (no deploy, no
# Spotify) and puts each city's database in Cloudflare KV as <city>/hydrate.tgz.
# The cloud build fills any venue it couldn't reach from there, if it's newer
# (site/cloud_weekly.py, site/build.py --hydrate).
#
#   site/mac_hydrate.sh install      # daily at 7:00, or on the next wake if asleep
#   site/mac_hydrate.sh uninstall
#   launchctl kickstart gui/$(id -u)/local.music-hydrate    # run it now
#
# Uses the dedicated clones and venvs in ~/.musiclist-site and ~/.bosmusic-site
# (reset to origin/main each run), separate data dirs (<site>/hydrate), and this
# Mac's wrangler login. Log: ~/.musiclist-site/hydrate.log
set -uo pipefail

LABEL="local.music-hydrate"
KV_NAMESPACE="06bb0e2ded234409bf10ccfe72f0887b" # music-calendars-state
BIN="$HOME/.musiclist-site/bin"
LOG="$HOME/.musiclist-site/hydrate.log"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"
# Python 3.12+ with OpenSSL 3: Cloudflare-fronted venues reject OpenSSL 1.1 handshakes
PYTHON="$HOME/.pyenv/versions/3.13.2/bin/python3"

export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }

install_agent() {
  launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
  if [ "${1:-}" = "uninstall" ]; then
    rm -f "$PLIST" "$BIN/mac_hydrate.sh"
    echo "removed $LABEL"
    return
  fi
  mkdir -p "$BIN" "$HOME/Library/LaunchAgents"
  install -m 755 "$0" "$BIN/mac_hydrate.sh"
  cat >"$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>$BIN/mac_hydrate.sh</string>
  </array>
  <key>WorkingDirectory</key>
  <string>$HOME/.musiclist-site</string>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key>
    <integer>7</integer>
    <key>Minute</key>
    <integer>0</integer>
  </dict>
  <key>StandardOutPath</key>
  <string>$LOG</string>
  <key>StandardErrorPath</key>
  <string>$LOG</string>
</dict>
</plist>
PLIST
  launchctl bootstrap "$DOMAIN" "$PLIST"
  echo "installed $LABEL: daily at 7:00 (on wake if missed), log $LOG"
}

# hydrate_city KEY SITE_HOME REPO_URL HOME_VAR
hydrate_city() {
  local key=$1 site=$2 url=$3 var=$4
  local repo="$site/repo" venv="$site/venv" data="$site/hydrate"
  log "[$key] updating $repo"
  [ -d "$repo/.git" ] || git clone --quiet "$url" "$repo" || return 1
  git -C "$repo" fetch --quiet origin main || return 1
  git -C "$repo" checkout --quiet --force -B main origin/main || return 1
  [ -x "$venv/bin/python" ] || "$PYTHON" -m venv "$venv" || return 1
  "$venv/bin/pip" install --quiet --disable-pip-version-check -r "$repo/requirements.txt" || return 1

  log "[$key] scraping every venue into $data"
  mkdir -p "$data"
  local out="$site/hydrate-build.log" # the last run's full build output
  if ! env "$var=$data" "$venv/bin/python" "$repo/site/build.py" >"$out" 2>&1; then
    tail -5 "$out"
    return 1
  fi
  grep -E "venues refreshed" "$out"
  local db
  db=$(ls "$data"/*.db 2>/dev/null | head -1)
  [ -n "$db" ] || return 1
  sqlite3 "$db" "PRAGMA wal_checkpoint(TRUNCATE);" >/dev/null || return 1 # fold the WAL in

  local tgz="$site/hydrate.tgz"
  # COPYFILE_DISABLE: no "._x.db" metadata entries, which Linux unpacks as real files
  COPYFILE_DISABLE=1 tar -czf "$tgz" -C "$data" "$(basename "$db")" || return 1
  npx -y wrangler kv key put --remote --namespace-id "$KV_NAMESPACE" \
    "$key/hydrate.tgz" --path "$tgz" >/dev/null || return 1
  log "[$key] uploaded $key/hydrate.tgz ($(($(stat -f %z "$tgz") / 1024)) KB)"
}

main() {
  case "${1:-}" in
  install | uninstall)
    install_agent "${1:-}"
    return
    ;;
  esac
  cd "$HOME/.musiclist-site" || return 1 # launchd starts jobs in "/"
  local failed=()
  hydrate_city sf "$HOME/.musiclist-site" https://github.com/gtarpenning/musiclist.git MUSICLIST_HOME || failed+=(SF)
  hydrate_city boston "$HOME/.bosmusic-site" https://github.com/gtarpenning/boston-music-calendar.git BOSMUSIC_HOME || failed+=(Boston)
  if [ ${#failed[@]} -gt 0 ]; then
    log "FAILED: ${failed[*]} (the cloud run keeps those venues' last good listings)"
    /usr/bin/osascript -e "display notification \"Mac scrape for the cloud run failed: ${failed[*]}. Log: $LOG\" with title \"Music calendars\"" || true
    return 1
  fi
  log "done"
}

main "$@"
exit $?

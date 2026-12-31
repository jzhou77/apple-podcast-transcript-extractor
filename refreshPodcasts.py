#!/usr/bin/env python3
"""Make the Podcasts app check your followed shows for new episodes now, wait
until its database is up to date, and list the episodes that were added.

The app checks shows when it comes to the foreground, but skips any it checked
recently. This script brings it to the front for about a second, then gives
focus back to the app you were using. If every show was already checked within
--max-age minutes, it does nothing. The database is only read, never written."""

import argparse
import re
import sqlite3
import subprocess
import sys
import time

from podcast_db import CORE_DATA_EPOCH_OFFSET, DEFAULT_DB_PATH, core_data_to_datetime

# The app ignores a foreground event this soon after the previous one it acted
# on. Apple's servers set the value; the app logs it as "threshold bag value".
# It also skips shows it checked recently (see --max-age), and that counts as
# acting: this timestamp says nothing about whether any show was checked.
APP_THRESHOLD_SECONDS = 300

# Podcasts only refreshes on a background -> foreground transition. Hiding it
# puts it in the background; "open" (not "open -g", nor unhiding) brings it to
# the foreground. Afterwards, restore the focus and visibility it had before.
FOREGROUND_JXA = """
ObjC.import("AppKit");
var ID = "com.apple.podcasts";
var app = Application.currentApplication();
app.includeStandardAdditions = true;
function podcasts() {
    return $.NSRunningApplication.runningApplicationsWithBundleIdentifier(ID).js[0];
}
function frontmost() {
    var front = $.NSWorkspace.sharedWorkspace.frontmostApplication;
    return front.isNil() ? null : front.bundleIdentifier.js;
}
var before = podcasts();
var wasHidden = !before || before.hidden;
var previous = frontmost();
if (before && !before.hidden) { before.hide; delay(1); }
app.doShellScript("open -b " + ID);
delay(before ? 1 : 5);
if (previous && previous !== ID) {
    var now = podcasts();
    if (now) { now.hide; }
    app.doShellScript("open -b '" + previous.replace(/'/g, "") + "'");
    if (now && !wasHidden) { delay(0.5); now.unhide; }
}
"""


def open_db(db_path):
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10)


def last_refresh_attempt():
    """Unix time the app last acted on a foreground event, or None if unknown."""
    result = subprocess.run(
        ["defaults", "read", "com.apple.podcasts", "kMTAllPodcastsLastUpdatedDate"],
        capture_output=True, text=True,
    )
    match = re.fullmatch(r"[\d.]+", result.stdout.strip())
    return float(match.group()) + CORE_DATA_EPOCH_OFFSET if match else None


def trigger_refresh():
    subprocess.run(
        ["osascript", "-l", "JavaScript", "-e", FOREGROUND_JXA],
        check=True, capture_output=True, text=True, timeout=30,
    )


def newest_episode_key(db):
    return db.execute("SELECT COALESCE(MAX(Z_PK), 0) FROM ZMTEPISODE").fetchone()[0]


def stale_shows(db, since):
    """Titles of followed shows the app has not checked since `since` (Unix time)."""
    rows = db.execute(
        """SELECT ZTITLE FROM ZMTPODCAST
           WHERE ZSUBSCRIBED = 1 AND COALESCE(ZUPDATEDDATE, 0) < ?
           ORDER BY ZTITLE COLLATE NOCASE""",
        (since - CORE_DATA_EPOCH_OFFSET,),
    )
    return [title for (title,) in rows]


def episodes_added_after(db, key):
    """Episodes of followed shows inserted after primary key `key`, newest first."""
    return db.execute(
        """SELECT p.ZSTORECOLLECTIONID, p.ZTITLE, e.ZTITLE, e.ZPUBDATE,
                  e.ZTRANSCRIPTIDENTIFIER IS NOT NULL
           FROM ZMTEPISODE e JOIN ZMTPODCAST p ON e.ZPODCAST = p.Z_PK
           WHERE e.Z_PK > ? AND p.ZSUBSCRIBED = 1
           ORDER BY e.ZPUBDATE DESC""",
        (key,),
    ).fetchall()


def wait_for_refresh(db, since, timeout, poll=0.5, settle=2):
    """Wait until every followed show was checked. Returns the shows that weren't."""
    deadline = time.monotonic() + timeout
    while True:
        stale = stale_shows(db, since)
        if not stale:
            time.sleep(settle)  # let the last import commit
            return []
        if time.monotonic() >= deadline:
            return stale
        time.sleep(poll)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Exit status: 0 if every followed show is up to date, 1 otherwise.",
    )
    parser.add_argument("--db-path", default=DEFAULT_DB_PATH)
    parser.add_argument("--max-age", type=float, default=15, metavar="MINUTES",
                        help="Treat shows checked this recently as up to date (default: 15). "
                             "The app itself won't check a show again much sooner.")
    parser.add_argument("--timeout", type=float, default=60,
                        help="Seconds to wait for the app to finish (default: 60)")
    args = parser.parse_args()

    db = open_db(args.db_path)
    try:
        started = time.time()
        cutoff = started - args.max_age * 60
        if not stale_shows(db, cutoff):
            print(f"Already up to date: every followed show was checked in the "
                  f"last {args.max_age:g} minutes.")
            return 0
        last = last_refresh_attempt()
        if last and 0 <= started - last < APP_THRESHOLD_SECONDS:
            print(f"Error: the app won't refresh again for another "
                  f"{APP_THRESHOLD_SECONDS - (started - last):.0f}s. Try again then.",
                  file=sys.stderr)
            return 1
        key = newest_episode_key(db)
        try:
            trigger_refresh()
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            print(f"Error: could not bring Podcasts to the front: "
                  f"{(e.stderr or e)}", file=sys.stderr)
            return 1
        stale = wait_for_refresh(db, cutoff, args.timeout)
        added = episodes_added_after(db, key)
    finally:
        db.close()

    for show_id, show, title, pub_date, has_transcript in added:
        date = core_data_to_datetime(pub_date)
        print(f"{date:%Y-%m-%d}" if date else "(no date)", show_id, f"{show}: {title}",
              "" if has_transcript else "[no transcript yet]")
    print(f"{len(added)} new episode(s) in {time.time() - started:.0f}s.")
    if stale:
        print(f"Warning: {len(stale)} show(s) not refreshed within {args.timeout:.0f}s: "
              + ", ".join(t or "?" for t in stale), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

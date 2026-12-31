#!/usr/bin/env python3
"""Find ads in Apple Podcasts transcripts and keep them in a coupon database.

Subcommands:
  scan     detect ads in cached (or downloaded) TTML transcripts and store them
  coupons  search the stored coupons (business, URL, promo code, offer)
  ads      list the ads found in a podcast's episodes
  ad       show one ad creative and every episode it appeared in
"""

import argparse
import csv
import json
import os
import sqlite3
import sys

import ads_db
from ad_detect import RepetitionIndex, detect_ads
from podcast_db import (
    DEFAULT_DB_PATH,
    DEFAULT_TTML_DIR,
    core_data_to_datetime,
    episode_for_cached_ttml,
    find_cached_transcripts_for_show,
    find_shows,
    index_cached_ttml_files,
    match_downloaded_ttml_files,
)
from ttml_sentences import parse_sentences_file


def fmt_time(seconds):
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def resolve_show(library, query):
    shows = find_shows(library, query)
    if not shows:
        sys.exit(f"No podcast matches '{query}'. Run listPodcasts.py to see IDs.")
    if len(shows) > 1:
        lines = "\n".join(f"  {cid:<12} {title}" for cid, title in shows)
        sys.exit(f"'{query}' matches {len(shows)} podcasts; pass an ID instead:\n{lines}")
    return shows[0]


def _meta(episode_id, episode_title, pub_date, collection_id, podcast_title):
    dt = core_data_to_datetime(pub_date)
    return {
        "episode_id": episode_id,
        "episode_title": episode_title,
        "pub_date_str": dt.strftime("%Y-%m-%d") if dt else None,
        "store_collection_id": collection_id,
        "podcast_title": podcast_title,
    }


def collect_inputs(args, library):
    """[(ttml_path, meta)] for the TTML files this scan should cover."""
    if args.input_dir:
        if not args.show:
            sys.exit("-i/--input-dir needs --show so episodes can be matched to the library.")
        cid, title = resolve_show(library, args.show)
        inputs = []
        for path, ep in match_downloaded_ttml_files(library, cid, args.input_dir):
            if ep is None:
                print(f"  No episode matches {os.path.basename(path)}; scanning without metadata")
                inputs.append((path, _meta(None, os.path.basename(path)[:-5], None, cid, title)))
            else:
                inputs.append((path, _meta(ep["episode_id"], ep["episode_title"], ep["pub_date"], cid, title)))
        return inputs

    if args.show:
        cid, title = resolve_show(library, args.show)
        return [(ep["ttml_path"], _meta(ep["episode_id"], ep["episode_title"], ep["pub_date"], cid, title))
                for ep in find_cached_transcripts_for_show(library, cid, args.ttml_dir) if ep["ttml_path"]]

    by_identifier, _ = index_cached_ttml_files(args.ttml_dir)
    inputs = []
    for identifier, path in sorted(by_identifier.items()):
        ep = episode_for_cached_ttml(library, identifier)
        if ep is None:
            inputs.append((path, _meta(None, None, None, None, None)))
        else:
            inputs.append((path, _meta(ep["episode_id"], ep["episode_title"], ep["pub_date"],
                                       ep["store_collection_id"], ep["podcast_title"])))
    return inputs


def cmd_scan(args):
    library = sqlite3.connect(f"file:{args.db_path}?mode=ro", uri=True)
    try:
        inputs = collect_inputs(args, library)
    finally:
        library.close()
    if not inputs:
        print("No TTML files to scan. Open \"View Transcript\" in the Podcasts app or run fetchTranscripts.py first.")
        return

    db = ads_db.connect(args.ads_db)
    print(f"Reading {len(inputs)} transcripts...")
    episodes = []
    repetition = RepetitionIndex()
    for path, meta in inputs:
        path = os.path.abspath(path)
        try:
            sentences = parse_sentences_file(path)
        except Exception as e:
            print(f"  Skipping {path}: {e}")
            continue
        repetition.add_episode(path, sentences)
        mtime = os.path.getmtime(path)
        row = ads_db.episode_row(db, path)
        todo = args.rescan or row is None or row[1] != mtime
        episodes.append((path, mtime, meta, sentences, todo))

    todo = [e for e in episodes if e[4]]
    print(f"Scanning {len(todo)} transcripts ({len(episodes) - len(todo)} unchanged since the last scan)")

    # Pass 1 finds ads by their cues; pass 2 re-runs with those ads known, so the
    # same ad is caught in full in episodes where it lacks an opener or URL.
    known = ads_db.load_known_ads(db, exclude_paths=[e[0] for e in todo])
    for path, _, meta, sentences, _ in todo:
        for block in detect_ads(sentences, meta["podcast_title"], path, repetition, known):
            # Only ads anchored by a URL or code teach pass 2; brandless spots
            # would otherwise spread to intros and credits that repeat every episode.
            if block.kind == "sponsor" and (block.urls or block.code):
                known.add(block.business, block.text)

    matcher = ads_db.CreativeMatcher(db)
    totals = {}
    for path, mtime, meta, sentences, _ in todo:
        blocks = detect_ads(sentences, meta["podcast_title"], path, repetition, known)
        duration = sentences[-1].end if sentences else 0.0
        ads_db.save_episode(db, matcher, path, mtime, meta, duration, blocks)
        show = meta["podcast_title"] or "(unknown show)"
        t = totals.setdefault(show, [0, 0, 0.0, 0.0])
        t[0] += 1
        t[1] += len(blocks)
        t[2] += sum(b.end_time - b.begin for b in blocks)
        t[3] += duration
    ads_db.prune_unused_ads(db)
    db.commit()

    if totals:
        print(f"\n{'Episodes':>8} {'Ads':>5} {'Ad time':>8} {'Share':>6}  Show")
        for show, (n, ads, ad_s, dur) in sorted(totals.items(), key=lambda kv: -kv[1][1]):
            share = ad_s / dur if dur else 0
            print(f"{n:>8} {ads:>5} {fmt_time(ad_s):>8} {share:>6.1%}  {show}")
    coupons = db.execute("SELECT COUNT(*) FROM coupons").fetchone()[0]
    ads = db.execute("SELECT COUNT(*) FROM ads").fetchone()[0]
    print(f"\n{args.ads_db}: {ads} ad creatives, {coupons} coupons. "
          f"Search with: python3 extractAds.py coupons --business <name>")
    db.close()


def cmd_coupons(args):
    db = ads_db.connect(args.ads_db)
    rows = ads_db.query_coupons(db, args.business, args.show)
    db.close()
    headers = ["business", "code", "url", "offer", "shows", "first_seen", "last_seen", "times_seen"]
    if args.csv:
        writer = csv.writer(sys.stdout)
        writer.writerow(headers)
        writer.writerows(rows)
        return
    if not rows:
        print("No coupons found.")
        return
    for business, code, url, offer, shows, first_seen, last_seen, times in rows:
        print(f"{business or '?'}  |  code: {code or '-'}  |  {url or '-'}  |  seen {times}x, {first_seen} to {last_seen}")
        if offer:
            print(f"    offer: {offer}")
        print(f"    shows: {shows}")
    print(f"\n{len(rows)} coupons")


def cmd_ads(args):
    library = sqlite3.connect(f"file:{args.db_path}?mode=ro", uri=True)
    cid, title = resolve_show(library, args.show)
    library.close()
    db = ads_db.connect(args.ads_db)
    rows = db.execute("""
        SELECT e.pub_date, e.episode_title, o.begin, o.end, a.kind, a.business, o.url, o.code, a.id
        FROM occurrences o JOIN ads a ON a.id = o.ad_id JOIN unique_episodes e ON e.id = o.episode_row
        WHERE e.show_collection_id = ? ORDER BY e.pub_date DESC, o.begin""", (cid,)).fetchall()
    db.close()
    if not rows:
        print(f"No ads stored for {title}. Run: python3 extractAds.py scan --show {cid}")
        return
    current = None
    for pub, ep_title, begin, end, kind, business, url, code, ad_id in rows:
        if (pub, ep_title) != current:
            current = (pub, ep_title)
            print(f"\n{pub}  {ep_title}")
        extras = "  ".join(x for x in (url, f"code {code}" if code else None) if x)
        print(f"  {fmt_time(begin):>8}-{fmt_time(end):<8} #{ad_id:<5} {kind:<8} {business or '?':<24} {extras}")


def cmd_ad(args):
    db = ads_db.connect(args.ads_db)
    ad = db.execute("SELECT id, business, kind, domain, canonical_text FROM ads WHERE id = ?",
                    (args.ad_id,)).fetchone()
    if ad is None:
        sys.exit(f"No ad #{args.ad_id}")
    print(f"#{ad[0]} {ad[1]} ({ad[2]}, {ad[3] or 'no domain'})\n\n{ad[4]}\n")
    for pub, show, ep_title, begin, end, code, urls in db.execute("""
            SELECT e.pub_date, e.show_title, e.episode_title, o.begin, o.end, o.code, o.urls
            FROM occurrences o JOIN unique_episodes e ON e.id = o.episode_row
            WHERE o.ad_id = ? ORDER BY e.pub_date DESC""", (args.ad_id,)):
        code_str = f"  code {code}" if code else ""
        print(f"  {pub}  {show} - {ep_title}  [{fmt_time(begin)}-{fmt_time(end)}]{code_str}  {', '.join(json.loads(urls or '[]'))}")
    db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ads-db", default=ads_db.DEFAULT_ADS_DB, help="Ads database (default: ./ads.sqlite)")
    parser.add_argument("--db-path", default=DEFAULT_DB_PATH, help="Path to MTLibrary.sqlite")
    parser.add_argument("--ttml-dir", default=DEFAULT_TTML_DIR, help="Podcasts TTML cache directory")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("scan", help="Detect ads and store them")
    p.add_argument("-s", "--show", help="Only this podcast (store collection ID or title substring)")
    p.add_argument("-i", "--input-dir", help="Scan TTML files downloaded by fetchTranscripts.py (needs --show)")
    p.add_argument("--rescan", action="store_true", help="Re-scan transcripts that were already scanned")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("coupons", help="Search stored coupons")
    p.add_argument("-b", "--business", help="Business name or URL substring")
    p.add_argument("-s", "--show", help="Podcast title substring")
    p.add_argument("--csv", action="store_true", help="Write CSV to stdout")
    p.set_defaults(func=cmd_coupons)

    p = sub.add_parser("ads", help="List ads found in a podcast's episodes")
    p.add_argument("show", help="Store collection ID or title substring")
    p.set_defaults(func=cmd_ads)

    p = sub.add_parser("ad", help="Show one ad creative and where it appeared")
    p.add_argument("ad_id", type=int)
    p.set_defaults(func=cmd_ad)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

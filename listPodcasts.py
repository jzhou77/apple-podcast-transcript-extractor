#!/usr/bin/env python3
"""List podcasts in the local Apple Podcasts library with the IDs
(store collection IDs) that fetchTranscripts.py accepts."""

import argparse
import os
import sqlite3

DEFAULT_DB_PATH = os.path.expanduser(
    "~/Library/Group Containers/243LU875E5.groups.com.apple.podcasts/Documents/MTLibrary.sqlite"
)


def list_podcasts(db, subscribed_only=False):
    query = """
        SELECT
            p.ZSTORECOLLECTIONID,
            p.ZTITLE,
            p.ZAUTHOR,
            COUNT(e.Z_PK) AS episodes,
            COUNT(COALESCE(e.ZTRANSCRIPTIDENTIFIER, NULL)) AS with_transcripts
        FROM ZMTPODCAST p
        LEFT JOIN ZMTEPISODE e ON e.ZPODCAST = p.Z_PK
        WHERE p.ZSTORECOLLECTIONID IS NOT NULL
          AND p.ZSTORECOLLECTIONID != 0
          {where}
        GROUP BY p.Z_PK
        ORDER BY p.ZTITLE COLLATE NOCASE
    """.format(where="AND p.ZSUBSCRIBED = 1" if subscribed_only else "")
    return db.execute(query).fetchall()


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Output columns:
  ID          Podcast store collection ID accepted by fetchTranscripts.py
  Episodes    Total number of episodes in the podcast
  Transcripts Number of episodes with a transcript identifier
  Name        Podcast title
""",
    )
    parser.add_argument("--db-path", default=DEFAULT_DB_PATH)
    parser.add_argument(
        "--subscribed", action="store_true", help="Only show subscribed podcasts"
    )
    args = parser.parse_args()

    db = sqlite3.connect(f"file:{args.db_path}?mode=ro", uri=True)
    try:
        rows = list_podcasts(db, args.subscribed)
    finally:
        db.close()

    print(f"{'ID':<12} {'Episodes':>8} {'Transcripts':>11}  Name")
    for cid, title, author, episodes, transcripts in rows:
        print(f"{cid:<12} {episodes:>8} {transcripts:>11}  {title or ''}")
    print(f"\n{len(rows)} podcasts. Usage: python fetchTranscripts.py <ID>")


if __name__ == "__main__":
    main()

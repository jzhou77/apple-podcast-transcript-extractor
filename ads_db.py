"""SQLite store for detected ads: episodes scanned, ad creatives, and where
each ad occurred. The `coupons` view is the searchable coupon list."""

from datetime import datetime
import json
import sqlite3

from ad_detect import KnownAds, business_key, jaccard, shingles

DEFAULT_ADS_DB = "ads.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS episodes (
    id                  INTEGER PRIMARY KEY,
    ttml_path           TEXT NOT NULL UNIQUE,
    ttml_mtime          REAL,
    episode_id          INTEGER,     -- ZMTEPISODE.ZSTORETRACKID
    show_collection_id  INTEGER,     -- ZMTPODCAST.ZSTORECOLLECTIONID
    show_title          TEXT,
    episode_title       TEXT,
    pub_date            TEXT,        -- YYYY-MM-DD
    duration            REAL,        -- seconds, from the transcript
    ad_seconds          REAL,
    scanned_at          TEXT
);
CREATE TABLE IF NOT EXISTS ads (
    id              INTEGER PRIMARY KEY,
    business        TEXT,
    business_key    TEXT,
    domain          TEXT,
    kind            TEXT NOT NULL,   -- sponsor | promo | self
    canonical_text  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS occurrences (
    id          INTEGER PRIMARY KEY,
    ad_id       INTEGER NOT NULL REFERENCES ads(id),
    episode_row INTEGER NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
    begin       REAL NOT NULL,
    end         REAL NOT NULL,
    text        TEXT NOT NULL,
    url         TEXT,               -- best URL (one with a path when available)
    urls        TEXT,               -- JSON list of every URL in the ad
    code        TEXT,
    offer       TEXT
);
CREATE INDEX IF NOT EXISTS occurrences_episode ON occurrences(episode_row);
CREATE INDEX IF NOT EXISTS occurrences_ad ON occurrences(ad_id);
CREATE INDEX IF NOT EXISTS ads_business ON ads(business_key);
CREATE INDEX IF NOT EXISTS episodes_episode_id ON episodes(episode_id);

DROP VIEW IF EXISTS coupons;
DROP VIEW IF EXISTS unique_episodes;

-- An episode can be scanned from two files: the app's cache and a download by
-- fetchTranscripts.py. Both rows are kept, because ad times belong to one file,
-- but anything that counts or lists episodes should use only the newest row.
CREATE VIEW unique_episodes AS
SELECT * FROM episodes e
WHERE e.episode_id IS NULL
   OR e.id = (SELECT MAX(id) FROM episodes WHERE episode_id = e.episode_id);

CREATE VIEW coupons AS
SELECT
    a.business                                   AS business,
    o.url                                        AS url,
    o.code                                       AS code,
    (SELECT o2.offer FROM occurrences o2
       JOIN ads a2 ON a2.id = o2.ad_id
       JOIN unique_episodes e2 ON e2.id = o2.episode_row
      WHERE a2.business_key = a.business_key
        AND COALESCE(o2.url, '') = COALESCE(o.url, '')
        AND COALESCE(o2.code, '') = COALESCE(o.code, '')
        AND o2.offer IS NOT NULL
      ORDER BY e2.pub_date DESC LIMIT 1)         AS offer,
    GROUP_CONCAT(DISTINCT e.show_title)          AS shows,
    MIN(e.pub_date)                              AS first_seen,
    MAX(e.pub_date)                              AS last_seen,
    COUNT(*)                                     AS times_seen
FROM occurrences o
JOIN ads a ON a.id = o.ad_id
JOIN unique_episodes e ON e.id = o.episode_row
WHERE a.kind = 'sponsor' AND (o.url IS NOT NULL OR o.code IS NOT NULL)
GROUP BY a.business_key, COALESCE(o.url, ''), COALESCE(o.code, '');
"""


def connect(path=DEFAULT_ADS_DB):
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA)
    return db


def episode_row(db, ttml_path):
    """(id, ttml_mtime) of a scanned episode, or None."""
    return db.execute("SELECT id, ttml_mtime FROM episodes WHERE ttml_path = ?",
                      (ttml_path,)).fetchone()


def load_known_ads(db, exclude_paths=()):
    """KnownAds built from stored sponsor ads that have a URL (brandless spots
    are left out so they can't spread to repeated intros and credits).

    Ads seen only in exclude_paths (episodes about to be re-scanned) are left
    out too, so a re-scan doesn't learn from its own earlier mistakes.
    """
    known = KnownAds()
    exclude = set(exclude_paths)
    for ad_id, business, text in db.execute(
            "SELECT id, business, canonical_text FROM ads WHERE kind = 'sponsor' AND domain IS NOT NULL"):
        if exclude:
            paths = {p for (p,) in db.execute(
                """SELECT e.ttml_path FROM occurrences o JOIN episodes e ON e.id = o.episode_row
                   WHERE o.ad_id = ?""", (ad_id,))}
            if paths <= exclude:
                continue
        known.add(business, text)
    return known


class CreativeMatcher:
    """Assigns detected blocks to stored ad creatives (same business, similar text)."""

    def __init__(self, db, threshold=0.5):
        self.db = db
        self.threshold = threshold
        self._by_key = {}
        for ad_id, key, domain, kind, text in db.execute(
                "SELECT id, business_key, domain, kind, canonical_text FROM ads"):
            self._by_key.setdefault(self._group(key, domain, kind), []).append((ad_id, shingles(text)))

    @staticmethod
    def _group(key, domain, kind):
        return (kind, key or domain or "")

    def ad_id_for(self, block):
        key = business_key(block.business)
        group = self._group(key, block.domain, block.kind)
        block_sh = shingles(block.text)
        best_id, best = None, 0.0
        for ad_id, sh in self._by_key.get(group, []):
            score = jaccard(block_sh, sh)
            if score > best:
                best_id, best = ad_id, score
        if best_id is not None and best >= self.threshold:
            return best_id
        cur = self.db.execute(
            "INSERT INTO ads (business, business_key, domain, kind, canonical_text) VALUES (?, ?, ?, ?, ?)",
            (block.business, key, block.domain, block.kind, block.text))
        self._by_key.setdefault(group, []).append((cur.lastrowid, block_sh))
        return cur.lastrowid


def save_episode(db, matcher, ttml_path, ttml_mtime, meta, duration, blocks):
    """Replace one episode's stored ads with `blocks`. Returns the episode row id."""
    existing = episode_row(db, ttml_path)
    ad_seconds = sum(b.end_time - b.begin for b in blocks)
    values = (
        ttml_mtime, meta.get("episode_id"), meta.get("store_collection_id"),
        meta.get("podcast_title"), meta.get("episode_title"), meta.get("pub_date_str"),
        duration, ad_seconds, datetime.now().isoformat(timespec="seconds"),
    )
    if existing:
        row_id = existing[0]
        db.execute("DELETE FROM occurrences WHERE episode_row = ?", (row_id,))
        db.execute("""UPDATE episodes SET ttml_mtime=?, episode_id=?, show_collection_id=?,
                      show_title=?, episode_title=?, pub_date=?, duration=?, ad_seconds=?,
                      scanned_at=? WHERE id=?""", values + (row_id,))
    else:
        row_id = db.execute("""INSERT INTO episodes (ttml_mtime, episode_id, show_collection_id,
                      show_title, episode_title, pub_date, duration, ad_seconds, scanned_at,
                      ttml_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            values + (ttml_path,)).lastrowid
    for block in blocks:
        db.execute("""INSERT INTO occurrences (ad_id, episode_row, begin, end, text, url, urls,
                      code, offer) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                   (matcher.ad_id_for(block), row_id, block.begin, block.end_time, block.text,
                    block.urls[0] if block.urls else None, json.dumps(block.urls),
                    block.code, block.offer))
    return row_id


def prune_unused_ads(db):
    db.execute("DELETE FROM ads WHERE id NOT IN (SELECT DISTINCT ad_id FROM occurrences)")


def ad_ranges_for_episode(db, ttml_path):
    """[(begin, end, business, kind)] stored for a scanned TTML file, or None if not scanned."""
    row = episode_row(db, ttml_path)
    if row is None:
        return None
    return db.execute("""SELECT o.begin, o.end, a.business, a.kind FROM occurrences o
                         JOIN ads a ON a.id = o.ad_id WHERE o.episode_row = ?
                         ORDER BY o.begin""", (row[0],)).fetchall()


def query_coupons(db, business=None, show=None):
    sql = "SELECT business, code, url, offer, shows, first_seen, last_seen, times_seen FROM coupons"
    where, params = [], []
    if business:
        where.append("(business LIKE ? OR url LIKE ?)")
        params += [f"%{business}%", f"%{business}%"]
    if show:
        where.append("shows LIKE ?")
        params.append(f"%{show}%")
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY last_seen DESC, business COLLATE NOCASE"
    return db.execute(sql, params).fetchall()

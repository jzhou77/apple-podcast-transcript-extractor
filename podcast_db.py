from datetime import datetime
import os
import re
import sqlite3

PODCASTS_GROUP_DIR = os.path.expanduser(
    "~/Library/Group Containers/243LU875E5.groups.com.apple.podcasts"
)
DEFAULT_DB_PATH = os.path.join(PODCASTS_GROUP_DIR, "Documents/MTLibrary.sqlite")
DEFAULT_TTML_DIR = os.path.join(PODCASTS_GROUP_DIR, "Library/Cache/Assets/TTML")

# Core Data timestamps (e.g. ZPUBDATE) are seconds since 2001-01-01 UTC.
CORE_DATA_EPOCH_OFFSET = 978307200

# Episode columns that can hold a transcript identifier. An identifier is the
# TTML file's path relative to DEFAULT_TTML_DIR, e.g.
#   PodcastContent221/v4/8f/76/87/<asset-uuid>/transcript_<id>.ttml
# The app stores the file on disk as "<identifier>-<id>.ttml".
TRANSCRIPT_ID_COLUMNS = (
    "ZTRANSCRIPTIDENTIFIER",
    "ZFREETRANSCRIPTIDENTIFIER",
    "ZENTITLEDTRANSCRIPTIDENTIFIER",
)

_TRANSCRIPT_NUM_RE = re.compile(r"transcript_(\d+)\.ttml")


def core_data_to_datetime(ts):
    return datetime.fromtimestamp(ts + CORE_DATA_EPOCH_OFFSET) if ts else None


def query_episode_metadata(db, transcript_identifier):
    """
    Query episode metadata from the Apple Podcasts database.

    Args:
        db: SQLite database connection
        transcript_identifier: The transcript identifier to look up

    Returns:
        Dictionary with episode metadata or None if not found
    """
    query = """
        SELECT
            e.ZTITLE as episode_title,
            e.ZPUBDATE,
            e.ZDURATION,
            p.ZTITLE as podcast_title,
            p.ZAUTHOR,
            p.ZCATEGORY
        FROM ZMTEPISODE e
        JOIN ZMTPODCAST p ON e.ZPODCASTUUID = p.ZUUID
        WHERE e.ZTRANSCRIPTIDENTIFIER = ?
    """

    try:
        cursor = db.cursor()
        cursor.execute(query, (transcript_identifier,))
        row = cursor.fetchone()

        if row:
            return {
                "episode_title": row[0],
                "pub_date": row[1],
                "duration": row[2],
                "podcast_title": row[3],
                "author": row[4],
                "category": row[5],
            }
        return None
    except sqlite3.Error as e:
        print(f"Database query error for {transcript_identifier}: {e}")
        return None


def query_show_info(db, store_collection_id):
    """
    Query podcast show information from the Apple Podcasts database.

    Args:
        db: SQLite database connection
        store_collection_id: The podcast's store collection ID

    Returns:
        Dictionary with podcast show data or None if not found
    """
    query = """
        SELECT
            p.ZTITLE as podcast_title,
            p.ZAUTHOR as author,
            p.ZCATEGORY as category,
            p.ZUUID as podcast_uuid,
            p.ZSTORECOLLECTIONID as store_collection_id,
            p.Z_PK as primary_key,
            p.ZITEMDESCRIPTION as description
        FROM ZMTPODCAST p
        WHERE p.ZSTORECOLLECTIONID = ?
    """

    try:
        cursor = db.cursor()
        cursor.execute(query, (store_collection_id,))
        row = cursor.fetchone()

        if row:
            return {
                "podcast_title": row[0],
                "author": row[1],
                "category": row[2],
                "podcast_uuid": row[3],
                "store_collection_id": row[4],
                "primary_key": row[5],
                "description": row[6],
            }
        return None
    except sqlite3.Error as e:
        print(f"Database query error for store_collection_id {store_collection_id}: {e}")
        return None


def query_all_episodes_for_show(db, store_collection_id):
    """
    Query all episodes for a podcast show from the Apple Podcasts database.

    Args:
        db: SQLite database connection
        store_collection_id: The podcast's store collection ID

    Returns:
        List of dictionaries with episode data, ordered by publication date (newest first)
    """
    query = """
        SELECT
            e.ZSTORETRACKID as episode_id,
            e.ZTITLE as episode_title,
            e.ZPUBDATE as pub_date,
            e.ZDURATION as duration,
            e.ZTRANSCRIPTIDENTIFIER as transcript_id,
            e.ZUUID as episode_uuid
        FROM ZMTEPISODE e
        JOIN ZMTPODCAST p ON e.ZPODCAST = p.Z_PK
        WHERE p.ZSTORECOLLECTIONID = ?
        ORDER BY e.ZPUBDATE DESC
    """

    try:
        cursor = db.cursor()
        cursor.execute(query, (store_collection_id,))
        rows = cursor.fetchall()

        episodes = []
        for row in rows:
            episodes.append(
                {
                    "episode_id": row[0],
                    "episode_title": row[1],
                    "pub_date": row[2],
                    "duration": row[3],
                    "transcript_id": row[4],
                    "episode_uuid": row[5],
                }
            )

        return episodes
    except sqlite3.Error as e:
        print(
            f"Database query error for store_collection_id {store_collection_id}: {e}"
        )
        return []


def find_shows(db, query):
    """
    Find podcasts by store collection ID (all digits) or by a case-insensitive
    substring of the title.

    Returns:
        List of (store_collection_id, title) tuples
    """
    if str(query).isdigit():
        sql = "SELECT ZSTORECOLLECTIONID, ZTITLE FROM ZMTPODCAST WHERE ZSTORECOLLECTIONID = ?"
        params = (int(query),)
    else:
        sql = """SELECT ZSTORECOLLECTIONID, ZTITLE FROM ZMTPODCAST
                 WHERE ZTITLE LIKE ? AND ZSTORECOLLECTIONID IS NOT NULL
                 ORDER BY ZTITLE COLLATE NOCASE"""
        params = (f"%{query}%",)
    return db.execute(sql, params).fetchall()


def index_cached_ttml_files(ttml_dir=DEFAULT_TTML_DIR):
    """
    Index the TTML files the Podcasts app has cached on disk.

    Returns:
        (by_identifier, by_number): by_identifier maps a transcript identifier
        (path relative to ttml_dir, without the "-<id>.ttml" suffix) to a file
        path; by_number maps the numeric id in "transcript_<id>.ttml" to the
        newest cached file with that id.
    """
    by_identifier = {}
    by_number = {}
    for dirpath, _, filenames in os.walk(ttml_dir):
        for name in filenames:
            if not name.endswith(".ttml"):
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, ttml_dir)
            identifier = re.sub(r"(.+\.ttml)-\d+\.ttml$", r"\1", rel)
            by_identifier[identifier] = path

            match = _TRANSCRIPT_NUM_RE.search(identifier)
            if match:
                num = int(match.group(1))
                prev = by_number.get(num)
                if prev is None or os.path.getmtime(path) > os.path.getmtime(prev):
                    by_number[num] = path
    return by_identifier, by_number


def find_cached_transcripts_for_show(db, store_collection_id, ttml_dir=DEFAULT_TTML_DIR):
    """
    List every episode of a show along with its locally cached TTML file, if any.

    The database only holds transcript metadata (identifier + short snippet);
    the full transcript lives in a TTML file under ttml_dir. The identifier
    stored in the database changes when Apple re-issues a transcript, so a
    cached file may sit under an older path. Matching therefore tries the
    exact identifiers first, then falls back to the numeric transcript id.

    Returns:
        List of episode dicts (newest first) from query_all_episodes_for_show,
        each extended with:
          "ttml_path":  path to the cached TTML file, or None
          "match":      "identifier", "number", or None
          "has_transcript": True if the database says a transcript exists
    """
    by_identifier, by_number = index_cached_ttml_files(ttml_dir)

    query = f"""
        SELECT
            e.ZSTORETRACKID, e.ZTITLE, e.ZPUBDATE, e.ZDURATION, e.ZUUID,
            {", ".join("e." + c for c in TRANSCRIPT_ID_COLUMNS)}
        FROM ZMTEPISODE e
        JOIN ZMTPODCAST p ON e.ZPODCAST = p.Z_PK
        WHERE p.ZSTORECOLLECTIONID = ?
        ORDER BY e.ZPUBDATE DESC
    """
    episodes = []
    for row in db.execute(query, (store_collection_id,)):
        track_id, title, pub_date, duration, uuid = row[:5]
        identifiers = [i for i in row[5:] if i]

        ttml_path, match = None, None
        for ident in identifiers:
            if ident in by_identifier:
                ttml_path, match = by_identifier[ident], "identifier"
                break
        if ttml_path is None:
            numbers = [int(m.group(1)) for i in identifiers
                       if (m := _TRANSCRIPT_NUM_RE.search(i))]
            if track_id:
                numbers.append(track_id)
            for num in numbers:
                if num in by_number:
                    ttml_path, match = by_number[num], "number"
                    break

        episodes.append({
            "episode_id": track_id,
            "episode_title": title,
            "pub_date": pub_date,
            "duration": duration,
            "episode_uuid": uuid,
            "transcript_id": row[5],
            "has_transcript": bool(identifiers),
            "ttml_path": ttml_path,
            "match": match,
        })
    return episodes


def episode_for_cached_ttml(db, identifier):
    """
    Look up the episode and show a cached TTML file belongs to.

    Args:
        db: SQLite connection to MTLibrary.sqlite
        identifier: path of the file relative to the TTML cache directory,
            without the "-<id>.ttml" suffix (see index_cached_ttml_files)

    Returns:
        Dict with episode_id, episode_title, pub_date, duration,
        store_collection_id and podcast_title, or None if no episode matches.
    """
    select = """
        SELECT e.ZSTORETRACKID, e.ZTITLE, e.ZPUBDATE, e.ZDURATION,
               p.ZSTORECOLLECTIONID, p.ZTITLE
        FROM ZMTEPISODE e JOIN ZMTPODCAST p ON e.ZPODCAST = p.Z_PK
    """
    where = " OR ".join(f"e.{c} = ?" for c in TRANSCRIPT_ID_COLUMNS)
    row = db.execute(f"{select} WHERE {where}", (identifier,) * len(TRANSCRIPT_ID_COLUMNS)).fetchone()
    if row is None:
        match = _TRANSCRIPT_NUM_RE.search(identifier)
        if match:
            num = match.group(1)
            like = " OR ".join(f"e.{c} LIKE ?" for c in TRANSCRIPT_ID_COLUMNS)
            row = db.execute(
                f"{select} WHERE e.ZSTORETRACKID = ? OR {like}",
                (int(num),) + (f"%transcript_{num}.ttml",) * len(TRANSCRIPT_ID_COLUMNS),
            ).fetchone()
    if row is None:
        return None
    return {
        "episode_id": row[0],
        "episode_title": row[1],
        "pub_date": row[2],
        "duration": row[3],
        "store_collection_id": row[4],
        "podcast_title": row[5],
    }


def downloaded_ttml_name(pub_date, episode_title):
    """The file name fetchTranscripts.py gives an episode's TTML download."""
    date_str = core_data_to_datetime(pub_date).strftime("%Y-%m-%d") if pub_date else ""
    ext = ".ttml"
    name = f"{date_str} {episode_title}"
    name = re.sub(r'[<>:"/\\|?*]', "-", name)
    # A space before the extension is kept, so names match earlier downloads.
    name = re.sub(r"\s+", " ", name).lstrip()
    # Shorten the title, never the extension.
    return name[:200 - len(ext)] + ext


def match_downloaded_ttml_files(db, store_collection_id, directory):
    """
    Match TTML files downloaded by fetchTranscripts.py ("<date> <title>.ttml")
    to the show's episodes.

    Returns:
        List of (path, episode dict) for files that match an episode, where the
        episode dict comes from query_all_episodes_for_show. Files that match no
        episode are returned with episode None.
    """
    by_name = {
        downloaded_ttml_name(ep["pub_date"], ep["episode_title"] or ""): ep
        for ep in query_all_episodes_for_show(db, store_collection_id)
    }
    matches = []
    for name in sorted(os.listdir(directory)):
        if name.endswith(".ttml"):
            matches.append((os.path.join(directory, name), by_name.get(name)))
    return matches


if __name__ == "__main__":
    # Example usage
    home_dir = os.path.expanduser("~")
    db_path = os.path.join(
        home_dir,
        "Library/Group Containers/243LU875E5.groups.com.apple.podcasts/Documents/MTLibrary.sqlite",
    )

    db = sqlite3.connect(db_path)

    # Query show information
    show_id = 1483081827
    show = query_show_info(db, show_id)
    if show:
        print(f"Podcast: {show['podcast_title']}")
        print(f"Author: {show['author']}")
        print(f"Category: {show['category']}\n")

    # Query all episodes for the show
    episodes = query_all_episodes_for_show(db, show_id)
    print(f"Found {len(episodes)} episodes:\n")
    for ep in episodes:
        dt = datetime.fromtimestamp(ep["pub_date"] + 978307200)
        print(f'{dt.strftime("%Y-%m-%d")} - {ep["episode_title"]}')

    db.close()

# Apple Podcasts Transcript Extractor

Scripts that download and then extract transcripts from the Podcasts app on macOS.

[![Scripts in action](https://img.youtube.com/vi/t1svUq23-4o/0.jpg)](https://youtu.be/t1svUq23-4o)

Commands used in the above demo:
```bash
python3 fetchTranscripts.py 1828967504 -o "ttmls/The BugBash Podcast"

python3 extractTranscript.py -i "ttmls/The BugBash Podcast" -o "transcripts/The BugBash Podcast"
```

Note 1828967504 is the show's `collection_id` defined in the `ZMTPODCAST` table. See [schema](schema.sql).

## Installation

1. Clone the repository
2. (Optional) Ensure you have Python 3 installed.

## Usage

Note: You need to download the desired podcast episode(s) before you can extract the transcript. Usually this means open the Podcast app, click on the episode you want to download, and click on More button and select `View Transcript` from the popup menu.

### Batch Mode

To process all TTML files in your Apple Podcasts cache:

```bash
python3 extractTranscript.py [--timestamps]
```

This will:
1. Find all TTML files in `~/Library/Group Containers/243LU875E5.groups.com.apple.podcasts/Library/Cache/Assets/TTML`
2. Create a `./transcripts` directory
3. Save each transcript as `./transcripts/<podcase_name> <episode_title>.txt`

Note the podcast name and episode title are extracted from the SQLite database at `Library/Group Containers/243LU875E5.groups.com.apple.podcasts/Documents/MTLibrary.sqlite`.

Sample output is:
```
$ ls ./transcripts
Secret Leaders - Hermann Hauser- The Man Who Saved Apple from Bankruptcy.txt
Secret Leaders - How to Earn Millions by charging $0.txt
Secret Leaders - I built a $2bn Company By Paying Everybody The Same As Me - Nicola Kilner.txt
Secret Leaders - Spencer Matthews- How pushing my body to the limit changed my life.txt
The BugBash Podcast - Ergonomics, reliability, durability.txt
The BugBash Podcast - Every map is wrong, but we made one anyway.txt
The BugBash Podcast - FoundationDB- From Idea to Apple Acquisition.txt
The Intelligence from The Economist - Against the clock- Gaza peace talks.txt
The Intelligence from The Economist - All the president’s money men- the Trumponomics team.txt
The Intelligence from The Economist - Billions of voices heard- a year of elections.txt
```

### Timestamps Option
Add `--timestamps` to include timestamps for each paragraph in the format `[HH:MM:SS]`.

For example:
```
[00:01:23] This is what the speaker said
[00:01:25] And then they said this
```

### Single File Mode
```bash
node extractTranscript.js <input_file> <output_file> [--timestamps]
```

### One Podcast Mode

Extract every transcript the Podcasts app has cached for one show, by store collection ID (see `python3 listPodcasts.py`) or by part of its title:

```bash
python3 extractTranscript.py --show "Think Fast" --list        # cached episodes (-v: all episodes)
python3 extractTranscript.py --show 1494989268 --timestamps    # -> transcripts/<podcast title>/<date> <episode>.txt
```

At the end it reports how many episodes have a transcript on Apple's servers but not on disk, and prints the `fetchTranscripts.py` command that downloads them.

## How the Podcasts app stores transcripts

The SQLite database holds only transcript metadata. The full transcript is a TTML file in the cache.

- `ZMTPODCAST` (one row per show). Episodes link to it through `ZMTEPISODE.ZPODCAST = ZMTPODCAST.Z_PK`. `ZSTORECOLLECTIONID` is the show ID.
- `ZMTEPISODE` (one row per episode). `ZSTORETRACKID` is the episode ID. There are three transcript columns:
  - `ZTRANSCRIPTIDENTIFIER`: the transcript currently in use. It always equals `ZFREETRANSCRIPTIDENTIFIER`.
  - `ZFREETRANSCRIPTIDENTIFIER` / `ZENTITLEDTRANSCRIPTIDENTIFIER`: the free and subscriber (e.g. ad-free) versions. These can point to different files.
  - `Z*TRANSCRIPTPROVIDER`: `apple` (auto-generated) or `provider` (supplied by the publisher).
  - `Z*TRANSCRIPTSNIPPET`: a JSON preview of the opening lines (under about 1.2 KB), not the full text.
- An identifier is a path relative to `~/Library/Group Containers/243LU875E5.groups.com.apple.podcasts/Library/Cache/Assets/TTML`, e.g. `PodcastContent221/v4/8f/76/87/<asset-uuid>/transcript_<id>.ttml`. The app saves the file as `<identifier>-<id>.ttml`. The file only exists after you open "View Transcript" for that episode.
- When Apple re-issues a transcript, the identifier in the database moves to a new `<asset-uuid>` path, but the old cached file stays where it was. Matching on the exact path can therefore miss files. `--show` falls back to matching the numeric `transcript_<id>` against the episode's identifiers and `ZSTORETRACKID`. Usually `<id>` equals `ZSTORETRACKID`, but not always.
- TTML times can be plain seconds (`6.760`) or clock values (`1:01.840`).

## How episodes get into the database

These notes come from studying one Mac's library (macOS 15.8.1, Podcasts 1.1.0), not from Apple documentation.

- **Episodes come from Apple's catalog, not the RSS feed.** Each `ZMTPODCAST` row holds a sync token in `ZNEXTSYNCTOKEN` (e.g. `us-v7_907577702790`). Almost every episode has `ZIMPORTSOURCE = 2`. A show's episode count in the database matches Apple's catalog count (the `trackCount` from `https://itunes.apple.com/lookup?id=<collection id>`), not the number of items in the feed.
- **Subscriber-only episodes exist only in the catalog.** Episodes with `ZPRICETYPE` `PSUB` or `PLUS`, such as ad-free versions, never appear in the public feed. Free episodes are `STDQ`.
- **About 2,000 free episodes per show.** For long-running shows the database keeps only the newest ~2,000 free episodes; subscriber-only episodes don't count toward the limit. For example, TED Talks Daily has 2,856 feed items but only the newest 2,000 are in the database. As new episodes arrive, the app deletes the oldest ones, about one per day for a daily show.
- **The back catalog arrives in bursts.** When the app fills in a show's history, it inserts hundreds of episodes in a few seconds, in batches of up to ~300 that aren't in date order. One such burst refreshed every show in the library at once, including shows the user doesn't follow. Older episodes can also appear months later, e.g. subscriber-only episodes added well after they were published.
- **New episodes** arrive one at a time, usually within a day of release.
- **`ZBACKCATALOG = 1`** marks episodes that came in through a back-catalog fill rather than as new releases. For a followed show, the cutoff is roughly the date it was added (`ZMTPODCAST.ZADDEDDATE`). For a show that isn't followed, every episode is marked, even new ones.
- **`ZIMPORTDATE`** is when the row was inserted. It is sometimes `0`.
- **Change history:** Core Data's change-tracking tables (`ATRANSACTION`, `ACHANGE`, `ATRANSACTIONSTRING`) record each insert, update and delete, with the context that wrote it: `import context` for catalog imports. Deleted episodes keep the podcast UUID and store track ID in `ZTOMBSTONE0`/`ZTOMBSTONE1`. The tables only keep about two weeks of history.

What this means here:
- **Old episodes can disappear.** For shows with more than ~2,000 free episodes, the oldest are not in the database, so `listPodcasts.py` and `fetchTranscripts.py <show>` can't see them.
- **A cached transcript can lose its title.** If the episode later drops out of the database, the TTML file stays on disk but no longer matches an episode, and batch mode falls back to an ID-based filename.
- **Downloads include subscriber-only episodes.** `fetchTranscripts.py <show>` covers them because they come from the catalog.

## Set up for fetchTranscripts.py script

`fetchTranscripts.py` needs a `config.json` file next to the script. Only downloading needs it; extracting transcripts the Podcasts app has already cached works without it.

1. Copy [config.json.example](config.json.example) to `config.json`.
2. Capture the `x-request-timestamp` and `X-Apple-ActionSignature` request headers from the Podcasts app, following this [post](https://blog.alexbeals.com/posts/downloading-arbitrary-apple-podcast-episode-transcripts#alternative-script). Put them in `config.json` as `timestamp` and `signature`.
3. Leave `bearer_token` as the placeholder. Whenever the token is missing or about to expire, `fetchTranscripts.py` requests a new one (valid for about 30 days) with your timestamp and signature, and saves it to `config.json`.

The signature reportedly never expires, so you normally capture it once (see the demo above). The values in `config.json.example` are only examples: Apple's token service rejects them with `401 Unauthorized`.

If you need help to download raw TTML files or the converted transcripts for any show, I can help you with a small fee (contact me AT akin-00.dowered AT icloud.com).

## Tests

```bash
python3 -m pytest test_fetchTranscripts.py test_extractTranscript.py
```

The tests run offline against a fake library and mocked token requests. The one test that downloads a real transcript from Apple runs only when `config.json` exists, and is skipped otherwise.

## Where does the input file come from?

The input file comes from the `transcript_<long_episode_id>.ttml` file in the `~/Library/Group Containers/243LU875E5.groups.com.apple.podcasts/Library/Cache/Assets/TTML/PodcastContent<short_episode_id>` directory.

## How do I get the episode IDs?

I don't know how these IDs are generated by the Podcasts app.

## SQLite Schemas

Generating SQLite schemas for the Apple Podcasts cache:

```bash
sqlite3 /Users/<username>/Library/Group\ Containers/243LU875E5.groups.com.apple.podcasts/Documents/MTLibrary.sqlite .schema > schema.sql

sqlite> select ZTRANSCRIPTIDENTIFIER from ZMTEPISODE limit 5;
PodcastContent112/v4/aa/35/30/aa35304c-cf37-97f4-fe9f-08cc3aee2c86/transcript_1000415837465.ttml
PodcastContent122/v4/f4/1a/aa/f41aaa81-24f0-b259-9870-9b1e48e676f6/transcript_1000427522064.ttml

sqlite> SELECT e.ZTITLE as episode_title, e.ZPUBDATE, e.ZDURATION,
   ...>          p.ZTITLE as podcast_title, p.ZAUTHOR, p.ZCATEGORY
   ...>   FROM ZMTEPISODE e
   ...>   JOIN ZMTPODCAST p ON e.ZPODCASTUUID = p.ZUUID
   ...>   WHERE e.ZTRANSCRIPTIDENTIFIER = "PodcastContent112/v4/aa/35/30/aa35304c-cf37-97f4-fe9f-08cc3aee2c86/transcript_1000415837465.ttml";
Supernova in the East I|553291535|16097.0|Dan Carlin's Hardcore History|Dan Carlin|History
```

The schema.sql file contains the SQLite schemas for the Apple Podcasts cache.

Key Tables for Metadata:

`ZMTEPISODE` (episodes):
  - ZTITLE - Episode title
  - ZITEMDESCRIPTION - Episode description
  - ZPUBDATE - Publication date
  - ZDURATION - Episode duration
  - ZPODCASTUUID - Links to podcast
  - ZTRANSCRIPTIDENTIFIER - Likely matches your TTML file ID

`ZMTPODCAST` (podcasts/shows):
  - ZTITLE - Podcast title
  - ZAUTHOR - Podcast author
  - ZCATEGORY - Podcast category
  - ZUUID - Podcast UUID (matches ZPODCASTUUID in episodes)

`ZMTCHANNEL` (channels):
  - ZNAME - Channel name
  - Linked via ZCHANNEL field in ZMTPODCAST

For file "~/Library/Group Containers/243LU875E5.groups.com.apple.podcasts/Library/Cache/Assets/TTML/PodcastContent221/v4/02/af/94/02af94ae-1dd8-3aea-44c4-24c467bdddfd/transcript_1000740205141.ttml-1000740205141.ttml". `PodcastContent221/v4/02/af/94/02af94ae-1dd8-3aea-44c4-24c467bdddfd/transcript_1000740205141.ttml-1000740205141.ttml` is the `ZMTEPISODE.ZTRANSCRIPTIDENTIFIER`. We can extract metadata as:

```sql
sqlite> select ZTRANSCRIPTIDENTIFIER from ZMTEPISODE where ZTRANSCRIPTIDENTIFIER like "%02af94ae-1dd8-3aea-44c4-24c467bdddfd/transcript_1000740205141.ttml%";
PodcastContent221/v4/02/af/94/02af94ae-1dd8-3aea-44c4-24c467bdddfd/transcript_1000740205141.ttml

sqlite> SELECT e.ZTITLE as episode_title, e.ZPUBDATE, e.ZDURATION, p.ZTITLE as podcast_title, p.ZAUTHOR, p.ZCATEGORY FROM ZMTEPISODE e JOIN ZMTPODCAST p ON e.ZPODCASTUUID = p.ZUUID WHERE e.ZTRANSCRIPTIDENTIFIER = "PodcastContent221/v4/02/af/94/02af94ae-1dd8-3aea-44c4-24c467bdddfd/transcript_1000740205141.ttml";

Transitional injustice: Syria one year after Assad|786884509|1486.0|The Intelligence from The Economist|The Economist|Daily News
```

### Find a show's ID

want podcast show information instead:

```sql
sqlite> SELECT
      ZSTORECOLLECTIONID as collection_id,
      ZTITLE as podcast_title,
      ZUUID as podcast_uuid
  FROM ZMTPODCAST
  WHERE ZSTORECOLLECTIONID IS NOT NULL;

80867514|Entrepreneurial Thought Leaders (ETL)|3F7F4164-D8FF-41AC-BB36-BD6CB1A6E007
1184022695|The Jordan B. Peterson Podcast|6DEFC4FD-6A86-48DD-8E4B-9DFA048EF8B3
...
```

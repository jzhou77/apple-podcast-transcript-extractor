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

### Skipping converted files

`extractTranscript.py` skips any transcript whose `.txt` file already exists, so you can rerun it after downloading new episodes. Only the file name is checked. To convert everything again, for example after adding `--timestamps` or `--no-ads`, use `--no-skip-existing`:

```bash
python3 extractTranscript.py -i "ttmls/The BugBash Podcast" -o "transcripts/The BugBash Podcast" --timestamps --no-skip-existing
```

Single file mode always overwrites the output file.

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

### Refresh the library

`refreshPodcasts.py` makes the Podcasts app check your followed shows now, waits until the database is up to date, and lists the new episodes:

```bash
python3 refreshPodcasts.py
python3 refreshPodcasts.py && python3 fetchTranscripts.py 1494989268 -o "ttmls/Think Fast"
```

It brings Podcasts to the front for about a second, then returns to the app you were using. If every followed show was already checked in the last 15 minutes (`--max-age`), it does nothing and exits with 0. It exits with 1 if any followed show could not be refreshed, so `&&` is safe. Refreshing adds episodes to the database but does not download transcripts; `fetchTranscripts.py` does that.

## Ads and coupons

`extractAds.py` finds the ads in transcripts and stores them in `ads.sqlite`. You can then search sponsors' URLs, promo codes and offers, or extract transcripts without the ads (for example before summarizing them). Everything runs locally with rules; no API calls.

```bash
python3 extractAds.py scan                       # every cached transcript (or: --show "Pivot")
python3 extractAds.py scan -i "ttmls/The BugBash Podcast" --show 1828967504   # files from fetchTranscripts.py
python3 extractAds.py coupons --business framer  # search by business or URL; --show, --csv
python3 extractAds.py ads Pivot                  # every ad found in a show's episodes
python3 extractAds.py ad 42                      # one ad and every episode it ran in

python3 extractTranscript.py --show Pivot --no-ads              # ad-free transcripts
python3 extractTranscript.py --show Pivot --no-ads --mark-ads   # leave "[Ad: Framer]" where each ad was
```

Example:
```
$ python3 extractAds.py coupons --business unchained
Unchained  |  code: Preston10  |  unchained.com/preston  |  seen 1x, 2026-01-01 to 2026-01-01
    offer: Use code Preston10 at checkout to get 10% off your first year.
    shows: The Investor's Podcast (We Study Billionaires)  - The Investor’s Podcast Network
```

Scans are incremental: transcripts that haven't changed since the last scan are skipped (`--rescan` forces them). `--no-ads` uses the ads stored by `scan` when the episode has been scanned. Otherwise it detects ads in that one episode, with fewer signals, since nothing can be compared across episodes.

### How ads are found

The detector works on the TTML sentences, which carry start/end times, a speaker label, and links on words Apple recognized as URLs.

- **Cue phrases** start an ad:
  - Sponsor openers at the start of a sentence: "Support for the show comes from X", "This episode is brought to you by X", "…acknowledge our sponsor, X". The same words mid-sentence ("a troll farm sponsored by…") don't count.
  - A URL together with an offer or call to action: "Use code WSB", "30% off", "free trial", "terms apply", "learn more at…".
  - Promo codes need an explicit phrase: "use / with / enter code X", "promo code X", or "code X at checkout". A bare "code X" is just as often talk about software ("founding engineer at Code Academy").
- **Boundaries.** An ad extends back to where its pitch starts and forward until one of these:
  - a break line ("we'll be right back" before, "back to the show" after),
  - the next sponsor opener,
  - the next speaker turn once the URL has been read,
  - a "That's x.com" restatement (only short legal lines like "Terms apply." may follow),
  - text known from a different business's ad, once this ad's URL has been read (several ads read in one turn),
  - a sign-off ("Thanks for watching") when reaching back,
  - a 150-second cap.

  Inserted ads are usually their own short speaker turn.
- **Ad breaks.** Short turns by an announcer (a speaker who never holds a long turn) are counted as brand spots when they sit between other ads, e.g. "AWS AI is how." or Canva's "What will you Canva today?". When only one side of the run touches an ad, the turn must also repeat in other episodes or contain an ad cue.
- **Across episodes.** A scan runs twice. The second pass knows the ads the first pass found (only those with a URL or code), so the same ad is caught in full where it lacks an opener or URL. Text that repeats across episodes without any ad cue (intros, outros, recurring questions) is not treated as an ad.
- **Kinds:**
  - `sponsor`: a paid ad.
  - `promo`: a promo for another podcast ("…wherever you get your podcasts").
  - `self`: the show promoting its own site (the URL's domain matches the show's name, like fastersmarter.io for Think Fast Talk Smart).

  `--no-ads` removes all three. Only `sponsor` ads appear in `coupons`.
- **Grouping.** Ads for the same business whose text mostly overlaps are stored as one ad creative, even when the wording changes slightly ("30% off" vs "30 percent off").

### Database tables (`ads.sqlite`)

| Table / view | One row per |
|---|---|
| `episodes` | Scanned TTML file: show, episode, publish date, transcript length, seconds of ads. |
| `ads` | Ad creative: business, domain, kind, canonical text. |
| `occurrences` | Ad in an episode: start/end time, text, URL, promo code, offer. |
| `coupons` (view) | Business + URL + code, with the latest offer, the shows it ran on, first/last seen, and times seen. |

### Limits

- **Ads with no URL, code or sponsor phrase are missed** if the host reads them in their own words in the middle of a long turn.
- **Ad boundaries can be off by a sentence.**
- **Business names come from the opener or the URL's domain.** Brand spots without either get a best guess from their capitalized words, which can be wrong.
- **Spoken URLs and codes come from Apple's transcription.** It sometimes splits a name ("simply safe.com"), and codes spelled out letter by letter aren't recovered.
- **Offers rarely state an expiry date,** so `last_seen` is the best hint of whether a code still works.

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

### When the app refreshes

From the app's logs (`log show --predicate 'subsystem == "com.apple.podcasts" AND category == "FeedUpdate"'`) and testing:

- **When it comes to the foreground**, it checks the followed shows. Checking 29 shows took 2 to 9 seconds. This is what `refreshPodcasts.py` triggers. Two limits apply: it ignores the event within 300 seconds of the last one it acted on (`defaults read com.apple.podcasts kMTAllPodcastsLastUpdatedDate`), and it skips each show it checked recently (in testing, skipped after 10 minutes and checked after 15). The timestamp moves even when every show was skipped, so use `ZUPDATEDDATE` to tell whether a show was really checked.
- **In the background**, it schedules a system task (`com.apple.podcasts.feed-update`) for no sooner than about 3 hours after it leaves the foreground. macOS decides when it runs, and won't run it while Podcasts counts as a foreground app. An open window can keep it in the foreground even when you are using another app; hiding Podcasts (Cmd-H) puts it in the background.
- **Between those**, new episodes were also imported while the app sat open overnight, minutes to about 3 hours after release. The app has code for push-triggered updates, but the logs didn't confirm that this was the cause.
- `open -g`, and unhiding the app without activating it, do **not** trigger a refresh. The app has no AppleScript or Shortcuts actions.
- `ZMTPODCAST.ZUPDATEDDATE` is when a show was last checked, whether or not anything was new. `ZFEEDCHANGEDDATE` follows the newest episode.

Don't write to `MTLibrary.sqlite` yourself: it is a live Core Data store that syncs with iCloud.

## Set up for fetchTranscripts.py script

No setup is normally needed beyond Python's `requests` and Apple's command line tools (`xcode-select --install`).

Apple only serves transcripts to requests with a bearer token, and only issues tokens for signed requests. When it has no valid token, `fetchTranscripts.py` compiles and runs [signRequest.m](signRequest.m), which asks macOS's own private `AppleMediaServices` framework for a signature. It saves the token (valid for 30 days) to `config.json`, which git ignores, and renews it when it expires. Treat that file as a credential.

This relies on a private API, tested on macOS 15.8.3 only; an update may break it. If it fails, supply a captured signature instead:

1. Copy [config.json.example](config.json.example) to `config.json`.
2. Capture the `x-request-timestamp` and `X-Apple-ActionSignature` request headers from the Podcasts app, following this [post](https://blog.alexbeals.com/posts/downloading-arbitrary-apple-podcast-episode-transcripts#alternative-script). Put them in `config.json` as `timestamp` and `signature`.

A captured signature is tried first and reportedly never expires. The values in `config.json.example` are only examples: Apple's token service rejects them with `401 Unauthorized`.

If you need help to download raw TTML files or the converted transcripts for any show, I can help you with a small fee (contact me AT akin-00.dowered AT icloud.com).

## Tests

```bash
python3 -m pytest
```

The tests run offline against a fake library, small generated transcripts, and mocked token requests. The one test that downloads a real transcript from Apple runs only when `config.json` exists, and is skipped otherwise.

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

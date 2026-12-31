# Apple Podcasts Transcript Extractor

Scripts for macOS that get transcripts from Apple Podcasts, convert them to plain text, and find the ads and coupon codes in them.

[![Scripts in action](https://img.youtube.com/vi/t1svUq23-4o/0.jpg)](https://youtu.be/t1svUq23-4o)

**Contents:** [How it works](#how-it-works) · [Quick start](#quick-start) · [Installation](#installation) · [Usage](#usage) · [Ads and coupons](#ads-and-coupons) · [How ads are found](#how-ads-are-found) · [Troubleshooting](#troubleshooting) · [Tests](#tests) · [How Apple Podcasts stores its data](#how-apple-podcasts-stores-its-data)

## How it works

```mermaid
flowchart TD
    apple(["Apple's servers"])
    app["Podcasts app"]
    db[("MTLibrary.sqlite<br/>shows and episodes")]
    cache[/"App cache<br/>TTML files"/]
    ttmls[/"ttmls/&lt;show&gt;/<br/>TTML files"/]
    txt[/"transcripts/<br/>text files"/]
    ads[("ads.sqlite<br/>ads and coupons")]

    refresh{{refreshPodcasts.py}}
    list{{listPodcasts.py}}
    fetch{{fetchTranscripts.py}}
    extract{{extractTranscript.py}}
    scan{{extractAds.py}}

    refresh -- "tells it to check for new episodes" --> app
    apple -- "episode list" --> app
    app --> db
    apple -- "when you open View Transcript" --> cache
    db -- "show IDs" --> list
    db -- "episode IDs" --> fetch
    apple -- "transcripts" --> fetch
    fetch --> ttmls
    cache --> extract
    ttmls -- "-i" --> extract
    extract --> txt
    cache --> scan
    ttmls -- "-i and --show" --> scan
    scan --> ads
    ads -. "--no-ads" .-> extract

    classDef script fill:#dbeafe,stroke:#2563eb,color:#111827
    class refresh,list,fetch,extract,scan script
```

Blue boxes are the scripts in this repository.

### Where the TTML files come from

Every transcript is a TTML file (XML with timings and speaker labels) made or hosted by Apple. The scripts can read it from two places:

| | App cache | Download |
|---|---|---|
| **How it gets there** | The Podcasts app fetches it from Apple when you open **View Transcript** for an episode | `fetchTranscripts.py` fetches it from Apple |
| **Covers** | Only episodes you opened | Every episode of a show that has a transcript |
| **Location** | `~/Library/Group Containers/243LU875E5.groups.com.apple.podcasts/Library/Cache/Assets/TTML` | The folder you pass with `-o`, e.g. `ttmls/<show>/` |
| **File name** | `transcript_<id>.ttml-<id>.ttml` | `<date> <episode title>.ttml` |
| **Needs network** | No, once cached | Yes |
| **Used by `extractTranscript.py` and `extractAds.py`** | By default, and with `--show` alone | With `-i <folder>` |

The two copies of an episode aren't always identical. In one comparison, 27 of 108 episodes differed, so ad timings from one file may not fit the other.

### Scripts

| Script | Reads | Writes |
|---|---|---|
| `refreshPodcasts.py` | Podcasts database | Nothing itself; makes the app update its database |
| `listPodcasts.py` | Podcasts database | Show IDs, to the terminal |
| `fetchTranscripts.py` | Podcasts database, Apple's servers | TTML files; `config.json` (access token) |
| `extractTranscript.py` | TTML files, Podcasts database, `ads.sqlite` with `--no-ads` | Text files |
| `extractAds.py` | TTML files, Podcasts database | `ads.sqlite` |
| `extractTranscript.js` | TTML files, Podcasts database | Text files (older version, see [below](#node-version)) |

`podcast_db.py`, `ttml_sentences.py`, `ad_detect.py`, `ads_db.py` and `signRequest.m` are used by these scripts and aren't run directly.

## Quick start

Download and convert every transcript of one show:

```bash
python3 listPodcasts.py --subscribed                                    # find the show's ID
python3 fetchTranscripts.py 1828967504 -o "ttmls/The BugBash Podcast"
python3 extractTranscript.py -i "ttmls/The BugBash Podcast" -o "transcripts/The BugBash Podcast"
```

Later, pick up new episodes with the same commands. Files you already have are skipped.

```bash
python3 refreshPodcasts.py && python3 fetchTranscripts.py 1828967504 -o "ttmls/The BugBash Podcast"
python3 extractTranscript.py -i "ttmls/The BugBash Podcast" -o "transcripts/The BugBash Podcast"
```

## Installation

You need a Mac with the Podcasts app, and Python 3.9 or later. Then clone the repository. Converting cached transcripts and finding ads need nothing else.

`fetchTranscripts.py` also needs:

- Python's `requests`: `python3 -m pip install requests`
- Apple's command line tools: `xcode-select --install`

It gets its own access token, so there is normally nothing to configure. If that fails, see [Troubleshooting](#troubleshooting).

## Usage

Run any script with `--help` for all its options.

### Refresh the library

The other scripts only know about episodes that are in the Podcasts database. `refreshPodcasts.py` makes the app check your followed shows now, waits until the database is up to date, and lists the new episodes:

```bash
python3 refreshPodcasts.py
```

It brings Podcasts to the front for about a second, then returns to the app you were using. If every followed show was already checked in the last 15 minutes (`--max-age`), it does nothing and exits with 0. It exits with 1 if any followed show could not be refreshed, so `&&` is safe. It does not download transcripts.

### Find a show's ID

```bash
python3 listPodcasts.py --subscribed    # leave out --subscribed for every show in the library
```

### Download transcripts

```bash
python3 fetchTranscripts.py 1828967504 -o "ttmls/The BugBash Podcast"   # a whole show
python3 fetchTranscripts.py --episode-id 1000719005741 -o ttmls         # one episode, saved as transcript_<id>.ttml
```

- Without `-o`, files go to `./transcripts`. Use a separate folder such as `ttmls/<show>` to keep them apart from the converted text.
- Existing files are skipped, so you can rerun it after an interruption. A file that was only partly written when it was interrupted is also skipped; delete it first.
- `404 Not Found` for an episode means Apple has no transcript for it.
- Episodes with the same date and title get the same file name, so only the first is saved. Use `--episode-id` for the other one.
- Requests go to Apple's US catalog.

### Convert to text

```bash
# Downloaded files: one folder at a time, subfolders are not searched
python3 extractTranscript.py -i "ttmls/The BugBash Podcast" -o "transcripts/The BugBash Podcast"

# Files in the app cache
python3 extractTranscript.py                                 # every show
python3 extractTranscript.py --show "Think Fast"             # one show, by ID or part of its title
python3 extractTranscript.py --show "Think Fast" --list      # only list cached episodes (-v: also those not cached)

# A single file
python3 extractTranscript.py input.ttml output.txt
```

| Mode | Output file |
|---|---|
| `-i <folder>` | `<output dir>/<TTML file name>.txt` |
| No arguments | `transcripts/<show> - <episode>.txt`, or an ID such as `221-3.txt` if the episode isn't found in the database |
| `--show` | `transcripts/<show>/<date> <episode>.txt` |

`--show` only looks in the app cache, not in `ttmls/`. At the end it reports how many episodes have a transcript at Apple but not in the cache, with the command that downloads them.

**Existing files** are skipped by default. Only the file name is checked, so after adding an option such as `--timestamps` or `--no-ads`, use `--no-skip-existing` to convert everything again. Single file mode always overwrites.

**Timestamps** are off by default. `--timestamps` puts one at the start of each paragraph:

```
[00:01:23] This is what the speaker said

[00:01:25] And then they said this
```

**Ads** can be left out with `--no-ads`; see [Ads and coupons](#ads-and-coupons).

#### Node version

`extractTranscript.js` is the original script. It needs `npm install`, has no option to skip existing files, and doesn't have the other options above. Its `--timestamps` option works only when converting the whole cache, not a single file. Use the Python script instead.

## Ads and coupons

`extractAds.py` finds the ads in transcripts and stores them in `ads.sqlite`. You can then search sponsors' URLs, promo codes and offers, or convert transcripts without the ads (for example before summarizing them). Everything runs locally with rules; no API calls.

```bash
# 1. Find ads
python3 extractAds.py scan                       # every transcript in the app cache (or: --show "Pivot")
python3 extractAds.py scan -i "ttmls/The BugBash Podcast" --show 1828967504   # downloaded files, one show at a time

# 2. Search them
python3 extractAds.py coupons --business framer  # by business or URL; also --show, --csv
python3 extractAds.py ads Pivot                  # every ad found in a show's episodes
python3 extractAds.py ad 42                      # one ad and every episode it ran in

# 3. Convert without ads
python3 extractTranscript.py -i ttmls/Pivot -o transcripts/Pivot-no-ads --no-ads              # downloaded files
python3 extractTranscript.py --show Pivot -o transcripts/no-ads --no-ads --mark-ads           # app cache; leaves "[Ad: Framer]" where each ad was
```

Example:
```
$ python3 extractAds.py coupons --business unchained
Unchained  |  code: Preston10  |  unchained.com/preston  |  seen 1x, 2026-01-01 to 2026-01-01
    offer: Use code Preston10 at checkout to get 10% off your first year.
    shows: The Investor's Podcast (We Study Billionaires)  - The Investor’s Podcast Network
```

- **`scan` reads TTML files**, not the converted `.txt` files.
- **Scans are incremental.** Transcripts that haven't changed since the last scan are skipped (`--rescan` forces them).
- **Run one scan at a time.** They write to the same database.
- **Scan before using `--no-ads`.** It uses the stored ads when that file has been scanned. Otherwise it detects ads in that one episode, with fewer signals, since nothing can be compared across episodes.
- **The same episode can be scanned from the cache and from a download.** Each file keeps its own ad times, but the episode counts once in `coupons`, `ads` and `ad`.

### Limits

- **Some intros, outros and credits are stored as sponsor ads**, mostly ones that repeat in every episode, such as "Welcome to The BugBash Podcast". `--no-ads` removes them too, so check a few results with `--no-ads --mark-ads` first.
- **Ads with no URL, code or sponsor phrase are missed** if the host reads them in their own words in the middle of a long turn.
- **Ad boundaries can be off by a sentence.**
- **Business names come from the opener or the URL's domain.** Brand spots without either get a best guess from their capitalized words, which can be wrong.
- **Spoken URLs and codes come from Apple's transcription.** It sometimes splits a name ("simply safe.com"), and codes spelled out letter by letter aren't recovered.
- **Offers rarely state an expiry date,** so `last_seen` is the best hint of whether a code still works.

## How ads are found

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
- **Across episodes.** A scan runs twice. The second pass knows the ads the first pass found (only those with a URL or code), so the same ad is caught in full where it lacks an opener or URL. Text that repeats across episodes without any ad cue (intros, outros, recurring questions) is not meant to count as an ad, but some still does; see [Limits](#limits).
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
| `unique_episodes` (view) | Episode, using the newest row when it was scanned from more than one file. |
| `coupons` (view) | Business + URL + code, with the latest offer, the shows it ran on, first/last seen, and times seen. |

## Troubleshooting

### fetchTranscripts.py can't get a token

Apple only serves transcripts to requests with a bearer token, and only issues tokens for signed requests. When it has no valid token, `fetchTranscripts.py` compiles and runs [signRequest.m](signRequest.m), which asks macOS's own private `AppleMediaServices` framework for a signature. It saves the token (valid for 30 days) to `config.json`, which git ignores, and renews it when it expires. Treat that file as a credential.

This relies on a private API, tested on macOS 15.8.3 only; an update may break it. If it fails, supply a captured signature instead:

1. Copy [config.json.example](config.json.example) to `config.json`.
2. Capture the `x-request-timestamp` and `X-Apple-ActionSignature` request headers from the Podcasts app, following this [post](https://blog.alexbeals.com/posts/downloading-arbitrary-apple-podcast-episode-transcripts#alternative-script). Put them in `config.json` as `timestamp` and `signature`.

A captured signature is tried first and reportedly never expires. The values in `config.json.example` are only examples: Apple's token service rejects them with `401 Unauthorized`.

### Episodes or transcripts are missing

- **New episodes:** run `refreshPodcasts.py`.
- **Old episodes:** the app keeps only about 2,000 free episodes per show, and the scripts can't see older ones.
- **`--show` finds only a few transcripts:** it reads the app cache. Download the rest with `fetchTranscripts.py` and convert them with `-i`.

### Getting help

If you need help to download raw TTML files or the converted transcripts for any show, I can help you with a small fee (contact me AT akin-00.dowered AT icloud.com).

## Tests

```bash
python3 -m pip install pytest requests
python3 -m pytest
```

The tests run offline against a fake library, small generated transcripts, and mocked token requests. The exception is one test that downloads a real transcript from Apple. It is skipped unless `config.json` exists.

## How Apple Podcasts stores its data

These notes come from studying one Mac's library (macOS 15.8, Podcasts 1.1.0), not from Apple documentation. You don't need them to use the scripts.

### Transcripts

The SQLite database holds only transcript metadata. The full transcript is a TTML file, which the app downloads to its cache when you open **View Transcript**.

- `ZMTPODCAST` (one row per show). Episodes link to it through `ZMTEPISODE.ZPODCAST = ZMTPODCAST.Z_PK`. `ZSTORECOLLECTIONID` is the show ID.
- `ZMTEPISODE` (one row per episode). `ZSTORETRACKID` is the episode ID. There are three transcript columns:
  - `ZTRANSCRIPTIDENTIFIER`: the transcript currently in use. It always equals `ZFREETRANSCRIPTIDENTIFIER`.
  - `ZFREETRANSCRIPTIDENTIFIER` / `ZENTITLEDTRANSCRIPTIDENTIFIER`: the free and subscriber (e.g. ad-free) versions. These can point to different files.
  - `Z*TRANSCRIPTPROVIDER`: `apple` (auto-generated) or `provider` (supplied by the publisher).
  - `Z*TRANSCRIPTSNIPPET`: a JSON preview of the opening lines (under about 1.2 KB), not the full text.
- An identifier is a path relative to `~/Library/Group Containers/243LU875E5.groups.com.apple.podcasts/Library/Cache/Assets/TTML`, e.g. `PodcastContent221/v4/8f/76/87/<asset-uuid>/transcript_<id>.ttml`. The app saves the file as `<identifier>-<id>.ttml`.
- When Apple re-issues a transcript, the identifier in the database moves to a new `<asset-uuid>` path, but the old cached file stays where it was. Matching on the exact path can therefore miss files. `--show` falls back to matching the numeric `transcript_<id>` against the episode's identifiers and `ZSTORETRACKID`. Usually `<id>` equals `ZSTORETRACKID`, but not always.
- TTML times can be plain seconds (`6.760`) or clock values (`1:01.840`).

### How episodes get into the database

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

### Database tables and queries

The database is `~/Library/Group Containers/243LU875E5.groups.com.apple.podcasts/Documents/MTLibrary.sqlite`. [schema.sql](schema.sql) holds its full schema.

| Table | Useful columns |
|---|---|
| `ZMTPODCAST` (shows) | `ZSTORECOLLECTIONID` (show ID), `ZTITLE`, `ZAUTHOR`, `ZCATEGORY`, `ZSUBSCRIBED`, `ZUUID`, `ZCHANNEL` (link to `ZMTCHANNEL`) |
| `ZMTEPISODE` (episodes) | `ZSTORETRACKID` (episode ID), `ZTITLE`, `ZITEMDESCRIPTION`, `ZPUBDATE`, `ZDURATION`, `ZPODCAST` (link to `ZMTPODCAST.Z_PK`), `ZPODCASTUUID` (link to `ZMTPODCAST.ZUUID`), `ZTRANSCRIPTIDENTIFIER` |
| `ZMTCHANNEL` (channels) | `ZNAME` |

Dates are seconds since 2001-01-01 UTC. Add 978307200 to get Unix time. Both IDs are assigned by Apple.

Find the episode a cached file belongs to:

```bash
sqlite3 -readonly ~/Library/Group\ Containers/243LU875E5.groups.com.apple.podcasts/Documents/MTLibrary.sqlite "
  SELECT p.ZTITLE, e.ZTITLE, date(e.ZPUBDATE + 978307200, 'unixepoch'), e.ZDURATION
  FROM ZMTEPISODE e JOIN ZMTPODCAST p ON e.ZPODCAST = p.Z_PK
  WHERE e.ZTRANSCRIPTIDENTIFIER LIKE '%transcript_1000415837465.ttml'"
```

Regenerate `schema.sql`:

```bash
sqlite3 -readonly ~/Library/Group\ Containers/243LU875E5.groups.com.apple.podcasts/Documents/MTLibrary.sqlite .schema > schema.sql
```

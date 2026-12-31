import os
import re
import sys
import argparse
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path
from podcast_db import (
    DEFAULT_DB_PATH,
    DEFAULT_TTML_DIR,
    core_data_to_datetime,
    find_cached_transcripts_for_show,
    find_shows,
    query_episode_metadata,
)
from ttml_sentences import parse_sentences, parse_ttml_time

DEFAULT_ADS_DB = "ads.sqlite"


def format_timestamp(seconds):
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)

    return f"{h:02d}:{m:02d}:{s:02d}"


def sanitize_filename(filename):
    """Replace invalid filesystem characters and limit length"""
    filename = re.sub(r'[<>:"/\\|?*]', '-', filename)
    filename = re.sub(r'\s+', ' ', filename)
    filename = filename.strip()
    return filename[:200]  # Limit length to avoid filesystem issues


def extract_text_from_spans(element):
    """Recursively extract text from nested span elements"""
    text = ""

    # Get direct text content
    if element.text:
        text += element.text

    # Process all child elements
    for child in element:
        # Recursively get text from child
        child_text = extract_text_from_spans(child)

        # Add space after word-level spans to separate words
        # Check both with and without namespace prefix
        unit = child.get('unit') or child.get('{http://podcasts.apple.com/transcript-ttml-internal}unit')
        if child.tag.endswith('span') and unit == 'word':
            child_text += ' '

        text += child_text

        # Get tail text (text after the child element)
        if child.tail:
            text += child.tail

    return text


def ad_ranges_for(ttml_path, ttml_content, show_title=None, ads_db_path=DEFAULT_ADS_DB):
    """
    Time ranges of the ads in one transcript, as [(begin, end, business, kind)].

    Uses the ranges stored by `extractAds.py scan` when this file has been
    scanned. Otherwise detects ads in this transcript alone, which relies on
    cue phrases only (plus ads already in the database, if there is one).
    """
    import ads_db
    from ad_detect import detect_ads

    db = ads_db.connect(ads_db_path) if os.path.exists(ads_db_path) else None
    try:
        if db is not None:
            stored = ads_db.ad_ranges_for_episode(db, os.path.abspath(ttml_path))
            if stored is not None:
                return stored
        known = ads_db.load_known_ads(db) if db is not None else None
        blocks = detect_ads(parse_sentences(ttml_content), show_title, known=known)
        return [(b.begin, b.end_time, b.business, b.kind) for b in blocks]
    finally:
        if db is not None:
            db.close()


def _in_ranges(sentence, ranges):
    mid = (sentence.begin + sentence.end) / 2
    for r in ranges:
        if r[0] - 0.05 <= mid <= r[1] + 0.05:
            return r
    return None


def extract_transcript_without_ads(ttml_content, ad_ranges, include_timestamps=False, mark_ads=False):
    """Transcript text with sentences inside ad_ranges removed.

    Paragraph layout matches extract_transcript. With mark_ads, each removed ad
    leaves a "[Ad: <business>]" line in its place.
    """
    paragraphs = []
    current, current_para, current_begin = [], None, None
    last_marked = None

    def flush():
        if current:
            text = " ".join(current)
            if include_timestamps and current_begin is not None:
                text = f"[{format_timestamp(current_begin)}] {text}"
            paragraphs.append(text)

    for s in parse_sentences(ttml_content):
        ad = _in_ranges(s, ad_ranges)
        if ad is not None:
            flush()
            current, current_begin = [], None
            current_para = s.paragraph
            if mark_ads and ad is not last_marked:
                label = ad[2] or ("podcast promo" if ad[3] == "promo" else "unknown")
                paragraphs.append(f"[Ad: {label}]")
            last_marked = ad
            continue
        if s.paragraph != current_para:
            flush()
            current, current_para, current_begin = [], s.paragraph, None
        if current_begin is None:
            current_begin = s.begin
        current.append(s.text)
    flush()
    return "\n\n".join(paragraphs)


def extract_transcript(ttml_content, output_path, include_timestamps=False,
                       ad_ranges=None, mark_ads=False):
    if ad_ranges is not None:
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(extract_transcript_without_ads(ttml_content, ad_ranges, include_timestamps, mark_ads))
        print(f"Transcript saved to {output_path}")
        return
    try:
        # Parse XML
        root = ET.fromstring(ttml_content)

        # Define namespace
        ns = {
            'tt': 'http://www.w3.org/ns/ttml',
            'podcasts': 'http://podcasts.apple.com/transcript-ttml-internal'
        }

        # Follow the same structure as JavaScript: result.tt.body[0].div[0].p
        # Access body[0]
        body_elements = root.findall('tt:body', ns)
        if not body_elements:
            body_elements = root.findall('body')

        if not body_elements:
            raise ValueError("No body element found in TTML")

        body = body_elements[0]

        # Access div elements
        div_elements = body.findall('tt:div', ns)
        if not div_elements:
            div_elements = body.findall('div')

        if not div_elements:
            raise ValueError("No div element found in body")

        # Process ALL div elements, not just div[0]
        transcript = []

        for div in div_elements:
            # Access p elements within this div
            paragraphs = div.findall('tt:p', ns)
            if not paragraphs:
                paragraphs = div.findall('p')

            for paragraph in paragraphs:
                # Extract all text from the paragraph as one block (matching JavaScript behavior)
                paragraph_text = extract_text_from_spans(paragraph).strip()
                # Normalize whitespace (replace multiple spaces with single space)
                paragraph_text = ' '.join(paragraph_text.split())

                if paragraph_text:
                    if include_timestamps and 'begin' in paragraph.attrib:
                        timestamp = format_timestamp(parse_ttml_time(paragraph.attrib['begin']))
                        transcript.append(f"[{timestamp}] {paragraph_text}")
                    else:
                        transcript.append(paragraph_text)

        # Join paragraphs with double newlines
        output_text = "\n\n".join(transcript)

        # Write to file
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(output_text)

        print(f"Transcript saved to {output_path}")

    except ET.ParseError as e:
        print(f"XML parse error: {e}")
        raise
    except Exception as e:
        print(f"Error extracting transcript: {e}")
        raise


def find_ttml_files(directory, base_dir=None):
    """Recursively find all TTML files in directory"""
    if base_dir is None:
        base_dir = directory

    ttml_files = []

    try:
        for entry in os.listdir(directory):
            full_path = os.path.join(directory, entry)

            if os.path.isdir(full_path):
                ttml_files.extend(find_ttml_files(full_path, base_dir))
            elif full_path.endswith('.ttml'):
                # Extract the transcript identifier (relative path from TTML base directory)
                relative_path = os.path.relpath(full_path, base_dir)

                # Handle duplicate filename pattern (e.g., transcript_123.ttml-123.ttml -> transcript_123.ttml)
                transcript_identifier = re.sub(r'(.+\.ttml)-\d+\.ttml$', r'\1', relative_path)

                if transcript_identifier.startswith('PodcastContent'):
                    # Extract ID from path
                    match = re.search(r'PodcastContent([^/]+)', transcript_identifier)
                    file_id = match.group(1) if match else 'unknown'

                    ttml_files.append({
                        'path': full_path,
                        'transcript_identifier': transcript_identifier,
                        'id': file_id
                    })
    except OSError as e:
        print(f"Error reading directory {directory}: {e}")

    return ttml_files


def ads_for(args, ttml_path, ttml_content, show_title=None):
    """Ad ranges to leave out when --no-ads is set, else None."""
    if not args.no_ads:
        return None
    return ad_ranges_for(ttml_path, ttml_content, show_title, args.ads_db)


def extract_show(args):
    """Extract every locally cached transcript for one podcast (--show)."""
    db = sqlite3.connect(f"file:{args.db_path}?mode=ro", uri=True)
    try:
        shows = find_shows(db, args.show)
        if not shows:
            print(f"No podcast matches '{args.show}'. Run listPodcasts.py to see IDs.")
            sys.exit(1)
        if len(shows) > 1:
            print(f"'{args.show}' matches {len(shows)} podcasts; pass an ID instead:")
            for cid, title in shows:
                print(f"  {cid:<12} {title}")
            sys.exit(1)

        collection_id, podcast_title = shows[0]
        episodes = find_cached_transcripts_for_show(db, collection_id, args.ttml_dir)
    finally:
        db.close()

    cached = [e for e in episodes if e['ttml_path']]
    remote_only = [e for e in episodes if e['has_transcript'] and not e['ttml_path']]
    print(f"{podcast_title} ({collection_id}): {len(episodes)} episodes, "
          f"{len(cached) + len(remote_only)} with transcripts, {len(cached)} cached locally")

    if args.list:
        # Default: cached episodes only. --verbose: also those not cached yet.
        for e in episodes:
            if not e['ttml_path'] and not (args.verbose and e['has_transcript']):
                continue
            dt = core_data_to_datetime(e['pub_date'])
            status = 'cached' if e['ttml_path'] else 'not cached'
            print(f"  {dt:%Y-%m-%d}  {e['episode_id']:<14} {status:<10}  {e['episode_title']}")
            if e['ttml_path'] and args.verbose:
                print(f"      {e['ttml_path']}")
        return

    output_dir = os.path.join(args.output_dir, sanitize_filename(podcast_title))
    os.makedirs(output_dir, exist_ok=True)

    success_count = skipped_count = fail_count = 0
    for i, e in enumerate(cached, 1):
        dt = core_data_to_datetime(e['pub_date'])
        date_str = f"{dt:%Y-%m-%d} " if dt else ""
        filename = sanitize_filename(f"{date_str}{e['episode_title']}") + ".txt"
        output_path = os.path.join(output_dir, filename)

        if args.skip_existing and os.path.exists(output_path):
            if args.verbose:
                print(f"[{i}/{len(cached)}] Skipping (already exists): {filename}")
            skipped_count += 1
            continue
        try:
            with open(e['ttml_path'], 'r', encoding='utf-8') as f:
                data = f.read()
            extract_transcript(data, output_path, args.timestamps,
                               ads_for(args, e['ttml_path'], data, podcast_title), args.mark_ads)
            success_count += 1
        except Exception as error:
            print(f"[{i}/{len(cached)}] Error processing {e['ttml_path']}: {error}")
            fail_count += 1

    print(f"\nDone: {success_count} extracted, {skipped_count} skipped, {fail_count} failed "
          f"-> {output_dir}")
    if remote_only:
        print(f"{len(remote_only)} episodes have a transcript on Apple's servers but none cached. "
              f"Open \"View Transcript\" in the Podcasts app, or run:\n"
              f"  python3 fetchTranscripts.py {collection_id} -o \"ttmls/{sanitize_filename(podcast_title)}\"")


def main():
    parser = argparse.ArgumentParser(
        description='Extract transcripts from Apple Podcasts TTML files',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
  # Process all TTML files in Apple Podcasts cache (quiet mode)
  python extractTranscript.py

  # Process all files with verbose output
  python extractTranscript.py --verbose

  # Process all files with timestamps and custom output directory
  python extractTranscript.py --timestamps -o ~/my-transcripts

  # Process TTML files from a custom directory
  python extractTranscript.py -i ./test_show_download -o ./output_transcripts

  # Process TTML files with timestamps and verbose output
  python extractTranscript.py -i ./ttml_files -o ./transcripts --timestamps --verbose

  # Convert everything again, overwriting existing output files
  python extractTranscript.py -i ./ttml_files -o ./transcripts --no-skip-existing

  # Process a single TTML file
  python extractTranscript.py input.ttml output.txt

  # Process a single file with timestamps
  python extractTranscript.py input.ttml output.txt --timestamps

  # Extract all cached transcripts for one podcast (store collection ID or title)
  python extractTranscript.py --show 1494989268
  python extractTranscript.py --show "Think Fast" --timestamps

  # Only list which episodes of a podcast have cached transcripts
  python extractTranscript.py --show "Think Fast" --list
        '''
    )

    # Positional arguments for single file mode
    parser.add_argument('input_file', nargs='?', help='Input TTML file (for single file mode)')
    parser.add_argument('output_file', nargs='?', help='Output text file (for single file mode)')

    # Optional arguments
    parser.add_argument('--timestamps', action='store_true',
                        help='Include timestamps in the transcript output')
    parser.add_argument('-o', '--output-dir', default='./transcripts',
                        help='Output directory for batch mode (default: ./transcripts)')
    parser.add_argument('-i', '--input-dir',
                        help='Input directory containing TTML files to process')
    parser.add_argument('--skip-existing', action=argparse.BooleanOptionalAction, default=True,
                        help='Skip transcripts whose output file already exists (on by default). Use '
                             '--no-skip-existing to convert them again, e.g. after changing '
                             '--timestamps or --no-ads. Single file mode always overwrites')
    parser.add_argument('-v', '--verbose', action='store_true',
                        help='Print detailed processing information (batch mode only)')
    parser.add_argument('-s', '--show',
                        help='Extract cached transcripts for one podcast, by store collection ID '
                             'or title substring. Output goes to <output-dir>/<podcast title>/')
    parser.add_argument('--list', action='store_true',
                        help='With --show: list episodes with cached transcripts without extracting '
                             '(add -v to include episodes not cached yet)')
    parser.add_argument('--db-path', default=DEFAULT_DB_PATH,
                        help='Path to MTLibrary.sqlite')
    parser.add_argument('--ttml-dir', default=DEFAULT_TTML_DIR,
                        help='Path to the Podcasts TTML cache directory')
    parser.add_argument('--no-ads', action='store_true',
                        help='Leave out ads. Uses ads found by "extractAds.py scan" when the episode '
                             'was scanned, otherwise detects them in the episode alone')
    parser.add_argument('--mark-ads', action='store_true',
                        help='With --no-ads: put an "[Ad: <business>]" line where each ad was')
    parser.add_argument('--ads-db', default=DEFAULT_ADS_DB,
                        help='Ads database written by extractAds.py (default: ./ads.sqlite)')

    args = parser.parse_args()

    # Determine mode based on arguments
    if args.show:
        extract_show(args)

    elif args.input_file and args.output_file:
        # Single file mode
        try:
            with open(args.input_file, 'r', encoding='utf-8') as f:
                data = f.read()
            extract_transcript(data, args.output_file, args.timestamps,
                               ads_for(args, args.input_file, data), args.mark_ads)
        except Exception as e:
            print(f"Error: {e}")
            sys.exit(1)

    elif args.input_dir:
        # Custom directory mode - process TTML files from specified directory
        output_dir = args.output_dir

        # Create output directory if it doesn't exist
        os.makedirs(output_dir, exist_ok=True)

        # Verify input directory exists
        if not os.path.isdir(args.input_dir):
            print(f"Error: Input directory does not exist: {args.input_dir}")
            sys.exit(1)

        print(f"Searching for TTML files in {args.input_dir}...")

        # Find all TTML files in the input directory
        ttml_files = []
        for filename in os.listdir(args.input_dir):
            if filename.endswith('.ttml'):
                ttml_files.append({
                    'path': os.path.join(args.input_dir, filename),
                    'filename': filename
                })

        print(f"Found {len(ttml_files)} TTML files")

        if not ttml_files:
            print("No TTML files found in input directory")
            sys.exit(0)

        # Process files
        success_count = 0
        skipped_count = 0
        fail_count = 0

        for i, file_info in enumerate(ttml_files, 1):
            try:
                # Use the TTML filename (without extension) as output filename
                base_filename = os.path.splitext(file_info['filename'])[0]
                output_filename = f"{base_filename}.txt"
                output_path = os.path.join(output_dir, output_filename)

                # Skip if file already exists and --skip-existing is set
                if args.skip_existing and os.path.exists(output_path):
                    if args.verbose:
                        print(f"[{i}/{len(ttml_files)}] Skipping (already exists): {output_filename}")
                    skipped_count += 1
                    continue

                if args.verbose:
                    print(f"[{i}/{len(ttml_files)}] Processing: {file_info['filename']}")

                with open(file_info['path'], 'r', encoding='utf-8') as f:
                    data = f.read()

                extract_transcript(data, output_path, args.timestamps,
                                   ads_for(args, file_info['path'], data), args.mark_ads)
                success_count += 1

                if not args.verbose:
                    print(f"[{i}/{len(ttml_files)}] Processed: {output_filename}")

            except Exception as error:
                print(f"[{i}/{len(ttml_files)}] Error processing {file_info['filename']}: {error}")
                fail_count += 1

        print(f"\nProcessing complete!")
        print(f"  Success: {success_count}")
        print(f"  Failed: {fail_count}")
        print(f"  Skipped: {skipped_count}")

    elif not args.input_file and not args.output_file:
        # Batch mode - process all TTML files
        output_dir = args.output_dir

        # Create output directory if it doesn't exist
        os.makedirs(output_dir, exist_ok=True)

        home_dir = os.path.expanduser("~")
        ttml_base_dir = os.path.join(home_dir, "Library/Group Containers/243LU875E5.groups.com.apple.podcasts/Library/Cache/Assets/TTML")
        db_path = os.path.join(home_dir, "Library/Group Containers/243LU875E5.groups.com.apple.podcasts/Documents/MTLibrary.sqlite")

        print("Searching for TTML files...")
        ttml_files = find_ttml_files(ttml_base_dir)

        print(f"Found {len(ttml_files)} TTML files")

        if not os.path.exists(db_path):
            print(f"Database not found at: {db_path}")
            print("Please ensure Apple Podcasts app has been used and the database exists.")
            sys.exit(1)

        print("Connecting to Apple Podcasts database...")
        db = sqlite3.connect(db_path)

        # Track filename occurrences to handle duplicates
        filename_counts = {}

        # Process files
        skipped_count = 0
        for file_info in ttml_files:
            try:
                if args.verbose:
                    print(f"Processing: {file_info['transcript_identifier']}")

                # Query database for metadata
                metadata = query_episode_metadata(db, file_info['transcript_identifier'])

                if metadata and metadata['podcast_title'] and metadata['episode_title']:
                    # Use podcast + episode title for filename
                    base_filename = sanitize_filename(f"{metadata['podcast_title']} - {metadata['episode_title']}")

                    # Handle duplicate filenames
                    count = filename_counts.get(base_filename, 0)
                    suffix = "" if count == 0 else f" ({count})"
                    filename = f"{base_filename}{suffix}.txt"
                    filename_counts[base_filename] = count + 1

                    if args.verbose:
                        print(f'  Found metadata: "{metadata["podcast_title"]}" - "{metadata["episode_title"]}"')
                else:
                    # Fallback to original ID-based naming
                    base_filename = file_info['id']
                    count = filename_counts.get(base_filename, 0)
                    suffix = "" if count == 0 else f"-{count}"
                    filename = f"{base_filename}{suffix}.txt"
                    filename_counts[base_filename] = count + 1

                    if args.verbose:
                        print(f"  No metadata found, using ID: {file_info['id']}")

                output_path = os.path.join(output_dir, filename)

                # Skip if file already exists and --skip-existing is set
                if args.skip_existing and os.path.exists(output_path):
                    if args.verbose:
                        print(f"  Skipping (already exists): {filename}")
                    skipped_count += 1
                    continue

                with open(file_info['path'], 'r', encoding='utf-8') as f:
                    data = f.read()

                show_title = metadata['podcast_title'] if metadata else None
                extract_transcript(data, output_path, args.timestamps,
                                   ads_for(args, file_info['path'], data, show_title), args.mark_ads)

            except Exception as error:
                print(f"Error processing {file_info['transcript_identifier']}: {error}")

                # Fallback to ID-based naming on error
                base_filename = file_info['id']
                count = filename_counts.get(base_filename, 0)
                suffix = "" if count == 0 else f"-{count}"
                output_path = os.path.join(output_dir, f"{base_filename}{suffix}.txt")
                filename_counts[base_filename] = count + 1

                try:
                    with open(file_info['path'], 'r', encoding='utf-8') as f:
                        data = f.read()
                    extract_transcript(data, output_path, args.timestamps,
                                       ads_for(args, file_info['path'], data), args.mark_ads)
                except Exception as fallback_error:
                    print(f"Failed to process {file_info['path']}: {fallback_error}")

        db.close()
        print(f"Processing {len(ttml_files)} files completed! Skipped {skipped_count} files.")

    else:
        # Invalid combination of arguments
        parser.error("Either provide both input and output files for single file mode, or neither for batch mode")



if __name__ == "__main__":
    main()

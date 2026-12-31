import os
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

from extractTranscript import extract_transcript, main, parse_ttml_time
from podcast_db import downloaded_ttml_name, find_cached_transcripts_for_show, find_shows

TTML = """<tt xmlns="http://www.w3.org/ns/ttml" xmlns:podcasts="http://podcasts.apple.com/transcript-ttml-internal">
<body><div>
<p begin="6.760"><span podcasts:unit="word">Hello</span><span podcasts:unit="word">there.</span></p>
<p begin="1:01.840"><span podcasts:unit="word">Second</span><span podcasts:unit="word">paragraph.</span></p>
</div></body></tt>"""


class TestParseTtmlTime(unittest.TestCase):
    def test_formats(self):
        self.assertAlmostEqual(parse_ttml_time("6.760"), 6.76)
        self.assertAlmostEqual(parse_ttml_time("1:01.840"), 61.84)
        self.assertAlmostEqual(parse_ttml_time("1:02:03.5"), 3723.5)


class TestExtractTranscript(unittest.TestCase):
    def test_timestamps_with_clock_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out.txt")
            extract_transcript(TTML, out, include_timestamps=True)
            with open(out) as f:
                self.assertEqual(
                    f.read(),
                    "[00:00:06] Hello there.\n\n[00:01:01] Second paragraph.",
                )


class TestDownloadedTtmlName(unittest.TestCase):
    def test_short_title(self):
        self.assertEqual(downloaded_ttml_name(86400 * 10, "Who/What: a test?"),
                         "2001-01-10 Who-What- a test-.ttml")

    def test_long_title_keeps_extension(self):
        name = downloaded_ttml_name(86400 * 10, "x" * 300)
        self.assertEqual(len(name), 200)
        self.assertTrue(name.endswith("x.ttml"))


class TestSkipExisting(unittest.TestCase):
    """-i mode: one episode already converted, one new."""

    def run_main(self, *flags):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = os.path.join(tmp, "in"), os.path.join(tmp, "out")
            os.makedirs(src)
            os.makedirs(out)
            for name in ("old", "new"):
                with open(os.path.join(src, f"{name}.ttml"), "w") as f:
                    f.write(TTML)
            with open(os.path.join(out, "old.txt"), "w") as f:
                f.write("already converted")
            argv = ["extractTranscript.py", "-i", src, "-o", out, *flags]
            with mock.patch("sys.argv", argv), redirect_stdout(StringIO()):
                main()
            result = {}
            for name in ("old", "new"):
                with open(os.path.join(out, f"{name}.txt")) as f:
                    result[name] = f.read()
            return result

    def test_skips_existing_by_default(self):
        for flags in ((), ("--skip-existing",)):
            result = self.run_main(*flags)
            self.assertEqual(result["old"], "already converted")
            self.assertIn("Hello there.", result["new"])

    def test_no_skip_existing_converts_again(self):
        result = self.run_main("--no-skip-existing")
        self.assertIn("Hello there.", result["old"])
        self.assertIn("Hello there.", result["new"])


class TestShowLookup(unittest.TestCase):
    """find_shows / find_cached_transcripts_for_show against a minimal fake library."""

    SHOW_ID = 111
    CURRENT = "PodcastContent221/v4/aa/bb/cc/new-uuid/transcript_1001.ttml"
    STALE = "PodcastContent221/v4/dd/ee/ff/old-uuid/transcript_1002.ttml"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.ttml_dir = os.path.join(self.tmp, "TTML")
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("""
            CREATE TABLE ZMTPODCAST (Z_PK INTEGER PRIMARY KEY, ZSTORECOLLECTIONID INTEGER, ZTITLE TEXT);
            CREATE TABLE ZMTEPISODE (Z_PK INTEGER PRIMARY KEY, ZPODCAST INTEGER, ZSTORETRACKID INTEGER,
                ZTITLE TEXT, ZPUBDATE REAL, ZDURATION REAL, ZUUID TEXT, ZTRANSCRIPTIDENTIFIER TEXT,
                ZFREETRANSCRIPTIDENTIFIER TEXT, ZENTITLEDTRANSCRIPTIDENTIFIER TEXT);
            INSERT INTO ZMTPODCAST VALUES (1, 111, 'Think Fast Talk Smart'), (2, 222, 'Think Again');
        """)
        episodes = [
            # Cached under the identifier the database currently holds.
            (1001, "Exact", 300, self.CURRENT),
            # Database moved to a new asset path; only the old file is cached.
            (1002, "Reissued", 200, "PodcastContent211/v4/11/22/33/newer/transcript_1002.ttml"),
            # Has a transcript on the server, nothing cached.
            (1003, "Remote only", 100, "PodcastContent211/v4/44/55/66/x/transcript_1003.ttml"),
            # No transcript at all.
            (1004, "No transcript", 50, None),
        ]
        for track_id, title, pub, ident in episodes:
            self.db.execute(
                "INSERT INTO ZMTEPISODE (ZPODCAST, ZSTORETRACKID, ZTITLE, ZPUBDATE, "
                "ZTRANSCRIPTIDENTIFIER, ZFREETRANSCRIPTIDENTIFIER) VALUES (1, ?, ?, ?, ?, ?)",
                (track_id, title, pub, ident, ident),
            )
        for ident in (self.CURRENT, self.STALE):
            num = ident.rsplit("_", 1)[1].split(".")[0]
            path = os.path.join(self.ttml_dir, f"{ident}-{num}.ttml")
            os.makedirs(os.path.dirname(path))
            with open(path, "w") as f:
                f.write(TTML)

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp)

    def test_find_shows_by_id_and_title(self):
        self.assertEqual(find_shows(self.db, "111"), [(111, "Think Fast Talk Smart")])
        self.assertEqual(len(find_shows(self.db, "think")), 2)
        self.assertEqual(find_shows(self.db, "fast"), [(111, "Think Fast Talk Smart")])
        self.assertEqual(find_shows(self.db, "nope"), [])

    def test_matches_exact_and_reissued_transcripts(self):
        episodes = find_cached_transcripts_for_show(self.db, self.SHOW_ID, self.ttml_dir)
        by_title = {e["episode_title"]: e for e in episodes}

        self.assertEqual([e["episode_title"] for e in episodes],
                         ["Exact", "Reissued", "Remote only", "No transcript"])
        self.assertEqual(by_title["Exact"]["match"], "identifier")
        self.assertEqual(by_title["Reissued"]["match"], "number")
        self.assertIn("old-uuid", by_title["Reissued"]["ttml_path"])
        self.assertIsNone(by_title["Remote only"]["ttml_path"])
        self.assertTrue(by_title["Remote only"]["has_transcript"])
        self.assertFalse(by_title["No transcript"]["has_transcript"])


if __name__ == "__main__":
    unittest.main()

import os
import sqlite3
import tempfile
import time
import unittest
from unittest import mock

import refreshPodcasts
from podcast_db import CORE_DATA_EPOCH_OFFSET


class TestRefresh(unittest.TestCase):
    """main() against a fake library; the app itself is never touched."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "lib.sqlite")
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE ZMTPODCAST (Z_PK INTEGER PRIMARY KEY, ZSTORECOLLECTIONID INTEGER,
                ZTITLE TEXT, ZSUBSCRIBED INTEGER, ZUPDATEDDATE REAL);
            CREATE TABLE ZMTEPISODE (Z_PK INTEGER PRIMARY KEY, ZPODCAST INTEGER, ZTITLE TEXT,
                ZPUBDATE REAL, ZTRANSCRIPTIDENTIFIER TEXT);
            INSERT INTO ZMTPODCAST VALUES (1, 111, 'Followed', 1, 0), (2, 222, 'Also followed', 1, 0),
                (3, 333, 'Not followed', 0, 0);
            INSERT INTO ZMTEPISODE VALUES (10, 1, 'Old', 100, 'x');
        """)

    def run_main(self, last_refresh, trigger):
        with mock.patch.object(refreshPodcasts, "last_refresh_attempt", return_value=last_refresh), \
             mock.patch.object(refreshPodcasts, "trigger_refresh", side_effect=trigger) as trig, \
             mock.patch.object(refreshPodcasts.time, "sleep"), \
             mock.patch("sys.argv", ["refreshPodcasts.py", "--db-path", self.path, "--timeout", "0"]), \
             mock.patch("sys.stdout") as out, mock.patch("sys.stderr") as err:
            code = refreshPodcasts.main()
        text = "".join(c.args[0] for m in (out, err) for c in m.write.call_args_list)
        return code, text, trig

    def update(self, where):
        self.db.execute(f"UPDATE ZMTPODCAST SET ZUPDATEDDATE = ? WHERE {where}",
                        (time.time() + 1 - CORE_DATA_EPOCH_OFFSET,))
        self.db.commit()

    def test_reports_only_new_episodes_of_followed_shows(self):
        def trigger():
            self.db.executescript("""
                INSERT INTO ZMTEPISODE VALUES (11, 1, 'Fresh', 200, 'y'), (12, 2, 'Bare', 300, NULL),
                    (13, 3, 'Ignored', 400, 'z');
            """)
            self.update("ZSUBSCRIBED = 1")

        code, text, _ = self.run_main(None, trigger)
        self.assertEqual(code, 0)
        self.assertIn("111 Followed: Fresh", text)
        self.assertIn("Bare [no transcript yet]", text)
        self.assertNotIn("Old", text)
        self.assertNotIn("Ignored", text)
        self.assertIn("2 new episode(s)", text)

    def test_fails_and_names_shows_that_did_not_refresh(self):
        code, text, _ = self.run_main(None, lambda: self.update("Z_PK = 1"))
        self.assertEqual(code, 1)
        self.assertIn("1 show(s) not refreshed", text)
        self.assertIn("Also followed", text)

    def test_skips_when_every_show_is_fresh(self):
        self.update("ZSUBSCRIBED = 1")
        code, text, trig = self.run_main(None, None)
        self.assertEqual(code, 0)
        self.assertIn("Already up to date", text)
        trig.assert_not_called()

    def test_recent_attempt_does_not_count_as_fresh(self):
        # The app records an attempt even when it skipped every show.
        code, text, trig = self.run_main(time.time() - 60, None)
        self.assertEqual(code, 1)
        self.assertIn("won't refresh again", text)
        trig.assert_not_called()

    def test_triggers_when_last_refresh_is_old(self):
        code, _, trig = self.run_main(time.time() - 301, lambda: self.update("ZSUBSCRIBED = 1"))
        self.assertEqual(code, 0)
        trig.assert_called_once()


if __name__ == "__main__":
    unittest.main()

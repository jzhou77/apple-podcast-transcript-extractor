import base64
import hashlib
import json
import os
import tempfile
import time
import unittest
from unittest import mock

import requests

import fetchTranscripts
from fetchTranscripts import DEFAULT_CONFIG_PATH, fetch_transcript, load_config, token_expired


def make_jwt(exp):
    """Build an unsigned JWT whose payload carries the given `exp` claim."""
    def b64(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()
    return f"{b64({'alg': 'none'})}.{b64({'exp': exp})}.sig"


class TestTokenExpired(unittest.TestCase):
    def test_valid_token(self):
        self.assertFalse(token_expired(make_jwt(time.time() + 30 * 86400)))

    def test_expired_token(self):
        self.assertTrue(token_expired(make_jwt(time.time() - 60)))

    def test_token_expiring_within_margin(self):
        self.assertTrue(token_expired(make_jwt(time.time() + 60), margin=300))

    def test_missing_or_malformed_token(self):
        for token in (None, "", "enter_your_token", "a.b.c"):
            with self.subTest(token=token):
                self.assertTrue(token_expired(token))


class TestLoadConfig(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)

    def tearDown(self):
        os.remove(self.path)

    def write(self, config):
        with open(self.path, "w") as f:
            json.dump(config, f)

    def test_missing_config_signs_locally_and_saves_token(self):
        os.remove(self.path)
        token = make_jwt(time.time() + 30 * 86400)
        signed = {"timestamp": "now", "signature": "local"}
        with mock.patch.object(fetchTranscripts, "sign_request", return_value=signed), \
             mock.patch.object(fetchTranscripts, "get_bearer_token", return_value=token) as get_token:
            self.assertEqual(load_config(self.path)["bearer_token"], token)
        get_token.assert_called_once_with(signed)
        with open(self.path) as f:
            self.assertEqual(json.load(f), {"bearer_token": token})
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_rejected_captured_signature_falls_back_to_local(self):
        self.write({"timestamp": "t", "signature": "bad"})
        token = make_jwt(time.time() + 30 * 86400)
        with mock.patch.object(fetchTranscripts, "sign_request", return_value={"signature": "local"}), \
             mock.patch.object(fetchTranscripts, "get_bearer_token",
                               side_effect=[requests.HTTPError("401"), token]):
            self.assertEqual(load_config(self.path)["bearer_token"], token)

    def test_valid_token_is_kept(self):
        token = make_jwt(time.time() + 86400)
        self.write({"timestamp": "t", "signature": "s", "bearer_token": token})
        with mock.patch.object(fetchTranscripts, "get_bearer_token") as get_token:
            self.assertEqual(load_config(self.path)["bearer_token"], token)
        get_token.assert_not_called()

    def test_placeholder_token_is_refreshed_and_saved(self):
        new_token = make_jwt(time.time() + 30 * 86400)
        self.write({"timestamp": "t", "signature": "s", "bearer_token": "enter_your_token"})
        with mock.patch.object(fetchTranscripts, "get_bearer_token", return_value=new_token):
            self.assertEqual(load_config(self.path)["bearer_token"], new_token)
        with open(self.path) as f:
            self.assertEqual(json.load(f)["bearer_token"], new_token)

    def test_exits_and_keeps_config_when_signing_fails(self):
        config = {"bearer_token": make_jwt(time.time() - 60)}
        self.write(config)
        with mock.patch.object(fetchTranscripts, "sign_request",
                               side_effect=fetchTranscripts.SigningError("no API")), \
             self.assertRaises(SystemExit):
            load_config(self.path)
        with open(self.path) as f:
            self.assertEqual(json.load(f), config)


@unittest.skipUnless(
    DEFAULT_CONFIG_PATH.exists(),
    "needs the config.json that fetchTranscripts.py creates",
)
class TestFetchTranscriptNetwork(unittest.TestCase):
    """Downloads a real transcript from Apple's API."""

    def test_transcript_md5_hash(self):
        podcast_id = 1000714478537
        expected_md5 = "062dfc97859c61131a7c78676aef27b5"

        bearer_token = load_config()["bearer_token"]
        with tempfile.NamedTemporaryFile(delete=False, suffix=".ttml") as tmp_file:
            output_file = tmp_file.name
        try:
            fetch_transcript(bearer_token, podcast_id, output_file, verbose=False)
            with open(output_file, "rb") as f:
                actual_md5 = hashlib.md5(f.read()).hexdigest()
            self.assertEqual(actual_md5, expected_md5)
        finally:
            os.remove(output_file)


if __name__ == "__main__":
    unittest.main()

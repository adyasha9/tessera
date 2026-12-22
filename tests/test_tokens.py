"""Proof token and browser response tests. Run: .venv/bin/python -m unittest tests.test_tokens -v

These start the real server on a spare port with a temporary database, so they check the
exact bytes a browser would receive.
"""

import base64
import hashlib
import json
import socket
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import jwt
import uvicorn

from api import main, models, tokens
from tests.test_score import AUTOMATED_BROWSER, HUMAN, UNIFORM

ACCEPTED = {"human": True, "verdict": "ALLOW"}
INVALID = {"human": False, "verdict": None, "reason": "invalid"}
EXPIRED = {**INVALID, "reason": "expired"}
ALREADY_USED = {**INVALID, "reason": "already_used"}


def read_claims(token):
    """What anyone holding a token can read, without the secret."""
    return jwt.decode(token, options={"verify_signature": False})


def encode_part(data):
    return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        for target, name, value in [(models, "DB_PATH", Path(folder.name, "test.db")),
                                    (main, "COLLECT_ENABLED", False)]:
            patcher = patch.object(target, name, value)
            patcher.start()
            cls.addClassCleanup(patcher.stop)

        listener = socket.create_server(("127.0.0.1", 0))
        cls.url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(main.app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]})
        thread.start()

        def stop():
            server.should_exit = True
            thread.join()
            listener.close()

        cls.addClassCleanup(stop)
        deadline = time.monotonic() + 10
        while not server.started:
            if time.monotonic() > deadline or not thread.is_alive():
                raise RuntimeError("the test server did not start")
            time.sleep(0.01)

    def score(self, features):
        request = urllib.request.Request(
            f"{self.url}/score", json.dumps({"features": features}).encode(),
            {"Content-Type": "application/json"})
        with urllib.request.urlopen(request) as response:
            return response.read().decode()

    def verify(self, token):
        query = urllib.parse.urlencode({"token": token})
        with urllib.request.urlopen(f"{self.url}/verify?{query}") as response:
            return json.load(response)

    def used_tokens(self):
        with closing(models.connect()) as conn:
            return conn.execute("SELECT jti_hash, expires_at FROM used_tokens").fetchall()

    # ---------- What a browser can see ----------

    def test_browser_response_holds_only_verdict_and_token(self):
        for features in (HUMAN, {**HUMAN, **UNIFORM}, AUTOMATED_BROWSER):
            body = self.score(features)
            self.assertEqual(set(json.loads(body)), {"verdict", "token"})
            for word in ("score", "reason", "explanation", "signal", "effect", "keystroke"):
                self.assertNotIn(word, body)

    def test_token_payload_holds_no_score_or_reasons(self):
        claims = read_claims(json.loads(self.score(HUMAN))["token"])
        self.assertEqual(set(claims), {"jti", "verdict", "iat", "exp"})
        self.assertEqual(claims["exp"] - claims["iat"], 600)

    def test_verify_never_returns_a_score(self):
        token = json.loads(self.score(HUMAN))["token"]
        for response in (self.verify(token), self.verify(token), self.verify("bad")):
            self.assertLessEqual(set(response), {"human", "verdict", "reason"})

    def test_challenge_and_block_get_no_token(self):
        for features, verdict in [({**HUMAN, **UNIFORM}, "CHALLENGE"), (AUTOMATED_BROWSER, "BLOCK")]:
            self.assertEqual(json.loads(self.score(features)), {"verdict": verdict, "token": None})

    def test_score_and_reasons_are_kept_in_the_database(self):
        self.score(AUTOMATED_BROWSER)
        with closing(models.connect()) as conn:
            score, verdict, reasons = conn.execute(
                "SELECT rules_score, verdict, reasons FROM sessions"
                " ORDER BY created_at DESC LIMIT 1").fetchone()
        self.assertLess(score, 0.40)
        self.assertEqual(verdict, "BLOCK")
        self.assertEqual(len(json.loads(reasons)), 3)

    # ---------- Single use ----------

    def test_token_is_accepted_once(self):
        token = json.loads(self.score(HUMAN))["token"]
        self.assertEqual(self.verify(token), ACCEPTED)
        self.assertEqual(self.verify(token), ALREADY_USED)

    def test_simultaneous_calls_accept_a_token_once(self):
        token = tokens.issue("ALLOW")
        with ThreadPoolExecutor(10) as pool:
            responses = list(pool.map(self.verify, [token] * 10))
        self.assertEqual(responses.count(ACCEPTED), 1)
        self.assertEqual(responses.count(ALREADY_USED), 9)

    def test_using_one_token_does_not_affect_another(self):
        first, second = tokens.issue("ALLOW"), tokens.issue("ALLOW")
        self.assertEqual(self.verify(first), ACCEPTED)
        self.assertEqual(self.verify(second), ACCEPTED)

    def test_only_a_hash_of_the_token_id_is_stored(self):
        token = tokens.issue("ALLOW")
        self.verify(token)
        claims = read_claims(token)
        self.assertIn((hashlib.sha256(claims["jti"].encode()).hexdigest(), claims["exp"]),
                      self.used_tokens())
        stored = str(self.used_tokens())
        self.assertNotIn(claims["jti"], stored)
        self.assertNotIn(token, stored)

    def test_expired_entries_are_cleaned_up(self):
        now = int(time.time())
        models.mark_token_used("long-expired", now - 3600)
        models.mark_token_used("just-expired", now - 5)
        self.verify(tokens.issue("ALLOW"))
        hashes = {row[0] for row in self.used_tokens()}
        self.assertNotIn("long-expired", hashes)
        self.assertIn("just-expired", hashes)  # kept through the grace period

    # ---------- Bad tokens ----------

    def test_expired_token_fails(self):
        with patch.object(tokens, "LIFETIME", timedelta(seconds=-1)):
            token = tokens.issue("ALLOW")
        self.assertEqual(self.verify(token), EXPIRED)

    def test_tampered_token_fails_and_the_original_still_works(self):
        token = tokens.issue("ALLOW")
        header, _, signature = token.split(".")
        claims = {**read_claims(token), "exp": int(time.time()) + 86400}
        self.assertEqual(self.verify(f"{header}.{encode_part(claims)}.{signature}"), INVALID)
        self.assertEqual(self.verify(token), ACCEPTED)

    def test_forged_tokens_fail(self):
        token = tokens.issue("ALLOW")
        claims = read_claims(token)
        _, payload, signature = token.split(".")
        without = lambda name: {key: value for key, value in claims.items() if key != name}
        forgeries = {
            "wrong secret": jwt.encode(claims, "x" * 32, algorithm="HS256"),
            "unsigned": jwt.encode(claims, None, algorithm="none"),
            "different algorithm": jwt.encode(claims, "y" * 64, algorithm="HS512"),
            "algorithm header swapped":
                f"{encode_part({'alg': 'RS256', 'typ': 'JWT'})}.{payload}.{signature}",
            "never expires": jwt.encode(without("exp"), tokens.SECRET, algorithm="HS256"),
            "no token id": jwt.encode(without("jti"), tokens.SECRET, algorithm="HS256"),
            "not a token": "hello",
            "empty": "",
        }
        for name, forgery in forgeries.items():
            with self.subTest(name):
                self.assertEqual(self.verify(forgery), INVALID)

    def test_right_secret_with_wrong_algorithm_fails(self):
        with patch.object(tokens, "SECRET", "z" * 64):
            claims = read_claims(tokens.issue("ALLOW"))
            token = jwt.encode(claims, tokens.SECRET, algorithm="HS512")
            self.assertEqual(self.verify(token), INVALID)

    def test_only_an_allow_token_counts_as_human(self):
        self.assertFalse(self.verify(tokens.issue("CHALLENGE"))["human"])


if __name__ == "__main__":
    unittest.main()

"""Keeps human sessions, and models trained on them, out of the public repo.

Run: .venv/bin/python -m unittest tests.test_dataset -v
"""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from api import models

PUBLIC_FILE = models.DATA_DIR / "sessions.jsonl"
PRIVATE_FILES = ["data/human_sessions.jsonl", "data/tessera.db", "api/model.joblib"]
RESULT = {"score": 1.0, "verdict": "ALLOW", "explanations": []}


def git(*args):
    return subprocess.run(["git", *args], cwd=models.DATA_DIR.parent,
                          capture_output=True, text=True)


class DatasetTests(unittest.TestCase):
    def test_git_ignores_every_private_file(self):
        for path in PRIVATE_FILES:
            # --no-index checks the rules themselves, even if the file was force-added.
            self.assertEqual(git("check-ignore", "-q", "--no-index", path).returncode, 0, path)

    def test_no_private_file_is_tracked(self):
        listing = git("ls-files")
        self.assertEqual(listing.returncode, 0, listing.stderr)
        private = [path for path in listing.stdout.splitlines()
                   if path.endswith((".joblib", ".db")) or "human_sessions" in path]
        self.assertEqual(private, [])

    def test_public_file_contains_only_bots(self):
        rows = [json.loads(line) for line in PUBLIC_FILE.read_text().splitlines()]
        self.assertEqual({row["label"] for row in rows}, {0})
        self.assertTrue(all(row["source"].startswith("bot_") for row in rows))

    def test_sessions_are_saved_by_label_and_only_once(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = {0: Path(folder, "bots.jsonl"), 1: Path(folder, "humans.jsonl")}
            with (patch.object(models, "DB_PATH", Path(folder, "test.db")),
                  patch.object(models, "DATASET_PATHS", paths)):
                models.init_db()
                human = models.save_session({"paste_count": 0}, RESULT)
                robot = models.save_session({"paste_count": 4}, RESULT)
                self.assertEqual(models.add_to_dataset(human, 1, "p01"), "saved")
                self.assertEqual(models.add_to_dataset(human, 1, "p01"), "duplicate")
                self.assertEqual(models.add_to_dataset(robot, 0, "bot_test"), "saved")
            self.assertEqual(json.loads(paths[1].read_text()),
                             {"label": 1, "source": "p01", "features": {"paste_count": 0}})
            self.assertEqual(json.loads(paths[0].read_text())["source"], "bot_test")


if __name__ == "__main__":
    unittest.main()

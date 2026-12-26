"""Offline checks. No live GitHub requests or Discord messages."""
import copy
import hashlib
import json
import os
import unittest
from unittest.mock import patch
import watch as w


def project():
    return {"name": "Demo_Project", "branches": {"main": "1"*40, "dev": "2"*40},
            "releases": {"5": ["v1.0", False]}}


class Alerts(unittest.TestCase):
    def setUp(self):
        self.old = {"123": project()}
        self.current = copy.deepcopy(self.old)
        self.p = self.current["123"]
        self.live = {"version": 1, "projects": self.old}
        self.sent = []
        self.receipt = {"channel_id": "8", "id": "9", "mention_everyone": True}

    def fake_write(self, sha, state):
        self.live = copy.deepcopy(state)
        return "updated"

    def send(self, path, message, discord):
        self.assertTrue(discord)
        self.assertEqual(path, "?wait=true")
        self.assertIn("pending", self.live)
        self.sent.append(message)
        if isinstance(self.receipt, Exception):
            raise self.receipt
        return self.receipt

    def scan(self, mode="scan"):
        with patch.object(w, "read_state", return_value=("etag", copy.deepcopy(self.live))), \
             patch.object(w, "write_state", self.fake_write), \
             patch.object(w, "verify", return_value="8"), \
             patch.object(w, "projects", return_value=self.current), \
             patch.object(w, "api", self.send), patch("builtins.print"):
            w.run(mode)

    def test_baseline_then_repeat(self):
        self.live = None
        self.scan()
        self.scan()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.live["projects"], self.current)

    def test_any_branch_push_and_release_grouped_once(self):
        self.p["branches"].update({"dev": "3"*40, "feature/new": "b"*40})
        self.p["releases"]["6"] = ["v1.1", False]
        self.scan()
        self.scan()
        self.assertEqual(len(self.sent), 1)
        m = self.sent[0]
        self.assertEqual(m["content"], "@everyone")
        self.assertEqual(m["allowed_mentions"], {"parse": ["everyone"]})
        text = m["embeds"][0]["description"]
        for value in ("dev", "feature/new", "/releases/tag/v1.1", "/commit/bbb"):
            self.assertIn(value, text)
        self.assertNotIn("v1.0", text)

    def test_new_repo_and_empty_repo(self):
        self.current["555"] = dict(name="Empty", releases={}, branches={})
        self.scan()
        self.assertIn("New repository", self.sent[0]["embeds"][0]["description"])
        self.current["555"]["branches"]["test"] = "4"*40
        self.scan()
        self.assertEqual(len(self.sent), 2)

    def test_release_only_and_preview(self):
        self.p["releases"]["7"] = ["v2-beta", True]
        self.scan("preview")
        self.assertEqual(self.sent, [])
        self.assertEqual(self.live["projects"], self.old)
        self.scan()
        self.assertIn("Pre-release", str(self.sent))

    def test_rename_delete_edit_silent(self):
        self.p["name"] = "Renamed"
        del self.p["branches"]["main"]
        self.p["releases"]["5"] = ["retagged", False]
        self.scan()
        del self.current["123"]
        self.scan()
        self.assertFalse(self.sent)

    def test_wrong_channel_rejected(self):
        target = hashlib.sha256(b"33/88").hexdigest()
        with patch.object(w, "TARGET", target), patch.object(w, "api", return_value={
                "type": 1, "guild_id": "33", "channel_id": "87"}):
            with self.assertRaises(w.Stop):
                w.verify()

    def test_malicious_input_and_length(self):
        self.p["branches"]["fix/@everyone]<@123>"] = "a"*40
        self.p["releases"]["9"] = ["aaa)@here", False]
        m = w.announcement(w.changes(self.old, self.current)*100)
        self.assertEqual(json.dumps(m).count("@everyone"), 1)
        self.assertNotIn("@here", json.dumps(m))
        self.assertLessEqual(len(m["embeds"][0]["description"]), 4096)

    def test_public_only_skip_self_and_drafts(self):
        base = {"private": False, "visibility": "public", "owner": {"login": w.OWNER},
                "name": "Demo", "id": 123}
        def data(path):
            if path.startswith("/users/"):
                return [base, dict(base, id=9, private=True), dict(base, id=8, owner={"login":"other"}),
                        dict(base, id=7, name="RTZ-Discord-Alerts")]
            if path.endswith("/branches"):
                return [{"name": "work", "commit": {"sha": "3"*40}}]
            return [dict(id=3, draft=True), dict(id=4, draft=False, published_at=None)]
        with patch.object(w, "pages", data):
            projects = w.projects()
            self.assertEqual(list(projects), ["123"])
            self.assertFalse(projects["123"]["releases"])
            self.assertIn("work", projects["123"]["branches"])

    def test_pagination(self):
        with patch.object(w, "api", side_effect=[list(range(100)), [100]]):
            self.assertEqual(len(list(w.pages("/example"))), 101)

    def test_rejection_rolls_back(self):
        self.p["branches"]["main"] = "f"*40
        self.receipt = w.Refused("rate limit")
        with self.assertRaises(w.Refused):
            self.scan()
        self.assertNotIn("pending", self.live)
        self.assertEqual(self.live["projects"], self.old)

    def test_uncertain_delivery_no_repeat_and_accept(self):
        self.p["branches"]["main"] = "d"*40
        self.receipt = w.Stop("timeout")
        for _ in range(2):
            with self.assertRaises(w.Stop):
                self.scan()
        self.scan("accept")
        self.scan()
        self.assertEqual(len(self.sent), 1)

    def test_manual_retry(self):
        self.p["branches"]["main"] = "f"*40
        receipt = self.receipt
        self.receipt = w.Stop("timeout")
        with self.assertRaises(w.Stop):
            self.scan()
        self.scan("retry")
        self.receipt = receipt
        self.scan()
        self.assertEqual(len(self.sent), 2)

    def test_webhook_url_validation(self):
        with patch.dict(os.environ, DISCORD_WEBHOOK="https://example.com/bad"), \
             patch.object(w.request, "build_opener") as opener:
            with self.assertRaises(w.Stop):
                w.verify()
            opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()

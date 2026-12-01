"""/update: fixed branch, tests before restart, rollback, first owner only. Uses real throwaway git repos."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

os.environ["TV_BUTLER_HOME"] = tempfile.mkdtemp(prefix="tvb-test-")
os.environ["TV_BUTLER_CONF"] = tempfile.mkdtemp(prefix="tvb-conf-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "butler"))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

import telegram_bot as bot  # noqa: E402
import update  # noqa: E402

OK_TEST = "import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n"
BAD_TEST = "import unittest\n\nclass T(unittest.TestCase):\n    def test_bad(self):\n        self.assertTrue(False)\n"


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Repos:
    """origin (bare) + a seeding clone + the box's clone, all on branch 'stable'."""

    def __init__(self):
        base = tempfile.mkdtemp(prefix="tvb-git-")
        self.origin, self.seed, self.box = (os.path.join(base, n) for n in ("origin.git", "seed", "box"))
        git(base, "init", "-q", "--bare", "-b", "stable", self.origin)
        git(base, "clone", "-q", self.origin, self.seed)
        for k, v in (("user.email", "t@t"), ("user.name", "t")):
            git(self.seed, "config", k, v)
        self.commit({"tests/test_ok.py": OK_TEST, "install.sh": "echo 1\n", "README.md": "v1\n"}, "v1")
        git(base, "clone", "-q", "-b", "stable", self.origin, self.box)

    def commit(self, files, msg):
        for path, text in files.items():
            full = os.path.join(self.seed, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as f:
                f.write(text)
        git(self.seed, "add", "-A")
        git(self.seed, "commit", "-q", "-m", msg)
        git(self.seed, "push", "-q", "origin", "HEAD:stable")
        return git(self.seed, "rev-parse", "HEAD")

    def head(self):
        return git(self.box, "rev-parse", "HEAD")


class RunUpdateTests(unittest.TestCase):
    def setUp(self):
        self.r = Repos()
        self.notes, self.restarts = [], []

    def update(self):
        return update.run_update(self.r.box, "stable", self.notes.append, restart=self.restarts.append)

    def test_new_commit_tested_then_restart(self):
        new = self.r.commit({"README.md": "v2\n"}, "v2")
        self.assertTrue(self.update())
        self.assertEqual(self.r.head(), new)
        self.assertEqual(len(self.restarts), 1)
        self.assertIn(new[:7], self.restarts[0])
        self.assertNotIn("install.sh", self.restarts[0])

    def test_failing_tests_roll_back(self):
        old = self.r.head()
        self.r.commit({"tests/test_bad.py": BAD_TEST}, "broken")
        self.assertFalse(self.update())
        self.assertEqual(self.r.head(), old)
        self.assertEqual(self.restarts, [])
        self.assertIn("rolled back", self.notes[-1])
        self.assertEqual(git(self.r.box, "rev-parse", "--abbrev-ref", "HEAD"), "stable")

    def test_local_changes_refuse(self):
        old = self.r.head()
        self.r.commit({"README.md": "v2\n"}, "v2")
        with open(os.path.join(self.r.box, "README.md"), "w") as f:
            f.write("edited on the box\n")
        self.assertFalse(self.update())
        self.assertEqual(self.r.head(), old)
        self.assertIn("local changes", self.notes[-1])
        self.assertEqual(self.restarts, [])

    def test_untracked_files_do_not_block(self):  # config.json, models, logs live untracked/ignored
        with open(os.path.join(self.r.box, "config.json"), "w") as f:
            f.write("{}")
        self.r.commit({"README.md": "v2\n"}, "v2")
        self.assertTrue(self.update())
        self.assertTrue(os.path.exists(os.path.join(self.r.box, "config.json")))

    def test_installer_change_is_mentioned(self):
        self.r.commit({"install.sh": "echo 2\n"}, "installer")
        self.assertTrue(self.update())
        self.assertIn("run install.sh", self.restarts[0])

    def test_already_up_to_date(self):
        self.assertFalse(self.update())
        self.assertIn("up to date", self.notes[-1])
        self.assertEqual(self.restarts, [])

    def test_missing_branch(self):
        self.assertFalse(update.run_update(self.r.box, "nope", self.notes.append, restart=self.restarts.append))
        self.assertIn("could not fetch", self.notes[-1])

    def test_second_update_while_running_refused(self):
        lock = os.path.join(self.r.box, "run", "update.lock")
        os.makedirs(os.path.dirname(lock), exist_ok=True)
        with open(lock, "w") as f:
            f.write(str(os.getpid()))  # a live process holds it
        self.r.commit({"README.md": "v2\n"}, "v2")
        self.assertFalse(self.update())
        self.assertIn("already running", self.notes[-1])

    def test_stale_lock_ignored(self):
        lock = os.path.join(self.r.box, "run", "update.lock")
        os.makedirs(os.path.dirname(lock), exist_ok=True)
        with open(lock, "w") as f:
            f.write("999999999")
        self.r.commit({"README.md": "v2\n"}, "v2")
        self.assertTrue(self.update())
        self.assertFalse(os.path.exists(lock))

    def test_remote_head_and_target_branch(self):
        new = self.r.commit({"README.md": "v2\n"}, "v2")
        self.assertEqual(update.remote_head(self.r.box, "stable"), new)
        self.assertEqual(update.remote_head(self.r.box, "nope"), "")
        self.assertEqual(update.target_branch({"update_branch": ""}, self.r.box), "stable")
        self.assertEqual(update.target_branch({"update_branch": "main"}, self.r.box), "main")
        self.assertEqual(update.target_branch({"update_branch": "-x; rm"}, self.r.box), "stable")  # not a branch name


class RemoteHeadTimeoutTests(unittest.TestCase):
    def test_remote_head_gives_up_quickly(self):
        """The bot waits for this in its message loop: a dead network must not freeze it for minutes."""
        seen = []

        def fake_run(args, **kw):
            seen.append(kw.get("timeout"))
            raise subprocess.TimeoutExpired(args, kw.get("timeout"))
        with mock.patch.object(update.subprocess, "run", fake_run):
            self.assertEqual(update.remote_head("/tmp", "stable"), "")
        self.assertTrue(seen and seen[0] <= 30, seen)


class BotUpdateTests(unittest.TestCase):
    FIRST, SECOND = "111111111", "222222222"
    OWNERS = (FIRST, SECOND)

    def test_second_owner_refused(self):
        self.assertEqual(bot.handle("/update", self.SECOND, self.OWNERS), "Only the first owner can update the butler.")

    def test_up_to_date(self):
        with mock.patch.object(bot.update, "target_branch", lambda cfg, root: "stable"), \
                mock.patch.object(bot.update, "remote_head", lambda root, b: "a" * 40), \
                mock.patch.object(bot.update, "local_head", lambda root: "a" * 40):
            self.assertEqual(bot.handle("/update", self.FIRST, self.OWNERS), "Already up to date: stable @ aaaaaaa.")

    def test_asks_before_updating(self):
        with mock.patch.object(bot.update, "target_branch", lambda cfg, root: "stable"), \
                mock.patch.object(bot.update, "remote_head", lambda root, b: "b" * 40), \
                mock.patch.object(bot.update, "local_head", lambda root: "a" * 40):
            kind, text = bot.handle("/update", self.FIRST, self.OWNERS)
        self.assertEqual(kind, "update_ask")
        self.assertIn("stable", text)
        self.assertIn("aaaaaaa", text)
        self.assertIn("bbbbbbb", text)

    def test_unreachable_branch(self):
        with mock.patch.object(bot.update, "target_branch", lambda cfg, root: "stable"), \
                mock.patch.object(bot.update, "remote_head", lambda root, b: ""), \
                mock.patch.object(bot.update, "local_head", lambda root: "a" * 40):
            self.assertIn("Could not find branch 'stable'", bot.handle("/update", self.FIRST, self.OWNERS))

    def test_deliver_update_buttons(self):
        calls = []
        with mock.patch.object(bot, "api", lambda m, **p: calls.append((m, p)) or {}):
            bot.deliver(self.FIRST, ("update_ask", "Update?"))
        (m, p), = calls
        data = [b["callback_data"] for row in json.loads(p["reply_markup"])["inline_keyboard"] for b in row]
        self.assertEqual(data, ["up:go", "up:cancel"])

    def press(self, data, who):
        calls, started = [], []
        cb = {"id": "c", "data": data, "from": {"id": int(who)},
              "message": {"message_id": 3, "text": "Update?", "chat": {"id": int(who), "type": "private"}}}
        with mock.patch.object(bot, "api", lambda m, **p: calls.append((m, p)) or {}), \
                mock.patch.object(bot.subprocess, "Popen", lambda args, **kw: started.append((args, kw))):
            bot.on_callback(cb, self.OWNERS)
        return calls, started

    def test_go_from_first_owner_starts_detached_update(self):
        calls, started = self.press("up:go", self.FIRST)
        (args, kw), = started
        self.assertTrue(args[1].endswith(os.path.join("tools", "update.py")))
        self.assertEqual(args[2:], ["--chat", self.FIRST])
        self.assertTrue(kw.get("start_new_session"))
        self.assertTrue(any(m == "editMessageText" and "started" in p["text"] for m, p in calls))

    def test_go_from_second_owner_ignored(self):
        _, started = self.press("up:go", self.SECOND)
        self.assertEqual(started, [])

    def test_cancel(self):
        calls, started = self.press("up:cancel", self.FIRST)
        self.assertEqual(started, [])
        self.assertTrue(any(m == "editMessageText" and "cancelled" in p["text"] for m, p in calls))

    def test_note_after_restart_sent_once(self):
        root = tempfile.mkdtemp(prefix="tvb-root-")
        os.makedirs(os.path.join(root, "run"))
        path = os.path.join(root, "run", "update_done.json")
        with open(path, "w") as f:
            json.dump({"chat": self.FIRST, "text": "Back online on stable @ bbbbbbb."}, f)
        calls = []
        with mock.patch.object(bot, "api", lambda m, **p: calls.append((m, p)) or {}):
            bot.deliver_update_note(root)
            bot.deliver_update_note(root)
        self.assertEqual(calls, [("sendMessage", {"chat_id": self.FIRST, "text": "Back online on stable @ bbbbbbb."})])
        self.assertFalse(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()

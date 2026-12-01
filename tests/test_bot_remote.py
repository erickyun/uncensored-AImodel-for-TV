"""Telegram /remote keyboard and /screenshot: owners only, private chats only, whitelisted keys."""
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ["TV_BUTLER_HOME"] = tempfile.mkdtemp(prefix="tvb-test-")
os.environ["TV_BUTLER_CONF"] = tempfile.mkdtemp(prefix="tvb-conf-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "butler"))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

import butler  # noqa: E402
import telegram_bot as bot  # noqa: E402

OWNER = "111111111"
OWNERS = (OWNER,)
PNG = b"\x89PNG\r\n\x1a\nimage"


def callback(data, from_id=OWNER, chat_id=OWNER, chat_type="private"):
    return {"id": "cb1", "data": data, "from": {"id": int(from_id)},
            "message": {"message_id": 7, "text": "Remote", "chat": {"id": int(chat_id), "type": chat_type}}}


class Recorder:
    def __init__(self):
        self.api, self.remote, self.photos = [], [], []

    def patches(self, shot=PNG):
        return [mock.patch.object(bot, "api", lambda method, **p: self.api.append((method, p)) or {}),
                mock.patch.object(bot, "butler_remote", lambda cmd: self.remote.append(cmd) or f"done {cmd}"),
                mock.patch.object(bot, "butler_screenshot", lambda: shot),
                mock.patch.object(bot, "send_photo", lambda chat, png, caption="": self.photos.append((chat, png)))]


def run(rec, fn, *args, shot=PNG):
    ps = rec.patches(shot)
    for p in ps:
        p.start()
    try:
        return fn(*args)
    finally:
        for p in ps:
            p.stop()


class KeyboardTests(unittest.TestCase):
    def test_keyboard_has_exactly_the_remote_keys(self):
        kb = bot.remote_keyboard()
        data = [b["callback_data"] for row in kb["inline_keyboard"] for b in row]
        self.assertEqual(sorted(data), sorted(["rc:" + c for c in butler.REMOTE_CMDS] + ["rc:screenshot", "rc:close"]))
        self.assertEqual([len(r) for r in kb["inline_keyboard"]], [3, 3, 3, 2, 1])
        self.assertEqual(kb["inline_keyboard"][-1][0]["callback_data"], "rc:close")
        for row in kb["inline_keyboard"]:
            for b in row:
                self.assertTrue(b["text"].strip())
                self.assertLessEqual(len(b["callback_data"].encode()), 64)  # Telegram limit


class CallbackTests(unittest.TestCase):
    def test_owner_key_press_runs_and_pops_up_result(self):
        rec = Recorder()
        run(rec, bot.on_callback, callback("rc:vol_up"), OWNERS)
        self.assertEqual(rec.remote, ["vol_up"])
        answers = [p for m, p in rec.api if m == "answerCallbackQuery"]
        self.assertEqual(answers, [{"callback_query_id": "cb1", "text": "done vol_up"}])
        self.assertFalse(any(m == "sendMessage" for m, _ in rec.api))  # no chat spam

    def test_stranger_key_press_ignored(self):
        rec = Recorder()
        run(rec, bot.on_callback, callback("rc:tv_off", from_id="999999999", chat_id="999999999"), OWNERS)
        self.assertEqual(rec.remote, [])
        self.assertEqual([m for m, _ in rec.api], ["answerCallbackQuery"])

    def test_group_key_press_ignored(self):
        rec = Recorder()
        run(rec, bot.on_callback, callback("rc:tv_off", chat_id="-100123456", chat_type="supergroup"), OWNERS)
        self.assertEqual(rec.remote, [])

    def test_unknown_key_not_sent_to_butler(self):
        rec = Recorder()
        run(rec, bot.on_callback, callback("rc:open_url"), OWNERS)
        self.assertEqual(rec.remote, [])

    def test_close_deletes_the_remote(self):
        rec = Recorder()
        run(rec, bot.on_callback, callback("rc:close"), OWNERS)
        self.assertIn(("deleteMessage", {"chat_id": OWNER, "message_id": 7}), rec.api)
        self.assertEqual(rec.remote, [])  # nothing sent to the butler

    def test_close_falls_back_to_removing_buttons(self):
        calls = []

        def api(method, **p):
            calls.append((method, p))
            if method == "deleteMessage":
                raise OSError("message can't be deleted")  # e.g. older than 48 h
            return {}
        with mock.patch.object(bot, "api", api), mock.patch.object(bot, "butler_remote", lambda c: "x"):
            bot.on_callback(callback("rc:close"), OWNERS)
        edits = [p for m, p in calls if m == "editMessageText"]
        self.assertEqual(edits, [{"chat_id": OWNER, "message_id": 7, "text": "Remote closed. /remote opens it again."}])

    def test_close_from_stranger_ignored(self):
        rec = Recorder()
        run(rec, bot.on_callback, callback("rc:close", from_id="999999999", chat_id="999999999"), OWNERS)
        self.assertFalse(any(m in ("deleteMessage", "editMessageText") for m, _ in rec.api))

    def test_screenshot_button_sends_photo(self):
        rec = Recorder()
        run(rec, bot.on_callback, callback("rc:screenshot"), OWNERS)
        self.assertEqual(rec.photos, [(OWNER, PNG)])

    def test_screenshot_button_failure_message(self):
        rec = Recorder()
        run(rec, bot.on_callback, callback("rc:screenshot"), OWNERS, shot=None)
        self.assertEqual(rec.photos, [])
        self.assertIn(("sendMessage", {"chat_id": OWNER, "text": bot.SCREENSHOT_FAILED}), rec.api)
        self.assertEqual(bot.SCREENSHOT_FAILED, "Could not take a screenshot. Is adb connected? Try /status.")


class CommandTests(unittest.TestCase):
    def test_remote_command(self):
        self.assertEqual(bot.handle("/remote"), ("remote", None))

    def test_screenshot_command(self):
        with mock.patch.object(bot, "butler_screenshot", lambda: PNG):
            self.assertEqual(bot.handle("/screenshot"), ("photo", PNG))

    def test_deliver_keyboard(self):
        rec = Recorder()
        run(rec, bot.deliver, OWNER, ("remote", None))
        (method, p), = rec.api
        self.assertEqual(method, "sendMessage")
        self.assertEqual(json.loads(p["reply_markup"]), bot.remote_keyboard())

    def test_deliver_photo_and_failure(self):
        rec = Recorder()
        run(rec, bot.deliver, OWNER, ("photo", PNG))
        self.assertEqual(rec.photos, [(OWNER, PNG)])
        run(rec, bot.deliver, OWNER, ("photo", None))
        self.assertIn(("sendMessage", {"chat_id": OWNER, "text": bot.SCREENSHOT_FAILED}), rec.api)

    def test_help_mentions_new_commands(self):
        for c in ("/remote", "/screenshot"):
            self.assertIn(c, bot.HELP)


class TransportTests(unittest.TestCase):
    def test_send_photo_multipart(self):
        sent = []

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        with mock.patch.object(bot, "API", "https://api.telegram.org/botX/"), \
                mock.patch.object(bot.urllib.request, "urlopen", lambda req, timeout=0: sent.append(req) or Resp(b'{"ok":true}')):
            bot.send_photo(OWNER, PNG, "TV screen")
        req, = sent
        self.assertTrue(req.full_url.endswith("/sendPhoto"))
        self.assertIn("multipart/form-data; boundary=", req.get_header("Content-type"))
        body = req.data
        self.assertIn(b'name="chat_id"\r\n\r\n' + OWNER.encode(), body)
        self.assertIn(b'name="photo"; filename="screen.png"', body)
        self.assertIn(PNG, body)
        self.assertIn(b'name="caption"\r\n\r\nTV screen', body)

    def test_butler_screenshot_uses_token_and_checks_png(self):
        seen = []

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        for payload, want in ((PNG, PNG), (b"<html>", None)):
            with self.subTest(payload=payload), mock.patch.object(bot, "BUTLER_TOKEN", "tok"), \
                    mock.patch.object(bot.urllib.request, "urlopen", lambda req, timeout=0: seen.append(req) or Resp(payload)):
                self.assertEqual(bot.butler_screenshot(), want)
        self.assertTrue(seen[0].full_url.endswith("/screenshot"))
        self.assertEqual(seen[0].get_header("X-butler-token"), "tok")

    def test_butler_screenshot_error_is_none(self):
        with mock.patch.object(bot.urllib.request, "urlopen", mock.Mock(side_effect=OSError("down"))):
            self.assertIsNone(bot.butler_screenshot())

    def test_butler_remote_posts_cmd_with_token(self):
        seen = []

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        with mock.patch.object(bot, "BUTLER_TOKEN", "tok"), \
                mock.patch.object(bot.urllib.request, "urlopen",
                                  lambda req, timeout=0: seen.append(req) or Resp(b'{"ok": true, "res": "vol up 3"}')):
            self.assertEqual(bot.butler_remote("vol_up"), "vol up 3")
        req, = seen
        self.assertTrue(req.full_url.endswith("/remote"))
        self.assertEqual(json.loads(req.data), {"cmd": "vol_up"})
        self.assertEqual(req.get_header("X-butler-token"), "tok")

    def test_butler_remote_error_text(self):
        with mock.patch.object(bot.urllib.request, "urlopen", mock.Mock(side_effect=OSError("down"))):
            self.assertIn("not answering", bot.butler_remote("home"))


if __name__ == "__main__":
    unittest.main()

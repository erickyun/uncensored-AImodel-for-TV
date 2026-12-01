"""Security hardening: API token + Host check on the HTTP API, Telegram owner check, log rotation."""
import http.client
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

_HOME = tempfile.mkdtemp(prefix="tvb-test-")
os.environ["TV_BUTLER_HOME"] = _HOME  # never read the real ~/tv-butler/config.json
os.environ["TV_BUTLER_CONF"] = tempfile.mkdtemp(prefix="tvb-conf-")  # never the real ~/.config/tv-butler
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "butler"))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

import butler  # noqa: E402
import config  # noqa: E402
import telegram_bot  # noqa: E402

TOKEN = "test-token-123"


class ApiTokenFileTests(unittest.TestCase):
    def test_created_once_private_and_stable(self):
        d = tempfile.mkdtemp(prefix="tvb-tok-")
        old_dir, old_file = config.CONF_DIR, config.API_TOKEN_FILE
        config.CONF_DIR, config.API_TOKEN_FILE = d, os.path.join(d, "api_token")
        try:
            a = config.api_token()
            b = config.api_token()
            self.assertEqual(a, b)
            self.assertGreaterEqual(len(a), 32)
            self.assertEqual(stat.S_IMODE(os.stat(config.API_TOKEN_FILE).st_mode), 0o600)
        finally:
            config.CONF_DIR, config.API_TOKEN_FILE = old_dir, old_file

    def test_defaults_are_safe(self):
        self.assertEqual(config.DEFAULTS["host"], "127.0.0.1")
        self.assertEqual(config.DEFAULTS["telegram_owner_id"], "")
        self.assertFalse(config.DEFAULTS["trace"])


class HttpAuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_token = butler.API_TOKEN
        butler.API_TOKEN = TOKEN
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), butler.H)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        butler.API_TOKEN = cls.old_token

    def req(self, method, path, headers=None, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        r.read()
        c.close()
        return r.status

    def test_ping_open(self):
        self.assertEqual(self.req("GET", "/ping"), 200)

    def test_state_needs_token(self):
        self.assertEqual(self.req("GET", "/state"), 401)
        self.assertEqual(self.req("GET", "/state", {"X-Butler-Token": "wrong"}), 401)

    def test_state_with_token(self):
        self.assertEqual(self.req("GET", "/state", {"X-Butler-Token": TOKEN}), 200)

    def test_say_get_and_post_need_token(self):
        self.assertEqual(self.req("GET", "/say?q=louder"), 401)
        body = json.dumps({"text": "louder"})
        self.assertEqual(self.req("POST", "/say", {"Content-Type": "application/json"}, body), 401)
        self.assertEqual(self.req("POST", "/choose", {"Content-Type": "application/json"}, "{}"), 401)

    def test_set_needs_token(self):
        self.assertEqual(self.req("GET", "/set?kids=1"), 401)
        self.assertFalse(butler.STATE["kids"])

    def test_query_string_token_not_accepted(self):
        self.assertEqual(self.req("GET", f"/state?token={TOKEN}"), 401)

    def test_library_page_open(self):
        self.assertIn(self.req("GET", "/lib/lib.html"), (200, 404))
        self.assertNotEqual(self.req("GET", "/lib/lib.html"), 401)

    def test_dns_rebinding_host_refused(self):
        self.assertEqual(self.req("GET", "/ping", {"Host": "evil.example.com:8099"}), 403)
        self.assertEqual(self.req("GET", "/state", {"Host": "evil.example.com", "X-Butler-Token": TOKEN}), 403)

    def test_empty_token_refuses_everything(self):
        butler.API_TOKEN = ""
        try:
            self.assertEqual(self.req("GET", "/state", {"X-Butler-Token": ""}), 401)
        finally:
            butler.API_TOKEN = TOKEN

    def test_host_ok(self):
        for h, ok in (("127.0.0.1:8099", True), ("localhost:8099", True), ("192.168.1.50", True),
                      ("evil.com", False), ("127.0.0.1.nip.io:8099", False), ("", False), (None, False)):
            with self.subTest(h=h):
                self.assertIs(butler.host_ok(h), ok)


class TelegramOwnerTests(unittest.TestCase):
    OWNER = "123456789"
    OWNERS = ("123456789",)

    def msg(self, from_id, chat_id, chat_type="private"):
        return {"from": {"id": int(from_id)}, "chat": {"id": int(chat_id), "type": chat_type}}

    def test_owner_ids_forms(self):
        ids = config.owner_ids
        self.assertEqual(ids({"telegram_owner_id": "123456789"}), (("123456789",), []))
        self.assertEqual(ids({"telegram_owner_id": 123456789}), (("123456789",), []))
        self.assertEqual(ids({"telegram_owner_id": ["123456789", 987654321]}), (("123456789", "987654321"), []))
        self.assertEqual(ids({"telegram_owner_id": "123456789, 987654321;555666777"})[0],
                         ("123456789", "987654321", "555666777"))
        self.assertEqual(ids({"telegram_owner_id": ["123456789", "123456789"]})[0], ("123456789",))

    def test_owner_ids_empty_or_bad(self):
        ids = config.owner_ids
        self.assertEqual(ids({"telegram_owner_id": ""}), ((), []))
        self.assertEqual(ids({}), ((), []))
        self.assertEqual(ids({"telegram_owner_id": "@me"}), ((), ["@me"]))
        self.assertEqual(ids({"telegram_owner_id": True}), ((), ["True"]))
        # one typo switches the whole list off instead of silently dropping it
        self.assertEqual(ids({"telegram_owner_id": ["123456789", "98765x"]}), ((), ["98765x"]))
        self.assertEqual(ids({"telegram_owner_id": "-100123456789"}), ((), ["-100123456789"]))  # a group id

    def test_only_owner_in_private_chat(self):
        m = self.msg(self.OWNER, self.OWNER)
        self.assertTrue(telegram_bot.from_owner(m, m["chat"], self.OWNERS))

    def test_stranger_refused(self):
        m = self.msg("555", "555")
        self.assertFalse(telegram_bot.from_owner(m, m["chat"], self.OWNERS))

    def test_owner_in_group_refused(self):
        m = self.msg(self.OWNER, "-100123", "supergroup")
        self.assertFalse(telegram_bot.from_owner(m, m["chat"], self.OWNERS))

    def test_stranger_in_group_with_owner_chat_id_refused(self):
        m = self.msg("555", self.OWNER)
        self.assertFalse(telegram_bot.from_owner(m, m["chat"], self.OWNERS))

    def test_no_owner_refuses_all(self):
        m = self.msg(self.OWNER, self.OWNER)
        self.assertFalse(telegram_bot.from_owner(m, m["chat"], ()))

    def test_several_owners_each_in_own_chat(self):
        owners = ("111111111", "222222222")
        for o in owners:
            m = self.msg(o, o)
            self.assertTrue(telegram_bot.from_owner(m, m["chat"], owners), o)
        # owner B writing into owner A's chat id cannot happen in Telegram, but must not pass either
        m = self.msg("222222222", "111111111")
        self.assertFalse(telegram_bot.from_owner(m, m["chat"], owners))
        m = self.msg("333333333", "333333333")
        self.assertFalse(telegram_bot.from_owner(m, m["chat"], owners))

    def run_callback(self, from_id, chat_id, owners):
        calls = []
        old_api, old_choose = telegram_bot.api, telegram_bot.butler_choose
        telegram_bot.api = lambda method, **p: calls.append(method) or {}
        telegram_bot.butler_choose = lambda aid, value: calls.append("choose") or {"reply": "ok"}
        try:
            cb = {"id": "1", "data": "ask:a1:hd", "from": {"id": int(from_id)},
                  "message": {"message_id": 1, "chat": {"id": int(chat_id), "type": "private"}}}
            telegram_bot.on_callback(cb, owners)
        finally:
            telegram_bot.api, telegram_bot.butler_choose = old_api, old_choose
        return calls

    def test_button_press_from_stranger_ignored(self):
        self.assertNotIn("choose", self.run_callback("555", self.OWNER, self.OWNERS))
        self.assertIn("choose", self.run_callback(self.OWNER, self.OWNER, self.OWNERS))

    def test_button_only_for_the_owner_it_was_sent_to(self):
        owners = ("111111111", "222222222")
        self.assertIn("choose", self.run_callback("222222222", "222222222", owners))
        self.assertNotIn("choose", self.run_callback("222222222", "111111111", owners))


class LogRotationTests(unittest.TestCase):
    def test_rotates_past_limit(self):
        d = tempfile.mkdtemp(prefix="tvb-log-")
        old_log, old_max = butler.LOG, butler.LOG_MAX
        butler.LOG, butler.LOG_MAX = os.path.join(d, "butler.log"), 200
        try:
            for i in range(20):
                butler.log(event="say", said="x" * 30, i=i)
            self.assertTrue(os.path.exists(butler.LOG + ".1"))
            self.assertLessEqual(os.path.getsize(butler.LOG), 400)
            self.assertFalse(os.path.exists(butler.LOG + ".2"))
        finally:
            butler.LOG, butler.LOG_MAX = old_log, old_max


if __name__ == "__main__":
    unittest.main()

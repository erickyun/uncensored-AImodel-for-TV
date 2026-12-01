"""Butler endpoints for the Telegram remote: POST /remote (whitelisted keys only) and GET /screenshot."""
import http.client
import json
import os
import sys
import tempfile
import threading
import types
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

os.environ["TV_BUTLER_HOME"] = tempfile.mkdtemp(prefix="tvb-test-")
os.environ["TV_BUTLER_CONF"] = tempfile.mkdtemp(prefix="tvb-conf-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "butler"))

import butler  # noqa: E402
import hands  # noqa: E402

TOKEN = "remote-test-token"
PNG = b"\x89PNG\r\n\x1a\n" + b"pixels"


class RemoteApiTests(unittest.TestCase):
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

    def req(self, method, path, body=None, token=TOKEN):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Butler-Token"] = token
        c.request(method, path, body=body, headers=headers)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, r.getheader("Content-Type"), data

    def remote(self, payload, token=TOKEN):
        calls = []
        with mock.patch.object(butler, "do_action", lambda cmd, arg, lang: calls.append((cmd, arg)) or f"did {cmd}"):
            status, _, data = self.req("POST", "/remote", json.dumps(payload), token)
        return status, data, calls

    def test_remote_runs_whitelisted(self):
        for cmd in butler.REMOTE_CMDS:
            with self.subTest(cmd=cmd):
                status, data, calls = self.remote({"cmd": cmd})
                self.assertEqual(status, 200)
                self.assertEqual(calls, [(cmd, None)])
                self.assertEqual(json.loads(data), {"ok": True, "res": f"did {cmd}"})

    def test_remote_whitelist_is_the_spec_list(self):
        self.assertEqual(set(butler.REMOTE_CMDS), {"vol_up", "vol_down", "mute", "play_pause", "skip_back",
                                                   "skip_fwd", "back", "home", "tv_on", "tv_off"})

    def test_remote_rejects_other_cmds(self):
        for payload in ({"cmd": "reboot"}, {"cmd": "open_url"}, {"cmd": "media"}, {"cmd": ""}, {}, {"cmd": ["home"]}):
            with self.subTest(payload=payload):
                status, data, calls = self.remote(payload)
                self.assertEqual(status, 400)
                self.assertEqual(json.loads(data), {"ok": False, "error": "not allowed"})
                self.assertEqual(calls, [])

    def test_remote_rejects_broken_json(self):
        calls = []
        with mock.patch.object(butler, "do_action", lambda *a: calls.append(a)):
            status, _, _ = self.req("POST", "/remote", "{not json")
        self.assertEqual(status, 400)
        self.assertEqual(calls, [])

    def test_remote_needs_token(self):
        status, _, calls = self.remote({"cmd": "home"}, token=None)
        self.assertEqual(status, 401)
        self.assertEqual(calls, [])

    def test_screenshot_png(self):
        with mock.patch.object(hands, "screenshot_png", lambda: PNG):
            status, ctype, data = self.req("GET", "/screenshot")
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "image/png")
        self.assertEqual(data, PNG)

    def test_screenshot_bad_bytes_502(self):
        for raw in (b"", b"<html>"):
            with self.subTest(raw=raw), mock.patch.object(hands, "screenshot_png", lambda: raw):
                status, _, data = self.req("GET", "/screenshot")
                self.assertEqual(status, 502)
                self.assertEqual(json.loads(data), {"ok": False, "error": "no screenshot"})

    def test_screenshot_needs_token(self):
        with mock.patch.object(hands, "screenshot_png", lambda: PNG):
            status, _, _ = self.req("GET", "/screenshot", token=None)
        self.assertEqual(status, 401)


class ScreenshotPngTests(unittest.TestCase):
    def run_adb(self, out):
        seen = []

        def fake_run(args, **kw):
            seen.append(args)
            return types.SimpleNamespace(stdout=out, returncode=0)
        with mock.patch.object(hands.subprocess, "run", fake_run):
            return hands.screenshot_png(), seen

    def test_returns_png_from_adb(self):
        png, seen = self.run_adb(PNG)
        self.assertEqual(png, PNG)
        self.assertEqual(seen, [["adb", "-s", hands.DEV, "exec-out", "screencap", "-p"]])

    def test_non_png_output_is_empty(self):
        for out in (b"", b"error: device offline", None):
            with self.subTest(out=out):
                self.assertEqual(self.run_adb(out)[0], b"")

    def test_adb_failure_is_empty(self):
        with mock.patch.object(hands.subprocess, "run", mock.Mock(side_effect=OSError("no adb"))):
            self.assertEqual(hands.screenshot_png(), b"")


if __name__ == "__main__":
    unittest.main()

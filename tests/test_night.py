"""Tests for the behaviour ported from the live box: filler, routing, canned lines, ask cancel, YouTube parsing.
No device: hands / adb are mocked."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

_HOME = tempfile.mkdtemp(prefix="tvb-test-")
os.environ["TV_BUTLER_HOME"] = _HOME  # never read the real ~/tv-butler/config.json
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "butler"))

import butler  # noqa: E402
import hands  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.chains = []
        self.saved = dict(butler.STATE)
        patches = [
            mock.patch.object(butler, "save_state", lambda: None),
            mock.patch.object(butler, "show", lambda t: None),
            mock.patch.object(butler, "speak", lambda *a, **k: None),
            mock.patch.object(butler, "online", lambda: True),
            mock.patch.object(butler, "run_chain",
                              lambda acts, lang, said, keep=None: self.chains.append([a["cmd"] for a in acts])),
            mock.patch.object(butler.hands, "installed_apps", lambda: ["com.google.android.youtube.tv", "com.netflix.ninja"]),
            mock.patch.object(butler.hands, "trace", lambda *a: None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: (butler.STATE.clear(), butler.STATE.update(self.saved)))

    def cmds(self, phrase):
        self.chains.clear()
        r = butler.handle(phrase)
        time.sleep(0.05)  # run_chain is started in a thread
        return r, [c for ch in self.chains for c in ch]


class FillerTests(unittest.TestCase):
    def test_head_and_tail(self):
        f = butler.strip_filler
        self.assertEqual(f("Okay, good night"), "good night")
        self.assertEqual(f("ok please turn it up"), "turn it up")
        self.assertEqual(f("louder please"), "louder")
        self.assertEqual(f("Well, play dune"), "play dune")
        self.assertEqual(f("hey. mute"), "mute")

    def test_untouched(self):
        f = butler.strip_filler
        self.assertEqual(f("Now you see me trailer"), "Now you see me trailer")
        self.assertEqual(f("so cold"), "so cold")
        self.assertEqual(f("okay"), "okay")  # never reduces to nothing


class RoutingTests(Base):
    def test_close_app(self):
        for ph in ("close youtube", "close youtubr", "exit", "закрой ютуб"):
            r, cmds = self.cmds(ph)
            self.assertEqual(cmds, ["pause", "home"], ph)
            self.assertIn("Back to your apps", r["reply"])
        r, _ = self.cmds("close youtube")
        self.assertTrue(r["reply"].startswith("YouTube closed."), r["reply"])

    def test_home_any(self):
        for ph in ("open main screen", "home screen", "main menu", "go home", "back to home", "apps list",
                   "главный экран", "домой"):
            r, cmds = self.cmds(ph)
            self.assertEqual(cmds, ["home"], ph)

    def test_terminal(self):
        self.assertEqual(self.cmds("show terminal")[1], ["panel_on"])
        self.assertEqual(self.cmds("hide terminal")[1], ["panel_off"])
        self.assertEqual(self.cmds("close terminal")[1], ["panel_off"])  # terminal rules come before CLOSE_APP

    def test_bare_mute_is_tv_mute(self):
        butler.STATE["voice"] = True
        r, cmds = self.cmds("mute")
        self.assertEqual(cmds, ["mute"])
        self.assertTrue(butler.STATE["voice"])


class VoicePhraseTests(Base):
    def test_off_on(self):
        for ph in ("turn off your voice", "switch your voice off", "mute yourself", "disable the voice"):
            butler.STATE["voice"] = True
            self.assertFalse(butler.handle(ph)["voice"], ph)
            self.assertFalse(butler.STATE["voice"])
        for ph in ("turn on your voice", "turn your voice back on", "unmute yourself", "talk", "speak", "enable voice"):
            butler.STATE["voice"] = False
            self.assertTrue(butler.handle(ph)["voice"], ph)
            self.assertTrue(butler.STATE["voice"])

    def test_say_is_not_voice_on(self):
        butler.STATE["voice"] = False
        r = butler.handle("speak louder please now")
        self.assertNotEqual(r.get("via"), "voice")


class ScriptTests(Base):
    def test_good_night_with_filler(self):
        r, cmds = self.cmds("Okay, good night")
        self.assertEqual(r["via"], "script")
        self.assertEqual(cmds, ["tv_off"])

    def test_good_morning_tv_on(self):
        self.assertEqual(self.cmds("good morning")[1], ["tv_on"])
        self.assertEqual(self.cmds("wake up")[1], ["tv_on"])

    def test_cycles_lines(self):
        butler.SCRIPT_POS.clear()
        a = butler.script_line("who are you")[0]
        b = butler.script_line("Who are you?")[0]
        c = butler.script_line("who are you")[0]
        self.assertNotEqual(a, b)
        self.assertEqual(a, c)

    def test_no_match(self):
        self.assertIsNone(butler.script_line("pause"))

    def test_pick(self):
        butler.SCRIPT_POS.clear()
        self.assertIn("Dune", butler.script_pick("ask_roast", "Dune"))
        self.assertIn("Heat", butler.script_pick("ask_roast", "Heat"))  # default list, title filled in
        self.assertTrue(butler.script_pick("start_lines"))
        self.assertEqual(butler.script_pick("no_such_kind"), "")

    def test_file_reread(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "script.json"), "w", encoding="utf-8") as f:
                json.dump({"triggers": [{"match": ["ping me"], "lines": ["pong"]}]}, f)
            with mock.patch.object(butler, "HERE", d):
                self.assertEqual(butler.script_line("ping me"), ("pong", None))


class AskCancelTests(Base):
    def setUp(self):
        super().setUp()
        butler.PENDING.clear()
        self.addCleanup(butler.PENDING.clear)

    def _pending(self, aid, age=0):
        butler.PENDING[aid] = {"said": "x", "lang": "en", "query": "q", "step": 0, "answers": {},
                               "t": time.time() - age, "ready": mock.Mock(), "done": False}

    def test_cancel_keep(self):
        self._pending("a")
        self._pending("b")
        butler.cancel_pending("b")
        self.assertEqual(list(butler.PENDING), ["b"])
        butler.cancel_pending()
        self.assertEqual(butler.PENDING, {})

    def test_expired_choose(self):
        self.assertEqual(butler.choose("gone", "orig")["reply"], "That question expired. Ask me again.")

    def test_timeout_expires(self):
        self._pending("old", age=200)
        self._pending("new", age=1)
        butler.ask_timeouts()
        self.assertEqual(list(butler.PENDING), ["new"])


class RunChainTests(unittest.TestCase):
    def setUp(self):
        self.ran = []
        patches = [
            mock.patch.object(butler, "do_action", lambda cmd, arg, lang: self.ran.append(cmd) or "ok"),
            mock.patch.object(butler, "log", lambda **k: None),
            mock.patch.object(butler, "cancel_pending", lambda keep=None: self.ran.append(("cancel", keep))),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_instant_only_skips_cancel_and_lock(self):
        butler.WORK.acquire()  # a long YouTube chain is holding the lock
        try:
            butler.run_chain([{"cmd": "panel_on"}, {"cmd": "timer", "arg": 5}], "en", "x")
        finally:
            butler.WORK.release()
        self.assertEqual(self.ran, ["timer", "panel_on"])  # ran at once, nobody cancelled

    def test_real_action_cancels_except_keep(self):
        butler.run_chain([{"cmd": "mute"}, {"cmd": "timer", "arg": 5}], "en", "x", keep="abc")
        self.assertEqual(self.ran, [("cancel", "abc"), "timer", "mute"])


class YouTubeParseTests(unittest.TestCase):
    def page(self, data):
        return "<html><script>var ytInitialData = " + json.dumps(data) + ";</script></html>"

    def test_skips_ads_shorts_shelves(self):
        data = {"contents": [
            {"adSlotRenderer": {"videoRenderer": {"videoId": "AAAAAAAAAAA", "title": {"runs": [{"text": "AD"}]}}}},
            {"promotedVideoRenderer": {"videoId": "BBBBBBBBBBB"}},
            {"reelShelfRenderer": {"items": [{"videoRenderer": {"videoId": "CCCCCCCCCCC"}}]}},
            {"shelfRenderer": {"content": {"videoRenderer": {"videoId": "DDDDDDDDDDD"}}}},
            {"videoRenderer": {"videoId": "bad", "title": {"runs": [{"text": "short id"}]}}},
            {"videoRenderer": {"videoId": "REALvideo_1", "title": {"runs": [{"text": "Dune "}, {"text": "Trailer"}]}}},
            {"videoRenderer": {"videoId": "SECONDvid_2", "title": {"runs": [{"text": "second"}]}}},
        ]}
        self.assertEqual(hands.parse_yt_results(self.page(data)), ("REALvideo_1", "Dune Trailer"))

    def test_lockup_view_model(self):
        data = {"a": [{"lockupViewModel": {"contentType": "LOCKUP_CONTENT_TYPE_VIDEO", "contentId": "LOCKUPvid_1",
                                           "metadata": {"lockupMetadataViewModel": {"title": {"content": "New style"}}}}}]}
        self.assertEqual(hands.parse_yt_results(self.page(data)), ("LOCKUPvid_1", "New style"))

    def test_no_data(self):
        self.assertIsNone(hands.parse_yt_results("<html>nothing</html>"))
        self.assertIsNone(hands.parse_yt_results(self.page({"x": []})))

    def test_first_video_fetch_uses_consent_cookie(self):
        html = self.page({"v": {"videoRenderer": {"videoId": "REALvideo_1", "title": {"runs": [{"text": "t"}]}}}})
        seen = {}

        class Resp:
            def read(self):
                return html.encode()

        def fake_open(req, timeout=0):
            seen["cookie"] = req.get_header("Cookie")
            seen["url"] = req.full_url
            return Resp()

        with mock.patch.object(hands.urllib.request, "urlopen", fake_open), mock.patch.object(hands, "trace", lambda *a: None):
            self.assertEqual(hands.yt_first_video("dune trailer"), ("REALvideo_1", "t"))
        self.assertEqual(seen["cookie"], "SOCS=CAI")
        self.assertIn("search_query=dune+trailer", seen["url"])


class HandsTests(unittest.TestCase):
    def test_panel_on_taps_left_of_panel(self):
        cmds = []
        with mock.patch.object(hands, "sh", lambda c, timeout=30: cmds.append(c) or ""), \
                mock.patch.object(hands, "key", lambda *k: cmds.append(k)), \
                mock.patch.object(hands.time, "sleep", lambda s: None), \
                mock.patch.dict(hands.CFG, {"panel": {"x": 1344, "y": 0, "w": 576, "h": 1080}}):
            hands.panel_on()
        self.assertIn("am start -n com.termux.window/.TermuxFloatActivity", cmds)
        self.assertIn("input tap 1340 1079", cmds)

    def test_panel_off(self):
        cmds = []
        with mock.patch.object(hands, "sh", lambda c, timeout=30: cmds.append(c) or ""):
            hands.panel_off()
        self.assertEqual(cmds, ["am force-stop com.termux.window"])

    def test_leave_player_only_when_youtube_playing(self):
        keys = []
        with mock.patch.object(hands, "key", lambda *k: keys.append(k)), mock.patch.object(hands.time, "sleep", lambda s: None):
            for pkg in ("com.google.android.youtube.tv", "org.smarttube.stable"):
                with mock.patch.object(hands, "focus", lambda: pkg), mock.patch.object(hands, "playback", lambda: (3, 5000)):
                    hands.leave_yt_player()
                self.assertEqual(keys, [("KEYCODE_MEDIA_PAUSE",), ("KEYCODE_BACK",)], pkg)
                keys.clear()
            with mock.patch.object(hands, "focus", lambda: "other"), mock.patch.object(hands, "playback", lambda: (3, 5000)):
                hands.leave_yt_player()
            self.assertEqual(keys, [])

    def test_trace_writes_and_truncates(self):
        path = os.path.join(_HOME, "logs", "trace.log")
        with mock.patch.object(hands, "TRACE", path), mock.patch.object(hands, "TRACE_MAX", 100), \
                mock.patch.dict(hands.CFG, {"trace": True}):  # off by default, the panel turns it on
            hands.trace("one", "two\nthree")
            txt = open(path, encoding="utf-8").read()
            self.assertEqual(len(txt.splitlines()), 3)
            self.assertRegex(txt.splitlines()[0], r"^\d\d:\d\d:\d\d one$")
            hands.trace("x" * 200)
            hands.trace("after")
            self.assertEqual(len(open(path, encoding="utf-8").read().splitlines()), 1)

    def test_trace_off_by_default_writes_nothing(self):
        path = os.path.join(_HOME, "logs", "trace-off.log")
        with mock.patch.object(hands, "TRACE", path), mock.patch.dict(hands.CFG, {"trace": False}):
            hands.trace("secret command")
        self.assertFalse(os.path.exists(path))

    def test_adb_traces_each_keyevent(self):
        lines = []
        fake = mock.Mock(stdout="", stderr="")
        with mock.patch.object(hands, "trace", lambda *l: lines.extend(l)), \
                mock.patch.object(hands.subprocess, "run", lambda *a, **k: fake):
            hands.key("KEYCODE_A", "KEYCODE_B")
        self.assertEqual(lines, ["$ input keyevent KEYCODE_A", "$ input keyevent KEYCODE_B"])

    def test_default_serial(self):
        self.assertEqual(butler.CFG["adb_serial"], "127.0.0.1:5555")


class QueryTests(unittest.TestCase):
    def test_clean_title(self):
        self.assertEqual(butler.clean_title("put the trailer of movie mob land"), ("mob land", True))
        self.assertEqual(butler.search_query("mob land trailer"), "mob land trailer")
        self.assertEqual(butler.search_query("play the movie Dune"), "dune trailer")
        self.assertEqual(butler.display_title("the trailer of movie mob land"), "mob land")


if __name__ == "__main__":
    unittest.main()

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

REAL_SLEEP = time.sleep


def wait_done(aid, calls, n, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if aid not in butler.PENDING and len(calls) >= n:
            return True
        REAL_SLEEP(0.02)
    return False


class VoiceTests(unittest.TestCase):
    def setUp(self):
        self.spoken = []
        self.saved = dict(butler.STATE)
        patches = [
            mock.patch.object(butler, "save_state", lambda: None),
            mock.patch.object(butler, "show", lambda t: None),
            mock.patch.object(butler, "HAS_TTS", True),
            mock.patch.object(butler.SAY_Q, "put", lambda item: self.spoken.append(item)),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        butler.STATE.clear()
        butler.STATE.update(self.saved)

    def test_voice_off_on(self):
        r = butler.handle("молчи")
        self.assertFalse(butler.STATE["voice"])
        self.assertFalse(r["voice"])
        self.assertEqual(self.spoken, [])  # banner only
        r = butler.handle("voice on")
        self.assertTrue(butler.STATE["voice"])
        self.assertTrue(r["voice"])
        self.assertEqual(len(self.spoken), 1)  # confirmation is spoken

    def test_say_forces_voice(self):
        butler.handle("be quiet")
        self.assertFalse(butler.STATE["voice"])
        butler.handle("say dinner is ready")
        self.assertEqual(len(self.spoken), 1)
        self.assertFalse(butler.STATE["voice"])  # "say" does not turn the voice back on

    def test_no_force_without_say(self):
        butler.handle("be quiet")
        butler.handle("louder")
        self.assertEqual(self.spoken, [])


class AskFlowTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        c = self.calls
        patches = [
            mock.patch.object(butler, "online", lambda: True),
            mock.patch.object(butler, "save_state", lambda: None),
            mock.patch.object(butler, "speak", lambda *a, **k: None),
            mock.patch.object(butler, "run_chain", lambda *a, **k: None),
            mock.patch.object(butler.hands, "yt_prepare", lambda q: c.append(("prepare", q)) or "ok"),
            mock.patch.object(butler.hands, "yt_more", lambda t: c.append(("more", t)) or "ok"),
            mock.patch.object(butler.hands, "yt_play", lambda q, t0=None: c.append(("play", q)) or "ok"),
            mock.patch.object(butler.hands, "captions", lambda: c.append(("captions",)) or "ok"),
            mock.patch.object(butler.time, "sleep", lambda s: None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.saved = dict(butler.STATE)
        butler.STATE["kids"] = False
        butler.STATE["ask_settings"] = True
        self.addCleanup(lambda: (butler.STATE.clear(), butler.STATE.update(self.saved)))

    def test_full_flow_ru_4k(self):
        r = butler.handle("включи Дюну", chat="telegram")
        ask = r["ask"]
        self.assertEqual((ask["step"], ask["of"]), (1, 3))
        aid = ask["id"]
        r = butler.choose(aid, "ru")
        self.assertEqual(r["ask"]["step"], 2)
        r = butler.choose(aid, "4k")
        self.assertEqual(r["ask"]["step"], 3)
        r = butler.choose(aid, "off")
        self.assertTrue(r["done"])
        self.assertTrue(wait_done(aid, self.calls, 3), self.calls)
        self.assertEqual(self.calls, [("prepare", "dune trailer"), ("more", " russian dub 4k"),
                                      ("play", "дюна трейлер на русском 4k")])

    def test_original_hd_subs_on(self):
        aid = butler.handle("включи Дюну", chat="telegram")["ask"]["id"]
        for v in ("orig", "hd", "on"):
            r = butler.choose(aid, v)
        self.assertTrue(r["done"])
        self.assertTrue(wait_done(aid, self.calls, 3), self.calls)
        self.assertEqual(self.calls, [("prepare", "dune trailer"), ("play", "dune trailer"), ("captions",)])

    def test_unknown_option_and_expired(self):
        aid = butler.handle("включи Дюну", chat="telegram")["ask"]["id"]
        self.assertEqual(butler.choose(aid, "nope")["reply"], "Unknown option.")
        self.assertIn("expired", butler.choose("missing", "orig")["reply"])
        butler.PENDING[aid]["ready"].wait(2)
        butler.PENDING.pop(aid, None)

    def test_timeout_expires_without_playing(self):
        aid = butler.handle("включи Дюну", chat="telegram")["ask"]["id"]
        butler.PENDING[aid]["ready"].wait(2)
        butler.PENDING[aid]["t"] -= 200
        butler.ask_timeouts()
        self.assertNotIn(aid, butler.PENDING)
        self.assertEqual([c for c in self.calls if c[0] != "prepare"], [])  # nothing played
        self.assertIn("expired", butler.choose(aid, "orig")["reply"])

    def test_no_ask_outside_telegram(self):
        r = butler.handle("включи Дюну")
        self.assertNotIn("ask", r)
        self.assertEqual(butler.PENDING, {})

    def test_no_ask_when_disabled_or_kids(self):
        butler.STATE["ask_settings"] = False
        self.assertNotIn("ask", butler.handle("включи Дюну", chat="telegram"))
        butler.STATE["ask_settings"] = True
        butler.STATE["kids"] = True
        self.assertNotIn("ask", butler.handle("включи Дюну", chat="telegram"))


if __name__ == "__main__":
    unittest.main()

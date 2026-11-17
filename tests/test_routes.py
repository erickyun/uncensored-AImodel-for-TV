import os
import sys
import tempfile
import unittest

_HOME = tempfile.mkdtemp(prefix="tvb-test-")
os.environ["TV_BUTLER_HOME"] = _HOME  # never read the real ~/tv-butler/config.json
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "butler"))

import brain  # noqa: E402
import butler  # noqa: E402

PHRASES = os.path.join(HERE, "phrases_basic.txt")
CHAT = {"CHAT_CAN", "CHAT_TIME", "CHAT_TIMER"}


def load_phrases():
    out = []
    with open(PHRASES, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if line.strip() and not line.startswith("#") and "|" in line:
                exp, phrase = line.split("|", 1)
                out.append((exp.strip(), phrase))
    return out


class FakeApps:
    def __init__(self, pkgs):
        self.pkgs = pkgs
        self.old = None

    def __enter__(self):
        self.old = butler.hands.installed_apps
        butler.hands.installed_apps = lambda: list(self.pkgs)

    def __exit__(self, *a):
        butler.hands.installed_apps = self.old


class PhraseTests(unittest.TestCase):
    def test_phrases_file_size(self):
        self.assertEqual(len(load_phrases()), 80)

    def test_phrases(self):
        with FakeApps(["com.google.android.youtube.tv", "com.termux", "com.megogo.application", "tv.twitch.android.app"]):
            for exp, s in load_phrases():
                with self.subTest(phrase=s, expected=exp):
                    p = butler.pre_route(s)
                    if exp in CHAT:
                        self.assertIsNotNone(p)
                        self.assertEqual(p[0], [])
                        self.assertTrue(p[1])
                        continue
                    acts = p[0] if p is not None else brain.parse(s)["actions"]
                    self.assertTrue(acts, "no actions")
                    self.assertEqual(acts[0]["cmd"], exp)


class SearchQueryTests(unittest.TestCase):
    def test_keeps_real_titles(self):
        self.assertEqual(butler.search_query("песню мать императрица"), "мать императрица")
        self.assertEqual(butler.search_query("клип rammstein du hast"), "rammstein du hast")

    def test_generic_requests(self):
        self.assertEqual(butler.search_query("музыку"), "music")
        self.assertEqual(butler.search_query("что-нибудь страшное"), "horror movie trailer")

    def test_movie_trailer(self):
        self.assertEqual(butler.search_query("Dune"), "dune trailer")


class LinkTests(unittest.TestCase):
    def test_youtube_link(self):
        acts, rep = butler.pre_route("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(acts[0]["cmd"], "open_url")
        self.assertEqual(rep, "Playing your link on YouTube.")

    def test_other_link(self):
        acts, rep = butler.pre_route("открой https://example.com")
        self.assertEqual(acts[0]["cmd"], "open_url")
        self.assertIn("in the browser", rep)


class AppTests(unittest.TestCase):
    def test_netflix_missing(self):
        with FakeApps(["com.google.android.youtube.tv", "com.termux"]):
            acts, rep = butler.pre_route("открой Netflix")
        self.assertEqual(acts, [])
        self.assertIn("don't see", rep)

    def test_netflix_installed(self):
        with FakeApps(["com.netflix.ninja", "com.termux"]):
            acts, rep = butler.pre_route("открой Netflix")
        self.assertEqual(acts[0]["cmd"], "open_app")
        self.assertEqual(acts[0]["arg"], "com.netflix.ninja")


class MiscTests(unittest.TestCase):
    def test_say(self):
        self.assertEqual(butler.pre_route("скажи Настя Лошарик голосом"), ([], "Настя Лошарик"))

    def test_translit(self):
        self.assertEqual(butler.translit("Настя Лошарик"), "Nastya Losharik")

    def test_lan_ip(self):
        for ip, ok in [("192.168.1.5", True), ("10.0.0.2", True), ("172.16.0.1", True),
                       ("172.32.0.1", False), ("8.8.8.8", False)]:
            with self.subTest(ip=ip):
                self.assertIs(butler.lan_ip(ip), ok)


if __name__ == "__main__":
    unittest.main()

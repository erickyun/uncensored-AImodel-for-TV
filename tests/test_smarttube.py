"""YouTube app choice: official YouTube for Android TV or SmartTube (any build), driven the same way."""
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
import detect  # noqa: E402
import hands  # noqa: E402

OFFICIAL = "com.google.android.youtube.tv"
SMARTTUBES = ["org.smarttube.stable", "org.smarttube.beta", "app.smarttube.fdroid",
              "com.liskovsoft.smarttubetv", "com.liskovsoft.smarttubetv.beta"]


def apps(*pkgs):
    return mock.patch.object(hands, "installed_apps", lambda: list(pkgs) + ["com.termux"])


class PickTests(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(hands.CFG, {"youtube_app": ""})
        p.start()
        self.addCleanup(p.stop)

    def test_official_only(self):
        with apps(OFFICIAL):
            self.assertEqual(hands.yt_pkg(), OFFICIAL)
            self.assertFalse(hands.is_smarttube())

    def test_every_smarttube_build(self):
        for pkg in SMARTTUBES:
            with self.subTest(pkg=pkg), apps(pkg):
                self.assertEqual(hands.yt_pkg(), pkg)
                self.assertTrue(hands.is_smarttube())

    def test_smarttube_preferred_when_both(self):
        with apps(OFFICIAL, "org.smarttube.beta"):
            self.assertEqual(hands.yt_pkg(), "org.smarttube.beta")

    def test_config_override(self):
        with apps(OFFICIAL, "org.smarttube.beta"), mock.patch.dict(hands.CFG, {"youtube_app": OFFICIAL}):
            self.assertEqual(hands.yt_pkg(), OFFICIAL)

    def test_config_override_rejects_shell_characters(self):
        with apps(OFFICIAL), mock.patch.dict(hands.CFG, {"youtube_app": "x; reboot"}):
            self.assertEqual(hands.yt_pkg(), OFFICIAL)

    def test_nothing_installed_falls_back_to_official(self):
        with apps():
            self.assertEqual(hands.yt_pkg(), OFFICIAL)


class DriveTests(unittest.TestCase):
    def run_with(self, pkg, fn, *args):
        cmds, keys = [], []
        with apps(pkg), mock.patch.dict(hands.CFG, {"youtube_app": ""}), \
                mock.patch.object(hands, "sh", lambda c, timeout=30: cmds.append(c) or ""), \
                mock.patch.object(hands, "key", lambda *k: keys.append(k)), \
                mock.patch.object(hands, "wake", lambda: None), \
                mock.patch.object(hands, "focus", lambda: pkg), \
                mock.patch.object(hands, "playback", lambda: (3, 1000)), \
                mock.patch.object(hands, "screen", mock.Mock(side_effect=AssertionError("screen read"))), \
                mock.patch.object(hands.time, "sleep", lambda s: None):
            res = fn(*args)
        return res, cmds, keys

    def test_play_sends_links_to_smarttube(self):
        with mock.patch.object(hands, "yt_first_video", lambda q: ("dQw4w9WgXcQ", "song")):
            res, cmds, _ = self.run_with("org.smarttube.stable", hands.yt_play, "cats")
        self.assertIn("playing", res)
        self.assertTrue(any("results?search_query=cats' org.smarttube.stable" in c for c in cmds), cmds)
        self.assertTrue(any("watch?v=dQw4w9WgXcQ' org.smarttube.stable" in c for c in cmds), cmds)
        self.assertFalse(any(OFFICIAL in c for c in cmds))

    def test_play_official_unchanged(self):
        with mock.patch.object(hands, "yt_first_video", lambda q: ("dQw4w9WgXcQ", "song")), \
                mock.patch.object(hands, "yt_profile_picker", lambda: False):
            _, cmds, _ = self.run_with(OFFICIAL, hands.yt_play, "cats")
        self.assertTrue(any(f"watch?v=dQw4w9WgXcQ' {OFFICIAL}" in c for c in cmds), cmds)

    def test_smarttube_prepare_types_nothing(self):
        res, cmds, keys = self.run_with("org.smarttube.beta", hands.yt_prepare, "cats")
        self.assertIn("SmartTube", res)
        self.assertEqual(keys, [])  # no KEYCODE_SEARCH, no letters (SmartTube hotkeys differ)
        self.assertFalse(any("force-stop" in c for c in cmds))

    def test_smarttube_more_types_nothing(self):
        _, _, keys = self.run_with("org.smarttube.beta", hands.yt_more, " 4k")
        self.assertEqual(keys, [])

    def test_no_profile_picker_click_on_smarttube(self):
        res, _, keys = self.run_with("org.smarttube.stable", hands.yt_profile_picker)
        self.assertFalse(res)
        self.assertEqual(keys, [])

    def test_open_app_youtube_opens_smarttube(self):
        res, cmds, _ = self.run_with("app.smarttube.fdroid", hands.open_app, "youtube")
        self.assertEqual(res, "open app.smarttube.fdroid")
        self.assertEqual(cmds, ["monkey -p app.smarttube.fdroid -c android.intent.category.LEANBACK_LAUNCHER 1"])

    def test_youtube_link_goes_to_smarttube(self):
        res, cmds, _ = self.run_with("com.liskovsoft.smarttubetv.beta", hands.open_url,
                                     "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertIn("playing", res)
        self.assertEqual(cmds[0], "am start -a android.intent.action.VIEW -d "
                                  "'https://www.youtube.com/watch?v=dQw4w9WgXcQ' com.liskovsoft.smarttubetv.beta")


class NamesTests(unittest.TestCase):
    def test_find_app_youtube_word_gives_installed_smarttube(self):
        with apps("org.smarttube.beta"), mock.patch.dict(hands.CFG, {"youtube_app": ""}):
            self.assertEqual(butler.find_app("закрой ютуб"), ("ютуб", "org.smarttube.beta"))
            self.assertEqual(butler.find_app("open smarttube"), ("smarttube", "org.smarttube.beta"))

    def test_smarttube_word_without_smarttube(self):
        with apps(OFFICIAL), mock.patch.dict(hands.CFG, {"youtube_app": ""}):
            self.assertEqual(butler.find_app("open smarttube"), ("smarttube", None))
            self.assertEqual(butler.find_app("open youtube"), ("youtube", OFFICIAL))

    def test_app_list_names_smarttube(self):
        with apps("org.smarttube.stable"):
            self.assertIn("SmartTube", butler.app_list_text())

    def test_detect_names(self):
        for pkg in SMARTTUBES:
            self.assertEqual(detect.app_name(pkg), "SmartTube")


if __name__ == "__main__":
    unittest.main()

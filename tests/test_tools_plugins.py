import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("TV_BUTLER_HOME", tempfile.mkdtemp(prefix="tvb-plug-"))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import plugins  # noqa: E402


class PluginTests(unittest.TestCase):
    def test_installer_parse(self):
        out = "package:com.termux  installer=org.fdroid.fdroid\npackage:com.termux.api  installer=null\n"
        self.assertEqual(plugins.parse_installer(out, "com.termux"), "org.fdroid.fdroid")
        self.assertEqual(plugins.parse_installer(out, "com.termux.api"), "")
        self.assertIsNone(plugins.parse_installer(out, "com.termux.boot"))
        self.assertEqual(plugins.source_from_installer("org.fdroid.fdroid"), "fdroid")
        self.assertEqual(plugins.source_from_installer(""), "github")
        self.assertEqual(plugins.source_from_installer("com.google.android.packageinstaller"), "github")

    def test_github_asset(self):
        rel = {"assets": [
            {"name": "notes.txt", "browser_download_url": "x"},
            {"name": "termux-api-app_v0.53.0+github.debug_arm64-v8a.apk", "browser_download_url": "a"},
            {"name": "termux-api-app_v0.53.0+github.debug.apk", "browser_download_url": "b", "digest": "sha256:ABCD"},
        ]}
        self.assertEqual(plugins.choose_github_asset(rel), ("termux-api-app_v0.53.0+github.debug.apk", "b", "abcd"))
        self.assertIsNone(plugins.choose_github_asset({"assets": []}))

    def test_fdroid_url(self):
        self.assertEqual(plugins.fdroid_apk_url({"suggestedVersionCode": 1001}, "com.termux.boot"),
                         ("https://f-droid.org/repo/com.termux.boot_1001.apk", 1001))
        self.assertIsNone(plugins.fdroid_apk_url({}, "x"))

    def test_signature_and_errors(self):
        d = "signatures=PackageSignatures{1a2b version:2, signatures:[dead1234], past signatures:[]}"
        self.assertEqual(plugins.parse_signature(d), "dead1234")
        self.assertTrue(plugins.is_verification_error("Failure [INSTALL_FAILED_VERIFICATION_FAILURE]"))
        self.assertTrue(plugins.is_signature_conflict("INSTALL_FAILED_UPDATE_INCOMPATIBLE"))
        self.assertFalse(plugins.is_verification_error("Success"))

    def test_geometry(self):
        self.assertEqual(plugins.float_geometry(1920, 1080), {"x": 1344, "y": 0, "w": 576, "h": 1080})
        g = plugins.float_geometry(1280, 720)
        self.assertEqual(g["x"] + g["w"], 1280)
        self.assertEqual(plugins.parse_wm_size("Physical size: 1920x1080\nOverride size: 1280x720"), (1280, 720))
        self.assertIsNone(plugins.parse_wm_size("nope"))

    def test_prefs_xml(self):
        g = {"x": 1344, "y": 0, "w": 576, "h": 1080}
        a = plugins.set_prefs_xml("", g)
        self.assertIn('name="window_width" value="576"', a)
        old = "<map><int name=\"window_x\" value=\"5\" /><string name=\"keep\">v</string></map>"
        b = plugins.set_prefs_xml(old, g)
        self.assertEqual(b.count("window_x"), 1)
        self.assertIn("keep", b)

    def test_bashrc_block(self):
        rc = "alias a=b\n"
        added = plugins.add_block(rc, "/h/tv-butler")
        self.assertIn("com.termux.window", added)
        self.assertEqual(plugins.add_block(added, "/h/tv-butler"), added)   # idempotent
        self.assertEqual(plugins.strip_block(added), rc)
        self.assertEqual(plugins.strip_block(""), "")


if __name__ == "__main__":
    unittest.main()

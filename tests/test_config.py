import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "butler"))
os.environ["TV_BUTLER_HOME"] = tempfile.mkdtemp(prefix="tvb-cfg-")  # never the real one

import config  # noqa: E402


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tvb-cfg-case-")
        self.old = config.CONFIG_FILE
        config.CONFIG_FILE = os.path.join(self.tmp, "config.json")

    def tearDown(self):
        config.CONFIG_FILE = self.old

    def test_defaults_without_file(self):
        self.assertFalse(os.path.exists(config.CONFIG_FILE))
        self.assertEqual(config.load(), config.DEFAULTS)

    def test_file_overrides(self):
        with open(config.CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump({"port": 9000, "persona": "polite", "extra": 1}, f)
        c = config.load()
        self.assertEqual(c["port"], 9000)
        self.assertEqual(c["persona"], "polite")
        self.assertEqual(c["extra"], 1)
        self.assertEqual(c["llm_port"], config.DEFAULTS["llm_port"])

    def test_broken_file_falls_back(self):
        with open(config.CONFIG_FILE, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertEqual(config.load(), config.DEFAULTS)

    def test_save_valid_json_atomic(self):
        cfg = dict(config.DEFAULTS, bedtime="22:00", channels_app="тест")
        config.save(cfg)
        with open(config.CONFIG_FILE, encoding="utf-8") as f:
            self.assertEqual(json.load(f), cfg)
        self.assertFalse(os.path.exists(config.CONFIG_FILE + ".tmp"))
        self.assertEqual(config.load()["bedtime"], "22:00")


if __name__ == "__main__":
    unittest.main()

"""config.example.json lists every setting the code knows, with its default value."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "butler"))
import config  # noqa: E402


class ConfigExampleTests(unittest.TestCase):
    def test_same_keys_and_defaults(self):
        with open(os.path.join(HERE, "..", "config.example.json"), encoding="utf-8") as f:
            example = json.load(f)
        self.assertEqual(sorted(example), sorted(config.DEFAULTS))
        for k, v in config.DEFAULTS.items():
            if k != "model_path":  # depends on where the repo lives
                self.assertEqual(example[k], v, k)


if __name__ == "__main__":
    unittest.main()

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TRAIN = os.path.join(HERE, "..", "training")
sys.path.insert(0, TRAIN)
import make_dataset as md  # noqa: E402


class ScriptPairs(unittest.TestCase):
    def test_phrase_to_line(self):
        got = list(md.script_pairs({"who are you": "A butler."}))
        self.assertEqual(got, [("who are you", "", "A butler.")])

    def test_dict_with_action(self):
        got = list(md.script_pairs({"good night": {"reply": "Sleep.", "action": "tv_off"}}))
        self.assertEqual(got, [("good night", "TV off", "Sleep.")])

    def test_list_entries(self):
        data = {"lines": [{"phrases": ["thank you", "thanks"], "replies": ["Anytime."]}]}
        got = list(md.script_pairs(data))
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0][2], "Anytime.")

    def test_garbage_is_skipped(self):
        self.assertEqual(list(md.script_pairs({"a": 5, "b": None})), [])


class Cli(unittest.TestCase):
    def run_cli(self, *args):
        d = tempfile.mkdtemp(prefix="tvb-ds-")
        out = os.path.join(d, "train.jsonl")
        return subprocess.run([sys.executable, os.path.join(TRAIN, "make_dataset.py"), "--out", out, *args],
                              capture_output=True, text=True)

    def test_script_lines_included(self):
        d = tempfile.mkdtemp(prefix="tvb-ds-")
        sc = os.path.join(d, "script.json")
        with open(sc, "w", encoding="utf-8") as f:
            json.dump({"who are you": "A butler with opinions."}, f)
        r = self.run_cli("--script-file", sc)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("script=1", r.stdout)
        r2 = self.run_cli("--script-file", sc, "--no-include-script")
        self.assertNotIn("script=", r2.stdout)

    def test_from_log_alias(self):
        d = tempfile.mkdtemp(prefix="tvb-ds-")
        lg = os.path.join(d, "butler.log")
        with open(lg, "w", encoding="utf-8") as f:
            f.write(json.dumps({"event": "say", "said": "louder", "reply": "Fine, deafen yourself.",
                                "lang": "en", "good": True, "actions": [{"cmd": "vol_up", "arg": 3}]}) + "\n")
        r = self.run_cli("--from-log", lg, "--script-file", os.path.join(d, "none.json"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("log=1", r.stdout)


if __name__ == "__main__":
    unittest.main()

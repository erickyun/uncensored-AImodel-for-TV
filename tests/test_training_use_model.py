import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("TV_BUTLER_HOME", tempfile.mkdtemp(prefix="tvb-um-"))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import use_model as um  # noqa: E402


class Magic(unittest.TestCase):
    def test_magic(self):
        d = tempfile.mkdtemp(prefix="tvb-um-")
        good, bad = os.path.join(d, "a.gguf"), os.path.join(d, "b.gguf")
        with open(good, "wb") as f:
            f.write(b"GGUF\x03\x00\x00\x00rest")
        with open(bad, "wb") as f:
            f.write(b"<html>not a model</html>")
        self.assertTrue(um.has_gguf_magic(good))
        self.assertFalse(um.has_gguf_magic(bad))
        self.assertFalse(um.has_gguf_magic(os.path.join(d, "missing")))


class Size(unittest.TestCase):
    def test_limit(self):
        gb = 2 ** 30
        self.assertFalse(um.too_big_for_ram(int(0.5 * gb), 2 * gb))
        self.assertTrue(um.too_big_for_ram(int(1.0 * gb), 2 * gb))
        self.assertFalse(um.too_big_for_ram(10 * gb, 0))  # unknown RAM: no warning


class Names(unittest.TestCase):
    def test_names(self):
        self.assertEqual(um.file_name_from("https://x.org/a/m-Q4_K_M.gguf?download=true"), "m-Q4_K_M.gguf")
        self.assertEqual(um.file_name_from("https://x.org/a/model", "mine"), "mine.gguf")


class Rollback(unittest.TestCase):
    def test_switch_then_rollback(self):
        d = tempfile.mkdtemp(prefix="tvb-um-")
        old, new = os.path.join(d, "old.gguf"), os.path.join(d, "new.gguf")
        for p in (old, new):
            with open(p, "wb") as f:
                f.write(b"GGUF")
        cfg = {"model_path": old, "threads": 4}
        c2 = um.switch_config(cfg, new)
        self.assertEqual(c2["model_path"], new)
        self.assertEqual(c2[um.PREV_KEY], old)
        self.assertEqual(cfg["model_path"], old)  # input untouched
        c3, err = um.rollback_config(c2)
        self.assertIsNone(err)
        self.assertEqual(c3["model_path"], old)
        self.assertEqual(c3[um.PREV_KEY], new)  # rollback twice = forward again

    def test_same_path_keeps_prev(self):
        c = um.switch_config({"model_path": "/a.gguf", um.PREV_KEY: "/b.gguf"}, "/a.gguf")
        self.assertEqual(c[um.PREV_KEY], "/b.gguf")

    def test_rollback_errors(self):
        c, err = um.rollback_config({"model_path": "/a"})
        self.assertIsNone(c)
        self.assertTrue(err)
        c, err = um.rollback_config({"model_path": "/a", um.PREV_KEY: "/does/not/exist.gguf"})
        self.assertIsNone(c)
        self.assertIn("gone", err)


if __name__ == "__main__":
    unittest.main()

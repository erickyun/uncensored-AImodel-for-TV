import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("TV_BUTLER_HOME", tempfile.mkdtemp(prefix="tvb-doc-"))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import doctor  # noqa: E402
import tv_term  # noqa: E402


class DoctorTests(unittest.TestCase):
    def test_gguf(self):
        d = tempfile.mkdtemp()
        good, bad = os.path.join(d, "a.gguf"), os.path.join(d, "b.gguf")
        open(good, "wb").write(b"GGUF\x03\x00")
        open(bad, "wb").write(b"<html>")
        self.assertTrue(doctor.gguf_ok(good))
        self.assertFalse(doctor.gguf_ok(bad))
        self.assertFalse(doctor.gguf_ok(os.path.join(d, "none")))

    def test_parsers(self):
        self.assertTrue(doctor.adb_connected("List of devices attached\n127.0.0.1:5555\tdevice\n", "127.0.0.1:5555"))
        self.assertFalse(doctor.adb_connected("127.0.0.1:5555\toffline\n", "127.0.0.1:5555"))
        self.assertTrue(doctor.has_package("package:com.termux.api\n", "com.termux.api"))
        self.assertFalse(doctor.has_package("package:com.termux.api.x\n", "com.termux.api"))
        self.assertEqual(doctor.count_lines("123\n456\n"), 2)
        self.assertEqual(doctor.mem_available_mb("MemAvailable:   524288 kB\n"), 512)
        self.assertEqual(doctor.ram_status(100), doctor.FAIL)
        self.assertEqual(doctor.ram_status(300), doctor.WARN)
        self.assertEqual(doctor.ram_status(900), doctor.PASS)

    def test_getme_never_leaks_token(self):
        ok = doctor.parse_getme(200, json.dumps({"ok": True, "result": {"username": "my_bot"}}))
        self.assertEqual(ok, ("ok", "@my_bot"))
        self.assertEqual(doctor.parse_getme(401, "{}")[0], "bad-token")
        self.assertEqual(doctor.parse_getme(502, "x")[0], "error")
        self.assertNotIn("SECRET", doctor.scrub("url /botSECRET/getMe failed", "SECRET"))


class TermTests(unittest.TestCase):
    def test_trace_colors_and_lines(self):
        self.assertEqual(tv_term.trace_color("$ input keyevent 24"), "yellow")
        self.assertEqual(tv_term.trace_color("<< ok"), "green")
        self.assertEqual(tv_term.trace_color("llm prompt"), "mag")
        self.assertEqual(tv_term.trace_color("other"), "grey")
        self.assertEqual(tv_term.fmt_ms(1500), "1.5s")
        self.assertIn("no-repack", tv_term.engine_line({"threads": 4, "no_repack": True, "ctx": 1024}))

    def test_last_events(self):
        p = os.path.join(tempfile.mkdtemp(), "butler.log")
        with open(p, "w") as f:
            f.write("garbage\n" + "\n".join(json.dumps({"event": "say", "i": i}) for i in range(30)) + "\n")
        ev = tv_term.last_events(p, 25)
        self.assertEqual(len(ev), 25)
        self.assertEqual(ev[-1]["i"], 29)
        self.assertEqual(tv_term.last_events(p + "x", 5), [])


if __name__ == "__main__":
    unittest.main()

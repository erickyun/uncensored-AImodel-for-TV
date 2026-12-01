#!/usr/bin/env python
"""TV Butler health check: what works, what does not, and the one-line fix for each.

    python ~/tv-butler/tools/doctor.py              # all checks; exit code 0 unless something FAILs
    python ~/tv-butler/tools/doctor.py getme        # read a Telegram token from stdin, print @botname
Never prints the Telegram token.
"""
import http.client
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("TV_BUTLER_HOME") or os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "butler"))
import config  # noqa: E402

TOKEN_FILE = os.path.expanduser("~/.config/tv-butler/telegram_token")
PASS, WARN, FAIL = "PASS", "WARN", "FAIL"


# ---------- pure helpers (unit-tested) ----------

def gguf_ok(path):
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"GGUF"
    except OSError:
        return False


def count_lines(text):
    return len([ln for ln in (text or "").splitlines() if ln.strip().isdigit()])  # pgrep prints PIDs


def adb_connected(devices_output, serial):
    for ln in (devices_output or "").splitlines():
        p = ln.split()
        if len(p) >= 2 and p[0] == serial and p[1] == "device":
            return True
    return False


def has_package(pm_output, pkg):
    return f"package:{pkg}" in (pm_output or "").split()


def mem_available_mb(meminfo_text):
    m = re.search(r"MemAvailable:\s+(\d+)\s*kB", meminfo_text or "")
    return int(m.group(1)) // 1024 if m else None


def parse_getme(status, body):
    """Telegram getMe response -> ('ok', '@name') | ('bad-token', msg) | ('error', msg). Token never included."""
    try:
        d = json.loads(body)
    except Exception:
        d = {}
    if status == 200 and d.get("ok"):
        return "ok", "@" + str(d.get("result", {}).get("username", "?"))
    if status in (401, 404):
        return "bad-token", "Telegram rejected this token"
    return "error", f"HTTP {status}"


def scrub(text, token):
    return (text or "").replace(token, "<token>") if token else text


def ram_status(mb):
    if mb is None:
        return WARN
    return FAIL if mb < 150 else WARN if mb < 500 else PASS


# ---------- side effects ----------

def run(cmd, timeout=15):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return (p.stdout + p.stderr).strip()
    except Exception as e:
        return f"ERR {e!r}"


class _V4(http.client.HTTPSConnection):
    """HTTPS that connects over IPv4 only (many TV boxes resolve IPv6 and then hang)."""
    def connect(self):
        infos = socket.getaddrinfo(self.host, self.port, socket.AF_INET, socket.SOCK_STREAM)
        sock = socket.create_connection(infos[0][4], self.timeout)
        self.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)


def telegram_getme(token, timeout=10):
    try:
        c = _V4("api.telegram.org", timeout=timeout)
        c.request("GET", f"/bot{token}/getMe")
        r = c.getresponse()
        return parse_getme(r.status, r.read().decode("utf-8", "replace"))
    except Exception as e:
        return "error", scrub(f"{type(e).__name__}: {e}", token)


def internet():
    try:
        socket.create_connection(("1.1.1.1", 53), timeout=3).close()
        return True
    except OSError:
        return False


def http_json(url, timeout=4):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.load(r)
    except Exception:
        return None


def adb(cfg, *args):
    return run(["adb", "-s", cfg["adb_serial"], *args], 20)


# ---------- checks: each returns (status, message, fix) ----------

def check_all(cfg):
    R = []

    def add(name, status, msg="", fix=""):
        R.append((name, status, msg, fix))

    prefix = os.environ.get("PREFIX", "")
    if prefix and os.path.isdir(prefix) and "com.termux" in prefix:
        add("Termux", PASS, f"python {sys.version.split()[0]}")
    else:
        add("Termux", FAIL, "not running inside Termux", "Run this in the Termux app on the TV box.")

    adb_ok = False
    if shutil.which("adb"):
        adb_ok = adb_connected(run(["adb", "devices"]), cfg["adb_serial"])
        if not adb_ok:
            run(["adb", "connect", cfg["adb_serial"]])
            adb_ok = adb_connected(run(["adb", "devices"]), cfg["adb_serial"])
    add("adb to itself", PASS if adb_ok else FAIL, cfg["adb_serial"],
        "" if adb_ok else "Turn on USB debugging in Developer options, then: adb connect " + cfg["adb_serial"])

    mp = cfg["model_path"]
    if not os.path.exists(mp):
        add("Model file", FAIL, "missing: " + mp, "python ~/tv-butler/tools/pick_model.py --write-config")
    elif not gguf_ok(mp):
        add("Model file", FAIL, "not a GGUF file (broken download?)", "Delete it and run install.sh again: it resumes.")
    else:
        add("Model file", PASS, f"{os.path.basename(mp)} ({os.path.getsize(mp) // 1048576} MB)")

    llama = os.path.join(ROOT, "llama.cpp", "build", "bin", "llama-server")
    add("llama-server binary", PASS if os.access(llama, os.X_OK) else FAIL, "",
        "" if os.access(llama, os.X_OK) else "bash ~/tv-butler/tools/build_llama.sh")

    health = http_json(f"http://127.0.0.1:{cfg['llm_port']}/health")
    add("llama-server running", PASS if health else WARN, "answers /health" if health else "no answer",
        "" if health else "sh ~/tv-butler/start.sh restart (loading the model takes 1-2 min)")

    ping = http_json(f"http://127.0.0.1:{cfg['port']}/ping")
    add("Butler /ping", PASS if ping else FAIL, "ok" if ping else "no answer",
        "" if ping else "sh ~/tv-butler/start.sh restart  (log: ~/tv-butler/logs/butler.log)")

    pm_all = adb(cfg, "shell", "pm", "list", "packages") if adb_ok else ""
    tts = shutil.which("termux-tts-speak")
    api_app = has_package(pm_all, "com.termux.api")
    if tts and api_app:
        add("Termux:API (voice)", PASS)
    else:
        add("Termux:API (voice)", WARN, ("app missing" if not api_app else "command missing"),
            "python ~/tv-butler/tools/plugins.py --only api" if not api_app else "pkg install termux-api")

    boot = has_package(pm_all, "com.termux.boot")
    script = os.path.exists(os.path.expanduser("~/.termux/boot/tv-butler.sh"))
    add("Termux:Boot (autostart)", PASS if boot and script else WARN,
        "" if boot and script else ("app missing" if not boot else "boot script missing"),
        "" if boot and script else "python ~/tv-butler/tools/plugins.py --only boot, open it once, then run install.sh")

    if has_package(pm_all, "com.termux.window"):
        ov = adb(cfg, "shell", "appops", "get", "com.termux.window", "SYSTEM_ALERT_WINDOW")
        add("Termux:Float + overlay", PASS if "allow" in ov else WARN, ov.strip()[:60],
            "" if "allow" in ov else "python ~/tv-butler/tools/plugins.py panel")
    else:
        add("Termux:Float + overlay", WARN, "app not installed (optional on-screen panel)",
            "python ~/tv-butler/tools/plugins.py --only float && python ~/tv-butler/tools/plugins.py panel")

    if os.path.exists(TOKEN_FILE):
        tok = open(TOKEN_FILE).read().strip()
        st, msg = telegram_getme(tok)
        add("Telegram bot", PASS if st == "ok" else FAIL if st == "bad-token" else WARN,
            msg if st == "ok" else scrub(msg, tok),
            "" if st == "ok" else "Check the token with @BotFather, then: bash ~/tv-butler/install.sh (Telegram step)")
        ids, bad = config.owner_ids(cfg)
        add("Telegram owner id", PASS if ids else FAIL,
            ", ".join(ids) if ids else (f"invalid: {', '.join(bad)}" if bad else "not set"),
            "" if ids else "Digits only, from @userinfobot. Fix telegram_owner_id in config.json or run install.sh (Telegram step)")
    else:
        add("Telegram bot", WARN, "no token saved (optional)", "bash ~/tv-butler/install.sh and paste the @BotFather token")

    net = internet()
    add("Internet", PASS if net else WARN, "", "" if net else "Check the TV's Wi-Fi or cable.")

    yt = next((p for p in config.YOUTUBE_APPS if has_package(pm_all, p)), "")
    add("YouTube app", PASS if yt else WARN, yt,
        "" if yt else "Install YouTube for Android TV from the Play Store, or SmartTube (github.com/yuliskov/SmartTube).")

    n = count_lines(run(["pgrep", "-f", "termux-tts-speak"]))
    add("Stale TTS processes", PASS if n <= 1 else WARN, f"{n} running",
        "" if n <= 1 else "pkill -f termux-tts-speak")

    try:
        mb = mem_available_mb(open("/proc/meminfo").read())
    except OSError:
        mb = None
    add("Free RAM", ram_status(mb), "unknown" if mb is None else f"{mb} MB available",
        "" if ram_status(mb) == PASS else "Close other apps on the TV; use a smaller model if it keeps happening.")
    return R


def main(argv):
    if argv[:1] == ["getme"]:
        tok = sys.stdin.readline().strip()
        st, msg = telegram_getme(tok)
        print(msg)
        return {"ok": 0, "bad-token": 2}.get(st, 3)
    cfg = config.load()
    res = check_all(cfg)
    color = {PASS: "32", WARN: "33", FAIL: "31"}
    for name, st, msg, fix in res:
        print(f"\033[{color[st]}m{st}\033[0m  {name}" + (f" - {msg}" if msg else ""))
        if fix:
            print(f"      fix: {fix}")
    bad = sum(1 for r in res if r[1] == FAIL)
    warn = sum(1 for r in res if r[1] == WARN)
    print(f"\n{len(res) - bad - warn} ok, {warn} warnings, {bad} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

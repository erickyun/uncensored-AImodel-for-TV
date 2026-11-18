#!/usr/bin/env python3
"""TV Butler live log for the on-screen terminal panel (Termux:Float) or any Termux window.

    python ~/tv-butler/tools/tv_term.py           # header + last 25 events, then live
    python ~/tv-butler/tools/tv_term.py --check   # header + last 10 events, then exit

Shows only real events: what the butler heard and answered, the adb commands it ran,
model speed (tok/s), apps that started, and the internal trace log.
"""
import json
import os
import queue
import re
import socket
import subprocess
import sys
import textwrap
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("TV_BUTLER_HOME") or os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "butler"))
try:
    import config
    CFG = config.load()
except Exception:  # still show something useful if config is unreadable
    CFG = {}

BUTLER = os.path.join(ROOT, "butler.log")          # JSON events (butler/butler.py)
LLAMA = os.path.join(ROOT, "logs", "llama.log")    # llama-server output (tools/run.py)
TRACE = os.path.join(ROOT, "logs", "trace.log")    # internals: adb commands, parsing, prompts
SERIAL = CFG.get("adb_serial", "127.0.0.1:5555")
ADB = ["adb", "-s", SERIAL, "logcat", "-v", "time", "-T", "1", "ActivityTaskManager:I", "*:S"]

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

C = {"cyan": "36", "green": "32", "yellow": "33", "mag": "35", "red": "31", "grey": "90", "dim": "2"}
Q = queue.Queue()
stop = threading.Event()
procs = []


def cols():
    try:
        return max(os.get_terminal_size().columns - 1, 20)
    except Exception:
        try:
            return max(int(os.environ.get("COLUMNS", "44")) - 1, 20)
        except Exception:
            return 43


def col(name, s):
    return f"\033[{C[name]}m{s}\033[0m"


def now():
    return time.strftime("%H:%M:%S")


def fmt_ms(ms):
    try:
        ms = float(ms)
    except Exception:
        return ""
    return f"{ms / 1000:.1f}s" if ms >= 1000 else f"{ms:.0f}ms"


def wrap(text, width, indent):
    return textwrap.wrap(str(text), max(width - indent, 8), break_long_words=True,
                         break_on_hyphens=False) or [""]


def out(ts, tag, label, color, text):
    """Line 1: dim time + colored tag/label. Then wrapped text, indented 3."""
    print(col("dim", ts) + " " + col(color, f"{tag} {label}"))
    for ln in wrap(text, cols(), 3):
        print(col(color, "   " + ln))
    sys.stdout.flush()


def note(text, color="dim"):
    for ln in wrap(text, cols(), 0):
        print(col(color, ln))
    sys.stdout.flush()


def render_json(d, live):
    ts = d.get("t", now())
    ev = d.get("event", "?")
    if ev == "say":
        out(ts, ">>", "heard", "cyan", f'"{d.get("said", "")}"  [{d.get("lang", "?")}/{d.get("persona", "?")}]')
        out(ts, "<<", "reply", "green", f'"{d.get("reply", "")}"  via {d.get("via", "?")}  {fmt_ms(d.get("ms"))}')
        if live and str(d.get("via", "")).startswith("model"):
            note("llama-server: generating...")
    elif ev == "action":
        arg = d.get("arg")
        a = f' "{arg}"' if arg not in (None, "") else ""
        out(ts, "$$", "adb", "yellow", f'{d.get("cmd", "?")}{a} -> {d.get("res", "")}  ({fmt_ms(d.get("ms"))})')
    elif "error" in ev:
        rest = {k: v for k, v in d.items() if k not in ("t", "event")}
        out(ts, "!!", "error", "red", f"{ev} {json.dumps(rest, ensure_ascii=False)}")
    else:
        rest = {k: v for k, v in d.items() if k not in ("t", "event")}
        out(ts, "..", ev, "grey", " ".join(f"{k}={v}" for k, v in rest.items()))


RE_EVAL = re.compile(r"(?<!prompt )eval time.*?([\d.]+) tokens per second")
RE_PEVAL = re.compile(r"prompt eval time.*?([\d.]+) tokens per second")
RE_START = re.compile(r"START u0 \{.*?cmp=([\w.]+)/")
last_app = [None, 0.0]


def trace_color(body):
    """Colour a trace.log line by its prefix."""
    if body.startswith("$"):
        return "yellow"
    if body.startswith((">>", "POST", "GET")):
        return "cyan"
    if body.startswith("<<"):
        return "green"
    if body.startswith(("llm", "[system]", "[user]", "[assistant]", "  [")):
        return "mag"
    return "grey"


def render_line(line, src):
    line = line.strip()
    if not line:
        return
    if src == "butler":
        if line.startswith("{"):
            try:
                render_json(json.loads(line), True)
            except Exception:
                pass
        return
    if src == "trace":
        body = line[9:] if re.match(r"\d\d:\d\d:\d\d ", line) else line
        color = trace_color(body)
        for ln in wrap(body, cols(), 0):
            print(col(color, ln))
        sys.stdout.flush()
        return
    if src == "adb":
        m = RE_START.search(line)
        if m:
            pkg = m.group(1)
            t = time.time()
            if pkg == last_app[0] and t - last_app[1] < 3:
                return
            last_app[0], last_app[1] = pkg, t
            tm = re.match(r"\d\d-\d\d (\d\d:\d\d:\d\d)", line)
            out(tm.group(1) if tm else now(), "..", "app", "grey", pkg)
        return
    if src == "llama":
        if "print_timing" in line:
            m = RE_PEVAL.search(line)
            if m:
                out(now(), "##", "llm", "mag", f"prompt {m.group(1)} tok/s")
                return
            m = RE_EVAL.search(line)
            if m:
                out(now(), "##", "llm", "mag", f"gen {m.group(1)} tok/s")
                return
        elif re.search(r"\b(error|failed)\b", line, re.I):
            out(now(), "!!", "error", "red", "llm " + line[:160])


def tail_file(path, src):
    """Own tail -F: follows from EOF, survives rotation/truncation."""
    f = None
    ino = None
    buf = b""
    first = True
    while not stop.is_set():
        try:
            st = os.stat(path)
            if f is None or st.st_ino != ino:
                if f:
                    f.close()
                f = open(path, "rb")
                ino = st.st_ino
                if first:
                    f.seek(0, os.SEEK_END)
                buf = b""
            elif st.st_size < f.tell():  # truncated
                f.seek(0)
                buf = b""
            first = False
            data = f.read()
            if data:
                buf += data
                *lines, buf = buf.split(b"\n")
                for ln in lines:
                    Q.put((ln.decode("utf-8", "replace"), src))
        except FileNotFoundError:
            if f:
                f.close()
                f = None
            first = False
        except Exception:
            pass
        stop.wait(0.2)


def adb_stream():
    while not stop.is_set():
        try:
            p = subprocess.Popen(ADB, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
            procs.append(p)
            first = True  # -T 1 replays one old line
            for raw in iter(p.stdout.readline, b""):
                if first:
                    first = False
                    continue
                Q.put((raw.decode("utf-8", "replace"), "adb"))
            p.wait()
        except Exception:
            pass
        if stop.wait(3):
            break


def kill_all():
    stop.set()
    for p in procs:
        try:
            p.kill()
        except Exception:
            pass


def internet():
    try:
        socket.create_connection(("8.8.8.8", 53), timeout=1).close()
        return True
    except Exception:
        return False


def sysfacts():
    tot = free = None
    try:
        for ln in open("/proc/meminfo"):
            if ln.startswith("MemTotal:"):
                tot = int(ln.split()[1]) / 1048576
            elif ln.startswith("MemAvailable:"):
                free = int(ln.split()[1]) / 1048576
    except Exception:
        pass
    try:
        cores = sum(1 for ln in open("/proc/cpuinfo") if ln.startswith("processor"))
    except Exception:
        cores = os.cpu_count() or 0
    return tot, free, cores


def model_line(cfg):
    path = os.path.realpath(cfg.get("model_path", os.path.join(ROOT, "models", "model.gguf")))
    try:
        return f"{os.path.basename(path)} ({os.path.getsize(path) / 1048576:.0f} MB)"
    except OSError:
        return "model: not found"


def engine_line(cfg):
    parts = ["llama.cpp", f"{cfg.get('threads', 4)} threads"]
    if cfg.get("no_repack"):
        parts.append("no-repack")
    parts.append(f"ctx {cfg.get('ctx', 1024)}")
    return " · ".join(parts)


def header():
    tot, free, cores = sysfacts()
    print(col("cyan", "TV BUTLER // on-device"))
    note("model  " + model_line(CFG), "grey")
    note(engine_line(CFG), "grey")
    if tot:
        note(f"RAM    {free:.1f} / {tot:.1f} GB free", "grey")
    note(f"CPU    {cores} cores", "grey")
    note("internet: " + ("on" if internet() else "off"), "grey")
    print()
    sys.stdout.flush()


def last_events(path, n):
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 65536))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except Exception:
        return []
    evs = []
    for ln in lines:
        if ln.startswith("{"):
            try:
                evs.append(json.loads(ln))
            except Exception:
                pass
    return evs[-n:]


def history(n):
    for d in last_events(BUTLER, n):
        render_json(d, False)


def no_echo():
    """Remote-control key presses are not echoed into the window (no ^[[C garbage)."""
    try:
        import termios
        fd = sys.stdin.fileno()
        attrs = termios.tcgetattr(fd)
        attrs[3] &= ~(termios.ECHO | termios.ICANON)
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
    except Exception:
        pass


def main():
    check = "--check" in sys.argv
    if not check and sys.stdin.isatty():
        no_echo()
    header()
    history(10 if check else 25)
    if check:
        return
    note("-- live --")
    for path, src in ((BUTLER, "butler"), (LLAMA, "llama"), (TRACE, "trace")):
        threading.Thread(target=tail_file, args=(path, src), daemon=True).start()
    threading.Thread(target=adb_stream, daemon=True).start()
    try:
        while True:
            try:
                line, src = Q.get(timeout=0.3)
            except queue.Empty:
                continue
            render_line(line, src)
    except KeyboardInterrupt:
        pass
    finally:
        kill_all()


if __name__ == "__main__":
    main()

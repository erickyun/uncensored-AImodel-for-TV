#!/usr/bin/env python
"""Start, stop and check TV Butler on the box.

    python ~/tv-butler/tools/run.py start      # model server + butler + Telegram bot (if a token is saved)
    python ~/tv-butler/tools/run.py stop
    python ~/tv-butler/tools/run.py restart
    python ~/tv-butler/tools/run.py status
    python ~/tv-butler/tools/run.py warm       # fill the model's prompt cache (first answer is fast after this)
    python ~/tv-butler/tools/run.py doctor     # health check with a one-line fix for each problem
    python ~/tv-butler/tools/run.py term       # live log (same as the on-screen panel)
start.sh calls this. Safe to run many times: running parts are left alone.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "butler"))
from config import CFG, TOKEN_HEADER, api_token, owner_ids  # noqa: E402

RUN = os.path.join(ROOT, "run")
LOGS = os.path.join(ROOT, "logs")
LLAMA = os.path.join(ROOT, "llama.cpp", "build", "bin", "llama-server")
TOKEN = os.path.expanduser("~/.config/tv-butler/telegram_token")
PY = sys.executable or "python"


def pidfile(name):
    return os.path.join(RUN, name + ".pid")


def alive(name):
    try:
        pid = int(open(pidfile(name)).read())
        os.kill(pid, 0)
        cmd = open(f"/proc/{pid}/cmdline", "rb").read().decode(errors="ignore")
        return pid if ("llama-server" in cmd or "python" in cmd) else 0
    except Exception:
        return 0


def spawn(name, args):
    os.makedirs(RUN, exist_ok=True)
    os.makedirs(LOGS, exist_ok=True)
    out = open(os.path.join(LOGS, name + ".log"), "a")
    p = subprocess.Popen(args, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         cwd=ROOT, start_new_session=True)  # detached: survives the terminal closing
    open(pidfile(name), "w").write(str(p.pid))
    return p.pid


def stop_one(name):
    pid = alive(name)
    if not pid:
        return False
    os.kill(pid, signal.SIGTERM)
    for _ in range(50):
        time.sleep(0.1)
        if not alive(name):
            break
    else:
        os.kill(pid, signal.SIGKILL)
    try:
        os.remove(pidfile(name))
    except OSError:
        pass
    return True


def http(url, timeout=5):
    try:
        req = urllib.request.Request(url, headers={TOKEN_HEADER: api_token()})  # the butler API needs it
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except Exception:
        return None


def llama_args():
    a = [LLAMA, "-m", CFG["model_path"], "--host", "127.0.0.1", "--port", str(CFG["llm_port"]),
         "-c", str(CFG["ctx"]), "-np", "1", "-t", str(CFG["threads"]),
         # one slot, 4 context checkpoints, no host prompt cache: more makes Android kill Termux on 2 GB boxes
         "-ctxcp", "4", "-cms", "16", "-cram", "0", "-ub", "128"]
    if CFG.get("no_repack"):
        a.append("--no-repack")  # 32-bit ARM: repacked kernels are scalar there, 4x slower
    return a


def start():
    if shutil.which("termux-wake-lock"):
        subprocess.run(["termux-wake-lock"], capture_output=True)  # box can sleep, butler stays online
    if ":" in CFG["adb_serial"]:
        subprocess.run(["adb", "connect", CFG["adb_serial"]], capture_output=True, timeout=20)
    started_llm = False
    if not alive("llama"):
        if not os.path.exists(LLAMA):
            sys.exit(f"llama-server not built: {LLAMA}. Run install.sh again.")
        if not os.path.exists(CFG["model_path"]):
            sys.exit(f"Model file missing: {CFG['model_path']}. Run: python tools/pick_model.py --write-config")
        spawn("llama", llama_args())
        started_llm = True
    if not alive("butler"):
        spawn("butler", [PY, os.path.join(ROOT, "butler", "butler.py")])
    if os.path.exists(TOKEN) and not alive("telegram"):
        if owner_ids()[0]:
            spawn("telegram", [PY, os.path.join(HERE, "telegram_bot.py")])
        else:
            bad = owner_ids()[1]
            print("telegram bot : not started, " + (f"telegram_owner_id has invalid entries {bad}" if bad else
                  "set telegram_owner_id in config.json (your numeric Telegram user id)"))
    if started_llm:  # prompt cache warm-up in the background; start returns right away
        spawn("warm", [PY, os.path.abspath(__file__), "warm"])
    time.sleep(2)
    status()


def warm():
    for _ in range(120):
        if http(f"http://127.0.0.1:{CFG['llm_port']}/health", 3):
            break
        time.sleep(3)
    t = time.time()
    r = http(f"http://127.0.0.1:{CFG['port']}/warm", 400)
    print(f"warm-up done in {time.time() - t:.0f} s: {r}")


def stop():
    for name in ("telegram", "butler", "llama", "warm"):
        if stop_one(name):
            print(f"stopped {name}")
    subprocess.run(["pkill", "-f", "termux-tts-speak"], capture_output=True)


def status():
    ping = http(f"http://127.0.0.1:{CFG['port']}/ping")
    health = http(f"http://127.0.0.1:{CFG['llm_port']}/health")
    print(f"model server : {'running' if alive('llama') else 'stopped'}"
          f"{' (ready)' if health else ' (loading or down)' if alive('llama') else ''}")
    print(f"butler       : {'running' if alive('butler') else 'stopped'}"
          f"{' | voice ' + ('on' if ping.get('tts') else 'off') if ping else ''}")
    print(f"telegram bot : {'running' if alive('telegram') else 'off' if not os.path.exists(TOKEN) else 'stopped'}")
    print(f"model        : {os.path.basename(CFG['model_path'])}")
    print(f"logs         : {LOGS}/  and  {os.path.join(ROOT, 'butler.log')}")
    print(f"trace log    : {os.path.join(LOGS, 'trace.log')}")
    p = CFG.get("panel")
    if p:
        print(f"panel        : x={p.get('x')} y={p.get('y')} {p.get('w')}x{p.get('h')} (Termux:Float)")


def doctor():
    sys.exit(subprocess.call([PY, os.path.join(HERE, "doctor.py")]))


def term():
    sys.exit(subprocess.call([PY, os.path.join(HERE, "tv_term.py")] + sys.argv[2:]))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "start"
    {"start": start, "stop": stop, "status": status, "warm": warm, "doctor": doctor, "term": term,
     "restart": lambda: (stop(), time.sleep(1), start())}.get(cmd, lambda: sys.exit(__doc__))()

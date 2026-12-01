"""The butler's hands: everything the box does to the TV through local adb.

Runs inside Termux on the box itself (adb to itself: emulator-5554).
Each function returns a short summary string for the log, or "".
"""
import json
import os
import re
import subprocess
import time
import urllib.parse
import urllib.request

from config import CFG, ROOT, SMARTTUBE_APPS, YOUTUBE_APPS, YOUTUBE_OFFICIAL

DEV = os.environ.get("TVBOX_ADB", CFG["adb_serial"])
BROWSER = "com.phlox.tvwebbrowser"
CHANNELS = CFG["channels_app"]  # live TV app of this box, "" if none
APPS = {"browser": BROWSER}  # "youtube" is resolved at run time: yt_pkg()
if CHANNELS:
    APPS["channels"] = CHANNELS
SAFE_URL = re.compile(r"^https?://[A-Za-z0-9._~:/?#\[\]@!$&()*+,;=%-]+$")  # no quotes: goes into the shell
LIB_URL = f"http://127.0.0.1:{CFG['port']}/lib/lib.html"
SCREENSAVER = "http://localhost:8080/"
TYPE_DELAY = 0.22  # pause between letters so typing is visible on camera
TRACE = os.path.join(ROOT, "logs", "trace.log")
TRACE_MAX = 2_000_000  # bytes; the file is truncated past this


def trace(*lines):
    """Human-readable trace for the on-screen terminal: every adb command, parse result, model prompt.
    Appends timestamped lines to ROOT/logs/trace.log (config key "trace": false switches it off)."""
    if not CFG.get("trace", True):
        return
    try:
        os.makedirs(os.path.dirname(TRACE), exist_ok=True)
        if os.path.exists(TRACE) and os.path.getsize(TRACE) > TRACE_MAX:
            open(TRACE, "w").close()
        with open(TRACE, "a", encoding="utf-8") as f:
            for l in lines:
                for sub in (str(l).splitlines() or [""]):
                    f.write(time.strftime("%H:%M:%S ") + sub + "\n")
    except Exception:
        pass


def adb(*args, timeout=30):
    if len(args) >= 3 and tuple(args[:3]) == ("shell", "input", "keyevent"):
        trace(*[f"$ input keyevent {c}" for c in args[3:]])  # each key press on its own line
    else:
        trace("$ adb -s " + DEV + " " + " ".join(str(a) for a in args))
    out = subprocess.run(["adb", "-s", DEV, *args], capture_output=True, text=True, timeout=timeout)
    res = (out.stdout + out.stderr).strip()
    if res and not (len(args) >= 2 and args[1] == "input"):
        trace(*["  < " + l[:120] for l in res.splitlines()[:3]])
    return res


def sh(cmd, timeout=30):
    return adb("shell", cmd, timeout=timeout)


def key(*codes):
    adb("shell", "input", "keyevent", *map(str, codes))


def focus():
    """Package of the app on screen."""
    m = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([^/ }]+)", sh("dumpsys window | grep mCurrentFocus"))
    return m.group(1) if m else ""


def awake():
    return "mWakefulness=Awake" in sh("dumpsys power | grep mWakefulness=")


def playback():
    """(state, position_ms) of the active media session. state 3 = playing, 2 = paused."""
    m = re.search(r"state=(\d+), position=(\d+)", sh("dumpsys media_session | grep -m1 'state=PlaybackState'"))
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def screen():
    """Raw screenshot: a function px(x, y) -> (r, g, b)."""
    trace(f"$ adb -s {DEV} exec-out screencap")
    raw = subprocess.run(["adb", "-s", DEV, "exec-out", "screencap"], capture_output=True, timeout=30).stdout
    trace(f"  < {len(raw)} bytes raw RGBA")
    w = int.from_bytes(raw[0:4], "little")
    hdr = len(raw) - w * int.from_bytes(raw[4:8], "little") * 4

    def px(x, y):
        o = hdr + (y * w + x) * 4
        return raw[o], raw[o + 1], raw[o + 2]
    return px


def screenshot_png():
    """The TV screen as PNG bytes, or b"" when adb gives nothing usable."""
    trace(f"$ adb -s {DEV} exec-out screencap -p")
    try:
        out = subprocess.run(["adb", "-s", DEV, "exec-out", "screencap", "-p"], capture_output=True, timeout=30).stdout
    except Exception as e:
        trace(f"  ! screencap failed: {e!r}")
        return b""
    return out if isinstance(out, bytes) and out.startswith(b"\x89PNG") else b""


def wake():
    if not awake():
        key("KEYCODE_WAKEUP")
        time.sleep(2)


# ---------- YouTube (official app or SmartTube) ----------

def yt_pkg():
    """Package of the YouTube app to drive: config youtube_app if set, else the first installed of
    SmartTube (stable, beta, F-Droid, old com.liskovsoft names) and the official app."""
    forced = str(CFG.get("youtube_app") or "").strip()
    if re.fullmatch(r"[A-Za-z][\w.]*", forced):  # goes into the shell: package characters only
        return forced
    apps = installed_apps()
    return next((p for p in YOUTUBE_APPS if p in apps), YOUTUBE_OFFICIAL)


def is_smarttube(pkg=None):
    return (pkg or yt_pkg()) in SMARTTUBE_APPS


def yt_profile_picker():
    """Who is watching? screen: white plus in the dark "Add account" circle. Pick our own account (it has focus).
    Official YouTube only: SmartTube has no such screen, and a blind OK there would click something."""
    if is_smarttube():
        return False
    try:
        px = screen()
        plus, ring, bg = px(950, 502), px(870, 502), px(100, 100)
    except Exception:
        return False
    if min(plus) > 200 and max(ring) < 90 and max(bg) < 60:
        key("KEYCODE_DPAD_CENTER")
        time.sleep(4)
        return True
    return False


def yt_open():
    wake()
    yt = yt_pkg()
    if focus() == yt:
        return
    cold = not sh(f"pidof {yt}")
    sh(f"monkey -p {yt} -c android.intent.category.LEANBACK_LAUNCHER 1")
    for _ in range(30):  # wait for YouTube to come to the foreground
        time.sleep(0.3)
        if focus() == yt:
            break
    time.sleep(6 if cold else 1.5)
    yt_profile_picker()


KEYMAP = {" ": "KEYCODE_SPACE", "-": "KEYCODE_MINUS", "'": "KEYCODE_APOSTROPHE", ".": "KEYCODE_PERIOD"}


def type_text(text):
    """Type on screen. Each input call costs ~1 s, so a short word goes letter by letter
    (visible on camera), a long one in chunks of 2-4 characters (up to ~6 steps)."""
    codes = []
    for ch in text.lower():
        if "a" <= ch <= "z":
            codes.append(f"KEYCODE_{ch.upper()}")
        elif ch.isdigit():
            codes.append(f"KEYCODE_{ch}")
        elif ch in KEYMAP:
            codes.append(KEYMAP[ch])
    step = max(1, -(-len(codes) // 6))
    for i in range(0, len(codes), step):
        key(*codes[i:i + step])
        time.sleep(TYPE_DELAY)


def first_card_focused():
    try:
        r, g, b = screen()(151, 425)
        return min(r, g, b) > 200
    except Exception:
        return False


def yt_prepare(query):
    """First half: a clean start of YouTube, search, type the query on screen (visible on camera).
    YouTube remembers its last screen, often a player: letters typed there would hit the video
    (space = pause, L = +10 s, M = mute). So a running YouTube is force-stopped and opened from scratch:
    home screen, empty search box, nothing to erase.
    SmartTube: only opened. Its search screen and hotkeys differ, so nothing is typed; yt_play then
    searches and plays through links, which SmartTube handles like the official app."""
    yt = yt_pkg()
    if is_smarttube(yt):
        yt_open()
        return f"opened SmartTube for '{query}'"
    if sh(f"pidof {yt}").strip():
        sh(f"am force-stop {yt}")
        time.sleep(0.5)
    yt_open()
    key("KEYCODE_SEARCH")
    time.sleep(1.5)
    type_text(query)
    return f"typed '{query}'"


def yt_more(text):
    """Type more into the search box (e.g. a Telegram choice: ' russian dub 4k'). SmartTube: nothing typed."""
    if is_smarttube():
        return ""
    type_text(text)
    return f"typed more '{text}'"


YT_SKIP = {"promotedVideoRenderer", "adSlotRenderer", "searchPyvRenderer", "reelShelfRenderer",
           "promotedSparklesWebRenderer", "shelfRenderer"}  # ads, Shorts and shelves
VIDEO_ID = re.compile(r"^[\w-]{11}$")


def _yt_walk(o):
    """Yield (videoId, title) of real videos in ytInitialData order, skipping ad / Shorts / shelf renderers."""
    if isinstance(o, dict):
        for k, v in o.items():
            if k in YT_SKIP:
                continue
            if k == "videoRenderer" and isinstance(v, dict) and v.get("videoId"):
                yield v["videoId"], "".join(r.get("text", "") for r in v.get("title", {}).get("runs", []))
            elif k == "lockupViewModel" and isinstance(v, dict) and v.get("contentType") == "LOCKUP_CONTENT_TYPE_VIDEO":
                yield v.get("contentId"), v.get("metadata", {}).get("lockupMetadataViewModel", {}).get("title", {}).get("content", "")
            else:
                yield from _yt_walk(v)
    elif isinstance(o, list):
        for x in o:
            yield from _yt_walk(x)


def parse_yt_results(html):
    """First real video (videoId, title) in a YouTube results page, or None."""
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.S)
    if not m:
        return None
    for vid, title in _yt_walk(json.loads(m.group(1))):
        if vid and VIDEO_ID.match(vid):
            return vid, title
    return None


def yt_first_video(query):
    """First real video in YouTube search, no ads or Shorts: (videoId, title) or None.
    On a TV the first result card is sometimes an ad."""
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)
    trace(f"GET {url}  (pick first non-ad video)")
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9", "Cookie": "SOCS=CAI"})  # SOCS=CAI: skips the consent page
    html = urllib.request.urlopen(req, timeout=10).read().decode("utf-8", "replace")
    pick = parse_yt_results(html)
    if pick:
        trace(f"  < first real video: {pick[1]} [{pick[0]}]")
    else:
        trace("  ! no video found in page")
    return pick


def yt_play(query, t0=None):
    """Second half: results page on screen (for the camera), then the first real video straight away via
    watch?v= (ads skipped). If the lookup failed: the old way, OK on the first card."""
    t0 = t0 or time.time()
    try:
        pick = yt_first_video(query)
    except Exception as e:
        trace(f"  ! search failed: {e!r}")
        pick = None
    q = urllib.parse.quote_plus(query)
    url = f"https://www.youtube.com/results?search_query={q}"
    yt = yt_pkg()
    sh(f"am start -a android.intent.action.VIEW -d '{url}' {yt}")
    time.sleep(5)
    if yt_profile_picker():
        sh(f"am start -a android.intent.action.VIEW -d '{url}' {yt}")
        time.sleep(5)
    if pick:
        sh(f"am start -a android.intent.action.VIEW -d 'https://www.youtube.com/watch?v={pick[0]}' {yt}")
    else:
        key("KEYCODE_DPAD_CENTER")
    for _ in range(14):
        time.sleep(1)
        st, pos = playback()
        if st == 3 and pos < 20000:
            name = f" -> {pick[1]}" if pick else ""
            return f"youtube playing '{query}'{name} in {time.time() - t0:.0f}s"
    return f"youtube '{query}': not confirmed playing (state={playback()})"


def youtube(query):
    """Open YouTube, type the query on screen, play the first real video (no ads)."""
    t0 = time.time()
    yt_prepare(query)   # visible on camera: the search box fills itself
    time.sleep(1.5)     # let the suggestions appear
    return yt_play(query, t0)


# ---------- media and volume ----------

def play_pause():
    key("KEYCODE_MEDIA_PLAY_PAUSE"); return "play/pause"


def pause():
    key("KEYCODE_MEDIA_PAUSE"); return "pause"


def resume():
    key("KEYCODE_MEDIA_PLAY"); return "play"


def skip_fwd():
    key("KEYCODE_MEDIA_FAST_FORWARD"); return "ff"


def skip_back():
    key("KEYCODE_MEDIA_REWIND"); return "rew"


def panel_on():
    """On-screen terminal strip (Termux:Float, CFG["panel"]). The window must hand focus back to the TV:
    a tap just left of the panel on the bottom row unfocuses it, otherwise the remote and our key presses
    would go into the terminal."""
    pn = CFG.get("panel") or {}
    x, y, h = int(pn.get("x", 1344)), int(pn.get("y", 0)), int(pn.get("h", 1080))
    key("KEYCODE_HOME")  # on a launcher the tap can at worst hit a harmless tab
    time.sleep(2.5)
    sh("am start -n com.termux.window/.TermuxFloatActivity")
    time.sleep(4)
    sh(f"input tap {max(0, x - 4)} {y + h - 1}")
    return "panel on"


def panel_off():
    sh("am force-stop com.termux.window")
    return "panel off"


def next_track():
    key("KEYCODE_MEDIA_NEXT"); return "next"


def prev_track():
    key("KEYCODE_MEDIA_PREVIOUS"); return "prev"


def channel_up():
    key("KEYCODE_CHANNEL_UP"); return "channel up"


def channel_down():
    key("KEYCODE_CHANNEL_DOWN"); return "channel down"


def channel(num):
    """Channel number via remote digit keys (works in the channels app while a broadcast is on)."""
    digits = [f"KEYCODE_{d}" for d in str(int(num))[:3]]
    key(*digits)
    return f"channel {num}"


def set_volume(level):
    """Volume 0-25 (Android scale). Press louder/quieter the needed number of times."""
    level = max(0, min(25, int(level)))
    cur = music_volume()
    if cur < 0:
        return "volume unknown"
    diff = level - cur
    if diff:
        key(*(["KEYCODE_VOLUME_UP"] * diff if diff > 0 else ["KEYCODE_VOLUME_DOWN"] * -diff))
    return f"volume {music_volume()}/25"


def captions():
    key("KEYCODE_CAPTIONS"); return "captions toggle"


_APPS_CACHE = {"t": 0, "pkgs": []}


def installed_apps():
    """Packages of apps that can be launched on the TV (cached 60 s). Every person has a different set."""
    if time.time() - _APPS_CACHE["t"] > 60:
        out = sh("cmd package query-activities -a android.intent.action.MAIN -c android.intent.category.LEANBACK_LAUNCHER")
        _APPS_CACHE["pkgs"] = sorted(set(re.findall(r"packageName=([\w.]+)", out)))
        _APPS_CACHE["t"] = time.time()
    return _APPS_CACHE["pkgs"]


def music_volume():
    m = re.search(r"400 \(hdmi\): (\d+)", sh("dumpsys audio | grep -A6 '^- STREAM_MUSIC:'"))
    return int(m.group(1)) if m else -1


def muted():
    return "Muted: true" in sh("dumpsys audio | grep -A2 '^- STREAM_MUSIC:'")


def vol_up(n=3):
    key(*["KEYCODE_VOLUME_UP"] * int(n or 3)); return f"volume {music_volume()}/25"


def vol_down(n=3):
    key(*["KEYCODE_VOLUME_DOWN"] * int(n or 3)); return f"volume {music_volume()}/25"


def mute():
    if not muted():
        key("KEYCODE_VOLUME_MUTE")
    return "muted"


def unmute():
    if muted():
        key("KEYCODE_VOLUME_MUTE")
    return "unmuted"


# ---------- navigation and apps ----------

def leave_yt_player():
    """A video is open in YouTube: pause and leave the player. Otherwise the next visit to YouTube
    resumes the old video instead of opening clean."""
    if focus() in YOUTUBE_APPS and playback()[0] in (2, 3):
        key("KEYCODE_MEDIA_PAUSE")
        time.sleep(0.5)
        key("KEYCODE_BACK")
        time.sleep(1)


def home():
    """Home = the screen with the list of apps.
    Plain launchers: the HOME key is enough. Operator launchers with tabs (EON and similar) open on a
    "Home" tab with live TV; config home_apps_tab_steps = N moves focus N tabs right to "Apps"."""
    wake()
    leave_yt_player()
    key("KEYCODE_HOME")
    steps = int(CFG.get("home_apps_tab_steps") or 0)
    if steps <= 0:
        return "home"
    time.sleep(2.5)
    key("KEYCODE_DPAD_UP", "KEYCODE_DPAD_UP", *["KEYCODE_DPAD_LEFT"] * (steps + 1))  # leftmost tab
    time.sleep(0.5)
    key(*["KEYCODE_DPAD_RIGHT"] * steps)
    return f"home: apps tab (+{steps})"


def back():
    key("KEYCODE_BACK"); return "back"


def open_app(name):
    wake()
    if name == "settings":
        sh("am start -a android.settings.SETTINGS")
        return "settings"
    if name == "channels" and not CHANNELS:
        return "no live TV app configured (config channels_app)"
    if name == "youtube":
        pkg = yt_pkg()
    else:
        pkg = APPS.get(name) or (name if name in installed_apps() else None)  # only real packages go into the shell
    if not pkg:
        return f"no app {name!r}"
    sh(f"monkey -p {pkg} -c android.intent.category.LEANBACK_LAUNCHER 1")
    if pkg == YOUTUBE_OFFICIAL:
        time.sleep(6)
        yt_profile_picker()
    return f"open {pkg}"


def saver():
    wake()
    sh(f"am start -a android.intent.action.VIEW -d {SCREENSAVER} {BROWSER}")
    return "screensaver"


def browser_page(url):
    wake()
    sh(f"am start -a android.intent.action.VIEW -d '{url}' {BROWSER}")


YT_URL = re.compile(r"^https?://(www\.|m\.)?(youtube\.com/(watch|shorts/|live/)|youtu\.be/)", re.I)


def open_url(url):
    """Open a link. YouTube links go straight to the YouTube app (the video plays), the rest to TV Bro.
    The URL comes from chat, so only safe characters are allowed."""
    if not SAFE_URL.match(url or ""):
        return f"bad url {url!r}"
    if YT_URL.match(url):
        wake()
        yt = yt_pkg()
        sh(f"am start -a android.intent.action.VIEW -d '{url}' {yt}")
        time.sleep(5)
        if yt_profile_picker():  # cold start: "Who is watching?" screen, then the link again
            sh(f"am start -a android.intent.action.VIEW -d '{url}' {yt}")
            time.sleep(4)
        for _ in range(10):
            if playback()[0] == 3:
                return f"youtube link playing {url}"
            time.sleep(1)
        return f"youtube link opened, not confirmed playing {url}"
    browser_page(url)
    return f"browser {url}"


# ---------- power and HDMI-CEC ----------

def tv_off():
    """Pause, then put the box to sleep. The box turns the TV off itself over HDMI-CEC (mAutoTvOff=true).
    Termux holds a wake-lock, so the butler stays online and can wake it."""
    key("KEYCODE_MEDIA_PAUSE")
    time.sleep(0.5)
    key("KEYCODE_SLEEP")
    return "sleep + CEC standby"


def tv_on():
    """Wake the box: CEC One Touch Play turns the TV on and switches its input to the box."""
    key("KEYCODE_WAKEUP")
    time.sleep(1)
    return "wake + CEC one touch play"


def input_hdmi():
    """Switch the TV input to the box: CEC One Touch Play fires on wake-up."""
    if awake():
        key("KEYCODE_SLEEP")
        time.sleep(3)
    key("KEYCODE_WAKEUP")
    return "CEC active source"


# ---------- USB ----------

def usb_roots():
    """Paths of mounted USB sticks: /storage/XXXX-XXXX."""
    out = sh("sm list-volumes public")
    return [f"/storage/{m}" for m in re.findall(r"public:\S+ mounted (\S+)", out) if m != "null"]


VIDEO_EXT = (".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".ts")


def usb_files():
    files = []
    for root in usb_roots():
        for line in sh(f"find '{root}' -maxdepth 3 -type f 2>/dev/null").splitlines():
            if line.lower().endswith(VIDEO_EXT):
                files.append(line.strip())
    return files


def usb_play(title=None):
    q = urllib.parse.quote(title or "")
    browser_page(f"{LIB_URL}?q={q}&autoplay={1 if title else 0}")
    return f"usb library '{title or ''}'"


def status():
    mem = sh("grep MemAvailable /proc/meminfo").split()
    up = float(sh("cat /proc/uptime").split()[0])
    return f"free RAM {int(mem[1]) // 1024} MB, uptime {up / 3600:.1f} h, volume {music_volume()}/25"

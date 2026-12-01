"""Settings for TV Butler.

All box-specific values live in ~/tv-butler/config.json (written by install.sh).
Anything missing there falls back to the defaults below, so the code never
needs editing to run on another TV box.
"""
import json
import os
import re
import secrets
import time

BUTLER_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("TV_BUTLER_HOME") or os.path.dirname(BUTLER_DIR)
CONFIG_FILE = os.path.join(ROOT, "config.json")

DEFAULTS = {
    "port": 8099,                       # HTTP API for the Telegram bot (needs the API token, see api_token())
    "host": "127.0.0.1",                # "0.0.0.0" opens the API to the home network (phone Shortcut)
    "telegram_owner_id": "",            # numeric Telegram user id(s) the bot obeys: "123" or ["123", "456"]
    "youtube_app": "",                  # "" = auto: SmartTube if installed, else official YouTube; or a package name
    "update_branch": "",                # git branch /update pulls; "" = the branch the box is on now
    "llm_port": 8081,                   # llama-server, localhost only
    "model_path": os.path.join(ROOT, "models", "model.gguf"),
    "model_id": "",                     # catalog id, informational
    "threads": 4,
    "ctx": 1024,
    "no_repack": False,                 # True on 32-bit ARM: repack kernels there are scalar and 4x slower
    "adb_serial": "127.0.0.1:5555",     # how the box sees itself over adb
    "channels_app": "",                 # live TV app package, if the box has one
    "home_apps_tab_steps": 0,           # >0: launcher with tabs (EON): steps right to the Apps tab
    "reply_lang": "en",                 # en | ru | "" (owner's language)
    "persona": "rude",                  # rude | polite
    "bedtime": "23:30",
    "kids_bedtime": "21:00",
    "kids_limit_min": 60,
    "roast": "bank",                    # bank | model: who writes the line for commands
    "voice": True,                      # speak aloud; "voice off" / "voice on" commands toggle it
    "ask_settings": True,               # movie from Telegram: ask audio/quality/subtitles with buttons
    "trace": False,                     # True: write every adb command / parse / LLM call to ROOT/logs/trace.log
    "log_max_bytes": 1_000_000,         # butler.log is rotated to butler.log.1 past this size
    "panel": {"x": 1344, "y": 0, "w": 576, "h": 1080},  # on-screen terminal strip (Termux:Float), screen pixels
    "tts_stream": "MUSIC",              # Android audio stream for speech (ALARM is usually far louder)
}


def load():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        pass
    except Exception as e:  # broken file: run on defaults, say why
        print(f"config.json unreadable, using defaults: {e!r}")
    return cfg


def save(cfg):
    tmp = CONFIG_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_FILE)


OWNER_ID_RX = re.compile(r"[0-9]{3,20}")


def owner_ids(cfg=None):
    """(ids, bad) from telegram_owner_id: one id, a list of ids, or ids separated by commas or spaces.
    ids is a tuple of digit strings. Any bad entry makes ids empty: a typo must not leave a stranger's
    number in the list or silently drop someone, so the bot stays off until it is fixed."""
    v = (cfg if cfg is not None else CFG).get("telegram_owner_id")
    if isinstance(v, (list, tuple)):
        parts = [str(x).strip() for x in v]
    else:
        parts = re.split(r"[\s,;]+", str(v if v is not None else "").strip())
    parts = [p for p in parts if p]
    bad = [p for p in parts if not OWNER_ID_RX.fullmatch(p)]
    if bad:
        return (), bad
    return tuple(dict.fromkeys(parts)), []


# YouTube apps the butler can drive, in auto-pick order. SmartTube (github.com/yuliskov/SmartTube) takes the
# same youtube.com/watch?v= and /results?search_query= links as the official app.
YOUTUBE_OFFICIAL = "com.google.android.youtube.tv"
SMARTTUBE_APPS = ("org.smarttube.stable", "org.smarttube.beta", "app.smarttube.fdroid",
                  "com.liskovsoft.smarttubetv", "com.liskovsoft.smarttubetv.beta")
YOUTUBE_APPS = SMARTTUBE_APPS + (YOUTUBE_OFFICIAL,)

CONF_DIR = os.environ.get("TV_BUTLER_CONF") or os.path.expanduser("~/.config/tv-butler")
API_TOKEN_FILE = os.path.join(CONF_DIR, "api_token")
TOKEN_HEADER = "X-Butler-Token"


def api_token():
    """Shared secret for the HTTP API. Created once (mode 600) by whichever process asks first;
    the butler and its clients (Telegram bot, start.sh, install.sh) all read the same file."""
    os.makedirs(CONF_DIR, mode=0o700, exist_ok=True)
    try:
        fd = os.open(API_TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # only one creator wins
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(secrets.token_urlsafe(32))
    except FileExistsError:
        pass
    for _ in range(20):  # the other process may still be writing it
        with open(API_TOKEN_FILE, encoding="utf-8") as f:
            tok = f.read().strip()
        if tok:
            return tok
        time.sleep(0.05)
    raise RuntimeError(f"empty API token file: {API_TOKEN_FILE}")


CFG = load()

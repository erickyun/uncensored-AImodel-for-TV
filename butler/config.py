"""Settings for TV Butler.

All box-specific values live in ~/tv-butler/config.json (written by install.sh).
Anything missing there falls back to the defaults below, so the code never
needs editing to run on another TV box.
"""
import json
import os

BUTLER_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("TV_BUTLER_HOME") or os.path.dirname(BUTLER_DIR)
CONFIG_FILE = os.path.join(ROOT, "config.json")

DEFAULTS = {
    "port": 8099,                       # HTTP API for the phone / Telegram bot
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
    "trace": True,                      # write every adb command / parse / LLM call to ROOT/logs/trace.log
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


CFG = load()

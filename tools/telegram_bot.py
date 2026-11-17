#!/usr/bin/env python
"""Telegram front door for TV Butler.

Plain text -> the butler (TV commands or chat), reply comes back in the chat.
Only the first person who sends /start becomes the owner; everyone else is ignored.
Token: ~/.config/tv-butler/telegram_token (install.sh asks for it; create a bot with @BotFather).
Messages travel through Telegram's servers, so this door needs internet (the phone Shortcut does not).
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "butler"))
from config import CFG  # noqa: E402

CONF_DIR = os.path.expanduser("~/.config/tv-butler")
TOKEN = open(os.path.join(CONF_DIR, "telegram_token")).read().strip()
OWNER_FILE = os.path.join(CONF_DIR, "telegram_owner")
API = f"https://api.telegram.org/bot{TOKEN}/"
BUTLER = f"http://127.0.0.1:{CFG['port']}"
HELP = ("Write to me like to a person: 'play Dune and turn off in 2 hours', 'louder', "
        "'open Netflix', a YouTube link, or just chat. /status shows if everything is up.")


def api(method, **params):
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(API + method, data=data, timeout=70) as r:
        return json.load(r)


def butler_say(text):
    body = json.dumps({"text": text, "chat": "telegram"}).encode()
    req = urllib.request.Request(BUTLER + "/say", body, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=200) as r:
            return json.load(r).get("reply") or "Done."
    except Exception as e:
        return f"The butler is not answering ({e.__class__.__name__}). Try /status."


def status():
    try:
        with urllib.request.urlopen(BUTLER + "/state", timeout=10) as r:
            s = json.load(r)
        return (f"Butler: up. Persona {s.get('persona')}, kids mode {'on' if s.get('kids') else 'off'}, "
                f"sleep timer {s.get('timer_left_min') or 'off'}, internet {'yes' if s.get('online') else 'no'}.")
    except Exception as e:
        return f"Butler: down ({e.__class__.__name__}). On the box run: sh ~/tv-butler/start.sh restart"


def handle(text):
    t = text.strip()
    cmd = t.split()[0].lower() if t else ""
    if cmd in ("/start", "/help"):
        return HELP
    if cmd == "/status":
        return status()
    if t.startswith("/"):
        return "Unknown command. " + HELP
    return butler_say(t)


def main():
    owner = open(OWNER_FILE).read().strip() if os.path.exists(OWNER_FILE) else None
    offset = 0
    while True:
        try:
            updates = api("getUpdates", offset=offset, timeout=60).get("result", [])
        except Exception:
            time.sleep(5)
            continue
        for u in updates:
            offset = u["update_id"] + 1
            msg = u.get("message") or {}
            chat = str(msg.get("chat", {}).get("id", ""))
            text = msg.get("text")
            if not chat or not text:
                continue
            if owner is None and text.strip().lower().startswith("/start"):
                owner = chat
                os.makedirs(CONF_DIR, exist_ok=True)
                with open(OWNER_FILE, "w") as f:
                    f.write(owner)
            if chat != owner:
                continue  # not the owner: stay silent
            if not text.startswith("/"):
                try:
                    api("sendChatAction", chat_id=chat, action="typing")
                except Exception:
                    pass
            try:
                reply = handle(text)
            except Exception as e:
                reply = f"Error: {e}"
            try:
                api("sendMessage", chat_id=chat, text=reply)
            except Exception:
                pass


if __name__ == "__main__":
    main()

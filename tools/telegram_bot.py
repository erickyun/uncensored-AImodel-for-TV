#!/usr/bin/env python
"""Telegram front door for TV Butler.

Plain text -> the butler (TV commands or chat), reply comes back in the chat.
Only the owners set in config.json ("telegram_owner_id": one numeric Telegram user id or a list) are
obeyed, each only in their own private chat with the bot; everyone else and every group is ignored.
Without a valid owner id the bot refuses to start. Token: ~/.config/tv-butler/telegram_token (install.sh asks for both).
Messages travel through Telegram's servers, so this door needs internet (the phone Shortcut does not).
"""
import json
import os
import socket
import sys
import time
import urllib.parse
import urllib.request

# Force IPv4 for DNS: on some boxes IPv6 connects to api.telegram.org hung for 40-80 s
# (IPv4: 15/15 requests under 0.7 s), so replies took a minute or more.
_getaddrinfo = socket.getaddrinfo


def _ipv4_first(host, port, family=0, type=0, proto=0, flags=0):
    res = _getaddrinfo(host, port, family, type, proto, flags)
    v4 = [r for r in res if r[0] == socket.AF_INET]
    return v4 or res


socket.getaddrinfo = _ipv4_first

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "butler"))
from config import CFG, CONF_DIR, TOKEN_HEADER, api_token, owner_ids  # noqa: E402

BUTLER = f"http://127.0.0.1:{CFG['port']}"
TOKEN = API = BUTLER_TOKEN = ""  # set in main(): importing this module (tests) needs no files
HELP = ("Write to me like to a person: 'play Dune and turn off in 2 hours', 'louder', "
        "'open Netflix', a YouTube link, or just chat. /status shows if everything is up.")


def from_owner(obj, chat, owners):
    """A message or button press counts only if an owner sent it in their own private chat with the bot.
    A button therefore only works for the owner it was sent to."""
    sender = str((obj.get("from") or {}).get("id", ""))
    return bool(owners) and sender in owners \
        and chat.get("type") == "private" and str(chat.get("id", "")) == sender


def api(method, **params):
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(API + method, data=data, timeout=70) as r:
        return json.load(r)


def butler_say(text):
    """Reply text, or the full dict when the butler wants to ask settings ("ask" key)."""
    body = json.dumps({"text": text, "chat": "telegram"}).encode()
    req = urllib.request.Request(BUTLER + "/say", body, {"Content-Type": "application/json", TOKEN_HEADER: BUTLER_TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=200) as r:
            d = json.load(r)
        return d if d.get("ask") else (d.get("reply") or "Done.")
    except Exception as e:
        return f"The butler is not answering ({e.__class__.__name__}). Try /status."


def butler_choose(aid, value):
    body = json.dumps({"id": aid, "value": value}).encode()
    req = urllib.request.Request(BUTLER + "/choose", body, {"Content-Type": "application/json", TOKEN_HEADER: BUTLER_TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except Exception as e:
        return {"reply": f"The butler is not answering ({e.__class__.__name__}). Try /status.", "done": True}


def ask_message(chat, ask):
    """Send one question as an inline keyboard: callback_data = ask:<id>:<value>."""
    buttons = [{"text": label, "callback_data": f"ask:{ask['id']}:{value}"} for label, value in ask["options"]]
    api("sendMessage", chat_id=chat, text=f"{ask['text']}  ({ask['step']}/{ask['of']})",
        reply_markup=json.dumps({"inline_keyboard": [buttons]}))


def on_callback(cb, owners):
    """A pressed button: owners only, edit the question to the answer, send the next one."""
    msg = cb.get("message") or {}
    chat = str(msg.get("chat", {}).get("id", ""))
    try:
        api("answerCallbackQuery", callback_query_id=cb["id"])
    except Exception:
        pass
    data = cb.get("data") or ""
    if not from_owner(cb, msg.get("chat") or {}, owners) or not data.startswith("ask:"):
        return
    try:
        _, aid, value = data.split(":", 2)
    except ValueError:
        return
    label = value
    for row in (msg.get("reply_markup", {}).get("inline_keyboard") or []):
        for b in row:
            if b.get("callback_data") == data:
                label = b.get("text", value)
    question = (msg.get("text") or "").rsplit("  (", 1)[0]
    try:
        api("editMessageText", chat_id=chat, message_id=msg["message_id"], text=f"{question}  -> {label}")
    except Exception:
        pass
    res = butler_choose(aid, value)
    try:
        if res.get("ask"):
            ask_message(chat, res["ask"])
        else:
            api("sendMessage", chat_id=chat, text=res.get("reply") or "Done.")
    except Exception:
        pass


def status():
    try:
        req = urllib.request.Request(BUTLER + "/state", headers={TOKEN_HEADER: BUTLER_TOKEN})
        with urllib.request.urlopen(req, timeout=10) as r:
            s = json.load(r)
        return (f"Butler: up. Persona {s.get('persona')}, kids mode {'on' if s.get('kids') else 'off'}, "
                f"sleep timer {s.get('timer_left_min') or 'off'}, internet {'yes' if s.get('online') else 'no'}.")
    except Exception as e:
        return f"Butler: down ({e.__class__.__name__}). On the box run: sh ~/tv-butler/start.sh restart"


def handle(text):
    """Returns reply text, or the butler dict with an "ask" question."""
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
    global TOKEN, API, BUTLER_TOKEN
    owners, bad = owner_ids()
    if bad:
        sys.exit(f"telegram_owner_id in config.json has entries that are not Telegram user ids: {bad}. "
                 "Fix them (digits only). The bot will not start until then.")
    if not owners:
        sys.exit("telegram_owner_id is not set in config.json (your numeric Telegram user id, ask @userinfobot). "
                 "Run install.sh again or add it by hand. The bot will not start without it.")
    print(f"owners: {len(owners)}", flush=True)
    TOKEN = open(os.path.join(CONF_DIR, "telegram_token")).read().strip()
    API = f"https://api.telegram.org/bot{TOKEN}/"
    BUTLER_TOKEN = api_token()
    offset = 0
    while True:
        try:
            updates = api("getUpdates", offset=offset, timeout=60).get("result", [])
        except Exception:
            time.sleep(5)
            continue
        for u in updates:
            offset = u["update_id"] + 1
            if u.get("callback_query"):
                on_callback(u["callback_query"], owners)
                continue
            msg = u.get("message") or {}
            chat = str(msg.get("chat", {}).get("id", ""))
            text = msg.get("text")
            if not chat or not text:
                continue
            if not from_owner(msg, msg.get("chat") or {}, owners):
                continue  # not the owner, or not a private chat: stay silent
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
                if isinstance(reply, dict):  # the butler asks for settings: reply text, then the first question
                    api("sendMessage", chat_id=chat, text=reply.get("reply") or "Done.")
                    ask_message(chat, reply["ask"])
                else:
                    api("sendMessage", chat_id=chat, text=reply)
            except Exception:
                pass


if __name__ == "__main__":
    main()

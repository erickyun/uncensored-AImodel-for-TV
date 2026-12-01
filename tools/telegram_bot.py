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
        "'open Netflix', a YouTube link, or just chat.\n"
        "/remote: buttons for volume, playback, Home, TV on/off\n"
        "/screenshot: what is on the TV right now\n"
        "/status: is everything up")
SCREENSHOT_FAILED = "Could not take a screenshot. Is adb connected? Try /status."
# the /remote keyboard: (label, command) rows; commands must be in the butler's REMOTE_CMDS (or "screenshot")
REMOTE_KEYS = [
    [("🔉 Vol −", "vol_down"), ("🔇 Mute", "mute"), ("🔊 Vol +", "vol_up")],
    [("⏪ Rewind", "skip_back"), ("⏯ Play/Pause", "play_pause"), ("⏩ Forward", "skip_fwd")],
    [("↩️ Back", "back"), ("🏠 Home", "home"), ("📸 Screenshot", "screenshot")],
    [("📺 TV on", "tv_on"), ("⏻ TV off", "tv_off")],
]
REMOTE_ALLOWED = {cmd for row in REMOTE_KEYS for _, cmd in row}


def remote_keyboard():
    return {"inline_keyboard": [[{"text": label, "callback_data": f"rc:{cmd}"} for label, cmd in row]
                                for row in REMOTE_KEYS]}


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


def butler_remote(cmd):
    """Press one remote key on the butler. Returns a short text for the popup."""
    body = json.dumps({"cmd": cmd}).encode()
    req = urllib.request.Request(BUTLER + "/remote", body, {"Content-Type": "application/json", TOKEN_HEADER: BUTLER_TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return str(json.load(r).get("res") or "Done.")[:190]
    except Exception as e:
        return f"The butler is not answering ({e.__class__.__name__}). Try /status."


def butler_screenshot():
    """PNG bytes of the TV screen, or None."""
    req = urllib.request.Request(BUTLER + "/screenshot", headers={TOKEN_HEADER: BUTLER_TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            png = r.read()
    except Exception:
        return None
    return png if png.startswith(b"\x89PNG") else None


def send_photo(chat, png, caption=""):
    """sendPhoto with a multipart upload (standard library only)."""
    boundary = "tvbutler" + os.urandom(8).hex()
    parts = []
    for name, value in (("chat_id", str(chat)), ("caption", caption)):
        if value:
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="screen.png"\r\n'
                 f"Content-Type: image/png\r\n\r\n".encode() + png + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(API + "sendPhoto", b"".join(parts),
                                 {"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=70) as r:
        return json.load(r)


def send_screenshot(chat):
    png = butler_screenshot()
    if png:
        send_photo(chat, png, "TV screen")
    else:
        api("sendMessage", chat_id=chat, text=SCREENSHOT_FAILED)


def deliver(chat, reply):
    """Send what handle() returned: text, a butler dict with a question, the remote, or a screenshot."""
    if isinstance(reply, tuple) and reply[0] == "remote":
        api("sendMessage", chat_id=chat, text="Remote", reply_markup=json.dumps(remote_keyboard()))
    elif isinstance(reply, tuple) and reply[0] == "photo":
        if reply[1]:
            send_photo(chat, reply[1], "TV screen")
        else:
            api("sendMessage", chat_id=chat, text=SCREENSHOT_FAILED)
    elif isinstance(reply, dict):  # the butler asks for settings: reply text, then the first question
        api("sendMessage", chat_id=chat, text=reply.get("reply") or "Done.")
        ask_message(chat, reply["ask"])
    else:
        api("sendMessage", chat_id=chat, text=reply)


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


def on_remote(cb, chat, cmd):
    """A remote key: run it, show the result as a popup; the keyboard message stays as it is."""
    if cmd == "screenshot":
        try:
            api("answerCallbackQuery", callback_query_id=cb["id"], text="Taking a screenshot...")
        except Exception:
            pass
        send_screenshot(chat)
        return
    res = butler_remote(cmd)
    try:
        api("answerCallbackQuery", callback_query_id=cb["id"], text=res)
    except Exception:
        pass


def on_callback(cb, owners):
    """A pressed button: owners only. Remote keys (rc:) or settings questions (ask:)."""
    msg = cb.get("message") or {}
    chat = str(msg.get("chat", {}).get("id", ""))
    data = cb.get("data") or ""
    if data.startswith("rc:") and data[3:] in REMOTE_ALLOWED and from_owner(cb, msg.get("chat") or {}, owners):
        return on_remote(cb, chat, data[3:])
    try:
        api("answerCallbackQuery", callback_query_id=cb["id"])
    except Exception:
        pass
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
    if cmd == "/remote":
        return ("remote", None)
    if cmd == "/screenshot":
        return ("photo", butler_screenshot())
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
                deliver(chat, reply)
            except Exception:
                pass


if __name__ == "__main__":
    main()

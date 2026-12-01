#!/usr/bin/env python
"""AI butler for a TV box. Works without internet.

iPhone sends a phrase -> brain.py parses it into a chain of commands -> hands.py presses buttons
via local adb -> the butler answers with a line (reply bank or local model),
speaks it aloud (Termux:API, Google TTS) and shows it as a banner.

GET  /say?q=text      reply JSON {"reply": ..., "actions": [...], "ms": ...}
POST /say {"text": "..."}
GET  /state, /ping, /set?persona=rude|polite&kids=1|0&roast=bank|model&bedtime=23:30
GET  /lib/...         offline media library for TV Bro (video from the USB stick)
Answers only the home network (192.168.*, 10.*, 127.*).
"""
import hmac
import json
import queue
import os
import random
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import brain
import hands
from config import CFG, ROOT, SMARTTUBE_APPS, TOKEN_HEADER, YOUTUBE_APPS, api_token

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web")
LOG = os.path.join(ROOT, "butler.log")
STATE_FILE = os.path.join(ROOT, "state.json")
PORT = int(CFG["port"])
HOST = str(CFG.get("host") or "127.0.0.1")
API_TOKEN = ""  # read in __main__ (importing this module, e.g. in tests, touches no files); empty = refuse all
LOG_MAX = int(CFG.get("log_max_bytes") or 1_000_000)
# read-only paths the USB library page (opened in the TV browser) loads without a token
OPEN_PREFIXES = ("/lib/", "/media/")
LLM = f"http://127.0.0.1:{CFG['llm_port']}/v1/chat/completions"
PERSONA = json.load(open(os.path.join(HERE, "persona.json"), encoding="utf-8"))

DEFAULT_STATE = {
    "persona": CFG["persona"],          # rude | polite
    "roast": CFG["roast"],          # bank: canned reply for the command, model: the model writes it
    "kids": False,
    "kids_limit_min": int(CFG["kids_limit_min"]),     # kids mode limit, minutes
    "kids_since": 0,
    "bedtime": CFG["bedtime"],       # bedtime for adults
    "kids_bedtime": CFG["kids_bedtime"],  # bedtime in kids mode
    "bedtime_done": "",       # date when bedtime already fired
    "timer_at": 0,            # unix time when the sleep timer fires, 0 = none
    "reply_lang": CFG["reply_lang"],       # en: reply in English (the box has only an English voice), "" = owner's language
    "voice": bool(CFG["voice"]),          # speak aloud ("voice off" / "voice on" commands)
    "ask_settings": bool(CFG["ask_settings"]),  # movie from Telegram: ask audio/quality/subtitles with buttons
}
STATE = dict(DEFAULT_STATE)
LOCK = threading.Lock()
WORK = threading.Lock()       # TV actions run strictly one at a time
BANNER = {"id": 0, "text": ""}
HIST = {}                     # chat memory: chat -> [(question, answer), ...]
HIST_N = 0                    # chat memory off: with it a reply takes 23-30 s (sometimes 87 s), without it 11-16 s

HORROR = re.compile(r"horror|scary|ужас|хоррор|страш|пила\b|\bsaw\b|заклят|conjuring|кошмар|nightmare|зомби|zombie|астрал|insidious|крик\b|scream", re.I)
RU_QUERY = [  # only EMPTY requests with no title ("play music"): what to search for
    (r"^(что-?нибудь\s+)?(страшн\w*|ужас\w*|хоррор\w*)$", "horror movie trailer"),
    (r"^(что-?нибудь\s+)?(смешн\w*|приколы|юмор)$", "funny videos"),
    (r"^(что-?нибудь\s+)?(мульт\w*)$", "cartoons"),
    (r"^(что-?нибудь\s+)?(музык\w*|песн\w*|послушать)$", "music"),
    (r"^(новост\w*)$", "news"),
]
# wrapper words before a title: "song X", "clip X", "movie X" -> search just X
FILLER = re.compile(r"^(песн\w*|трек\w*|клип\w*|видео|ролик\w*|фильм\w*|сериал\w*|мультфильм\w*|song|track|video|movie|clip)\s+", re.I)


def log(**kw):
    try:  # keep the event log small on the TV's storage: one rotation, butler.log.1
        if os.path.getsize(LOG) > LOG_MAX:
            os.replace(LOG, LOG + ".1")
    except OSError:
        pass
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": time.strftime("%H:%M:%S"), **kw}, ensure_ascii=False) + "\n")


def load_state():
    if not os.path.exists(STATE_FILE):
        return
    try:
        STATE.update(json.load(open(STATE_FILE, encoding="utf-8")))
    except Exception as e:
        log(event="state_load_error", err=repr(e))


def save_state():
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(STATE, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_FILE)  # atomic: a power loss leaves no truncated file


ALLOWED = {"persona": ("rude", "polite"), "roast": ("bank", "model"), "reply_lang": ("en", "ru", "")}
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


# ---------- voice and banner ----------

HAS_TTS = bool(shutil.which("termux-tts-speak"))
HAS_TOAST = bool(shutil.which("termux-toast"))


def show(text):
    BANNER["id"] += 1
    BANNER["text"] = text
    if HAS_TOAST:
        subprocess.Popen(["termux-toast", "-g", "bottom", "-b", "#111111", "-c", "#ffffff", text],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


TRANSLIT = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                    ["a", "b", "v", "g", "d", "e", "yo", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s",
                     "t", "u", "f", "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "yu", "ya"]))


def translit(text):
    """Cyrillic to Latin: the box has only an English voice and cannot read Russian letters."""
    out = []
    for ch in text:
        t = TRANSLIT.get(ch.lower())
        out.append(ch if t is None else (t.capitalize() if ch.isupper() else t))
    return "".join(out)


SAY_Q = queue.Queue()


TTS_PROCS = {}  # language -> long-running termux-tts-speak


def _tts_proc(loc):
    """One long-running TTS process per language: with no text, termux-tts-speak reads lines from stdin
    and speaks each one. The voice is not reconnected for every phrase (that took ~10 s and hung)."""
    p = TTS_PROCS.get(loc)
    if p is None or p.poll() is not None:
        p = subprocess.Popen(["termux-tts-speak", "-l", loc[:2], "-r", "1.0", "-s", CFG["tts_stream"]],  # MUSIC: ALARM is too loud (checked by the owner)
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        TTS_PROCS[loc] = p
    return p


def _speaker():
    """Send phrases one by one to the long-running TTS process. If it died, restart it and repeat the phrase."""
    while True:
        said, loc = SAY_Q.get()
        line = " ".join(said.split()) + "\n"  # one phrase = one line
        for attempt in (1, 2):
            try:
                p = _tts_proc(loc)
                p.stdin.write(line.encode("utf-8"))
                p.stdin.flush()
                break
            except Exception as e:
                log(event="tts_error", attempt=attempt, err=repr(e))
                TTS_PROCS.pop(loc, None)


def speak(text, lang, force=False):
    show(text)
    if not (STATE.get("voice", True) or force):
        return  # voice switched off by the owner: banner only
    if HAS_TTS and text:
        loc = "ru-RU" if lang == "ru" else "en-US"
        said = translit(text) if loc == "en-US" else text  # banner in Russian, voice in Latin letters
        while SAY_Q.qsize() > 2:  # do not pile up the queue: drop old phrases
            try:
                SAY_Q.get_nowait()
            except queue.Empty:
                break
        SAY_Q.put((said, loc))


# ---------- model ----------

def ask_llm(text, lang, action="", history=None):
    """One reply from the local model. The prefix (system + few-shot) is shared by both languages,
    so the prompt cache always hits; the language is hinted at the end of the message."""
    p = PERSONA[STATE["persona"]]
    msgs = [{"role": "system", "content": p["system"]}]
    for f in p["fewshot"]:
        fl = "Russian" if re.search("[а-яё]", f["user"].lower()) else "English"
        msgs += [{"role": "user", "content": f"{f['user']}\n[done: {f['action']}] [reply in {fl}]"},
                 {"role": "assistant", "content": f["reply"]}]
    tl = "Russian" if lang == "ru" else "English"
    for q, a in ((history or [])[-HIST_N:] if HIST_N > 0 else []):  # earlier chat messages
        msgs += [{"role": "user", "content": f"{q}\n[done: none, chat] [reply in {tl}]"},
                 {"role": "assistant", "content": a}]
    msgs.append({"role": "user", "content": f"{text}\n[done: {action or 'none, chat'}] [reply in {tl}]"})
    body = {"messages": msgs, "max_tokens": 32, "temperature": 0.7,
            "chat_template_kwargs": {"enable_thinking": False}}
    req = urllib.request.Request(LLM, json.dumps(body).encode(), {"Content-Type": "application/json"})
    hands.trace(f"POST {LLM}", f"llm request: {len(msgs)} messages, max_tokens 32, temp 0.7",
                *[f"  [{m['role']}] {m['content'][:110]}" for m in msgs])
    with urllib.request.urlopen(req, timeout=180) as r:
        out = json.load(r)
    tm = out.get("timings", {})
    hands.trace(f"llm prompt {tm.get('prompt_n')} tok @ {tm.get('prompt_per_second', 0):.1f} tok/s, "
                f"gen {tm.get('predicted_n')} tok @ {tm.get('predicted_per_second', 0):.2f} tok/s",
                "llm out: " + out["choices"][0]["message"]["content"][:200])
    line = out["choices"][0]["message"]["content"].strip().split("\n")[0].strip(" \"'«»")
    line = re.sub(r"[\U0001F000-\U0001FFFF☀-➿]", "", line).strip()
    ru = len(re.findall("[а-яё]", line.lower())) > len(re.findall("[a-z]", line.lower()))
    ok = line and ru == (lang == "ru") and len(line.split()) <= 18
    return (line if ok else ""), out.get("timings", {})


def bank_line(key, lang):
    lines = PERSONA[STATE["persona"]]["bank"].get(key, {}).get(lang) or []
    return random.choice(lines) if lines else ""


# ---------- network ----------

_ONLINE = {"t": 0, "v": True}


def online():
    """Is the internet up. Cached for 5 s so it is not checked on every command."""
    if time.time() - _ONLINE["t"] > 5:
        try:
            socket.create_connection(("8.8.8.8", 53), timeout=1.2).close()
            _ONLINE["v"] = True
        except OSError:
            _ONLINE["v"] = False
        _ONLINE["t"] = time.time()
    return _ONLINE["v"]


# ---------- actions ----------

MOVIES = {"dune", "interstellar", "the matrix", "harry potter", "shrek"}


def clean_title(t):
    """English wrapper words around a title: 'put the trailer of movie mob land' -> ('mob land', True)."""
    t = str(t or "").strip()
    trailer = bool(re.search(r"\b(trailer|teaser)\b", t, flags=re.I))
    t = re.sub(r"\b(on|in|from)\s+youtube\b", " ", t, flags=re.I)
    t = re.sub(r"^\s*(please\s+)?(play|put on|put|show|open|find|start|watch|turn on)\s+(me\s+|us\s+)?", "", t, flags=re.I)
    t = re.sub(r"^\s*(the\s+|a\s+)?(official\s+)?(trailer|teaser)\s+(of|for|to)\s+", "", t, flags=re.I)
    t = re.sub(r"^\s*(the\s+|a\s+)?(movie|film|series|tv show|show|video)\s+", "", t, flags=re.I)
    t = re.sub(r"\s+(official\s+)?(trailer|teaser)$", "", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip(), trailer


def search_query(arg):
    q = str(arg or "").strip()
    if not re.search("[а-яё]", q.lower()):
        q, wants_trailer = clean_title(q)
        if q.lower() in MOVIES:  # YouTube has a trailer for the movie, play that
            return q.lower() + " trailer"
        q = re.sub(r"^(the|some|a|an)\s+", "", q, flags=re.I)
        return (q + " trailer") if wants_trailer and q else (q or str(arg))
    if q.lower() in MOVIES:
        return q.lower() + " trailer"
    q = re.sub(r"^(the|some|a|an)\s+", "", q, flags=re.I)
    for pat, en in RU_QUERY:  # bare generic request ("play music") -> what to search for
        if re.search(pat, q.lower()):
            return en
    q2 = FILLER.sub("", q).strip()  # "song <title>" -> "<title>"
    return q2 or q


def display_title(arg):
    """Title for the reply: in English, without "the/some" and "trailer"."""
    t = str(arg)
    if re.search("[а-яё]", t.lower()):
        t = search_query(t)
    else:
        t = re.sub(r"^(the|some|a|an)\s+", "", clean_title(t)[0], flags=re.I)
    return re.sub(r"\s+trailer$", "", t, flags=re.I).strip()


def do_action(cmd, arg, lang):
    """Run one command. Returns a summary for the log."""
    if cmd == "media":
        q = search_query(arg)
        if not online():
            return hands.usb_play(brain.map_title(str(arg)) if hasattr(brain, "map_title") else arg)
        if re.search("[а-яё]", q.lower()):  # Cyrillic cannot be typed with keys: direct search
            hands.yt_open()
            hands.sh("am start -a android.intent.action.VIEW -d 'https://www.youtube.com/results?search_query="
                     + urllib.parse.quote_plus(q) + f"' {hands.yt_pkg()}")
            time.sleep(6)
            hands.key("KEYCODE_DPAD_CENTER")
            return f"youtube link '{q}'"
        return hands.youtube(q)
    if cmd == "usb":
        return hands.usb_play(brain.map_title(str(arg)) if arg else None)
    if cmd == "timer":
        with LOCK:
            STATE["timer_at"] = time.time() + int(arg) * 60
            save_state()
        return f"timer {arg} min"
    if cmd == "timer_cancel":
        with LOCK:
            STATE["timer_at"] = 0
            save_state()
        return "timer cancelled"
    if cmd == "open_app":
        return hands.open_app(arg or "youtube")
    if cmd == "open_url":
        return hands.open_url(arg)
    if cmd == "set_volume":
        return hands.set_volume(arg)
    if cmd == "channel":
        return hands.channel(arg)
    if cmd in ("vol_up", "vol_down"):
        return getattr(hands, cmd)(arg or 3)
    fn = {"play_pause": hands.play_pause, "pause": hands.pause, "resume": hands.resume,
          "mute": hands.mute, "unmute": hands.unmute, "home": hands.home, "back": hands.back,
          "skip_fwd": hands.skip_fwd, "skip_back": hands.skip_back, "next": hands.next_track, "prev": hands.prev_track,
          "panel_on": hands.panel_on, "panel_off": hands.panel_off,
          "channel_up": hands.channel_up, "channel_down": hands.channel_down, "captions": hands.captions, "tv_off": hands.tv_off,
          "tv_on": hands.tv_on, "input_hdmi": hands.input_hdmi, "saver": hands.saver,
          "status": hands.status}.get(cmd)
    return fn() if fn else f"unknown {cmd}"


# keys the Telegram remote may press (POST /remote); nothing else gets through that door
REMOTE_CMDS = ("vol_up", "vol_down", "mute", "play_pause", "skip_back", "skip_fwd", "back", "home", "tv_on", "tv_off")

INSTANT = {"panel_on", "panel_off", "timer", "timer_cancel"}  # never wait for the WORK lock


def _run_one(a, lang, said):
    t0 = time.time()
    try:
        res = do_action(a["cmd"], a.get("arg"), lang)
    except Exception as e:
        res = f"error {e!r}"
    log(event="action", said=said, cmd=a["cmd"], arg=a.get("arg"), res=res, ms=int((time.time() - t0) * 1000))


def run_chain(actions, lang, said, keep=None):
    if any(a["cmd"] not in INSTANT for a in actions):
        cancel_pending(keep)  # a command that does something on the TV cancels old unanswered button questions
    # set the timer right away, without waiting for YouTube (takes ~25 s)
    actions = sorted(actions, key=lambda a: 0 if a["cmd"] in ("timer", "timer_cancel") else 1)
    for a in [a for a in actions if a["cmd"] in INSTANT]:  # terminal and timer do not wait for YouTube typing
        _run_one(a, lang, said)
    rest = [a for a in actions if a["cmd"] not in INSTANT]
    if not rest:
        return
    with WORK:
        for a in rest:
            _run_one(a, lang, said)


# ---------- mode replies ----------

LINES = {
    ("mode", "rude", "ru"): "Ну наконец. Снимаю перчатки.",
    ("mode", "rude", "en"): "Finally. Gloves off.",
    ("mode", "polite", "ru"): "Как пожелаете. Буду сама вежливость.",
    ("mode", "polite", "en"): "As you wish. Perfect manners from now on.",
    ("kids", True, "ru"): "Детский режим. Никаких ужастиков, час на мультики.",
    ("kids", True, "en"): "Kids mode. No horror, one hour of cartoons.",
    ("kids", False, "ru"): "Детский режим выключен. Взрослые снова портят себе вкус.",
    ("kids", False, "en"): "Kids mode off. Adults may ruin their taste again.",
    ("kids_block", None, "ru"): "В детском режиме ужастики нельзя. Держи мультики.",
    ("kids_block", None, "en"): "No horror in kids mode. Cartoons it is.",
    ("kids_time", None, "ru"): "Время мультиков вышло. Иди почитай.",
    ("kids_time", None, "en"): "Cartoon time is over. Go read something.",
    ("bedtime", None, "ru"): "Отбой. Телек спит, и тебе пора.",
    ("bedtime", None, "en"): "Bedtime. The TV is asleep and so should you be.",
    ("timer_fire", None, "ru"): "Таймер сна. Выключаюсь, спокойной ночи.",
    ("timer_fire", None, "en"): "Sleep timer. Turning off, good night.",
    ("no_usb", None, "ru"): "Флешки нет. Вставь флешку с фильмом, и я его найду.",
    ("no_usb", None, "en"): "No flash drive. Plug one in and I'll find your movie.",
    ("done", None, "ru"): "Готово.",
    ("done", None, "en"): "Done.",
}


KNOWN_APPS = {  # what people call the app -> Android TV package ("youtube" = official app or SmartTube, see find_app)
    "youtube": "com.google.android.youtube.tv", "ютуб": "com.google.android.youtube.tv",
    "smarttube": "org.smarttube.stable", "смарттуб": "org.smarttube.stable",
    "netflix": "com.netflix.ninja", "нетфликс": "com.netflix.ninja",
    "prime video": "com.amazon.amazonvideo.livingroom", "prime": "com.amazon.amazonvideo.livingroom",
    "disney": "com.disney.disneyplus", "дисней": "com.disney.disneyplus",
    "hbo": "com.wbd.stream", "max": "com.wbd.stream",
    "skyshowtime": "com.skyshowtime.skyshowtime.google", "скайшоутайм": "com.skyshowtime.skyshowtime.google",
    "megogo": "com.megogo.application", "мегого": "com.megogo.application",
    "twitch": "tv.twitch.android.app", "твич": "tv.twitch.android.app",
    "spotify": "com.spotify.tv.android", "спотифай": "com.spotify.tv.android",
    "kinopoisk": "ru.kinopoisk.tv", "кинопоиск": "ru.kinopoisk.tv",
    "okko": "ru.more.play", "окко": "ru.more.play", "ivi": "ru.ivi.client", "иви": "ru.ivi.client",
    "kodi": "org.xbmc.kodi", "коди": "org.xbmc.kodi", "vlc": "org.videolan.vlc", "plex": "com.plexapp.android",
    "apple tv": "com.apple.atve.androidtv.appletv", "pluto": "tv.pluto.android", "tubi": "com.tubitv",
    "nova": "se.mtg.freetv.nova_bg", "нова": "se.mtg.freetv.nova_bg",
    "davinci": "com.davincikids.tv", "давинчи": "com.davincikids.tv",
    "браузер": "com.phlox.tvwebbrowser", "browser": "com.phlox.tvwebbrowser",
    "каналы": CFG["channels_app"] or None, "channels": CFG["channels_app"] or None,
}
APP_STOP = {"open", "play", "launch", "start", "show", "android", "google", "the", "app", "application", "please"}


def find_app(low):
    """(name, package or None). Known names first, then any installed app matching a word in its package."""
    inst = hands.installed_apps()
    for word, pkg in KNOWN_APPS.items():
        if re.search(r"(^|\W)" + re.escape(word) + r"($|\W)", low):
            if pkg in YOUTUBE_APPS:  # YouTube and SmartTube: whichever of them is on this TV
                yt = hands.yt_pkg()
                if word in ("smarttube", "смарттуб") and yt not in SMARTTUBE_APPS:
                    yt = next((p for p in SMARTTUBE_APPS if p in inst), None)
                return word, (yt if yt in inst else None)
            return word, (pkg if pkg in inst else None)
    for w in re.findall(r"[a-z]{4,}", low):
        if w in APP_STOP:
            continue
        for pkg in inst:
            if w in pkg.lower():
                return w, pkg
    return None


def app_list_text():
    names = {p: w for w, p in KNOWN_APPS.items() if re.match("[a-z]", w)}
    names.update({p: "smarttube" for p in SMARTTUBE_APPS})
    have = [names.get(p, p.split(".")[-1]).title().replace("Smarttube", "SmartTube").replace("Youtube", "YouTube")
            for p in hands.installed_apps() if p != "com.termux"]
    return ", ".join(have[:12])


URL_RX = re.compile(r"https?://[^\s'\"]+|\b[a-z0-9-]+\.(?:ag|com|net|org|ru|ua|tv|io|me|bg|to|cc)(?:/[^\s'\"]*)?", re.I)
CMD_VERB = re.compile(r"(^|\s)(открой|открыть|включи|запусти|зайди|поставь|найди|покажи|перейди|open|play|launch|start|go to|show)(\s|$)", re.I)
MODEL_Q = re.compile(r"(как(ая|ой) ты модель|ты .*модел|qwen|what model|which model|what are you running|на ч[её]м ты работаешь)", re.I)
NEG_YT = re.compile(r"^(не|not)\s+(в|на|on|in)?\s*(ютуб|youtube)", re.I)
CLOSE_APP = re.compile(
    r"^\s*(please\s+)?(close|exit|quit|leave|kill|get out of|turn off|stop)\s+(the\s+)?(youtub\w*|you\s*tube|netflix|app|application|this app|browser|megogo|spotify|twitch)\b"
    r"|^\s*(please\s+)?(close|exit|quit)\s*(it|this|app)?\s*[.!]?\s*$"
    r"|^\s*(закрой|закрыть|выйди из|выйти из|выключи|сверни|убери)\s+(ютуб\w*|ютьюб\w*|youtube|приложени\w*|нетфликс\w*|браузер\w*|это)", re.I)
HOME_ANY = re.compile(
    r"\b(main|home|start|apps?)\s*(screen|menu|page|list)\b|^\s*(please\s+)?(go\s+)?(back\s+)?(to\s+)?(the\s+)?home\s*[.!]?\s*$"
    r"|\bgo\s+(back\s+)?home\b|\bback\s+to\s+(the\s+)?(home|main|menu|apps)\b|\ball\s+apps\b"
    r"|главн\w*\s+(экран|меню|страниц)|на\s+главн|домашн\w*\s+экран|\bдомой\b|рабоч\w*\s+стол|список\s+приложени", re.I)
COMPLAINT = re.compile(r"(ничего не сделал|нихуя не сделал|ни хрена не|не сделал|не работает|did nothing|didn'?t do|doesn'?t work)", re.I)
BASIC = [  # common commands brain does not catch: (pattern, command, reply)
    (r"^(играй дальше|продолжай|продолжить|дальше смотрим|continue|keep playing|go on)\b", "resume", "Playing."),
    (r"(вп[её]р[её]д|forward)\s*(на\s*)?\d+\s*(сек|s)", "skip_fwd", "Skipping ahead."),
    (r"^(следующ\w*(\s+(видео|ролик|трек|серия|песня))?|next(\s+(video|one|track|song))?|skip( this)?)$", "next", "Next one."),
    (r"^(предыдущ\w*(\s+(видео|ролик|трек|серия|песня))?|previous(\s+(video|one|track))?|prev)$", "prev", "Going back one."),
    (r"^(спокойной ночи|good ?night|я спать|иду спать)", "tv_off", "Good night. Turning the TV off."),
    (r"(следующ\w* канал|канал вп[её]р[её]д|channel up|next channel)", "channel_up", "Next channel."),
    (r"(предыдущ\w* канал|канал назад|channel down|previous channel)", "channel_down", "Previous channel."),
    (r"(субтитр|subtitle|captions)", "captions", "Subtitles switched."),
]
CAN = ("I can do: play anything on YouTube by title, pause, play, next, louder, quieter, mute, volume to a number, "
       "skip ahead, channels, subtitles, sleep timer, TV on and off, open your apps, or a website link.")


def pre_route_more(low):
    """Commands with a number or help: volume by number, channel by number, time, timer, help."""
    if re.search(r"(что ты умеешь|что умеешь|что ты можешь|какие команды|\bпомощь\b|\bhelp\b|what can you do)", low):
        return [], CAN
    if re.search(r"(который час|сколько времени|what time is it|what's the time)", low):
        return [], "It's " + time.strftime("%H:%M") + "."
    if re.search(r"(сколько осталось|когда выключ|через сколько выключ|timer left|how long left|when.*turn off)", low):
        left = max(0, STATE["timer_at"] - time.time()) if STATE["timer_at"] else 0
        return [], (f"Sleep timer: {int(left // 3600)} h {int(left % 3600 // 60)} min left." if left else "No sleep timer is set.")
    if re.search(r"(на полную|максимальн\w* громк|громкость на максимум|max volume|full volume)", low):
        return [{"cmd": "set_volume", "arg": 25}], "Full volume. The neighbours will thank you."
    if re.search(r"(на минимум|минимальн\w* громк|громкость на минимум|min volume|lowest volume)", low):
        return [{"cmd": "set_volume", "arg": 1}], "Barely a whisper."
    m = re.search(r"(громкост\w*|volume)\s*(на|to|at)?\s*(\d{1,3})\s*(%|процент\w*)?", low)
    if m:
        n = int(m.group(3))
        level = round(n * 25 / 100) if (m.group(4) or n > 25) else n
        return [{"cmd": "set_volume", "arg": level}], f"Volume {level} out of 25."
    m = re.search(r"(?:канал\w*\s*(?:номер\s*)?(\d{1,3})|(\d{1,3})\s*(?:-?й|-?ой)?\s*канал|channel\s*(\d{1,3}))", low)
    if m:
        num = next(g for g in m.groups() if g)
        return [{"cmd": "channel", "arg": int(num)}], f"Channel {num}."
    return None


def pre_route(said):
    """Rules before parsing: sites, apps, questions about the model, complaints.
    Returns (actions, reply) or None. The model is kept out of here: it invents that it did something."""
    low = said.lower()
    m = URL_RX.search(said)
    if m:
        url = m.group(0).rstrip(".,)")
        url = url if url.lower().startswith("http") else "https://" + url
        dom = urllib.parse.urlparse(url).netloc
        rest = URL_RX.sub("", said)
        extra = " I can't click inside websites yet, pick it with the remote." if re.search(r"(включи|найди|поставь|запусти|play|find)", rest.lower()) else ""
        if hands.YT_URL.match(url):
            return [{"cmd": "open_url", "arg": url}], "Playing your link on YouTube."
        return [{"cmd": "open_url", "arg": url}], f"Opening {dom} in the browser.{extra}"
    if re.search(r"(на сайте|\bсайт\w*|\bwebsite\b|\bsite\b)", low):
        return [], "Send me the full link, like example.com, and I'll open it in the browser."
    m = re.match(r"^\s*(скажи|произнеси|повтори за мной|say|speak)\s*[:,]?\s+(.+?)(\s+(голосом|вслух|out loud|aloud))?\s*[.!]?\s*$",
                 said, re.I | re.S)
    if m:  # "say X out loud": the TV says exactly X
        return [], m.group(2).strip(" \"'«»")
    if re.search(r"(покажи|открой|включи|show|open)\s+(терминал|лог|консоль|terminal|log|console)", low):
        return [{"cmd": "panel_on", "arg": None}], "Terminal on. Now everyone can see me working."
    if re.search(r"(спрячь|скрой|убери|закрой|выключи|hide|close)\s+(терминал|лог|консоль|terminal|log|console)", low):
        return [{"cmd": "panel_off", "arg": None}], "Terminal hidden."
    if CLOSE_APP.search(low):  # "close youtube", "exit": leave the app and go to the apps screen
        found = find_app(low)
        name = next((w for w, p in KNOWN_APPS.items() if found and p == found[1] and re.match("[a-z]", w)), None)
        if found and found[1] in SMARTTUBE_APPS:
            name = "youtube" if found[0] in ("youtube", "ютуб") else "smarttube"
        return [{"cmd": "pause", "arg": None}, {"cmd": "home", "arg": None}], \
            (f"{name.title().replace('Youtube', 'YouTube').replace('Smarttube', 'SmartTube')} closed. " if name else "Closed. ") + "Back to your apps."
    if HOME_ANY.search(low):  # "open main screen", "home screen"
        return [{"cmd": "home", "arg": None}], "Home screen. Pick something before you get bored."
    if MODEL_Q.search(low):
        return [], "Qwen 3.5 with 0.8 billion parameters, uncensored build. I run right here in this TV box, no cloud."
    if NEG_YT.search(low):
        return [], "Not YouTube then. Name the app, or send me a website link."
    if COMPLAINT.search(low):
        return [], "Fair. " + CAN
    more = pre_route_more(low)
    if more is not None:
        return more
    for rx, cmd, line in BASIC:
        if re.search(rx, low):
            return [{"cmd": cmd, "arg": None}], line
    open_verb = re.search(r"(^|\s)(открой|открыть|запусти|включи|зайди в|open|launch|start|go to)(\s|$)", low)
    if open_verb or re.search(r"приложени|\bapp\b", low):
        found = find_app(low)
        if found and found[0] not in ("youtube", "ютуб", "браузер", "browser", "каналы", "channels"):
            word, pkg = found
            if pkg is None:
                return [], f"I don't see a {word.title()} app on this TV. You have: {app_list_text()}."
            name = next((w for w, p in KNOWN_APPS.items() if p == pkg and re.match("[a-z]", w)), word)
            return [{"cmd": "open_app", "arg": pkg}], f"Opening {name.title().replace('Smarttube', 'SmartTube')}."
    return None


FILLER_HEAD = re.compile(r"^\s*(((okay|ok|okey|alright|all right|um+|uh+|please|окей|ок|ну|ладно)\b[\s,.!:;-]*)"
                         r"|((so|well|hey|now|and|yo|так|давай|хорошо)\s*[,.!:;-]+\s*))+", re.I)  # "Now you see me" stays intact
FILLER_TAIL = re.compile(r"[\s,]+(please|then|now|okay|ok|пожалуйста)\s*[.!]*\s*$", re.I)


def strip_filler(t):
    """'Okay, good night' -> 'good night': dictation filler must not break commands."""
    core = FILLER_TAIL.sub("", FILLER_HEAD.sub("", t)).strip()
    return core or t.strip()


def handle(text, chat=None):
    t0 = time.time()
    said = strip_filler(text)
    hands.trace(">> POST /say " + json.dumps({"text": said, "chat": chat}, ensure_ascii=False))
    r = brain.parse(said)
    hands.trace("brain.parse ->", *json.dumps(r, ensure_ascii=False, indent=1).splitlines())
    lang = STATE.get("reply_lang") or r["lang"]
    r["lang"] = lang
    actions = list(r["actions"])
    via = "rule"
    reply = ""
    ask = None
    low = said.lower()
    force_voice = bool(SAY_RX.match(low))  # "say X" always speaks, even when the voice is off
    if VOICE_OFF.match(low) or VOICE_ON.match(low):  # voice on/off by the owner
        on = bool(VOICE_ON.match(low))
        with LOCK:
            STATE["voice"] = on; save_state()
        reply = "Voice on. Brace yourself." if on else "Fine. I'll keep quiet and only write."
        speak(reply, lang, force=on)
        res = {"reply": reply, "actions": [], "lang": lang, "via": "voice", "voice": on,
               "persona": STATE["persona"], "kids": STATE["kids"], "ms": int((time.time() - t0) * 1000)}
        hands.trace("<< " + json.dumps(res, ensure_ascii=False)[:400])
        log(event="say", said=said, **res)
        return res
    scripted = script_line(said)  # canned lines (script.json), checked before the rules
    if scripted:
        line, act = scripted
        acts = [{"cmd": act, "arg": None}] if act else []
        if acts:
            threading.Thread(target=run_chain, args=(acts, lang, said), daemon=True).start()
        speak(line, lang)
        res = {"reply": line, "actions": acts, "lang": lang, "via": "script",
               "persona": STATE["persona"], "kids": STATE["kids"], "ms": int((time.time() - t0) * 1000)}
        hands.trace("<< " + json.dumps(res, ensure_ascii=False)[:400])
        log(event="say", said=said, **res)
        return res
    pre = pre_route(said)
    if pre is None and r["chat"] and CMD_VERB.search(said.lower()):
        pre = ([], "I can't do that one yet. " + CAN)  # asked for an action we cannot do: do not lie
    media = next((a for a in actions if a["cmd"] == "media"), None)
    ask_ok = (pre is None and chat == "telegram" and STATE.get("ask_settings", True) and media is not None
              and not STATE["kids"] and not re.search("[а-яё]", search_query(media.get("arg")).lower()) and online())

    if ask_ok:  # "ask settings in Telegram": type the query, wait for the buttons, then play
        cancel_pending()  # a new movie: the old unanswered question expires
        aid = uuid.uuid4().hex[:8]
        PENDING[aid] = {"said": said, "lang": lang, "query": search_query(media["arg"]), "step": 0,
                        "answers": {}, "t": time.time(), "ready": threading.Event(), "done": False}
        threading.Thread(target=ask_prepare, args=(aid,), daemon=True).start()
        others = [a for a in actions if a is not media]
        if others:
            threading.Thread(target=run_chain, args=(others, lang, said, aid), daemon=True).start()
        title = display_title(media["arg"]).title()
        reply = script_pick("ask_roast", title)
        timer = next((a for a in others if a["cmd"] == "timer"), None)
        if timer and SCRIPT.get("timer_line"):
            m = int(timer["arg"])
            hours = f"{m // 60} hours" if m % 60 == 0 and m >= 120 else ("one hour" if m == 60 else f"{m} minutes")
            reply += " " + SCRIPT["timer_line"].format(hours=hours)
        via = "ask"
        ask = ask_payload(aid)
    elif pre is not None:
        actions, reply = pre
        via = "pre-rule"
        if actions:
            threading.Thread(target=run_chain, args=(actions, lang, said), daemon=True).start()
    elif r.get("mode"):
        with LOCK:
            STATE["persona"] = r["mode"]; save_state()
        reply = LINES[("mode", r["mode"], lang)]
    elif r.get("kids") is not None:
        with LOCK:
            STATE["kids"] = bool(r["kids"]); STATE["kids_since"] = time.time() if r["kids"] else 0; save_state()
        reply = LINES[("kids", bool(r["kids"]), lang)]
    elif r["chat"] or not actions:
        try:
            reply, tm = ask_llm(said, lang, history=HIST.get(chat) if chat else None)
            via = f"model {tm.get('predicted_per_second', 0):.1f}t/s"
        except Exception as e:
            log(event="llm_error", err=repr(e))
        if not reply:
            reply = bank_line("chat", lang) or LINES[("done", None, lang)]
            via = "bank (model failed)" if via == "rule" else "bank (model reply rejected)"
        if chat and HIST_N > 0:  # remember the conversation (commands are not remembered)
            HIST[chat] = (HIST.get(chat, []) + [(said, reply)])[-HIST_N:]
    else:
        if STATE["kids"]:
            blocked = [a for a in actions if a["cmd"] in ("media", "usb") and HORROR.search(str(a.get("arg")))]
            if blocked:
                for a in blocked:
                    a["arg"] = "cartoons"
                reply = LINES[("kids_block", None, lang)]
        if not reply and STATE["roast"] == "model":
            act = "; ".join(f"{a['cmd']} {a.get('arg') or ''}".strip() for a in actions)
            try:
                reply, tm = ask_llm(said, lang, act)
                via = f"model {tm.get('predicted_per_second', 0):.1f}t/s"
            except Exception as e:
                log(event="llm_error", err=repr(e))
        if not reply:
            try:
                shown = {**r, "actions": [dict(x, arg=display_title(x["arg"]))
                                          if x["cmd"] == "media" and x.get("arg") else x for x in actions]}
                reply = brain.reply(shown, STATE["persona"])  # title in the reply is English, without "the"
                if re.search("[а-яё]", reply.lower()):  # title stayed Russian: without it
                    reply = "On YouTube now. Bold choice, let's see how it goes."
            except Exception as e:
                log(event="reply_error", err=repr(e))
            via = "rule+bank"
        if not reply:
            reply = LINES[("done", None, lang)]
        goes_usb = any(a["cmd"] == "usb" for a in actions) or (any(a["cmd"] == "media" for a in actions) and not online())
        if goes_usb and not usb_list():  # do not say "found the USB stick" if there is none
            reply = LINES[("no_usb", None, lang)]
            via += " no-usb"
        if any(a["cmd"] == "media" for a in actions) and not online():
            via += " offline->usb"
        threading.Thread(target=run_chain, args=(actions, lang, said), daemon=True).start()

    reply = reply[:1].upper() + reply[1:]
    speak(reply, lang, force=force_voice)
    res = {"reply": reply, "actions": actions, "lang": lang, "via": via,
           "persona": STATE["persona"], "kids": STATE["kids"], "ms": int((time.time() - t0) * 1000)}
    if ask:
        res["ask"] = ask
    hands.trace("<< " + json.dumps(res, ensure_ascii=False)[:400])
    log(event="say", said=said, **res)
    return res


# ---------- Telegram questions with buttons (movie + settings) ----------

VOICE_OFF = re.compile(r"^\s*(молчи|замолчи|не говори|выключи голос|отключи голос|голос выкл\w*|без голоса|"
                       r"voice off|stop talking|be quiet|shut up|mute yourself|(turn|switch) off (your |the )?voice|"
                       r"(turn|switch) (your |the )?voice off|disable (your |the )?voice)\b")
VOICE_ON = re.compile(r"^\s*(говори|включи голос|голос вкл\w*|разговаривай|voice on|talk to me|speak up|unmute yourself|"
                      r"(turn|switch) on (your |the )?voice|(turn|switch) (your |the )?voice (back )?on|enable (your |the )?voice|voice back)\b"
                      r"|^\s*(talk|speak)\s*[.!]?\s*$")
SAY_RX = re.compile(r"^\s*(скажи|произнеси|повтори за мной|say|speak)\s")
PENDING = {}
ASK_STEPS = [
    ("audio", "Audio track?", [("Original", "orig"), ("Russian dub", "ru")]),
    ("quality", "Quality?", [("4K", "4k"), ("HD", "hd")]),
    ("subs", "Subtitles?", [("On", "on"), ("Off", "off")]),
]
ASK_DEFAULTS = {"audio": "orig", "quality": "hd", "subs": "off"}
RU_TITLES = {"dune": "дюна", "interstellar": "интерстеллар", "the matrix": "матрица", "harry potter": "гарри поттер", "shrek": "шрек"}
TOO_GOOD = [
    "{title}? Too good for you, honestly. Fine, pick your settings.",
    "{title}. A film you don't deserve. Settings are in your Telegram.",
    "{title}? You will fall asleep in twenty minutes. Choose the settings anyway.",
    "Great film. Wasted on you. Tell me how you want it.",
]


def ask_payload(aid):
    p = PENDING[aid]
    key, q, opts = ASK_STEPS[p["step"]]
    return {"id": aid, "text": q, "options": [[lbl, val] for lbl, val in opts],
            "step": p["step"] + 1, "of": len(ASK_STEPS)}


def ask_prepare(aid):
    """While the owner chooses: open YouTube and type the title (visible on camera)."""
    p = PENDING[aid]
    with WORK:
        t0 = time.time()
        try:
            res = hands.yt_prepare(p["query"])
        except Exception as e:
            res = f"error {e!r}"
        log(event="action", said=p["said"], cmd="yt_prepare", arg=p["query"], res=res, ms=int((time.time() - t0) * 1000))
    p["ready"].set()


def ask_finish(aid):
    """All buttons pressed: type the rest of the choice, start the video, subtitles."""
    p = PENDING[aid]
    p["ready"].wait(90)
    a = p["answers"]
    suffix = (" russian dub" if a.get("audio") == "ru" else "") + (" 4k" if a.get("quality") == "4k" else "")
    play_q = p["query"] + suffix
    if a.get("audio") == "ru":
        # the Latin "russian dub" query still returns the English trailer (live test):
        # search in Russian; the typed choice stays on screen
        title_en = re.sub(r"\s+trailer$", "", p["query"])
        play_q = f"{RU_TITLES.get(title_en.lower(), title_en)} трейлер на русском" + (" 4k" if a.get("quality") == "4k" else "")
    with WORK:
        t0 = time.time()
        try:
            if suffix:
                hands.yt_more(suffix)
                time.sleep(1.5)
            res = hands.yt_play(play_q, t0)
            if a.get("subs") == "on":
                time.sleep(4)
                hands.captions()
                res += ", captions on"
        except Exception as e:
            res = f"error {e!r}"
        log(event="action", said=p["said"], cmd="media", arg=play_q, res=res,
            ms=int((time.time() - t0) * 1000))
    speak(script_pick("start_lines") or random.choice(["Playing. Try not to talk through it.",
                                                        "Started. I will be judging you from here."]), p["lang"])
    PENDING.pop(aid, None)


# ---------- canned lines (script.json) ----------

def load_script():
    try:
        with open(os.path.join(HERE, "script.json"), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except Exception as e:
        log(event="script_error", err=repr(e))
        return {}


SCRIPT = load_script()
SCRIPT_POS = {}  # key -> index of the next line (cycles: repeats get different lines, not random ones)


def _norm_phrase(t):
    return re.sub(r"[^\w\s]", "", t.lower()).strip()


def _next(key, lines):
    i = SCRIPT_POS.get(key, 0)
    SCRIPT_POS[key] = i + 1
    return lines[i % len(lines)]


def script_line(said):
    """Phrase from script.json -> (line, action or None). The file is re-read on every call, so edits apply at once."""
    global SCRIPT
    SCRIPT = load_script() or SCRIPT
    n = _norm_phrase(said)
    for i, t in enumerate(SCRIPT.get("triggers", [])):
        if n in (_norm_phrase(m) for m in t.get("match", [])) and t.get("lines"):
            return _next(f"t{i}", t["lines"]), t.get("action")
    return None


def script_pick(kind, title=""):
    if kind == "ask_roast":
        d = SCRIPT.get("ask_roast", {})
        lines = d.get(title.lower()) or d.get("default") or TOO_GOOD
        return _next(f"ask:{title.lower() if title.lower() in d else 'default'}", lines).format(title=title)
    lines = SCRIPT.get(kind) or []
    return _next(kind, lines) if lines else ""


def choose(aid, value):
    p = PENDING.get(aid)
    if not p or p["done"]:
        return {"reply": "That question expired. Ask me again.", "done": True}
    key, q, opts = ASK_STEPS[p["step"]]
    if value not in [v for _, v in opts]:
        return {"reply": "Unknown option.", "done": True}
    p["answers"][key] = value
    p["step"] += 1
    if p["step"] < len(ASK_STEPS):
        return {"ask": ask_payload(aid)}
    p["done"] = True
    threading.Thread(target=ask_finish, args=(aid,), daemon=True).start()
    names = {"orig": "original audio", "ru": "Russian dub", "4k": "4K", "hd": "HD", "on": "subtitles on", "off": "no subtitles"}
    summary = ", ".join(names[p["answers"][k]] for k, _, _ in ASK_STEPS)
    log(event="choose", id=aid, answers=p["answers"])
    return {"reply": f"Got it: {summary}. Starting.", "done": True}


def ask_timeouts():
    """The owner did not answer within 2 minutes: the question just expires, nothing starts by itself.
    (Playing a default would pop up in the middle of some other command.)"""
    for aid, p in list(PENDING.items()):
        if not p["done"] and time.time() - p["t"] > 120:
            p["done"] = True
            PENDING.pop(aid, None)
            log(event="ask_expired", id=aid)


def cancel_pending(keep=None):
    """A new command from the owner cancels old unanswered questions: the old movie will not start later."""
    for aid, p in list(PENDING.items()):
        if aid != keep and not p["done"]:
            p["done"] = True
            PENDING.pop(aid, None)
            log(event="ask_cancelled", id=aid)


# ---------- background rules: sleep timer, kids mode limit, bedtime ----------

def watchdog():
    while True:
        time.sleep(5)
        try:
            now = time.time()
            ask_timeouts()
            lang = STATE.get("reply_lang") or "ru"
            if STATE["timer_at"] and now >= STATE["timer_at"]:
                with LOCK:
                    STATE["timer_at"] = 0; save_state()
                speak(LINES[("timer_fire", None, lang)], lang)
                time.sleep(4)
                with WORK:
                    hands.tv_off()
                log(event="timer_fired")
            if STATE["kids"] and STATE["kids_since"] and now - STATE["kids_since"] > STATE["kids_limit_min"] * 60:
                with LOCK:
                    STATE["kids_since"] = now + 10 ** 9; save_state()  # fires once
                speak(LINES[("kids_time", None, lang)], lang)
                with WORK:
                    hands.pause(); hands.home()
                log(event="kids_limit")
            bt = STATE["kids_bedtime"] if STATE["kids"] else STATE["bedtime"]
            today = time.strftime("%Y-%m-%d")
            now_m = int(time.strftime("%H")) * 60 + int(time.strftime("%M"))
            bt_m = int(bt[:2]) * 60 + int(bt[3:]) if bt and HHMM.match(bt) else -1
            # 30-minute window after bedtime: not missed even if the thread was busy with YouTube
            if bt_m >= 0 and 0 <= now_m - bt_m < 30 and STATE["bedtime_done"] != today:
                with LOCK:
                    STATE["bedtime_done"] = today; save_state()
                speak(LINES[("bedtime", None, lang)], lang)
                time.sleep(4)
                with WORK:
                    hands.tv_off()
                log(event="bedtime")
        except Exception as e:
            log(event="watchdog_error", err=repr(e))


# ---------- offline media library ----------

USB_CACHE = {"t": 0, "files": []}


def usb_list():
    if time.time() - USB_CACHE["t"] > 10:
        USB_CACHE["files"] = hands.usb_files()
        USB_CACHE["t"] = time.time()
    return USB_CACHE["files"]


def lan_ip(ip):
    """Home network only: 127.*, 10.*, 192.168.*, 172.16-31.*"""
    if ip.startswith(("127.", "10.", "192.168.")):
        return True
    parts = ip.split(".")
    return len(parts) == 4 and parts[0] == "172" and parts[1].isdigit() and 16 <= int(parts[1]) <= 31


def host_ok(host):
    """Host header must be localhost or a plain IPv4 address, never a domain name."""
    name = (host or "").strip().lower()
    name = name.rsplit(":", 1)[0] if name.count(":") == 1 else name
    return name == "localhost" or bool(re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", name))


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _ok(self):
        ip = self.client_address[0]
        if not lan_ip(ip):
            self.send_error(403)
            return False
        if not host_ok(self.headers.get("Host")):  # DNS rebinding: a web page reaching us under its own name
            self.send_error(403)
            return False
        path = urllib.parse.urlparse(self.path).path
        if self.command == "GET" and (path == "/ping" or path.startswith(OPEN_PREFIXES)):
            return True
        # Everything that changes the TV or reveals state needs the token in a header. A web page cannot
        # add that header to a cross-site request without a CORS preflight, which this server never allows,
        # so a site opened in the TV browser cannot drive the butler through 127.0.0.1.
        got = self.headers.get(TOKEN_HEADER) or ""
        if not API_TOKEN or not hmac.compare_digest(got.encode(), API_TOKEN.encode()):
            self.send_error(401)
            return False
        return True

    def _send(self, obj, ctype="application/json; charset=utf-8", code=200):
        data = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _file(self, path, ctype):
        try:
            size = os.path.getsize(path)
        except OSError:
            return self.send_error(404)
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        m = re.match(r"bytes=(\d*)-(\d*)$", (rng or "").strip())
        if m and size and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            else:  # bytes=-N: last N bytes (players read the moov atom at the end of mp4 this way)
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 16, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                left -= len(chunk)

    def do_GET(self):
        if not self._ok():
            return
        u = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(u.query)
        p = u.path
        if p == "/say" and qs.get("q", [""])[0].strip():
            self._send(handle(qs["q"][0]))
        elif p == "/ping":
            self._send({"ok": True, "tts": HAS_TTS, "toast": HAS_TOAST})
        elif p == "/screenshot":
            png = hands.screenshot_png()
            if png.startswith(b"\x89PNG"):
                self._send(png, "image/png")
            else:
                self._send({"ok": False, "error": "no screenshot"}, code=502)
        elif p == "/warm":  # warm up the model prompt cache in both languages, no voice
            out = {}
            for lang, q in (("ru", "привет"), ("en", "hi")):
                t = time.time()
                try:
                    out[lang] = [ask_llm(q, lang)[0], round(time.time() - t, 1)]
                except Exception as e:
                    out[lang] = repr(e)
            log(event="warm", **out)
            self._send(out)
        elif p == "/state":
            self._send({**STATE, "online": online(), "timer_left_min": round(max(0, STATE["timer_at"] - time.time()) / 60, 1) if STATE["timer_at"] else 0})
        elif p == "/set":
            v = {k: qs[k][0] for k in qs}
            bad = [k for k, ok in ALLOWED.items() if k in v and v[k] not in ok]
            bad += [k for k in ("bedtime", "kids_bedtime") if k in v and v[k] and not HHMM.match(v[k])]
            if "kids_limit_min" in v and not v["kids_limit_min"].isdigit():
                bad.append("kids_limit_min")
            if bad:
                return self._send({"error": "bad value", "keys": bad}, code=400)
            with LOCK:
                for k in ("persona", "roast", "bedtime", "kids_bedtime", "reply_lang"):
                    if k in v:
                        STATE[k] = v[k]
                if "kids" in v:
                    STATE["kids"] = v["kids"] == "1"
                    STATE["kids_since"] = time.time() if STATE["kids"] else 0
                if "kids_limit_min" in v:
                    STATE["kids_limit_min"] = int(v["kids_limit_min"])
                save_state()
            self._send(STATE)
        elif p == "/lib/banner.json":
            self._send(BANNER)
        elif p == "/lib/files.json":
            self._send([{"name": os.path.basename(f), "url": f"/media/{i}/{urllib.parse.quote(os.path.basename(f))}",
                         "size": 0} for i, f in enumerate(usb_list())])
        elif p.startswith("/lib/"):
            name = os.path.basename(p) or "lib.html"
            path = os.path.join(WEB, name)
            if os.path.isfile(path):
                self._send(open(path, "rb").read(), "text/html; charset=utf-8" if name.endswith(".html") else "application/octet-stream")
            else:
                self.send_error(404)
        elif p.startswith("/media/"):
            parts = p.split("/")
            files = usb_list()
            try:
                f = files[int(parts[2])]
            except (ValueError, IndexError):
                return self.send_error(404)
            ext = f.lower().rsplit(".", 1)[-1]
            self._file(f, {"mp4": "video/mp4", "m4v": "video/mp4", "webm": "video/webm", "mkv": "video/x-matroska"}.get(ext, "application/octet-stream"))
        else:
            self.send_error(404)

    def do_POST(self):
        if not self._ok():
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
        except ValueError:
            n = 0
        if n > 10000:
            return self.send_error(413)
        raw = self.rfile.read(n).decode("utf-8", "replace") if n > 0 else ""
        chat = None
        if urllib.parse.urlparse(self.path).path == "/remote":  # one key from the Telegram remote
            try:
                cmd = json.loads(raw).get("cmd")
            except Exception:
                cmd = None
            if not isinstance(cmd, str) or cmd not in REMOTE_CMDS:
                return self._send({"ok": False, "error": "not allowed"}, code=400)
            t0 = time.time()
            try:
                res = do_action(cmd, None, STATE.get("reply_lang") or "en")
            except Exception as e:
                res = f"error {e!r}"
            log(event="remote", cmd=cmd, res=res, ms=int((time.time() - t0) * 1000))
            return self._send({"ok": True, "res": res})
        if urllib.parse.urlparse(self.path).path == "/choose":  # a pressed button from Telegram
            try:
                b = json.loads(raw)
                return self._send(choose(str(b.get("id")), str(b.get("value"))))
            except Exception as e:
                return self._send({"reply": f"bad choice: {e!r}"}, code=400)
        try:
            body = json.loads(raw)
            text = body.get("text", "") if isinstance(body, dict) else raw
            if isinstance(body, dict) and body.get("chat"):
                chat = str(body["chat"])[:40]  # source with conversation memory (e.g. telegram)
        except Exception:
            text = raw
        text = text if isinstance(text, str) else ""
        self._send(handle(text, chat) if text.strip() else {"error": "empty"}, code=200 if text.strip() else 400)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    API_TOKEN = api_token()
    load_state()
    threading.Thread(target=watchdog, daemon=True).start()
    threading.Thread(target=_speaker, daemon=True).start()
    if HAS_TTS:
        # a TTS process left over from an earlier run hangs around and silences the new one: clear it first
        subprocess.run(["pkill", "-f", "termux-tts-speak"], capture_output=True)
        subprocess.run(["pkill", "-f", "termux-api TextToSpeech"], capture_output=True)
        try:  # pkill alone is not enough: the Termux:API voice service stays stuck until it is restarted
            hands.sh("am force-stop com.termux.api")
        except Exception:
            pass
        time.sleep(2)
        _tts_proc("en-US")  # connect the voice ahead of time so the first phrase does not wait ~8 s
    log(event="start", host=HOST, port=PORT, tts=HAS_TTS, toast=HAS_TOAST)
    ThreadingHTTPServer((HOST, PORT), H).serve_forever()

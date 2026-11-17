"""brain.py - turn one spoken phrase (RU/EN) into TV actions + pick a reply line.

Pure standard library. No network, no adb. Reads persona.json (next to this file).

    parse(text)  -> {"lang", "actions": [{"cmd","arg"}...], "chat", "mode", "kids"}
    reply(result, persona="rude", rng=random) -> str
"""
import json
import os
import random
import re

# --------------------------------------------------------------------------
# persona.json
# --------------------------------------------------------------------------
_PERSONA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "persona.json")
_persona_cache = None


def _persona():
    global _persona_cache
    if _persona_cache is None:
        try:
            with open(_PERSONA_PATH, encoding="utf-8") as f:
                _persona_cache = json.load(f)
        except Exception:
            _persona_cache = {}
    return _persona_cache


# --------------------------------------------------------------------------
# normalisation (all transforms keep string length, so indices match the original)
# --------------------------------------------------------------------------
_PUNCT_RX = re.compile(r"[!?;:…—–]|(?<!\d)\.|\.(?!\d)")


def _norm(text):
    n = text.lower().replace("ё", "е")
    n = _PUNCT_RX.sub(",", n)
    return n


def _has_cyr(text):
    return re.search(r"[Ѐ-ӿ]", text) is not None


# --------------------------------------------------------------------------
# numbers and durations
# --------------------------------------------------------------------------
_NUMWORDS = {
    "один": 1, "одна": 1, "одну": 1, "одного": 1, "два": 2, "две": 2, "двух": 2,
    "три": 3, "трех": 3, "четыре": 4, "четырех": 4, "пять": 5, "шесть": 6,
    "семь": 7, "восемь": 8, "девять": 9, "десять": 10, "пятнадцать": 15,
    "двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50, "шестьдесят": 60,
    "полтора": 1.5, "полторы": 1.5, "пол": 0.5,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30,
    "forty": 40, "fifty": 50, "sixty": 60, "a": 1, "an": 1, "half": 0.5,
}
_TENS = {20, 30, 40, 50, 60, 70, 80, 90}
_TOKEN_RX = re.compile(r"\d+(?:[.,]\d+)?|[a-zа-я']+")
_HOUR_RX = re.compile(r"^(?:час(?:а|ов|у|ик\w*)?|hours?|hrs?)$")
_MIN_RX = re.compile(r"^(?:минут\w*|minutes?|mins?)$")
_ABBR_HOUR = {"ч", "h"}
_ABBR_MIN = {"мин", "m"}


def _numval(tok):
    if tok is None:
        return None
    if re.fullmatch(r"\d+(?:[.,]\d+)?", tok):
        v = float(tok.replace(",", "."))
        return int(v) if v == int(v) else v
    return _NUMWORDS.get(tok)


def parse_duration(t):
    """Minutes (int) found in normalised text t, or None."""
    if re.search(r"(?:^|\W)(?:полчаса|пол\s+часа|half\s+an\s+hour|half\s+hour)(?:\W|$)", t):
        return 30
    if re.search(r"час\s+с\s+половиной|(?:an?\s+|one\s+)?hour\s+and\s+(?:a\s+)?half", t):
        return 90
    toks = _TOKEN_RX.findall(t)
    total = 0.0
    found = False
    for i, tok in enumerate(toks):
        kind = None
        if _HOUR_RX.match(tok):
            kind = "h"
        elif _MIN_RX.match(tok):
            kind = "m"
        elif tok in _ABBR_HOUR:
            kind = "h!"
        elif tok in _ABBR_MIN:
            kind = "m!"
        if not kind:
            continue
        num = None
        if i > 0:
            num = _numval(toks[i - 1])
            if num is not None and num < 10 and i > 1:
                prev2 = _numval(toks[i - 2])
                if prev2 in _TENS:
                    num += prev2
        if num is None:
            if kind.endswith("!"):
                continue  # abbreviations need an explicit number
            num = 1
        found = True
        total += num * (60 if kind[0] == "h" else 1)
    if not found or total <= 0:
        return None
    return max(1, int(round(total)))


# --------------------------------------------------------------------------
# title translation
# --------------------------------------------------------------------------
_TITLE_MAP = [
    (r"(?:the\s+)?(?:дюн\w*|dune)", "Dune"),
    (r"(?:интерстеллар\w*|interstellar)", "Interstellar"),
    (r"(?:матриц\w*|(?:the\s+)?matrix)", "The Matrix"),
    (r"(?:гарри\s+поттер\w*|harry\s+potter)", "Harry Potter"),
    (r"(?:шрек\w*|shrek)", "Shrek"),
    (r"(?:котик\w*|котят\w*|кошек|кошк\w*|cats?|kittens?|kitties)", "cats"),
    (r"(?:лофай|лоу\s?фай|lo-?\s?fi)"
     r"(?:\s+(?:музык\w*|music|beats|hip\s?hop|радио|radio))*", "lofi hip hop"),
    (r"(?:музык\w*|music)", "music"),
]
_TITLE_MAP = [(re.compile(p), v) for p, v in _TITLE_MAP]


def _clean_title(s):
    return s.strip(" ,.!?;:\"'«»“”")


def map_title(raw):
    raw = _clean_title(raw)
    key = _norm(raw).strip(" ,")
    for rx, val in _TITLE_MAP:
        if rx.fullmatch(key):
            return val
    return raw


# --------------------------------------------------------------------------
# regexes
# --------------------------------------------------------------------------
_MV = (
    r"включи(?:ть)?|включай|врубай|вруби|"
    r"поставь(?:те)?|найди(?:те)?|покажи(?:те)?|"
    r"запусти(?:ть)?|запускай|воспроизведи|поищи|открой|"
    r"давай(?:\s+(?:посмотрим|включим|поставим|найдём|найдем))?|"
    r"хочу\s+(?:посмотреть|смотреть|послушать)|"
    r"play|put\s+on|put|find|show(?:\s+me)?|watch|search(?:\s+for)?|"
    r"i\s+want\s+to\s+(?:watch|see|hear)|let'?s\s+watch|launch|start|open|stream|look\s+up|turn\s+on"
)
_MEDIA_RX = re.compile(r"^(?:%s)\b[\s,]*" % _MV)

_OTHER_VERBS = (
    r"выключ\w*|отключ\w*|выруб\w*|погаси|гаси|отмен\w*|убери|убавь|"
    r"прибавь|добавь|увеличь|уменьш\w*|пауз\w*|останови\w*|"
    r"приостанови\w*|продолж\w*|возобнов\w*|перемот\w*|промот\w*|"
    r"верни\w*|вернись|переключ\w*|смени\w*|сделай|громче|тише|"
    r"погромче|потише|таймер\w*|заглуши\w*|включ\w*|"
    r"turn|switch|cancel|pause|resume|stop|mute|unmute|skip|rewind|set|go|volume|louder|quieter|"
    r"sleep|lower|raise|increase|decrease|continue|timer|shut|power|enable|disable|exit|kids?"
)
_START_RX = re.compile(r"^(?:%s|%s)\b" % (_MV, _OTHER_VERBS))
_TIME_START_RX = re.compile(
    r"^(?:через\s|in\s+(?:\d|an?\b|one\b|two\b|three\b|four\b|five\b|six\b|ten\b|"
    r"fifteen\b|twenty\b|thirty\b|forty\b|fifty\b|sixty\b|half\b))"
)
_FILLER_RX = re.compile(
    r"^(?:пожалуйста|please|слушай|ну\s+давай|ну|эй|hey|okay|ok|окей|алиса|"
    r"джарвис|jarvis|можешь(?:\s+ты)?|не\s+мог\s+бы\s+ты|could\s+you|can\s+you|"
    r"would\s+you|will\s+you|ладно|so|then|now|а|и)\b[\s,]*"
)
_TRAIL_RX = re.compile(
    r"[\s,]*(?:пожалуйста|please|plz|now|сейчас|уже|быстро)$"
)
_SEP_RX = re.compile(
    r"[,]|(?<![\w'-])(?:а\s+потом|и\s+потом|and\s+then|потом|затем|then|и|а|and)(?![\w'-])"
)

_QWORD_RX = re.compile(
    r"^(?:что|как|какой|какая|какое|какие|где|когда|почему|зачем|сколько|кто|"
    r"чей|можно\s+ли|расскажи|скажи|посоветуй|подскажи|объясни|"
    r"придумай|пошути|what|what's|whats|how|why|when|where|who|which|tell|recommend|suggest|explain|is|are|do|does|did|"
    r"should|joke)\b"
)

_TIMER_WORD_RX = re.compile(r"таймер\w*|\btimer\b|\bsleep\b")
_OFF_WORD_RX = re.compile(
    r"выключ\w*|отключ\w*|выруб\w*|погаси|гаси|засн\w*|спать|усн\w*|выкл\b|"
    r"turn\s+(?:it\s+|the\s+tv\s+|tv\s+|the\s+television\s+)?off|switch\s+(?:it\s+|the\s+tv\s+)?off|"
    r"\bshut|power\s+off|\boff\b|\bstop\b"
)
_CANCEL_V_RX = re.compile(
    r"отмен\w*|убер\w*|сброс\w*|останов\w*|удал\w*|отключ\w*|выключ\w*|"
    r"\bcancel|\bstop\b|\bclear\b|\bremove\b|\bdelete\b|\bkill\b|\breset\b|\bdisable\b|turn\s+off|\bforget\b"
)

_USB_RX = re.compile(
    r"флешк\w*|\busb\b|юсб|юэсби|накопител\w*|flash\s*drive|\bflash\b|thumb\s*drive|pen\s*drive"
)
_USB_PHRASE_RX = re.compile(
    r"(?:\b(?:со?|из|на|from|on|off|via|с)\s+)?(?:the\s+|my\s+|моей\s+|этой\s+)?"
    r"(?:флешк\w*|usb(?:\s+(?:drive|stick|flash))?|юсб\w*|юэсби|накопител\w*|"
    r"flash\s*drive|flash|thumb\s*drive|pen\s*drive)"
)
_USB_STOP = {
    "что", "там", "есть", "на", "с", "со", "из", "the", "my", "мою", "мне", "what", "whats", "what's", "is", "on", "from",
    "there", "in", "посмотреть", "смотреть", "watch", "список", "list", "файлы", "files", "show",
    "покажи", "включи", "play", "запусти", "открой", "open", "найди", "find", "поставь", "put",
    "давай", "me", "её", "ее", "его", "it", "a", "устройство", "и", "and",
}

_STATUS_RX = re.compile(
    r"статус|\bstatus\b|что\s+(?:сейчас\s+)?(?:играет|идет|включено)|"
    r"что\s+за\s+(?:фильм|песня)|what(?:'s|\s+is)\s+playing|now\s+playing"
)

_UNMUTE_RX = re.compile(
    r"включ\w*\s+звук|верн\w*\s+звук|со\s+звуком|\bunmute\b|sound\s+on|размьют\w*|"
    r"звук\s+включ\w*|turn\s+(?:the\s+)?(?:sound|volume)\s+on"
)
_MUTE_RX = re.compile(
    r"без\s+звука|(?:выключ\w*|отключ\w*|убер\w*)\s+звук|заглуш\w*|\bmute\b|мьют|"
    r"turn\s+(?:the\s+)?(?:sound|volume)\s+off|sound\s+off"
)
_VOLUP_RX = re.compile(
    r"громче|погромче|прибав\w+|увелич\w+|добав\w+\s+(?:звук|громк\w*)|"
    r"\blouder\b|volume\s+up|turn\s+(?:it\s+|the\s+volume\s+|the\s+sound\s+)?up|\bincrease\b|\braise\b|звук\s+выше|"
    r"громк\w*\s+(?:выше|больше)"
)
_VOLDOWN_RX = re.compile(
    r"тише|потише|убав\w+|уменьш\w*|\bquieter\b|\bsofter\b|volume\s+down|"
    r"turn\s+(?:it\s+|the\s+volume\s+|the\s+sound\s+)?down|\bdecrease\b|\blower\b|звук\s+ниже|"
    r"громк\w*\s+(?:ниже|меньше)"
)

_SKIP_RX = re.compile(
    r"перемот\w*|промот\w*|\bskip\b|\brewind\b|fast[\s-]?forward|\bforward\b"
)
_SKIP_BACK_RX = re.compile(r"назад|\bback\b|\bbackward|\brewind\b|обратно")
_PLAYPAUSE_RX = re.compile(
    r"play[\s/-]*pause|\btoggle\b|плей[\s/-]*пауз\w*|пауз\w*[\s/-]*плей|переключ\w*\s+воспроизведен\w*"
)
_PAUSE_RX = re.compile(
    r"пауз\w*|\bpause\b|стоп\b|останов\w*|приостанов\w*|\bstop\b|\bhold\s+on\b|подожди"
)
_RESUME_RX = re.compile(
    r"продолж\w*|возобнов\w*|\bresume\b|\bcontinue\b|\bunpause\b|keep\s+playing"
)

_HDMI_RX = re.compile(r"hdmi|хдми|приставк\w*|\binput\b|вход\b|источник\w*|\bsource\b")
_SAVER_RX = re.compile(r"заставк\w*|скринсейвер\w*|screen\s*saver")

_YT_RX = re.compile(r"\b(?:ютуб\w*|ютьюб\w*|ютюб\w*|youtube|you\s+tube)")
_YT_CUT_RX = re.compile(
    r"(?:\b(?:на|в|во|on|in|from|via|через|с)\s+)?\b(?:ютуб\w*|ютьюб\w*|ютюб\w*|youtube|you\s+tube)"
)
_BROWSER_RX = re.compile(r"браузер\w*|\bbrowser\b|\bchrome\b|интернет\w*|\binternet\b")
_SETTINGS_RX = re.compile(r"настройк\w*|\bsettings?\b")
_CHANNELS_RX = re.compile(
    r"\bканал\w*|телевидени\w*|телепередач\w*|\bэфир\w*|\bchannels?\b|live\s+tv|tv\s+guide"
)

_TV_NOUN = r"(?:телек\w*|телевизор\w*|тв|экран\w*|tv|television|screen)"
_TV_ON_RX = re.compile(
    r"^(?:(?:включ\w*|врубай\w*|вруби|turn\s+on|switch\s+on|power\s+on)\s+(?:(?:the|мой|наш|my)\s+)?%s"
    r"|%s\s+on|проснись|wake\s+up|включи\s+его)$" % (_TV_NOUN, _TV_NOUN)
)
_TV_OFF_RX = re.compile(
    r"^(?:(?:выключ\w*|отключ\w*|выруб\w*|погаси|гаси)"
    r"(?:\s+(?:%s|его|всё|все|это|все\s+это))?"
    r"|(?:turn|switch|shut|power)\s+(?:the\s+|my\s+|it\s+)*(?:%s\s+)?(?:off|down)(?:\s+(?:the\s+)?(?:%s|it))?"
    r"|%s\s+off|off|shut\s?down|спать)$" % (_TV_NOUN, _TV_NOUN, _TV_NOUN, _TV_NOUN)
)

_HOME_FULL_RX = re.compile(
    r"^(?:домой|на\s+главн\w+|главн\w+(?:\s+экран)?|домашн\w+(?:\s+экран)?|home(?:\s+screen)?|"
    r"рабоч\w+\s+стол|меню|menu|the\s+home(?:\s+screen)?)$"
)
_HOME_RX = re.compile(
    r"домой|на\s+главн\w+|главн\w+\s+экран|домашн\w+\s+экран|\bhome\b|рабоч\w+\s+стол|\bменю\b|\bmenu\b"
)
_BACK_FULL_RX = re.compile(r"^(?:назад|back|go\s+back|the\s+back)$")
_BACK_RX = re.compile(r"\bназад\b|\bвернись\b|\bback\b|\bвыйди\b|\bвыход\b|\bexit\b|\bотмена\b|\bвернуться\b")

_KIDS_RX = re.compile(r"детск\w*\s+режим\w*|режим\w*\s+дет\w*|\bkids?\s+mode|\bchild(?:ren)?(?:'s)?\s+mode")
_KIDS_OFF_RX = re.compile(
    r"выключ\w*|отключ\w*|убер\w*|отмен\w*|сним\w*|выйд\w*|без\s+дет\w*|"
    r"\boff\b|\bdisable\b|\bexit\b|\bstop\b|\bcancel\b|\bleave\b|\bend\b"
)
_MODE_FALLBACK = {
    "rude": [r"будь\w*\s+(?:дерзк\w*|груб\w*|хам\w*)", r"(?:дерзк\w*|груб\w*)\s+режим",
             r"режим\s+(?:дерзк\w*|груб\w*)", r"\bbe\s+(?:rude|sarcastic|savage)\b", r"\brude\s+mode\b"],
    "polite": [r"будь\w*\s+(?:вежлив\w*|джентльмен\w*)", r"вежлив\w*\s+режим",
               r"режим\s+вежлив\w*", r"\bbe\s+(?:polite|nice|a\s+gentleman)\b", r"\bpolite\s+mode\b"],
}
_MODE_FALLBACK = {k: [re.compile(p) for p in v] for k, v in _MODE_FALLBACK.items()}

_GENERIC_NOUNS = {
    "видео", "video", "фильм", "movie", "film", "сериал", "кино", "it", "это", "его", "её", "ее", "that", "this",
}
_LEAD_GENERIC_RX = re.compile(
    r"^(?:фильм\w*|сериал\w*|мультик\w*|мультфильм\w*|кино|movie|film|series|show|video|видео)\s+"
    r"(?!(?:с|со|про|о|об|на|about|with|of|from|on|for)\b)"
)
_LEAD_ME_RX = re.compile(r"^(?:мне|нам|me|us)\s+")


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _strip_both(t, o, chars=" ,"):
    a = len(t) - len(t.lstrip(chars))
    t = t[a:]
    o = o[a:]
    b = len(t) - len(t.rstrip(chars))
    if b:
        t = t[:len(t) - b]
        o = o[:len(o) - b]
    return t, o


def _strip_fillers(t, o):
    while True:
        m = _FILLER_RX.match(t)
        if not m or m.end() == 0:
            return t, o
        t, o = t[m.end():], o[m.end():]


def _cut(t, o, rx):
    m = rx.search(t)
    if not m:
        return t, o
    return t[:m.start()] + " " + t[m.end():], o[:m.start()] + " " + o[m.end():]


def _squash(t, o):
    # collapse repeated spaces consistently
    t2 = re.sub(r"\s+", " ", t)
    if len(t2) == len(t):
        return t, o
    out_t, out_o = [], []
    prev_space = False
    for ct, co in zip(t, o):
        if ct.isspace():
            if prev_space:
                continue
            prev_space = True
        else:
            prev_space = False
        out_t.append(ct)
        out_o.append(co)
    return "".join(out_t), "".join(out_o)


def _is_clause_start(rest):
    r = rest.lstrip(" ,")
    r, _ = _strip_fillers(r, r)
    if not r:
        return False
    return bool(_START_RX.match(r) or _TIME_START_RX.match(r))


def _split_clauses(o, n):
    spans = []
    start = 0
    for m in _SEP_RX.finditer(n):
        if m.start() < start:
            continue
        if _is_clause_start(n[m.end():]):
            spans.append((start, m.start()))
            start = m.end()
    spans.append((start, len(n)))
    return spans


def _act(cmd, arg=None):
    return {"cmd": cmd, "arg": arg}


def _first_number(t):
    for tok in _TOKEN_RX.findall(t):
        v = _numval(tok)
        if v is not None and tok not in ("a", "an", "half", "пол"):
            return max(1, int(round(v)))
    return None


def _strip_media_verb(t, o):
    m = _MEDIA_RX.match(t)
    if m:
        return t[m.end():], o[m.end():], True
    return t, o, False


def _title_from(t, o):
    """Remainder text -> best search title (original case, translated if known)."""
    t, o = _squash(*_strip_both(t, o))
    m = _LEAD_ME_RX.match(t)
    if m:
        t, o = t[m.end():], o[m.end():]
    m = _LEAD_GENERIC_RX.match(t)
    if m:
        t, o = t[m.end():], o[m.end():]
    t, o = _strip_both(t, o)
    return map_title(o) if o else ""


def _usb_title(t, o):
    t, o, _ = _strip_media_verb(*_strip_both(t, o))
    t, o = _cut(t, o, _USB_PHRASE_RX)
    t, o = _squash(*_strip_both(t, o))
    words_t = t.split()
    words_o = o.split()
    if len(words_t) != len(words_o):
        words_o = words_t
    # trim stop words from both edges and drop them if nothing meaningful remains
    if all(w.strip(",") in _USB_STOP for w in words_t):
        return None
    a, b = 0, len(words_t)
    while a < b and words_t[a].strip(",") in _USB_STOP:
        a += 1
    while b > a and words_t[b - 1].strip(",") in _USB_STOP:
        b -= 1
    title = _clean_title(" ".join(words_o[a:b]))
    return title or None


# --------------------------------------------------------------------------
# clause parser
# --------------------------------------------------------------------------
def _parse_clause(t, o):
    t, o = _strip_both(t, o)
    while True:
        m = _TRAIL_RX.search(t)
        if m and m.start() > 0:
            t, o = t[:m.start()], o[:m.start()]
        else:
            break
    t, o = _strip_fillers(*_strip_both(t, o))
    t, o = _squash(*_strip_both(t, o))
    if not t:
        return []

    dur = parse_duration(t)
    timer_word = _TIMER_WORD_RX.search(t)

    # timer cancel / timer
    if timer_word and re.search(r"таймер|\btimer\b", t) and _CANCEL_V_RX.search(t) and dur is None:
        return [_act("timer_cancel")]
    if dur and (timer_word or _OFF_WORD_RX.search(t)):
        return [_act("timer", dur)]
    if timer_word and re.search(r"таймер|\btimer\b", t):
        return []  # timer with no usable duration

    # usb
    if _USB_RX.search(t):
        return [_act("usb", _usb_title(t, o))]

    # status
    if _STATUS_RX.search(t):
        return [_act("status")]

    # questions / small talk go to the model
    if _QWORD_RX.match(t):
        return []

    # sound
    if _UNMUTE_RX.search(t):
        return [_act("unmute")]
    if _MUTE_RX.search(t):
        return [_act("mute")]
    if _VOLUP_RX.search(t):
        return [_act("vol_up", _first_number(t) or 3)]
    if _VOLDOWN_RX.search(t):
        return [_act("vol_down", _first_number(t) or 3)]

    # seek
    if _SKIP_RX.search(t):
        if _SKIP_BACK_RX.search(t):
            return [_act("skip_back")]
        return [_act("skip_fwd")]

    # play / pause
    if _PLAYPAUSE_RX.search(t):
        return [_act("play_pause")]
    if _PAUSE_RX.search(t):
        return [_act("pause")]
    if _RESUME_RX.search(t):
        return [_act("resume")]

    if _HDMI_RX.search(t):
        return [_act("input_hdmi")]
    if _SAVER_RX.search(t):
        return [_act("saver")]

    # apps
    if _YT_RX.search(t):
        t2, o2 = _cut(t, o, _YT_CUT_RX)
        t2, o2, _ = _strip_media_verb(*_squash(*_strip_both(t2, o2)))
        title = _title_from(t2, o2)
        if not title or _norm(title).strip() in _GENERIC_NOUNS:
            return [_act("open_app", "youtube")]
        return [_act("media", title)]
    if _CHANNELS_RX.search(t):
        return [_act("open_app", "channels")]
    if _BROWSER_RX.search(t):
        return [_act("open_app", "browser")]
    if _SETTINGS_RX.search(t):
        return [_act("open_app", "settings")]

    # tv power
    if _TV_ON_RX.match(t):
        return [_act("tv_on")]
    if _TV_OFF_RX.match(t):
        return [_act("tv_off")]

    # media / home / back
    rem_t, rem_o, had_verb = _strip_media_verb(t, o)
    if had_verb:
        rem_t, rem_o = _squash(*_strip_both(rem_t, rem_o))
        if not rem_t or rem_t in _GENERIC_NOUNS:
            return [_act("resume")]
        if _HOME_FULL_RX.match(rem_t):
            return [_act("home")]
        if _BACK_FULL_RX.match(rem_t):
            return [_act("back")]
        title = _title_from(rem_t, rem_o)
        if not title:
            return [_act("resume")]
        return [_act("media", title)]

    if _HOME_RX.search(t):
        return [_act("home")]
    if _BACK_RX.search(t):
        return [_act("back")]
    return []


# --------------------------------------------------------------------------
# public: parse
# --------------------------------------------------------------------------
def _detect_mode(n):
    ph = _persona().get("switch_phrases", {})
    for mode in ("rude", "polite"):
        for p in ph.get(mode, []):
            if _norm(p).strip() and _norm(p) in n:
                return mode
    for mode, rxs in _MODE_FALLBACK.items():
        for rx in rxs:
            if rx.search(n):
                return mode
    return None


def parse(text):
    text = text if isinstance(text, str) else ""
    text = text.strip()
    lang = "ru" if _has_cyr(text) else "en"
    result = {"lang": lang, "actions": [], "chat": False, "mode": None, "kids": None}
    if not text:
        return result
    n = _norm(text)
    if len(n) != len(text):  # paranoia: keep indices aligned
        n = text.lower()

    if _KIDS_RX.search(n):
        result["kids"] = False if _KIDS_OFF_RX.search(n) else True
        return result

    mode = _detect_mode(n)
    if mode:
        result["mode"] = mode
        return result

    actions = []
    for s, e in _split_clauses(text, n):
        t, o = _strip_both(n[s:e], text[s:e])
        actions.extend(_parse_clause(t, o))
    result["actions"] = actions
    result["chat"] = not actions
    return result


# --------------------------------------------------------------------------
# public: reply
# --------------------------------------------------------------------------
def ru_plural(n, one, few, many):
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _hours_str(h, lang):
    if lang == "ru":
        return "%d %s" % (h, ru_plural(h, "час", "часа", "часов"))
    return "%d %s" % (h, "hour" if h == 1 else "hours")


def _mins_str(m, lang):
    if lang == "ru":
        return "%d %s" % (m, ru_plural(m, "минуту", "минуты", "минут"))
    return "%d %s" % (m, "minute" if m == 1 else "minutes")


def dur_phrase(minutes, lang="ru"):
    """90 -> '1 час 30 минут' / '1 hour 30 minutes'; 120 -> '2 часа'; 1 -> '1 минуту'."""
    minutes = int(minutes)
    h, m = divmod(minutes, 60)
    if h == 0:
        return _mins_str(m, lang)
    if m == 0:
        return _hours_str(h, lang)
    return "%s %s" % (_hours_str(h, lang), _mins_str(m, lang))


_MIN_PH_RX = re.compile(r"\{minutes\}(?:\s+(?:минут\w*|minutes?|мин\b))?")
_HOUR_PH_RX = re.compile(r"\{hours\}(?:\s+(?:час\w*|hours?))?")


def _fill_timer(line, minutes, lang):
    if "{hours}" in line and "{minutes}" in line:
        h, m = divmod(int(minutes), 60)
        line = _HOUR_PH_RX.sub(lambda _m: _hours_str(h, lang), line)
        line = _MIN_PH_RX.sub(lambda _m: _mins_str(m, lang), line)
        return line
    phrase = dur_phrase(minutes, lang)
    line = _MIN_PH_RX.sub(lambda _m: phrase, line)
    line = _HOUR_PH_RX.sub(lambda _m: phrase, line)
    return line


_LAST = {}


def _pick(lines, memo_key, rng):
    last = _LAST.get(memo_key)
    cands = [l for l in lines if l != last] or list(lines)
    choice = rng.choice(cands)
    _LAST[memo_key] = choice
    return choice


_BANK_KEY = {
    "pause": "pause", "play_pause": "pause", "vol_up": "volume_up", "vol_down": "volume_down",
    "mute": "mute", "tv_off": "tv_off", "tv_on": "tv_on", "home": "home", "back": "back",
    "usb": "usb", "timer": "timer",
}


def _lines(entry, lang):
    if not isinstance(entry, dict):
        return []
    return entry.get(lang) or entry.get("en" if lang == "ru" else "ru") or []


def reply(result, persona="rude", rng=random):
    if not result or result.get("chat") or not result.get("actions"):
        return ""
    data = _persona()
    if persona not in ("rude", "polite") or persona not in data:
        persona = "rude"
    p = data.get(persona) or {}
    bank, movies = p.get("bank", {}), p.get("movies", {})
    lang = result.get("lang", "ru")
    actions = result["actions"]
    first = actions[0]
    cmd, arg = first["cmd"], first.get("arg")

    line = ""
    if cmd == "media":
        title = str(arg or "")
        low = title.lower()
        sub = "dune" if low == "dune" else "interstellar" if low == "interstellar" else "default"
        lines = _lines(movies.get(sub), lang)
        if lines:
            line = _pick(lines, (persona, "movies." + sub, lang), rng).replace("{title}", title)
    elif cmd == "timer":
        lines = _lines(bank.get("timer"), lang)
        if lines:
            line = _fill_timer(_pick(lines, (persona, "timer", lang), rng), int(arg), lang)
    elif cmd == "open_app" and arg == "youtube":
        lines = _lines(bank.get("youtube"), lang)
        if lines:
            line = _pick(lines, (persona, "youtube", lang), rng).replace("{title}", "YouTube")
    elif cmd in _BANK_KEY:
        key = _BANK_KEY[cmd]
        lines = _lines(bank.get(key), lang)
        if lines:
            line = _pick(lines, (persona, key, lang), rng)

    if cmd == "media":
        for a in actions[1:]:
            if a["cmd"] == "timer":
                ph = dur_phrase(a["arg"], lang)
                extra = ("Таймер на %s." if lang == "ru" else "Sleep timer: %s.") % ph
                line = (line + " " + extra).strip()
                break
    return line


if __name__ == "__main__":
    import sys
    phrase = " ".join(sys.argv[1:]) or sys.stdin.read()
    res = parse(phrase)
    print(json.dumps(res, ensure_ascii=False))
    print(reply(res))

#!/usr/bin/env python3
"""Build a chat-format JSONL dataset for fine-tuning the TV Butler model.

Python 3 standard library only. Works on Windows, Linux and macOS.

Every example is {"messages": [system, (few-shot turns...), user, assistant]} and uses
EXACTLY the format butler/butler.py:ask_llm sends to the model:

  system    = persona["system"]
  user      = "<owner text>\\n[done: <action>] [reply in English|Russian]"
  assistant = the one-line reply

Sources (all optional except the persona file):
  a) butler/persona.json   fewshot turns + bank lines (paired with synthetic owner phrases)
  b) butler.log            lines from ~/tv-butler/butler.log that YOU marked as good
  c) my_examples.csv       columns: said, action, reply  (you write these by hand; best data)

Examples:
  python training/make_dataset.py --persona rude --lang both --out data/train.jsonl
  python training/make_dataset.py --csv my_examples.csv --log butler_good.log --val 0.1
"""
import argparse
import csv
import json
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PERSONA = os.path.join(HERE, "..", "butler", "persona.json")
DEFAULT_SCRIPT = os.path.join(HERE, "..", "butler", "script.json")

CYR = re.compile("[а-яё]")
LAT = re.compile("[a-z]")

# ---------------------------------------------------------------------------
# Synthetic owner phrases for the bank lines. key -> lang -> [(owner text, action)].
# The bank in persona.json only has replies, so we pair each reply with phrases
# the owner could plausibly say for that action. Edit/extend freely.
# Placeholders: {title}, {minutes} are filled in both the phrase and the reply.
# ---------------------------------------------------------------------------
PHRASES = {
    "volume_up": {
        "en": [("louder", "volume up"), ("turn it up", "volume up"), ("volume up a bit", "volume up"),
               ("I can't hear anything", "volume up"), ("make it louder please", "volume up")],
        "ru": [("сделай громче", "volume up"), ("погромче", "volume up"), ("прибавь звук", "volume up"),
               ("ничего не слышно", "volume up"), ("добавь громкость", "volume up")],
    },
    "volume_down": {
        "en": [("quieter", "volume down"), ("turn it down", "volume down"), ("lower the volume", "volume down"),
               ("too loud", "volume down"), ("a bit quieter please", "volume down")],
        "ru": [("потише", "volume down"), ("сделай тише", "volume down"), ("убавь звук", "volume down"),
               ("слишком громко", "volume down"), ("уменьши громкость", "volume down")],
    },
    "mute": {
        "en": [("mute", "muted"), ("mute it", "muted"), ("shut it up for a second", "muted"), ("sound off", "muted")],
        "ru": [("выключи звук", "muted"), ("без звука", "muted"), ("замолчи на минутку", "muted"),
               ("убери звук", "muted")],
    },
    "pause": {
        "en": [("pause", "paused"), ("pause it", "paused"), ("stop for a second", "paused"),
               ("hold on, pause", "paused")],
        "ru": [("поставь на паузу", "paused"), ("пауза", "paused"), ("останови на секунду", "paused"),
               ("стоп, я отойду", "paused")],
    },
    "timer": {
        "en": [("sleep timer for {minutes} minutes", "sleep timer {minutes} min"),
               ("turn the TV off in {minutes} minutes", "sleep timer {minutes} min"),
               ("set a timer for {minutes} minutes", "sleep timer {minutes} min")],
        "ru": [("поставь таймер на {minutes} минут", "sleep timer {minutes} min"),
               ("выключи телевизор через {minutes} минут", "sleep timer {minutes} min"),
               ("таймер сна {minutes} минут", "sleep timer {minutes} min")],
    },
    "tv_off": {
        "en": [("turn the TV off", "TV off"), ("switch it off", "TV off"), ("good night", "TV off"),
               ("that's enough for today", "TV off")],
        "ru": [("выключи телевизор", "TV off"), ("выключи", "TV off"), ("спокойной ночи", "TV off"),
               ("на сегодня хватит", "TV off")],
    },
    "tv_on": {
        "en": [("turn the TV on", "TV on"), ("wake up", "TV on"), ("switch it on", "TV on")],
        "ru": [("включи телевизор", "TV on"), ("просыпайся", "TV on"), ("включи", "TV on")],
    },
    "home": {
        "en": [("go home", "home screen"), ("main menu", "home screen"), ("take me to the home screen", "home screen")],
        "ru": [("на главную", "home screen"), ("главный экран", "home screen"), ("выйди в главное меню", "home screen")],
    },
    "back": {
        "en": [("go back", "back"), ("back", "back"), ("previous screen", "back")],
        "ru": [("назад", "back"), ("вернись назад", "back"), ("верни обратно", "back")],
    },
    "usb": {
        "en": [("play something from the flash drive", "USB: first file"), ("play the USB stick", "USB: first file"),
               ("what is on the flash drive", "USB: first file")],
        "ru": [("включи что-нибудь с флешки", "USB: first file"), ("запусти флешку", "USB: first file"),
               ("что на флешке", "USB: first file")],
    },
    "chat": {
        "en": [("how are you", "none, chat question"), ("what can you do", "none, chat question"),
               ("tell me something", "none, chat question"), ("are you bored", "none, chat question"),
               ("say something", "none, chat question")],
        "ru": [("как дела", "none, chat question"), ("что ты умеешь", "none, chat question"),
               ("расскажи что-нибудь", "none, chat question"), ("тебе скучно", "none, chat question"),
               ("скажи что-нибудь", "none, chat question")],
    },
    "error": {
        "en": [("play something on YouTube", "failed: YouTube did not open"),
               ("open Netflix", "failed: app did not start")],
        "ru": [("включи что-нибудь на ютубе", "failed: YouTube did not open"),
               ("открой нетфликс", "failed: app did not start")],
    },
}

YT_PHRASES = {
    "en": ["play {title}", "put on {title}", "I want to watch {title}", "find {title} on YouTube", "start {title}"],
    "ru": ["включи {title}", "поставь {title}", "хочу посмотреть {title}", "найди {title} на ютубе", "запусти {title}"],
}

# (english title, russian title as the owner would say it). Used for the youtube bank and "movies".
EXTRA_TITLES = [("Shrek", "Шрека"), ("The Matrix", "Матрицу"), ("Harry Potter", "Гарри Поттера"),
                ("lofi music", "лоуфай"), ("a horror movie", "какой-нибудь ужастик"),
                ("cat videos", "видео про котиков"), ("Joe Rogan", "Джо Рогана")]
MOVIE_TITLES = {"dune": ("Dune", "Дюну"), "interstellar": ("Interstellar trailer", "Интерстеллар")}

MINUTES = [10, 15, 20, 30, 45, 60, 90, 120]


# ---------------------------------------------------------------------------

def is_ru(text):
    return bool(CYR.search(text.lower()))


def lang_name(text):
    """Same rule as the box: Cyrillic in the owner's text -> Russian."""
    return "Russian" if is_ru(text) else "English"


def user_content(text, action, lang_label=None):
    return f"{text}\n[done: {action or 'none, chat'}] [reply in {lang_label or lang_name(text)}]"


def reply_ok(reply, lang_label, max_words=18):
    """Same sanity rule as ask_llm: right language, <= 18 words, one line, not empty."""
    reply = reply.strip()
    if not reply or "\n" in reply:
        return False
    ru = len(CYR.findall(reply.lower())) > len(LAT.findall(reply.lower()))
    return ru == (lang_label == "Russian") and len(reply.split()) <= max_words


def clean_reply(s):
    s = (s or "").strip().split("\n")[0].strip(" \"'«»")
    return re.sub(r"[\U0001F000-\U0001FFFF☀-➿]", "", s).strip()  # no emojis, like the box


class Builder:
    def __init__(self, persona, fewshot_turns, rng):
        self.system = persona["system"]
        self.rng = rng
        self.prefix = []
        for f in persona["fewshot"][:fewshot_turns]:
            fl = lang_name(f["user"])
            self.prefix += [{"role": "user", "content": user_content(f["user"], f["action"], fl)},
                            {"role": "assistant", "content": f["reply"]}]
        self.rows = []      # (source, example)
        self.dropped = {}   # reason -> count

    def drop(self, why):
        self.dropped[why] = self.dropped.get(why, 0) + 1

    def add(self, source, text, action, reply, lang_label=None):
        text = (text or "").strip()
        reply = clean_reply(reply)
        if not text:
            return self.drop("empty owner text")
        ll = lang_label or lang_name(text)
        max_words = 18
        if source == "script":  # hand-written lines: keep the long jokes, and they answer in their own language
            ll, max_words = lang_name(reply), 40
        if not reply_ok(reply, ll, max_words):
            return self.drop(f"bad reply ({source})")
        msgs = [{"role": "system", "content": self.system}] + self.prefix + [
            {"role": "user", "content": user_content(text, action, ll)},
            {"role": "assistant", "content": reply}]
        self.rows.append((source, {"messages": msgs}))


def sample_phrases(lst, n, rng):
    lst = list(lst)
    rng.shuffle(lst)
    return lst[:n] if n < len(lst) else lst


def from_persona(b, persona, langs, expand, fewshot_in_context, rng):
    # (a1) fewshot turns. If they are already placed in the context of every example
    # (fewshot_turns > 0) they are skipped as targets: the model would just copy them.
    if not fewshot_in_context:
        for f in persona["fewshot"]:
            if lang_name(f["user"]).lower()[:2] == "ru" and "ru" not in langs:
                continue
            if lang_name(f["user"]).lower()[:2] == "en" and "en" not in langs:
                continue
            b.add("fewshot", f["user"], f["action"], f["reply"])

    bank = persona.get("bank", {})
    for key, per_lang in bank.items():
        for lang in langs:
            for line in per_lang.get(lang, []):
                if key == "youtube":
                    titles = list(EXTRA_TITLES)
                    rng.shuffle(titles)
                    for en_t, ru_t in titles[:expand]:
                        title = ru_t if lang == "ru" else en_t
                        act_title = en_t  # the box passes English titles to YouTube
                        text = rng.choice(YT_PHRASES[lang]).format(title=title)
                        b.add("bank", text, f"YouTube: {act_title}", line.replace("{title}", act_title))
                    continue
                pool = PHRASES.get(key, {}).get(lang)
                if not pool:
                    continue
                for text, action in sample_phrases(pool, expand, rng):
                    m = rng.choice(MINUTES)
                    b.add("bank", text.replace("{minutes}", str(m)), action.replace("{minutes}", str(m)),
                          line.replace("{minutes}", str(m)).replace("{title}", "it"))

    # (a2) movie-specific lines: "movies": {"dune": {"ru": [...], "en": [...]}, "default": {...}}
    for name, per_lang in persona.get("movies", {}).items():
        for lang in langs:
            for line in per_lang.get(lang, []):
                if name in MOVIE_TITLES:
                    en_t, ru_t = MOVIE_TITLES[name]
                    pairs = [(en_t, ru_t)]
                else:  # "default": generic lines used for any other title
                    pairs = rng.sample(EXTRA_TITLES, min(expand, len(EXTRA_TITLES)))
                for en_t, ru_t in pairs[:max(expand, 1)]:
                    title = ru_t if lang == "ru" else en_t
                    text = rng.choice(YT_PHRASES[lang]).format(title=title)
                    b.add("movies", text, f"YouTube: {en_t}", line.replace("{title}", en_t))


def _as_list(v):
    if v is None:
        return []
    return [str(x) for x in v] if isinstance(v, (list, tuple)) else [str(v)]


def script_pairs(data):
    """Yield (said, action, reply) from butler/script.json.

    The real file has "triggers": [{"match": [...], "lines": [...], "action": "tv_off"}]. Other shapes also work:
      {"who are you": "line"}                          phrase -> line
      {"who are you": {"reply": "line", "action": "tv_off"}}
      {"lines": [{"phrases": [...], "replies": [...], "action": "..."}]}   (a list at any key)
    Keys read per entry: phrases|phrase|say|match|triggers|said, replies|reply|line|lines|text, action.
    Entries that cannot be read are skipped."""
    def entry(phrases, spec):
        if isinstance(spec, dict):
            reps = []
            for k in ("replies", "reply", "line", "lines", "text"):
                reps += _as_list(spec.get(k))
            act = spec.get("action") or ""
            if isinstance(act, dict):
                act = act.get("cmd") or ""
            act = {"tv_off": "TV off", "tv_on": "TV on"}.get(str(act), str(act))
        else:
            reps, act = _as_list(spec), ""
        for ph in phrases:
            for r in reps:
                yield ph, act, r

    def walk(node):
        if isinstance(node, list):
            for item in node:
                if isinstance(item, dict):
                    phr = []
                    for k in ("phrases", "phrase", "say", "match", "triggers", "said"):
                        phr += _as_list(item.get(k))
                    if phr:
                        yield from entry(phr, item)
                    else:
                        yield from walk(item)
        elif isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, str) or (isinstance(v, list) and v and all(isinstance(x, str) for x in v)):
                    yield from entry([k], v)
                elif isinstance(v, dict) and any(x in v for x in ("reply", "replies", "line", "lines", "text")):
                    yield from entry([k], v)
                else:
                    yield from walk(v)

    if isinstance(data, dict):  # keep only the "triggers" list of the real script.json (movie roasts, timer and start lines are not phrase pairs)
        data = data["triggers"] if "triggers" in data else {k: v for k, v in data.items() if not k.startswith("_")}
    yield from walk(data)


def from_script(b, path, langs):
    """Add the pre-written lines of butler/script.json as training pairs."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        print(f"[script] {path} not found, skipped.", file=sys.stderr)
        return 0
    except ValueError as e:
        print(f"[script] {path} is not valid JSON, skipped: {e}", file=sys.stderr)
        return 0
    n = 0
    for said, action, reply in script_pairs(data):
        ll = lang_name(said)
        if ("ru" if ll == "Russian" else "en") not in langs:
            continue
        b.add("script", said, action, reply)
        n += 1
    return n


def from_log(b, path, take_all, langs):
    """butler.log JSON lines. A line is used if it has "good": true (you add that by hand),
    or, with --log-all, if the model wrote the reply. Add "fixed": "better reply" to correct a line."""
    lines = []
    with open(path, encoding="utf-8-sig") as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw:
                continue
            try:
                lines.append(json.loads(raw))
            except ValueError:
                b.drop("log: broken JSON line")
    lines = [x for x in lines if x.get("event") == "say"]
    marked = any("good" in x or "fixed" in x for x in lines)
    if not marked and not take_all:
        print(f"[log] {path}: no line has \"good\": true. Mark good lines, or use --log-all "
              "(then only replies written by the model are taken).", file=sys.stderr)
    n = 0
    for x in lines:
        good = bool(x.get("good")) or bool(x.get("fixed"))
        via = str(x.get("via", ""))
        if not good:
            if not take_all or not via.startswith("model"):
                continue
        lang = x.get("lang") or ("ru" if is_ru(x.get("said", "")) else "en")
        if lang not in langs:
            continue
        acts = x.get("actions") or []
        action = "; ".join(f"{a.get('cmd')} {a.get('arg') or ''}".strip() for a in acts) or "none, chat"
        # the box labels the reply language by the detected lang, not by the owner's script
        b.add("log", x.get("said", ""), action, x.get("fixed") or x.get("reply", ""),
              "Russian" if lang == "ru" else "English")
        n += 1
    return n


def from_csv(b, path, langs):
    n = 0
    with open(path, encoding="utf-8-sig", newline="") as fh:
        sample = fh.read(2048)
        fh.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        rd = csv.DictReader(fh, dialect=dialect)
        rd.fieldnames = [(c or "").strip().lower() for c in (rd.fieldnames or [])]
        for need in ("said", "reply"):
            if need not in rd.fieldnames:
                sys.exit(f"{path}: column '{need}' not found. Needed columns: said, action, reply")
        for row in rd:
            said, reply = (row.get("said") or "").strip(), (row.get("reply") or "").strip()
            if not said or not reply:
                continue
            ll = lang_name(said)
            if ("ru" if ll == "Russian" else "en") not in langs:
                continue
            b.add("csv", said, (row.get("action") or "").strip(), reply)
            n += 1
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--persona", choices=["rude", "polite"], default="rude")
    ap.add_argument("--persona-file", default=DEFAULT_PERSONA, help="path to persona.json")
    ap.add_argument("--lang", choices=["en", "ru", "both"], default="both")
    ap.add_argument("--out", default="data/train.jsonl")
    ap.add_argument("--val", type=float, default=0.1, help="validation share, 0 = none (default 0.1)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--csv", help="hand-written examples: columns said, action, reply")
    ap.add_argument("--log", "--from-log", dest="log", help="butler.log copied from the box (JSON lines)")
    ap.add_argument("--include-script", action=argparse.BooleanOptionalAction, default=True,
                    help="add the lines of butler/script.json as training pairs (default on; --no-include-script to skip)")
    ap.add_argument("--script-file", default=DEFAULT_SCRIPT, help="path to script.json")
    ap.add_argument("--log-all", action="store_true",
                    help="with --log: also take every model-written reply, not only lines marked \"good\": true")
    ap.add_argument("--no-persona-bank", action="store_true",
                    help="do not use persona.json bank/movies lines (only csv/log/fewshot)")
    ap.add_argument("--expand", type=int, default=3,
                    help="owner phrasings generated per bank line (default 3)")
    ap.add_argument("--fewshot", type=int, default=-1,
                    help="how many persona few-shot turns to put before each example. "
                         "Default = all, which is exactly what the box sends. 0 = none (shorter, faster training).")
    a = ap.parse_args()

    with open(a.persona_file, encoding="utf-8") as fh:
        persona = json.load(fh)[a.persona]
    rng = random.Random(a.seed)
    langs = ["en", "ru"] if a.lang == "both" else [a.lang]
    nfs = len(persona["fewshot"]) if a.fewshot < 0 else a.fewshot

    b = Builder(persona, nfs, rng)
    if not a.no_persona_bank:
        from_persona(b, persona, langs, max(a.expand, 1), nfs > 0, rng)
    elif nfs == 0:
        for f in persona["fewshot"]:
            b.add("fewshot", f["user"], f["action"], f["reply"])
    if a.include_script:
        from_script(b, a.script_file, langs)
    n_csv = from_csv(b, a.csv, langs) if a.csv else 0
    n_log = from_log(b, a.log, a.log_all, langs) if a.log else 0

    # deduplicate on the whole example, keep first
    seen, rows = set(), []
    for src, ex in b.rows:
        k = json.dumps(ex["messages"], ensure_ascii=False, sort_keys=True)
        if k not in seen:
            seen.add(k)
            rows.append((src, ex))
    dups = len(b.rows) - len(rows)
    if not rows:
        sys.exit("No examples produced. Check the options.")

    rng.shuffle(rows)
    n_val = int(round(len(rows) * a.val)) if a.val > 0 and len(rows) >= 10 else 0
    val, train = rows[:n_val], rows[n_val:]

    out_dir = os.path.dirname(os.path.abspath(a.out))
    os.makedirs(out_dir, exist_ok=True)

    def dump(path, items):
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            for _, ex in items:
                fh.write(json.dumps(ex, ensure_ascii=False) + "\n")

    dump(a.out, train)
    val_path = None
    if val:
        base, ext = os.path.splitext(a.out)
        val_path = (base.replace("train", "val") if "train" in os.path.basename(base) else base + "_val") + ext
        dump(val_path, val)

    by_src = {}
    for s, _ in rows:
        by_src[s] = by_src.get(s, 0) + 1
    n_ru = sum(1 for _, ex in rows if "[reply in Russian]" in ex["messages"][-2]["content"])
    print(f"persona={a.persona} lang={a.lang} few-shot turns in context={nfs} seed={a.seed}")
    print(f"examples after dedupe: {len(rows)}  (duplicates removed: {dups})")
    print("by source: " + ", ".join(f"{k}={v}" for k, v in sorted(by_src.items())))
    print(f"language: English={len(rows) - n_ru}, Russian={n_ru}")
    if b.dropped:
        print("dropped: " + ", ".join(f"{k}={v}" for k, v in sorted(b.dropped.items())))
    print(f"train: {len(train)} -> {a.out}")
    if val_path:
        print(f"val:   {len(val)} -> {val_path}")
    if len(rows) < 300:
        print("NOTE: fewer than 300 examples. Persona-only data is a starting point; add your own via "
              "--csv / --log (see docs/TRAINING.md).")


if __name__ == "__main__":
    main()

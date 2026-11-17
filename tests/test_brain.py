import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "butler"))

import brain
from brain import parse, reply


def cmds(text):
    return [(a["cmd"], a["arg"]) for a in parse(text)["actions"]]


class ParseTests(unittest.TestCase):
    def test_chain_dune_ru(self):
        r = parse("включи Дюну и выключи через 2 часа")
        self.assertEqual(r["actions"], [{"cmd": "media", "arg": "Dune"}, {"cmd": "timer", "arg": 120}])
        self.assertEqual(r["lang"], "ru")
        self.assertFalse(r["chat"])

    def test_chain_dune_comma(self):
        self.assertEqual(cmds("Включи Дюну, и выключи телек через два часа"),
                         [("media", "Dune"), ("timer", 120)])

    def test_chain_dune_en(self):
        r = parse("play Dune and turn off in 2 hours")
        self.assertEqual(r["actions"], [{"cmd": "media", "arg": "Dune"}, {"cmd": "timer", "arg": 120}])
        self.assertEqual(r["lang"], "en")

    def test_chain_then(self):
        self.assertEqual(cmds("включи шрек а потом выключи через час"), [("media", "Shrek"), ("timer", 60)])
        self.assertEqual(cmds("put on the matrix then sleep timer 30 minutes"),
                         [("media", "The Matrix"), ("timer", 30)])

    def test_chain_time_first(self):
        self.assertEqual(cmds("включи интерстеллар и через час выключи"),
                         [("media", "Interstellar"), ("timer", 60)])

    def test_tom_and_jerry_not_split(self):
        self.assertEqual(cmds("включи Тома и Джерри"), [("media", "Тома и Джерри")])
        self.assertEqual(cmds("play tom and jerry"), [("media", "tom and jerry")])

    def test_media_map(self):
        self.assertEqual(cmds("поставь Гарри Поттера"), [("media", "Harry Potter")])
        self.assertEqual(cmds("найди котиков"), [("media", "cats")])
        self.assertEqual(cmds("включи лофай"), [("media", "lofi hip hop")])
        self.assertEqual(cmds("play lo-fi"), [("media", "lofi hip hop")])
        self.assertEqual(cmds("покажи Матрицу"), [("media", "The Matrix")])
        self.assertEqual(cmds("show me interstellar"), [("media", "Interstellar")])

    def test_media_unknown_keeps_text(self):
        self.assertEqual(cmds("включи Во все тяжкие"), [("media", "Во все тяжкие")])

    def test_tv_off_no_time(self):
        self.assertEqual(cmds("выключи телек"), [("tv_off", None)])
        self.assertEqual(cmds("turn off the tv"), [("tv_off", None)])
        self.assertEqual(cmds("выключи телевизор"), [("tv_off", None)])

    def test_tv_on(self):
        self.assertEqual(cmds("включи телевизор"), [("tv_on", None)])
        self.assertEqual(cmds("turn on the tv"), [("tv_on", None)])

    def test_timer_variants(self):
        self.assertEqual(cmds("выключи через час"), [("timer", 60)])
        self.assertEqual(cmds("выключись через час"), [("timer", 60)])
        self.assertEqual(cmds("выключи через полтора часа"), [("timer", 90)])
        self.assertEqual(cmds("выключи через 30 минут"), [("timer", 30)])
        self.assertEqual(cmds("turn off in 2 hours"), [("timer", 120)])
        self.assertEqual(cmds("sleep timer 30 minutes"), [("timer", 30)])
        self.assertEqual(cmds("turn off in one hour"), [("timer", 60)])
        self.assertEqual(cmds("turn off in 45 minutes"), [("timer", 45)])
        self.assertEqual(cmds("поставь таймер на двадцать пять минут"), [("timer", 25)])
        self.assertEqual(cmds("выключи через полчаса"), [("timer", 30)])

    def test_timer_cancel(self):
        self.assertEqual(cmds("отмени таймер"), [("timer_cancel", None)])
        self.assertEqual(cmds("cancel the timer"), [("timer_cancel", None)])

    def test_volume(self):
        self.assertEqual(cmds("громче"), [("vol_up", 3)])
        self.assertEqual(cmds("сделай громче на 5"), [("vol_up", 5)])
        self.assertEqual(cmds("потише"), [("vol_down", 3)])
        self.assertEqual(cmds("тише на пять"), [("vol_down", 5)])
        self.assertEqual(cmds("volume up"), [("vol_up", 3)])
        self.assertEqual(cmds("turn it down by 2"), [("vol_down", 2)])

    def test_mute_unmute(self):
        self.assertEqual(cmds("выключи звук"), [("mute", None)])
        self.assertEqual(cmds("mute"), [("mute", None)])
        self.assertEqual(cmds("включи звук"), [("unmute", None)])
        self.assertEqual(cmds("unmute"), [("unmute", None)])

    def test_pause_resume(self):
        self.assertEqual(cmds("пауза"), [("pause", None)])
        self.assertEqual(cmds("поставь на паузу"), [("pause", None)])
        self.assertEqual(cmds("pause"), [("pause", None)])
        self.assertEqual(cmds("продолжи"), [("resume", None)])
        self.assertEqual(cmds("resume"), [("resume", None)])
        self.assertEqual(cmds("play"), [("resume", None)])

    def test_play_pause(self):
        self.assertEqual(cmds("play pause"), [("play_pause", None)])
        self.assertEqual(cmds("плей пауза"), [("play_pause", None)])

    def test_hdmi(self):
        self.assertEqual(cmds("переключи на приставку"), [("input_hdmi", None)])
        self.assertEqual(cmds("переключи на HDMI"), [("input_hdmi", None)])
        self.assertEqual(cmds("switch input"), [("input_hdmi", None)])

    def test_home_back(self):
        self.assertEqual(cmds("домой"), [("home", None)])
        self.assertEqual(cmds("go home"), [("home", None)])
        self.assertEqual(cmds("назад"), [("back", None)])
        self.assertEqual(cmds("go back"), [("back", None)])
        self.assertEqual(cmds("включи Назад в будущее"), [("media", "Назад в будущее")])

    def test_open_app(self):
        self.assertEqual(cmds("открой ютуб"), [("open_app", "youtube")])
        self.assertEqual(cmds("open youtube"), [("open_app", "youtube")])
        self.assertEqual(cmds("открой браузер"), [("open_app", "browser")])
        self.assertEqual(cmds("включи каналы"), [("open_app", "channels")])
        self.assertEqual(cmds("включи телевидение"), [("open_app", "channels")])
        self.assertEqual(cmds("открой настройки"), [("open_app", "settings")])
        self.assertEqual(cmds("включи на ютубе котиков"), [("media", "cats")])

    def test_usb(self):
        self.assertEqual(cmds("включи с флешки Аватар"), [("usb", "Аватар")])
        self.assertEqual(cmds("что на флешке"), [("usb", None)])
        self.assertEqual(cmds("play Avatar from usb"), [("usb", "Avatar")])
        self.assertEqual(cmds("what's on the usb"), [("usb", None)])

    def test_skip(self):
        self.assertEqual(cmds("перемотай вперёд"), [("skip_fwd", None)])
        self.assertEqual(cmds("перемотай назад"), [("skip_back", None)])
        self.assertEqual(cmds("skip ahead"), [("skip_fwd", None)])

    def test_status_saver(self):
        self.assertEqual(cmds("что сейчас играет"), [("status", None)])
        self.assertEqual(cmds("status"), [("status", None)])
        self.assertEqual(cmds("включи заставку"), [("saver", None)])
        self.assertEqual(cmds("screensaver"), [("saver", None)])

    def test_chat(self):
        for q in ("что посмотреть вечером?", "какая сегодня погода", "tell me a joke", "how are you"):
            r = parse(q)
            self.assertEqual(r["actions"], [], q)
            self.assertTrue(r["chat"], q)

    def test_mode_switch(self):
        r = parse("будь дерзким")
        self.assertEqual((r["mode"], r["actions"], r["chat"]), ("rude", [], False))
        self.assertEqual(parse("Be polite")["mode"], "polite")
        self.assertEqual(parse("будь вежливым")["mode"], "polite")

    def test_kids(self):
        self.assertIs(parse("включи детский режим")["kids"], True)
        self.assertIs(parse("выключи детский режим")["kids"], False)
        self.assertIs(parse("kids mode")["kids"], True)
        self.assertIs(parse("turn off kids mode")["kids"], False)
        self.assertEqual(parse("детский режим")["actions"], [])

    def test_lang(self):
        self.assertEqual(parse("пауза")["lang"], "ru")
        self.assertEqual(parse("pause")["lang"], "en")

    def test_mixed_case_no_punct(self):
        self.assertEqual(cmds("ВКЛЮЧИ дюну И ВЫКЛЮЧИ ЧЕРЕЗ ДВА ЧАСА"), [("media", "Dune"), ("timer", 120)])


class ReplyTests(unittest.TestCase):
    def setUp(self):
        brain._LAST.clear()
        self.rng = random.Random(1)

    def test_ru_plural(self):
        p = brain.ru_plural
        self.assertEqual(p(1, "минуту", "минуты", "минут"), "минуту")
        self.assertEqual(p(2, "минуту", "минуты", "минут"), "минуты")
        self.assertEqual(p(5, "минуту", "минуты", "минут"), "минут")
        self.assertEqual(p(11, "минуту", "минуты", "минут"), "минут")
        self.assertEqual(p(21, "минуту", "минуты", "минут"), "минуту")
        self.assertEqual(p(14, "минуту", "минуты", "минут"), "минут")

    def test_dur_phrase(self):
        self.assertEqual(brain.dur_phrase(1, "ru"), "1 минуту")
        self.assertEqual(brain.dur_phrase(2, "ru"), "2 минуты")
        self.assertEqual(brain.dur_phrase(5, "ru"), "5 минут")
        self.assertEqual(brain.dur_phrase(60, "ru"), "1 час")
        self.assertEqual(brain.dur_phrase(120, "ru"), "2 часа")
        self.assertEqual(brain.dur_phrase(300, "ru"), "5 часов")
        self.assertEqual(brain.dur_phrase(90, "ru"), "1 час 30 минут")
        self.assertEqual(brain.dur_phrase(60, "en"), "1 hour")
        self.assertEqual(brain.dur_phrase(45, "en"), "45 minutes")

    def test_timer_reply_ru(self):
        for mins, expect in ((1, "1 минуту"), (2, "2 минуты"), (5, "5 минут"), (60, "1 час"), (120, "2 часа"), (300, "5 часов")):
            for persona in ("rude", "polite"):
                brain._LAST.clear()
                res = {"lang": "ru", "actions": [{"cmd": "timer", "arg": mins}], "chat": False, "mode": None, "kids": None}
                line = reply(res, persona, self.rng)
                self.assertIn(expect, line)
                self.assertNotIn("{", line)

    def test_timer_reply_en(self):
        res = parse("turn off in 2 hours")
        line = reply(res, "rude", self.rng)
        self.assertIn("2 hours", line)
        self.assertNotIn("{", line)

    def test_media_dune_bank(self):
        res = parse("включи Дюну")
        line = reply(res, "rude", self.rng)
        self.assertTrue(line)
        data = brain._persona()["rude"]["movies"]["dune"]["ru"]
        self.assertIn(line, data)

    def test_media_default_title(self):
        res = parse("включи Тома и Джерри")
        line = reply(res, "rude", self.rng)
        self.assertIn("Тома и Джерри", line)
        self.assertNotIn("{title}", line)

    def test_chain_appends_timer_ru(self):
        line = reply(parse("включи Дюну и выключи через 2 часа"), "polite", self.rng)
        self.assertTrue(line.endswith("Таймер на 2 часа."), line)

    def test_chain_appends_timer_en(self):
        line = reply(parse("play Dune and turn off in 2 hours"), "rude", self.rng)
        self.assertTrue(line.endswith("Sleep timer: 2 hours."), line)

    def test_chat_empty_reply(self):
        self.assertEqual(reply(parse("что посмотреть вечером?")), "")

    def test_no_repeat(self):
        res = parse("пауза")
        prev = None
        for _ in range(40):
            line = reply(res, "rude", random.Random())
            self.assertTrue(line)
            self.assertNotEqual(line, prev)
            prev = line

    def test_bank_keys(self):
        for text, ok in (("громче", True), ("выключи телек", True), ("домой", True), ("с флешки", True),
                         ("открой ютуб", True), ("mute", True)):
            brain._LAST.clear()
            self.assertEqual(bool(reply(parse(text), "polite", self.rng)), ok, text)


if __name__ == "__main__":
    unittest.main(verbosity=1)

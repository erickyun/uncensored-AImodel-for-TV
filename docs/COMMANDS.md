# Commands

You can type these in Telegram, say them to Siri through the Shortcut, or send them over HTTP. English and Russian both work. In tests 80 of 80 phrasings were understood.

One rule: start a request with a verb (play, включи, поставь, найди). A bare title like "Dune" goes to chat, not to YouTube.

## Command list

| What | Russian example | English example |
| --- | --- | --- |
| Play on YouTube by title | включи Дюну, поставь лоуфай | play Dune, play lofi |
| Chain commands | включи Дюну и выключи через 2 часа | play Dune and turn off in 2 hours |
| Open a link | открой https://youtu.be/... | open https://youtu.be/... |
| Open an app | открой Netflix, запусти Megogo | open Netflix, launch Twitch |
| Home / main menu (apps screen) | домой, главное меню | home, main menu, open main screen, home screen, go home |
| Close YouTube | закрой ютуб | close youtube, exit |
| Back | назад | back |
| Pause, resume, stop | пауза, продолжи, стоп | pause, resume, stop |
| Next, previous | следующее, предыдущее | next, previous |
| Skip ahead, rewind | перемотай вперёд, перемотай назад | skip ahead, rewind |
| Volume | громче, тише, громкость 10, громкость 50%, максимум, минимум | louder, quieter, volume 10, volume 50%, max, min |
| Mute | без звука, верни звук | mute, unmute |
| Channels | следующий канал, предыдущий канал, канал 5 | next channel, previous channel, channel 5 |
| Subtitles | субтитры | subtitles |
| Sleep timer | выключи через 30 минут, сколько осталось, отмени таймер | sleep in 30 minutes, how long left, cancel timer |
| TV off, on | выключи телевизор, включи телевизор, спокойной ночи | turn off the TV, turn on the TV, good night |
| Time | сколько времени | what time is it |
| Help | что ты умеешь | what can you do |
| Model | какая ты модель | which model are you |
| Say something aloud | скажи ужин готов | say dinner is ready |
| Voice off (banner only) | молчи | voice off, be quiet, mute yourself |
| Voice on | говори | voice on, talk to me, turn on your voice, talk |
| On-screen terminal | покажи терминал, скрой терминал | show terminal, hide terminal |
| Character | будь вежливым, будь грубым | be polite, be rude |
| Kids mode | детский режим включи, детский режим выключи | kids mode on, kids mode off |
| Status | статус | status |
| Screensaver | заставка | screensaver |
| USB flash drive | включи Дюну с флешки | play Dune from the flash drive |

Notes:

- "Home" opens the apps screen of the box. On boxes with an operator launcher the butler navigates to its Apps tab.
- YouTube links open in the YouTube app. Other links open in the TV Bro browser.
- "YouTube" means the official YouTube for Android TV or [SmartTube](https://github.com/yuliskov/SmartTube) (stable, beta, F-Droid and the old `com.liskovsoft` builds), whichever is installed; SmartTube wins when both are. With SmartTube the search is not typed on screen: the video is found and opened by link. To force one, set `youtube_app` in config.json to its package name.
- "Good night" turns off the TV and applies the bedtime rule.
- Kids mode blocks horror and stops playback after the limit (60 minutes by default).
- Dictation fillers are ignored: a leading "Okay," and the word "please" do not change the command.
- Phrasings are flexible. The ones above are examples, not an exact grammar.

## Scripted lines

These phrases are matched exactly (case and punctuation ignored) and answered with pre-written lines from `butler/script.json`. They are not model output. The file is re-read on every request, so you can edit it without a restart.

| Say | What happens |
| --- | --- |
| which model are you / what model are you / какая ты модель | Pre-written line about the model |
| who are you / ты кто | Pre-written line (more than one, used in turn) |
| roast me / прожарь меня | Pre-written roast |
| are you smart / ты умный | Pre-written line |
| thank you / thanks / спасибо | Pre-written line |
| good night / спокойной ночи | Pre-written line and the TV turns off |
| good morning / wake up / доброе утро | Pre-written line and the TV turns on |

The Telegram movie flow also uses pre-written roasts, one set per movie title and a default set (`ask_roast`), plus `start_lines` and `timer_line`. How to edit: [TRAINING.md](TRAINING.md).

## Movie settings in Telegram

When you ask for a movie through the Telegram bot ("play Dune"), the butler sends a roast, types the title in YouTube search on the TV, and asks three questions with buttons: Audio, then Quality, then Subtitles. After the last answer it plays the first real video; ads and Shorts are skipped. Skip them with `"ask_settings": false` in `config.json`. An unanswered question expires after 2 minutes and nothing auto-plays. The questions are not asked in kids mode, for Cyrillic titles, or when the box is offline.

| Button | What it really does |
| --- | --- |
| Audio: Original / Russian dub | Original searches the title as typed. Russian dub searches in Russian ("<title> трейлер на русском"), because the Latin query "russian dub" still returned the English trailer in a live test. It picks a Russian upload; it does not switch the audio track of a video. |
| Quality: 4K / HD | 4K adds `4k` to the search so a 4K upload is preferred. The YouTube app still chooses the actual stream. |
| Subtitles: On / Off | On presses the remote's CC key a few seconds after the video starts. It works only if the video has captions (not verified on every box). |

## Characters

The default is a sarcastic, slightly rude butler. Say "be polite" to calm it down and "be rude" to bring it back. The roasts that come with commands come from a pre-written line bank. Free questions go to the model.

You can also switch over HTTP, see below.

## HTTP API

Port 8099, on 127.0.0.1 only unless you set `host` in config.json. It only accepts connections from your home network (192.168.*, 10.*, 172.16-31.*, 127.*).

Every request except `/ping`, `/lib/` and `/media/` needs the API token in a header: `X-Butler-Token: <contents of ~/.config/tv-butler/api_token>`. The file is created on first start (mode 600). Without the header the answer is `401`. This stops web pages opened in the TV browser from sending commands to the butler.

| Request | What it does |
| --- | --- |
| `GET /say?q=...` | Send a command or a question. |
| `POST /say` with `{"text": "..."}` | Same, as JSON. |
| `GET /ping` | Is it alive. |
| `GET /state` | Current state (persona, kids mode, timers). |
| `GET /warm` | Pre-fills the model cache so the first reply is not slow. |
| `GET /set?persona=rude\|polite&kids=1\|0&bedtime=23:30&reply_lang=en\|ru` | Change settings. |
| `GET /lib/lib.html` | Offline media library for videos on a USB flash drive. |

Example:

```bash
curl -X POST http://127.0.0.1:8099/say -H "X-Butler-Token: $(cat ~/.config/tv-butler/api_token)" -H "Content-Type: application/json" -d '{"text": "play lofi"}'
```

Reply:

```json
{"reply": "Louder. Your neighbours will adore you.", "actions": [{"cmd": "vol_up", "arg": 3}], "lang": "en", "via": "rule+bank", "persona": "rude", "kids": false, "ms": 1}
```

`reply` is the text, `actions` is what the box did, `via` says whether a rule or the model answered, `ms` is the time taken.

Change settings:

```bash
curl -H "X-Butler-Token: $(cat ~/.config/tv-butler/api_token)" "http://127.0.0.1:8099/set?persona=polite&kids=1&bedtime=23:30&reply_lang=en"
```

To reach the API from another device, set `"host": "0.0.0.0"` in config.json (see [SHORTCUT.md](SHORTCUT.md)) and use the box IP instead of 127.0.0.1.

To find the box IP:

```bash
python ~/tv-butler/tools/detect.py
```

## USB flash drive

Put videos on a USB flash drive, plug it in, then say "play Dune from the flash drive" or open `http://127.0.0.1:8099/lib/lib.html` in the TV browser (`http://<box-ip>:8099/lib/lib.html` from another device only when `host` is `0.0.0.0`). Termux needs storage permission first, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

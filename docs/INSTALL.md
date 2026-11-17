# Install

This guide assumes you own an Android TV box and have never used a terminal. Plan for an hour, most of it waiting.

## What you need

- Android TV 9 or newer.
- 2 GB RAM or more, about 2.5 GB free storage.
- A remote or a USB mouse. You will click a few prompts on the TV.
- Internet on the box during install.

## Step 1. Turn on developer options

On the box: Settings > Device Preferences > About. Tap "Build" 7 times. You will see "You are now a developer".

Go back to Settings > Device Preferences > Developer options and turn on USB debugging. If your box has a "Network debugging" or "ADB debugging" switch, turn that on too.

## Step 2. Install the apps

You need three apps: Termux, Termux:API and Termux:Boot. Install all three from F-Droid, or all three from GitHub releases. Do not mix sources. Apps from different sources are signed with different keys and will not work together.

- F-Droid: https://f-droid.org
- GitHub releases: search for "termux-app", "termux-api" and "termux-boot" under github.com/termux

You also need Google TTS (Google Text-to-Speech). Most boxes have it. Check in Settings > Apps.

Open Termux:Boot once so Android registers it. Open Termux:API once too.

## Step 3. Run the installer

Open Termux and paste:

```bash
pkg install -y git && git clone https://github.com/Bodila51/uncensored-AImodel-for-TV ~/tv-butler && bash ~/tv-butler/install.sh
```

It takes 30 to 60 minutes. It builds llama.cpp on the box, so the box will get warm and Termux will look busy. Leave it alone. Keep the screen on if the box sleeps and kills the build.

During install the TV shows "Allow USB debugging from 127.0.0.1?". Tick "Always allow" and press OK. You may need the remote for this. The butler uses this to press buttons on the box itself.

The installer will:

1. Read your device (32/64-bit, CPU, RAM, storage).
2. Pick a model from the catalog of 189 free uncensored models at https://0xcodila.com/uncensored-ai/ and ask you to confirm it.
3. Optionally ask for a Telegram bot token (see below). You can press Enter to skip.
4. Set up autostart through Termux:Boot (`~/.termux/boot/tv-butler.sh`).
5. Run a self-test.

To see what the installer sees, or to pick a different model later:

```bash
python ~/tv-butler/tools/detect.py
python ~/tv-butler/tools/pick_model.py
```

## Step 4. Check that it works

```bash
sh ~/tv-butler/start.sh status
curl http://127.0.0.1:8099/ping
curl -X POST http://127.0.0.1:8099/say -H "Content-Type: application/json" -d '{"text": "what time is it"}'
```

If you hear nothing from the TV, read [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Telegram bot

Telegram lets you talk to the butler from anywhere with internet.

1. In Telegram, open @BotFather and send `/newbot`. Follow the questions. It gives you a token.
2. Paste the token when the installer asks. To add it later:

```bash
mkdir -p ~/.config/tv-butler
printf '%s' 'PASTE_YOUR_TOKEN_HERE' > ~/.config/tv-butler/telegram_token
chmod 600 ~/.config/tv-butler/telegram_token
sh ~/tv-butler/start.sh restart
```

3. Open your new bot in Telegram and send `/start`. The first person who does this becomes the owner. Nobody else can control the TV, so do it right away.

Plain text goes to the butler. `/status` and `/ping` also work.

Keep the token private. Anyone who has it can take over the bot.

## Start, stop, restart

```bash
sh ~/tv-butler/start.sh            # start
sh ~/tv-butler/start.sh restart
sh ~/tv-butler/start.sh stop
sh ~/tv-butler/start.sh status
```

After a reboot, Termux:Boot starts it for you. The first reply after a start is slow unless the model is warmed up. Autostart does this. To do it by hand:

```bash
curl http://127.0.0.1:8099/warm
```

## Config file

Settings are in `~/tv-butler/config.json`. Edit it, then run `sh ~/tv-butler/start.sh restart`.

| Key | What it does |
| --- | --- |
| `reply_lang` | `en` or `ru`. Language of replies. |
| `persona` | `rude` or `polite`. |
| `bedtime` | Time like `23:30`. After this the butler refuses to start things and tells you to sleep. |
| `kids_limit_min` | Minutes of viewing allowed in kids mode. Default 60. |
| `model_path` | Path to the GGUF model file. |
| `threads` | CPU threads for the model. On a 4 core box, 4 is fastest. |
| `ctx` | Context size. Lower it if Termux gets killed for memory. |
| `no_repack` | Turns off the ARM repack kernels. The installer sets it on 32-bit devices. See [BENCHMARKS.md](BENCHMARKS.md). |
| `adb_serial` | Which adb device to use. Normally set by the installer. |
| `channels_app` | The app used for channel up/down and "channel 5". |
| `port` | HTTP port. Default 8099. |

Logs are in `~/tv-butler/butler.log`:

```bash
tail -n 50 ~/tv-butler/butler.log
```

## Speed test

```bash
python ~/tv-butler/tools/bench.py
```

## Update

```bash
cd ~/tv-butler && git pull && sh start.sh restart
```

## Next

- What to say: [COMMANDS.md](COMMANDS.md)
- Siri and Apple Watch: [SHORTCUT.md](SHORTCUT.md)
- Train your own butler: [TRAINING.md](TRAINING.md)

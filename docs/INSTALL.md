# Install

This guide assumes you own an Android TV box and have never used a terminal. Plan for an hour, most of it waiting.

## What you need

- Android TV 9 or newer.
- 2 GB RAM or more, about 2.5 GB free storage.
- A remote or a USB mouse. You will click a few prompts on the TV.
- Internet on the box during install.
- Termux from F-Droid or GitHub (see step 2).

## Step 1. Turn on developer options and ADB debugging

On the box: Settings > Device Preferences > About. Tap "Build" 7 times. You will see "You are now a developer".

Go back to Settings > Device Preferences > Developer options and turn on USB debugging. If your box has a "Network debugging" or "ADB debugging" switch, turn that on too.

Alternative: Wireless debugging. On Android 11 and newer you can turn on "Wireless debugging" in Developer options and pair with a pairing code (Termux: `adb pair HOST:PORT`, then enter the code). Use it only if USB debugging does not give you the "Allow USB debugging" prompt. The default way the butler talks to the box is `127.0.0.1:5555`.

## Step 2. Install Termux

Install Termux from F-Droid (https://f-droid.org) or from GitHub releases (github.com/termux/termux-app). Do not use Google Play: that version is old.

The installer adds the plugin apps for you (Termux:API for voice, Termux:Boot for autostart, Termux:Float for the on-screen terminal) and picks the build that matches your Termux source. This is why Termux must come from F-Droid or GitHub, not a mix. Apps from different sources are signed with different keys and do not work together.

You also need Google TTS (Google Text-to-Speech). Most boxes have it. Check in Settings > Apps.

## Step 3. Run the one-line installer

Open Termux and paste:

```bash
curl -fsSL https://raw.githubusercontent.com/erickyun/uncensored-AImodel-for-TV/main/get.sh | bash
```

Leave it alone while it works. Keep the screen on if the box sleeps and kills the install.

During install the TV shows "Allow USB debugging from 127.0.0.1?". Tick "Always allow" and press OK. You may need the remote. The butler uses this to press buttons on the box itself.

What the installer does, in order, and about how long:

| Step | What | Time |
| --- | --- | --- |
| Packages | Installs python, git, cmake, adb, termux-api and friends with `pkg` | a few minutes |
| Device check | Reads 32/64-bit, CPU, RAM, storage | seconds |
| llama.cpp | Downloads a prebuilt build on ARMv8 boxes (32-bit `armv8l`, the most common TV box, and 64-bit `aarch64`), built by GitHub Actions and checked against the sha256 pinned in `tools/build_llama.sh`. Otherwise builds from source | a minute, or 30 to 60 minutes when building |
| Model | Picks a model that fits from the catalog of free uncensored models and downloads it (the default is 0.53 GB) | depends on your internet |
| Plugins | Installs Termux:API, Termux:Boot, Termux:Float for your Termux source | a few minutes |
| Overlay / panel | Lets the terminal window show over other apps and places it on the right 30% of the screen | about a minute, may ask you to confirm on the TV |
| Telegram | Asks for a bot token (optional, press Enter to skip) | a minute |
| Autostart and self-test | Sets up Termux:Boot and starts the butler | a minute |

Options: `--yes` (no questions), `--skip-build`, `--skip-model`, `--skip-pkg`, `--no-telegram`, `--no-panel`, `--no-plugins`, `--build-from-source`. Pass them after `bash -s --`:

```bash
curl -fsSL https://raw.githubusercontent.com/erickyun/uncensored-AImodel-for-TV/main/get.sh | bash -s -- --yes --no-telegram
```

If Play Protect blocks a plugin install: Settings > Developer options > turn off "Verify apps over USB", run the installer again, then turn it back on.

Prefer to do it by hand? This does the same thing from a clone:

```bash
pkg install -y git && git clone https://github.com/erickyun/uncensored-AImodel-for-TV ~/tv-butler && bash ~/tv-butler/install.sh
```

To see what the installer sees, or to pick a different model later:

```bash
python ~/tv-butler/tools/detect.py
python ~/tv-butler/tools/pick_model.py
```

## Step 4. Check that it works

```bash
python ~/tv-butler/tools/doctor.py
```

Doctor checks adb, the model server, voice, plugins, autostart and Telegram, and prints a fix for each problem. For a quick manual check:

```bash
sh ~/tv-butler/start.sh status
curl -X POST http://127.0.0.1:8099/say -H "X-Butler-Token: $(cat ~/.config/tv-butler/api_token)" -H "Content-Type: application/json" -d '{"text": "what time is it"}'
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

3. Send any message to @userinfobot in Telegram. It answers with your numeric user id. Type it when the installer asks. To set it later, add it to `~/tv-butler/config.json` and restart:

```json
"telegram_owner_id": "123456789"
```

Only this id is obeyed, and only in a private chat with the bot. Messages from anyone else and from groups are ignored. Without an owner id the bot does not start.

Several people can control the TV: list all their ids (each person gets theirs from @userinfobot). The installer accepts them separated by commas.

```json
"telegram_owner_id": ["123456789", "987654321"]
```

Everyone listed has full control, each in their own private chat with the bot, and the replies and choice buttons go only to the person who asked. There is one TV, so a new command from one person cancels a choice still waiting for another. If any entry is not a valid id, the bot stays off until it is fixed (`python ~/tv-butler/tools/doctor.py` or `sh ~/tv-butler/start.sh` shows which one).

Plain text goes to the butler. When you ask for a movie, the bot asks audio, quality and subtitles with buttons. Unanswered questions expire after 2 minutes and never auto-play.

Commands:

| Command | What it does |
| --- | --- |
| `/remote` | A keyboard of buttons: Vol −, Mute, Vol +, Rewind, Play/Pause, Forward, Back, Home, Screenshot, TV on, TV off, Close. Each press shows its result as a short popup; Close removes the remote from the chat. |
| `/screenshot` | Sends a photo of what is on the TV now. |
| `/status` | Is the butler up, kids mode, sleep timer, internet. |
| `/update` | First owner only. Shows the current and the latest commit of the update branch and asks before doing anything. On **Update**: fetches it, runs the tests, restarts the butler and the bot, and reports each step. If the tests fail, it goes back to the commit it had. It refuses when files in the repo were edited on the box. It does not rebuild llama.cpp or download a model: when those files changed, it tells you to run `install.sh`. |

The update branch is `update_branch` in config.json. Empty means the branch the box is on now (the one you installed from). Set it to switch, for example `"update_branch": "main"`.

Keep the token private. Anyone who has it can read what the bot receives, but still cannot control the TV without being the owner.

## iPhone Shortcut (Siri, Apple Watch)

Off by default (the HTTP API listens on 127.0.0.1 only). To turn it on, see [SHORTCUT.md](SHORTCUT.md).

## On-screen terminal

The installer sets up a Termux:Float window on the right 30% of the TV that shows the butler's live log. Say "show terminal" or "hide terminal". If it takes the remote focus, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Start, stop, restart

```bash
sh ~/tv-butler/start.sh            # start
sh ~/tv-butler/start.sh restart
sh ~/tv-butler/start.sh stop
sh ~/tv-butler/start.sh status
```

After a reboot, Termux:Boot starts it for you. The first reply after a start is slow unless the model is warmed up. Autostart does this. To do it by hand:

```bash
curl -H "X-Butler-Token: $(cat ~/.config/tv-butler/api_token)" http://127.0.0.1:8099/warm
```

## Config file

Settings are in `~/tv-butler/config.json`. install.sh creates it (step 4) with every setting and its default, then fills in the values for your box. It is not in git (it holds your owner id and box settings), so `git pull` never overwrites it. [`config.example.json`](../config.example.json) in the repo shows all settings with their defaults. Edit config.json, then run `sh ~/tv-butler/start.sh restart`.

No config.json yet (for example after a manual install)? Start from the example:

```bash
cp ~/tv-butler/config.example.json ~/tv-butler/config.json
```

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
| `host` | Where the HTTP API listens. Default `127.0.0.1` (this box only). `0.0.0.0` opens it to your home network. |
| `telegram_owner_id` | Numeric Telegram user id of who may control the TV: `"123456789"`, or several as `["123456789", "987654321"]`. Nobody else is obeyed. |
| `youtube_app` | Empty = automatic: SmartTube if installed, else official YouTube. Or a package name, e.g. `org.smarttube.stable` or `com.google.android.youtube.tv`. |
| `update_branch` | Git branch `/update` pulls from. Empty = the branch the box is on now. |
| `trace` | `true` writes every adb command and model call to `logs/trace.log` (the terminal panel shows it). Default `false`; the installer turns it on if you choose the panel. |
| `log_max_bytes` | `butler.log` is moved to `butler.log.1` past this size. Default 1000000 (1 MB). |

Events (one JSON line per request) are in `~/tv-butler/butler.log`. Process output (model server, bot, boot) is in `~/tv-butler/logs/`, and the live trace shown in the terminal panel is `logs/trace.log` (only written when `trace` is `true`). `butler.log` keeps one older copy, `butler.log.1`.

```bash
tail -n 50 ~/tv-butler/butler.log
ls ~/tv-butler/logs
```

## Speed test

```bash
python ~/tv-butler/tools/bench.py
```

## Update

```bash
cd ~/tv-butler && git pull && sh start.sh restart
```

## Uninstall

```bash
bash ~/tv-butler/uninstall.sh
```

It removes autostart, then asks if you want to delete the model and the llama.cpp build, and if you want to delete the Telegram token. To remove everything else, delete the folder: `rm -rf ~/tv-butler`. Stop the butler first with `sh ~/tv-butler/start.sh stop`. The Termux plugin apps stay installed; remove them in Android Settings > Apps if you want.

## Next

- What to say: [COMMANDS.md](COMMANDS.md)
- Siri and Apple Watch: [SHORTCUT.md](SHORTCUT.md)
- Train your own butler: [TRAINING.md](TRAINING.md)

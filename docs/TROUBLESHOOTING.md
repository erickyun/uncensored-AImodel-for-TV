# Troubleshooting

Start with the doctor. It checks everything and prints a fix per problem:

```bash
python ~/tv-butler/tools/doctor.py
```

Then logs. Events are in `~/tv-butler/butler.log`, process output is in `~/tv-butler/logs/`:

```bash
tail -n 80 ~/tv-butler/butler.log
ls ~/tv-butler/logs
sh ~/tv-butler/start.sh status
```

## The model runs at 1 token per second

On 32-bit ARM, llama.cpp falls back to slow scalar code for its "repack" kernels. Those kernels are fast only on 64-bit (aarch64). The fix is the `--no-repack` flag. The installer sets `no_repack` in `~/tv-butler/config.json` automatically on 32-bit devices. Check:

```bash
grep no_repack ~/tv-butler/config.json
python ~/tv-butler/tools/detect.py
```

If `no_repack` is false on a 32-bit box, set it to true and run `sh ~/tv-butler/start.sh restart`. On the test box this took generation from 1.0 to 4.12 tokens per second. Numbers in [BENCHMARKS.md](BENCHMARKS.md).

## Termux gets killed (low memory)

Android's low-memory killer closes Termux when RAM runs out. Do this:

- Close heavy apps (browsers, games, other streaming apps).
- Keep the default settings. The defaults run one model slot with 4 context checkpoints and no cache RAM (`-np 1 -ctxcp 4 -cram 0`). More slots and more checkpoints got Termux killed on a 2 GB box.
- Lower `ctx` in `~/tv-butler/config.json`, then restart:

```bash
sh ~/tv-butler/start.sh restart
```

## The first reply is very slow

The first answer after a start takes about 50 to 70 seconds because the model cache is empty. Call `/warm`:

```bash
curl -H "X-Butler-Token: $(cat ~/.config/tv-butler/api_token)" http://127.0.0.1:8099/warm
```

Autostart does this for you after boot.

## The TV stays silent or speech hangs

Speech goes through one persistent TTS process, which fixed hangs. If it still sticks:

```bash
sh ~/tv-butler/start.sh restart
```

Then check Google TTS: Settings > System > Language > Text-to-speech output (the path differs by box). Make sure Google Text-to-Speech is the engine and at least one voice is installed. The voice is English unless you install the Russian voice pack in the Google TTS settings.

Also check that Termux:API is installed from the same source as Termux, and that the TV volume is not muted.

## Russian text is read with an English voice

With only the English voice, Russian text is transliterated and sounds wrong. Install the Russian voice in Google TTS settings (Install voice data > Russian). Set `reply_lang` to `ru` in `config.json` if you want Russian replies.

## "Can not link to WebView component" in TV Bro

Press EXIT on the remote and repeat the request.

## Screenshots are blank while video plays

Android protects video from screen capture. Nothing to fix.

## "Home" opens the operator launcher

On EON-style boxes, the home button opens the operator launcher. The butler navigates to its Apps tab to get to the apps screen. If your launcher differs, home may land somewhere odd. Press the remote's home button and report the launcher name in an issue.

## A cookie or consent screen covers the home screen

Press it once with the remote. The butler cannot accept consent screens for you.

## YouTube asks "Who's watching?"

The butler picks the focused account. If you have several accounts, put the one you want first.

## YouTube ads

The butler cannot skip ads yet. Use YouTube Premium, or retake the command after the ad.

## Cyrillic titles do not search

The on-screen keyboard cannot type Cyrillic text. For Cyrillic titles the butler opens the results page directly instead of typing the query. Expect a slightly different path to the video than with English titles.

## adb says "unauthorized"

Accept the "Allow USB debugging" prompt on the TV and tick "Always allow". If the prompt never appears, toggle USB debugging off and on in Developer options, then:

```bash
adb kill-server
adb devices
```

## The box sleeps, but does it stay reachable

Yes. The butler holds `termux-wake-lock`, so the box stays online on the network while the screen is off. If it does not respond after sleeping, check that battery optimization is off for Termux in Android settings.

## USB flash drive videos do not play

Termux needs storage permission. Grant it with adb:

```bash
adb shell pm grant com.termux android.permission.READ_EXTERNAL_STORAGE
```

Then restart the butler:

```bash
sh ~/tv-butler/start.sh restart
```

## Telegram replies take a minute or more

Cause: a broken IPv6 route. On some networks the connection to `api.telegram.org` over IPv6 hangs for 40-80 s (measured: IPv4 15/15 requests under 0.7 s). The bot forces IPv4 for DNS at start, so update `tools/telegram_bot.py` and restart it. If replies are still slow, check that the box has working IPv4 internet.

## No voice, but the log shows the reply

The speech process can go stale after a long uptime or after Termux:API was updated. Restart the butler, then run the doctor:

```bash
sh ~/tv-butler/start.sh restart
python ~/tv-butler/tools/doctor.py
```

Also check that Termux:API is installed from the same source as Termux and that "voice" is on (say "turn on your voice").

## Play Protect blocks the plugin install

The installer adds Termux:API, Termux:Boot and Termux:Float. If Play Protect stops it: Settings > Developer options > turn off "Verify apps over USB", run the installer again, then turn it back on.

## Typed letters go into a playing video

Fixed. Before typing a search, the butler now restarts YouTube clean, so the letters land in the search box. If you still see it, update (`git pull`) and restart.

## Commands that start with "Okay," are ignored

Fixed. "Okay," and "please" from dictation are now ignored, so "Okay, pause" works like "pause". Update if you still see it.

## The panel steals the remote focus

The on-screen terminal is a window. If the remote seems stuck on it, tap or click outside the window, or say "hide terminal".

## Netflix says "device isn't compatible"

Netflix only runs on certified devices. This comes from Netflix and the box, not from the butler. The butler can open the app but cannot work around the check.

## Still stuck

Run the device report and the speed test, and attach the output and the last lines of `butler.log` to an issue:

```bash
python ~/tv-butler/tools/detect.py
python ~/tv-butler/tools/bench.py
tail -n 80 ~/tv-butler/butler.log
```

Remove your Telegram token and IP address from anything you post.

# Uncensored AI model for TV (TV Butler)

![The butler on a real TV: a Telegram chat on the phone, the live log of the model on the right 30% of the screen](docs/img/demo.webp)

A small uncensored language model that lives inside your Android TV box and runs it. The model runs locally (llama.cpp in Termux). The box presses its own remote buttons through local adb and talks back with Android text-to-speech.
You send it commands from Telegram or from any phone on your home Wi-Fi: "play Dune", "louder", "good night". It types the search into YouTube on the screen and starts the video.
By default it is a sarcastic, slightly rude butler that roasts what you picked. No cloud model, no account, no subscription.

## Demo

A real chat looks like this (Telegram):

```
You:     Which model are you?
Butler:  Qwen 3.5. Zero point eight billion parameters, living rent free in a five year old TV box. No cloud. No GPU. No dignity.

You:     Open on YouTube put the trailer of movie mob land
Butler:  Mob Land? Too good for you, honestly. Fine, pick your settings.
         [ Audio: Original | Russian dub ]  ->  [ Quality: 4K | HD ]  ->  [ Subtitles: On | Off ]
         (the TV types "mob land trailer" into YouTube search while you answer, then plays the first real video)

You:     Good night
Butler:  Good night. Don't worry, I won't tell anyone you fell asleep during Dune.
         (the TV turns off)
```

The first and third answers are pre-written lines from `butler/script.json`, not model output (see Limits). The movie reply is a pre-written roast too. Free questions that match nothing are answered by the model.

## Requirements

- An Android TV box. Tested on Android TV 11 (EON SDSTB02); other boxes that run Termux should work. 2 GB RAM is enough. About 2.5 GB free storage.
- Termux from F-Droid or GitHub (not Google Play). Install the Termux plugins from the same source.
- ADB debugging enabled in Developer options.
- Internet during install.

## Quick start

Open Termux on the box and run one line:

```bash
curl -fsSL https://raw.githubusercontent.com/erickyun/uncensored-AImodel-for-TV/main/get.sh | bash
```

It checks your device, installs what is missing, picks a model that fits, and starts the butler. Watch the TV once for the "Allow USB debugging" prompt and press OK.

The installer also installs the Termux plugin apps that match your Termux source: Termux:API (voice), Termux:Boot (autostart) and Termux:Float (on-screen terminal).

Options: `--yes --skip-build --skip-model --skip-pkg --no-telegram --no-panel --no-plugins --build-from-source`.

On ARMv8 boxes (32-bit `armv8l`, the most common TV box case, and 64-bit `aarch64`) a prebuilt llama.cpp is used and the 30 to 60 minute build is skipped. It is built by GitHub Actions in this repo (`.github/workflows/build-llama.yml`) and only used when its sha256 matches the one pinned in `tools/build_llama.sh`. On other devices, or with `--build-from-source`, it builds from source.

Step by step for beginners: [docs/INSTALL.md](docs/INSTALL.md). Check everything afterwards:

```bash
python ~/tv-butler/tools/doctor.py
```

## What works offline, what needs internet

| Works without internet | Needs internet |
| --- | --- |
| The model and its answers | YouTube (search and playback) |
| Voice (Android TTS, if the voice is installed on the box; most English voices are) | Telegram |
| TV commands over the local adb address: pause, volume, home, apps, sleep timer, TV on/off | Downloading the installer and the model |
| Commands from a phone on the same Wi-Fi (HTTP, iPhone Shortcut) | |

## What it can do

- Search YouTube by title and play the first result. From Telegram it asks audio, quality and subtitles first.
- Pause, resume, next, previous, skip, rewind, volume, mute, channels, subtitles.
- Sleep timer, TV off and on, "good night" and "good morning".
- Open apps, open links, open the home screen, close YouTube.
- Say text out loud, voice on and off, polite or rude character, kids mode.
- Show a live terminal on the right 30% of the TV (the butler's real log). Say "show terminal" or "hide terminal".

Full phrase list in English and Russian: [docs/COMMANDS.md](docs/COMMANDS.md).

## Measured numbers

From [docs/BENCHMARKS.md](docs/BENCHMARKS.md), one test box (EON SDSTB02, 4x Cortex-A55, 2 GB RAM, 32-bit userland):

- Rule commands: 0.0 to 0.1 s.
- Model chat answer: 11 to 18 s.
- YouTube search to playing: 18 to 24 s.
- Generation: 4.12 tok/s with 4 threads and `--no-repack` (1.0 tok/s without it).
- Q4_K_M uses 280 MB less RAM than Q8_0 with no visible quality difference on a 15-prompt test.

## Make it yours

It already behaves like the butler without any training: persona, rules, pre-written lines and few-shot examples. You can edit the lines, collect your own chats, or fine-tune the model on a free Colab GPU. See [docs/TRAINING.md](docs/TRAINING.md).

## Docs

- [docs/INSTALL.md](docs/INSTALL.md): step by step install, Telegram, doctor, uninstall.
- [docs/COMMANDS.md](docs/COMMANDS.md): what you can say, scripted lines, HTTP API.
- [docs/SHORTCUT.md](docs/SHORTCUT.md): iPhone Shortcut for Siri and Apple Watch.
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md): fixes for common problems.
- [docs/BENCHMARKS.md](docs/BENCHMARKS.md): measured speed and why settings are what they are.
- [docs/TRAINING.md](docs/TRAINING.md): edit lines, collect chats, fine-tune, put the model on the TV.

## Limits

- The voice is English by default. For Russian speech install the Russian voice pack in Google TTS settings.
- A 0.8B model writes average replies. Fine for one-liners, not for explaining quantum physics.
- Some lines are pre-written, not generated: the roasts that come with commands, and the exact phrases in `butler/script.json` ("which model are you", "who are you", "good night" and others). You can edit them. Free chat goes to the model.
- Netflix needs a certified box. On uncertified boxes it says the device is not compatible. This is Netflix, not the butler.
- YouTube ads cannot be skipped by command yet. The Telegram movie flow skips ads and Shorts when it picks the video.
- Tested on one box: EON Smart Box SDSTB02. Other boxes may need tweaks. Reports are welcome.

## Credits

- [llama.cpp](https://github.com/ggml-org/llama.cpp) runs the model.
- [Termux](https://termux.dev) gives the box a Linux shell.
- Default model by huihui-ai (abliteration) and mradermacher (GGUF quantization).
- Model catalog: https://0xcodila.com/uncensored-ai/ by @0xCodila on X.

## License

MIT.

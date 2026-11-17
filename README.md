# Uncensored AI model for TV (TV Butler)

TV Butler is a small uncensored language model that runs inside your Android TV box and controls the box itself. You tell it "play Dune" in Telegram, or say it to Siri, and it types the search into YouTube on the screen and starts the first result. It also does pause, volume, channels, subtitles, a sleep timer, TV on/off over HDMI-CEC, and it can read any text out loud through the TV speakers. By default it is a sarcastic, slightly rude butler that roasts what you picked.

Everything runs on the box. The model (default: Huihui-Qwen3.5-0.8B-abliterated, a 0.53 GB GGUF file) runs with llama.cpp inside Termux. The box presses its own buttons through local adb. No cloud model, no account, no subscription.

## What it can do

- Search YouTube by title and play the first result ("play lofi", "включи Дюну").
- Chain commands: "включи Дюну и выключи через 2 часа".
- Pause, resume, next, previous, skip ahead, rewind.
- Volume up/down, set to a number ("volume 10"), mute.
- Next/previous channel, "channel 5", subtitles.
- Sleep timer, TV off and on over HDMI-CEC, "good night".
- Open any installed app (Netflix, Prime, Disney+, Megogo, Twitch and so on).
- Open a YouTube link in the YouTube app, any other link in the TV Bro browser.
- Say any text out loud ("say dinner is ready") and show a banner on screen.
- Play videos from a USB flash drive through an offline media library page.
- Kids mode (no horror, 60 minute limit) and a bedtime rule.
- Switch character: "be polite" or "be rude".
- Talk to it from Telegram (from anywhere with internet), from an iPhone Shortcut, Siri or Apple Watch on your home Wi-Fi, or from any HTTP client.

Full list with example phrasings: [docs/COMMANDS.md](docs/COMMANDS.md).

## Limits

- A 0.8B model writes average replies. It is fine for one-liners and small talk. Do not ask it to explain quantum physics.
- Commands are matched by rules, and the roasts that come with them come from a pre-written line bank. The model itself answers free questions that are not commands. Start a request with a verb (play, включи, поставь, найди) or it goes to chat.
- It is slow on cheap hardware. Rule commands answer in under a second. Model chat takes 11 to 18 seconds. YouTube search to playing takes 18 to 24 seconds. See [docs/BENCHMARKS.md](docs/BENCHMARKS.md).
- YouTube needs internet. YouTube ads cannot be skipped yet.
- The voice is English by default. For Russian speech you install the Russian voice pack in Google TTS settings.
- Tested on one box: EON Smart Box SDSTB02 (Amlogic, 4x Cortex-A55, 2 GB RAM, 32-bit userland). Other boxes may need tweaks.

## What you need

- An Android TV box on Android TV 9 or newer, 2 GB RAM or more, about 2.5 GB free storage.
- Termux, Termux:API and Termux:Boot, all from the same source.
- Google TTS (already installed on most boxes).

## Quick install

Run this in Termux on the box:

```bash
pkg install -y git && git clone https://github.com/Bodila51/uncensored-AImodel-for-TV ~/tv-butler && bash ~/tv-butler/install.sh
```

It takes 30 to 60 minutes because it builds llama.cpp on the box. Do the prerequisite steps first and watch the TV once for the USB debugging prompt. Step by step: [docs/INSTALL.md](docs/INSTALL.md).

The installer checks your device (32 or 64 bit, CPU, RAM, storage) and picks a model that fits from the catalog of 189 free uncensored models at https://0xcodila.com/uncensored-ai/.

## After install: make it yours

Out of the box the model is generic and its replies are average. Fine-tune it on your own lines (your humour, your language, your family's shows) and it stops sounding like a stranger:

1. Collect 300 to 1000 examples: your phrases and the replies you want. `training/make_dataset.py` turns the butler's own log and line bank into a starter set.
2. Train a LoRA on a PC with an NVIDIA GPU or in free Google Colab (about 15 to 40 minutes for the 0.8B model).
3. Convert to GGUF, copy the file to the box, point `model_path` in `config.json` at it, `sh ~/tv-butler/start.sh restart`.

Step by step with exact commands: [docs/TRAINING.md](docs/TRAINING.md).

## Status

Tested on the EON SDSTB02 box: the installer run (device detection, model pick from the live catalog, config, autostart, start and self-test), all commands, Telegram, voice, and 54 unit tests (80 command phrasings). The llama.cpp build script uses the same flags and patches that built llama.cpp on that box, but a full fresh install from zero (package install, build, download) has not been run end to end yet. The training scripts are checked for syntax and data format only, not run on a GPU. Reports from other boxes are welcome.

## Docs

- [docs/INSTALL.md](docs/INSTALL.md): prerequisites, install, Telegram bot, config file.
- [docs/COMMANDS.md](docs/COMMANDS.md): what you can say, in English and Russian, and the HTTP API.
- [docs/SHORTCUT.md](docs/SHORTCUT.md): iPhone Shortcut for Siri and Apple Watch.
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md): slow replies, silence, killed Termux, adb problems.
- [docs/BENCHMARKS.md](docs/BENCHMARKS.md): measured speed and why settings are what they are.
- [docs/TRAINING.md](docs/TRAINING.md): fine-tune your own butler.

## Credits

- [llama.cpp](https://github.com/ggml-org/llama.cpp) runs the model.
- [Termux](https://termux.dev) gives the box a Linux shell.
- Default model by huihui-ai (abliteration) and mradermacher (GGUF quantization).
- Model catalog: https://0xcodila.com/uncensored-ai/ by @0xCodila on X.

## License

MIT.

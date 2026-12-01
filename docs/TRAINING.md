# Make the butler yours

Three levels, from no work to some work. Start at level 1. Most people never need level 3.

Status of this guide: `make_dataset.py` and `use_model.py` were run and unit-tested. The training script, the Colab notebook and the GGUF convert and quantize steps could **not** be run where this was written (no GPU, no Colab). Steps that rely on that are marked **[not verified]**. Time and memory numbers are **estimates**.

## Level 1. Out of the box (no training)

The butler already behaves like the butler without any fine-tuning. It is made of four parts you can read and edit:

1. `butler/persona.json`: the system prompt, 8 few-shot examples and a bank of pre-written lines per situation (volume, pause, timer, YouTube, and so on), for the `rude` and `polite` characters.
2. Rules in `butler/brain.py`: which phrase becomes which TV action. The model does not decide actions.
3. `butler/script.json`: exact phrases mapped to pre-written lines. These are not model output.
4. The few-shot turns in the prompt, which teach the model the format for free chat.

### Edit the scripted lines: `butler/script.json`

The file is re-read on every request, so no restart is needed.

```json
{
  "triggers": [
    {
      "match": ["who are you", "ты кто"],
      "lines": ["I'm your butler. I live in the TV and I'm not impressed.",
                "The only thing in this house smarter than your remote."],
      "action": "tv_off"
    }
  ],
  "ask_roast": {"dune": ["..."], "default": ["{title}? Fine, pick your settings."]},
  "timer_line": "Sleep timer set for {hours}.",
  "start_lines": ["Rolling."]
}
```

- `match`: phrases. The comparison ignores case and punctuation. The owner's whole phrase must equal one of them.
- `lines`: what it says. With several lines they are used in turn.
- `action`: optional TV command (`tv_off`, `tv_on` are used in the shipped file).
- `ask_roast`: the roast sent when you ask for a movie in Telegram. One entry per movie name, `default` for the rest, `{title}` is replaced with the title.
- `timer_line`, `start_lines`: the line for a sleep timer and for the start of a video.

### Edit the character: `butler/persona.json`

Change `system` (the instructions), `fewshot` (turns that show the model the format) or `bank` (lines for rule commands). Restart after editing: `sh ~/tv-butler/start.sh restart`. Keep replies to one short line. Keep it free of slurs, hate and sexual content.

## Level 2. Collect your own chats

Every request is logged as one JSON line in `~/tv-butler/butler.log` (events). Past 1 MB it moves to `butler.log.1` (only one old copy is kept), so copy both files regularly if you collect training data, or raise `log_max_bytes` in config.json. The line holds what you said, what the butler replied and which actions ran. Use it to build your own examples.

1. Copy the log to your PC (`adb pull` or `scp`).
2. Open it. In lines whose reply you like, add `"good": true`. To correct a reply, add `"fixed": "the better line"`. Only those lines are used.
3. Build the dataset:

```
python training/make_dataset.py --persona rude --lang both --from-log butler.log --csv my_examples.csv --out data/train.jsonl
```

This writes `data/train.jsonl` and `data/val.jsonl` (10 percent held back) and prints counts by source.

Flags (from the script itself):

| Flag | Meaning |
| --- | --- |
| `--persona rude\|polite` | Which character from `persona.json`. |
| `--lang en\|ru\|both` | Languages to include. |
| `--from-log FILE` (same as `--log`) | Log lines marked `good` or `fixed`. |
| `--log-all` | With `--from-log`: also take every reply the model wrote itself. Risky: its mistakes get copied back. |
| `--csv FILE` | Hand-written examples, columns `said,action,reply`. |
| `--include-script` / `--no-include-script` | Add the lines of `butler/script.json` as training pairs. On by default. `--script-file` points at another file. |
| `--no-persona-bank` | Use only your own data and the script lines. Good once you have 300+ examples. |
| `--expand N` | Owner phrasings generated per bank line (default 3). |
| `--fewshot N` | Few-shot turns put before each example. Default is all, which matches what the box sends. `0` is shorter and faster to train. |
| `--val 0.1`, `--seed 42`, `--out PATH` | Validation share, random seed, output file. |

Script lines longer than 18 words are dropped (the same sanity rule the box applies to model replies), and the count appears under "dropped".

Target 300 to 1000 examples. Quality beats quantity.

### `my_examples.csv`

```
said,action,reply
play the matrix,YouTube: The Matrix,Again with the Matrix. Pick the blue pill and finally go to bed.
сделай тише,volume down,Тише так тише. Соседи уже мысленно тебя поблагодарили.
who made you,"none, chat question",Some guy with a soldering iron. Do not ask for a refund.
```

- `said`: what you say, in your own words, English and Russian, short, with typos.
- `action`: what the rules already did: `volume up`, `paused`, `YouTube: Dune`, `sleep timer 30 min`, `TV off`, or `none, chat question`. Empty means chat.
- `reply`: ONE line, up to 14 words, in the language of `said`. No emojis, no quotes.

Good lines have one idea, one concrete detail (title, hour, volume) and a sting. Vary the openings. Mix about 60% commands, 30% chat questions and 10% hard ones (insults, things it cannot do). Do not put private details (names, addresses, Wi-Fi passwords) in the data: the tuned model can repeat them.

## Level 3. Fine-tune with LoRA on a free Colab GPU

The easy path is the notebook [training/colab_train.ipynb](../training/colab_train.ipynb) **[not verified: written without running Colab]**.

1. Open https://colab.research.google.com, choose File > Upload notebook, and pick `training/colab_train.ipynb` (or open it from GitHub).
2. Runtime > Change runtime type > T4 GPU.
3. Run the cells in order. They clone this repo, install `training/requirements.txt`, build the dataset (or let you upload your own `train.jsonl`, `butler.log`, `my_examples.csv`), run `train_lora.py`, convert the merged model to GGUF with llama.cpp `convert_hf_to_gguf.py`, quantize to Q4_K_M, and download `butler-Q4_K_M.gguf`.
4. The free session has time limits and may be reset. Download the file as soon as it exists.

Estimates **[not verified]**: about 15 to 40 minutes on a T4 for the 0.8B model with ~500 examples and the long prompt, 6 to 10 GB VRAM.

### What the training does

`training/train_lora.py` loads the base model in half precision (bf16 on RTX 30xx or newer, fp16 on a T4), adds a LoRA to the linear layers, trains only on the butler's reply (not on the prompt) and writes `out/<name>/adapter` and the merged fp16 model in `out/<name>/merged`. Every example is exactly what the box sends: the system prompt, the few-shot turns, then `"<text>\n[done: <action>] [reply in English|Russian]"`.

Check the first lines it prints: one training example with `[[COMPLETION]]` where the reply starts. The prompt must end with the assistant turn opened and an empty think block, and the completion must end with `<|im_end|>`.

Qwen3.5 needs **transformers 5 or newer** (versions seen on PyPI on 2026-11-17: transformers 5.23.0, peft 0.21.3, trl 1.18.1). `training/requirements.txt` has the list.

### On your own PC instead

With an NVIDIA GPU of 8+ GB VRAM, Python 3.10+ and about 10 GB free disk:

```
pip install torch --index-url https://download.pytorch.org/whl/cu124
pip install -r training/requirements.txt
python training/train_lora.py --base huihui-ai/Huihui-Qwen3.5-0.8B-abliterated --data data/train.jsonl --out out/butler --epochs 3
```

Out of memory? Use `--batch 2 --grad-accum 8`, or `--max-len 768`, or build the dataset with `--fewshot 0`. If the validation loss rises while the train loss falls, it is overfitting: use `--epochs 2` or more data. Other Hugging Face causal LMs also work with `--base` (only the Qwen family was looked at in detail).

Convert and quantize by hand **[not verified end to end]**:

```
git clone --depth 1 https://github.com/ggml-org/llama.cpp
pip install -r llama.cpp/requirements.txt
python llama.cpp/convert_hf_to_gguf.py out/butler/merged --outfile out/butler-f16.gguf --outtype f16
llama-quantize out/butler-f16.gguf out/butler-Q4_K_M.gguf Q4_K_M
```

`llama-quantize` comes from a llama.cpp release build or your own cmake build. The result should be about 0.5 GB for 0.8B. If the converter complains about tensor names or the tokenizer, use a newer llama.cpp.

## Level 4. Put the model on the TV

On the box, in Termux, with a link or a path:

```bash
python ~/tv-butler/tools/use_model.py <path-or-URL> [--name NAME]
```

What it does:

- Downloads a URL into `~/tv-butler/models/` (curl, with resume: run the same command again if it stops). A local path is used in place; `--copy` or `--name` copies it into `models/`.
- Checks the file starts with the GGUF magic bytes. If not, it stops and changes nothing.
- Warns if the file is bigger than about 35% of the box's RAM.
- Saves the current `model_path` as `model_path_prev` in `config.json`, sets the new one, and restarts with `python tools/run.py restart`.

Ways to get the file to the box: upload the `.gguf` somewhere with a direct link (for example a Hugging Face repo) and give the URL, or `adb push file.gguf /sdcard/Download/` from the PC and then `use_model.py /sdcard/Download/file.gguf --copy` in Termux (needs Termux storage access).

Go back to the previous model:

```bash
python ~/tv-butler/tools/use_model.py --rollback
```

Old files are never deleted. Running `--rollback` again switches forward.

### Compare before and after

1. Before switching, run the same phrases and save the output: `tests/phrases_basic.txt` and `python tools/bench.py`.
2. Switch, run again, compare.
3. Count valid replies: right language, one line, up to 14 to 18 words, makes sense, fits the character. The stock model scored 8 of 15 in our test. Aim for 13 or more.
4. Add 10 phrases you did not write examples for. If those are good the model learned the style. If only the old ones are good, it memorized.
5. After a week, copy `butler.log` again, mark good lines, rebuild and retrain.

## Honest limits

- 0.8B stays small. Fine-tuning improves style and coherence. It does not add knowledge or memory.
- Few or repetitive examples give repetitive lines. Variety in the data is the fix.
- Speed does not change: same size, same quantization, same tokens per second.
- Commands are handled by rules, not by the model. A better model improves replies, not actions.
- Scripted lines (`script.json`) are pre-written. Training on them teaches the model the same voice; it does not make them model output.
- The abliterated base has its refusals removed. Your data decides what it says. Keep the persona rules.
- Everything marked [not verified] needs a real run before you rely on it.

## Sources

- Unsloth Qwen3.5 fine-tuning guide: https://unsloth.ai/docs/models/qwen3.5/fine-tune
- llama.cpp converter: https://github.com/ggml-org/llama.cpp
- Base model: https://huggingface.co/huihui-ai/Huihui-Qwen3.5-0.8B-abliterated
- GGUF used on the box: https://huggingface.co/mradermacher/Huihui-Qwen3.5-0.8B-abliterated-GGUF

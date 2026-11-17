# Teaching the butler your style (fine-tuning)

You do not need to know machine learning. You write examples of how the butler should talk, run one script, and copy one file to the TV box.

Status of this guide: the dataset script was run and tested. The training script and everything after it (convert, quantize, copy) could **not** be run in the environment where this was written (no GPU). Steps that rely on that are marked **[not verified]**. Time and memory numbers are **estimates**.

## 1. Why fine-tune

The stock 0.8B model is tiny. With only a system prompt and 8 few-shot examples it often writes weak, off-topic or broken lines, and Russian is the worst. In our own test, 8 of 15 test replies were valid (right language, one short line, on topic). Fine-tuning ("LoRA") shows the model a few hundred good lines in your exact format, so it copies the voice instead of guessing it.

What it fixes: tone, coherence, staying short, answering in the requested language.
What it does not fix: see "Honest limits" at the end.

## 2. What you need

- A PC with an NVIDIA GPU with 8+ GB VRAM (for example RTX 3060 12 GB), **or** a free Google Colab with a T4 GPU (see the Colab section below).
- Python 3.10+ and about 10 GB of free disk.
- The TV box (only for step 7). Training does not happen on the box.
- llama.cpp (a recent build) for steps 5 and 6.

## 3. Collect data (the part that matters most)

Target: **300 to 1000 examples**. Quality beats quantity: 300 good lines beat 3000 sloppy ones.

There are three sources, all combined by `training/make_dataset.py`:

1. `butler/persona.json`: the built-in few-shot and bank lines. They are paired with made-up owner phrases ("louder", "включи Дюну"...). This gives roughly 280 examples for the rude persona, enough to try the pipeline, but they are repetitive.
2. Your `butler.log` from the box (`~/tv-butler/butler.log`). Copy it to the PC (`adb pull` or `scp`). Open it, and in the lines whose reply you like, add `"good": true` (or fix the reply by adding `"fixed": "the better line"`). Only those lines are used. `--log-all` additionally takes every reply the model wrote itself (lines with `"via": "model ..."`), which is risky: the model's mistakes get copied back.
3. `my_examples.csv`, written by hand, three columns:

```
said,action,reply
play the matrix,YouTube: The Matrix,Again with the Matrix. Pick the blue pill and finally go to bed.
сделай тише,volume down,Тише так тише. Соседи уже мысленно тебя поблагодарили.
who made you,"none, chat question",Some guy with a soldering iron. Do not ask for a refund.
```

- `said`: what the owner says, in his own words (both English and Russian; spoken-style, typos, short).
- `action`: what the rules already did. Use short words like in `persona.json`: `volume up`, `paused`, `YouTube: Dune`, `sleep timer 30 min`, `TV off`, or `none, chat question` for plain chat. Leave empty = chat.
- `reply`: ONE line, max 14 words, in the language of `said`. No emojis, no quotes.

How to write good ones:

- One idea per line, a concrete detail (the title, the hour, the volume), then a sting. Not "Sure, I did it."
- Vary the openings. If 100 lines start with "Oh great," the model will too.
- Mix: about 60% commands (volume, pause, YouTube, timer), 30% chat questions, 10% weird or hard ones (the owner insults the butler, asks something it cannot do).
- Write as many Russian lines as English if you use both. Russian is where the stock model fails most.
- Keep it inside what the persona allows: no slurs, no hate, nothing sexual (see the system prompt in `persona.json`).
- Read the lines aloud. If you would not say it in a room, delete it.

Build the files:

```
python training/make_dataset.py --persona rude --lang both --csv my_examples.csv --log butler_good.log --out data/train.jsonl
```

It prints the counts, writes `data/train.jsonl` and `data/val.jsonl` (10 percent held back to watch for overfitting). Useful options: `--persona polite`, `--lang en|ru|both`, `--val 0.1`, `--seed 42`, `--expand 3` (how many owner phrasings per bank line), `--no-persona-bank` (use only your own data once you have 300+), `--fewshot 0` (see the note below).

Format note: every example is exactly what `ask_llm` in `butler/butler.py` sends: the system prompt, the persona's few-shot turns, then `"<text>\n[done: <action>] [reply in English|Russian]"`. By default all few-shot turns are included in each example, so the tuned model is trained on the same prompt it will see on the box. This makes each example about 600 tokens and training slower, but it is the safest match. `--fewshot 0` trains on the short form; it also works, but is [not verified] against the box's long prompt.

## 4. Train

Install (once):

```
pip install torch --index-url https://download.pytorch.org/whl/cu124
pip install -r training/requirements.txt
```

Qwen3.5 needs **transformers 5 or newer**. Checked on PyPI on 2026-11-17: transformers 5.23.0, peft 0.21.3, trl 1.18.1 ([Unsloth Qwen3.5 guide](https://unsloth.ai/docs/models/qwen3.5/fine-tune): "Please use transformers v5 for Qwen3.5. Older versions will not work"). Pick the torch build that matches your CUDA from pytorch.org if `cu124` does not fit.

Run:

```
python training/train_lora.py --base huihui-ai/Huihui-Qwen3.5-0.8B-abliterated --data data/train.jsonl --out out/butler-0.8b --epochs 3 --lr 2e-4 --rank 16 --max-len 1024
```

What it does: loads the model in half precision (bf16 on RTX 30xx or newer, fp16 on a T4), adds a LoRA to every linear layer of the language part, trains only on the butler's reply (not on the prompt), saves the adapter in `out/butler-0.8b/adapter` and then the merged fp16 model in `out/butler-0.8b/merged`.

Check the first lines it prints: it shows one training example with `[[COMPLETION]]` where the reply starts. The prompt must end with the assistant turn opened and an empty think block (`<think>` + blank + `</think>`), and the completion must end with `<|im_end|>`. If not, stop and tell the repo owner.

Time and memory (estimates, [not verified], for 0.8B, ~500 examples, 3 epochs, long prompt):

| Hardware | Time | VRAM |
|---|---|---|
| Colab T4 16 GB | ~15 to 40 min (first step is slow while kernels build) | ~6 to 10 GB |
| RTX 3060 12 GB | ~8 to 20 min | ~6 to 10 GB |

Out of memory? Lower `--batch 2` and raise `--grad-accum 8`, or use `--max-len 768`, or `--fewshot 0` when building the dataset. For reference, Unsloth quotes ~3 GB VRAM for bf16 LoRA on 0.8B with its own kernels; plain transformers needs more.

Watch the numbers: `loss` should fall during training and then flatten. If the validation loss starts rising while the train loss still falls, it is overfitting: use fewer epochs (`--epochs 2`) or more data.

Other models: the same command works for other Hugging Face causal LMs (`--base Qwen/Qwen3-1.7B`, a Llama 3.2 3B, and so on). The script picks the LoRA layers automatically. Only the Qwen family was considered in detail here; Gemma and LFM2 are [not verified] (check their chat template and that llama.cpp can convert them).

Optional faster path: Unsloth. Its docs list Qwen3.5 0.8B/2B/4B bf16 LoRA on free Colab with an official notebook (`Qwen3_5_(0_8B)_Vision.ipynb`, a vision notebook; our text-only use needs the text recipe from the same page). It also warns that 4-bit QLoRA is not recommended for Qwen3.5. We did not test Unsloth with our dataset; the default path in this repo is plain transformers + PEFT + TRL.

## 5. Convert to GGUF [not verified end to end]

The box runs GGUF files, not Hugging Face folders. Get llama.cpp (needs Python packages from its `requirements.txt`):

```
git clone --depth 1 https://github.com/ggml-org/llama.cpp
pip install -r llama.cpp/requirements.txt
python llama.cpp/convert_hf_to_gguf.py out/butler-0.8b/merged --outfile out/butler-0.8b-f16.gguf --outtype f16
```

Support check: llama.cpp's current `convert_hf_to_gguf.py` has a `Qwen3_5TextModel` class (architecture `qwen35`) registered for `Qwen3_5ForConditionalGeneration`, `Qwen3_5ForCausalLM` and `Qwen3_5TextModel` (looked at in `conversion/qwen.py` on 2026-11-17). The base model's `config.json` says `Qwen3_5ForConditionalGeneration` (with a vision tower). The converter on the merged folder was not run, so two things may need attention:

- If it complains about tensor names or the vision part: the merged folder may have been saved as text-only (fine, the converter handles `Qwen3_5ForCausalLM`) or with a different key layout. Try a newer llama.cpp (`git pull`).
- If it says `BPE pre-tokenizer was not recognized`: update llama.cpp to the latest, then run `convert_hf_to_gguf_update.py` as suggested on the [Hugging Face forum thread](https://discuss.huggingface.co/t/the-bpe-pre-tokenizer-was-not-recognized/175714) (it needs a Hugging Face token). Qwen3.5 converter support has changed between llama.cpp commits, so the build on the PC and the build on the box should be recent.

## 6. Quantize to Q4_K_M

Prebuilt llama.cpp binaries for Windows/Linux/macOS are on its [releases page](https://github.com/ggml-org/llama.cpp/releases) (take one that includes `llama-quantize`), or build with cmake.

```
llama-quantize out/butler-0.8b-f16.gguf out/butler-0.8b-Q4_K_M.gguf Q4_K_M
```

The result should be about 0.5 GB for 0.8B (the stock `mradermacher/...-GGUF` Q4_K_M file is 0.53 GB). Quick test on the PC before touching the box: `llama-cli -m out/butler-0.8b-Q4_K_M.gguf -p "hi"`.

## 7. Copy to the TV box and switch

From the PC, over ADB (box IP in place of `BOX_IP`; Termux needs storage access, or push to a shared folder and `cp` inside Termux):

```
adb connect BOX_IP:5555
adb push out/butler-0.8b-Q4_K_M.gguf /sdcard/Download/
```

Then in Termux on the box:

```
cp /sdcard/Download/butler-0.8b-Q4_K_M.gguf ~/tv-butler/models/
```

Or over SSH/scp if Termux runs `sshd` (default Termux port is 8022):

```
scp -P 8022 out/butler-0.8b-Q4_K_M.gguf USER@BOX_IP:~/tv-butler/models/
```

Edit `~/tv-butler/config.json` and set the key `"model_path"` to the new file, for example:

```
"model_path": "~/tv-butler/models/butler-0.8b-Q4_K_M.gguf"
```

(use the same path form as the existing value in that file), then restart:

```
sh ~/tv-butler/start.sh restart
```

To go back, put the old file name in `model_path` and restart. Keep the old file.

## 8. Evaluate (before and after)

Always compare with the same phrases, otherwise you cannot tell if it got better.

1. Before switching the model, run the phrases: the repo has `tests/phrases_basic.txt` and the bench tool `python tools/bench.py` (see its `--help`). Save the output.
2. Switch the model (step 7), run the same again, and compare.
3. Count how many replies are valid: right language, one line, up to 14 to 18 words, makes sense, fits the persona. Stock model: 8 of 15 in our test. Aim for 13+ of 15.
4. Add 10 new phrases you did not write examples for. If those are good, the model learned the style; if only the old phrases are good, it memorized (too many epochs or too little data).
5. In daily use, copy `butler.log` again after a week, mark the good lines, rebuild the dataset and retrain. This is the loop that keeps improving it.

## Colab quick path

No GPU at home? Open [colab.research.google.com](https://colab.research.google.com), New notebook, Runtime, Change runtime type, **T4 GPU**. Put your `data/train.jsonl` and `data/val.jsonl` aside (made on your PC with `make_dataset.py`, which needs no GPU). Then run these cells in order. [not verified: written without running Colab]

Cell 1, get the repo and packages:
```
!git clone https://github.com/Bodila51/uncensored-AImodel-for-TV.git tv-butler
%cd tv-butler
!pip install -q -U "transformers>=5" peft trl datasets accelerate sentencepiece
```
(Colab may need a runtime restart after the install.)

Cell 2, upload your data (pick `train.jsonl` and `val.jsonl`):
```
from google.colab import files
import os
os.makedirs("data", exist_ok=True)
for name, content in files.upload().items():
    open("data/" + name, "wb").write(content)
```

Cell 3, train and merge (T4 uses fp16 automatically):
```
!python training/train_lora.py --base huihui-ai/Huihui-Qwen3.5-0.8B-abliterated --data data/train.jsonl --out out/butler-0.8b --epochs 3
```

Cell 4, convert and quantize in Colab too (so you only download 0.5 GB):
```
!git clone --depth 1 https://github.com/ggml-org/llama.cpp
!pip install -q -r llama.cpp/requirements.txt
!python llama.cpp/convert_hf_to_gguf.py out/butler-0.8b/merged --outfile out/butler-f16.gguf --outtype f16
!cmake -S llama.cpp -B llama.cpp/build -DGGML_CUDA=OFF -DLLAMA_CURL=OFF > /dev/null && cmake --build llama.cpp/build --target llama-quantize -j 4
!llama.cpp/build/bin/llama-quantize out/butler-f16.gguf out/butler-Q4_K_M.gguf Q4_K_M
```

Cell 5, download:
```
from google.colab import files
files.download("out/butler-Q4_K_M.gguf")
```

Then continue at step 7. The free Colab session is limited in time and may be reset; download the file as soon as it exists.

## Honest limits

- 0.8B stays small. Fine-tuning improves style and coherence. It does **not** add knowledge: it will still get facts wrong, and it cannot do math or remember a conversation (chat memory is off on the box).
- It learns what your examples show. Few or repetitive examples give repetitive, overfitted lines (the same joke every time). More variety in the data is the fix.
- Speed on the box does not change. Same architecture, same size, same quantization, so the same tokens per second.
- The commands are still handled by rules, not the model. A better model makes the replies better, not the actions.
- Do not train on the model's own bad output, and keep private details (names, addresses, Wi-Fi passwords) out of the data. The tuned model can repeat anything in it.
- The abliterated base has its safety refusals removed. Your data decides what it says; keep the persona rules (no slurs, no hate, nothing sexual).
- Everything marked [not verified] needs a real run on a GPU before you rely on it.

## Sources

- Unsloth Qwen3.5 fine-tuning guide: https://unsloth.ai/docs/models/qwen3.5/fine-tune
- llama.cpp converter (`conversion/qwen.py`, class `Qwen3_5TextModel`): https://github.com/ggml-org/llama.cpp
- Base model: https://huggingface.co/huihui-ai/Huihui-Qwen3.5-0.8B-abliterated
- GGUF used on the box: https://huggingface.co/mradermacher/Huihui-Qwen3.5-0.8B-abliterated-GGUF

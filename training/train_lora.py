#!/usr/bin/env python3
"""LoRA fine-tune a small causal LM for TV Butler (plain transformers + PEFT + TRL).

Worked example (Qwen3.5 0.8B, needs transformers >= 5):
  python training/train_lora.py --base huihui-ai/Huihui-Qwen3.5-0.8B-abliterated \
         --data data/train.jsonl --out out/butler-0.8b

Writes:
  <out>/adapter   the LoRA adapter (small, ~10-60 MB)
  <out>/merged    full fp16 model with the adapter merged in (this is what you convert to GGUF)

Only the last (assistant) message of each example is trained on; the prompt is rendered with the
model's own chat template and enable_thinking=False, exactly like the box sends it.
Run `python training/train_lora.py --help` for options. Not tested on a GPU in this repo: see docs/TRAINING.md.
"""
import argparse
import dataclasses
import json
import os
import sys


def parse():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="huihui-ai/Huihui-Qwen3.5-0.8B-abliterated", help="Hugging Face model id or local folder")
    ap.add_argument("--data", default="data/train.jsonl", help="train JSONL made by make_dataset.py")
    ap.add_argument("--val", default=None, help="validation JSONL (default: data/val.jsonl next to --data, if it exists)")
    ap.add_argument("--out", default="out/butler", help="output folder")
    ap.add_argument("--epochs", type=float, default=3)
    ap.add_argument("--lr", type=float, default=2e-4, help="learning rate (LoRA: 1e-4..3e-4 is normal)")
    ap.add_argument("--rank", type=int, default=16, help="LoRA rank (alpha = 2 * rank)")
    ap.add_argument("--max-len", type=int, default=1024, help="max tokens per example (prompt + reply)")
    ap.add_argument("--batch", type=int, default=4, help="per-device batch size; lower it if you run out of VRAM")
    ap.add_argument("--grad-accum", type=int, default=4, help="gradient accumulation steps (effective batch = batch * this)")
    ap.add_argument("--dtype", choices=["auto", "bf16", "fp16"], default="auto",
                    help="auto = bf16 if the GPU supports it (RTX 30xx+), else fp16 (Colab T4)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--merge-only", action="store_true", help="skip training, just merge <out>/adapter into the base")
    ap.add_argument("--no-merge", action="store_true", help="train only, do not write the merged model")
    return ap.parse_args()


def need(mod):
    try:
        return __import__(mod)
    except ImportError:
        sys.exit(f"Missing package '{mod}'. Run: pip install -r training/requirements.txt")


def pick_dtype(torch, choice):
    if choice == "bf16":
        return torch.bfloat16
    if choice == "fp16":
        return torch.float16
    if torch.cuda.is_available() and torch.cuda.is_bf16_supported():
        return torch.bfloat16
    return torch.float16


def load_model(base, dtype):
    import transformers
    from transformers import AutoModelForCausalLM
    kw = {"trust_remote_code": False}
    last = None
    for key in ("dtype", "torch_dtype"):  # transformers 5 renamed torch_dtype -> dtype
        try:
            return AutoModelForCausalLM.from_pretrained(base, **{key: dtype}, **kw)
        except TypeError as e:
            last = e
        except ValueError as e:  # architecture not mapped to AutoModelForCausalLM: try the image-text class
            last = e
            try:
                from transformers import AutoModelForImageTextToText
                return AutoModelForImageTextToText.from_pretrained(base, **{key: dtype}, **kw)
            except Exception as e2:
                last = e2
    sys.exit(f"Could not load {base} with transformers {transformers.__version__}: {last}\n"
             "Qwen3.5 needs transformers >= 5 (pip install -U 'transformers>=5').")


def lora_targets(model):
    """Names of all Linear layers in the language part (skips vision tower, lm_head, embeddings)."""
    import torch.nn as nn
    names = set()
    for n, m in model.named_modules():
        if isinstance(m, nn.Linear) and not any(s in n for s in ("visual", "vision", "lm_head", "embed", "mtp")):
            names.add(n.split(".")[-1])
    return sorted(names)


def to_prompt_completion(path, tok):
    """messages -> {"prompt": str, "completion": str}. Prompt = chat template + generation prompt
    with thinking off (what llama.cpp renders for the box); completion = the reply + end-of-turn token."""
    from datasets import Dataset
    rows, shown = [], False
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            msgs = json.loads(line)["messages"]
            prompt = tok.apply_chat_template(msgs[:-1], tokenize=False, add_generation_prompt=True, enable_thinking=False)
            full = tok.apply_chat_template(msgs, tokenize=False, enable_thinking=False)
            if full.startswith(prompt):
                completion = full[len(prompt):].rstrip("\n")
            else:  # template renders the last turn differently: build it by hand
                completion = msgs[-1]["content"] + (tok.eos_token or "")
            rows.append({"prompt": prompt, "completion": completion})
            if not shown:
                shown = True
                print("---- first training example (check that it looks right) ----")
                print(prompt[-400:] + "[[COMPLETION]]" + completion)
                print("------------------------------------------------------------")
    if not rows:
        sys.exit(f"{path} is empty")
    return Dataset.from_list(rows)


def merge(base, out, dtype, tok):
    import torch
    from peft import PeftModel
    print("Merging adapter into the base model (fp16, on CPU) ...")
    model = load_model(base, torch.float16)
    model = PeftModel.from_pretrained(model, os.path.join(out, "adapter"))
    model = model.merge_and_unload()
    path = os.path.join(out, "merged")
    model.save_pretrained(path, safe_serialization=True)
    tok.save_pretrained(path)
    print(f"Merged fp16 model saved to {path}")


def main():
    a = parse()
    torch = need("torch")
    need("transformers"); need("peft"); need("trl"); need("datasets")
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(a.base)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    os.makedirs(a.out, exist_ok=True)
    dtype = pick_dtype(torch, a.dtype)

    if a.merge_only:
        merge(a.base, a.out, dtype, tok)
        return

    if not torch.cuda.is_available():
        sys.exit("No CUDA GPU found. Use a PC with an NVIDIA GPU (8+ GB) or free Google Colab (Runtime -> T4 GPU).")

    from peft import LoraConfig
    from trl import SFTConfig, SFTTrainer

    val_path = a.val
    if val_path is None:
        cand = os.path.join(os.path.dirname(os.path.abspath(a.data)), "val.jsonl")
        val_path = cand if os.path.exists(cand) else None
    train_ds = to_prompt_completion(a.data, tok)
    eval_ds = to_prompt_completion(val_path, tok) if val_path else None
    print(f"train examples: {len(train_ds)}; val examples: {len(eval_ds) if eval_ds else 0}; dtype: {dtype}")

    model = load_model(a.base, dtype)
    targets = lora_targets(model)
    print("LoRA target layers:", targets)
    peft_cfg = LoraConfig(r=a.rank, lora_alpha=2 * a.rank, lora_dropout=0.05, bias="none",
                          target_modules=targets, task_type="CAUSAL_LM")

    cfg = dict(
        output_dir=os.path.join(a.out, "checkpoints"),
        num_train_epochs=a.epochs, learning_rate=a.lr, lr_scheduler_type="cosine", warmup_ratio=0.05,
        per_device_train_batch_size=a.batch, per_device_eval_batch_size=a.batch,
        gradient_accumulation_steps=a.grad_accum,
        max_length=a.max_len, completion_only_loss=True,
        bf16=(dtype == torch.bfloat16), fp16=(dtype == torch.float16),
        gradient_checkpointing=True, gradient_checkpointing_kwargs={"use_reentrant": False},
        logging_steps=5, save_strategy="no", report_to="none", seed=a.seed,
    )
    if eval_ds is not None:
        cfg["eval_strategy"] = "epoch"
    # TRL / transformers rename arguments between releases: drop the ones this version does not know.
    valid = {f.name for f in dataclasses.fields(SFTConfig)}
    for k in [k for k in cfg if k not in valid]:
        print(f"[note] SFTConfig has no '{k}' in this TRL version, skipping it")
        cfg.pop(k)

    trainer = SFTTrainer(model=model, args=SFTConfig(**cfg), train_dataset=train_ds, eval_dataset=eval_ds,
                         processing_class=tok, peft_config=peft_cfg)
    trainer.train()

    adapter = os.path.join(a.out, "adapter")
    trainer.model.save_pretrained(adapter)
    tok.save_pretrained(adapter)
    print(f"LoRA adapter saved to {adapter}")

    if not a.no_merge:
        del trainer, model
        torch.cuda.empty_cache()
        merge(a.base, a.out, dtype, tok)
    print("Done. Next: convert out/.../merged to GGUF (docs/TRAINING.md, step 5).")


if __name__ == "__main__":
    main()

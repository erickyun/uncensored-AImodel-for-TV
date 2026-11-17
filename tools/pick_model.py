#!/usr/bin/env python
"""Pick the right local model for this TV box from the 0xCodila catalog.

Catalog: https://0xcodila.com/uncensored-ai/  (189 free uncensored models; the JSON behind the page).
A TV box is weak (2-4 GB RAM, slow ARM cores), so only the small "phone" models are candidates.

    python tools/pick_model.py                      # detect the box, show fitting models, ask
    python tools/pick_model.py --auto               # take the recommended one
    python tools/pick_model.py --device dev.json    # use a saved detect.py --json report
    python tools/pick_model.py --write-config       # store the choice in config.json
Prints the choice as JSON on the last line (install.sh reads it).
"""
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CATALOG_URL = "https://0xcodila.com/uncensored-ai/models.json"
SNAPSHOT = os.path.join(HERE, "models.snapshot.json")
QUANT_ORDER = ["Q4_K_M", "Q4_K_S", "IQ4_XS", "Q3_K_M", "IQ3_M", "Q3_K_S", "Q2_K"]
# Measured on a 4x Cortex-A55 @2.0 GHz box, 32-bit, TV home screen live: 2.6 tok/s on a 0.53 GB model.
# tok/s ~ BASE_GBPS * speed / model_GB. Rough estimate, good enough to rule out models that would crawl.
BASE_GBPS = 1.38
MIN_TOK_S = 2.2
TESTED = {"Huihui-Qwen3.5-0.8B-abliterated": "tested end to end on an EON SDSTB02 box"}


def http_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "tv-butler-installer"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def load_catalog():
    try:
        data = http_json(CATALOG_URL)
        src = "live"
    except Exception as e:
        print(f"Catalog offline ({e.__class__.__name__}), using the snapshot in the repo.", file=sys.stderr)
        data = json.load(open(SNAPSHOT, encoding="utf-8"))
        src = "snapshot"
    return data["models"], src


def quant_size(v):
    return v[0] if isinstance(v, (list, tuple)) else v


def speed(device):
    c = device["cpu"]
    s = c.get("speed_factor", 1.0) * (c.get("cores", 4) / 4) * ((c.get("max_ghz") or 2.0) / 2.0)
    if device.get("bits", 32) == 64:
        s *= 1.4  # 64-bit gets the fast repacked kernels (estimate, not measured here)
    return s


def budget_gb(device):
    """Model size the box can carry next to the TV apps: ~35% of total RAM.
    Total, not "free right now": free memory jumps around (live TV, a model already loaded)."""
    ram = device["mem"]["total_gb"] * 0.35
    disk = device.get("storage_free_gb", 99) - 1.2               # llama.cpp build + logs
    return max(0.0, min(ram, disk))


def candidates(models, device):
    budget, spd = budget_gb(device), speed(device)
    out = []
    for m in models:
        if m.get("platform") != "phone" or not m.get("gguf"):
            continue
        for q in QUANT_ORDER:
            if q in (m.get("qs") or {}):
                size = quant_size(m["qs"][q])
                if size <= budget:
                    tok = BASE_GBPS * spd / max(size, 0.1)
                    out.append({"id": m["id"], "name": m["name"], "params": m["params"], "gguf": m["gguf"],
                                "quant": q, "size_gb": size, "est_tok_s": round(tok, 1),
                                "score": m.get("score"), "thinking": bool(m.get("thinking")),
                                "note": TESTED.get(m["name"], ""), "hf": m.get("hf", "")})
                    break  # best quant that fits for this model
    fast = [c for c in out if c["est_tok_s"] >= MIN_TOK_S] or sorted(out, key=lambda c: -c["est_tok_s"])[:3]
    # tested first, then real benchmark score, then non-thinking (thinking models burn tokens), then bigger
    fast.sort(key=lambda c: (bool(c["note"]), c["score"] or 0, not c["thinking"], c["size_gb"]), reverse=True)
    return fast, budget, spd


def resolve_file(gguf, quant):
    """Exact .gguf file name and size from the Hugging Face repo."""
    files = http_json(f"https://huggingface.co/api/models/{gguf}/tree/main")
    best = None
    for f in files:
        p = f.get("path", "")
        if p.lower().endswith(".gguf") and "mmproj" not in p.lower() and quant.lower() in p.lower():
            if best is None or len(p) < len(best["path"]):
                best = f
    if not best:
        raise SystemExit(f"No {quant} .gguf file found in {gguf}")
    return best["path"], f"https://huggingface.co/{gguf}/resolve/main/{best['path']}", best.get("size", 0)


def main():
    args = sys.argv[1:]
    if "--device" in args:
        device = json.load(open(args[args.index("--device") + 1], encoding="utf-8"))
    else:
        sys.path.insert(0, HERE)
        import detect
        device = detect.detect()
    models, src = load_catalog()
    cands, budget, spd = candidates(models, device)
    if not cands:
        raise SystemExit(f"No catalog model fits this box (memory budget {budget:.2f} GB). "
                         "Free some memory or storage and run again.")
    print(f"Catalog: {len(models)} models ({src}). Memory budget for the model: {budget:.2f} GB, "
          f"CPU speed factor {spd:.2f}.", file=sys.stderr)
    for i, c in enumerate(cands[:6], 1):
        tag = "  <- recommended" if i == 1 else ""
        extra = f" | score {c['score']}" if c["score"] else ""
        print(f" {i}. {c['name']} ({c['params']}, {c['quant']}, {c['size_gb']} GB) ~{c['est_tok_s']} tok/s"
              f"{extra}{' | ' + c['note'] if c['note'] else ''}{tag}", file=sys.stderr)
    pick = cands[0]
    if "--auto" not in args and sys.stdin.isatty():
        print("Pick a number (Enter = 1): ", end="", file=sys.stderr, flush=True)  # stdout is for the JSON
        ans = sys.stdin.readline().strip()
        if ans.isdigit() and 1 <= int(ans) <= min(6, len(cands)):
            pick = cands[int(ans) - 1]
    if "--no-resolve" not in args:
        pick["file"], pick["url"], pick["bytes"] = resolve_file(pick["gguf"], pick["quant"])
    if "--write-config" in args:
        sys.path.insert(0, os.path.join(ROOT, "butler"))
        import config
        cfg = config.load()
        cfg["model_id"] = pick["id"]
        cfg["model_path"] = os.path.join(ROOT, "models", pick.get("file", "model.gguf"))
        config.save(cfg)
    print(json.dumps(pick))


if __name__ == "__main__":
    main()

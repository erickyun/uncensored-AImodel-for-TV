#!/usr/bin/env python3
"""Speed test against the running llama-server. Stdlib only.

  python tools/bench.py [--n 5] [--json]
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "butler"))
from config import CFG  # noqa: E402

URL = f"http://127.0.0.1:{CFG['llm_port']}/v1/chat/completions"
PROMPTS = [
    "Say hi in one short sentence.",
    "What is the capital of France?",
    "Привет, как дела?",
    "Назови три цвета радуги.",
    "Tell me a very short joke.",
]


def run_one(prompt):
    body = json.dumps({
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 32,
        "temperature": 0.7,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode()
    req = urllib.request.Request(URL, body, {"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=300) as r:
        data = json.load(r)
    secs = time.time() - t0
    t = data.get("timings") or {}
    return {
        "prompt": prompt,
        "seconds": round(secs, 2),
        "prompt_n": t.get("prompt_n"),
        "prompt_per_second": t.get("prompt_per_second"),
        "predicted_n": t.get("predicted_n"),
        "tok_s": t.get("predicted_per_second"),
        "reply": (data.get("choices") or [{}])[0].get("message", {}).get("content", "").strip(),
    }


def avg(rows, key):
    v = [r[key] for r in rows if isinstance(r.get(key), (int, float))]
    return sum(v) / len(v) if v else 0.0


def verdict(tps):
    if tps >= 4:
        return "good"
    if tps >= 2:
        return "usable"
    return "slow: see docs/TROUBLESHOOTING.md"


def main():
    ap = argparse.ArgumentParser(description="Benchmark the local llama-server")
    ap.add_argument("--n", type=int, default=len(PROMPTS), help="number of prompts (default 5)")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    a = ap.parse_args()
    prompts = [PROMPTS[i % len(PROMPTS)] for i in range(max(1, a.n))]
    rows = []
    for p in prompts:
        try:
            rows.append(run_one(p))
        except (urllib.error.URLError, ConnectionError, OSError) as e:
            print(f"llama-server is not answering at {URL} ({e}).\nStart it with: sh ~/tv-butler/start.sh")
            return 1
        if not a.json:
            r = rows[-1]
            print(f"{r['seconds']:6.1f} s | prompt {r['prompt_n']} tok | gen {r['tok_s'] or 0:.1f} tok/s | {p[:30]}")
    summary = {"avg_seconds": round(avg(rows, "seconds"), 2),
               "avg_prompt_tokens": round(avg(rows, "prompt_n"), 1),
               "avg_tok_s": round(avg(rows, "tok_s"), 2)}
    summary["verdict"] = verdict(summary["avg_tok_s"])
    if a.json:
        print(json.dumps({"runs": rows, "summary": summary}, ensure_ascii=False, indent=2))
    else:
        print(f"avg: {summary['avg_seconds']} s, {summary['avg_prompt_tokens']} prompt tok, {summary['avg_tok_s']} tok/s")
        print(f"Verdict: {summary['verdict']} ({summary['avg_tok_s']} tok/s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

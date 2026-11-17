# Benchmarks

All numbers come from one device. They are real measurements, not estimates.

## Test device

- EON Smart Box SDSTB02
- Amlogic SoC, 4x Cortex-A55 at 2.0 GHz
- Android 11 with a 32-bit userland
- 2 GB RAM
- Model: Huihui-Qwen3.5-0.8B-abliterated, GGUF

Run the same test on your box:

```bash
python ~/tv-butler/tools/bench.py
```

## Generation speed

llama.cpp out of the box gave 1.0 tokens per second. The cause: the ggml "repack" ARM kernels are fast only on aarch64. On 32-bit ARM they fall back to scalar code. Starting with `--no-repack` fixes it.

| Setup | Generation, tok/s |
| --- | --- |
| Default (repack on) | 1.0 |
| `--no-repack`, 2 threads | 2.40 |
| `--no-repack`, 3 threads | 3.31 |
| `--no-repack`, 4 threads | 4.12 |

Prompt processing with `--no-repack`: 10.45 tok/s, with the screen idle.

The TV home screen matters. With live TV preview on the home screen, generation dropped to 2.6 tok/s. The launcher used about 20% CPU, the compositor 28%, and the SoC reached 69 C. Start the butler from a quiet screen when you can.

The installer sets `no_repack` automatically on 32-bit devices. On 64-bit devices it leaves repack on.

## Q8_0 vs Q4_K_M

Both quantizations were tested on the same set of prompts.

| | Q8_0 | Q4_K_M |
| --- | --- | --- |
| Valid replies | 8 of 15 | 8 of 15 |
| Generation, tok/s | 4.6 | 4.0 |
| Median reply time | 7.4 s | 6.8 s |
| RAM | baseline | 280 MB less |

Quality was the same on this test. Q4_K_M was picked because it uses 280 MB less RAM, which matters on a 2 GB box. The test set is small, so treat the quality result as "no visible difference", not as proof.

## Whole system

| Action | Time |
| --- | --- |
| Rule commands (pause, volume, and so on) | 0.0 to 0.1 s |
| YouTube: search to playing | 18 to 24 s |
| Model chat answer, live screen | 11 to 18 s |
| First answer after start | 50 to 70 s (less after `/warm`) |
| Speech start, TTS channel open | about 1 s |

Command understanding: 80 of 80 phrasings recognized in tests, Russian and English.

## Memory

With 2 parallel slots and 8 context checkpoints, Android's low-memory killer killed Termux. The current settings are `-np 1 -ctxcp 4 -cram 0`. They are the defaults. See [TROUBLESHOOTING.md](TROUBLESHOOTING.md) if Termux still gets killed.

## What these numbers do not tell you

- One box only. A 64-bit box with more RAM will be faster. A slower SoC will be slower.
- The quality test was 15 prompts. It does not compare models beyond that.
- YouTube timings depend on your internet and on the YouTube app version.

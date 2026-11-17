#!/usr/bin/env python
"""Two small fixes llama.cpp needs to build inside Termux on a TV box. Safe to run twice.

1. 32-bit ARM (armv7l / armv8l): ggml defines its own vcvtnq_s32_f32 fallback for 32-bit,
   but with -march=armv8 the compiler already has it, so the build fails. Hide the fallback on ARMv8.
2. The release tarball ships the web UI without the workbox*.js file the server's asset check expects.
   Drop that one check (the web UI is not used by TV Butler).
Usage: python patch_llama.py <llama.cpp dir> <uname -m>
"""
import os
import re
import sys

src, machine = sys.argv[1], sys.argv[2]

impl = os.path.join(src, "ggml", "src", "ggml-cpu", "ggml-cpu-impl.h")
if machine.startswith("armv") and os.path.exists(impl):
    s = open(impl).read()
    head = "inline static int32x4_t vcvtnq_s32_f32(float32x4_t v) {"
    if "TVB_A32_V8_PATCH" not in s and head in s:
        i = s.index(head)
        j = s.index("return res;\n}", i) + len("return res;\n}")
        s = s[:i] + "#if !(defined(__ARM_ARCH) && __ARM_ARCH >= 8) // TVB_A32_V8_PATCH\n" + s[i:j] + "\n#endif\n" + s[j:]
        open(impl, "w").write(s)
        print("patched: 32-bit vcvtnq_s32_f32 fallback")
    else:
        print("skip: vcvtnq patch not needed or already applied")

ui = os.path.join(src, "scripts", "ui-assets.cmake")
if os.path.exists(ui):
    s = open(ui).read()
    new = re.sub(r'\n[ \t]*if\(NOT found_workbox_js\)\n[ \t]*list\(APPEND missing "workbox\[hash\]\.js"\)\n[ \t]*endif\(\)', "", s)
    if new != s:
        open(ui, "w").write(new)
        print("patched: ui-assets workbox check")
    else:
        print("skip: ui-assets check not present")

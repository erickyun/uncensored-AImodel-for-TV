#!/data/data/com.termux/files/usr/bin/bash
# Build llama.cpp (llama-server + llama-bench) inside Termux, tuned for this TV box's CPU.
# Takes 30-60 minutes on a 4-core TV box. Re-running skips the build if it is already there
# (FORCE=1 rebuilds). Log: ~/tv-butler/logs/llama-build.log
set -euo pipefail
ROOT="${TV_BUTLER_HOME:-$HOME/tv-butler}"
TAG="${LLAMA_TAG:-v1.0.0}"            # version tested with TV Butler
DIR="$ROOT/llama.cpp"
LOG="$ROOT/logs/llama-build.log"
mkdir -p "$ROOT/logs"

if [ -x "$DIR/build/bin/llama-server" ] && [ "${FORCE:-0}" != "1" ]; then
  echo "llama.cpp is already built ($DIR/build/bin). FORCE=1 to rebuild."
  exit 0
fi

MACHINE="$(uname -m)"
DOTPROD="$(python "$ROOT/tools/detect.py" --json 2>/dev/null | python -c 'import json,sys; print(int(json.load(sys.stdin)["cpu"]["dotprod"]))' 2>/dev/null || echo 0)"
case "$MACHINE" in
  aarch64|arm64)
    ARCH_FLAGS=(-DGGML_NATIVE=ON) ;;                       # 64-bit: let the compiler see the real CPU
  armv8l)                                                  # ARMv8 CPU running 32-bit Android
    if [ "$DOTPROD" = "1" ]; then F="-march=armv8.2-a+dotprod+fp16 -mfpu=neon-fp-armv8 -mfloat-abi=softfp"
    else F="-march=armv8-a -mfpu=neon-fp-armv8 -mfloat-abi=softfp"; fi
    ARCH_FLAGS=(-DGGML_NATIVE=OFF "-DCMAKE_C_FLAGS=$F" "-DCMAKE_CXX_FLAGS=$F") ;;
  armv7l|armv7*)
    F="-march=armv7-a -mfpu=neon-vfpv4 -mfloat-abi=softfp"
    ARCH_FLAGS=(-DGGML_NATIVE=OFF "-DCMAKE_C_FLAGS=$F" "-DCMAKE_CXX_FLAGS=$F") ;;
  *)
    ARCH_FLAGS=(-DGGML_NATIVE=ON) ;;
esac
JOBS=$(( $(nproc) > 1 ? $(nproc) - 1 : 1 ))   # keep one core for the TV

{
  echo "=== build $TAG on $MACHINE (dotprod=$DOTPROD) $(date)"
  rm -rf "$DIR"; mkdir -p "$DIR"
  curl -fsSL "https://github.com/ggml-org/llama.cpp/archive/refs/tags/$TAG.tar.gz" | tar xz --strip-components=1 -C "$DIR"
  python "$ROOT/tools/patch_llama.py" "$DIR" "$MACHINE"
  cmake -S "$DIR" -B "$DIR/build" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DLLAMA_CURL=OFF \
    -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_TOOLS=ON -DLLAMA_BUILD_HTML=OFF "${ARCH_FLAGS[@]}"
  cmake --build "$DIR/build" -j"$JOBS" --target llama-server llama-bench
  ls -la "$DIR/build/bin"
  echo "BUILD_DONE $(date)"
} >> "$LOG" 2>&1 || { echo "llama.cpp build failed. Last lines of $LOG:"; tail -n 30 "$LOG"; exit 1; }
echo "llama.cpp built: $DIR/build/bin/llama-server"

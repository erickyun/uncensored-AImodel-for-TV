#!/data/data/com.termux/files/usr/bin/bash
# Build llama.cpp (llama-server + llama-bench) inside Termux, tuned for this TV box's CPU.
# Takes 30-60 minutes on a 4-core TV box. Re-running skips the build if it is already there
# (FORCE=1 rebuilds). Log: ~/tv-butler/logs/llama-build.log
# On ARMv8 boxes (armv8l or aarch64) a prebuilt llama-server is downloaded first (seconds instead of an hour)
# when its sha256 is pinned below; any failure falls back to building from source.
# --build-from-source (or BUILD_FROM_SOURCE=1) skips the download.
set -euo pipefail
ROOT="${TV_BUTLER_HOME:-$HOME/tv-butler}"
TAG="${LLAMA_TAG:-v1.0.0}"            # version tested with TV Butler (label only)
# The source is downloaded by commit, not by tag: a tag can be moved, a commit cannot.
# v1.0.0 = b1b770d90d94cad9e9ea5b993bdbc383a522fb28 in ggml-org/llama.cpp. LLAMA_REF overrides it.
REF="${LLAMA_REF:-b1b770d90d94cad9e9ea5b993bdbc383a522fb28}"
DIR="$ROOT/llama.cpp"
LOG="$ROOT/logs/llama-build.log"
mkdir -p "$ROOT/logs"

if [ -x "$DIR/build/bin/llama-server" ] && [ "${FORCE:-0}" != "1" ]; then
  echo "llama.cpp is already built ($DIR/build/bin). FORCE=1 to rebuild."
  exit 0
fi

for a in "$@"; do [ "$a" = "--build-from-source" ] && BUILD_FROM_SOURCE=1; done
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
# ---- prebuilt binary: verify sha256, smoke test, else fall through to the source build ----
# Built by .github/workflows/build-llama.yml (same commit, patches and CPU flags, Android NDK) and checked
# against the sha256 written HERE in the repo: a checksum downloaded next to the file would prove nothing.
# Empty = never download that one, build from source. Provenance:
#   gh attestation verify <file>.tar.gz -R erickyun/uncensored-AImodel-for-TV
PREBUILT_BASE="${PREBUILT_BASE:-https://github.com/erickyun/uncensored-AImodel-for-TV/releases/download/llama-v1.0.0-b1b770d}"
PREBUILT_SHA256_ARMV8L="e43459ffb2f39add115d6e6a305f39195ed94621cc56b2aaae4a3b91f5221357"            # llama-termux-armv8l.tar.gz
PREBUILT_SHA256_ARMV8L_DOTPROD="474cbd041251479c3af38cbf0693878dd0c2d4e68dee3b6e2331067ad7d77846"    # llama-termux-armv8l-dotprod.tar.gz
PREBUILT_SHA256_AARCH64="63966df59bf8e315888ea6ae6e10f33d705d08118c48620fba05d30e285a6599"           # llama-termux-aarch64.tar.gz
PREBUILT_SHA256_AARCH64_DOTPROD="6c9c69ff6b3237e2272f253108af9d651e25fa360e2c38f2c60f511cda4c493a"   # llama-termux-aarch64-dotprod.tar.gz
try_prebuilt() { # try_prebuilt <asset name> <sha256 pinned in this file>
  local asset="$1" want; want="$(printf '%s' "${2:-}" | tr 'A-F' 'a-f')"
  if ! printf '%s' "$want" | grep -qE '^[0-9a-f]{64}$'; then
    echo "No pinned sha256 for $asset in build_llama.sh: not downloading it."; return 1
  fi
  local tmp; tmp="$(mktemp -d "${TMPDIR:-$PREFIX/tmp}/llama-pre.XXXXXX")" || return 1
  echo "Trying prebuilt llama.cpp: $asset"
  if curl -fsSL --retry 2 -o "$tmp/$asset" "$PREBUILT_BASE/$asset"; then
    local got; got="$(sha256sum "$tmp/$asset" | awk '{print $1}')"
    echo "  sha256 $got"
    if [ -n "$want" ] && [ "$want" = "$got" ]; then
      mkdir -p "$tmp/x" && tar xzf "$tmp/$asset" -C "$tmp/x" 2>/dev/null
      local srv; srv="$(find "$tmp/x" -name llama-server -type f | head -n 1)"
      if [ -n "$srv" ]; then
        rm -rf "$DIR/build/bin"; mkdir -p "$DIR/build/bin"
        cp -a "$(dirname "$srv")"/. "$DIR/build/bin/"; chmod +x "$DIR/build/bin/"* 2>/dev/null
        if timeout 30 "$DIR/build/bin/llama-server" --version >/dev/null 2>&1; then
          rm -rf "$tmp"; echo "Prebuilt llama.cpp works: $DIR/build/bin/llama-server"; return 0
        fi
        echo "  smoke test failed (illegal instruction or missing library)"
      else echo "  archive has no llama-server"; fi
    else echo "  sha256 does not match the one pinned in build_llama.sh: discarded"; fi
  else echo "  not available (offline or release missing)"; fi
  rm -rf "$tmp" "$DIR/build/bin"; return 1
}
if [ "${BUILD_FROM_SOURCE:-0}" != "1" ]; then
  case "$MACHINE" in
    armv8l)        P=llama-termux-armv8l;  SUM="$PREBUILT_SHA256_ARMV8L";  SUM_DP="$PREBUILT_SHA256_ARMV8L_DOTPROD" ;;
    aarch64|arm64) P=llama-termux-aarch64; SUM="$PREBUILT_SHA256_AARCH64"; SUM_DP="$PREBUILT_SHA256_AARCH64_DOTPROD" ;;
    *)             P="" ;;
  esac
  if [ -n "$P" ]; then
    if [ "$DOTPROD" = "1" ] && try_prebuilt "$P-dotprod.tar.gz" "$SUM_DP"; then exit 0; fi
    if try_prebuilt "$P.tar.gz" "$SUM"; then exit 0; fi
    echo "No usable prebuilt binary: building from source (30-60 min)."
  fi
fi
JOBS=$(( $(nproc) > 1 ? $(nproc) - 1 : 1 ))   # keep one core for the TV

{
  echo "=== build $TAG ($REF) on $MACHINE (dotprod=$DOTPROD) $(date)"
  rm -rf "$DIR"; mkdir -p "$DIR"
  curl -fsSL "https://github.com/ggml-org/llama.cpp/archive/$REF.tar.gz" | tar xz --strip-components=1 -C "$DIR"
  python "$ROOT/tools/patch_llama.py" "$DIR" "$MACHINE"
  cmake -S "$DIR" -B "$DIR/build" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DLLAMA_CURL=OFF \
    -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_TOOLS=ON -DLLAMA_BUILD_HTML=OFF \
    -DLLAMA_USE_PREBUILT_UI=OFF -DLLAMA_BUILD_UI=OFF "${ARCH_FLAGS[@]}"  # web UI unused: no download from Hugging Face at build time
  cmake --build "$DIR/build" -j"$JOBS" --target llama-server llama-bench
  ls -la "$DIR/build/bin"
  echo "BUILD_DONE $(date)"
} >> "$LOG" 2>&1 || { echo "llama.cpp build failed. Last lines of $LOG:"; tail -n 30 "$LOG"; exit 1; }
echo "llama.cpp built: $DIR/build/bin/llama-server"

#!/data/data/com.termux/files/usr/bin/bash
# TV Butler installer. Run inside Termux on the Android TV box:
#   pkg install -y git && git clone https://github.com/Bodila51/uncensored-AImodel-for-TV ~/tv-butler && bash ~/tv-butler/install.sh
# Options: --yes (no questions, take defaults)  --skip-build  --skip-model  --skip-pkg  --no-telegram
# Safe to run again: finished steps are skipped or refreshed.
set -uo pipefail
ROOT="${TV_BUTLER_HOME:-$HOME/tv-butler}"
YES=0; SKIP_BUILD=0; SKIP_MODEL=0; SKIP_PKG=0; TELEGRAM=ask
for a in "$@"; do
  case "$a" in
    --yes|-y) YES=1 ;; --skip-build) SKIP_BUILD=1 ;; --skip-model) SKIP_MODEL=1 ;;
    --skip-pkg) SKIP_PKG=1 ;; --no-telegram) TELEGRAM=no ;;
    *) echo "unknown option $a"; exit 2 ;;
  esac
done
say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!!  %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31mxx  %s\033[0m\n' "$*"; exit 1; }
yesno() { # yesno "question" default(y|n)
  if [ "$YES" = 1 ] || [ ! -t 0 ]; then [ "$2" = y ]; return; fi
  local a; read -r -p "$1 [$( [ "$2" = y ] && echo Y/n || echo y/N )] " a; a="${a:-$2}"
  [ "$a" = y ] || [ "$a" = Y ]; }

[ -n "${PREFIX:-}" ] && [ -d "${PREFIX:-/nonexistent}" ] || die "Run this inside Termux on the TV box."
[ -f "$ROOT/butler/butler.py" ] || die "Repo not found at $ROOT"
mkdir -p "$ROOT/models" "$ROOT/logs" "$ROOT/run"
cd "$ROOT"

say "1/8 Packages (python, cmake, clang, adb, termux-api)"
if [ "$SKIP_PKG" = 0 ]; then
  yes | pkg update -y >"$ROOT/logs/pkg.log" 2>&1 || true
  pkg install -y python git cmake clang make curl android-tools termux-api termux-tools >>"$ROOT/logs/pkg.log" 2>&1 \
    || die "pkg install failed, see $ROOT/logs/pkg.log"
fi
for c in python adb curl cmake clang; do command -v "$c" >/dev/null || die "$c is missing (pkg install failed?)"; done

say "2/8 adb: the box learns to press its own buttons"
adb start-server >/dev/null 2>&1
echo "If the TV asks \"Allow USB debugging?\", tick \"Always allow\" and press OK."
OK=0
for i in $(seq 1 40); do
  adb connect 127.0.0.1:5555 >/dev/null 2>&1
  if adb devices | grep -qE "^(127\.0\.0\.1:5555|emulator-5554|localhost:5555)[[:space:]]+device"; then OK=1; break; fi
  sleep 3
done
if [ "$OK" != 1 ]; then
  warn "adb is not connected to the box itself."
  warn "On the TV: Settings > Device Preferences > About > tap Build 7 times, then Developer options >"
  warn "turn on USB debugging (and Network / ADB debugging if your box has it)."
  warn "Android 11+ alternative: Developer options > Wireless debugging > Pair device with pairing code,"
  warn "then in Termux: adb pair 127.0.0.1:<port> <code>   and   adb connect 127.0.0.1:<port shown on the TV>"
  die "Fix adb, then run install.sh again."
fi

say "3/8 Your TV box"
python "$ROOT/tools/detect.py" --json > "$ROOT/device.json" || die "detect.py failed"
python - "$ROOT/device.json" <<'PY'
import json, sys
sys.path.insert(0, sys.argv[1].rsplit("/", 1)[0] + "/tools")
import detect
print(detect.summary(json.load(open(sys.argv[1]))))
PY
python -c "import json,sys; d=json.load(open('$ROOT/device.json')); sys.exit(0 if d['termux_api'] else 1)" \
  || warn "No voice: install the Termux:API app from the SAME place you got Termux (F-Droid or GitHub), then run install.sh again."
python -c "import json,sys; d=json.load(open('$ROOT/device.json')); sys.exit(0 if d['youtube'] else 1)" \
  || warn "YouTube for Android TV is not installed: YouTube commands will not work."

say "4/8 Settings for this box (config.json)"
python - "$ROOT" <<'PY'
import json, os, sys
root = sys.argv[1]
sys.path.insert(0, os.path.join(root, "butler"))
import config
d = json.load(open(os.path.join(root, "device.json")))
cfg = config.load()
cfg["adb_serial"] = d["adb_serial"] or cfg["adb_serial"]
cfg["threads"] = max(1, min(4, d["cpu"]["cores"]))      # 4 was fastest on a 4-core box
cfg["no_repack"] = d["bits"] == 32                       # 1 tok/s -> 4 tok/s on 32-bit ARM
cfg["channels_app"] = d["channels_app"]
cfg["home_apps_tab_steps"] = d["home_apps_tab_steps"]
cfg["ctx"] = 1024 if d["mem"]["total_gb"] < 3.5 else 2048
config.save(cfg)
print("  " + ", ".join(f"{k}={cfg[k]}" for k in ("adb_serial", "threads", "no_repack", "ctx", "channels_app")))
PY

say "5/8 Model from the 0xCodila catalog (0xcodila.com/uncensored-ai)"
if [ "$SKIP_MODEL" = 0 ]; then
  ARGS=(--device "$ROOT/device.json" --write-config)
  [ "$YES" = 1 ] && ARGS+=(--auto)
  PICK="$(python "$ROOT/tools/pick_model.py" "${ARGS[@]}" | tail -n 1)" || die "Could not pick a model (see above)."
  FILE="$(printf '%s' "$PICK" | python -c 'import json,sys; print(json.load(sys.stdin)["file"])')"
  URL="$(printf '%s' "$PICK" | python -c 'import json,sys; print(json.load(sys.stdin)["url"])')"
  if [ -s "$ROOT/models/$FILE" ]; then
    echo "  already downloaded: models/$FILE"
  else
    echo "  downloading $FILE"
    curl -fL -C - --retry 3 -o "$ROOT/models/$FILE.part" "$URL" \
      && mv "$ROOT/models/$FILE.part" "$ROOT/models/$FILE" \
      || die "Download failed. Run install.sh again: it resumes."
  fi
fi

say "6/8 llama.cpp, built for this CPU (30-60 min; the TV stays usable)"
if [ "$SKIP_BUILD" = 0 ]; then
  bash "$ROOT/tools/build_llama.sh" || die "Build failed (log above). Fix and run install.sh again."
fi

say "7/8 Optional extras"
TOK_FILE="$HOME/.config/tv-butler/telegram_token"
if [ "$TELEGRAM" != no ] && [ ! -s "$TOK_FILE" ] && [ "$YES" = 0 ] && [ -t 0 ]; then
  echo "Telegram bot: create one with @BotFather and paste its token (Enter = skip)."
  read -r -s TOK; echo
  if [ -n "${TOK:-}" ]; then
    mkdir -p "$(dirname "$TOK_FILE")"; ( umask 077; printf '%s' "$TOK" > "$TOK_FILE" ); chmod 600 "$TOK_FILE"
    echo "  saved. Send /start to your bot first: the first /start makes you its only owner."
  fi
fi
SERIAL="$(python -c "import json; print(json.load(open('$ROOT/config.json'))['adb_serial'])")"
if yesno "Let the butler play videos from a USB flash drive (gives Termux read access to storage)?" n; then
  adb -s "$SERIAL" shell pm grant com.termux android.permission.READ_EXTERNAL_STORAGE \
    && echo "  granted (undo: adb shell pm revoke com.termux android.permission.READ_EXTERNAL_STORAGE)"
fi

say "8/8 Autostart and self-test"
mkdir -p "$HOME/.termux/boot"
cat > "$HOME/.termux/boot/tv-butler.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/sh
# TV Butler autostart (Termux:Boot). Remove this file to stop autostart.
termux-wake-lock
sleep 20
sh "$ROOT/start.sh" start >> "$ROOT/logs/boot.log" 2>&1
EOF
chmod +x "$HOME/.termux/boot/tv-butler.sh"
adb -s "$SERIAL" shell pm list packages com.termux.boot | grep -q com.termux.boot \
  || warn "Termux:Boot is not installed: no autostart after a reboot. Install it from the same source as Termux and open it once."

sh "$ROOT/start.sh" restart
PORT="$(python -c "import json; print(json.load(open('$ROOT/config.json')).get('port', 8099))")"
for i in $(seq 1 30); do curl -s -m 3 "http://127.0.0.1:$PORT/ping" | grep -q '"ok": true' && break; sleep 2; done
RES="$(curl -s -m 20 "http://127.0.0.1:$PORT/say?q=what%20time%20is%20it")"
[ -n "$RES" ] && echo "  self-test: $RES" || warn "Butler did not answer the self-test. Check: sh $ROOT/start.sh status"
IP="$(python -c "import json; print(json.load(open('$ROOT/device.json'))['ip'])")"

say "Done"
cat <<EOF
  Try it from any phone or PC on your home Wi-Fi:
    http://$IP:$PORT/say?q=louder
  The model warms up in the background for 1-2 minutes after each start.
  Speed test:     python $ROOT/tools/bench.py
  Control:        sh $ROOT/start.sh status | restart | stop
  Phone shortcut: docs/SHORTCUT.md    Commands: docs/COMMANDS.md    Train it: docs/TRAINING.md
EOF

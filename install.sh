#!/data/data/com.termux/files/usr/bin/bash
# TV Butler installer. Run inside Termux on the Android TV box:
#   curl -fsSL https://raw.githubusercontent.com/erickyun/uncensored-AImodel-for-TV/main/get.sh | bash
# Options: --yes (no questions, take defaults)  --skip-build  --skip-model  --skip-pkg  --no-telegram
#          --no-plugins (do not install Termux:API/Boot/Float)  --no-panel (no on-screen terminal)
#          --build-from-source (do not use the prebuilt llama.cpp)
# Safe to run again: finished steps are skipped or refreshed.
set -uo pipefail
ROOT="${TV_BUTLER_HOME:-$HOME/tv-butler}"
YES=0; SKIP_BUILD=0; SKIP_MODEL=0; SKIP_PKG=0; TELEGRAM=ask; PLUGINS=1; PANEL=ask; FROM_SOURCE=0
for a in "$@"; do
  case "$a" in
    --yes|-y) YES=1 ;; --skip-build) SKIP_BUILD=1 ;; --skip-model) SKIP_MODEL=1 ;;
    --skip-pkg) SKIP_PKG=1 ;; --no-telegram) TELEGRAM=no ;;
    --no-plugins) PLUGINS=0 ;; --no-panel) PANEL=no ;; --build-from-source) FROM_SOURCE=1 ;;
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

say "1/9 Packages (python, cmake, clang, adb, termux-api)"
if [ "$SKIP_PKG" = 0 ]; then
  yes | pkg update -y >"$ROOT/logs/pkg.log" 2>&1 || true
  pkg install -y python git cmake clang make curl android-tools termux-api termux-tools openssl libc++ >>"$ROOT/logs/pkg.log" 2>&1 \
    || die "pkg install failed, see $ROOT/logs/pkg.log"
fi
for c in python adb curl cmake clang; do command -v "$c" >/dev/null || die "$c is missing (pkg install failed?)"; done

say "2/9 adb: the box learns to press its own buttons"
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

say "3/9 Your TV box"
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
  || warn "Neither YouTube for Android TV nor SmartTube is installed: YouTube commands will not work."

say "4/9 Settings for this box (config.json)"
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

say "5/9 Model from the 0xCodila catalog (0xcodila.com/uncensored-ai)"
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

say "6/9 llama.cpp (prebuilt when available, otherwise built for this CPU: 30-60 min)"
if [ "$SKIP_BUILD" = 0 ]; then
  BUILD_FROM_SOURCE="$FROM_SOURCE" bash "$ROOT/tools/build_llama.sh" || die "Build failed (log above). Fix and run install.sh again."
fi

say "7/9 Termux plugin apps (voice, autostart, on-screen terminal)"
SERIAL="$(python -c "import json; print(json.load(open('$ROOT/config.json'))['adb_serial'])")"
if [ "$PLUGINS" = 1 ]; then
  PARGS=(); [ "$YES" = 1 ] && PARGS+=(--yes)
  python "$ROOT/tools/plugins.py" "${PARGS[@]}" || warn "Some plugin apps were not installed (see above). The butler still works; rerun: python $ROOT/tools/plugins.py"
else
  echo "  skipped (--no-plugins)"
fi

say "8/9 Optional extras"
TOK_FILE="$HOME/.config/tv-butler/telegram_token"
save_token() { mkdir -p "$(dirname "$TOK_FILE")"; ( umask 077; printf '%s' "$1" > "$TOK_FILE" ); chmod 600 "$TOK_FILE"; }
if [ "$TELEGRAM" != no ] && [ ! -s "$TOK_FILE" ] && [ "$YES" = 0 ] && [ -t 0 ]; then
  echo "Telegram bot: create one with @BotFather (send it /newbot) and paste its token (Enter = skip)."
  for try in 1 2 3; do
    read -r -s TOK; echo
    [ -n "${TOK:-}" ] || break
    NAME="$(printf '%s\n' "$TOK" | python "$ROOT/tools/doctor.py" getme)"; RC=$?
    if [ "$RC" = 0 ]; then
      save_token "$TOK"
      echo "  token works: your bot is $NAME. Saved."
      break
    elif [ "$RC" = 2 ]; then echo "  Telegram says this token is wrong. Paste it again (Enter = skip):"
    else
      warn "Could not reach Telegram to check the token ($NAME)."
      if yesno "Save it anyway?" n; then save_token "$TOK"; echo "  saved (not verified)."; fi
      break
    fi
  done
  unset TOK
fi
# Owners: only these numeric Telegram user ids control the TV, each in their own private chat with the bot.
# One id or several (comma or space separated). No valid owner id = the bot stays off.
rm -f "$HOME/.config/tv-butler/telegram_owner"   # old "first /start wins" owner file, no longer used
owners_py() { python - "$ROOT" "$@" <<'PY'
import os, sys
sys.path.insert(0, os.path.join(sys.argv[1], "butler"))
import config
if sys.argv[2] == "current":                 # ids now in config.json, comma separated ("" if none or invalid)
    print(",".join(config.owner_ids(config.load())[0]))
elif sys.argv[2] == "check":                 # the typed text as ids, "" if any part is not an id
    print(",".join(config.owner_ids({"telegram_owner_id": sys.argv[3]})[0]))
elif sys.argv[2] == "save":                  # one id stays a string, several become a list
    ids = config.owner_ids({"telegram_owner_id": sys.argv[3]})[0]
    cfg = config.load(); cfg["telegram_owner_id"] = list(ids) if len(ids) > 1 else ids[0]; config.save(cfg)
PY
}
OWNER="$(owners_py current)"
if [ -s "$TOK_FILE" ] && [ -z "$OWNER" ]; then
  if [ -n "$(owners_py check "${TV_BUTLER_OWNER_ID:-}")" ]; then
    owners_py save "$TV_BUTLER_OWNER_ID" && OWNER="$(owners_py current)" && echo "  Telegram owner id(s) $OWNER saved (from TV_BUTLER_OWNER_ID)."
  elif [ "$YES" = 0 ] && [ -t 0 ]; then
    echo "Your numeric Telegram user id: send any message to @userinfobot in Telegram and copy the number."
    echo "More people may control the TV too: add their ids after yours, separated by commas"
    echo "(each person gets theirs from @userinfobot). Everyone listed has full control, each only"
    echo "in their own private chat with the bot. (Enter = skip)"
    for try in 1 2 3; do
      read -r OID
      [ -n "$(printf '%s' "${OID:-}" | tr -d '[:space:],;')" ] || break
      IDS="$(owners_py check "$OID")"
      if [ -n "$IDS" ]; then owners_py save "$IDS" && OWNER="$IDS" && echo "  owner id(s) $IDS saved."; break; fi
      echo "  Not user ids (digits only, like 123456789, several separated by commas). Again (Enter = skip):"
    done
  fi
  [ -n "$OWNER" ] || warn "No Telegram owner id: the bot stays off. Run install.sh again, or put \"telegram_owner_id\": \"<your id>\" in $ROOT/config.json."
fi
if yesno "Let the butler play videos from a USB flash drive (gives Termux read access to storage)?" n; then
  adb -s "$SERIAL" shell pm grant com.termux android.permission.READ_EXTERNAL_STORAGE </dev/null \
    && echo "  granted (undo: adb shell pm revoke com.termux android.permission.READ_EXTERNAL_STORAGE)"
fi
if [ "$PANEL" != no ] && adb -s "$SERIAL" shell pm list packages com.termux.window </dev/null 2>/dev/null | grep -q com.termux.window; then
  if yesno "Show a live butler log on the right 30% of the TV screen (Termux:Float panel)?" y; then
    python "$ROOT/tools/plugins.py" panel || warn "Panel setup did not finish (see above)."
    # the panel shows logs/trace.log, which is off by default: switch it on for the panel
    python - "$ROOT" <<'PY'
import os, sys
sys.path.insert(0, os.path.join(sys.argv[1], "butler"))
import config
cfg = config.load(); cfg["trace"] = True; config.save(cfg)
PY
  fi
fi

say "9/9 Autostart and self-test"
mkdir -p "$HOME/.termux/boot"
cat > "$HOME/.termux/boot/tv-butler.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/sh
# TV Butler autostart (Termux:Boot). Remove this file to stop autostart.
termux-wake-lock
sleep 20
sh "$ROOT/start.sh" start >> "$ROOT/logs/boot.log" 2>&1
EOF
chmod +x "$HOME/.termux/boot/tv-butler.sh"
adb -s "$SERIAL" shell pm list packages com.termux.boot </dev/null | grep -q com.termux.boot \
  || warn "Termux:Boot is not installed: no autostart after a reboot. Run: python $ROOT/tools/plugins.py --only boot, then open it once."

sh "$ROOT/start.sh" restart
PORT="$(python -c "import json; print(json.load(open('$ROOT/config.json')).get('port', 8099))")"
for i in $(seq 1 30); do curl -s -m 3 "http://127.0.0.1:$PORT/ping" | grep -q '"ok": true' && break; sleep 2; done
APITOK="$(python -c "import sys; sys.path.insert(0, '$ROOT/butler'); import config; print(config.api_token())")"
RES="$(curl -s -m 20 -H "X-Butler-Token: $APITOK" "http://127.0.0.1:$PORT/say?q=what%20time%20is%20it")"
unset APITOK
[ -n "$RES" ] && echo "  self-test: $RES" || warn "Butler did not answer the self-test. Check: sh $ROOT/start.sh status"

say "Health check"
python "$ROOT/tools/doctor.py" || warn "Some checks failed: read the fix lines above, then run: python $ROOT/tools/doctor.py"

say "Done"
cat <<EOF
  Talk to it through your Telegram bot (private chat, owner id only).
  The HTTP API listens on 127.0.0.1 only and needs the token in ~/.config/tv-butler/api_token
  (to use the phone Shortcut on Wi-Fi instead, see docs/SHORTCUT.md).
  The model warms up in the background for 1-2 minutes after each start.
  Health check:   python $ROOT/tools/doctor.py   (PASS/WARN/FAIL with a one-line fix for each)
  Speed test:     python $ROOT/tools/bench.py
  Control:        sh $ROOT/start.sh status | restart | stop
  Phone shortcut: docs/SHORTCUT.md    Commands: docs/COMMANDS.md    Train it: docs/TRAINING.md
EOF

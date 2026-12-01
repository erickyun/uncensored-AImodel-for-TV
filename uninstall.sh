#!/data/data/com.termux/files/usr/bin/bash
# Remove TV Butler from this box. Reverses what install.sh did; asks before deleting big or shared things.
ROOT="${TV_BUTLER_HOME:-$HOME/tv-butler}"
ask() { local a; read -r -p "$1 [y/N] " a; [ "$a" = y ] || [ "$a" = Y ]; }
SERIAL="$(python -c "import json; print(json.load(open('$ROOT/config.json'))['adb_serial'])" 2>/dev/null || echo 127.0.0.1:5555)"
adbq() { adb -s "$SERIAL" "$@" </dev/null 2>/dev/null; }  # adb shell would eat the answers to the questions below

python "$ROOT/tools/run.py" stop 2>/dev/null
rm -f "$HOME/.termux/boot/tv-butler.sh" && echo "autostart removed"

# on-screen panel: .bashrc block, Termux:Float window settings, overlay permission
python "$ROOT/tools/plugins.py" panel --undo 2>/dev/null || {
  [ -f "$HOME/.bashrc" ] && sed -i '/^# >>> tv-butler panel >>>$/,/^# <<< tv-butler panel <<<$/d' "$HOME/.bashrc" && echo ".bashrc panel block removed"
  adbq shell appops set com.termux.window SYSTEM_ALERT_WINDOW default
  [ -f "$ROOT/run/float_prefs.bak" ] && cp "$ROOT/run/float_prefs.bak" /data/data/com.termux.window/shared_prefs/com.termux.window_preferences.xml && echo "Termux:Float settings restored"
}

for p in "com.termux.api:Termux:API (voice)" "com.termux.boot:Termux:Boot (autostart)" "com.termux.window:Termux:Float (on-screen terminal)"; do
  pkg="${p%%:*}"; label="${p#*:}"
  if adbq shell pm list packages "$pkg" | grep -q "package:$pkg\$"; then
    ask "Uninstall $label? Other apps may use it." && adbq uninstall "$pkg" >/dev/null && echo "$label uninstalled"
  fi
done

if ask "Delete the model and llama.cpp build to free space?"; then
  rm -rf "$ROOT/models" "$ROOT/llama.cpp" && echo "model and build deleted"
fi
if ask "Delete the Telegram token and the API token?"; then rm -rf "$HOME/.config/tv-butler" && echo "tokens deleted"; fi
echo "Done. To remove everything: rm -rf $ROOT"
echo "If you gave storage access: adb -s $SERIAL shell pm revoke com.termux android.permission.READ_EXTERNAL_STORAGE"
echo "REMINDER: if you turned off \"Verify apps over USB\" to install plugins, turn it back ON:"
echo "  TV Settings > Developer options > Verify apps over USB."

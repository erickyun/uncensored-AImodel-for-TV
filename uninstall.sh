#!/data/data/com.termux/files/usr/bin/bash
# Remove TV Butler from this box. Asks before deleting the model and the llama.cpp build.
ROOT="${TV_BUTLER_HOME:-$HOME/tv-butler}"
python "$ROOT/tools/run.py" stop 2>/dev/null
rm -f "$HOME/.termux/boot/tv-butler.sh" && echo "autostart removed"
read -r -p "Delete the model and llama.cpp build to free space? [y/N] " a
if [ "$a" = "y" ] || [ "$a" = "Y" ]; then
  rm -rf "$ROOT/models" "$ROOT/llama.cpp" && echo "model and build deleted"
fi
read -r -p "Delete the Telegram token? [y/N] " a
if [ "$a" = "y" ] || [ "$a" = "Y" ]; then rm -rf "$HOME/.config/tv-butler" && echo "token deleted"; fi
echo "Done. To remove everything: rm -rf $ROOT"
echo "Android settings were not changed by the installer, except (if you allowed it) storage access for Termux:"
echo "  adb -s 127.0.0.1:5555 shell pm revoke com.termux android.permission.READ_EXTERNAL_STORAGE"

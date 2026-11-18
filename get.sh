#!/data/data/com.termux/files/usr/bin/bash
# One-line TV Butler installer. In Termux on the TV box:
#   curl -fsSL https://raw.githubusercontent.com/Bodila51/uncensored-AImodel-for-TV/main/get.sh | bash
# Extra options are passed to install.sh:  curl ... | bash -s -- --yes --no-panel
set -u
REPO="https://github.com/Bodila51/uncensored-AImodel-for-TV"
ROOT="${TV_BUTLER_HOME:-$HOME/tv-butler}"
[ -n "${PREFIX:-}" ] && [ -d "${PREFIX:-/nonexistent}" ] || { echo "Run this inside Termux on the TV box."; exit 1; }
command -v git >/dev/null 2>&1 || { echo "Installing git..."; yes | pkg update -y >/dev/null 2>&1; pkg install -y git || exit 1; }
if [ -d "$ROOT/.git" ]; then
  echo "Updating $ROOT"
  git -C "$ROOT" pull --ff-only || echo "(could not update, using the copy you have)"
elif [ -e "$ROOT" ] && [ -n "$(ls -A "$ROOT" 2>/dev/null)" ]; then
  echo "$ROOT exists but is not a git copy. Move it away or set TV_BUTLER_HOME, then run this again."; exit 1
else
  git clone --depth 1 "$REPO" "$ROOT" || exit 1
fi
# when piped from curl, stdin is the script itself: give the installer the keyboard back for its questions
if [ -r /dev/tty ] && [ ! -t 0 ]; then
  exec bash "$ROOT/install.sh" "$@" </dev/tty
fi
exec bash "$ROOT/install.sh" "$@"

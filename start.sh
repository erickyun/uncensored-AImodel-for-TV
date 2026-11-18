#!/data/data/com.termux/files/usr/bin/sh
# TV Butler: start | stop | restart | status | warm | doctor | term
# Example: sh ~/tv-butler/start.sh restart
ROOT="${TV_BUTLER_HOME:-$HOME/tv-butler}"
exec python "$ROOT/tools/run.py" "${1:-start}"

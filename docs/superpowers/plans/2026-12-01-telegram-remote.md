# Telegram remote, screenshot and update Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/remote` keyboard, `/screenshot` and `/update` (fixed branch) in the Telegram bot.

**Architecture:** Two new token-protected butler endpoints (`POST /remote`, `GET /screenshot`) that reuse
`do_action` and adb; the bot adds commands and callbacks on top. `/update` runs a detached
`tools/update.py` that fetches, tests, rolls back or restarts, and reports to Telegram itself.

**Tech Stack:** Python 3 standard library, adb, git, Telegram Bot API.

**Spec:** `docs/superpowers/specs/2026-12-01-telegram-remote-design.md`

## Global Constraints

- All user-facing text in English.
- Bot → butler only via `http://127.0.0.1:<port>` with header `X-Butler-Token`.
- Owners only, private chat only (`from_owner`); `/update` only for the first id of `owner_ids()[0]`.
- `REMOTE_CMDS = ("vol_up", "vol_down", "mute", "play_pause", "skip_back", "skip_fwd", "back", "home", "tv_on", "tv_off")`.
- `/update` never touches config.json, tokens, models; never stays on code whose tests failed.
- Tests: `python3 -m unittest discover -s tests` (stub `adb` on PATH off the box).

## Review Focus

- A forged callback `rc:reboot` or `rc:open_url` → butler answers 400, nothing runs (test in Task 1).
- `/remote` and `/screenshot` from a non-owner or a group → silently ignored (test in Task 2).
- adb returns empty or non-PNG bytes for a screenshot → 502 and a clear chat message, no crash (Tasks 1, 2).
- `/update` from the second owner → refused with a message (test in Task 3).
- Local edits to tracked files on the box → update refuses, nothing checked out (test in Task 3).

---

### Task 1: Butler endpoints `/remote` and `/screenshot`

**Files:**
- Modify: `butler/hands.py` (new `screenshot_png()`), `butler/butler.py` (`REMOTE_CMDS`, `do_POST` `/remote`, `do_GET` `/screenshot`, `_send_png`)
- Test: `tests/test_remote_api.py`

**Interfaces:**
- Produces: `hands.screenshot_png() -> bytes` (PNG or b""); `butler.REMOTE_CMDS: tuple[str, ...]`;
  `POST /remote {"cmd": str}` → 200 `{"ok": true, "res": str}` | 400 `{"ok": false, "error": "not allowed"}`;
  `GET /screenshot` → 200 `image/png` | 502 `{"ok": false, "error": "no screenshot"}`. Both need the token.

- [ ] **Step 1: Failing tests** (real `ThreadingHTTPServer` with `butler.H`, like `tests/test_security.py`):
  `test_remote_runs_whitelisted` (patch `butler.do_action` to record; `vol_up` → 200, recorded `("vol_up", None)`),
  `test_remote_rejects_other_cmds` (`reboot`, `open_url`, `""`, missing key → 400, nothing recorded),
  `test_remote_needs_token` (401), `test_screenshot_png` (patch `hands.screenshot_png` → `b"\x89PNG\r\n\x1a\n.."` → 200, `Content-Type: image/png`, same bytes),
  `test_screenshot_bad_bytes_502` (`b""` and `b"<html>"` → 502), `test_screenshot_needs_token` (401),
  `test_screenshot_png_reads_adb` (patch `subprocess.run` stdout → returned only if it starts with the PNG signature).
- [ ] **Step 2:** Run `python3 -m unittest tests.test_remote_api -v` → FAIL (404 / AttributeError).
- [ ] **Step 3:** Implement. `screenshot_png` runs `["adb", "-s", DEV, "exec-out", "screencap", "-p"]`, timeout 30, returns stdout if it starts with `b"\x89PNG"` else `b""`. `/remote` uses `do_action(cmd, None, STATE["reply_lang"] or "en")`, logs `event="remote"`.
- [ ] **Step 4:** Run the new tests and the full suite → PASS.
- [ ] **Step 5:** Commit `Butler: /remote (whitelisted keys) and /screenshot endpoints`.

### Task 2: Bot `/remote` keyboard and `/screenshot`

**Files:**
- Modify: `tools/telegram_bot.py` (`REMOTE_KEYS`, `remote_keyboard()`, `butler_remote()`, `butler_screenshot()`, `send_photo()`, callback routing `rc:`, `handle` for `/remote` `/screenshot`, HELP)
- Test: `tests/test_bot_remote.py`

**Interfaces:**
- Consumes: Task 1 endpoints.
- Produces: `remote_keyboard() -> dict` (inline_keyboard rows: [Vol −, Mute, Vol +], [Rewind, Play/Pause, Forward], [Back, Home, Screenshot], [TV on, TV off]; data `rc:<cmd>`, Screenshot = `rc:screenshot`);
  `butler_remote(cmd: str) -> str` (popup text, error text on failure);
  `butler_screenshot() -> bytes | None`; `send_photo(chat: str, png: bytes, caption: str) -> None` (multipart `sendPhoto`);
  `on_callback(cb, owners)` routes `rc:` before `ask:`; `handle(text)` may return `("photo", bytes)` or `("remote", None)`.

- [ ] **Step 1: Failing tests:** keyboard has every `REMOTE_CMDS` entry plus `rc:screenshot` and nothing else;
  `rc:vol_up` from owner → `butler_remote("vol_up")` called, `answerCallbackQuery` gets the result as `text`;
  same from a stranger or a group chat → nothing called except the empty answerCallbackQuery;
  `rc:screenshot` → `send_photo` to that chat; `butler_screenshot` returning None → chat message
  `"Could not take a screenshot. Is adb connected? Try /status."`; `send_photo` builds a body with
  `name="photo"; filename="screen.png"` and `chat_id`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement; main loop sends photo / keyboard for the new `handle` results.
- [ ] **Step 4:** Run → PASS (full suite).
- [ ] **Step 5:** Commit `Telegram: /remote keyboard and /screenshot`.

### Task 3: `/update` from a fixed branch

**Files:**
- Create: `tools/update.py`
- Modify: `butler/config.py` (`"update_branch": ""`), `config.example.json`, `tools/telegram_bot.py` (`/update`, `up:go` / `up:cancel`, `deliver_update_note()` at start), `docs/INSTALL.md` (Telegram section + config table)
- Test: `tests/test_update.py`

**Interfaces:**
- Produces in `tools/update.py`: `target_branch(cfg, root) -> str` (config value, else current branch);
  `remote_head(root, branch) -> str` (`git ls-remote origin refs/heads/<branch>`, "" if none);
  `local_dirty(root) -> bool` (`git status --porcelain --untracked-files=no` non-empty);
  `run_update(root, branch, notify) -> bool` (steps from the spec; `notify(text)` per step; returns True when restarted);
  `main()` with args `--chat <id>` (sends via Telegram token) and writes `run/update_done.json` `{"chat": id, "text": str}` before `start.sh restart`;
  constant `REBUILD_FILES = ("tools/build_llama.sh", "tools/patch_llama.py", "install.sh")`.
- Bot: `/update` → only `owners[0]`, else `"Only the first owner can update the butler."`;
  up to date → `"Already up to date: <branch> @ <sha7>."`; else message with buttons `up:go` / `up:cancel`;
  `up:go` starts `[PY, tools/update.py, "--chat", chat]` with `start_new_session=True`.

- [ ] **Step 1: Failing tests** with a real temporary git setup (bare "origin" + clone, tiny repo containing
  `tests/test_ok.py`): new commit on origin → `run_update` checks it out, tests pass, restart hook called once;
  origin commit with a failing test → rolled back to the old sha, restart not called, notify mentions "rolled back";
  dirty tracked file → returns False, HEAD unchanged, notify mentions "local changes";
  change to `install.sh` → notify mentions "run install.sh"; `target_branch` with `""` → current branch, with `"x"` → `"x"`;
  bot: second owner `/update` → refusal text; `up:go` from second owner ignored.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement (`run_update` takes `restart` and `test_cmd` keyword args, defaulting to `start.sh restart` and the unittest command, so tests can inject them).
- [ ] **Step 4:** Run → PASS (full suite).
- [ ] **Step 5:** Commit `Telegram /update: fixed branch, tests before restart, rollback`.

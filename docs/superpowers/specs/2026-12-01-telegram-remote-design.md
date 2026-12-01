# Telegram remote, screenshot and update: design

Date: 2026-12-01. Branch: `feature/telegram-remote` (from `security/telegram-owner-hardening`).

## Intent

Control the TV from Telegram without typing, see what is on the screen, and update the
butler from Telegram instead of opening Termux on the box. Everything user-facing is in English.

## Goals

- `/remote`: an inline keyboard with the everyday keys. One tap = one action, no chat spam.
- `/screenshot` (and a button on the remote): the current TV screen as a photo.
- `/update`: pull the latest code of one fixed branch, run the tests, restart; roll back if tests fail.

## Non-goals

- No rebuild of llama.cpp and no model download during `/update` (it only says when they are needed).
- No branch picker (the owner chose a fixed branch).
- No new roles or permissions system.

## Anti-goals

- A remote button must never reach anything but a short whitelist of existing actions.
- `/update` must never leave the box on code that failed its tests, and never touch config.json,
  tokens or models.

## Constraints

- Owners and the API token from the security branch stay as they are: the bot talks to the butler
  only over 127.0.0.1 with `X-Butler-Token`, owners only, private chats only.
- Termux on a TV box: Python standard library only, git and adb present.

## Approaches (for `/update`, chosen by the owner)

1. Branch buttons: list remote branches, pick one, confirm. Flexible, more code, easy to land on a stray branch.
2. `/update <branch>`: simple, hard to type on a phone.
3. **Fixed branch (chosen)**: `update_branch` in config.json; `/update` always uses it.

## Design

### Remote (`/remote`)

- Bot sends a message with an inline keyboard. `callback_data = rc:<cmd>`.
- Layout:
  - Vol − · Mute · Vol +
  - Rewind · Play/Pause · Forward
  - Back · Home · Screenshot
  - TV on · TV off
- Press: bot checks owner (same `from_owner` rule), POSTs `{"cmd": ...}` to a new butler endpoint
  `POST /remote` (token required). The butler runs it only if `cmd` is in `REMOTE_CMDS`
  (`vol_up, vol_down, mute, play_pause, skip_back, skip_fwd, back, home, tv_on, tv_off`),
  through the existing `do_action`, and logs it. Anything else: 400.
- The result is shown as a short popup (`answerCallbackQuery` text); the keyboard stays.

### Screenshot (`/screenshot`)

- New butler endpoint `GET /screenshot` (token required) returns PNG from
  `adb exec-out screencap -p`. 502 if adb returns nothing or not a PNG.
- Bot sends it with `sendPhoto` (multipart upload, standard library).

### Update (`/update`)

- Only the first id in `telegram_owner_id` may run it (it replaces all code on the box). *(Claude's call.)*
- Branch: config `update_branch`. Empty = the branch the box is on now. *(Claude's call: a safe default;
  `main` would currently downgrade the security work.)*
- Flow: `/update` shows current commit and the remote's latest commit of that branch with
  **Update** / **Cancel** buttons (`up:go`, `up:cancel`). Already up to date: says so, no buttons.
- **Update** starts `tools/update.py` detached (it restarts the bot itself):
  1. Refuse if tracked files have local changes.
  2. `git fetch --depth 50 origin <branch>`, remember the old commit, `git checkout -B <branch> FETCH_HEAD`.
  3. Run `python -m unittest discover -s tests`. Fail: `git checkout -B <branch> <old>`, report, stop.
  4. Pass: note if `tools/build_llama.sh`, `tools/patch_llama.py` or `install.sh` changed
     ("run install.sh to apply"), write `run/update_done.json` (chat id + message), `start.sh restart`.
- Each step reports to the requesting chat with Telegram `sendMessage`. After restart, the bot sends
  the waiting message from `run/update_done.json` once and deletes the file.

## Left to the builder

Button labels and emoji, popup wording, test layout, log wording.

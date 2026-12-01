#!/usr/bin/env python
"""Update TV Butler from one fixed git branch: fetch, run the tests, restart, or roll back.

Started by the Telegram bot's /update (detached, because the restart stops the bot itself):
    python tools/update.py --chat <telegram chat id>
The branch is "update_branch" in config.json; empty = the branch the box is on now.
Never touches config.json, tokens, models or logs (they are untracked). Refuses when tracked files
were edited on the box. Does not rebuild llama.cpp or download models: it says when install.sh is needed.
"""
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "butler"))
import config  # noqa: E402

REBUILD_FILES = ("tools/build_llama.sh", "tools/patch_llama.py", "install.sh")
BRANCH_RX = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,100}")


def git(root, *args, timeout=300):
    r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[-300:])
    return r.stdout.strip()


def current_branch(root):
    return git(root, "rev-parse", "--abbrev-ref", "HEAD")


def local_head(root):
    return git(root, "rev-parse", "HEAD")


def target_branch(cfg, root):
    """update_branch from config when it is a plain branch name, else the branch checked out now."""
    v = str(cfg.get("update_branch") or "").strip()
    return v if BRANCH_RX.fullmatch(v) and ".." not in v else current_branch(root)


def remote_head(root, branch):
    """Latest commit of origin/<branch>, "" when the branch or the remote cannot be reached."""
    try:
        out = git(root, "ls-remote", "origin", f"refs/heads/{branch}", timeout=20)  # the bot waits on this
    except Exception:
        return ""
    return out.split()[0] if out else ""


def local_dirty(root):
    return bool(git(root, "status", "--porcelain", "--untracked-files=no"))


def _lock(root):
    """One update at a time (a double tap on Update). Returns the lock path, or None when held."""
    path = os.path.join(root, "run", "update.lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path) as f:
            pid = int(f.read().strip() or 0)
        os.kill(pid, 0)
        return None  # a live update holds it
    except (FileNotFoundError, ValueError, ProcessLookupError, PermissionError):
        pass  # free, or left behind by a dead process
    with open(path, "w") as f:
        f.write(str(os.getpid()))
    return path


def run_update(root, branch, notify, restart=None, test_cmd=None):
    """Fetch <branch>, check it out, run the tests. Pass: restart(done_text), True. Anything else: False,
    and the box stays on (or goes back to) the commit it had."""
    lock = _lock(root)
    if not lock:
        notify("An update is already running.")
        return False
    try:
        if local_dirty(root):
            notify("Update stopped: tracked files were changed on the box (local changes, see git status). Nothing changed.")
            return False
        old = local_head(root)
        try:
            git(root, "fetch", "-q", "--depth", "50", "origin", branch)
        except Exception as e:
            notify(f"Update failed: could not fetch '{branch}' ({e}).")
            return False
        new = git(root, "rev-parse", "FETCH_HEAD")
        if new == old:
            notify(f"Already up to date: {branch} @ {old[:7]}.")
            return False
        git(root, "checkout", "-q", "-B", branch, new)
        notify(f"Got {branch} @ {new[:7]}. Running the tests...")
        r = subprocess.run(test_cmd or [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                           cwd=root, capture_output=True, text=True, timeout=900)
        if r.returncode != 0:
            git(root, "checkout", "-q", "-B", branch, old)
            tail = "\n".join((r.stderr or r.stdout).strip().splitlines()[-8:])
            notify(f"Tests failed on {new[:7]}: rolled back to {old[:7]}. Nothing else changed.\n{tail}")
            return False
        changed = set(git(root, "diff", "--name-only", old, new).splitlines())
        note = " llama.cpp build or installer changed: run install.sh to apply." if changed & set(REBUILD_FILES) else ""
        notify(f"Tests passed. Restarting on {branch} @ {new[:7]}...")
        (restart or (lambda text: None))(f"Back online on {branch} @ {new[:7]}.{note}")
        return True
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


def telegram_notifier(chat):
    token = open(os.path.join(config.CONF_DIR, "telegram_token")).read().strip()

    def notify(text):
        data = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000]}).encode()
        try:
            urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=30).read()
        except Exception:
            pass
        print(text, flush=True)
    return notify


def restart_with_note(root, chat):
    def restart(text):
        with open(os.path.join(root, "run", "update_done.json"), "w", encoding="utf-8") as f:
            json.dump({"chat": str(chat), "text": text}, f)
        subprocess.run(["sh", os.path.join(root, "start.sh"), "restart"], cwd=root, timeout=300)
    return restart


def main(argv):
    chat = argv[argv.index("--chat") + 1] if "--chat" in argv else ""
    root = config.ROOT
    notify = telegram_notifier(chat) if chat else (lambda t: print(t, flush=True))
    branch = target_branch(config.load(), root)
    ok = run_update(root, branch, notify, restart=restart_with_note(root, chat))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

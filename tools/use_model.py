#!/usr/bin/env python
"""Put a different GGUF model on the TV box and switch the butler to it.

    python ~/tv-butler/tools/use_model.py <path-or-URL> [--name NAME]
    python ~/tv-butler/tools/use_model.py --rollback

What it does:
  1. A URL is downloaded into ~/tv-butler/models/ (curl with resume, or urllib if curl is missing).
     A local path is used in place (or copied into models/ with --copy or --name).
  2. Checks the file starts with the GGUF magic bytes.
  3. Warns if the file is bigger than about 35% of the box RAM.
  4. Saves the current model_path as model_path_prev in config.json, sets the new model_path.
  5. Restarts the butler: python tools/run.py restart  (skip with --no-restart).
--rollback switches back to model_path_prev. Old files are never deleted.
"""
import argparse
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "butler"))
import config  # noqa: E402

GGUF_MAGIC = b"GGUF"
RAM_LIMIT = 0.35
PREV_KEY = "model_path_prev"


# ---- pure parts (tested without network) ----------------------------------

def has_gguf_magic(path):
    try:
        with open(path, "rb") as f:
            return f.read(4) == GGUF_MAGIC
    except OSError:
        return False


def too_big_for_ram(file_bytes, total_ram_bytes, limit=RAM_LIMIT):
    """True if the model file is bigger than `limit` of total RAM. Unknown RAM -> False."""
    if not total_ram_bytes or total_ram_bytes <= 0:
        return False
    return file_bytes > total_ram_bytes * limit


def total_ram_bytes(meminfo="/proc/meminfo"):
    try:
        with open(meminfo) as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0


def switch_config(cfg, new_path):
    """Return a new config dict that uses new_path and remembers the old one for rollback."""
    out = dict(cfg)
    old = cfg.get("model_path")
    if old and os.path.abspath(old) != os.path.abspath(new_path):
        out[PREV_KEY] = old
    out["model_path"] = new_path
    return out


def rollback_config(cfg):
    """Return (new config, error). Swaps model_path and model_path_prev."""
    prev = cfg.get(PREV_KEY)
    if not prev:
        return None, "Nothing to roll back to: no previous model is saved in config.json."
    if not os.path.exists(prev):
        return None, f"The previous model file is gone: {prev}"
    out = dict(cfg)
    out[PREV_KEY] = cfg.get("model_path")
    out["model_path"] = prev
    return out, None


def is_url(s):
    return s.lower().startswith(("http://", "https://"))


def file_name_from(src, name=None):
    if name:
        base = os.path.basename(name)
    elif is_url(src):
        base = os.path.basename(urllib.parse.urlparse(src).path)
    else:
        base = os.path.basename(src)
    if not base:
        base = "model.gguf"
    if not base.lower().endswith(".gguf"):
        base += ".gguf"
    return base


# ---- effects ----------------------------------------------------------------

def download(url, dest):
    part = dest + ".part"
    if shutil.which("curl"):
        r = subprocess.run(["curl", "-fL", "--retry", "5", "--retry-delay", "3", "-C", "-", "-o", part, url])
        if r.returncode != 0:
            sys.exit(f"Download failed (curl exit {r.returncode}). Run the same command again to resume.")
    else:
        have = os.path.getsize(part) if os.path.exists(part) else 0
        req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                mode = "ab" if have and r.status == 206 else "wb"
                with open(part, mode) as f:
                    shutil.copyfileobj(r, f, 1 << 20)
        except urllib.error.HTTPError as e:
            if e.code != 416:  # 416 = already complete
                sys.exit(f"Download failed: {e}. Run the same command again to resume.")
        except Exception as e:
            sys.exit(f"Download failed: {e!r}. Run the same command again to resume.")
    os.replace(part, dest)


def restart():
    return subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "restart"]).returncode


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", nargs="?", help="path to a .gguf file, or an http(s) URL")
    ap.add_argument("--name", help="file name to save as in models/ (default: from the URL or path)")
    ap.add_argument("--copy", action="store_true", help="copy a local file into models/ instead of using it in place")
    ap.add_argument("--rollback", action="store_true", help="switch back to the previous model")
    ap.add_argument("--no-restart", action="store_true", help="only change config.json")
    ap.add_argument("--force", action="store_true", help="skip the RAM warning prompt")
    a = ap.parse_args()

    cfg = config.load()
    if a.rollback:
        new, err = rollback_config(cfg)
        if err:
            sys.exit(err)
        config.save(new)
        print(f"model_path -> {new['model_path']}")
        return 0 if a.no_restart else restart()

    if not a.source:
        ap.error("give a path or URL, or use --rollback")

    models = os.path.join(ROOT, "models")
    os.makedirs(models, exist_ok=True)
    if is_url(a.source):
        dest = os.path.join(models, file_name_from(a.source, a.name))
        print(f"Downloading to {dest} (run the same command again to resume if it stops)")
        download(a.source, dest)
    else:
        src = os.path.expanduser(a.source)
        if not os.path.isfile(src):
            sys.exit(f"File not found: {src}")
        dest = src
        if a.copy or a.name:
            dest = os.path.join(models, file_name_from(src, a.name))
            if os.path.abspath(dest) != os.path.abspath(src):
                shutil.copyfile(src, dest)

    if not has_gguf_magic(dest):
        sys.exit(f"{dest} is not a GGUF file (it does not start with 'GGUF'). Config not changed.")
    size = os.path.getsize(dest)
    ram = total_ram_bytes()
    if too_big_for_ram(size, ram):
        print(f"WARNING: model is {size / 2**30:.2f} GB, box RAM is {ram / 2**30:.2f} GB. "
              f"Over {int(RAM_LIMIT * 100)}% of RAM; Android may kill Termux.")
        if not a.force and sys.stdin.isatty() and input("Switch anyway? [y/N] ").strip().lower() != "y":
            sys.exit("Cancelled. Config not changed.")

    config.save(switch_config(cfg, dest))
    print(f"model_path -> {dest}")
    old = cfg.get("model_path")
    if old and os.path.abspath(old) != os.path.abspath(dest):
        print(f"Previous model kept: {old}  (undo: python tools/use_model.py --rollback)")
    return 0 if a.no_restart else restart()


if __name__ == "__main__":
    sys.exit(main())

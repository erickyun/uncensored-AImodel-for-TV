#!/usr/bin/env python
"""Install the Termux plugin apps TV Butler uses, signed like your Termux, and set up the on-screen panel.

    python ~/tv-butler/tools/plugins.py                  # install missing plugins (Termux:API, Boot, Float)
    python ~/tv-butler/tools/plugins.py --only api,boot  # just some of them
    python ~/tv-butler/tools/plugins.py --source github  # force "github" or "fdroid" (default: detect)
    python ~/tv-butler/tools/plugins.py --dry-run        # show what would happen
    python ~/tv-butler/tools/plugins.py panel            # on-screen terminal panel on the right 30% of the screen
    python ~/tv-butler/tools/plugins.py panel --undo     # remove the panel setup

Why "signed like Termux": Android lets Termux plugins talk to Termux only when both were
signed by the same key. GitHub builds and F-Droid builds use different keys, so mixing them
silently breaks voice and the panel. We look at where Termux came from and fetch the matching build.
Nothing except these three plugin apps and Termux:Float's window settings is touched.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "butler"))

PLUGINS = {  # short name -> (package, github repo, what it gives you)
    "api": ("com.termux.api", "termux-api", "voice and toasts"),
    "boot": ("com.termux.boot", "termux-boot", "autostart after reboot"),
    "float": ("com.termux.window", "termux-float", "on-screen terminal panel"),
}
FDROID_INSTALLERS = {"org.fdroid.fdroid", "org.fdroid.basic", "com.machiav3lli.fdroid", "in.sunilpaulmathew.izzyondroid",
                     "com.looker.droidify", "org.fdroid.fdroid.privileged"}
FLOAT_PKG = "com.termux.window"
FLOAT_PREFS = "/data/data/com.termux.window/shared_prefs/com.termux.window_preferences.xml"
MARK_BEGIN = "# >>> tv-butler panel >>>"
MARK_END = "# <<< tv-butler panel <<<"
UA = {"User-Agent": "tv-butler-installer", "Accept": "application/vnd.github+json"}


# ---------- pure helpers (unit-tested, no network, no adb) ----------

def parse_installer(pm_output, pkg):
    """`pm list packages -i com.termux` -> installer of exactly `pkg` ('' if unknown/sideloaded, None if not installed)."""
    for line in (pm_output or "").splitlines():
        m = re.match(r"\s*package:(\S+)\s+installer=(\S*)", line.strip())
        if m and m.group(1) == pkg:
            return "" if m.group(2) in ("null", "") else m.group(2)
        if line.strip() == f"package:{pkg}":
            return ""
    return None


def source_from_installer(installer):
    """'fdroid' when an F-Droid client installed it, else 'github' (sideloaded GitHub APK is the common case)."""
    return "fdroid" if installer in FDROID_INSTALLERS else "github"


def parse_signature(dump):
    """`dumpsys package X` -> the signing-key fingerprint as printed by Android, or None."""
    m = re.search(r"signatures=PackageSignatures\{[^}]*?signatures:\[([0-9a-fA-F,\s]+)\]", dump or "")
    if m:
        return m.group(1).replace(" ", "").lower()
    m = re.search(r"Signing certificate SHA-256[^\n]*?:\s*([0-9a-fA-F:]{20,})", dump or "")
    if m:
        return m.group(1).replace(":", "").lower()
    m = re.search(r"publicKey[s]?=?\[?\s*([0-9a-fA-F]{20,})", dump or "")
    return m.group(1).lower() if m else None


def choose_github_asset(release):
    """Pick the APK from a GitHub release JSON. Returns (name, url, sha256_or_None) or None."""
    best = None
    for a in (release or {}).get("assets", []):
        name = a.get("name", "")
        low = name.lower()
        if not low.endswith(".apk"):
            continue
        score = 0
        if "github.debug" in low:
            score += 100          # the naming Termux uses: termux-api-app_v0.53.0+github.debug.apk
        if "universal" in low:
            score += 50
        if "debug" in low:
            score += 20
        if any(x in low for x in ("arm64", "armeabi", "x86")):
            score -= 30           # per-ABI splits: only use if nothing else
        digest = a.get("digest") or ""
        sha = digest.split(":", 1)[1].lower() if digest.lower().startswith("sha256:") else None
        cand = (score, name, a.get("browser_download_url", ""), sha)
        if best is None or cand[0] > best[0]:
            best = cand
    return None if best is None else (best[1], best[2], best[3])


def fdroid_apk_url(api_json, pkg):
    """F-Droid package API JSON -> (url, versionCode) of the suggested version, or None."""
    try:
        code = int(api_json.get("suggestedVersionCode") or api_json["packages"][0]["versionCode"])
    except Exception:
        return None
    return f"https://f-droid.org/repo/{pkg}_{code}.apk", code


def is_verification_error(text):
    t = (text or "").lower()
    return any(s in t for s in ("verification", "play protect", "verify_failure", "install_failed_verification",
                                "blocked by", "user_restricted", "install_failed_user"))


def is_signature_conflict(text):
    t = (text or "").lower()
    return "update_incompatible" in t or "signatures do not match" in t or "inconsistent certificates" in t


def float_geometry(width, height, fraction=0.3, grid=8):
    """Right-hand panel: width ~30% of the screen rounded to `grid` px, full height, flush right."""
    w = int(round(width * fraction / grid)) * grid
    w = max(grid, min(w, width))
    return {"x": width - w, "y": 0, "w": w, "h": height}


def parse_wm_size(text):
    """`wm size` -> (W, H); prefers the 'Override size' line when present."""
    sizes = re.findall(r"(Override|Physical) size:\s*(\d+)x(\d+)", text or "")
    if not sizes:
        return None
    pick = [s for s in sizes if s[0] == "Override"] or sizes
    return int(pick[-1][1]), int(pick[-1][2])


def set_prefs_xml(xml_text, geometry):
    """Set window_x/y/width/height in a SharedPreferences XML string (creates it when empty)."""
    import xml.etree.ElementTree as ET
    values = {"window_x": geometry["x"], "window_y": geometry["y"],
              "window_width": geometry["w"], "window_height": geometry["h"]}
    try:
        root = ET.fromstring(xml_text) if (xml_text or "").strip() else ET.Element("map")
    except ET.ParseError:
        root = ET.Element("map")
    for el in list(root):
        if el.get("name") in values:
            root.remove(el)
    for k, v in values.items():
        ET.SubElement(root, "int", {"name": k, "value": str(v)})
    return "<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n" + ET.tostring(root, encoding="unicode") + "\n"


def bashrc_block(root):
    return (MARK_BEGIN + "\n"
            + "case \"$(tr '\\0' ' ' < /proc/$PPID/cmdline 2>/dev/null)\" in\n"
            + "  *com.termux.window*) exec python \"" + root + "/tools/tv_term.py\" ;;\n"
            + "esac\n"
            + MARK_END + "\n")


def strip_block(text):
    """Remove the marked block (and nothing else) from .bashrc text."""
    out, skip = [], False
    for line in (text or "").splitlines(keepends=True):
        if line.strip() == MARK_BEGIN:
            skip = True
            continue
        if skip and line.strip() == MARK_END:
            skip = False
            continue
        if not skip:
            out.append(line)
    return "".join(out)


def add_block(text, root):
    base = strip_block(text)
    if base and not base.endswith("\n"):
        base += "\n"
    return base + bashrc_block(root)


def verify_help():
    return ("Android blocked the install (Play Protect / app verification).\n"
            "  1. On the TV: Settings > Developer options > turn OFF \"Verify apps over USB\"\n"
            "     (also OFF: Play Store > Play Protect > scan apps, if you see it).\n"
            "  2. Run this again:  python ~/tv-butler/tools/plugins.py\n"
            "  3. IMPORTANT: afterwards turn \"Verify apps over USB\" back ON.")


# ---------- side effects ----------

def sh(cmd, timeout=60):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return (p.stdout + p.stderr).strip()
    except Exception as e:
        return f"ERR {e!r}"


def serial():
    try:
        import config
        return config.load().get("adb_serial", "127.0.0.1:5555")
    except Exception:
        return "127.0.0.1:5555"


def adb(args, timeout=60):
    return sh(["adb", "-s", serial()] + list(args), timeout)


def installed(pkg):
    return f"package:{pkg}" in adb(["shell", "pm", "list", "packages", pkg]).split()


def http_json(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def download(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": UA["User-Agent"]})
    h = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
    return h.hexdigest()


def detect_source(forced=None, ask=None):
    if forced:
        return forced, "forced by --source"
    installer = parse_installer(adb(["shell", "pm", "list", "packages", "-i", "com.termux"]), "com.termux")
    if installer is None:
        return None, "Termux not found over adb"
    src = source_from_installer(installer)
    if installer == "" and ask:
        a = ask("Termux was installed by hand (no store). Is it the GitHub build or the F-Droid build? [g/f] ")
        if a.strip().lower().startswith("f"):
            return "fdroid", "you said so"
        return "github", "you said so"
    return src, f"installer={installer or 'sideloaded'}"


def resolve(short, source):
    pkg, repo, _ = PLUGINS[short]
    if source == "github":
        rel = http_json(f"https://api.github.com/repos/termux/{repo}/releases/latest")
        asset = choose_github_asset(rel)
        if not asset:
            raise RuntimeError(f"no .apk in the latest release of termux/{repo}")
        return asset[1], asset[2], asset[0]
    api = http_json(f"https://f-droid.org/api/v1/packages/{pkg}")
    got = fdroid_apk_url(api, pkg)
    if not got:
        raise RuntimeError(f"F-Droid has no version of {pkg}")
    return got[0], None, os.path.basename(got[0])


def install_one(short, source, dry=False, interactive=False):
    pkg, repo, why = PLUGINS[short]
    if installed(pkg):
        print(f"  {pkg}: already installed, skipped")
        return "skipped"
    url, expect, name = resolve(short, source)
    print(f"  {pkg} ({why}): {name}\n    from {url}")
    if dry:
        return "dry"
    d = os.path.join(ROOT, "run", "plugins")
    os.makedirs(d, exist_ok=True)
    dest = os.path.join(d, name)
    got = download(url, dest)
    print(f"    sha256 {got}")
    if expect:
        if got != expect:
            os.remove(dest)
            print(f"    MISMATCH: GitHub says {expect}. Download discarded.")
            return "bad-hash"
        print("    matches the GitHub release digest")
    else:
        print("    (no published digest for this source; hash shown above for your records)")
    for attempt in (1, 2):
        out = adb(["install", "-r", dest], 180)
        if "Success" in out:
            print("    installed")
            return "ok"
        if is_signature_conflict(out):
            print(f"    signature conflict: a {pkg} from another source is installed.\n"
                  f"    Remove it (adb -s {serial()} uninstall {pkg}) and run this again.")
            return "conflict"
        if is_verification_error(out):
            print("    " + verify_help().replace("\n", "\n    "))
            if interactive and attempt == 1:
                try:
                    input("    Press Enter to retry after turning it off (Ctrl+C to skip)... ")
                    continue
                except (EOFError, KeyboardInterrupt):
                    pass
            return "verify"
        print("    install failed: " + out[-300:])
        return "failed"
    return "failed"


def opt(args, name):
    for i, a in enumerate(args):
        if a == name and i + 1 < len(args):
            return args[i + 1]
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return None


def cmd_install(args):
    only = [x.strip() for x in (opt(args, "--only") or "api,boot,float").split(",") if x.strip()]
    bad = [x for x in only if x not in PLUGINS]
    if bad:
        sys.exit(f"unknown plugin(s): {', '.join(bad)} (use api, boot, float)")
    interactive = sys.stdin.isatty() and "--yes" not in args
    dry = "--dry-run" in args
    src, why = detect_source(opt(args, "--source"), input if interactive else None)
    if not src:
        sys.exit(why + ". Is adb connected?")
    print(f"Termux source: {src} ({why}). Plugins must match it.")
    results = {}
    for s in only:
        try:
            results[s] = install_one(s, src, dry, interactive)
        except Exception as e:
            print(f"  {PLUGINS[s][0]}: failed ({type(e).__name__}: {e})")
            results[s] = "failed"
    # an already-installed plugin signed differently from Termux cannot talk to it
    t = parse_signature(adb(["shell", "dumpsys", "package", "com.termux"], 30))
    for s in only:
        pkg = PLUGINS[s][0]
        if results.get(s) == "skipped" and t:
            p = parse_signature(adb(["shell", "dumpsys", "package", pkg], 30))
            if p and p != t:
                print(f"  WARNING {pkg} is signed by a different key than Termux: it will not work.\n"
                      f"    Fix: adb -s {serial()} uninstall {pkg}   then run this again.")
    if "ok" in results.values():
        print("Next: open each new plugin app once from the TV's app list (Termux:Boot must be opened once),\n"
              "and allow Termux:API's permission questions.")
    if "verify" in results.values():
        print("\nRemember: turn \"Verify apps over USB\" back ON in Developer options.")
    return 0 if not any(v in ("failed", "bad-hash", "conflict", "verify") for v in results.values()) else 1


# ---------- on-screen terminal panel ----------

BASHRC = os.path.expanduser("~/.bashrc")
BACKUP = os.path.join(ROOT, "run", "float_prefs.bak")
CREATED = os.path.join(ROOT, "run", "float_prefs.created")


def panel_setup():
    if not installed(FLOAT_PKG):
        print("Termux:Float is not installed: run  python ~/tv-butler/tools/plugins.py --only float")
        return 1
    print(adb(["shell", "appops", "set", FLOAT_PKG, "SYSTEM_ALERT_WINDOW", "allow"]) or "  overlay permission granted")
    wh = parse_wm_size(adb(["shell", "wm", "size"]))
    if not wh:
        print("Could not read the screen size (adb shell wm size).")
        return 1
    geo = float_geometry(*wh)
    print(f"  screen {wh[0]}x{wh[1]} -> panel x={geo['x']} y={geo['y']} w={geo['w']} h={geo['h']} (right 30%)")
    os.makedirs(os.path.join(ROOT, "run"), exist_ok=True)
    old = ""
    try:
        if os.path.exists(FLOAT_PREFS):
            old = open(FLOAT_PREFS, encoding="utf-8").read()
            if not os.path.exists(BACKUP):
                open(BACKUP, "w", encoding="utf-8").write(old)
        elif not os.path.exists(CREATED):
            open(CREATED, "w").write("1")
        os.makedirs(os.path.dirname(FLOAT_PREFS), exist_ok=True)
        open(FLOAT_PREFS, "w", encoding="utf-8").write(set_prefs_xml(old, geo))
        print("  Termux:Float window position saved")
    except OSError as e:
        print(f"  Could not write Termux:Float settings ({e}). Open Termux:Float once, then run this again.\n"
              "  You can still drag and resize the window by hand.")
    import config
    cfg = config.load()
    cfg["panel"] = dict(geo)
    config.save(cfg)
    try:
        old_rc = open(BASHRC, encoding="utf-8").read() if os.path.exists(BASHRC) else ""
        open(BASHRC, "w", encoding="utf-8").write(add_block(old_rc, ROOT))
        print("  ~/.bashrc: panel autorun added (only inside a Termux:Float window)")
    except OSError as e:
        print(f"  could not edit ~/.bashrc: {e}")
        return 1
    print("Open Termux:Float (or its notification > New window): the live butler log appears on the right.")
    return 0


def panel_undo():
    try:
        if os.path.exists(BASHRC):
            txt = open(BASHRC, encoding="utf-8").read()
            new = strip_block(txt)
            if new != txt:
                open(BASHRC, "w", encoding="utf-8").write(new)
                print("  ~/.bashrc: panel block removed")
    except OSError as e:
        print(f"  could not edit ~/.bashrc: {e}")
    try:
        if os.path.exists(BACKUP):
            shutil.copyfile(BACKUP, FLOAT_PREFS)
            os.remove(BACKUP)
            print("  Termux:Float settings restored")
        elif os.path.exists(CREATED):
            if os.path.exists(FLOAT_PREFS):
                os.remove(FLOAT_PREFS)
            print("  Termux:Float settings file removed (we had created it)")
        if os.path.exists(CREATED):
            os.remove(CREATED)
    except OSError as e:
        print(f"  could not restore Termux:Float settings ({e})")
    if installed(FLOAT_PKG):
        adb(["shell", "appops", "set", FLOAT_PKG, "SYSTEM_ALERT_WINDOW", "default"])
        print("  overlay permission reset to default")
    return 0


def main(argv):
    if argv[:1] == ["panel"]:
        return panel_undo() if "--undo" in argv else panel_setup()
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0
    return cmd_install(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

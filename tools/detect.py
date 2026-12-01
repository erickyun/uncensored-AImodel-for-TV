#!/usr/bin/env python
"""Device report for TV Butler: what kind of TV box is this?

Run inside Termux on the box:
    python ~/tv-butler/tools/detect.py            # human summary
    python ~/tv-butler/tools/detect.py --json     # machine-readable (used by install.sh)

Reads CPU, RAM, storage, Android version, launcher, live TV app, installed TV apps,
HDMI-CEC and text-to-speech engines. Uses local adb for the Android parts.
"""
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "butler"))
from config import SMARTTUBE_APPS, YOUTUBE_APPS  # noqa: E402

# ARM "CPU part" ids -> (name, speed factor vs Cortex-A55, has dot-product instructions)
CPU_PARTS = {
    "0xd03": ("Cortex-A53", 0.75, False), "0xd04": ("Cortex-A35", 0.6, False),
    "0xd05": ("Cortex-A55", 1.0, True), "0xd07": ("Cortex-A57", 1.1, False),
    "0xd08": ("Cortex-A72", 1.6, False), "0xd09": ("Cortex-A73", 1.6, False),
    "0xd0a": ("Cortex-A75", 2.0, True), "0xd0b": ("Cortex-A76", 2.6, True),
    "0xd0d": ("Cortex-A77", 2.8, True), "0xd41": ("Cortex-A78", 3.0, True),
    "0xd46": ("Cortex-A510", 1.2, True), "0xd47": ("Cortex-A710", 3.2, True),
    "0xd4d": ("Cortex-A715", 3.4, True), "0xd80": ("Cortex-A520", 1.3, True),
}
LIVE_TV_APPS = ["com.ug.eon.android.tv", "com.google.android.tv", "com.android.tv",
                "com.google.android.apps.tv.launcherx"]
TAB_LAUNCHERS = {"com.ug.eon.android.tv": 5}  # launcher -> steps from "Home" tab to "Apps" tab
TTS_ENGINES = ["com.google.android.tts", "com.svox.pico", "com.samsung.SMT", "com.amazon.tts"]
NAMES = {"com.google.android.youtube.tv": "YouTube", "com.netflix.ninja": "Netflix", "com.phlox.tvwebbrowser": "TV Bro",
         "com.termux": "Termux", "com.wbd.stream": "HBO Max", "com.megogo.application": "Megogo",
         "tv.twitch.android.app": "Twitch", "com.amazon.amazonvideo.livingroom": "Prime Video",
         "com.disney.disneyplus": "Disney+", "com.spotify.tv.android": "Spotify", "org.xbmc.kodi": "Kodi",
         "org.videolan.vlc": "VLC", "com.plexapp.android": "Plex", "com.ug.eon.android.tv": "EON TV",
         "com.skyshowtime.skyshowtime.google": "SkyShowtime", "se.mtg.freetv.nova_bg": "Nova Play",
         "com.davincikids.tv": "DaVinci Kids", **{p: "SmartTube" for p in SMARTTUBE_APPS}}
SKIP = {"com", "org", "tv", "android", "app", "application", "google", "mobile", "client", "androidtv", "atv", "se", "ru"}


def app_name(pkg):
    if pkg in NAMES:
        return NAMES[pkg]
    words = [w for w in pkg.split(".") if w.lower() not in SKIP]
    return (words[0] if words else pkg.split(".")[-1]).replace("_", " ").title()


def run(cmd, timeout=20):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return (out.stdout + out.stderr).strip()
    except Exception as e:
        return f"ERR {e!r}"


def adb_serial():
    """Find how this box reaches itself over adb (127.0.0.1:5555 or emulator-5554)."""
    if not shutil.which("adb"):
        return ""
    run(["adb", "start-server"], 30)
    run(["adb", "connect", "127.0.0.1:5555"], 15)
    devs = [l.split()[0] for l in run(["adb", "devices"]).splitlines()[1:] if l.strip().endswith("device")]
    for pref in ("127.0.0.1:5555", "emulator-5554", "localhost:5555"):
        if pref in devs:
            return pref
    return devs[0] if devs else ""


def adb_sh(serial, cmd, timeout=20):
    if not serial:
        return ""
    return run(["adb", "-s", serial, "shell", cmd], timeout)


def cpu_info():
    txt = open("/proc/cpuinfo").read() if os.path.exists("/proc/cpuinfo") else ""
    parts = re.findall(r"CPU part\s*:\s*(0x[0-9a-f]+)", txt)
    cores = len(re.findall(r"^processor\s*:", txt, re.M)) or os.cpu_count() or 1
    feats = set((re.search(r"Features\s*:\s*(.*)", txt) or [None, ""])[1].split())
    hw = (re.search(r"Hardware\s*:\s*(.*)", txt) or [None, ""])[1].strip()
    names = [CPU_PARTS.get(p, (p, 1.0, False)) for p in parts] or [("unknown", 1.0, False)]
    # big.LITTLE: speed is set by the cores llama.cpp will mostly use; take the average
    factor = sum(n[1] for n in names) / len(names)
    dotprod = all(n[2] for n in names) or "asimddp" in feats
    freqs = []
    for i in range(cores):
        try:
            freqs.append(int(open(f"/sys/devices/system/cpu/cpu{i}/cpufreq/cpuinfo_max_freq").read()) / 1e6)
        except Exception:
            pass
    return {"cores": cores, "parts": sorted(set(n[0] for n in names)), "speed_factor": round(factor, 2),
            "dotprod": bool(dotprod), "max_ghz": round(max(freqs), 2) if freqs else None, "hardware": hw}


def mem():
    info = {}
    for line in open("/proc/meminfo"):
        k, v = line.split(":", 1)
        info[k] = int(v.split()[0]) / 1024 / 1024  # GB
    return {"total_gb": round(info.get("MemTotal", 0), 2), "available_gb": round(info.get("MemAvailable", 0), 2)}


def lan_ip(serial):
    try:  # no packet is sent; only picks the outgoing interface
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        if not ip.startswith("127."):
            return ip
    except Exception:
        pass
    out = adb_sh(serial, "ip -4 addr")
    ips = [i for i in re.findall(r"inet (\d+\.\d+\.\d+\.\d+)", out) if not i.startswith("127.")]
    return ips[0] if ips else ""


def detect():
    serial = adb_serial()
    machine = platform.machine()
    bits = 64 if machine in ("aarch64", "arm64", "x86_64") else 32
    home = os.path.expanduser("~")
    d = {
        "machine": machine, "bits": bits,
        "abi": adb_sh(serial, "getprop ro.product.cpu.abi"),
        "android": adb_sh(serial, "getprop ro.build.version.release"),
        "model": adb_sh(serial, "getprop ro.product.model"),
        "brand": adb_sh(serial, "getprop ro.product.brand"),
        "cpu": cpu_info(), "mem": mem(),
        "storage_free_gb": round(shutil.disk_usage(home).free / 1024 ** 3, 1),
        "adb_serial": serial, "ip": lan_ip(serial),
    }
    launcher = re.search(r"packageName=([\w.]+)", adb_sh(
        serial, "cmd package resolve-activity -a android.intent.action.MAIN -c android.intent.category.HOME"))
    d["launcher"] = launcher.group(1) if launcher else ""
    apps = sorted(set(re.findall(r"packageName=([\w.]+)", adb_sh(
        serial, "cmd package query-activities -a android.intent.action.MAIN -c android.intent.category.LEANBACK_LAUNCHER"))))
    d["tv_apps"] = apps
    d["channels_app"] = next((a for a in LIVE_TV_APPS if a in apps), "")
    d["home_apps_tab_steps"] = TAB_LAUNCHERS.get(d["launcher"], 0)
    yt = [p for p in YOUTUBE_APPS if p in apps]  # official YouTube or any SmartTube build
    d["youtube"] = bool(yt)
    d["youtube_app"] = yt[0] if yt else ""
    d["browser_tvbro"] = "com.phlox.tvwebbrowser" in apps
    d["cec"] = "mHdmiControlEnabled: true" in adb_sh(serial, "dumpsys hdmi_control | grep mHdmiControlEnabled")
    # Voice: check installed packages, not the TTS service itself (a running butler keeps it busy)
    pkgs = adb_sh(serial, "pm list packages")
    d["termux_api"] = "package:com.termux.api" in pkgs
    d["termux_boot"] = "package:com.termux.boot" in pkgs
    d["tts_engines"] = [e for e in TTS_ENGINES if "package:" + e in pkgs]
    return d


def summary(d):
    c, m = d["cpu"], d["mem"]
    lines = [
        f"Box:       {d['brand']} {d['model']}, Android {d['android']}",
        f"CPU:       {c['cores']} x {', '.join(c['parts'])}" + (f" @ {c['max_ghz']} GHz" if c["max_ghz"] else "")
        + f", {d['bits']}-bit userland ({d['machine']}), dot-product: {'yes' if c['dotprod'] else 'no'}",
        f"Memory:    {m['total_gb']} GB total, {m['available_gb']} GB free now",
        f"Storage:   {d['storage_free_gb']} GB free",
        f"Network:   http://{d['ip'] or '?'}:8099  (the address for your phone)",
        f"adb:       {d['adb_serial'] or 'NOT CONNECTED (allow debugging on the TV screen)'}",
        f"Launcher:  {d['launcher'] or '?'}" + (f" (tabs: Apps is +{d['home_apps_tab_steps']})" if d["home_apps_tab_steps"] else ""),
        f"Live TV:   {d['channels_app'] or 'none found'}",
        f"YouTube:   {app_name(d['youtube_app']) + ' (' + d['youtube_app'] + ')' if d.get('youtube_app') else 'yes' if d['youtube'] else 'NO'}   TV Bro browser: {'yes' if d['browser_tvbro'] else 'no'}",
        f"HDMI-CEC:  {'on' if d['cec'] else 'off or unknown'}",
        f"Voice:     " + ("Termux:API + " + ", ".join(d["tts_engines"]) if d["termux_api"] and d["tts_engines"]
                        else "NO: install Termux:API from the same source as Termux" if not d["termux_api"]
                        else "NO text-to-speech engine (install Google Speech Services)"),
        f"Autostart: {'Termux:Boot installed' if d['termux_boot'] else 'NO: install Termux:Boot (same source as Termux)'}",
        f"TV apps:   {len(d['tv_apps'])}: {', '.join(app_name(a) for a in d['tv_apps'])}",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    data = detect()
    if "--json" in sys.argv:
        print(json.dumps(data, indent=2))
    else:
        print(summary(data))

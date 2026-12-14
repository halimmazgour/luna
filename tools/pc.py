"""Tools that act on the PC. Only tools that delete something use confirm=True."""

import difflib
import json
import os
import platform
import shutil
import subprocess
import webbrowser
from functools import lru_cache

from registry import tool

# Common short names people say -> the name Windows uses.
ALIASES = {
    "calc": "calculator", "code": "visual studio code", "vscode": "visual studio code", "vs code": "visual studio code",
    "chrome": "google chrome", "explorer": "file explorer", "files": "file explorer", "cmd": "command prompt",
    "settings": "settings", "word": "word", "excel": "excel", "paint": "paint", "store": "microsoft store",
}


def _normalize_url(url: str) -> str:
    return url if url.startswith(("http://", "https://")) else "https://" + url


@tool(action=True)
def open_website(url: str) -> str:
    """Open a website in the user's default browser.

    Args:
        url: Full URL, e.g. "https://www.youtube.com".
    """
    url = _normalize_url(url)
    webbrowser.open(url)
    return f"Opened {url}"


@lru_cache(maxsize=1)
def installed_apps() -> dict[str, str]:
    """Every app in the Start menu (desktop and Store apps): {name: AppID}. Cached for the session."""
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
        capture_output=True, text=True, encoding="utf-8", timeout=30, creationflags=subprocess.CREATE_NO_WINDOW,
    ).stdout
    items = json.loads(out or "[]")
    items = [items] if isinstance(items, dict) else items
    return {a["Name"]: a["AppID"] for a in items if not a["AppID"].startswith(("http://", "https://"))}


def _score(query: str, name: str) -> float:
    """How well a (possibly misspelled) query matches an app name, 0..1."""
    name = name.lower()
    if query == name:
        return 1.0
    if len(query) >= 3 and name.startswith(query):
        return 0.95
    words = name.replace("-", " ").split()
    if query in words:
        return 0.9

    def typo(a: str, b: str) -> float:
        # Similar spelling AND about the same length: "spotfy"~"spotify", but not "photoshop"~"photos".
        return difflib.SequenceMatcher(None, a, b).ratio() if abs(len(a) - len(b)) <= 2 else 0.0

    return max(typo(query, name), max((typo(query, w) * 0.95 for w in words), default=0))


def find_app(name: str) -> tuple[str, str]:
    """Return (app_name, app_id) for the best match, or raise LookupError with suggestions."""
    query = " ".join(name.lower().replace(".exe", "").split())
    query = ALIASES.get(query, query)
    ranked = sorted(((_score(query, n), n) for n in installed_apps()), reverse=True)
    if ranked and ranked[0][0] >= 0.75:
        best = ranked[0][1]
        return best, installed_apps()[best]
    close = ", ".join(n for s, n in ranked[:3] if s >= 0.4)
    raise LookupError(f"No installed app matches '{name}'." + (f" Closest: {close}." if close else ""))


@tool(action=True)
def open_app(name: str) -> str:
    """Open an installed Windows app, e.g. "spotify", "notepad", "calculator", "vs code", "steam".
    Typos are fine: the closest installed app is found automatically.

    Args:
        name: The app's name as the user said it.
    """
    app, app_id = find_app(name)
    # The Start menu's own launcher: works for normal and Microsoft Store apps alike.
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"])
    return f"Opened {app}." if app.lower() == name.lower() else f"Opened {app} (closest match for '{name}')."


@tool
def system_info() -> str:
    """Get info about this PC: OS, CPU, RAM (memory) total and in use, free disk space on the system drive."""
    import ctypes

    class MemoryStatus(ctypes.Structure):  # Windows' GlobalMemoryStatusEx
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                    ("free", ctypes.c_ulonglong)] + [(f"x{i}", ctypes.c_ulonglong) for i in range(5)]

    mem = MemoryStatus(length=ctypes.sizeof(MemoryStatus))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
    drive = os.environ.get("SystemDrive", "C:") + "\\"
    total, _, free = shutil.disk_usage(drive)
    return (f"{platform.system()} {platform.release()} ({platform.version()}), "
            f"{os.cpu_count()} CPU threads, RAM {mem.total / 2**30:.1f} GB total, {mem.free / 2**30:.1f} GB free "
            f"({mem.load}% in use), disk {free / 1e9:.1f} GB free of {total / 1e9:.1f} GB on {drive}")

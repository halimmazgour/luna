"""Reminders and timers, saved to data/reminders.json.

A background thread (started by main.py) checks every few seconds and fires due reminders
as a Windows notification plus a message in the chat. Reminders only fire while Luna is
running; any that came due while she was closed fire as soon as she starts again.
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timedelta
from typing import Callable

import config
from registry import tool

REMINDERS_FILE = config.DATA_DIR / "reminders.json"
_lock = threading.Lock()


# ---- storage ----------------------------------------------------------------

def _load() -> list[dict]:
    if REMINDERS_FILE.exists():
        return json.loads(REMINDERS_FILE.read_text(encoding="utf-8"))
    return []


def _save(items: list[dict]) -> None:
    REMINDERS_FILE.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def _add(text: str, due: datetime, kind: str) -> dict:
    with _lock:
        items = _load()
        item = {"id": max((r["id"] for r in items), default=0) + 1, "text": text, "kind": kind,
                "due": due.isoformat(timespec="seconds"), "created": datetime.now().isoformat(timespec="seconds")}
        items.append(item)
        _save(items)
    return item


def _when(due: datetime) -> str:
    """Friendly time, e.g. '18:30 today', '09:00 tomorrow', 'Fri 19 Dec at 10:00'."""
    today = datetime.now().date()
    if due.date() == today:
        return f"{due:%H:%M} today"
    if due.date() == today + timedelta(days=1):
        return f"{due:%H:%M} tomorrow"
    return f"{due:%a %d %b} at {due:%H:%M}"


# ---- time parsing (done here, not by the model, so it's always right) ---------

def parse_at(at: str, now: datetime | None = None) -> datetime:
    """Understands "18:30", "6:30pm", "6pm", "tomorrow 9:00", "2026-12-20 10:00"."""
    now = now or datetime.now()
    text = at.strip().lower()
    day = now.date()
    if text.startswith("tomorrow"):
        day, text = day + timedelta(days=1), text.removeprefix("tomorrow")
    elif text.startswith("today"):
        text = text.removeprefix("today")
    text = re.sub(r"^\s*(at\s+)?", "", text).strip()

    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})[ t](\d{1,2}):(\d{2})", text)
    if m:
        return datetime.fromisoformat(f"{m[1]} {int(m[2]):02d}:{m[3]}")

    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", text)
    if not m:
        raise ValueError(f"Couldn't understand the time '{at}'. Use e.g. '18:30', '6pm' or 'tomorrow 9:00'.")
    hour, minute, ampm = int(m[1]), int(m[2] or 0), m[3]
    if ampm == "pm" and hour < 12:
        hour += 12
    if ampm == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        raise ValueError(f"'{at}' isn't a valid time.")
    due = datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute)
    if due <= now and not at.strip().lower().startswith(("today", "tomorrow")):
        due += timedelta(days=1)  # "at 8:00" when it's already 9:00 means tomorrow
    return due


# ---- tools ------------------------------------------------------------------

@tool(action=True)
def set_reminder(text: str, minutes: int = 0, hours: int = 0, at: str = "") -> str:
    """Set a reminder. Give EITHER a delay (minutes and/or hours from now) OR a clock time in `at`.

    Args:
        text: What to remind the user about, e.g. "call mom" or "study for the exam".
        minutes: Remind in this many minutes from now.
        hours: Remind in this many hours from now.
        at: A clock time instead of a delay, e.g. "18:30", "6pm", "tomorrow 9:00", "2026-12-20 10:00".
    """
    if at:
        due = parse_at(at)
    elif minutes or hours:
        due = datetime.now() + timedelta(minutes=int(minutes), hours=int(hours))
    else:
        raise ValueError("Say when: give minutes/hours from now, or a time in `at`.")
    if due <= datetime.now():
        raise ValueError("That time is in the past.")
    item = _add(text, due, "reminder")
    return f"Reminder #{item['id']} set for {_when(due)}: {text}"


@tool(action=True)
def set_timer(minutes: int = 0, seconds: int = 0, label: str = "") -> str:
    """Start a countdown timer, e.g. 10 minutes for tea.

    Args:
        minutes: Timer length in minutes.
        seconds: Extra seconds (or the whole length for short timers).
        label: Optional name, e.g. "pasta".
    """
    total = int(minutes) * 60 + int(seconds)
    if total <= 0:
        raise ValueError("The timer needs a length, e.g. minutes=10.")
    due = datetime.now() + timedelta(seconds=total)
    length = " ".join(p for p in (f"{minutes} min" if minutes else "", f"{seconds} s" if seconds else "") if p)
    item = _add(f"Time's up: {label or length} timer", due, "timer")
    return f"Timer #{item['id']} started: done at {due:%H:%M:%S}."


@tool
def list_reminders() -> str:
    """List all upcoming reminders and timers with their ids."""
    items = sorted(_load(), key=lambda r: r["due"])
    if not items:
        return "No reminders or timers set."
    return "\n".join(f"#{r['id']} {r['kind']} at {_when(datetime.fromisoformat(r['due']))}: {r['text']}" for r in items)


def _describe_cancel(args: dict) -> str:
    item = next((r for r in _load() if r["id"] == args["reminder_id"]), None)
    if item is None:
        raise LookupError(f"No reminder with id {args['reminder_id']}.")
    return f'delete {item["kind"]} #{item["id"]} ({_when(datetime.fromisoformat(item["due"]))}): "{item["text"]}"'


@tool(confirm=True, describe=_describe_cancel, action=True)
def cancel_reminder(reminder_id: int) -> str:
    """Cancel (delete) a reminder or timer by its id. Use list_reminders first to see ids.

    Args:
        reminder_id: The id of the reminder or timer to cancel.
    """
    with _lock:
        items = _load()
        kept = [r for r in items if r["id"] != reminder_id]
        if len(kept) == len(items):
            return f"No reminder with id {reminder_id}."
        _save(kept)
    return f"Cancelled #{reminder_id}."


# ---- background checker -----------------------------------------------------

def pop_due(now: datetime | None = None) -> list[dict]:
    """Remove and return every reminder whose time has come."""
    now = now or datetime.now()
    with _lock:
        items = _load()
        due = [r for r in items if datetime.fromisoformat(r["due"]) <= now]
        if due:
            _save([r for r in items if r not in due])
    return sorted(due, key=lambda r: r["due"])


def start_checker(on_due: Callable[[dict, bool], None], every_seconds: float = 2) -> threading.Thread:
    """Fire reminders in the background. on_due(reminder, missed) - missed=True if it came due while Luna was off."""
    def loop():
        first = True
        while True:
            for r in pop_due():
                late = datetime.now() - datetime.fromisoformat(r["due"]) > timedelta(minutes=1)
                on_due(r, first and late)
            first = False
            time.sleep(every_seconds)

    thread = threading.Thread(target=loop, daemon=True, name="reminders")
    thread.start()
    return thread

"""Run Luna in the terminal:  python main.py"""

from __future__ import annotations

import os

from datetime import datetime

import httpx
import ollama
from winotify import Notification, audio

import config
from brain import Brain
from registry import load_tools
from tools.memory import memory_summary
from tools.reminders import list_reminders, start_checker

# Simple ANSI colours (work in Windows Terminal and modern PowerShell).
CYAN, MAGENTA, GREY, YELLOW, RED, RESET = "\033[96m", "\033[95m", "\033[90m", "\033[93m", "\033[91m", "\033[0m"
os.system("")  # enables ANSI colours in older Windows consoles

HELP = """Commands:
  !<message>  send straight to Gemini (heavy tasks), e.g. !plan my study week
  /tools      list the tools
  /reminders  list upcoming reminders and timers
  /reset      start a fresh conversation
  /help       show this help
  /quit       exit"""


def ask_permission(action: str) -> bool:
    print(f"{YELLOW}  ? {config.ASSISTANT_NAME} wants to {action}{RESET}")
    return input(f"{YELLOW}    Allow? [y/N] {RESET}").strip().lower() in ("y", "yes")


def show_tool_call(name: str, args: dict) -> None:
    if name == "ask_gemini":
        print(f"{GREY}  > handing this to Gemini...{RESET}")
        return
    shown = ", ".join(f"{k}={v!r}" for k, v in args.items())
    print(f"{GREY}  > {name}({shown}){RESET}")


def on_reminder(reminder: dict, missed: bool) -> None:
    """Called from the background checker when a reminder or timer is due."""
    title = f"{config.ASSISTANT_NAME}: {'Timer' if reminder['kind'] == 'timer' else 'Reminder'}"
    text = reminder["text"]
    if missed:
        text += f" (was due {datetime.fromisoformat(reminder['due']):%H:%M %d %b}, while I was off)"
    try:
        toast = Notification(app_id=config.ASSISTANT_NAME, title=title, msg=text, duration="long")
        toast.set_audio(getattr(audio, "Reminder", audio.Default), loop=False)
        toast.show()
    except Exception:
        print("\a", end="")  # notification failed: at least beep
    # Print above the prompt, then redraw it so you can keep typing.
    print(f"\r{YELLOW}  >>> {title}: {text}{RESET}\nYou: ", end="", flush=True)


def build_system_prompt() -> str:
    memories = memory_summary()
    if memories:
        return f"{config.SYSTEM_PROMPT}\n\nWhat you remember about the user:\n{memories}"
    return config.SYSTEM_PROMPT


def new_brain(tools) -> Brain:
    return Brain(tools, build_system_prompt(), ask_permission, show_tool_call)


def main() -> None:
    tools = load_tools()
    brain = new_brain(tools)
    gemini_status = config.GEMINI_MODEL if config.GEMINI_API_KEY else "off (no key in .env)"
    print(f"{CYAN}{config.ASSISTANT_NAME} online. Local: {config.LOCAL_MODEL} | Heavy: {gemini_status} | "
          f"{len(tools)} tools. Type /help for commands.{RESET}\n")
    start_checker(on_reminder)

    while True:
        try:
            user = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print(f"\n{CYAN}{config.ASSISTANT_NAME}: Goodbye.{RESET}")
            return
        if not user:
            continue

        cmd = user.lower()
        if cmd in ("/quit", "/exit"):
            print(f"{CYAN}{config.ASSISTANT_NAME}: Goodbye.{RESET}")
            return
        if cmd == "/help":
            print(HELP)
            continue
        if cmd == "/tools":
            for t in tools.values():
                flag = " (asks first)" if t.confirm else ""
                print(f"  {t.name}{flag}: {t.description.splitlines()[0]}")
            if config.GEMINI_API_KEY:
                print("  ask_gemini: hands heavy tasks to Gemini")
            continue
        if cmd == "/reminders":
            print(list_reminders())
            continue
        if cmd == "/reset":
            brain = new_brain(tools)
            print(f"{GREY}  (conversation cleared){RESET}")
            continue

        try:
            reply = brain.ask(user)
        except KeyboardInterrupt:
            print(f"\n{GREY}  (interrupted){RESET}")
            continue
        except (ConnectionError, httpx.ConnectError):
            print(f"{RED}  Can't reach Ollama. Is it running? Start the Ollama app, or run `ollama serve`.{RESET}")
            continue
        except ollama.ResponseError as e:
            hint = f" Run `ollama pull {config.LOCAL_MODEL}` first." if e.status_code == 404 else ""
            print(f"{RED}  Ollama error: {e.error}.{hint}{RESET}")
            continue

        if reply.note:
            print(f"{GREY}  ({reply.note}){RESET}")
        colour, tag = (MAGENTA, " [Gemini]") if reply.source == "gemini" else (CYAN, "")
        print(f"{colour}{config.ASSISTANT_NAME}{tag}: {reply.text}{RESET}\n")


if __name__ == "__main__":
    main()

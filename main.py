"""Run Luna in the terminal:  python main.py"""

from __future__ import annotations

import os
import queue
import re
import sys
import threading
import time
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
CYAN, MAGENTA, GREY, YELLOW, RED, GREEN, RESET = ("\033[96m", "\033[95m", "\033[90m", "\033[93m", "\033[91m",
                                                  "\033[92m", "\033[0m")
os.system("")  # enables ANSI colours in older Windows consoles

HELP = """Commands:
  !<message>  send straight to Gemini (heavy tasks), e.g. !plan my study week
  /tools      list the tools
  /reminders  list upcoming reminders and timers
  /voice      turn voice on/off (hold Left Ctrl to talk)
  /mics       list microphones (set MIC in config.py to pick one)
  /reset      start a fresh conversation
  /help       show this help
  /quit       exit"""

# Everything you say or type lands in this queue as (kind, text): kind is "typed", "voice" or "eof".
inbox: queue.Queue[tuple[str, str]] = queue.Queue()
mouth = None   # voice.Mouth once loaded
ptt = None     # voice.PushToTalk while voice is on
PROMPT = "You: "


def read_keyboard() -> None:
    for line in sys.stdin:
        inbox.put(("typed", line.strip().lstrip("﻿")))  # ﻿: invisible marker some shells add
    inbox.put(("eof", ""))


def next_message() -> tuple[str, str]:
    while True:  # short timeouts keep Ctrl+C working on Windows
        try:
            return inbox.get(timeout=0.2)
        except queue.Empty:
            pass


def say(text: str) -> None:
    if mouth:
        threading.Thread(target=mouth.say, args=(text,), daemon=True).start()


def ask_permission(action: str) -> bool:
    print(f"{YELLOW}  ? {config.ASSISTANT_NAME} wants to {action}{RESET}")
    print(f"{YELLOW}    Allow? [y/N] {RESET}", end="", flush=True)
    kind, answer = next_message()
    if kind == "voice":
        print(answer)
    return answer.strip(" .!").lower() in ("y", "yes", "yeah", "yep", "sure", "ok", "okay", "go ahead", "do it")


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
    if config.SPEAK_REPLIES != "never":
        say(("Reminder: " if reminder["kind"] == "reminder" else "") + reminder["text"])
    # Print above the prompt, then redraw it so you can keep typing.
    print(f"\r{YELLOW}  >>> {title}: {text}{RESET}\n{PROMPT}", end="", flush=True)


def voice_status(text: str) -> None:
    print(f"\r{GREY}  ({text}){RESET}  ", end="", flush=True)


def start_voice() -> None:
    """Load the voice and start listening for the push-to-talk key. Typing keeps working if this fails."""
    global mouth, ptt
    try:
        import voice
        if mouth is None:
            mouth = voice.Mouth()
        ptt = voice.PushToTalk(on_text=lambda t: inbox.put(("voice", t)), on_status=voice_status, mouth=mouth)
        key = "Left Ctrl" if config.PUSH_TO_TALK_KEY == "ctrl_l" else config.PUSH_TO_TALK_KEY
        print(f"{GREY}  Voice on: hold {key} to talk (mic: {ptt.mic_name}).{RESET}")
    except Exception as e:  # no mic, missing model files...
        ptt = None
        print(f"{YELLOW}  Voice is off: {e}{RESET}")


def stop_voice() -> None:
    global ptt
    if ptt:
        ptt.close()
        ptt = None
    if mouth:
        mouth.stop()
    print(f"{GREY}  Voice off. Type /voice to turn it back on.{RESET}")


def show_mics() -> None:
    import voice
    mics = voice.list_mics()
    in_use = ptt.recorder.device if ptt else None
    for i, name in mics:
        print(f"  {name}{'   <- in use' if i == in_use else ''}")
    if not mics:
        print("  No microphones connected.")


GREETING_WORDS = {"hey", "hi", "hello", "yo", "ok", "okay", "luna", config.ASSISTANT_NAME.lower()}


def is_greeting(text: str) -> bool:
    """'Hey Luna', 'Luna?', 'Hi', 'Okay Luna'... with nothing else in it."""
    words = re.findall(r"[a-z]+", text.lower())
    called = {"luna", config.ASSISTANT_NAME.lower(), "hey", "hi", "hello", "yo"}  # a bare "okay" isn't a greeting
    return 0 < len(words) <= 3 and all(w in GREETING_WORDS for w in words) and bool(called & set(words))


def build_system_prompt() -> str:
    memories = memory_summary()
    prompt = config.SYSTEM_PROMPT + f"\nToday is {datetime.now():%A %d %B %Y}."
    if config.VOICE_ENABLED:
        prompt += ("\nSome messages are spoken and transcribed, so they may contain small mistakes: "
                   "guess the intended words. Spoken replies are read aloud, so keep those short and plain.")
    if memories:
        prompt += f"\n\nWhat you remember about the user:\n{memories}"
    return prompt


def warm_up(brain: Brain) -> None:
    started = time.time()
    try:
        brain.warm_up()
    except Exception:
        return  # Ollama not running: the real message will show the error
    print(f"\r{GREEN}  {config.ASSISTANT_NAME} is ready ({time.time() - started:.0f}s).{RESET}\n{PROMPT}",
          end="", flush=True)
    if mouth and config.SPEAK_REPLIES != "never":
        say("Ready, sir.")


def goodbye(brain: Brain) -> None:
    print(f"\n{CYAN}{config.ASSISTANT_NAME}: Goodbye.{RESET}")
    try:
        brain.unload()  # give the GPU memory back
    except Exception:
        pass


def new_brain(tools) -> Brain:
    return Brain(tools, build_system_prompt(), ask_permission, show_tool_call)


def main() -> None:
    tools = load_tools()
    brain = new_brain(tools)
    gemini_status = config.GEMINI_MODEL if config.GEMINI_API_KEY else "off (no key in .env)"
    print(f"{CYAN}{config.ASSISTANT_NAME} online. Local: {config.LOCAL_MODEL} | Heavy: {gemini_status} | "
          f"{len(tools)} tools. Type /help for commands.{RESET}")
    if config.VOICE_ENABLED:
        start_voice()
    print()
    start_checker(on_reminder)
    threading.Thread(target=read_keyboard, daemon=True).start()
    print(f"{GREY}  Warming up the model... (messages sent now wait until it's ready){RESET}")
    threading.Thread(target=warm_up, args=(brain,), daemon=True).start()

    while True:
        print(PROMPT, end="", flush=True)
        try:
            kind, user = next_message()
        except KeyboardInterrupt:
            kind, user = "eof", ""
        if kind == "eof":
            goodbye(brain)
            return
        if kind == "voice":
            print(f"\r{PROMPT}{user}   {GREY}(spoken){RESET}")
        if not user:
            continue

        cmd = user.lower()
        if cmd in ("/quit", "/exit"):
            goodbye(brain)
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
        if cmd == "/voice":
            stop_voice() if ptt else start_voice()
            continue
        if cmd == "/mics":
            show_mics()
            continue
        if cmd == "/reset":
            brain = new_brain(tools)
            print(f"{GREY}  (conversation cleared){RESET}")
            continue

        if is_greeting(user):
            print(f"{CYAN}{config.ASSISTANT_NAME}: {config.GREETING_REPLY}{RESET}\n")
            if config.SPEAK_REPLIES == "always" or (config.SPEAK_REPLIES == "voice" and kind == "voice"):
                say(config.GREETING_REPLY)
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
        if config.SPEAK_REPLIES == "always" or (config.SPEAK_REPLIES == "voice" and kind == "voice"):
            say(reply.text)


if __name__ == "__main__":
    main()

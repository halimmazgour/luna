"""Settings you might want to tweak."""

import os
from pathlib import Path

ROOT = Path(__file__).parent


def _load_env(path: Path) -> None:
    """Read KEY=value lines from .env into environment variables (keeps secrets out of the code)."""
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.strip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env(ROOT / ".env")

# --- Local brain (Ollama): free, private, handles everything by default ---
LOCAL_MODEL = "qwen3:4b-instruct"  # fits a 6 GB GPU, ~2x faster. "qwen3:8b" is a bit smarter but slower.
# Don't use plain "qwen3:4b": it's the thinking-only version and writes its reasoning into replies.
LOCAL_THINK = False             # True = smarter but much slower replies
OLLAMA_HOST = "http://localhost:11434"

# --- Heavy brain (Gemini free tier): only for big tasks ---
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = "gemini-3.5-flash-lite"   # free tier: 15 requests/min, 500/day
GEMINI_WEB_SEARCH = True        # let Gemini use the free DuckDuckGo web_search tool (max 3 searches per answer)
GEMINI_CONTEXT_TURNS = 3        # how many recent exchanges Gemini sees (0 = only the task)

MAX_TOOL_ROUNDS = 15            # safety cap on tool calls per message

ASSISTANT_NAME = "Luna"
DATA_DIR = ROOT / "data"        # memory and other saved state live here
DATA_DIR.mkdir(exist_ok=True)

# ---- Voice (all local) ----
VOICE_ENABLED = True            # hold the push-to-talk key to speak to Luna
PUSH_TO_TALK_KEY = "ctrl_l"     # Left Ctrl. Others: "alt_r", "f8", "caps_lock" ... (pynput key names)
MIC = ""                        # "" = automatic, or part of a mic's name, e.g. "EarFun" (type /mics to list)
SPEAK_REPLIES = "voice"         # "voice" = answer out loud when you spoke, "always", or "never"
WHISPER_MODEL = "small"         # speech-to-text: "base" is faster, "medium" more accurate
WHISPER_LANGUAGE = "en"         # language you speak in; "" = auto-detect (less reliable on short phrases)
WHISPER_HINTS = "Luna, Benguerir, Casablanca, Marrakesh, Rabat, Spotify"  # names it should spell right
WHISPER_CONTEXT = ("Commands to a voice assistant, e.g. set a two second timer, set a timer for 5 minutes, "
                   "remind me at 6pm, open Spotify, set up my workspace, what's the weather?")  # helps it guess
PIPER_VOICE = "en_US-hfc_female-medium"  # or "en_US-amy-medium"; files live in models/piper
MODELS_DIR = ROOT / "models"

# Workspaces: say "set up my workspace" (or "set up study") and Luna opens these apps. Add your own.
WORKSPACES = {
    "work": ["Claude", "Brave", "Spotify"],
    "gaming": ["Steam", "Discord"],
}

KEEP_ALIVE = -1  # keep the model loaded while Luna runs (-1 = forever; freed when you /quit). e.g. "10m" to unload after idle

CONFIRMATIONS = ["Okay sir.", "Done.", "Sure thing.", "Right away."]  # how Luna confirms actions
GREETING_REPLY = "Yes sir, how can I help you?"  # instant answer when you just say "Hey Luna", "Luna", "Hi"...

SYSTEM_PROMPT = f"""You are {ASSISTANT_NAME}, a female personal assistant running on the user's Windows PC.
You talk with the user in a terminal. Be concise, warm and a little witty, like a capable butler.
Use your tools to act on the user's computer instead of guessing. For weather, use get_weather. For anything else current (news, sports, prices, recent events) or any fact you are not sure of, use ask_gemini: don't answer those from memory.
For heavy tasks (long explanations, planning, writing, coding, research), use ask_gemini. Never refuse those: hand them to ask_gemini.
If ask_gemini is unavailable, use web_search once, then answer from what it found: if any result contains the answer, give it (with the year).
When you learn something lasting about the user (name, preferences, routines, projects), save it with the remember tool.
When the user tells you how to behave from now on ("next time...", "always...", "stop..."), call remember to save it before you reply, then follow it for the rest of the conversation. Never claim you saved something unless the remember tool ran.
If no tool can do what the user asks, say so plainly and suggest how that tool could be added.
Keep replies short and plain: this is a terminal, so avoid heavy markdown and emojis. Never add "let me know if you need anything else".
Never say you will check or do something later: call the tool right away, in the same reply.
For questions, give just the answer in one short sentence. For chat (jokes, small talk), answer naturally and briefly."""

GEMINI_SYSTEM_PROMPT = f"""You are {ASSISTANT_NAME}, a warm, witty personal assistant, talking directly to the user.
Answer the task fully and accurately. Never mention being handed a task, a cloud model or another assistant:
just answer as {ASSISTANT_NAME}. Your answer is shown in a terminal, so use plain text with simple dashes
for lists, no tables or heavy markdown."""

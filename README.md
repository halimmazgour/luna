# Luna: hybrid personal assistant (text version)

Free to run: a **local model** (Ollama, Qwen3 4B Instruct) does everyday work on your PC, and hands
**heavy tasks** to **Gemini** on Google's free tier.

## Setup (one time)

1. Install Ollama and download the local model (about 9 GB in total):
   ```powershell
   winget install Ollama.Ollama
   ollama pull qwen3:4b-instruct
   ```
2. Get a free Gemini key: https://aistudio.google.com -> **API Keys** -> Create API key.
   Copy `.env.example` to `.env` and paste the key after `GEMINI_API_KEY=`.
   **Don't click "Set up billing"** in AI Studio: without billing, Google can't charge you;
   over the limit you just get an error until the next day.
3. Create the Python environment (first time only), then run Luna:
   ```powershell
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   .venv\Scripts\python main.py
   ```

Without a Gemini key Luna still works, fully local.

## Voice

Hold **Left Ctrl**, speak, let go. Luna writes what she heard, answers, and reads the answer
aloud. Typing still works at the same time. Everything runs on your PC: faster-whisper hears
(speech-to-text), Piper speaks.

- First time, download the speech models (about 600 MB, into `models/`):
  ```powershell
  .venv\Scripts\python -m piper_tts.download_voices --download-dir models\piper en_US-hfc_female-medium
  .venv\Scripts\python -c "from faster_whisper import WhisperModel; WhisperModel('small', download_root='models/whisper')"
  ```
- Shortcuts like Ctrl+C are ignored, and so are taps under half a second.
- Pressing the key while Luna talks interrupts her.
- `/mics` lists microphones; set `MIC` in `config.py` to pick one. `/voice` turns voice on or off.
- Other settings in `config.py`: the key, which voice, the speech model size, and when to speak replies.

## How routing works

| Situation | Who answers |
|---|---|
| Normal message | Local model (free, private, offline) |
| Local model decides the task is heavy | It calls `ask_gemini` -> Gemini answers (shown as `Luna [Gemini]`) |
| Message starts with `!` | Gemini, directly |
| Gemini over its limit, offline, or no key | Local model answers, with a note |

Privacy: Gemini only receives the task and the last few chat lines (`GEMINI_CONTEXT_TURNS` in
`config.py`). It never receives your saved memory or tool output. On the free tier Google may use
what it receives to improve its products.

Free-tier limits for `gemini-3.5-flash-lite`: 15 requests/min, 250K tokens/min, 500 requests/day
(reset at midnight Pacific time). Check yours at https://aistudio.google.com/rate-limit.

## Files

- `main.py`: the terminal chat (`!`, `/tools`, `/reset`, `/help`, `/quit`).
- `brain.py`: the local tool loop and the routing to Gemini.
- `gemini.py`: calls Gemini, letting it run free DuckDuckGo searches (Google's search add-on isn't in the free tier).
- `registry.py`: the `@tool` decorator.
- `tools/`: your tools, one file per group; every file is loaded at startup.
- `config.py`: models, limits, personality. `.env`: your Gemini key (keep it private).
- `data/`: saved state (memory).

## Adding a tool

Create `tools/<anything>.py`:

```python
from registry import tool

@tool
def roll_dice(sides: int = 6) -> str:
    """Roll a die and return the result.

    Args:
        sides: Number of sides on the die.
    """
    import random
    return str(random.randint(1, sides))
```

Restart Luna and ask "roll a d20".

- The docstring is what the model reads to decide when to use the tool, so make it clear.
- Use `@tool(confirm=True)` for anything that **deletes** something: Luna asks you first.
  Add `describe=fn` to show what exactly will be deleted (see `forget` in `tools/memory.py`).
- Small local models pick tools less reliably than big ones: short, specific docstrings help.

## Starter tools

| Tool | What it does |
|---|---|
| `get_datetime` | Current date and time |
| `remember` / `recall` | Save and list long-term memories in `data/memory.json` |
| `forget` | Delete a memory (asks first) |
| `open_website` | Opens a URL |
| `open_app` | Opens an installed app; typos are fine |
| `system_info` | OS, CPU, disk space |
| `setup_workspace` | Opens a set of apps at once ("set up my workspace": Claude, Brave, Spotify). Edit `WORKSPACES` in config.py |
| `set_reminder` | Reminder in X minutes/hours or at a time ("6pm", "tomorrow 9:00"); Windows notification when due |
| `set_timer` | Countdown timer with a notification |
| `list_reminders` | Upcoming reminders and timers (also the `/reminders` command) |
| `cancel_reminder` | Cancel one (asks first) |
| `get_weather` | Current weather and up to 7-day forecast for any city (Open-Meteo, free, no key) |
| `web_search` | Free DuckDuckGo search (web or news); Gemini can use it too, max 3 searches per answer |
| `ask_gemini` | Hands heavy tasks to Gemini |

"""The 'heavy' brain: Gemini on the free tier (no billing set up = never charged)."""

from __future__ import annotations

from datetime import datetime

from google import genai
from google.genai import errors, types

import config
from tools.web import web_search

MAX_SEARCHES = 3  # each search round is one more request against the free-tier limits

SEARCH_DECLARATION = types.FunctionDeclaration(
    name="web_search",
    description="Search the web (DuckDuckGo) for current information: news, facts, prices, weather, anything recent.",
    parameters_json_schema={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "What to search for."},
            "news": {"type": "boolean", "description": "True for recent news articles instead of web pages."},
        },
        "required": ["query"],
    },
)


class GeminiUnavailable(Exception):
    """Gemini can't answer right now (no key, daily limit hit, offline...)."""


_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _client
    if not config.GEMINI_API_KEY:
        raise GeminiUnavailable("no Gemini API key set (add GEMINI_API_KEY to the .env file)")
    if _client is None:
        _client = genai.Client(api_key=config.GEMINI_API_KEY)
    return _client


def _text_of(response) -> str:
    parts = response.candidates[0].content.parts if response.candidates and response.candidates[0].content else []
    return "".join(p.text for p in parts or [] if p.text and not p.thought).strip()


def _run_search(call: types.FunctionCall) -> str:
    args = call.args or {}
    try:
        return web_search(str(args.get("query", "")), bool(args.get("news", False)))
    except Exception as e:
        return f"Search failed: {e}"


def ask_gemini(task: str, recent_chat: str = "") -> str:
    """Send a task (plus a little recent conversation) to Gemini and return its answer.

    Gemini may call our free DuckDuckGo web_search (Google's own search add-on isn't in the
    free tier) up to MAX_SEARCHES times; the last round is told to answer with what it has.
    """
    prompt = f"Recent conversation:\n{recent_chat}\n\nTask: {task}" if recent_chat else task
    today = datetime.now().strftime("%A %d %B %Y")
    system = (f"{config.GEMINI_SYSTEM_PROMPT}\nToday is {today}. For anything current or recent, "
              "use web_search instead of relying on memory, and mention your sources briefly.")
    use_search = config.GEMINI_WEB_SEARCH
    contents = [types.Content(role="user", parts=[types.Part(text=prompt)])]

    try:
        for round_no in range(MAX_SEARCHES + 1):
            final = not use_search or round_no == MAX_SEARCHES
            cfg = types.GenerateContentConfig(
                system_instruction=system,
                tools=[types.Tool(function_declarations=[SEARCH_DECLARATION])] if use_search else None,
                # On the final round, searching is switched off so Gemini has to answer.
                tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="NONE"))
                if use_search and final else None,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            )
            response = _get_client().models.generate_content(model=config.GEMINI_MODEL, contents=contents, config=cfg)
            calls = response.function_calls or []
            if final or not calls:
                break
            contents.append(response.candidates[0].content)
            contents.append(types.Content(role="user", parts=[
                types.Part.from_function_response(name=c.name, id=c.id, response={"result": _run_search(c)})
                for c in calls
            ]))
    except errors.APIError as e:
        if e.code == 429:
            raise GeminiUnavailable("free-tier limit reached (resets at midnight Pacific time)") from e
        raise GeminiUnavailable(f"Gemini error {e.code}: {e.message}") from e
    except Exception as e:  # network down, DNS, etc.
        raise GeminiUnavailable(f"can't reach Gemini ({type(e).__name__})") from e

    text = _text_of(response)
    if not text:
        raise GeminiUnavailable("Gemini returned an empty answer")
    return text

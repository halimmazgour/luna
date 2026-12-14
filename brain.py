"""Luna's brain: a local model (Ollama) runs the conversation and the tools,
and hands heavy tasks to Gemini.

Routing:
  - Every message goes to the local model first.
  - The local model can call the special `ask_gemini` tool for heavy tasks.
  - Starting a message with "!" sends it straight to Gemini.
  - If Gemini is unavailable (limit hit, offline, no key), the local model answers instead.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from typing import Callable

import ollama

import config
import gemini
from registry import Tool

ASK_GEMINI = {
    "type": "function",
    "function": {
        "name": "ask_gemini",
        "description": (
            "Hand a task to a stronger cloud AI that can search the web, and show its answer to the user. Use it "
            "for: news, sports results, prices, recent events and any fact that may have changed; long or "
            "detailed explanations, planning, writing, math or coding help, comparisons. "
            "Do NOT use it for simple chat or for tasks your other tools can do (weather, time, timers, apps), "
            "and never include private facts about the user unless the task needs them."
        ),
        "parameters": {
            "type": "object",
            "properties": {"task": {"type": "string", "description": "The full task, self-contained."}},
            "required": ["task"],
        },
    },
}


@dataclass
class Reply:
    text: str
    source: str  # "local" or "gemini"
    note: str = ""  # e.g. why Gemini wasn't used


class Brain:
    def __init__(self, tools: dict[str, Tool], system_prompt: str,
                 ask_permission: Callable[[str], bool],  # gets e.g. "open Spotify", returns yes/no
                 on_tool_call: Callable[[str, dict], None] = lambda n, a: None):
        self.tools = tools
        self.ask_permission = ask_permission
        self.on_tool_call = on_tool_call
        self.messages: list[dict] = [{"role": "system", "content": system_prompt}]
        self.client = ollama.Client(host=config.OLLAMA_HOST)
        self.gemini_down = False  # set when Gemini fails, so the local model gets web_search back

    # ---- public -------------------------------------------------------------

    def warm_up(self) -> None:
        """Load the model and let it read the instructions and tool list once, so the first real
        message is fast (Ollama caches that reading). Run it in the background at startup."""
        self.client.chat(model=config.LOCAL_MODEL, messages=self.messages + [{"role": "user", "content": "hi"}],
                         tools=self._tool_definitions(), think=config.LOCAL_THINK,
                         keep_alive=config.KEEP_ALIVE, options={"num_predict": 1})

    def unload(self) -> None:
        """Free the GPU memory (called when Luna quits)."""
        self.client.generate(model=config.LOCAL_MODEL, prompt="", keep_alive=0)

    def ask(self, user_text: str) -> Reply:
        start = len(self.messages)
        try:
            if user_text.startswith("!"):
                return self._forced_gemini(user_text[1:].strip())
            self.messages.append({"role": "user", "content": user_text})
            return self._local_loop()
        except BaseException:
            del self.messages[start:]  # drop a half-finished turn (Ctrl+C, errors)
            raise

    # ---- routing ------------------------------------------------------------

    def _forced_gemini(self, task: str) -> Reply:
        recent = self._recent_chat()
        self.messages.append({"role": "user", "content": task})
        try:
            answer = gemini.ask_gemini(task, recent)
        except gemini.GeminiUnavailable as e:
            reply = self._local_loop()
            reply.note = f"Gemini unavailable: {e}. Answered locally."
            return reply
        self.messages.append({"role": "assistant", "content": answer})
        return Reply(answer, "gemini")

    def _fake_confirmation(self, text: str, start: int) -> bool:
        """True if the reply is just "Done."-style but no tool ran since the user's message."""
        plain = lambda s: s.strip(' ."!').lower()
        if plain(text) not in {plain(c) for c in config.CONFIRMATIONS}:
            return False
        return not any(m.get("role") == "tool" for m in self.messages[start:])

    def _local_loop(self) -> Reply:
        start = len(self.messages) - 1  # index of the user's message
        note = ""
        for _ in range(config.MAX_TOOL_ROUNDS):
            response = self.client.chat(
                model=config.LOCAL_MODEL,
                messages=self.messages,
                tools=self._tool_definitions(),
                think=config.LOCAL_THINK,
                keep_alive=config.KEEP_ALIVE,
            )
            msg = response.message
            self.messages.append(msg.model_dump(exclude_none=True))

            if not msg.tool_calls:
                text = (msg.content or "").strip() or "(no reply)"
                if self._fake_confirmation(text, start):
                    # "Sure thing." with no tool run this turn: nothing was done, so don't pretend.
                    text = "Sorry sir, I didn't catch that. Could you say it again?"
                    self.messages[-1] = {"role": "assistant", "content": text}
                return Reply(text, "local", note)

            quick_ok = True  # stays True if every tool this round was an action that worked
            extra = ""
            for call in msg.tool_calls:
                name, args = call.function.name, dict(call.function.arguments or {})
                self.on_tool_call(name, args)

                if name == "ask_gemini":
                    task = str(args.get("task", ""))
                    try:
                        answer = gemini.ask_gemini(task, self._recent_chat())
                    except gemini.GeminiUnavailable as e:
                        note = f"Gemini unavailable: {e}. Answered locally."
                        self.gemini_down = True
                        self._tool_result(name, f"ask_gemini failed ({e}). Answer the user yourself as best you "
                                                "can; use web_search for anything current.")
                        continue
                    # Show Gemini's answer as-is: the small model re-wording it would only lose detail.
                    self._tool_result(name, "Answer delivered to the user directly.")
                    self.messages.append({"role": "assistant", "content": answer})
                    return Reply(answer, "gemini")

                text, is_error = self._run_tool(name, args)
                self._tool_result(name, text)
                tool = self.tools.get(name)
                quick_ok = quick_ok and not is_error and bool(tool and tool.action)
                if "closest match" in text:  # worth telling: she guessed what you meant
                    extra = f" {text}"

            if quick_ok:
                # Actions that worked: answer "Done." ourselves instead of a second model call (~1.5 s saved).
                reply = random.choice(config.CONFIRMATIONS) + extra
                self.messages.append({"role": "assistant", "content": reply})
                return Reply(reply, "local", note)

        return Reply("(Stopped: too many tool calls in a row.)", "local", note)

    # ---- helpers ------------------------------------------------------------

    def _tool_definitions(self) -> list[dict]:
        # With Gemini available, the local model doesn't get web_search: it reads search results badly,
        # so current-events questions go to Gemini (which searches itself). If Gemini fails, web_search comes back.
        gemini_ok = bool(config.GEMINI_API_KEY) and not self.gemini_down
        defs = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                   "parameters": t.input_schema}}
                for t in self.tools.values() if not (gemini_ok and t.name == "web_search")]
        if gemini_ok:
            defs.append(ASK_GEMINI)
        return defs

    def _tool_result(self, name: str, text: str) -> None:
        self.messages.append({"role": "tool", "tool_name": name, "content": text})

    def _run_tool(self, name: str, args: dict) -> tuple[str, bool]:
        tool = self.tools.get(name)
        if tool is None:
            return f"Error: unknown tool {name}", True
        if tool.confirm:
            try:
                action = tool.summary(args)  # e.g. finds the real app before asking
            except Exception as e:
                return f"Error: {e}", True
            if not self.ask_permission(action):
                return "The user said no, so this was not done. Don't retry unless they ask.", True
        try:
            result = tool.func(**args)
        except Exception as e:
            return f"Error: {type(e).__name__}: {e}", True
        if not isinstance(result, str):
            result = json.dumps(result, default=str, ensure_ascii=False)
        return result, False

    def _recent_chat(self) -> str:
        """The last few plain chat turns (no tool output, no memory) to give Gemini context."""
        turns = [m for m in self.messages
                 if m["role"] in ("user", "assistant") and m.get("content") and not m.get("tool_calls")]
        turns = turns[-2 * config.GEMINI_CONTEXT_TURNS:] if config.GEMINI_CONTEXT_TURNS else []
        return "\n".join(f"{m['role']}: {m['content']}" for m in turns)

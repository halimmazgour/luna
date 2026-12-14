"""Long-term memory: facts about the user, saved to data/memory.json."""

import json
from datetime import date

import config
from registry import tool

MEMORY_FILE = config.DATA_DIR / "memory.json"


def _load() -> list[dict]:
    if MEMORY_FILE.exists():
        return json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
    return []


def _save(items: list[dict]) -> None:
    MEMORY_FILE.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def memory_summary() -> str:
    """Bullet list of memories, injected into the system prompt at startup."""
    return "\n".join(f"- [{m['id']}] {m['fact']}" for m in _load())


@tool(action=True)
def remember(fact: str) -> str:
    """Save a lasting fact about the user (name, preferences, routines, projects) to long-term memory.

    Args:
        fact: One short, self-contained sentence, e.g. "The user prefers metric units."
    """
    items = _load()
    new_id = max((m["id"] for m in items), default=0) + 1
    items.append({"id": new_id, "fact": fact, "saved": date.today().isoformat()})
    _save(items)
    return f"Saved as memory #{new_id}."


@tool
def recall() -> str:
    """List everything in long-term memory, with ids."""
    return memory_summary() or "Memory is empty."


def _describe_forget(args: dict) -> str:
    memory = next((m for m in _load() if m["id"] == args["memory_id"]), None)
    if memory is None:
        raise LookupError(f"No memory with id {args['memory_id']}.")  # nothing to delete, so don't ask
    return f'delete memory #{memory["id"]}: "{memory["fact"]}"'


@tool(confirm=True, describe=_describe_forget, action=True)
def forget(memory_id: int) -> str:
    """Delete one memory by its id (use recall first to see ids).

    Args:
        memory_id: The id of the memory to delete.
    """
    items = _load()
    kept = [m for m in items if m["id"] != memory_id]
    if len(kept) == len(items):
        return f"No memory with id {memory_id}."
    _save(kept)
    return f"Forgot memory #{memory_id}."

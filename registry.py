"""Tool registry: turn plain Python functions into Claude tools with one decorator.

Usage (in any file inside the tools/ folder):

    from registry import tool

    @tool
    def get_weather(city: str, unit: str = "celsius") -> str:
        \"\"\"Get the current weather for a city.

        Args:
            city: City name, e.g. "Paris".
            unit: "celsius" or "fahrenheit".
        \"\"\"
        ...

    @tool(confirm=True)   # Luna asks you before running it: use this for anything that deletes
    def delete_file(path: str) -> str: ...

The JSON schema Claude sees is built from the type hints and the docstring.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
import re
import types
import typing
from dataclasses import dataclass
from typing import Any, Callable

_PY_TO_JSON = {str: "string", int: "integer", float: "number", bool: "boolean", list: "array", dict: "object"}


@dataclass
class Tool:
    name: str
    description: str
    func: Callable[..., Any]
    input_schema: dict
    confirm: bool = False
    describe: Callable[[dict], str] | None = None  # plain-English summary shown when asking permission
    action: bool = False  # on success, reply "Done." without a second model call

    def summary(self, args: dict) -> str:
        """What this call will do, e.g. "open Spotify". May raise if the call can't work."""
        if self.describe:
            return self.describe(args)
        shown = ", ".join(f"{k}={v!r}" for k, v in args.items())
        return f"run {self.name}({shown})"


REGISTRY: dict[str, Tool] = {}


def _parse_docstring(doc: str) -> tuple[str, dict[str, str]]:
    """Split a Google-style docstring into (summary, {arg: description})."""
    doc = inspect.cleandoc(doc or "")
    summary, _, args_block = doc.partition("Args:")
    arg_docs: dict[str, str] = {}
    current = None
    for line in args_block.splitlines():
        m = re.match(r"\s*(\w+)\s*(?:\([^)]*\))?\s*:\s*(.*)", line)
        if m:
            current = m.group(1)
            arg_docs[current] = m.group(2).strip()
        elif current and line.strip():
            arg_docs[current] += " " + line.strip()
    return summary.strip(), arg_docs


def _json_type(annotation: Any) -> dict:
    origin = typing.get_origin(annotation)
    args = [a for a in typing.get_args(annotation) if a is not type(None)]
    if origin in (typing.Union, types.UnionType) and len(args) == 1:
        return _json_type(args[0])  # Optional[X] -> X
    if origin is typing.Literal:
        return {"type": "string", "enum": list(typing.get_args(annotation))}
    if origin in (list, tuple):
        item = _json_type(args[0]) if args else {}
        return {"type": "array", "items": item}
    return {"type": _PY_TO_JSON.get(origin or annotation, "string")}


def _build_schema(func: Callable) -> tuple[str, dict]:
    summary, arg_docs = _parse_docstring(func.__doc__)
    hints = typing.get_type_hints(func)
    props, required = {}, []
    for name, param in inspect.signature(func).parameters.items():
        prop = _json_type(hints.get(name, str))
        if name in arg_docs:
            prop["description"] = arg_docs[name]
        props[name] = prop
        if param.default is inspect.Parameter.empty:
            required.append(name)
    return summary, {"type": "object", "properties": props, "required": required}


def tool(func: Callable | None = None, *, confirm: bool = False, name: str | None = None,
         describe: Callable[[dict], str] | None = None, action: bool = False):
    """Register a function as a tool. Use @tool, @tool(confirm=True), or
    @tool(confirm=True, describe=fn) where fn(args) returns what the permission prompt shows.
    action=True: the tool just does something (timer, open app...), so when it works Luna replies
    with a quick "Done." herself instead of asking the model to write a reply (saves a model call)."""

    def wrap(f: Callable) -> Callable:
        description, schema = _build_schema(f)
        if not description:
            raise ValueError(f"Tool {f.__name__} needs a docstring: the model uses it to decide when to call the tool.")
        tool_name = name or f.__name__
        REGISTRY[tool_name] = Tool(tool_name, description, f, schema, confirm, describe, action)
        return f

    return wrap(func) if func else wrap


def load_tools(package: str = "tools") -> dict[str, Tool]:
    """Import every module in the tools/ package so their @tool functions register."""
    pkg = importlib.import_module(package)
    for mod in pkgutil.iter_modules(pkg.__path__):
        if not mod.name.startswith("_"):
            importlib.import_module(f"{package}.{mod.name}")
    return REGISTRY

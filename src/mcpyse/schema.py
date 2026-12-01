"""JSON-schema generation from type hints and Google-style docstrings."""

from __future__ import annotations

import collections.abc
import dataclasses
import datetime as _dt
import enum
import inspect
import re
import typing
from typing import Any, Callable, Dict, List, Tuple, Union

_NONE = type(None)


def parse_docstring(doc: str) -> Tuple[str, Dict[str, str]]:
    """Return ``(summary, {arg: description})`` from a Google-style docstring."""
    doc = inspect.cleandoc(doc or "")
    if not doc:
        return "", {}
    summary = " ".join(re.split(r"\n\s*\n", doc, maxsplit=1)[0].split())
    args: Dict[str, str] = {}
    in_args = False
    arg_indent = None
    current = None
    for line in doc.splitlines():
        stripped = line.strip()
        if re.match(r"^(Args|Arguments|Parameters):\s*$", stripped):
            in_args = True
            continue
        if not in_args or not stripped:
            continue
        indent = len(line) - len(line.lstrip())
        if indent == 0:
            break  # next section (Returns:, Raises:, ...)
        m = re.match(r"^\*{0,2}(\w+)\s*(\([^)]*\))?\s*:\s*(.*)$", stripped)
        if m and (arg_indent is None or indent == arg_indent):
            arg_indent = indent
            current = m.group(1)
            args[current] = m.group(3).strip()
        elif current:
            args[current] = (args[current] + " " + stripped).strip()
    return summary, args


_ARRAY_ORIGINS = (list, tuple, set, frozenset, collections.abc.Sequence, collections.abc.Iterable)
_OBJECT_ORIGINS = (dict, collections.abc.Mapping)


def type_to_schema(tp: Any) -> Dict[str, Any]:
    """Map a Python type hint onto a JSON-schema fragment. Unknown types become ``{}``."""
    if tp is inspect.Parameter.empty or tp is Any:
        return {}
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if origin is Union:
        non_none = [a for a in args if a is not _NONE]
        if len(non_none) == 1:
            return type_to_schema(non_none[0])
        return {"anyOf": [type_to_schema(a) for a in non_none]}
    if origin is typing.Literal:
        return {"enum": list(args)}
    if origin in _ARRAY_ORIGINS:
        return {"type": "array", "items": type_to_schema(args[0]) if args else {}}
    if origin in _OBJECT_ORIGINS:
        return {"type": "object"}
    if tp is bool:
        return {"type": "boolean"}
    if tp is int:
        return {"type": "integer"}
    if tp is float:
        return {"type": "number"}
    if tp is str:
        return {"type": "string"}
    if tp is dict:
        return {"type": "object"}
    if tp in (list, tuple, set):
        return {"type": "array"}
    if tp is _dt.datetime:
        return {"type": "string", "format": "date-time"}
    if tp is _dt.date:
        return {"type": "string", "format": "date"}
    if inspect.isclass(tp) and issubclass(tp, enum.Enum):
        return {"enum": [m.value for m in tp]}
    if inspect.isclass(tp) and dataclasses.is_dataclass(tp):
        return {"type": "object"}
    return {}


def build_input_schema(func: Callable[..., Any]) -> Dict[str, Any]:
    """Build a JSON-schema ``object`` for a function's parameters (``self`` excluded)."""
    sig = inspect.signature(func)
    try:
        hints = typing.get_type_hints(func)
    except Exception:  # unresolvable forward refs: fall back to "any"
        hints = {}
    _, arg_docs = parse_docstring(func.__doc__ or "")
    props: Dict[str, Any] = {}
    required: List[str] = []
    for pname, param in sig.parameters.items():
        if pname in ("self", "cls") or param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            continue
        prop = dict(type_to_schema(hints.get(pname, inspect.Parameter.empty)))
        if pname in arg_docs:
            prop["description"] = arg_docs[pname]
        if param.default is param.empty:
            required.append(pname)
        elif isinstance(param.default, (str, int, float, bool)):
            prop["default"] = param.default
        props[pname] = prop
    schema: Dict[str, Any] = {"type": "object", "properties": props}
    if required:
        schema["required"] = required
    schema["additionalProperties"] = False
    return schema

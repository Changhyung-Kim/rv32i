"""A dependency-free mustache-flavoured template engine.

Only the subset that is useful for emitting SystemVerilog is supported, which
keeps the generated code predictable and the templates readable by hardware
engineers who have never seen Jinja:

``{{name}}``
    Variable substitution.  Dotted paths (``{{cfg.name}}``) walk dictionaries.
    An optional filter may be appended: ``{{name|upper}}``.
``{{#section}} ... {{/section}}``
    Repeats the body once per element for lists, pushes the value onto the
    context stack for dictionaries and renders the body once for any other
    truthy value.  Falsy values (``None``, ``False``, ``0``, ``""``, ``[]``)
    skip the body.
``{{^section}} ... {{/section}}``
    The inverse: rendered only when the value is falsy/empty.
``{{! comment }}``
    Dropped from the output.

Inside a list section the loop state is exposed as ``@index`` (0 based),
``@number`` (1 based), ``@first`` and ``@last``.  ``{{.}}`` renders the current
context itself, which is handy for lists of plain strings.

A tag that sits alone on its own line ("standalone") consumes the whole line so
that block structure in a template does not leak blank lines into the generated
SystemVerilog.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Sequence

__all__ = ["render", "TemplateError", "FILTERS"]


class TemplateError(ValueError):
    """Raised for malformed templates (unbalanced or unknown sections)."""


FILTERS: Dict[str, Callable[[Any], Any]] = {
    "upper": lambda v: str(v).upper(),
    "lower": lambda v: str(v).lower(),
    "title": lambda v: str(v).title(),
    "capitalize": lambda v: str(v).capitalize(),
    "strip": lambda v: str(v).strip(),
    "len": lambda v: len(v) if hasattr(v, "__len__") else 0,
}

_TAG = re.compile(r"\{\{([#^/!&]?)\s*(.*?)\s*\}\}", re.DOTALL)

# Sentinel telling the renderer that a lookup found nothing at all.
_MISSING = object()


class _Node:
    __slots__ = ()


class _Text(_Node):
    __slots__ = ("text",)

    def __init__(self, text: str) -> None:
        self.text = text


class _Var(_Node):
    __slots__ = ("path", "filters")

    def __init__(self, path: str, filters: Sequence[str]) -> None:
        self.path = path
        self.filters = list(filters)


class _Section(_Node):
    __slots__ = ("path", "inverted", "children")

    def __init__(self, path: str, inverted: bool) -> None:
        self.path = path
        self.inverted = inverted
        self.children: List[_Node] = []


def _split_filters(expr: str) -> tuple[str, List[str]]:
    parts = [p.strip() for p in expr.split("|")]
    path, filters = parts[0], parts[1:]
    for name in filters:
        if name not in FILTERS:
            raise TemplateError(f"unknown filter {name!r} in tag {{{{{expr}}}}}")
    return path, filters


def _strip_standalone(text: str, tokens: List[tuple]) -> None:
    """Remove the surrounding whitespace of block tags that own their line."""
    # Implemented during parsing instead; kept as documentation hook.


def _parse(template: str) -> _Section:
    root = _Section("", False)
    stack: List[_Section] = [root]
    pos = 0

    for match in _TAG.finditer(template):
        sigil, expr = match.group(1), match.group(2)
        start, end = match.span()
        literal = template[pos:start]
        pos = end

        if sigil in ("#", "^", "/", "!"):
            # A block tag alone on its line swallows the indentation before it
            # and the newline after it, so block structure in the template does
            # not leak blank lines into the output.  The "alone on its line"
            # test has to look at the whole template, not just the literal since
            # the previous tag, or an inline {{#desc}}...{{/desc}} would count as
            # standalone and eat the line break after it.
            line_start = template.rfind("\n", 0, start) + 1
            indent = template[line_start:start]
            after = template[end:]
            newline = after.find("\n")
            trailing = after[:newline] if newline >= 0 else after
            if indent.strip() == "" and trailing.strip() == "":
                literal = literal[:len(literal) - len(indent)] if indent else literal
                pos = end + (newline + 1 if newline >= 0 else len(after))

        if literal:
            stack[-1].children.append(_Text(literal))

        if sigil == "!":
            continue
        if sigil in ("#", "^"):
            section = _Section(expr, sigil == "^")
            stack[-1].children.append(section)
            stack.append(section)
        elif sigil == "/":
            if len(stack) == 1:
                raise TemplateError(f"unexpected {{{{/{expr}}}}} with no open section")
            open_section = stack.pop()
            if expr and expr != open_section.path:
                raise TemplateError(
                    f"section {{{{#{open_section.path}}}}} closed by {{{{/{expr}}}}}"
                )
        else:
            path, filters = _split_filters(expr)
            stack[-1].children.append(_Var(path, filters))

    if template[pos:]:
        stack[-1].children.append(_Text(template[pos:]))
    if len(stack) != 1:
        raise TemplateError(f"unclosed section {{{{#{stack[-1].path}}}}}")
    return root


def _lookup(stack: List[Any], path: str) -> Any:
    if path == ".":
        return stack[-1]
    head, _, tail = path.partition(".")
    for scope in reversed(stack):
        if isinstance(scope, dict) and head in scope:
            value = scope[head]
            break
        if not isinstance(scope, dict) and hasattr(scope, head):
            value = getattr(scope, head)
            break
    else:
        return _MISSING
    for part in tail.split(".") if tail else []:
        if isinstance(value, dict):
            if part not in value:
                return _MISSING
            value = value[part]
        elif hasattr(value, part):
            value = getattr(value, part)
        else:
            return _MISSING
    return value


def _render_nodes(nodes: Sequence[_Node], stack: List[Any], out: List[str]) -> None:
    for node in nodes:
        if isinstance(node, _Text):
            out.append(node.text)
        elif isinstance(node, _Var):
            value = _lookup(stack, node.path)
            if value is _MISSING or value is None or value is False:
                value = ""
            elif value is True:
                value = "1"
            for name in node.filters:
                value = FILTERS[name](value)
            out.append(str(value))
        else:  # _Section
            _render_section(node, stack, out)


def _render_section(node: _Section, stack: List[Any], out: List[str]) -> None:
    value = _lookup(stack, node.path)
    truthy = not (value is _MISSING or value is None or value is False or value == 0
                  or value == "" or value == [] or value == {})
    if node.inverted:
        if not truthy:
            _render_nodes(node.children, stack, out)
        return
    if not truthy:
        return
    if isinstance(value, (list, tuple)):
        last = len(value) - 1
        for index, item in enumerate(value):
            loop = {
                "@index": index,
                "@number": index + 1,
                "@first": index == 0,
                "@last": index == last,
                "@notlast": index != last,
            }
            frame = dict(item) if isinstance(item, dict) else {}
            frame.update(loop)
            stack.append(frame if isinstance(item, dict) else loop)
            if not isinstance(item, dict):
                stack.append(item)
            _render_nodes(node.children, stack, out)
            if not isinstance(item, dict):
                stack.pop()
            stack.pop()
    elif isinstance(value, dict):
        stack.append(value)
        _render_nodes(node.children, stack, out)
        stack.pop()
    else:
        _render_nodes(node.children, stack, out)


def render(template: str, context: Dict[str, Any]) -> str:
    """Render ``template`` with ``context`` and return the resulting text."""
    out: List[str] = []
    _render_nodes(_parse(template).children, [context], out)
    return "".join(out)

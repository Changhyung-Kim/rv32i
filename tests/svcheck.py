"""A light structural check for generated SystemVerilog.

It cannot replace a compiler, but it catches the mistakes a template can
plausibly make: an unbalanced block, a stray template marker, a keyword pair
that does not match up.
"""

from __future__ import annotations

import re
from typing import List

# Keyword pairs that must appear in equal numbers in a well formed file.
BLOCK_PAIRS = [
    ("module", ["endmodule"]),
    ("interface", ["endinterface"]),
    ("package", ["endpackage"]),
    ("class", ["endclass"]),
    ("function", ["endfunction"]),
    ("task", ["endtask"]),
    ("clocking", ["endclocking"]),
    ("covergroup", ["endgroup"]),
    ("begin", ["end"]),
    ("fork", ["join", "join_any", "join_none"]),
]

_LINE_COMMENT = re.compile(r"//[^\n]*")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_STRING = re.compile(r'"(?:\\.|[^"\\])*"', re.DOTALL)


_MODPORT = re.compile(r"\bmodport\b[^;]*;", re.DOTALL)


def strip_noise(text: str) -> str:
    """Remove comments and string literals so keyword counting is meaningful."""
    text = _BLOCK_COMMENT.sub(" ", text)
    text = _LINE_COMMENT.sub(" ", text)
    text = _STRING.sub('""', text)
    # A modport mentions its clocking block by name and "disable fork" mentions
    # fork; neither opens a block, so drop them before counting keywords.
    text = _MODPORT.sub(" ", text)
    return text.replace("disable fork", " ")


def count_keyword(code: str, keyword: str) -> int:
    return len(re.findall(rf"\b{keyword}\b", code))


def check(text: str) -> List[str]:
    """Return a list of problems found in ``text`` (empty means it looks fine)."""
    problems: List[str] = []
    if "{{" in text or "}}" in text:
        problems.append("unrendered template marker left in the output")

    code = strip_noise(text)
    for opener, closers in BLOCK_PAIRS:
        opened = count_keyword(code, opener)
        # "virtual task"/"virtual function" prototypes still open a block, but
        # an extern/pure declaration does not exist in generated code.
        closed = sum(count_keyword(code, c) for c in closers)
        if opened != closed:
            problems.append(
                f"{opened} '{opener}' vs {closed} '{'/'.join(closers)}'"
            )

    for open_ch, close_ch, what in (("(", ")", "parens"), ("{", "}", "braces"),
                                    ("[", "]", "brackets")):
        if code.count(open_ch) != code.count(close_ch):
            problems.append(
                f"unbalanced {what}: {code.count(open_ch)} '{open_ch}' "
                f"vs {code.count(close_ch)} '{close_ch}'"
            )
    return problems

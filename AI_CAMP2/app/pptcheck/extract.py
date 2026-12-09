"""Read a .pptx without touching the file on disk.

The original is opened once in binary read mode, hashed, and parsed from an
in-memory copy, so python-pptx never holds a handle to it and nothing is
ever saved back.
"""
from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass, field
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER


@dataclass
class SlideInfo:
    number: int                 # 1-based
    title: str
    body: str                   # all text except the title, newline-joined
    images: int                 # pictures + charts
    notes: str = ""
    is_title_layout: bool = False   # has a centered-title placeholder (cover/title slide)

    @property
    def text(self) -> str:
        return f"{self.title}\n{self.body}".strip()

    @property
    def char_count(self) -> int:
        return sum(1 for c in self.text if not c.isspace())


@dataclass
class DeckInfo:
    path: str
    sha256: str
    size: int
    slides: list[SlideInfo] = field(default_factory=list)


_TITLE_TYPES = {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE}


def _is_title(shape) -> bool:
    if not shape.is_placeholder:
        return False
    try:
        return shape.placeholder_format.type in _TITLE_TYPES
    except ValueError:
        return False


def _walk(shapes):
    for sh in shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _walk(sh.shapes)
        else:
            yield sh


def _shape_text(sh) -> list[str]:
    out: list[str] = []
    if getattr(sh, "has_text_frame", False) and sh.has_text_frame:
        t = sh.text_frame.text.strip()
        if t:
            out.append(t)
    if getattr(sh, "has_table", False) and sh.has_table:
        for row in sh.table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                out.append(" | ".join(cells))
    return out


def _is_image(sh) -> bool:
    if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
        return True
    if getattr(sh, "has_chart", False) and sh.has_chart:
        return True
    # picture placeholder filled with an image
    if sh.is_placeholder and sh.__class__.__name__ == "PlaceholderPicture":
        return True
    return False


def _read_slide(number: int, slide) -> SlideInfo:
    title = ""
    body: list[str] = []
    images = 0
    text_shapes = []
    is_title_layout = False
    for sh in _walk(slide.shapes):
        if sh.is_placeholder:
            try:
                if sh.placeholder_format.type == PP_PLACEHOLDER.CENTER_TITLE:
                    is_title_layout = True
            except ValueError:
                pass
        if _is_image(sh):
            images += 1
        texts = _shape_text(sh)
        if not texts:
            continue
        if not title and _is_title(sh):
            title = texts[0].replace("\n", " ").strip()
            body.extend(texts[1:])
            continue
        text_shapes.append((sh, texts))
    if not title and text_shapes:
        # No title placeholder: use the first line of the top-most text shape.
        def top(item):
            t = item[0].top
            return t if t is not None else 0
        first = min(text_shapes, key=top)
        lines = first[1][0].splitlines()
        title = lines[0].strip()
        rest = "\n".join(lines[1:]).strip()
        first_texts = ([rest] if rest else []) + first[1][1:]
        text_shapes = [(first[0], first_texts)] + [ts for ts in text_shapes if ts is not first]
    for _sh, texts in text_shapes:
        body.extend(texts)
    notes = ""
    if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
        notes = slide.notes_slide.notes_text_frame.text.strip()
    return SlideInfo(number, title, "\n".join(body), images, notes, is_title_layout)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_deck(path: str | Path) -> DeckInfo:
    path = Path(path)
    with open(path, "rb") as f:     # read-only; the file is never reopened
        data = f.read()
    prs = Presentation(io.BytesIO(data))
    deck = DeckInfo(str(path), sha256_bytes(data), len(data))
    for i, slide in enumerate(prs.slides, start=1):
        deck.slides.append(_read_slide(i, slide))
    return deck

"""Load and validate per-topic rubrics (YAML or JSON)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

RUBRIC_FILENAMES = ("rubric.yaml", "rubric.yml", "rubric.json")


class RubricError(ValueError):
    """A rubric file is missing, unreadable or does not follow the schema."""


@dataclass
class Item:
    name: str
    keywords: list[str]


@dataclass
class Section:
    id: str
    name: str
    keywords: list[str]
    weight: float = 1.0
    require_image: bool = False
    items: list[Item] = field(default_factory=list)


@dataclass
class Rubric:
    id: str
    name: str
    keywords: list[str]
    sections: list[Section]
    ppt_points: float = 30.0
    max_chars_per_slide: int = 400
    skip_cover: bool = True
    source: str = ""


def _keywords(value, where: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (str, int, float)):
        value = [value]
    if not isinstance(value, list):
        raise RubricError(f"{where}: keywords must be a list")
    out = [str(v).strip() for v in value if str(v).strip()]
    return out


def _require(d: dict, key: str, where: str):
    if key not in d or d[key] in (None, ""):
        raise RubricError(f"{where}: '{key}' is required")
    return d[key]


def parse_rubric(data: dict, source: str = "") -> Rubric:
    """Build a Rubric from a plain dict, checking the schema."""
    where = source or "rubric"
    if not isinstance(data, dict):
        raise RubricError(f"{where}: top level must be a mapping")
    rid = str(_require(data, "id", where))
    name = str(data.get("name") or rid)
    raw_sections = _require(data, "sections", where)
    if not isinstance(raw_sections, list) or not raw_sections:
        raise RubricError(f"{where}: 'sections' must be a non-empty list")

    sections: list[Section] = []
    seen: set[str] = set()
    for i, s in enumerate(raw_sections):
        swhere = f"{where}: sections[{i}]"
        if not isinstance(s, dict):
            raise RubricError(f"{swhere}: must be a mapping")
        sname = str(_require(s, "name", swhere))
        sid = str(s.get("id") or sname)
        if sid in seen:
            raise RubricError(f"{swhere}: duplicate section id '{sid}'")
        seen.add(sid)
        kws = _keywords(s.get("keywords"), swhere)
        if not kws:
            raise RubricError(f"{swhere}: at least one keyword is required")
        weight = float(s.get("weight", 1.0))
        if weight < 0:
            raise RubricError(f"{swhere}: weight must be >= 0")
        items = []
        for j, it in enumerate(s.get("items") or []):
            iwhere = f"{swhere}.items[{j}]"
            if not isinstance(it, dict):
                raise RubricError(f"{iwhere}: must be a mapping")
            iname = str(_require(it, "name", iwhere))
            ikws = _keywords(it.get("keywords"), iwhere) or [iname]
            items.append(Item(iname, ikws))
        sections.append(
            Section(sid, sname, kws, weight, bool(s.get("require_image", False)), items)
        )

    points = data.get("points") or {}
    quality = data.get("quality") or {}
    return Rubric(
        id=rid,
        name=name,
        keywords=_keywords(data.get("keywords"), where),
        sections=sections,
        ppt_points=float(points.get("ppt", 30)),
        max_chars_per_slide=int(quality.get("max_chars_per_slide", 400)),
        skip_cover=bool(quality.get("skip_cover", True)),
        source=source,
    )


def load_rubric(path: str | Path) -> Rubric:
    path = Path(path)
    if path.is_dir():
        for fn in RUBRIC_FILENAMES:
            if (path / fn).is_file():
                path = path / fn
                break
        else:
            raise RubricError(f"{path}: no rubric.yaml / rubric.json found")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise RubricError(f"{path}: {e}") from e
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise RubricError(f"{path}: invalid JSON: {e}") from e
    else:
        try:
            import yaml
        except ImportError as e:  # pragma: no cover
            raise RubricError("PyYAML is needed for .yaml rubrics (pip install pyyaml)") from e
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as e:
            raise RubricError(f"{path}: invalid YAML: {e}") from e
    return parse_rubric(data, str(path))


def discover_rubrics(topics_dir: str | Path) -> dict[str, Rubric]:
    """Return every rubric under topics_dir/<folder>/rubric.(yaml|json), keyed by id."""
    topics_dir = Path(topics_dir)
    if not topics_dir.is_dir():
        raise RubricError(f"topics folder not found: {topics_dir}")
    found: dict[str, Rubric] = {}
    for sub in sorted(p for p in topics_dir.iterdir() if p.is_dir()):
        if not any((sub / fn).is_file() for fn in RUBRIC_FILENAMES):
            continue
        r = load_rubric(sub)
        if r.id in found:
            raise RubricError(f"duplicate topic id '{r.id}' in {sub} and {found[r.id].source}")
        found[r.id] = r
    return found


def default_topics_dir() -> Path:
    """AI_CAMP2/topics, next to the app folder."""
    return Path(__file__).resolve().parents[2] / "topics"

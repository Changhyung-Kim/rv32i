"""Check a deck against a rubric. Pure local rules, no AI calls."""
from __future__ import annotations

import re
from functools import lru_cache

from .extract import DeckInfo, SlideInfo
from .rubric import Rubric, Section

STATUS_OK = "ok"          # 있음
STATUS_WARN = "warn"      # 있음, 보완 필요 (항목 누락 등)
STATUS_MISSING = "missing"  # 없음

STATUS_SCORE = {STATUS_OK: 1.0, STATUS_WARN: 0.5, STATUS_MISSING: 0.0}


def _is_word_char(c: str) -> bool:
    return c.isascii() and c.isalnum()


@lru_cache(maxsize=4096)
def keyword_pattern(kw: str) -> re.Pattern:
    """Case-insensitive pattern for a keyword.

    Spaces in the keyword also match '_', '-' or nothing ("data path" matches
    "datapath", "data_path"). An ASCII letter/digit at either end must not be
    glued to another one, so "CU" does not match "CUDA" and "env" does not
    match "environment", while "uvm_env" still matches "env".
    """
    parts = [re.escape(p) for p in kw.strip().split()]
    body = r"[\s_\-]*".join(parts)
    if _is_word_char(kw.strip()[0]):
        body = r"(?<![A-Za-z0-9])" + body
    if _is_word_char(kw.strip()[-1]):
        body = body + r"(?![A-Za-z0-9])"
    return re.compile(body, re.IGNORECASE)


def find_any(text: str, keywords: list[str]) -> list[str]:
    """Keywords (as written in the rubric) that occur in text."""
    return [kw for kw in keywords if keyword_pattern(kw).search(text)]


def count_hits(text: str, keywords: list[str]) -> int:
    return sum(len(keyword_pattern(kw).findall(text)) for kw in keywords)


def format_slides(numbers: list[int]) -> str:
    """[3, 4, 7, 9, 10] -> '3–4, 7, 9–10'; [] -> '-'."""
    if not numbers:
        return "-"
    nums = sorted(set(numbers))
    runs = []
    start = prev = nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
            continue
        runs.append((start, prev))
        start = prev = n
    runs.append((start, prev))
    return ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in runs)


def check_section(section: Section, slides: list[SlideInfo]) -> dict:
    by_title = [s for s in slides if find_any(s.title, section.keywords)]
    matched_in = "title"
    matched = by_title
    if not matched:
        matched = [s for s in slides if find_any(s.body, section.keywords)]
        matched_in = "body" if matched else None

    result = {
        "id": section.id,
        "name": section.name,
        "slides": [s.number for s in matched],
        "slides_label": format_slides([s.number for s in matched]),
        "matched_in": matched_in,
        "matched_keywords": sorted({k for s in matched for k in find_any(s.text, section.keywords)}),
        "items": [],
        "missing_items": [],
        "issues": [],
    }
    if not matched:
        result["status"] = STATUS_MISSING
        result["label"] = "없음"
        return result

    text = "\n".join(s.text for s in matched)
    for item in section.items:
        found = bool(find_any(text, item.keywords))
        result["items"].append({"name": item.name, "found": found})
        if not found:
            result["missing_items"].append(item.name)
    if result["missing_items"]:
        result["issues"].append(f"{', '.join(result['missing_items'])} 누락")
    if section.require_image and not any(s.images for s in matched):
        result["issues"].append("그림 없음")

    if result["issues"]:
        result["status"] = STATUS_WARN
        result["label"] = " · ".join(result["issues"])
    else:
        result["status"] = STATUS_OK
        result["label"] = "있음"
    if matched_in == "body":
        result["note"] = "제목이 아닌 본문에서만 찾음"
    return result


def detect_topic(deck: DeckInfo, rubrics: dict[str, Rubric]) -> dict:
    """Score each topic by how often its keywords occur in the whole deck."""
    text = "\n".join(s.text for s in deck.slides)
    scores = {rid: count_hits(text, r.keywords) for rid, r in rubrics.items()}
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    best = None
    if ranked and ranked[0][1] > 0 and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]):
        best = ranked[0][0]
    return {"detected": best, "scores": dict(ranked)}


def check_deck(deck: DeckInfo, rubric: Rubric, detection: dict | None = None) -> dict:
    candidates = deck.slides
    if rubric.skip_cover and len(deck.slides) > 1 and deck.slides[0].is_title_layout:
        candidates = deck.slides[1:]   # the cover names the topic, not a section
    sections = [check_section(sec, candidates) for sec in rubric.sections]

    total_weight = sum(sec.weight for sec in rubric.sections) or 1.0
    earned = sum(
        sec.weight * STATUS_SCORE[res["status"]] for sec, res in zip(rubric.sections, sections)
    )
    score = round(rubric.ppt_points * earned / total_weight, 1)

    text_heavy = [s.number for s in deck.slides if s.char_count > rubric.max_chars_per_slide]
    no_image = [s.number for s in deck.slides if s.images == 0]

    counts = {k: sum(1 for r in sections if r["status"] == k)
              for k in (STATUS_OK, STATUS_WARN, STATUS_MISSING)}

    warnings = []
    if detection is not None:
        det = detection.get("detected")
        if det is None:
            warnings.append("주제 자동 판정 불가 (키워드가 없거나 동점)")
        elif det != rubric.id:
            warnings.append(f"선택 주제 {rubric.id}와 PPT 키워드 판정 {det}가 다릅니다")
    if not deck.slides:
        warnings.append("슬라이드가 없습니다")

    return {
        "topic": {"id": rubric.id, "name": rubric.name, "rubric": rubric.source},
        "detection": detection,
        "score": {"points": score, "max": rubric.ppt_points},
        "summary": counts,
        "sections": sections,
        "stats": {
            "slide_count": len(deck.slides),
            "max_chars_per_slide": rubric.max_chars_per_slide,
            "text_heavy_slides": text_heavy,
            "slides_without_images": no_image,
        },
        "slides": [
            {"number": s.number, "title": s.title, "chars": s.char_count, "images": s.images}
            for s in deck.slides
        ],
        "warnings": warnings,
    }

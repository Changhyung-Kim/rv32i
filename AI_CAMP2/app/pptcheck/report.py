"""Write the check result as JSON and Markdown."""
from __future__ import annotations

import json
from pathlib import Path

TAG = {"ok": "✅", "warn": "⚠️", "missing": "❌"}


def _md_cell(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def _nums(nums: list[int]) -> str:
    return ", ".join(f"#{n}" for n in nums)


def to_markdown(report: dict) -> str:
    t = report["topic"]
    src = report["source"]
    sc = report["score"]
    st = report["stats"]
    lines = [
        f"# PPT 구성 검사 — {t['id']} {t['name']}",
        "",
        f"- 파일: `{Path(src['path']).name}`",
        f"- SHA-256: `{src['sha256']}`",
        f"- 검사 시각: {report['checked_at']}",
        f"- 주제 선택: {report['topic_choice']}"
        + (f" (자동 판정: {report['detection']['detected'] or '판정 불가'})" if report.get("detection") else ""),
        f"- **PPT 구성 점수: {sc['points']:g} / {sc['max']:g}**",
        "",
    ]
    for w in report["warnings"]:
        lines.append(f"> ⚠️ {w}")
    if report["warnings"]:
        lines.append("")
    lines += [
        "## PPT 구성 체크리스트",
        "",
        "| 필수 섹션 | 슬라이드 | 결과 |",
        "|---|---|---|",
    ]
    for s in report["sections"]:
        label = s["label"]
        if s.get("note"):
            label += f" ({s['note']})"
        lines.append(f"| {_md_cell(s['name'])} | {s['slides_label']} | {TAG[s['status']]} {_md_cell(label)} |")
    summary = report["summary"]
    lines += [
        "",
        f"있음 {summary['ok']} · 보완 {summary['warn']} · 없음 {summary['missing']}",
        "",
        "## 슬라이드 통계",
        "",
        f"슬라이드 {st['slide_count']}장"
        f" · 글자 과다 슬라이드 {len(st['text_heavy_slides'])}장"
        + (f"({_nums(st['text_heavy_slides'])})" if st["text_heavy_slides"] else "")
        + f" · 이미지 없는 슬라이드 {len(st['slides_without_images'])}장"
        + (f"({_nums(st['slides_without_images'])})" if st["slides_without_images"] else ""),
        "",
        f"글자 과다 기준: 공백 제외 {st['max_chars_per_slide']}자 초과",
        "",
        "| # | 제목 | 글자 수 | 이미지 |",
        "|---|---|---|---|",
    ]
    for s in report["slides"]:
        lines.append(f"| {s['number']} | {_md_cell(s['title']) or '(제목 없음)'} | {s['chars']} | {s['images']} |")
    lines += ["", "_pptcheck · 로컬 규칙 검사 (AI 호출 없음) · 원본 파일은 읽기만 함_", ""]
    return "\n".join(lines)


def write_reports(report: dict, out_dir: Path, stem: str) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{stem}.json"
    md_path = out_dir / f"{stem}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(to_markdown(report), encoding="utf-8")
    return json_path, md_path

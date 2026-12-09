"""Command line entry point: python -m pptcheck ..."""
from __future__ import annotations

import argparse
import datetime as _dt
import os
import sys
from pathlib import Path

from . import __version__
from .checker import check_deck, detect_topic
from .extract import read_deck, sha256_bytes
from .report import to_markdown, write_reports
from .rubric import RubricError, default_topics_dir, discover_rubrics, load_rubric


def _collect_inputs(paths: list[str]) -> list[Path]:
    out: list[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            out.extend(sorted(x for x in p.glob("*.pptx") if not x.name.startswith("~$")))
        else:
            out.append(p)
    return out


def _file_state(p: Path) -> tuple[int, int, str]:
    st = p.stat()
    return st.st_size, st.st_mtime_ns, sha256_bytes(p.read_bytes())


def build_report(path: Path, rubrics: dict, topic: str) -> dict:
    deck = read_deck(path)
    detection = detect_topic(deck, rubrics)
    if topic == "auto":
        chosen = detection["detected"]
        if chosen is None:
            raise RubricError(
                f"{path.name}: 주제를 자동 판정할 수 없습니다. --topic 으로 지정하세요 "
                f"(점수: {detection['scores']})"
            )
    else:
        chosen = topic
    if chosen not in rubrics:
        raise RubricError(f"unknown topic '{chosen}' (available: {', '.join(rubrics)})")
    report = check_deck(deck, rubrics[chosen], detection)
    report = {
        "tool": f"pptcheck {__version__}",
        "checked_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": {"path": str(path), "sha256": deck.sha256, "size": deck.size},
        "topic_choice": "auto" if topic == "auto" else "manual",
        **report,
    }
    return report


def cmd_check(args) -> int:
    rubrics = _load_rubrics(args)
    inputs = _collect_inputs(args.pptx)
    if not inputs:
        print("검사할 .pptx 파일이 없습니다.", file=sys.stderr)
        return 2
    rc = 0
    for path in inputs:
        if path.suffix.lower() != ".pptx" or not path.is_file():
            print(f"[skip] {path}: .pptx 파일이 아닙니다", file=sys.stderr)
            rc = 2
            continue
        before = _file_state(path)
        try:
            report = build_report(path, rubrics, args.topic)
        except RubricError as e:
            print(f"[error] {e}", file=sys.stderr)
            rc = 2
            continue
        except Exception as e:  # corrupt or non-pptx zip
            print(f"[error] {path}: 읽을 수 없습니다 ({type(e).__name__}: {e})", file=sys.stderr)
            rc = 2
            continue
        after = _file_state(path)
        report["source"]["unchanged"] = before == after
        if before != after:  # should never happen; we only read
            print(f"[error] {path}: 검사 중 원본이 바뀌었습니다", file=sys.stderr)
            rc = 2

        if args.stdout:
            print(to_markdown(report))
            continue
        out_dir = Path(args.out) if args.out else path.parent / "reports"
        stem = f"{path.stem}.{report['topic']['id']}"
        jp, mp = write_reports(report, out_dir, stem)
        for p in (jp, mp):  # paranoid: never write onto the original
            if os.path.abspath(p) == os.path.abspath(path):
                raise RuntimeError("refusing to overwrite the input file")
        sc = report["score"]
        print(f"{path.name}: {report['topic']['id']} {sc['points']:g}/{sc['max']:g} "
              f"(있음 {report['summary']['ok']} · 보완 {report['summary']['warn']} · "
              f"없음 {report['summary']['missing']}) -> {mp}")
        if args.strict and report["summary"]["missing"]:
            rc = max(rc, 1)
    return rc


def _load_rubrics(args) -> dict:
    if getattr(args, "rubric", None):
        r = load_rubric(args.rubric)
        return {r.id: r}
    return discover_rubrics(args.topics or default_topics_dir())


def cmd_topics(args) -> int:
    rubrics = _load_rubrics(args)
    for r in rubrics.values():
        print(f"{r.id}\t{r.name}\t섹션 {len(r.sections)}개\t{r.source}")
    return 0


def cmd_validate(args) -> int:
    rc = 0
    for p in args.files:
        try:
            r = load_rubric(p)
            print(f"[ok] {p}: {r.id} {r.name} (섹션 {len(r.sections)}개)")
        except RubricError as e:
            print(f"[error] {e}", file=sys.stderr)
            rc = 2
    return rc


def make_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="pptcheck",
        description="주제별 루브릭으로 발표 PPT(.pptx) 구성을 로컬에서 검사합니다 (AI 호출 없음, 원본 수정 없음).",
    )
    ap.add_argument("--version", action="version", version=f"pptcheck {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def rubric_opts(p):
        p.add_argument("--topics", help="주제 폴더 (기본: AI_CAMP2/topics)")
        p.add_argument("--rubric", help="루브릭 파일 하나만 사용 (yaml/json)")

    c = sub.add_parser("check", help=".pptx 검사 후 JSON + Markdown 리포트 작성")
    c.add_argument("pptx", nargs="+", help=".pptx 파일 또는 .pptx가 든 폴더")
    c.add_argument("--topic", default="auto", help="주제 ID (예: T01). 기본 auto = 키워드로 자동 판정")
    c.add_argument("--out", help="리포트 폴더 (기본: 입력 파일 옆 reports/)")
    c.add_argument("--stdout", action="store_true", help="파일 대신 Markdown을 화면에 출력")
    c.add_argument("--strict", action="store_true", help="없는 섹션이 있으면 종료 코드 1")
    rubric_opts(c)
    c.set_defaults(func=cmd_check)

    t = sub.add_parser("topics", help="등록된 주제 목록")
    rubric_opts(t)
    t.set_defaults(func=cmd_topics)

    v = sub.add_parser("validate", help="루브릭 파일 형식 검사")
    v.add_argument("files", nargs="+")
    v.set_defaults(func=cmd_validate)
    return ap


def main(argv: list[str] | None = None) -> int:
    # A redirected Windows console may be cp949; never crash on emoji or symbols.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="replace")
            except (ValueError, OSError):
                pass
    args = make_parser().parse_args(argv)
    try:
        return args.func(args)
    except RubricError as e:
        print(f"[error] {e}", file=sys.stderr)
        return 2

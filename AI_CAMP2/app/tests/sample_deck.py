"""Build sample decks for the tests (and for trying the tool by hand).

    python tests/sample_deck.py out_dir/
"""
from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches, Pt

# 1x1 PNG
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

LAYOUT_TITLE = 0
LAYOUT_TITLE_CONTENT = 1
LAYOUT_TITLE_ONLY = 5
LAYOUT_BLANK = 6


def _picture(slide):
    slide.shapes.add_picture(io.BytesIO(PNG), Inches(5), Inches(2), Inches(3), Inches(3))


def _bullets(slide, lines):
    body = slide.placeholders[1].text_frame
    body.text = lines[0]
    for ln in lines[1:]:
        body.add_paragraph().text = ln


def build_counter_deck(path: Path) -> Path:
    """T01 deck shaped like the mockup's example result.

    - UVM slide has no 'monitor'          -> warn
    - no Coverage slide                   -> missing
    - slide 6 is text-heavy
    - block diagram title lives in a plain text box (no title placeholder)
    """
    prs = Presentation()
    L = prs.slide_layouts

    s = prs.slides.add_slide(L[LAYOUT_TITLE])                       # 1
    s.shapes.title.text = "10000진 카운터 설계 및 UVM 검증"
    s.placeholders[1].text = "김OO"

    s = prs.slides.add_slide(L[LAYOUT_TITLE_CONTENT])               # 2
    s.shapes.title.text = "개요 / 설계 목표"
    _bullets(s, ["0000~9999 counter, FND 출력", "tick 생성용 prescaler"])

    s = prs.slides.add_slide(L[LAYOUT_BLANK])                       # 3
    tb = s.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(9), Inches(1))
    tb.text_frame.text = "Block Diagram"
    grp = s.shapes.add_group_shape()
    g1 = grp.shapes.add_textbox(Inches(0.5), Inches(2), Inches(2), Inches(1))
    g1.text_frame.text = "Control Unit"
    g2 = grp.shapes.add_textbox(Inches(0.5), Inches(3), Inches(2), Inches(1))
    g2.text_frame.text = "Datapath"
    _picture(s)

    s = prs.slides.add_slide(L[LAYOUT_TITLE_ONLY])                  # 4
    s.shapes.title.text = "Block Diagram 상세 (CU / DP 인터페이스)"
    _picture(s)

    s = prs.slides.add_slide(L[LAYOUT_TITLE_ONLY])                  # 5
    s.shapes.title.text = "FSM 상태도"
    _picture(s)

    s = prs.slides.add_slide(L[LAYOUT_TITLE_CONTENT])               # 6 (text heavy)
    s.shapes.title.text = "RTL 설명"
    _bullets(s, ["카운터 동작 설명 문장이 길게 이어집니다 " * 6] * 4)

    s = prs.slides.add_slide(L[LAYOUT_TITLE_CONTENT])               # 7
    s.shapes.title.text = "UVM 구조"
    _bullets(s, ["uvm_env 안에 agent 하나", "driver가 DUT에 tick 인가", "scoreboard에서 기대값 비교"])

    s = prs.slides.add_slide(L[LAYOUT_TITLE_ONLY])                  # 8
    s.shapes.title.text = "sequence 구성"
    rows, cols = 2, 2
    tbl = s.shapes.add_table(rows, cols, Inches(1), Inches(2), Inches(6), Inches(1)).table
    tbl.cell(0, 0).text = "sequence"
    tbl.cell(0, 1).text = "설명"
    tbl.cell(1, 0).text = "reset_seq"
    tbl.cell(1, 1).text = "리셋 후 0000 확인"

    s = prs.slides.add_slide(L[LAYOUT_TITLE_ONLY])                  # 9
    s.shapes.title.text = "시뮬레이션 파형"
    _picture(s)

    s = prs.slides.add_slide(L[LAYOUT_TITLE_ONLY])                  # 10
    s.shapes.title.text = "시뮬레이션 파형 (9999 → 0000)"
    _picture(s)

    s = prs.slides.add_slide(L[LAYOUT_TITLE_CONTENT])               # 11
    s.shapes.title.text = "이슈"
    _bullets(s, ["prescaler 비트폭 오류"])

    s = prs.slides.add_slide(L[LAYOUT_TITLE_CONTENT])               # 12
    s.shapes.title.text = "결론 및 트러블슈팅"
    _bullets(s, ["CU/DP 분리로 디버깅이 쉬워짐"])

    s = prs.slides.add_slide(L[LAYOUT_TITLE])                       # 13
    s.shapes.title.text = "Q & A"

    prs.save(path)
    return path


def build_uart_deck(path: Path) -> Path:
    """Complete T02 deck: every section present."""
    prs = Presentation()
    L = prs.slide_layouts
    spec = [
        ("개요", ["UART 송수신 + ASCII 디코더", "baud 9600"], False),
        ("Block Diagram", ["UART TX / UART RX / ASCII Decoder"], True),
        ("UART 프레임과 Baud rate", ["start bit, 8 data, stop bit", "16x oversampling"], True),
        ("RX FSM 상태도", ["IDLE → START → DATA → STOP"], True),
        ("ASCII 디코더", ["'0'~'9' 를 숫자로 변환"], False),
        ("UVM 구조", ["env, agent, driver, monitor, scoreboard"], True),
        ("시뮬레이션 파형", ["'A' 수신 파형"], True),
        ("Coverage", ["functional coverage 100%"], True),
        ("결론", ["oversampling으로 수신 안정화"], False),
    ]
    for title, lines, pic in spec:
        s = prs.slides.add_slide(L[LAYOUT_TITLE_CONTENT])
        s.shapes.title.text = title
        _bullets(s, lines)
        if pic:
            _picture(s)
    prs.save(path)
    return path


def build_empty_deck(path: Path) -> Path:
    Presentation().save(path)
    return path


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    out.mkdir(parents=True, exist_ok=True)
    for name, fn in [("sample_T01_counter.pptx", build_counter_deck),
                     ("sample_T02_uart.pptx", build_uart_deck)]:
        print(fn(out / name))

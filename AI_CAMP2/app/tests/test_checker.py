from pptcheck.checker import check_deck, detect_topic, find_any, format_slides
from pptcheck.extract import read_deck
from pptcheck.rubric import default_topics_dir, discover_rubrics, parse_rubric

RUBRICS = discover_rubrics(default_topics_dir())


def _by_id(report):
    return {s["id"]: s for s in report["sections"]}


def test_keyword_matching():
    assert find_any("Control Unit 설계", ["control unit"]) == ["control unit"]
    assert find_any("data_path 블록", ["data path"]) == ["data path"]
    assert find_any("datapath", ["data path"]) == ["data path"]
    assert find_any("CUDA kernel", ["CU"]) == []
    assert find_any("CU / DP", ["CU", "DP"]) == ["CU", "DP"]
    assert find_any("uvm_env", ["env"]) == ["env"]
    assert find_any("environment", ["env"]) == []
    assert find_any("상태전이 조건", ["상태 전이"]) == ["상태 전이"]
    assert find_any("FSM상태도", ["FSM"]) == ["FSM"]


def test_format_slides():
    assert format_slides([]) == "-"
    assert format_slides([2]) == "2"
    assert format_slides([4, 3, 7, 9, 10]) == "3–4, 7, 9–10"


def test_extract_reads_titles_groups_tables_images(counter_deck):
    deck = read_deck(counter_deck)
    assert len(deck.slides) == 13
    s3 = deck.slides[2]
    assert s3.title == "Block Diagram"            # text box, no title placeholder
    assert "Control Unit" in s3.body and "Datapath" in s3.body  # grouped shapes
    assert s3.images == 1
    assert "reset_seq" in deck.slides[7].body     # table cells
    assert len(deck.sha256) == 64


def test_counter_deck_matches_mockup_checklist(counter_deck):
    deck = read_deck(counter_deck)
    rep = check_deck(deck, RUBRICS["T01"], detect_topic(deck, RUBRICS))
    s = _by_id(rep)
    assert s["overview"]["status"] == "ok" and s["overview"]["slides_label"] == "2"
    assert s["block_diagram"]["status"] == "ok" and s["block_diagram"]["slides_label"] == "3–4"
    assert s["fsm"]["slides_label"] == "5"
    assert s["uvm"]["status"] == "warn"
    assert s["uvm"]["missing_items"] == ["monitor"]
    assert s["uvm"]["label"] == "monitor 누락"
    assert s["uvm"]["slides"] == [7]              # cover slide 1 is skipped
    assert s["waveform"]["slides_label"] == "9–10"
    assert s["coverage"]["status"] == "missing" and s["coverage"]["slides_label"] == "-"
    assert s["conclusion"]["slides_label"] == "12"
    assert rep["summary"] == {"ok": 5, "warn": 1, "missing": 1}
    # 7 equal-weight sections: (5 + 0.5) / 7 * 30
    assert rep["score"] == {"points": 23.6, "max": 30.0}
    assert rep["stats"]["slide_count"] == 13
    assert rep["stats"]["text_heavy_slides"] == [6]
    assert 6 in rep["stats"]["slides_without_images"]
    assert rep["detection"]["detected"] == "T01"
    assert rep["warnings"] == []


def test_uart_deck_full_marks(uart_deck):
    deck = read_deck(uart_deck)
    det = detect_topic(deck, RUBRICS)
    assert det["detected"] == "T02"
    rep = check_deck(deck, RUBRICS["T02"], det)
    assert rep["summary"] == {"ok": 9, "warn": 0, "missing": 0}
    assert rep["score"]["points"] == 30


def test_topic_mismatch_warning(uart_deck):
    deck = read_deck(uart_deck)
    rep = check_deck(deck, RUBRICS["T01"], detect_topic(deck, RUBRICS))
    assert any("T01" in w and "T02" in w for w in rep["warnings"])


def test_require_image_and_body_fallback(tmp_path):
    from pptx import Presentation
    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[0]).shapes.title.text = "cover"
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "설계"
    s.placeholders[1].text = "block diagram 은 아래와 같다"
    p = tmp_path / "x.pptx"
    prs.save(p)
    r = parse_rubric({"id": "X", "sections": [
        {"id": "bd", "name": "BD", "keywords": ["block diagram"], "require_image": True}]})
    rep = check_deck(read_deck(p), r)
    sec = rep["sections"][0]
    assert sec["matched_in"] == "body" and sec["slides"] == [2]
    assert sec["status"] == "warn" and "그림 없음" in sec["label"]


def test_weights(tmp_path, counter_deck):
    r = parse_rubric({"id": "W", "points": {"ppt": 10}, "sections": [
        {"name": "개요", "keywords": ["개요"], "weight": 3},
        {"name": "Coverage", "keywords": ["coverage"], "weight": 1}]})
    rep = check_deck(read_deck(counter_deck), r)
    assert rep["score"]["points"] == 7.5

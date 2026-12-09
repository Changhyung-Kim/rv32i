import json

import pytest

from pptcheck.rubric import RubricError, default_topics_dir, discover_rubrics, load_rubric, parse_rubric


def test_bundled_topics_load():
    rubrics = discover_rubrics(default_topics_dir())
    assert set(rubrics) >= {"T01", "T02"}
    t01 = rubrics["T01"]
    assert [s.id for s in t01.sections] == [
        "overview", "block_diagram", "fsm", "uvm", "waveform", "coverage", "conclusion"]
    assert t01.ppt_points == 30
    assert "10000" in t01.keywords  # YAML int is kept as a string keyword
    uvm = next(s for s in t01.sections if s.id == "uvm")
    assert [i.name for i in uvm.items] == ["env", "agent", "driver", "monitor", "scoreboard"]


def test_json_rubric_and_new_topic_folder(tmp_path):
    folder = tmp_path / "T03_rv32i"
    folder.mkdir()
    (folder / "rubric.json").write_text(json.dumps({
        "id": "T03", "name": "RV32I",
        "keywords": ["RV32I", "ALU"],
        "sections": [{"name": "ISA", "keywords": ["ISA"]}],
    }), encoding="utf-8")
    rubrics = discover_rubrics(tmp_path)
    assert list(rubrics) == ["T03"]
    r = rubrics["T03"]
    assert r.sections[0].id == "ISA"       # id defaults to name
    assert r.ppt_points == 30 and r.max_chars_per_slide == 400


@pytest.mark.parametrize("data, msg", [
    ({"name": "x", "sections": [{"name": "a", "keywords": ["a"]}]}, "'id' is required"),
    ({"id": "X", "sections": []}, "non-empty list"),
    ({"id": "X", "sections": [{"name": "a"}]}, "at least one keyword"),
    ({"id": "X", "sections": [{"name": "a", "keywords": ["a"]}, {"name": "a", "keywords": ["b"]}]}, "duplicate"),
    ({"id": "X", "sections": [{"name": "a", "keywords": ["a"], "weight": -1}]}, "weight"),
])
def test_invalid_rubrics(data, msg):
    with pytest.raises(RubricError, match=msg):
        parse_rubric(data)


def test_duplicate_topic_ids(tmp_path):
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "rubric.yaml").write_text(
            "id: T09\nsections:\n  - {name: s, keywords: [s]}\n", encoding="utf-8")
    with pytest.raises(RubricError, match="duplicate topic id"):
        discover_rubrics(tmp_path)


def test_bad_yaml(tmp_path):
    p = tmp_path / "rubric.yaml"
    p.write_text("id: [unclosed\n", encoding="utf-8")
    with pytest.raises(RubricError, match="invalid YAML"):
        load_rubric(p)

import json
import os

from pptcheck.cli import main
from sample_deck import build_empty_deck


def _state(p):
    st = os.stat(p)
    return st.st_size, st.st_mtime_ns, p.read_bytes()


def test_check_writes_json_and_md_and_keeps_original(counter_deck, tmp_path, capsys):
    before = _state(counter_deck)
    out = tmp_path / "out"
    assert main(["check", str(counter_deck), "--out", str(out)]) == 0
    assert _state(counter_deck) == before          # original untouched
    assert sorted(p.name for p in out.iterdir()) == ["kim_T01.T01.json", "kim_T01.T01.md"]
    rep = json.loads((out / "kim_T01.T01.json").read_text(encoding="utf-8"))
    assert rep["source"]["unchanged"] is True
    assert rep["topic"]["id"] == "T01" and rep["topic_choice"] == "auto"
    md = (out / "kim_T01.T01.md").read_text(encoding="utf-8")
    assert "| 필수 섹션 | 슬라이드 | 결과 |" in md
    assert "| UVM 구조 (env/agent/driver/monitor/scoreboard) | 7 | ⚠️ monitor 누락 |" in md
    assert "| Coverage 리포트 | - | ❌ 없음 |" in md
    assert "슬라이드 13장" in md
    assert "T01 23.6/30" in capsys.readouterr().out


def test_default_out_dir_is_next_to_input(counter_deck):
    assert main(["check", str(counter_deck)]) == 0
    assert (counter_deck.parent / "reports" / "kim_T01.T01.md").is_file()


def test_folder_input_and_manual_topic(counter_deck, uart_deck, tmp_path):
    (tmp_path / "~$lock.pptx").write_bytes(b"office lock file")   # must be ignored
    out = tmp_path / "r"
    assert main(["check", str(tmp_path), "--out", str(out)]) == 0
    assert {p.name for p in out.glob("*.md")} == {"kim_T01.T01.md", "lee_T02.T02.md"}
    assert main(["check", str(uart_deck), "--topic", "T01", "--out", str(out)]) == 0
    rep = json.loads((out / "lee_T02.T01.json").read_text(encoding="utf-8"))
    assert rep["topic_choice"] == "manual" and rep["warnings"]


def test_strict_exit_code(counter_deck, uart_deck, tmp_path):
    out = tmp_path / "o"
    assert main(["check", str(counter_deck), "--out", str(out), "--strict"]) == 1
    assert main(["check", str(uart_deck), "--out", str(out), "--strict"]) == 0


def test_errors(tmp_path, capsys):
    empty = build_empty_deck(tmp_path / "empty.pptx")
    assert main(["check", str(empty), "--out", str(tmp_path)]) == 2   # cannot detect topic
    assert "--topic" in capsys.readouterr().err
    assert main(["check", str(empty), "--topic", "T01", "--stdout"]) == 0
    bad = tmp_path / "bad.pptx"
    bad.write_bytes(b"not a zip")
    assert main(["check", str(bad), "--topic", "T01", "--stdout"]) == 2
    assert main(["check", str(tmp_path / "x.pptx"), "--topic", "T01"]) == 2
    assert main(["check", str(empty), "--topic", "T99", "--stdout"]) == 2


def test_topics_and_validate(capsys, tmp_path):
    assert main(["topics"]) == 0
    out = capsys.readouterr().out
    assert "T01" in out and "T02" in out
    from pptcheck.rubric import default_topics_dir
    assert main(["validate", str(default_topics_dir() / "T01_counter10000" / "rubric.yaml")]) == 0
    bad = tmp_path / "r.json"
    bad.write_text("{}", encoding="utf-8")
    assert main(["validate", str(bad)]) == 2


def test_original_opened_read_only(counter_deck, tmp_path, monkeypatch):
    import builtins
    real_open = builtins.open
    modes = []

    def spy(file, mode="r", *a, **k):
        if os.path.abspath(str(file)) == os.path.abspath(str(counter_deck)):
            modes.append(mode)
        return real_open(file, mode, *a, **k)

    monkeypatch.setattr(builtins, "open", spy)
    assert main(["check", str(counter_deck), "--out", str(tmp_path / "o")]) == 0
    assert modes and all(m == "rb" for m in modes)

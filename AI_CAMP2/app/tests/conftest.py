import sys
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sample_deck  # noqa: E402


@pytest.fixture
def counter_deck(tmp_path):
    return sample_deck.build_counter_deck(tmp_path / "kim_T01.pptx")


@pytest.fixture
def uart_deck(tmp_path):
    return sample_deck.build_uart_deck(tmp_path / "lee_T02.pptx")

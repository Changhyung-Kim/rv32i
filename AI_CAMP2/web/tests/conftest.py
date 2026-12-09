import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import load_settings  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture
def home(tmp_path):
    return tmp_path / "AI_CAMP2"


@pytest.fixture
def client(home):
    app = create_app(load_settings(home))
    with TestClient(app) as c:
        yield c
    app.state.conn.close()

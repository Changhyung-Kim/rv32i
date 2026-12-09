"""경로 설정.

AI_CAMP2_HOME 환경변수가 있으면 그 폴더를, 없으면 이 저장소의 AI_CAMP2 폴더를 기준으로 쓴다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_HOME = Path(__file__).resolve().parents[2]  # .../AI_CAMP2


@dataclass(frozen=True)
class Settings:
    home: Path

    @property
    def originals_dir(self) -> Path:
        """원본 PPT/영상. 읽기 전용으로 저장하고 수정·삭제하지 않는다."""
        return self.home / "originals"

    @property
    def data_dir(self) -> Path:
        return self.home / "data"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "camp2.db"

    def ensure_dirs(self) -> None:
        for d in (self.originals_dir, self.data_dir):
            d.mkdir(parents=True, exist_ok=True)


def load_settings(home: str | os.PathLike | None = None) -> Settings:
    home = home or os.environ.get("AI_CAMP2_HOME") or DEFAULT_HOME
    return Settings(home=Path(home).resolve())

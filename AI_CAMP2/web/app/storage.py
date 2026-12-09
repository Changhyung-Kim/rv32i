"""원본 파일 보관.

원칙: 원본은 originals\\YYYY-MM\\ 아래에 한 번만 쓰고 읽기 전용으로 바꾼다.
이 모듈에는 원본을 고치거나 지우는 함수가 없다. 같은 내용(SHA-256)의 파일은 다시 저장하지 않는다.
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import tempfile
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, Callable

PPT_EXT = {".pptx", ".ppt", ".pdf"}
VIDEO_EXT = {".mp4", ".mkv", ".mov", ".avi", ".webm"}
CHUNK = 1024 * 1024


class StorageError(ValueError):
    pass


def kind_for(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext in PPT_EXT:
        return "ppt"
    if ext in VIDEO_EXT:
        return "video"
    raise StorageError(f"지원하지 않는 파일 형식입니다: {ext or '(확장자 없음)'}")


def safe_name(filename: str) -> str:
    name = Path(filename.replace("\\", "/")).name
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name or "file"


def save_original(
    src: BinaryIO, filename: str, originals_dir: Path, is_known: Callable[[str], bool] = lambda _: False
) -> tuple[str | None, str, int]:
    """파일을 originals 아래에 읽기 전용으로 저장한다.

    먼저 임시 파일에 받으면서 SHA-256을 계산한다. is_known(해시)가 참이면(이미 등록된 원본)
    임시 파일만 버리고 경로 None을 돌려준다.
    반환: (originals 기준 상대 경로 또는 None, sha256, 크기).
    """
    month_dir = originals_dir / datetime.now().strftime("%Y-%m")
    month_dir.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    size = 0
    fd, tmp = tempfile.mkstemp(dir=month_dir, prefix=".upload-")
    try:
        with os.fdopen(fd, "wb") as out:
            while chunk := src.read(CHUNK):
                h.update(chunk)
                size += len(chunk)
                out.write(chunk)
        digest = h.hexdigest()
        if is_known(digest):
            os.remove(tmp)
            return None, digest, size
        target = month_dir / f"{digest[:12]}_{safe_name(filename)}"
        if target.exists():  # DB를 새로 만든 경우: 디스크의 원본을 그대로 다시 등록한다
            os.remove(tmp)
            return target.relative_to(originals_dir).as_posix(), digest, size
        os.replace(tmp, target)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    os.chmod(target, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
    return target.relative_to(originals_dir).as_posix(), digest, size


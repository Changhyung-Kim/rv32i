"""SQLite 저장소. 표준 sqlite3만 쓴다."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS topics (
    id          TEXT PRIMARY KEY,           -- T01, T02 ...
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    keywords    TEXT NOT NULL DEFAULT '[]', -- JSON 배열: 주제 판정 키워드
    sections    TEXT NOT NULL DEFAULT '[]', -- JSON 배열: 필수 슬라이드 섹션
    glossary    TEXT NOT NULL DEFAULT '{}', -- JSON 객체: 정용어 -> 오용 패턴
    weights     TEXT NOT NULL DEFAULT '{}', -- JSON 객체: 항목 -> 배점
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS uploads (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL CHECK (kind IN ('ppt', 'video')),
    presenter   TEXT NOT NULL,
    orig_name   TEXT NOT NULL,
    stored_path TEXT NOT NULL,              -- originals/ 기준 상대 경로
    sha256      TEXT NOT NULL UNIQUE,
    size        INTEGER NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evaluations (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    presenter       TEXT NOT NULL,
    topic_id        TEXT NOT NULL REFERENCES topics(id),
    ppt_upload_id   INTEGER REFERENCES uploads(id),
    video_upload_id INTEGER REFERENCES uploads(id),
    status          TEXT NOT NULL DEFAULT 'pending', -- pending / analyzing / done / review
    ppt_score       REAL,
    video_scores    TEXT NOT NULL DEFAULT '{}',      -- JSON: 발음/논리/용어/설명
    total           REAL,
    detail          TEXT NOT NULL DEFAULT '{}',      -- JSON: 체크리스트, 타임라인 등
    note            TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_usage (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    evaluation_id INTEGER REFERENCES evaluations(id),
    purpose       TEXT NOT NULL,
    tokens        INTEGER NOT NULL CHECK (tokens >= 0),
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

DEFAULT_SETTINGS = {
    "monthly_token_limit": "200000",
    "per_eval_token_limit": "3000",
}

SEED_TOPICS = [
    {
        "id": "T01",
        "name": "10000진 카운터 (CU/DP)",
        "description": "Control Unit / Data Path 구조, RTL·TB·UVM 구성",
        "keywords": ["10000", "counter", "tick", "prescaler", "FND", "control unit", "datapath", "FSM"],
        "sections": ["개요", "Block Diagram", "FSM", "UVM 구조", "파형", "Coverage", "결론"],
        "glossary": {"driver": "모니터가 값을 넣는다", "scoreboard": "비교기, 체커", "sequence_item": "트랜잭션"},
        "weights": {"ppt": 30, "발음": 20, "논리": 20, "용어": 15, "설명": 15},
    },
    {
        "id": "T02",
        "name": "UART + ASCII Decoder",
        "description": "TX/RX, Baud gen, ASCII 디코딩 로직, RTL·TB·UVM 구성",
        "keywords": ["UART", "baud", "TX", "RX", "ASCII", "decoder", "FIFO"],
        "sections": ["개요", "Block Diagram", "FSM", "UVM 구조", "파형", "Coverage", "결론"],
        "glossary": {"driver": "모니터가 값을 넣는다", "scoreboard": "비교기, 체커", "sequence_item": "트랜잭션"},
        "weights": {"ppt": 30, "발음": 20, "논리": 20, "용어": 15, "설명": 15},
    },
]

VIDEO_ITEMS = ["발음", "논리", "용어", "설명"]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    for k, v in DEFAULT_SETTINGS.items():
        conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))
    if conn.execute("SELECT COUNT(*) FROM topics").fetchone()[0] == 0:
        for t in SEED_TOPICS:
            upsert_topic(conn, t)
    conn.commit()


# ---------- 주제 ----------

def _topic_row(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    for k in ("keywords", "sections", "glossary", "weights"):
        d[k] = json.loads(d[k])
    return d


def list_topics(conn) -> list[dict]:
    rows = conn.execute(
        """SELECT t.*, (SELECT COUNT(*) FROM evaluations e WHERE e.topic_id = t.id) AS eval_count
           FROM topics t ORDER BY t.id"""
    ).fetchall()
    return [_topic_row(r) for r in rows]


def get_topic(conn, topic_id: str) -> dict | None:
    return _topic_row(conn.execute("SELECT * FROM topics WHERE id = ?", (topic_id,)).fetchone())


def upsert_topic(conn, t: dict) -> dict:
    ts = now()
    conn.execute(
        """INSERT INTO topics(id, name, description, keywords, sections, glossary, weights, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET name=excluded.name, description=excluded.description,
             keywords=excluded.keywords, sections=excluded.sections, glossary=excluded.glossary,
             weights=excluded.weights, updated_at=excluded.updated_at""",
        (
            t["id"], t["name"], t.get("description", ""),
            json.dumps(t.get("keywords", []), ensure_ascii=False),
            json.dumps(t.get("sections", []), ensure_ascii=False),
            json.dumps(t.get("glossary", {}), ensure_ascii=False),
            json.dumps(t.get("weights", {}), ensure_ascii=False),
            ts, ts,
        ),
    )
    conn.commit()
    return get_topic(conn, t["id"])


# ---------- 업로드 ----------

def get_upload(conn, upload_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM uploads WHERE id = ?", (upload_id,)).fetchone()
    return dict(row) if row else None


def get_upload_by_hash(conn, sha256: str) -> dict | None:
    row = conn.execute("SELECT * FROM uploads WHERE sha256 = ?", (sha256,)).fetchone()
    return dict(row) if row else None


def list_uploads(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM uploads ORDER BY id DESC").fetchall()]


def insert_upload(conn, *, kind, presenter, orig_name, stored_path, sha256, size) -> dict:
    cur = conn.execute(
        """INSERT INTO uploads(kind, presenter, orig_name, stored_path, sha256, size, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (kind, presenter, orig_name, stored_path, sha256, size, now()),
    )
    conn.commit()
    return get_upload(conn, cur.lastrowid)


# ---------- 평가 ----------

def _eval_row(row) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    d["video_scores"] = json.loads(d["video_scores"])
    d["detail"] = json.loads(d["detail"])
    return d


def compute_total(ppt_score, video_scores: dict) -> float | None:
    if ppt_score is None or any(video_scores.get(k) is None for k in VIDEO_ITEMS):
        return None
    return round(float(ppt_score) + sum(float(video_scores[k]) for k in VIDEO_ITEMS), 1)


def insert_evaluation(conn, *, presenter, topic_id, ppt_upload_id, video_upload_id, note="") -> dict:
    ts = now()
    cur = conn.execute(
        """INSERT INTO evaluations(presenter, topic_id, ppt_upload_id, video_upload_id, note, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (presenter, topic_id, ppt_upload_id, video_upload_id, note, ts, ts),
    )
    conn.commit()
    return get_evaluation(conn, cur.lastrowid)


def get_evaluation(conn, eval_id: int) -> dict | None:
    row = conn.execute(
        """SELECT e.*, t.name AS topic_name,
                  (SELECT COALESCE(SUM(tokens), 0) FROM ai_usage u WHERE u.evaluation_id = e.id) AS tokens_used
           FROM evaluations e JOIN topics t ON t.id = e.topic_id WHERE e.id = ?""",
        (eval_id,),
    ).fetchone()
    return _eval_row(row)


def list_evaluations(conn, limit: int | None = None) -> list[dict]:
    sql = """SELECT e.*, t.name AS topic_name,
                    (SELECT COALESCE(SUM(tokens), 0) FROM ai_usage u WHERE u.evaluation_id = e.id) AS tokens_used
             FROM evaluations e JOIN topics t ON t.id = e.topic_id ORDER BY e.id DESC"""
    params: tuple = ()
    if limit:
        sql += " LIMIT ?"
        params = (limit,)
    return [_eval_row(r) for r in conn.execute(sql, params).fetchall()]


def update_evaluation(conn, eval_id: int, fields: dict) -> dict | None:
    cur = get_evaluation(conn, eval_id)
    if cur is None:
        return None
    ppt = fields.get("ppt_score", cur["ppt_score"])
    video = dict(cur["video_scores"])
    video.update({k: v for k, v in (fields.get("video_scores") or {}).items() if k in VIDEO_ITEMS})
    detail = dict(cur["detail"])
    detail.update(fields.get("detail") or {})
    status = fields.get("status", cur["status"])
    note = fields.get("note", cur["note"])
    total = compute_total(ppt, video)
    conn.execute(
        """UPDATE evaluations SET ppt_score=?, video_scores=?, total=?, detail=?, status=?, note=?, updated_at=?
           WHERE id=?""",
        (ppt, json.dumps(video, ensure_ascii=False), total, json.dumps(detail, ensure_ascii=False),
         status, note, now(), eval_id),
    )
    conn.commit()
    return get_evaluation(conn, eval_id)


# ---------- AI 토큰 사용량 ----------

def get_setting(conn, key: str) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else DEFAULT_SETTINGS[key]


def set_setting(conn, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )
    conn.commit()


def month_prefix(ts: datetime | None = None) -> str:
    return (ts or datetime.now(timezone.utc)).strftime("%Y-%m")


def usage_summary(conn, month: str | None = None) -> dict:
    month = month or month_prefix()
    used = conn.execute(
        "SELECT COALESCE(SUM(tokens), 0) FROM ai_usage WHERE substr(created_at, 1, 7) = ?", (month,)
    ).fetchone()[0]
    total = conn.execute("SELECT COALESCE(SUM(tokens), 0) FROM ai_usage").fetchone()[0]
    limit = int(get_setting(conn, "monthly_token_limit"))
    return {
        "month": month,
        "month_tokens": used,
        "monthly_limit": limit,
        "remaining": max(limit - used, 0),
        "per_eval_limit": int(get_setting(conn, "per_eval_token_limit")),
        "all_time_tokens": total,
    }


def record_usage(conn, *, tokens: int, purpose: str, evaluation_id: int | None = None) -> dict:
    conn.execute(
        "INSERT INTO ai_usage(evaluation_id, purpose, tokens, created_at) VALUES (?, ?, ?, ?)",
        (evaluation_id, purpose, tokens, now()),
    )
    conn.commit()
    return usage_summary(conn)


def eval_tokens(conn, evaluation_id: int) -> int:
    return conn.execute(
        "SELECT COALESCE(SUM(tokens), 0) FROM ai_usage WHERE evaluation_id = ?", (evaluation_id,)
    ).fetchone()[0]


def dashboard_stats(conn) -> dict:
    q = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
    return {
        "evaluations": q("SELECT COUNT(*) FROM evaluations"),
        "done": q("SELECT COUNT(*) FROM evaluations WHERE status = 'done'"),
        "avg_total": q("SELECT ROUND(AVG(total), 1) FROM evaluations WHERE total IS NOT NULL"),
        "uploads": q("SELECT COUNT(*) FROM uploads"),
    }

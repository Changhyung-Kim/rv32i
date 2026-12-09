import io
import os
import stat

import pytest


def upload(client, name="kim.pptx", data=b"pptx-bytes", presenter="김OO"):
    return client.post("/api/uploads", files={"file": (name, io.BytesIO(data))}, data={"presenter": presenter})


# ---------- 주제 ----------

def test_seed_topics(client):
    ids = [t["id"] for t in client.get("/api/topics").json()]
    assert ids == ["T01", "T02"]


def test_topic_create_update_and_conflict(client):
    body = {"id": "T03", "name": "RV32I Single-Cycle", "keywords": ["RV32I", "ALU"],
            "weights": {"ppt": 30, "발음": 20, "논리": 20, "용어": 15, "설명": 15}}
    r = client.post("/api/topics", json=body)
    assert r.status_code == 201 and r.json()["keywords"] == ["RV32I", "ALU"]
    assert client.post("/api/topics", json=body).status_code == 409

    body["name"] = "RV32I 싱글사이클"
    assert client.put("/api/topics/T03", json=body).json()["name"] == "RV32I 싱글사이클"
    assert client.put("/api/topics/T03", json={**body, "id": "T04"}).status_code == 422
    assert client.get("/api/topics/T99").status_code == 404


def test_topic_id_validation(client):
    assert client.post("/api/topics", json={"id": "../x", "name": "bad"}).status_code == 422


# ---------- 업로드 (원본 읽기 전용) ----------

def test_upload_stored_read_only_with_hash(client, home):
    r = upload(client)
    assert r.status_code == 201
    u = r.json()
    assert u["kind"] == "ppt" and u["created"] is True and len(u["sha256"]) == 64
    path = home / "originals" / u["stored_path"]
    assert path.read_bytes() == b"pptx-bytes"
    mode = stat.S_IMODE(os.stat(path).st_mode)
    assert mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH) == 0


def test_same_file_is_not_stored_twice(client, home):
    first = upload(client).json()
    again = upload(client, name="renamed.pptx").json()
    assert again["id"] == first["id"] and again["created"] is False
    files = [p for p in (home / "originals").rglob("*") if p.is_file()]
    assert len(files) == 1


def test_upload_rejects_unknown_type(client, home):
    assert upload(client, name="run.exe").status_code == 415
    assert not [p for p in (home / "originals").rglob("*") if p.is_file()]


def test_upload_name_is_sanitized(client, home):
    u = upload(client, name="..\\..\\evil:name.pptx").json()
    path = (home / "originals" / u["stored_path"]).resolve()
    assert (home / "originals").resolve() in path.parents
    assert ":" not in path.name


def test_no_endpoint_modifies_or_deletes_uploads(client):
    uid = upload(client).json()["id"]
    for method in ("put", "patch", "delete"):
        assert getattr(client, method)(f"/api/uploads/{uid}").status_code == 405


# ---------- 평가 ----------

def test_evaluation_flow_and_total(client):
    ppt = upload(client).json()["id"]
    video = upload(client, name="kim.mp4", data=b"video").json()["id"]
    r = client.post("/api/evaluations", json={"presenter": "김OO", "topic_id": "T01",
                                               "ppt_upload_id": ppt, "video_upload_id": video})
    assert r.status_code == 201
    e = r.json()
    assert e["status"] == "pending" and e["total"] is None

    e = client.patch(f"/api/evaluations/{e['id']}", json={"ppt_score": 27, "video_scores": {"발음": 15, "논리": 14}}).json()
    assert e["total"] is None  # 영상 4개 항목이 다 채워져야 총점 계산
    e = client.patch(f"/api/evaluations/{e['id']}",
                     json={"video_scores": {"용어": 13, "설명": 13, "엉뚱한": 99}, "status": "done"}).json()
    assert e["total"] == 82 and e["status"] == "done"
    assert "엉뚱한" not in e["video_scores"]

    assert [x["id"] for x in client.get("/api/evaluations").json()] == [e["id"]]


def test_evaluation_validation(client):
    video = upload(client, name="v.mp4", data=b"v").json()["id"]
    assert client.post("/api/evaluations", json={"presenter": "a", "topic_id": "T99"}).status_code == 404
    assert client.post("/api/evaluations", json={"presenter": "a", "topic_id": "T01", "ppt_upload_id": video}).status_code == 422
    assert client.post("/api/evaluations", json={"presenter": "a", "topic_id": "T01", "ppt_upload_id": 999}).status_code == 404
    assert client.patch("/api/evaluations/999", json={"ppt_score": 1}).status_code == 404
    e = client.post("/api/evaluations", json={"presenter": "a", "topic_id": "T01"}).json()
    assert client.patch(f"/api/evaluations/{e['id']}", json={"status": "weird"}).status_code == 422
    assert client.patch(f"/api/evaluations/{e['id']}", json={"ppt_score": -1}).status_code == 422


def test_analysis_endpoints_are_stubs(client):
    e = client.post("/api/evaluations", json={"presenter": "a", "topic_id": "T02"}).json()
    for kind in ("ppt", "video"):
        r = client.post(f"/api/evaluations/{e['id']}/analyze/{kind}")
        assert r.status_code == 501 and r.json()["status"] == "not_implemented"


# ---------- AI 토큰 사용량 ----------

def test_usage_counter_and_limits(client):
    assert client.get("/api/usage").json()["month_tokens"] == 0
    e = client.post("/api/evaluations", json={"presenter": "a", "topic_id": "T01"}).json()

    s = client.post("/api/usage", json={"tokens": 1840, "purpose": "논리/설명 코멘트", "evaluation_id": e["id"]}).json()
    assert s["month_tokens"] == 1840 and s["remaining"] == 200000 - 1840
    assert client.get(f"/api/evaluations/{e['id']}").json()["tokens_used"] == 1840

    # 평가 1건 한도(3000) 초과
    assert client.post("/api/usage", json={"tokens": 2000, "purpose": "x", "evaluation_id": e["id"]}).status_code == 429
    # 월 한도 초과
    client.put("/api/usage/settings", json={"monthly_token_limit": 2000})
    assert client.post("/api/usage", json={"tokens": 500, "purpose": "x"}).status_code == 429
    assert client.post("/api/usage", json={"tokens": 100, "purpose": "x"}).json()["month_tokens"] == 1940
    assert client.post("/api/usage", json={"tokens": -1, "purpose": "x"}).status_code == 422


def test_data_persists_across_restart(home):
    from fastapi.testclient import TestClient
    from app.config import load_settings
    from app.main import create_app

    app = create_app(load_settings(home))
    with TestClient(app) as c:
        c.post("/api/usage", json={"tokens": 10, "purpose": "x"})
    app.state.conn.close()
    app = create_app(load_settings(home))
    with TestClient(app) as c:
        assert c.get("/api/usage").json()["all_time_tokens"] == 10
        assert len(c.get("/api/topics").json()) == 2
    app.state.conn.close()

import io


def test_pages_render(client):
    for path, text in (("/", "대시보드"), ("/new", "새 평가 등록"), ("/results", "평가 결과"),
                       ("/topics", "주제 관리"), ("/usage", "AI 사용량")):
        r = client.get(path)
        assert r.status_code == 200, path
        assert text in r.text


def test_new_evaluation_form_to_result_page(client, home):
    r = client.post("/new", data={"presenter": "이OO", "topic_id": "T02"},
                    files={"ppt": ("lee.pptx", io.BytesIO(b"p")), "video": ("lee.mkv", io.BytesIO(b"v"))},
                    follow_redirects=False)
    assert r.status_code == 303
    page = client.get(r.headers["location"])
    assert "이OO" in page.text and "lee.pptx" in page.text and "lee.mkv" in page.text

    eid = r.headers["location"].rsplit("/", 1)[1]
    r = client.post(f"/results/{eid}/scores", data={"ppt_score": "22", "v_발음": "12", "v_논리": "13",
                                                    "v_용어": "12", "v_설명": "12", "status": "done", "note": ""},
                    follow_redirects=False)
    assert r.status_code == 303
    e = client.get(f"/api/evaluations/{eid}").json()
    assert e["total"] == 71 and e["status"] == "done"
    assert "71" in client.get("/").text


def test_new_form_wrong_slot_stores_nothing(client, home):
    r = client.post("/new", data={"presenter": "x", "topic_id": "T01"},
                    files={"ppt": ("a.pptx", io.BytesIO(b"p")), "video": ("b.pptx", io.BytesIO(b"q"))})
    assert r.status_code == 200 and "올릴 수 없는 형식" in r.text
    assert client.get("/api/uploads").json() == []


def test_topic_form_save(client):
    r = client.post("/topics", data={"topic_id": "T03", "name": "RV32I", "keywords": "RV32I, ALU",
                                     "sections": "개요, 결론", "glossary": "driver: 모니터가 값을 넣는다",
                                     "weights": "ppt=30, 발음=20"}, follow_redirects=False)
    assert r.status_code == 303
    t = client.get("/api/topics/T03").json()
    assert t["keywords"] == ["RV32I", "ALU"] and t["glossary"] == {"driver": "모니터가 값을 넣는다"}
    assert t["weights"] == {"ppt": 30, "발음": 20}
    assert "T03" in client.get("/topics?edit=T03").text


def test_usage_settings_form(client):
    client.post("/usage/settings", data={"monthly_token_limit": "50000", "per_eval_token_limit": "2000"})
    s = client.get("/api/usage").json()
    assert s["monthly_limit"] == 50000 and s["per_eval_limit"] == 2000

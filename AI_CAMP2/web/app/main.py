"""UVM 발표 평가기 관리 웹서버 (FastAPI + SQLite).

화면: 대시보드 / 새 평가 / 평가 결과 / 주제 관리 / AI 사용량
API : /api/...  (JSON)

영상 분석(STT, LLM 코멘트)은 아직 뼈대만 있다. 해당 엔드포인트는 501을 돌려준다.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from . import db, storage
from .config import Settings, load_settings

APP_DIR = Path(__file__).resolve().parent


# ---------- 요청 모델 ----------

class TopicIn(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,20}$")
    name: str = Field(min_length=1)
    description: str = ""
    keywords: list[str] = []
    sections: list[str] = []
    glossary: dict[str, str] = {}
    weights: dict[str, float] = {}


class EvaluationIn(BaseModel):
    presenter: str = Field(min_length=1)
    topic_id: str
    ppt_upload_id: Optional[int] = None
    video_upload_id: Optional[int] = None
    note: str = ""


class EvaluationPatch(BaseModel):
    ppt_score: Optional[float] = Field(default=None, ge=0)
    video_scores: Optional[dict[str, float]] = None
    status: Optional[str] = Field(default=None, pattern=r"^(pending|analyzing|done|review)$")
    detail: Optional[dict] = None
    note: Optional[str] = None


class UsageIn(BaseModel):
    tokens: int = Field(ge=0)
    purpose: str = Field(min_length=1)
    evaluation_id: Optional[int] = None


class UsageSettingsIn(BaseModel):
    monthly_token_limit: Optional[int] = Field(default=None, ge=0)
    per_eval_token_limit: Optional[int] = Field(default=None, ge=0)


STATUS_LABEL = {"pending": ("대기", "warn"), "analyzing": ("분석중", "warn"), "done": ("완료", "ok"), "review": ("확인 필요", "bad")}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    settings.ensure_dirs()
    conn = db.connect(settings.db_path)
    db.init_db(conn)

    app = FastAPI(title="UVM 발표 평가기", version="0.1.0")
    app.state.settings = settings
    app.state.conn = conn
    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    templates = Jinja2Templates(directory=APP_DIR / "templates")
    templates.env.globals["status_label"] = STATUS_LABEL
    templates.env.globals["video_items"] = db.VIDEO_ITEMS
    templates.env.globals["home_path"] = str(settings.home)

    def get_conn() -> sqlite3.Connection:
        return app.state.conn

    def render(request: Request, name: str, tab: str, **ctx):
        return templates.TemplateResponse(request, name, {"tab": tab, **ctx})

    # ---------- 공통 동작 ----------

    def require_topic(conn, topic_id: str) -> dict:
        t = db.get_topic(conn, topic_id)
        if t is None:
            raise HTTPException(404, f"주제 {topic_id} 가 없습니다")
        return t

    def require_eval(conn, eval_id: int) -> dict:
        e = db.get_evaluation(conn, eval_id)
        if e is None:
            raise HTTPException(404, f"평가 {eval_id} 가 없습니다")
        return e

    def check_upload(conn, upload_id: int | None, kind: str) -> None:
        if upload_id is None:
            return
        u = db.get_upload(conn, upload_id)
        if u is None:
            raise HTTPException(404, f"업로드 {upload_id} 가 없습니다")
        if u["kind"] != kind:
            raise HTTPException(422, f"업로드 {upload_id} 는 {kind} 파일이 아닙니다")

    def store_upload(conn, file: UploadFile, presenter: str, expect: str | None = None) -> tuple[dict, bool]:
        try:
            kind = storage.kind_for(file.filename or "")
        except storage.StorageError as e:
            raise HTTPException(415, str(e))
        if expect and kind != expect:
            label = "발표 자료" if expect == "ppt" else "발표 영상"
            raise HTTPException(422, f"{file.filename} 은(는) {label} 칸에 올릴 수 없는 형식입니다")
        rel, digest, size = storage.save_original(
            file.file, file.filename or "file", settings.originals_dir,
            is_known=lambda h: db.get_upload_by_hash(conn, h) is not None,
        )
        if rel is None:
            return db.get_upload_by_hash(conn, digest), False
        return db.insert_upload(conn, kind=kind, presenter=presenter, orig_name=file.filename or "file",
                                stored_path=rel, sha256=digest, size=size), True

    def create_eval(conn, body: EvaluationIn) -> dict:
        require_topic(conn, body.topic_id)
        check_upload(conn, body.ppt_upload_id, "ppt")
        check_upload(conn, body.video_upload_id, "video")
        return db.insert_evaluation(conn, presenter=body.presenter, topic_id=body.topic_id,
                                    ppt_upload_id=body.ppt_upload_id, video_upload_id=body.video_upload_id,
                                    note=body.note)

    def add_usage(conn, body: UsageIn) -> dict:
        if body.evaluation_id is not None:
            require_eval(conn, body.evaluation_id)
            per_eval = int(db.get_setting(conn, "per_eval_token_limit"))
            if db.eval_tokens(conn, body.evaluation_id) + body.tokens > per_eval:
                raise HTTPException(429, f"평가 1건 토큰 한도({per_eval})를 넘습니다")
        s = db.usage_summary(conn)
        if s["month_tokens"] + body.tokens > s["monthly_limit"]:
            raise HTTPException(429, f"이번 달 토큰 한도({s['monthly_limit']})를 넘습니다")
        return db.record_usage(conn, tokens=body.tokens, purpose=body.purpose, evaluation_id=body.evaluation_id)

    # ---------- API: 상태 ----------

    @app.get("/api/health")
    def health():
        return {"ok": True}

    # ---------- API: 주제 ----------

    @app.get("/api/topics")
    def api_topics(conn=Depends(get_conn)):
        return db.list_topics(conn)

    @app.get("/api/topics/{topic_id}")
    def api_topic(topic_id: str, conn=Depends(get_conn)):
        return require_topic(conn, topic_id)

    @app.post("/api/topics", status_code=201)
    def api_topic_create(body: TopicIn, conn=Depends(get_conn)):
        if db.get_topic(conn, body.id):
            raise HTTPException(409, f"주제 {body.id} 가 이미 있습니다")
        return db.upsert_topic(conn, body.model_dump())

    @app.put("/api/topics/{topic_id}")
    def api_topic_update(topic_id: str, body: TopicIn, conn=Depends(get_conn)):
        require_topic(conn, topic_id)
        if body.id != topic_id:
            raise HTTPException(422, "주제 ID는 바꿀 수 없습니다")
        return db.upsert_topic(conn, body.model_dump())

    # ---------- API: 업로드 (원본 읽기 전용, 수정·삭제 엔드포인트 없음) ----------

    @app.get("/api/uploads")
    def api_uploads(conn=Depends(get_conn)):
        return db.list_uploads(conn)

    @app.get("/api/uploads/{upload_id}")
    def api_upload(upload_id: int, conn=Depends(get_conn)):
        u = db.get_upload(conn, upload_id)
        if u is None:
            raise HTTPException(404, f"업로드 {upload_id} 가 없습니다")
        return u

    @app.post("/api/uploads", status_code=201)
    def api_upload_create(file: UploadFile = File(...), presenter: str = Form(...), conn=Depends(get_conn)):
        u, created = store_upload(conn, file, presenter)
        return {**u, "created": created}

    # ---------- API: 평가 ----------

    @app.get("/api/evaluations")
    def api_evals(conn=Depends(get_conn)):
        return db.list_evaluations(conn)

    @app.get("/api/evaluations/{eval_id}")
    def api_eval(eval_id: int, conn=Depends(get_conn)):
        return require_eval(conn, eval_id)

    @app.post("/api/evaluations", status_code=201)
    def api_eval_create(body: EvaluationIn, conn=Depends(get_conn)):
        return create_eval(conn, body)

    @app.patch("/api/evaluations/{eval_id}")
    def api_eval_patch(eval_id: int, body: EvaluationPatch, conn=Depends(get_conn)):
        require_eval(conn, eval_id)
        return db.update_evaluation(conn, eval_id, body.model_dump(exclude_none=True))

    @app.post("/api/evaluations/{eval_id}/analyze/ppt", status_code=501)
    def api_analyze_ppt(eval_id: int, conn=Depends(get_conn)):
        require_eval(conn, eval_id)
        return {"status": "not_implemented", "detail": "PPT 구성 검사기는 아직 연결되지 않았습니다"}

    @app.post("/api/evaluations/{eval_id}/analyze/video", status_code=501)
    def api_analyze_video(eval_id: int, conn=Depends(get_conn)):
        require_eval(conn, eval_id)
        return {"status": "not_implemented", "detail": "영상 분석(오디오 추출, STT, LLM 코멘트)은 아직 구현되지 않았습니다"}

    # ---------- API: AI 토큰 사용량 ----------

    @app.get("/api/usage")
    def api_usage(conn=Depends(get_conn)):
        return db.usage_summary(conn)

    @app.post("/api/usage", status_code=201)
    def api_usage_add(body: UsageIn, conn=Depends(get_conn)):
        return add_usage(conn, body)

    @app.put("/api/usage/settings")
    def api_usage_settings(body: UsageSettingsIn, conn=Depends(get_conn)):
        for k, v in body.model_dump(exclude_none=True).items():
            db.set_setting(conn, k, str(v))
        return db.usage_summary(conn)

    # ---------- 화면 ----------

    @app.get("/", response_class=HTMLResponse)
    def page_dashboard(request: Request, conn=Depends(get_conn)):
        return render(request, "dashboard.html", "dash", stats=db.dashboard_stats(conn),
                      usage=db.usage_summary(conn), evals=db.list_evaluations(conn, limit=20))

    @app.get("/new", response_class=HTMLResponse)
    def page_new(request: Request, conn=Depends(get_conn)):
        return render(request, "new.html", "new", topics=db.list_topics(conn), error=None)

    @app.post("/new")
    def page_new_submit(
        request: Request,
        presenter: str = Form(...),
        topic_id: str = Form(...),
        ppt: Optional[UploadFile] = File(None),
        video: Optional[UploadFile] = File(None),
        conn=Depends(get_conn),
    ):
        try:
            require_topic(conn, topic_id)
            files = [(field, f, kind) for field, f, kind in
                     (("ppt_upload_id", ppt, "ppt"), ("video_upload_id", video, "video")) if f is not None and f.filename]
            # 하나라도 형식이 틀리면 아무것도 저장하지 않는다
            for _, f, kind in files:
                try:
                    actual = storage.kind_for(f.filename)
                except storage.StorageError as exc:
                    raise HTTPException(415, str(exc))
                if actual != kind:
                    label = "발표 자료" if kind == "ppt" else "발표 영상"
                    raise HTTPException(422, f"{f.filename} 은(는) {label} 칸에 올릴 수 없는 형식입니다")
            ids = {field: store_upload(conn, f, presenter, expect=kind)[0]["id"] for field, f, kind in files}
            e = create_eval(conn, EvaluationIn(presenter=presenter, topic_id=topic_id, **ids))
        except HTTPException as exc:
            return render(request, "new.html", "new", topics=db.list_topics(conn), error=exc.detail)
        return RedirectResponse(f"/results/{e['id']}", status_code=303)

    @app.get("/results", response_class=HTMLResponse)
    def page_results(request: Request, conn=Depends(get_conn)):
        return render(request, "results.html", "result", evals=db.list_evaluations(conn))

    @app.get("/results/{eval_id}", response_class=HTMLResponse)
    def page_result(request: Request, eval_id: int, conn=Depends(get_conn)):
        e = require_eval(conn, eval_id)
        topic = db.get_topic(conn, e["topic_id"])
        video_max = sum(float(topic["weights"].get(k, 0)) for k in db.VIDEO_ITEMS)
        return render(request, "result.html", "result", e=e, topic=topic, video_max=video_max,
                      ppt=db.get_upload(conn, e["ppt_upload_id"]) if e["ppt_upload_id"] else None,
                      video=db.get_upload(conn, e["video_upload_id"]) if e["video_upload_id"] else None)

    @app.post("/results/{eval_id}/scores")
    async def page_result_scores(request: Request, eval_id: int, conn=Depends(get_conn)):
        require_eval(conn, eval_id)
        form = await request.form()

        def num(key):
            v = (form.get(key) or "").strip()
            return float(v) if v else None

        try:
            patch = EvaluationPatch(
                ppt_score=num("ppt_score"),
                video_scores={k: num(f"v_{k}") for k in db.VIDEO_ITEMS if num(f"v_{k}") is not None},
                status=form.get("status") or None,
                note=form.get("note"),
            )
        except ValueError:
            raise HTTPException(422, "점수는 0 이상의 숫자로 입력합니다")
        db.update_evaluation(conn, eval_id, patch.model_dump(exclude_none=True))
        return RedirectResponse(f"/results/{eval_id}", status_code=303)

    @app.get("/topics", response_class=HTMLResponse)
    def page_topics(request: Request, edit: Optional[str] = None, conn=Depends(get_conn)):
        topics = db.list_topics(conn)
        current = db.get_topic(conn, edit) if edit else (topics[0] if topics else None)
        return render(request, "topics.html", "topic", topics=topics, current=current)

    @app.post("/topics")
    def page_topics_save(
        topic_id: str = Form(...),
        name: str = Form(...),
        description: str = Form(""),
        keywords: str = Form(""),
        sections: str = Form(""),
        glossary: str = Form(""),
        weights: str = Form(""),
        conn=Depends(get_conn),
    ):
        split = lambda s: [x.strip() for x in s.split(",") if x.strip()]  # noqa: E731
        gl = {}
        for line in glossary.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                gl[k.strip()] = v.strip()
        w = {}
        for part in split(weights):
            if "=" in part:
                k, v = part.split("=", 1)
                try:
                    w[k.strip()] = float(v)
                except ValueError:
                    raise HTTPException(422, f"배점 형식이 잘못되었습니다: {part}")
        try:
            body = TopicIn(id=topic_id.strip(), name=name.strip(), description=description.strip(),
                           keywords=split(keywords), sections=split(sections), glossary=gl, weights=w)
        except ValueError:
            raise HTTPException(422, "주제 ID는 영문·숫자·_·- 로 20자 이내입니다")
        db.upsert_topic(conn, body.model_dump())
        return RedirectResponse(f"/topics?edit={body.id}", status_code=303)

    @app.get("/usage", response_class=HTMLResponse)
    def page_usage(request: Request, conn=Depends(get_conn)):
        rows = conn.execute(
            "SELECT u.*, e.presenter FROM ai_usage u LEFT JOIN evaluations e ON e.id = u.evaluation_id "
            "ORDER BY u.id DESC LIMIT 50"
        ).fetchall()
        return render(request, "usage.html", "cost", usage=db.usage_summary(conn), rows=[dict(r) for r in rows])

    @app.post("/usage/settings")
    def page_usage_settings(monthly_token_limit: int = Form(...), per_eval_token_limit: int = Form(...),
                            conn=Depends(get_conn)):
        api_usage_settings(UsageSettingsIn(monthly_token_limit=monthly_token_limit,
                                           per_eval_token_limit=per_eval_token_limit), conn)
        return RedirectResponse("/usage", status_code=303)

    return app


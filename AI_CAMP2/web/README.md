# 관리 웹서버 (FastAPI + SQLite)

`mockup/index.html` 화면을 실제로 동작하게 만든 첫 뼈대입니다. 주제(루브릭), 원본 업로드, 평가 결과, AI 토큰 사용량을 SQLite 한 파일로 관리합니다.
PPT 구성 검사와 영상 분석(오디오 추출, STT, LLM 코멘트)은 아직 연결하지 않았고, 해당 API는 `501 Not Implemented`를 돌려줍니다. 그동안 점수는 결과 화면에서 직접 입력합니다.

## 실행 (Windows PowerShell)

Python 3.10 이상이 필요합니다.

```powershell
cd D:\AI_CLAUDE\AI_CAMP2\web
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:create_app --factory --port 8000
```

브라우저에서 http://127.0.0.1:8000 을 엽니다. 다른 PC에서 접속하게 하려면 `--host 0.0.0.0`을 붙입니다(인증이 없으므로 내부망에서만 씁니다).

데이터 위치는 기본으로 `web\`의 상위 폴더(`AI_CAMP2\`)입니다. 다른 곳을 쓰려면 실행 전에 지정합니다.

```powershell
$env:AI_CAMP2_HOME = "D:\AI_CLAUDE\AI_CAMP2"
```

| 폴더/파일 | 내용 |
|---|---|
| `originals\YYYY-MM\` | 올린 원본 PPT·영상. 파일명은 `해시앞12자리_원래이름` |
| `data\camp2.db` | SQLite DB (주제, 업로드, 평가, 토큰 기록, 설정) |

처음 실행하면 폴더와 DB를 만들고 주제 T01(10000진 카운터), T02(UART + ASCII Decoder)를 넣습니다.

## 테스트

```powershell
pip install -r requirements-dev.txt
python -m pytest
```

테스트는 임시 폴더에 DB와 originals를 따로 만들어 쓰므로 실제 데이터에 영향이 없습니다.

## 원본 보호 규칙

- 업로드한 파일은 `originals\` 아래에 한 번만 쓰고 바로 읽기 전용 속성으로 바꿉니다.
- 같은 내용(SHA-256이 같은 파일)을 다시 올리면 새로 저장하지 않고 기존 기록을 씁니다.
- 업로드를 수정하거나 삭제하는 API와 코드는 없습니다. 분석은 앞으로 `work\` 아래 복사본으로만 합니다.
- 허용 형식: 발표 자료 `.pptx .ppt .pdf`, 영상 `.mp4 .mkv .mov .avi .webm`

## 화면

| 주소 | 화면 |
|---|---|
| `/` | 대시보드: 평가 수, 평균 점수, 이번 달 AI 토큰, 최근 평가 |
| `/new` | 새 평가: 발표자, 주제, PPT·영상 업로드 |
| `/results`, `/results/{id}` | 평가 목록과 상세. 점수 입력·수동 보정, 상태, 메모 |
| `/topics` | 주제 목록과 루브릭(키워드, 필수 섹션, 용어사전, 배점) 편집 |
| `/usage` | AI 토큰 사용량, 월 한도·평가 1건 한도 설정, 최근 호출 기록 |

## API

`http://127.0.0.1:8000/docs` 에서 전체 목록을 보고 바로 호출해 볼 수 있습니다.

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET/POST | `/api/topics` | 주제 목록 / 추가 |
| GET/PUT | `/api/topics/{id}` | 주제 조회 / 루브릭 수정 (ID 변경 불가) |
| GET/POST | `/api/uploads` | 업로드 목록 / 원본 업로드 (`file`, `presenter` 폼 필드) |
| GET | `/api/uploads/{id}` | 업로드 조회 |
| GET/POST | `/api/evaluations` | 평가 목록 / 생성 |
| GET/PATCH | `/api/evaluations/{id}` | 평가 조회 / 점수·상태·메모 수정 |
| POST | `/api/evaluations/{id}/analyze/ppt` | PPT 구성 검사 (미구현, 501) |
| POST | `/api/evaluations/{id}/analyze/video` | 영상 분석 (미구현, 501) |
| GET/POST | `/api/usage` | 토큰 사용 요약 / 사용 기록 추가 |
| PUT | `/api/usage/settings` | 월 한도, 평가 1건 한도 변경 |

### 점수 규칙

- 총점 = PPT 점수 + 영상 4개 항목(발음, 논리, 용어, 설명) 합. 다섯 칸이 모두 채워져야 계산합니다.
- 기본 배점은 PPT 30 / 발음 20 / 논리 20 / 용어 15 / 설명 15 이고, 주제마다 바꿀 수 있습니다.

### AI 토큰 카운터

평가 엔진이 LLM을 호출한 뒤 `POST /api/usage` 로 사용량을 기록합니다.

```json
{"tokens": 1840, "purpose": "논리/설명 코멘트", "evaluation_id": 1}
```

기록하면 이번 달 한도(기본 200,000)나 평가 1건 한도(기본 3,000)를 넘는 경우 `429`로 거절합니다. 엔진은 LLM 호출 **전에** `GET /api/usage`의 `remaining`을 보고 호출 여부를 정하는 방식으로 쓰면 됩니다.

## 코드 구조

```
web/
├─ app/
│  ├─ main.py       # 라우트(화면 + API), create_app()
│  ├─ db.py         # SQLite 스키마와 조회·저장 함수
│  ├─ storage.py    # 원본 저장 (해시, 읽기 전용, 중복 방지)
│  ├─ config.py     # 경로 설정 (AI_CAMP2_HOME)
│  ├─ templates/    # 화면 (Jinja2)
│  └─ static/       # 목업에서 가져온 CSS
├─ tests/           # pytest
├─ requirements.txt
└─ requirements-dev.txt
```

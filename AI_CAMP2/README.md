# AI_CAMP2 · UVM 발표 평가 자동 검증기 (목업)

## 목적

UVM 검증 과제 발표(PPT + 발표 영상)를 정해진 루브릭으로 평가하고, 피드백을 자동으로 만들어 주는 도구의 **화면 목업**입니다.
아직 평가 엔진은 없으며, 화면 구성과 사용 흐름을 먼저 확정하기 위한 단일 HTML 파일입니다.

### 평가 대상 주제

| ID | 주제 | 평가 포인트 |
|----|------|-------------|
| T01 | 10000진 카운터 | 제어부(Control Unit) / 데이터패스(Data Path) 구조 설명, RTL·TB·UVM 구성 |
| T02 | UART + ASCII 디코더 | 송수신 동작, ASCII 디코딩 로직, RTL·TB·UVM 구성 |

### 발표 영상 평가 항목 (4개)

1. **발음** – 전달이 또렷한가
2. **논리** – 설명 순서와 흐름이 자연스러운가
3. **용어** – UVM·디지털 설계 용어를 정확히 쓰는가
4. **설명** – 구조와 동작을 이해할 수 있게 설명하는가

PPT는 주제별 구성 체크리스트로, 영상은 위 4개 항목과 타임라인 피드백으로 평가합니다.

## 목업 화면 구성

`mockup/index.html` 하나에 아래 화면이 들어 있습니다. 서버나 빌드 없이 브라우저로 바로 열면 됩니다.

- **대시보드** – 최근 평가 목록
- **새 평가 등록** – 파일 업로드 → 주제 선택 → 평가 항목 선택
- **평가 결과** – PPT 체크리스트, 영상 4개 항목 점수, 타임라인 피드백
- **주제 관리** – 등록 주제 목록, 주제별 루브릭 편집
- **AI 절감 파이프라인 · 설정** – 처리 흐름, AI 사용 정책(토큰 한도, transcript 압축, 해시 캐시, 로컬 점수로 AI 생략)

## 폴더 구조

현재 저장소에 있는 것:

```
AI_CAMP2/
├─ README.md        # 이 문서
├─ mockup/
│  └─ index.html    # 단일 파일 HTML 목업 (CSS/JS 내장)
└─ web/             # 관리 웹서버 (FastAPI + SQLite). 실행 방법은 web/README.md
```

구현 단계에서 로컬 작업 폴더는 아래 구조를 목표로 합니다 (목업의 설정 화면에도 같은 구조가 나옵니다).

```
D:\AI_CLAUDE\AI_CAMP2\
├─ mockup\         # 이 목업
├─ originals\      # 원본 PPT/영상 (읽기 전용, 수정 금지)
├─ work\           # 추출 wav, STT json, 임시 파일
├─ topics\
│  ├─ T01_counter10000\  rubric.yaml  rtl\ tb\ uvm\
│  └─ T02_uart_ascii\    rubric.yaml  rtl\ tb\ uvm\
├─ reports\        # 평가 결과 json / pdf
├─ cache\          # sha256 → AI 응답
├─ app\            # 평가 엔진 (python)
└─ web\            # 관리 웹서버 (FastAPI + 이 화면)
```

`originals\`, `work\`, `reports\`, `cache\`는 발표 자료와 생성물이 들어가는 곳이라 저장소에 올리지 않습니다.

## 로컬에 배치하기 (D:\AI_CLAUDE\AI_CAMP2)

### 방법 1. 이 폴더만 복사

1. 저장소를 받습니다 (ZIP 다운로드 또는 `git clone`).
2. 저장소 안의 `AI_CAMP2` 폴더를 통째로 `D:\AI_CLAUDE\` 아래에 복사합니다.
3. 결과: `D:\AI_CLAUDE\AI_CAMP2\mockup\index.html`

PowerShell 예시:

```powershell
git clone https://github.com/Changhyung-Kim/rv32i.git D:\temp\rv32i
New-Item -ItemType Directory -Force D:\AI_CLAUDE | Out-Null
Copy-Item -Recurse D:\temp\rv32i\AI_CAMP2 D:\AI_CLAUDE\
```

### 방법 2. sparse checkout으로 AI_CAMP2만 받기 (git 연동 유지)

```powershell
git clone --filter=blob:none --sparse https://github.com/Changhyung-Kim/rv32i.git D:\AI_CLAUDE\rv32i
cd D:\AI_CLAUDE\rv32i
git sparse-checkout set AI_CAMP2
```

이 경우 경로가 `D:\AI_CLAUDE\rv32i\AI_CAMP2`가 됩니다. 꼭 `D:\AI_CLAUDE\AI_CAMP2`여야 한다면 방법 1을 쓰거나 바로가기(정션)를 만듭니다.

```powershell
New-Item -ItemType Junction -Path D:\AI_CLAUDE\AI_CAMP2 -Target D:\AI_CLAUDE\rv32i\AI_CAMP2
```

### 목업 열기

`D:\AI_CLAUDE\AI_CAMP2\mockup\index.html`을 더블클릭하거나 브라우저로 끌어다 놓으면 됩니다.

배치한 뒤 `originals\`, `work\`, `topics\`, `reports\`, `cache\` 폴더는 필요할 때 위 구조대로 직접 만듭니다.

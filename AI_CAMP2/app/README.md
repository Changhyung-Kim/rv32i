# pptcheck · PPT 구성 로컬 검사기

발표 PPT(.pptx)가 주제별 필수 섹션을 갖췄는지 **로컬 규칙만으로** 검사하고, 목업의 "PPT 구성 체크리스트"와 같은 모양의 리포트를 JSON + Markdown으로 만듭니다.

- AI 호출 없음 (python-pptx로 텍스트·이미지 수만 읽음)
- **원본 파일은 수정하지 않음**: `rb`로 한 번 읽어 메모리에서 파싱하고 저장하지 않습니다. 검사 전후 크기·수정 시각·SHA-256을 비교해 리포트의 `source.unchanged`에 기록합니다.
- 주제별 루브릭은 `AI_CAMP2/topics/<주제폴더>/rubric.yaml`(또는 `.json`). 폴더를 추가하면 새 주제가 바로 인식됩니다.

## 설치

Python 3.9 이상.

```powershell
cd D:\AI_CLAUDE\AI_CAMP2\app
pip install -r requirements.txt
```

## 사용법

`app` 폴더에서 실행합니다.

```powershell
# 주제 자동 판정 → originals\2026-11\reports\ 에 리포트 작성
python -m pptcheck check D:\AI_CLAUDE\AI_CAMP2\originals\2026-11\kim_ppt.pptx

# 주제 지정, 리포트 폴더 지정
python -m pptcheck check kim_ppt.pptx --topic T01 --out D:\AI_CLAUDE\AI_CAMP2\reports

# 폴더 안의 .pptx 전부 (PowerPoint 잠금 파일 ~$*.pptx 는 건너뜀)
python -m pptcheck check D:\AI_CLAUDE\AI_CAMP2\originals\2026-11 --out ..\reports

# 화면으로만 보기
python -m pptcheck check kim_ppt.pptx --stdout

python -m pptcheck topics                              # 등록된 주제 목록
python -m pptcheck validate ..\topics\T01_counter10000\rubric.yaml   # 루브릭 형식 검사
```

| 옵션 | 설명 |
|---|---|
| `--topic T01` | 주제 지정. 기본 `auto`는 PPT 전체 텍스트의 주제 키워드 등장 횟수로 판정합니다. 지정한 주제와 판정 결과가 다르면 리포트에 경고가 붙습니다. |
| `--out DIR` | 리포트 폴더. 기본은 입력 파일 옆 `reports\` |
| `--topics DIR` / `--rubric FILE` | 다른 주제 폴더 또는 루브릭 파일 하나 사용 |
| `--strict` | "없음" 섹션이 있으면 종료 코드 1 (일괄 처리용) |

종료 코드: 0 정상, 1 `--strict`에서 누락 섹션 있음, 2 입력/루브릭 오류.

리포트 파일 이름은 `<원본이름>.<주제ID>.json` / `.md` 입니다.

### Markdown 리포트 예시

```
## PPT 구성 체크리스트

| 필수 섹션 | 슬라이드 | 결과 |
|---|---|---|
| 개요 / 설계 목표 | 2 | ✅ 있음 |
| Block Diagram (CU / DP 분리) | 3–4 | ✅ 있음 |
| FSM 상태도 | 5 | ✅ 있음 |
| UVM 구조 (env/agent/driver/monitor/scoreboard) | 7 | ⚠️ monitor 누락 |
| 시뮬레이션 파형 / 결과 | 9–10 | ✅ 있음 |
| Coverage 리포트 | - | ❌ 없음 |
| 결론 / 트러블슈팅 | 12 | ✅ 있음 |

슬라이드 13장 · 글자 과다 슬라이드 1장(#6) · 이미지 없는 슬라이드 8장(...)
```

JSON에는 같은 내용과 함께 섹션별 매칭 키워드, 하위 항목 결과, 슬라이드별 제목·글자 수·이미지 수, 주제 판정 점수가 들어갑니다. 웹서버나 다른 도구는 JSON을 읽으면 됩니다.

## 판정 규칙

1. 슬라이드마다 **제목**과 **본문**(텍스트 상자, 그룹 안 도형, 표 셀)을 읽습니다. 제목 자리표시자가 없으면 가장 위쪽 텍스트 상자의 첫 줄을 제목으로 봅니다. 발표자 노트는 판정에 쓰지 않습니다.
2. 섹션 키워드가 **제목**에 있는 슬라이드를 그 섹션으로 봅니다. 제목에서 하나도 못 찾으면 본문에서 찾고, 이때는 "제목이 아닌 본문에서만 찾음" 메모가 붙습니다.
3. 결과
   - ✅ **있음**: 찾았고 아래 조건을 모두 만족
   - ⚠️ **보완**: 찾았지만 하위 항목(`items`)이 빠졌거나(예: `monitor 누락`), `require_image`인데 그림/차트가 없음(`그림 없음`)
   - ❌ **없음**: 해당 슬라이드 없음
4. 점수 = PPT 배점 × Σ(weight × 결과점수) / Σweight. 결과점수는 있음 1, 보완 0.5, 없음 0.
5. 키워드는 대소문자를 가리지 않고, 띄어쓰기는 공백·`_`·`-`·붙여쓰기 모두 맞는 것으로 봅니다(`data path` = `datapath` = `data_path`). 영문/숫자로 끝나는 키워드는 단어 경계를 지킵니다(`CU`는 `CUDA`에 안 걸림, `env`는 `uvm_env`에 걸림).
6. 1번 슬라이드가 제목 슬라이드 레이아웃(표지)이면 섹션 판정에서 뺍니다(`skip_cover`). 표지 제목의 "UVM" 같은 단어가 섹션으로 잡히는 것을 막기 위해서입니다.

한계: 그림 안의 글자(블록도 이미지 속 "monitor" 등)는 읽지 못합니다. 이런 경우 슬라이드에 텍스트로 라벨을 달거나 루브릭 키워드를 조정하세요.

## 루브릭 형식 (새 주제 추가)

`AI_CAMP2/topics/T03_xxx/rubric.yaml` 을 만들면 끝입니다. JSON도 같은 구조로 쓸 수 있습니다.

```yaml
id: T03                       # 필수, 주제 간 중복 불가
name: RV32I Single-Cycle
keywords: [RV32I, ALU, register file, decoder]   # 주제 자동 판정용

points:
  ppt: 30                     # PPT 구성 배점 (기본 30)

sections:                     # 필수, 순서대로 리포트에 나옴
  - id: overview              # 생략하면 name을 id로 씀
    name: 개요 / 설계 목표     # 필수, 리포트에 표시
    keywords: [개요, overview, 목표]   # 필수
    weight: 1                 # 기본 1
  - id: block_diagram
    name: Block Diagram
    keywords: [block diagram, 블록도]
    require_image: true       # 그림/차트가 없으면 보완
    items:                    # 하위 항목: 매칭된 슬라이드 텍스트에 있어야 함
      - {name: ALU, keywords: [ALU]}
      - {name: RegFile, keywords: [register file, regfile, 레지스터 파일]}

quality:
  max_chars_per_slide: 400    # 공백 제외 글자 수가 넘으면 '글자 과다'
  skip_cover: true
```

추가 후 `python -m pptcheck validate ..\topics\T03_xxx\rubric.yaml` 로 형식을 확인하세요.

## 테스트

```powershell
pip install -r requirements-dev.txt
python -m pytest -q
```

테스트는 python-pptx로 샘플 PPT를 임시 폴더에 만들어 검사합니다. 샘플을 직접 보고 싶으면:

```powershell
python tests\sample_deck.py ..\work\samples
python -m pptcheck check ..\work\samples
```

## 파일 구성

```
AI_CAMP2/
├─ topics/
│  ├─ T01_counter10000/rubric.yaml
│  └─ T02_uart_ascii/rubric.yaml
└─ app/
   ├─ pptcheck/
   │  ├─ extract.py    # .pptx 읽기 (읽기 전용)
   │  ├─ rubric.py     # 루브릭 로드·검증
   │  ├─ checker.py    # 섹션 판정, 주제 판정, 점수
   │  ├─ report.py     # JSON / Markdown 출력
   │  └─ cli.py        # 명령행
   ├─ tests/
   ├─ requirements.txt
   └─ requirements-dev.txt
```

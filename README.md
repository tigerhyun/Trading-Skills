# trading-skills

윌리엄 오닐(CANSLIM·차트)과 마크 미너비니(트렌드 템플릿·VCP) 규칙으로 종목을 판정하는 스킬 3개의 원본 소스입니다.
판정은 모두 파이썬 스크립트가 기준표대로 계산하고, 사람이나 AI가 ○·△·✕를 직접 매기지 않습니다.

| 명령어 | 스킬 폴더 | 체계 | 입력 | 출력 |
|---|---|---|---|---|
| **캔슬림** | `skills/canslim-analysis` | 오닐 | 분기 재무·시세·지수 일봉·수급을 담은 `data.json` + 주봉 CSV | A4 1장 PNG(요청 시 PDF), 25개 세부 체크·100점 점수 |
| **오닐** | `skills/oneil-chart` | 오닐 | 주봉 2년 CSV (+지수 주봉, RS 유니버스) | 주봉 차트 PNG: 베이스·피벗·B/S1/S2/SC 타점·다음 매수 계획 |
| **미너비니** | `skills/minervini-chart` | 미너비니 | 일봉 약 15개월 CSV (+RS 유니버스) | 일봉 차트 PNG: 트렌드 템플릿 8·단계·VCP·손절/본전/익절 계획 |

- 오닐 체계(캔슬림+오닐)와 미너비니 체계는 **서로 섞지 않습니다.** 손절·익절 규칙도 체계별로 다릅니다(오닐 -7~8%·+20~25%, 미너비니 마지막 수축 저점·최대 -10%·+2R 본전·+3R 익절).
- 각 스킬의 판정 기준·작업 순서·답변 형식은 해당 폴더의 `SKILL.md`에 모두 있습니다. 이 README는 사용법 요약입니다.
- `project-instructions.md`: 세 스킬 위에서 쓰는 프로젝트 지침(판정 순서, 7단 출력 형식, 행동 가드). GPT에서 쓸 때 지침으로 붙여 넣으세요.
- `dist/*.skill`: Claude 설정에 바로 올릴 수 있는 패키지(캔슬림 2026-12-16 명령어 순서 변경판, 오닐 2026-12-16 진행 주 일봉 판정·RS 수치판 `-week`, 미너비니 2026-12-16 돌파일 오늘 판정판 `-today`(12/15 바깥 봉 보정·오른쪽 수축 포함)). `skills/` 폴더와 내용이 같습니다.
- `examples/pumtech_2026-12-11/`: 펌텍코리아(251970) 실제 실행 입력·출력 예시(data.json, 주봉·일봉·지수 CSV, 수급 txt, PNG 3장).

## 폴더 구조

```
skills/
  canslim-analysis/   SKILL.md, scripts/(build_report.py, canslim_engine.py, market_days.py,
                      oneil_base.py, oneil_rs.py, oneil_sector.py, inst_flow.py, build_rs_universe.py),
                      assets/(RS 유니버스 CSV, 예시 JSON)
  oneil-chart/        SKILL.md, scripts/(oneil_chart.py, oneil_base.py, oneil_rs.py, build_rs_universe.py), assets/
  minervini-chart/    SKILL.md, scripts/(minervini_chart.py, minervini_engine.py, minervini_rs.py), assets/
dist/                 Claude 업로드용 .skill 파일
examples/             실행 예시
fonts/                NanumGothic(OFL) — 한글 글꼴이 없는 환경용
project-instructions.md
requirements.txt
```

`oneil_base.py`·`oneil_rs.py`·`build_rs_universe.py`는 canslim-analysis와 oneil-chart에 같은 파일이 들어 있습니다(두 스킬의 피벗이 같게 나오도록). 고칠 때 두 곳을 함께 바꿉니다. 미너비니 스킬은 오닐 모듈을 쓰지 않습니다.

## 직접 실행 (PC·서버)

```bash
pip install -r requirements.txt
# 오닐
python3 skills/oneil-chart/scripts/oneil_chart.py examples/pumtech_2026-12-11/pumtech_weekly.csv \
  --name "펌텍코리아" --ticker 251970.KQ --cur 원 --out out/PUMTECH_ONeil.png \
  --index examples/pumtech_2026-12-11/kq11_weekly.csv --universe skills/oneil-chart/assets/rs_universe_kr.csv
# 미너비니
python3 skills/minervini-chart/scripts/minervini_chart.py examples/pumtech_2026-12-11/pumtech_daily.csv \
  --name "펌텍코리아" --ticker 251970.KQ --cur 원 --out out/PUMTECH_Minervini.png \
  --universe skills/minervini-chart/assets/rs_universe_kr.csv
# 캔슬림 (data.json 안의 상대경로 기준으로 실행: 예시 폴더에서)
cd examples/pumtech_2026-12-11 && cp ../../skills/canslim-analysis/assets/rs_universe_kr.csv . && \
python3 ../../skills/canslim-analysis/scripts/build_report.py data.json PUMTECH_CANSLIM.png --check && \
python3 ../../skills/canslim-analysis/scripts/build_report.py data.json PUMTECH_CANSLIM.png
```

- CSV 형식: 주봉·일봉 `date,open,high,low,close,volume`, 지수 일봉(market_csv) `date,close,volume`.
- 캔슬림 PNG는 Chrome/Edge + playwright로 그립니다. 브라우저가 없으면 같은 이름의 HTML 1장으로 대신 나옵니다.
- RS 유니버스(`assets/rs_universe_kr.csv`·`_us.csv`)는 2026-12-11 기준입니다. 분석 기준일과 10일 넘게 차이 나면 RS 백분위·섹터가 자동으로 '확인 불가'가 됩니다. 갱신은 `build_rs_universe.py`(FinanceDataReader/yfinance, PC에서 실행).

## Claude에서 쓰기

1. claude.ai → 설정 → Capabilities(기능) → Skills에서 `dist/` 폴더의 `.skill` 3개를 업로드합니다(기존 같은 이름 스킬은 교체).
2. 채팅에서 `펌텍코리아 캔슬림`, `대한항공 오닐`, `NVDA 미너비니`처럼 종목 + 명령어로 부릅니다(명령어를 앞에 써도 됩니다).
3. 프로젝트 지침은 `project-instructions.md` 내용을 프로젝트 Instructions에 넣습니다.

## ChatGPT(GPT)에서 쓰기

ChatGPT에는 Claude의 "스킬" 기능이 없으므로, **지침 + 지식 파일 + 코드 실행(Code Interpreter/Data Analysis)** 조합으로 같은 일을 시킵니다.

### 방법 A: Custom GPT 만들기 (권장)
1. ChatGPT → GPTs → Create → Configure.
2. **Instructions**: `project-instructions.md` 전체를 붙여 넣고, 맨 아래에 다음 문장을 추가합니다.
   > 명령어 "캔슬림/오닐/미너비니"를 받으면 지식 파일의 해당 SKILL.md를 먼저 읽고 그 작업 흐름대로 진행한다. 판정은 반드시 첨부된 파이썬 스크립트를 코드 실행으로 돌려서 낸다. 스크립트를 쓰기 전 지식 파일의 .py들을 /mnt/data에서 작업 폴더로 복사하고, 한글 글꼴은 NanumGothic.ttf를 matplotlib font_manager.addfont로 등록한다.
3. **Knowledge**(지식 파일)에 올릴 파일:
   - `skills/*/SKILL.md` 3개(이름이 같으므로 `canslim-SKILL.md`, `oneil-SKILL.md`, `minervini-SKILL.md`처럼 바꿔서)
   - 세 스킬의 `scripts/*.py` 전부(공용 모듈은 한 번만)
   - `assets/rs_universe_kr.csv`, `rs_universe_us.csv`
   - `fonts/NanumGothic.ttf`, `NanumGothicBold.ttf`
4. **Capabilities**에서 Code Interpreter & Data Analysis, Web Search를 켭니다.

### 방법 B: 대화마다 저장소 파일 첨부
새 대화에 필요한 스킬 폴더의 SKILL.md와 scripts를 zip으로 첨부하고 "SKILL.md대로 실행해"라고 지시합니다. 저장소 zip은 GitHub 저장소 페이지 → Code → Download ZIP.

### 방법 C: ChatGPT의 GitHub 연결(커넥터)
ChatGPT 설정에서 GitHub 커넥터를 연결하면 이 비공개 저장소의 파일을 대화에서 읽게 할 수 있습니다(사용 가능 여부·요금제 조건은 ChatGPT 쪽 설정을 확인하세요). 다만 읽은 코드를 실행하려면 결국 코드 실행 환경에 파일이 있어야 하므로, 반복 사용은 방법 A가 편합니다.

### GPT 사용 시 한계 (알고 쓰세요)
- **시세 수집**: GPT 코드 실행 환경은 인터넷이 막혀 있어 스크립트가 직접 시세를 받지 못합니다. 웹 검색으로 받은 값을 CSV로 옮기게 하거나, PC에서 `FinanceDataReader`로 받은 CSV·증권사 캡처를 직접 올리세요. 옮겨 적은 값은 최근 몇 주 종가를 다른 출처와 대조하게 시키세요(이 저장소의 예시는 일봉 합산과 주봉 67주가 일치하는지 대조함).
- **캔슬림 PNG**: GPT 환경에는 Chrome이 없어 HTML로 나옵니다. HTML을 열어 캡처하거나, matplotlib 차트 2종(오닐·미너비니)은 PNG가 그대로 나옵니다.
- **수급(I 항목)**: 한국 종목 수급은 신한 종목별동향 페이지(`open.shinhansec.com/goodicyber/mk/1206.jsp?code=코드`) 표를 `kr_flow.txt` 형식(날짜 + 숫자 10열, 공백 구분)으로 넣어야 자동 판정됩니다.
- 결과 수치는 같은 입력이면 Claude와 GPT에서 같아야 합니다. 다르면 입력 CSV가 다른 것이니 입력부터 확인하세요.

## 주의
규칙 적용 결과일 뿐 매수 권유가 아닙니다. ★(원서 수치)·☆(스킬이 정한 값) 표시는 minervini-chart/SKILL.md, 오닐 체크리스트 초안 여부는 oneil-chart/SKILL.md를 보세요.

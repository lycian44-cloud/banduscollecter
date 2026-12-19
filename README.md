# Band 게시물 수집기

지정 기간 내 네이버 Band 게시글을 수집해 엑셀 파일로 저장합니다.
필터 조건은 `작성자 + 키워드` 조합을 사용하며, 사진 로컬 다운로드 경로와 댓글도 함께 정리합니다.

- **버전**: `v0.1.22`
- **Release**: `https://github.com/lycian44-cloud/banduscollecter/releases/tag/v0.1.22`
- **변경 이력**: `CHANGELOG.md`
- **업데이트**: 앱의 「업데이트 확인」으로 GitHub Release 설치본을 내려받아 업그레이드할 수 있습니다.

## 1) 설치

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium
```

## 2) 설정

```powershell
copy .env.example .env
```

`.env`에서 아래 값을 설정합니다.
- `BAND_ID`
- `START_DATE`, `END_DATE` (YYYY-MM-DD)
- `KEYWORDS` (쉼표 구분)
- `AUTHORS` (쉼표 구분)
- `AUTHOR_MATCH_MODE` (`display_name` 또는 `user_key`)

API 사용이 가능하면 `BAND_ACCESS_TOKEN`을 입력합니다.
없으면 브라우저 자동화 경로로 fallback 됩니다.

추가 안정화 옵션:
- `BAND_SESSION_STATE_PATH`: 로그인 세션 쿠키 저장/재사용 경로
- **보안 권장(배포/운영)**: `.env`에 `BAND_EMAIL`/`BAND_PASSWORD`를 저장하지 말고, **수동 로그인 → 세션 저장**(`BAND_SESSION_STATE_PATH`) 방식을 사용하세요.
- `REQUEST_RETRY_COUNT`, `REQUEST_BACKOFF_SECONDS`: API 재시도 설정
- `REQUEST_DELAY_SECONDS`: 요청 간 기본 지연(차단 완화)
- `BAND_BROWSER_HEADLESS`: `true/false`
- `DEBUG_DUMP_ON_FAILURE`, `DEBUG_DUMP_DIR`: 실패 시 페이지 HTML 스냅샷 저장
- `POST_SELECTORS` ~ `COMMENT_SELECTORS`: 사이트 구조 변경 시 셀렉터를 `.env`로 즉시 튜닝
- 실행 시 `.env` 점검 경고가 `run_log.txt`에 출력됩니다.
- `BROWSER_COLLECT_MODE`: `list` / `modal` / `hybrid` / `manual`
- `SESSION_MODE`: `keep_playwright_open` / `close_after_run`
- `DEFAULT_RUN_MODE`: `safe_manual` / `auto_try_first` / `strict_attach`
- **기간 완전 수집 (`COLLECT_UNTIL_RANGE=true`)**: 피드에서 URL을 모을 때 `MODAL_MAX_POSTS`로 개수를 자르지 않고, **피드에 더 이상 새 링크가 나오지 않을 때까지** 스크롤하거나, 목록에서 가장 오래된 글로 추정되는 게시의 상세에서 확인한 **작성 시각이 `START_DATE` 당일 0시(타임존 `TIMEZONE`)보다 이전**이면 스크롤을 멈춥니다. 그 다음 각 URL을 상세 파싱한 뒤 기존과 같이 기간·키워드·작성자 필터가 적용됩니다.
  - **안전 상한**: `FEED_COLLECT_MAX_URLS`(기본 `50000`) — 최대로 모을 URL 개수. UI에서는 「기간 내 최대한 모두 수집」 체크 시 같은 스핀박스가 이 값을 설정합니다. 비교적 작은 값이면 기간 안 글이 상한에 걸려 잘릴 수 있습니다.
  - **추가 한도**: `FEED_COLLECT_MAX_ROUNDS`(기본 `500`) 스크롤 라운드 상한, `FEED_COLLECT_TIME_BUDGET_SECONDS`(기본 `3600`) 피드 수집 시간 예산(초).
  - **한계**: Band 웹 피드가 과거글을 모두 노출하지 않거나, 가상 스크롤·정렬·로그인·권한·차단 때문에 목록에 안 보이는 글은 **물리적으로 수집할 수 없습니다**. 로그에 건수만 보고 「완전 수집」으로 단정할 수 없습니다.

## 3) 실행

```powershell
python -m src.main
```

PyQt6 윈도우 UI로 실행:

```powershell
python -m src.ui_app
```

브라우저 **웹 대시보드**(로컬 전용, 로그 SSE):

```powershell
python -m src.web
```

- 기본 주소: `http://127.0.0.1:8765/` (`DASHBOARD_HOST`, `DASHBOARD_PORT`로 변경 가능)
- **권장 순서**: ① `BAND_ID`·기간을 입력한 뒤 **로그인 브라우저 열기** → 뜬 Playwright 창에서 Band 로그인·게시 목록까지 이동 → 웹에서 **세션 저장** → ② **수집 실행**. (터미널만 쓸 때는 기존과 같이 `python -m src.tools.manual_login`으로 세션을 저장해도 됩니다.)
- 수집 시 `DEFAULT_RUN_MODE=safe_manual` + `BAND_SESSION_STATE_PATH`에 저장된 쿠키를 쓰는 구성이 위 흐름과 맞습니다.
- 화면에서 수집 옵션을 맞춘 뒤 수집 시작 → 로그 실시간 표시 → 완료 시 같은 페이지에서 엑셀 다운로드
- `.env`에 `DASHBOARD_SECRET`을 두면 `POST /api/run`·로그인 API에 `Authorization: Bearer …`가 필요합니다. 웹 UI에서 토큰을 저장해 두면 요청에 포함됩니다.
- API 토큰·세션 쿠키·Band 계정은 여전히 서버(실행 PC)의 `.env`·세션 파일을 따릅니다. 외부 네트워크에 포트를 노출하지 마세요.
- **텔레그램 알림(선택):** `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`(개인·그룹 채팅 ID), `TELEGRAM_NOTIFY`(기본 `milestones`: 시작·단계·완료 요약 / `verbose`: 로그 스트림·스로틀 / `off`). 웹 대시보드에서 저장하면 프로젝트 루트 `.env`에 병합됩니다. CLI·PyQt 수집도 동일 설정을 사용합니다. 설정 저장·테스트 API는 `DASHBOARD_SECRET`으로 보호되는 것이 안전합니다.

PyQt (`python -m src.ui_app`) 사용 시:

- `BAND_ID`, 기간, 키워드/작성자, `MODAL_MAX_POSTS`(또는 기간 완전 수집 시 안전 상한 `FEED_COLLECT_MAX_URLS`) 등을 입력 후 `수집 실행`
- 실행 로그와 완료된 리포트 경로를 UI에서 바로 확인
- `중지`는 현재 단계가 끝나면 반영되는 안전 중지 방식
- 숨김 미니게임: 상단 버전 라벨을 짧게 여러 번 클릭하면 4종 게임과 온라인 상위 10위 순위를 열 수 있습니다.
  - Green Catch / Red Dodge / Tap Rush / 잿길의 노래(이야기와 여섯 전투의 턴제 전술)
  - 점수판 주소는 기본 공유 저장소를 쓰며, `MINIGAME_LEADERBOARD_URL`로 검증 API 주소를 바꿀 수 있습니다. 웹 대시보드(`python -m src.web`)가 켜져 있으면 이름·점수 검증 후 상위 10개만 저장합니다.

브라우저를 실행 후에도 유지하려면:
- `.env`에서 `SESSION_MODE=keep_playwright_open`
- `.env`에서 `DEFAULT_RUN_MODE=safe_manual` (수동 로그인 세션 우선)

한 번 실행 후 브라우저를 닫는 원샷 모드:

```powershell
python -m src.tools.collect_once
```

모달 기반 전체 본문 수집(권장):
- `.env`에서 `BROWSER_COLLECT_MODE=hybrid`
- 자동 클릭으로 모달 수집을 시도하고 실패율이 높으면 수동 보조 구간으로 전환
- 수동 보조 구간에서는 사용자가 게시글을 클릭해 띄운 모달도 수집 대상에 포함
- strict manual 가드: 수집 URL/게시글 URL의 band id가 `.env`의 `BAND_ID`와 다르면 즉시 중단(엑셀 미생성)

수동 로그인(권장, 2차 인증/캡차 대응):

```powershell
python -m src.tools.manual_login
```

- 브라우저가 열리면 직접 로그인
- 밴드 게시글 화면까지 이동
- 주소창이 `https://www.band.us/band/68854565/post` 인지 확인
- 터미널에서 Enter 입력 시 `BAND_SESSION_STATE_PATH`에 세션 저장
- 세션 저장 후 브라우저는 기본적으로 유지되며, 브라우저 창에서 직접 닫을 때까지 유지
- 이후 `python -m src.main` 실행 시 저장된 세션을 재사용

셀렉터 점검 리포트 생성:

```powershell
python -m src.tools.selector_probe
```

결과 파일: `output/debug/selector_probe_report.json`

## 4) 결과물

- `output/report_YYYYMMDD_YYYYMMDD.xlsx`
- `output/images/YYYYMMDD_HHMMSS_게시자_학교명/...` (이미지 첨부가 있는 게시글만 생성)
- `output/run_log.txt`
- 이미지 파일명: `YYYYMMDD_HHMMSS_작성자_순번_hash.ext`
- `posts` 시트 `created_at`는 **게시글 상단 작성자 블록**(`.postWriterInfoWrap` 등) 안의 `time`만 사용합니다. 댓글 영역 `time`은 사용하지 않습니다. ISO `datetime` 우선, 없으면 `time[title]`·가시 한국어 일시(`2026년 4월 27일 오후 4:55` 등)를 파싱합니다. 상대시간(`N분 전` 등)은 게시 시각으로 쓰지 않습니다.
- `posts` 시트 `collect_status` 컬럼(`ok`, `manual`, `list`)
- 학교명 추출 규칙: 본문에서 `~고/~중/~초/대학교` 첫 매칭 사용, 미검출 시 `unknown_school`

## 5) 참고

- Band 사이트/서비스 정책, 회사 내부 보안 정책, 개인정보 처리 기준을 준수해서 사용하세요.
- 브라우저 자동화는 사이트 구조 변경 시 셀렉터 유지보수가 필요합니다.
- 로그인 실패 시 `output/debug`에 원인별 HTML 덤프가 생성됩니다.
  - `login_form_not_found`
  - `login_blocked_captcha`
  - `login_blocked_otp`
  - `login_failed_still_on_login`
- 댓글 시트는 UI 텍스트(버튼/입력영역)로 판단되는 행을 제외하고 저장합니다.
- 댓글이 누락되면 `.env`의 `COMMENT_SELECTORS`에 댓글 루트 selector를 추가한 뒤 재실행하세요.
- 모달에서 댓글 영역이 접혀 있는 경우 자동 확장 후 짧은 대기를 거쳐 댓글을 파싱합니다.

## 6) 1차 추천 Selector 세트

아래 값은 Band UI 변경에 비교적 대응력이 좋은 시작점입니다.

```env
POST_SELECTORS=[data-viewname='DPostItemView'],[data-post-key],article,[class*='post'][class*='item']
TITLE_SELECTORS=.title,.post_title,[class*='title'],[class*='subject']
CONTENT_SELECTORS=.txt,.content,[class*='text'],[class*='body']
AUTHOR_SELECTORS=.author,.name,[class*='author'],[class*='writer']
DATETIME_SELECTORS=.postWriterInfoWrap time,time.time,time[title*='년'],time,[class*='time'] time
COMMENT_SELECTORS=[class*='comment'],[data-comment-key]
```

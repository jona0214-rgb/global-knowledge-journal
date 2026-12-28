# Global Knowledge Journal

OpenAI API와 GitHub Actions를 이용해 한국어 지식 리포트를 생성·검증하고,
HTML/PDF와 공개 카탈로그를 GitHub Pages에 게시하는 프로젝트입니다.

## 주요 기능

- taxonomy v2의 10개 대분류 순환과 중·소분류 다양화
- OpenAI Responses API 기반 구조화 리포트 생성
- 필수 섹션·분량·출처·시스템 문구 유출 검증
- HTML 및 6~9쪽 PDF 렌더링
- 실패 재생성, 누락 날짜 백필, 스테이징 후 예약 공개
- 월별·대분류별 공개 아카이브와 자동화 로그
- 지식 지도용 버전드 taxonomy·리포트·세부 개념·그래프 데이터 생성

## 활성 구조

```text
.github/workflows/
  ci.yml                    코드와 데이터 검증
  daily-report.yml          00:00 생성, 03:15 누락 복구
  publish-report.yml        07:00 스테이징 결과 공개

config/
  topic_taxonomy_v2.json    대분류와 기본 주제의 단일 원본
  taxonomy_aliases.json     구형 분류명 변환 규칙
  concept_aliases.json      세부 개념 별칭과 교차 분야 허브 규칙

scripts/
  run_daily_report.py       호환 CLI 및 파이프라인 조정
  generate_report.py        OpenAI 요청·응답 정규화
  record_publication.py     공개 시각 기록
  verify_published_site.py  GitHub Pages 최종 확인
  build_knowledge_graph.py  공개 API와 계층 그래프 생성
  audit_project.py          운영 데이터 일관성 감사
  report_pipeline/          저장·분류·카탈로그·그래프 공통 모듈

data/
  knowledge_annotations.json  리포트별 개념 수동 추가·제외 보정

public/
  reports.json              기존 공개 카탈로그 호환본
  latest.json               기존 최신 리포트 호환본
  api/v1/                   홈페이지와 지식 지도의 버전드 데이터

outputs/                    발행 JSON·HTML·PDF
tests/                      Python 및 브라우저 없는 JavaScript 테스트
```

초기 프로토타입의 미사용 `src/`와 빈 placeholder 파일은 제거했습니다. 신규 코드는
`scripts/report_pipeline/`에 추가하고 `scripts/run_daily_report.py`는 CLI 조정 계층으로
점차 축소합니다.

## 로컬 실행

Python 3.12 환경에서 다음 순서로 실행합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m playwright install chromium
```

레이아웃 검증용 mock은 공개 카탈로그와 주제 DB를 변경하지 않습니다.

```powershell
python scripts/run_daily_report.py --mock
```

실제 API 생성은 로컬 `.env` 또는 GitHub Actions Secret의 `OPENAI_API_KEY`를 사용합니다.

```powershell
python scripts/run_daily_report.py --api
python scripts/run_daily_report.py --api --date 2026-10-02
```

API 키를 소스, 로그, 명령행 인자에 기록하지 않습니다.

## 검증 명령

```powershell
python -m py_compile scripts/run_daily_report.py scripts/generate_report.py
python -m unittest discover -s tests -p "test_*.py"
node tests/test_homepage_filters.mjs
node tests/test_logs_page.mjs
python scripts/audit_project.py
python scripts/build_knowledge_graph.py --check
```

PR과 `main`, `codex/**` 브랜치 push에서는 `.github/workflows/ci.yml`이 같은 검증을
자동 수행합니다.

## 자동 생성과 공개

- 23:45 KST에 runner를 요청하고 00:00 KST부터 1차 생성을 시작합니다.
- 03:15 KST에 최근 3일 중 가장 오래된 미발행 날짜를 다시 확인하고 복구합니다.
- 검증을 통과한 예약 리포트는 `report-staging` 브랜치에 저장합니다.
- 별도 공개 workflow가 06:45 KST에 시작해 07:00 KST 이후 `main`으로 승격합니다.
- Pages에서 카탈로그와 PDF가 실제로 보이지 않으면 공개 workflow가 실패합니다.
- 수동 API 실행은 실행한 브랜치에 반영되며, mock은 artifact만 업로드합니다.

GitHub 예약 실행 자체가 지연되면 목표 시각보다 늦게 실행될 수 있습니다. 생성·스테이징·
공개 시각은 홈페이지의 `자동화 로그 보기`에서 확인합니다.

## 주제 선정 정책

대분류는 다음 순서로 순환합니다.

1. 인문·철학
2. 사회·정치·법
3. 경제·경영
4. 과학·수학
5. 기술·공학
6. 생명·건강
7. 자연·환경·지리
8. 역사·문화
9. 예술·디자인
10. 언어·미디어·지식

현재 순번 안에서 최근 사용하지 않은 중·소분류를 우선하고, 발행 제목과 유사도가 높은
후보를 제외합니다. 후보가 소진되면 API로 해당 대분류의 신규 후보를 보충합니다.

분류 원본은 `config/topic_taxonomy_v2.json`, 구형 값 변환은
`config/taxonomy_aliases.json`에서만 관리합니다.

## 지식 지도 데이터

`python scripts/build_knowledge_graph.py`는 다음 파일을 생성합니다.

- `public/api/v1/taxonomy.json`
- `public/api/v1/reports.json`
- `public/api/v1/report-concepts.json`
- `public/api/v1/knowledge-graph.json`

홈페이지의 `지식 지도 탐색` 버튼은 `knowledge-map.html`을 엽니다. 기본 화면은
10개 대분류와 대분류 간 공유 개념 연결만 표시하고, 대분류를 선택하면 중앙에서
중분류·소분류·최소분류·리포트·공유 개념 순서의 궤도형 지도로 전환됩니다. 리포트나
공유 개념을 선택하면 정확한 연결 리포트와 PDF/HTML 링크를 확인할 수 있으며,
검색창으로 전체 리포트와 공유 개념을 바로 찾을 수 있습니다.

리포트 JSON의 키워드, 핵심 용어, 흐름도, 섹션 제목, 표 제목, 인용 및 참고 자료에서
리포트당 25~40개의 세부 태그를 결정론적으로 추출합니다. 모든 태그에는 원문 필드
위치를 근거로 남기며, 두 개 이상의 리포트와 두 개 이상의 대분류에서 확인된 개념만
공유 concept 노드로 승격합니다. 넓은 개념 허브는 연결 과밀을 막기 위해 관련도가 높은
최대 12개 리포트만 연결합니다.

자동 추출은 리포트 생성·검증이 끝난 뒤 실행되므로 OpenAI 응답 스키마나 일일 생성의
성공 여부에 영향을 주지 않습니다. 별칭과 투명한 패턴 규칙은
`config/concept_aliases.json`, 개별 리포트의 수동 추가·제외는
`data/knowledge_annotations.json`에서 확장합니다. 리포트 간 직접 의미 연결은
`data/knowledge_edge_overrides.json`에 근거와 설명을 가진 검수 관계만 추가할 수 있습니다.

## 환경변수

- `OPENAI_API_KEY`: 필수, 저장소에 커밋하지 않음
- `OPENAI_MODEL`: 기본 `gpt-4.1-mini`
- `OPENAI_TOPIC_MODEL`: 주제 후보 생성 모델, 미설정 시 `OPENAI_MODEL`
- `OPENAI_MAX_OUTPUT_TOKENS`: 기본 24000
- `OPENAI_TIMEOUT_SECONDS`: API 요청 제한시간
- `REPORT_VALIDATION_RETRIES`: 최초 생성 이후 전체 리포트를 다시 생성할 최대 횟수입니다.
- `REPORT_PARAGRAPH_REPAIR_BATCH_SIZE`: Deep Dive 부분 보강 요청당 문단 수(기본 3, 범위 1~5)입니다.
- `REPORT_PARAGRAPH_REPAIR_RETRIES`: 첫 보강 회차 이후 미달 문단만 다시 보강할 최대 회차(기본 2, 범위 0~4)입니다. 최초 초안과 보강 응답 모두에서 심화 문단의 정리 후 180자 기준, 반복 문장, 시스템 문구를 검사합니다. 전체 재생성 횟수와 별개이며 같은 묶음에서도 통과한 문단은 보존합니다.
- `REPORT_RECOVER_MISSING_DAYS`: 예약 실행의 누락일 탐색 범위
- `REPORT_PDF_FONT`: PDF에 쓸 고정 한글 글꼴 파일. GitHub Actions에서는 자동으로 설정합니다. 로컬에서 미설정 시 기존 시스템 글꼴을 사용합니다.

예약 실행은 `config/pdf_font.json`에 고정한 Noto Sans KR 가변 글꼴 한 파일만 캐시합니다.
캐시가 없으면 해당 버전을 내려받고, 복원한 파일과 다운로드한 파일 모두 SHA-256을 검사합니다.
Chromium이 PDF를 만들기 직전 한글 표본을 지정 글꼴로 렌더링했는지 확인하며, 실패하면 발행하지 않습니다.
글꼴은 PDF 렌더링에만 사용하므로 공개 HTML과 저장소에는 글꼴 바이너리가 추가되지 않습니다.

공개 사이트: https://jona0214-rgb.github.io/global-knowledge-journal/

### 출처 근거 검증 (2026-12-27 이후 생성분)

API 모드는 리포트 생성 전에 Responses API 웹 검색으로 주제 관련 근거를 수집합니다.
웹 검색 응답의 실제 URL 인용 메타데이터에서 서로 다른 문서 6개를 확보해야
생성 단계로 넘어가며, 생성 스키마와 코드 검증에서 제목·URL을 해당 문서로 고정합니다.
출처의 원문 문장 자체를 확보한 것이 아니라 검색 결과 요약을 사용하기 때문에,
자동 생성 인용은 원어 요약(`paraphrase`)과 한국어 번역만 허용합니다.

생성·부분 문단 보강·표 정규화가 끝나면 별도 검토 요청에서 본문의 구체적인 수치,
사례, 인용·번역, 표, 추천 자료와 각 섹션 출처의 근거 일치 여부를 검사합니다.
근거 부족 또는 검토 실패 시 기존 재생성 한도 내에서 재시도하며, 한도 소진 시
HTML/PDF·카탈로그 공개를 하지 않습니다. 통과한 리포트는 같은 이름의
`*_Evidence.json`에 해당 검색 근거와 검토 시각을 남깁니다.
이는 검색 결과와 모델 검토를 활용하는 보조 검증이며, 원문 전체를 직접 검토한
전문가 심사나 모든 사실의 정확성 보증은 아닙니다. 과거 발행분은 자동 소급 검증하지 않습니다.

기존 `OPENAI_API_KEY`를 그대로 사용하며, 필요 시 `OPENAI_RESEARCH_MODEL`과
`OPENAI_REVIEW_MODEL` 환경변수로 모델을 지정할 수 있습니다. 웹 검색과 별도
검토 요청이 추가되므로 API 사용량은 이전보다 늘어날 수 있습니다.


### Automated source verification (new reports only)

The generator first collects hosted web-search citations, then independently retrieves
public HTTPS HTML/PDF documents. It rejects inaccessible documents, retail listings,
irrelevant material and duplicate works; a separate assessment selects six sources,
including a primary source for the case study. Source publisher, study scope, method
and limitations are checked against the retrieved text, not just a search summary.
After deep-dive repairs, an independent reviewer checks claims and translations and
must supply verbatim original-document evidence for every section/source association
and the highlighted paraphrase. Missing or unsupported evidence triggers regeneration
or blocks publication. The Evidence JSON records retrieval URLs, timestamps, source
classification/scope and hashes of retrieved text and review passages, without
publishing copied document text. Evidence matching is model-assisted, not a guarantee
of factual correctness; existing reports are unchanged.


### Claim-level integrity gate (new reports)

After document assessment and whole-report review, the generator enumerates report
sentences, table rows, captions, notes, definitions and further-reading entries.
An additional independent API review classifies each as fact, interpretation,
hypothesis or nonclaim and provides exact original-document passages for assertions;
the code rejects uncovered units, invalid source associations, fabricated passages,
and unmatched quantitative values/percentages. Semantic support remains model-assisted.
Reviewed references automatically produce compact numbered citations throughout new
HTML/PDF reports. The public Evidence JSON contains audit hashes rather than copied
passages. Publication requires a complete claim audit and matching SHA-256 hashes of
JSON, HTML and PDF for every changed report bundle, including manual runs and staged
promotion. Older reports are not re-rendered or retroactively revalidated.

Original document retrieval is bounded (up to 24 PDF pages / 24,000 text characters,
with selected later method/results/limitations passages). Unread portions are not
evidence. Hidden HTML and obvious retraction notices are excluded. For a detected DOI,
Crossref/Retraction Watch linked retraction, correction and concern notices are
checked against the original DOI; unavailable DOI checks or adverse notices
exclude the candidate. Sources without a DOI are marked separately. This does
not guarantee that all retractions have been indexed (see
https://www.crossref.org/documentation/retrieve-metadata/retraction-watch/). The separate claim review may
increase generation latency and API use. OPENAI_CLAIM_REVIEW_MODEL can independently
select a review model; the existing configured model remains the default.

### API usage measurements

Each hosted API response is counted once, including failed validation drafts,
repairs and independent claim review. The Actions log reports the stage, model,
input/output/total tokens, cached/reasoning token subsets and web-search calls;
unsuccessful requests with unavailable usage are tracked separately. The aggregate
is added to successful generation-history entries and shown on Automation Logs.
Failed runs retain their usage summary in the Actions job log. The pre-upgrade
baseline is the observed 24–28 Dec 2026 logged response usage (not total billing;
search/other calls were not all logged). Compare new full measured usage to the
observed historical lower bound, and writing/repair/whole review to the 28 Dec
observed comparison stage. No dollar cost is inferred from tokens alone.

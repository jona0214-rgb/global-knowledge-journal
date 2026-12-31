# Global Knowledge Journal

OpenAI API와 GitHub Actions를 이용해 한국어 지식 리포트를 생성·검증하고,
HTML/PDF와 공개 카탈로그를 GitHub Pages에 게시하는 프로젝트입니다.

## 프로젝트 목적

Global Knowledge Journal은 매일 하나의 주제를 통해 서로 다른 학문·사회·문화·기술 분야의
지식을 폭넓게 탐구하는 **교양형 심층 지식 저널**입니다. 10개 대분류를 순환하며,
해당 분야 비전공 성인이 배경과 핵심 원리를 이해하고 구체적인 사례, 현재의 의미,
적용 범위와 한계를 연결해 자신의 지식과 관점을 넓힐 수 있도록 합니다.
학술 논문의 작성이나 새로운 연구 결과의 생산이 목적이 아닙니다. 전문성과 자연스러운
가독성을 균형 있게 유지하고, 시간이 지나도 읽을 수 있는 지식 아카이브를 구축합니다.

출처는 형식이나 학술성 자체보다 **신원과 원문 확인 가능성, 편집·발행 책임,
주장에 대한 직접성 및 적합성**으로 평가합니다. 논문, 공식 보고서·기록, 전문 매체와
신뢰할 수 있는 보도, 도서·박물관·아카이브 자료, 공개된 공식 다큐멘터리·강연·인터뷰
전사문을 사용할 수 있습니다. 구체적 과학·기술 수치와 방법은 원 연구·공식 데이터나
기술 문서의 확인 가능한 범위에서 기술합니다. 단순 뉴스 재요약·광고·출처 없는 의견,
영상 제목이나 소개만 있는 페이지는 근거가 아닙니다.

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
- `REPORT_PARAGRAPH_REPAIR_RETRIES`: 첫 보강 회차 이후 미달 문단만 다시 보강할 최대 회차(기본 2, 범위 0~4)입니다. 최초 초안과 보강 응답 모두에서 심화 문단의 정리 후 144자 목표(최대 3개 120~143자 허용) 및 소항목 2~3문단 기준, 반복 문장, 시스템 문구를 검사합니다. 전체 재생성 횟수와 별개이며 같은 묶음에서도 통과한 문단은 보존합니다.
- `REPORT_RECOVER_MISSING_DAYS`: 예약 실행의 누락일 탐색 범위
- `REPORT_PDF_FONT`: PDF에 쓸 고정 한글 글꼴 파일. GitHub Actions에서는 자동으로 설정합니다. 로컬에서 미설정 시 기존 시스템 글꼴을 사용합니다.

예약 실행은 `config/pdf_font.json`에 고정한 Noto Sans KR 가변 글꼴 한 파일만 캐시합니다.
캐시가 없으면 해당 버전을 내려받고, 복원한 파일과 다운로드한 파일 모두 SHA-256을 검사합니다.
Chromium이 PDF를 만들기 직전 한글 표본을 지정 글꼴로 렌더링했는지 확인하며, 실패하면 발행하지 않습니다.
글꼴은 PDF 렌더링에만 사용하므로 공개 HTML과 저장소에는 글꼴 바이너리가 추가되지 않습니다.

공개 사이트: https://jona0214-rgb.github.io/global-knowledge-journal/

### 출처 취득 및 원문 검증 (신규 생성분)

1. Responses API에서 실제 URL 인용 메타데이터와 검색 도구의 consulted URL 목록을
   수집합니다. 검색 결과의 문장 길이, 줄바꿈이나 복수 인용은 후보 배제 사유가 아닙니다.
   AI 본문에만 등장하는 URL은 후보가 아닙니다.
2. 공개 HTTPS HTML/PDF 원문을 독립적으로 가져옵니다. 누락된 제목은 실제 원문 또는
   DOI 메타데이터로 확인하며, 출처의 신원·발행자·자료 유형·범위와 내용을 대조합니다.
   접근 불가, 중복, 광고·단순 재요약, 불충분한 본문, 주제 불일치 등은 제외합니다.
   다큐멘터리·강연·인터뷰는 공식 전사문 등에서 실제 내용을 확인할 때만 사용할 수 있으며,
   영상 자체를 자동으로 재생하거나 전사하지 않습니다.
3. 사례 전용 검색을 독립 단계로 실행합니다. 첫 검색은 실제 이름·현장·기관·시기와 사례 직접 기록에 집중하고 최대 8개 URL을 먼저 확인합니다. 사례 후보명과 원문 제목은 검색 단서일 뿐이며 적합성 평가에서 실제 구절을 확인합니다. 검증된 사례가 있으면 일반 출처 부족분만 검색하고, 사례가 없다면 사례 전용 또는 사례/일반 분리 검색을 합니다. 한국어·영어 및 주제·지역에 적합한 원어 검색어를 사용하도록 지시하고, 적격 원문 중 한국어와 외국어 자료를 함께 선정할 수 있으면 우선합니다. 언어별 할당은 발행 기준이 아닙니다.
   출처 수와 사례 충족 여부를 각각 판단해 부족하면 OpenAI 웹 검색 호출 없이
   [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/)와 생명·환경 분야의
   [Europe PMC](https://europepmc.org/RestfulWebService)에서 메타데이터 후보를 최대 8개 확인합니다.
   메타데이터 검색은 실행당 한 번이며 DOI·제목·공개본 위치를 찾는 용도입니다. 검색 결과 자체를 원문 근거로 인정하지 않습니다.
   유료 웹 검색 응답 최대 2회, 응답당 도구 호출 최대 3회, 모든 원문 후보 시도 최대 36개(캐시 포함)를 유지합니다. 보완용 후보 슬롯을 예약하고, 획득 가능한 사례가 없으면 무조건 재검색하지 않습니다.
   원문 적합성 평가에는 제목·서지 정보 및 원문 그대로의 핵심 발췌(최대 4,800자)를 우선
   제공합니다. 문서 ID와 원문 구절 ID는 코드에서 부여하고, AI는 실제 제공한 ID를 선택합니다.
   서지 정보·일반 자료 적합성·사례 역할을 분리하며, 오류가 있어도 이미 검증된 자료는 유지합니다. 기관 신원은 본문과 분리한 명시적 서지·사이트 발행처·운영기관 표기 등의 검증 근거 ID로 확인하고, 운영기관과 실제 인용 원출처를 구분합니다. 사이트 헤더·푸터의 신원 정보는 본문 사실 근거로 사용하지 않습니다. 실제 제목이 없는 경우 명확한 본문 heading을 보완 근거로 사용하며, 원문 근접 복제와 동일 원출처 사례의 중복 인정을 차단합니다.
   실행당 최대 한 번, 오류 문서 최대 4개·구절 합계 12,000자만 보완 평가하고,
   실제 내용 부족 시 최대 2개 문서에 1,800자씩 추가 구절을 제공합니다. 전체 원문을 다시 보내지 않습니다.
   생략 구간을 넘어서는 근거나 잘못된 ID는 허용하지 않습니다. 적격 원문은 기존의 읽은
   전체 텍스트·해시를 그대로 유지하며 최종 주장 검증은 압축하지 않습니다. 서로 다른 적격 원문 6개와
   사례에 직접 연결 가능한 1차 근거(A: 논문, 공식 기록, 직접 취재 또는 공식 원자료) 또는
   동일 실제 사례를 독립적으로 확인한 2차 출처 두 개(B)를 확보하지 못하면 작성·발행을 차단합니다.
4. 여섯 출처의 제목·URL·발행자를 고정하고, 원문에 실제 있는 근거만 사용해 작성합니다.
   같은 실행의 작성·형식 재시도에는 검증된 원문을 재사용합니다. 자동 생성 인용은
   원어 요약과 필요한 한국어 번역만 사용합니다. 외국어 원문의 주체·용어·수치·단위·조건·한계를 보존하며 원어 제목 및 발행자는 그대로 유지합니다.
5. 작성과 부분 보강 후 전체 출처 대조 및 주장 단위 독립 검증을 수행합니다.
   사례에는 A 또는 B의 실제 사례 근거, 구체적 수치·측정 방법·인과 주장에는 해당 원자료, 모든 주장에는 적합한 근거가
   필요합니다. 불충분하거나 불일치하면 발행하지 않습니다.

재시도 캐시는 공개 출처 URL에서 추적 파라미터만 제거하고 확인한 공개 문서 식별 파라미터만 보존합니다. 민감하거나 불명확한 쿼리는 저장하지 않고 해시와 제외 사유만 기록합니다. 캐시 원문은 새로 읽어 원문 해시·서지·DOI·앵커가 일치할 때만 기존 적합성 판정을 재사용합니다.

Actions 로그에 검색 응답 ID와 단계, 실제 검색 동작 및 검색어 문자군 집계, 후보→접근→적격 수, 원문 언어군(추정), 중복·실패 원인, 재검색 여부와 API
사용량을 기록합니다. 적합성 평가별 입력 크기, 실제 API 입력 토큰, 제외 사유와 확장 여부도
기록합니다. 초기 목표는 12/29 운영 시험에서 관측한 원문 10개 평가 입력 39,493토큰 대비
50% 절감입니다. 해당 수치는 단일 사례 참고 기준이므로 실제 문헌 수·분량·검증 결과를 함께
비교합니다. 목표 달성 자체는 발행 기준이 아니며 근거가 부족하면 여전히 차단합니다.
검색 결과는 후보일 뿐 출처 검증을 대체하지 않습니다.
Evidence JSON은 실제 원문 접근 정보와 검증 해시를 보관하되 원문 전문은 공개하지 않습니다.
원문 전체에 대한 전문가 심사나 모든 사실의 정확성을 보장하는 것은 아닙니다.
과거 발행분은 변경하거나 자동 소급 검증하지 않습니다.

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

### Source-quality observation (temporary)
See [policy, failure boundaries and observation milestones](docs/source-quality-observation-20261231.md). The scheduled generation workflow records source-quality warnings independently of verified report publication.

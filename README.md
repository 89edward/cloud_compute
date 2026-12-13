# 에이전트 폴더 메이커 · 웹 터미널 판

설문에 답하면 Claude Code · Codex · Gemini CLI가 바로 읽을 수 있는 작업 폴더를 만들어
ZIP으로 내려주고, **웹사이트 안에 터미널을 띄워 그 폴더에서 도구를 바로 실행**하게 해 주는
AWS 서비스입니다.

첫 번째 사이트(`cloudcom_final`)와 **별개의 저장소이자 별개의 스택**입니다. 설문·생성·조회
기능과 화면은 같고, 여기에 워크스페이스(웹 터미널)가 더해졌습니다.

| | 첫 번째 사이트 | 이 사이트 |
|---|---|---|
| 스택 | `agent-folder-maker-dev` | `agent-folder-ws-dev` |
| 폴더 | `cloudcom_final` | `cloudcom_final2` |
| 웹 터미널 | 없음 | **있음** (`워크스페이스` 화면) |
| 생성 ZIP | 지침 파일만 | 지침 파일 + `acp-term/` 로컬 브릿지 |

구현 지시서는 [AWS_IMPLEMENTATION.md](AWS_IMPLEMENTATION.md), 웹 터미널 설계는
`xterm_js_acp_term.md` 를 따랐습니다.

## 최종 제출 요약 (2026-12-16 발표 기준)

> 이 절이 최신입니다. 아래 절들은 개발 과정의 기록이라 일부 숫자가 그 당시 기준입니다.

- **운영 사이트**: https://d1sr4c36k59kod.cloudfront.net (AWS 서울 리전, 스택 `agent-folder-ws-dev`)
- **팀**: HS 에이전트 — 김은수(클라우드 · 데이터), 이학준(AI · API · 화면)
- **최종 시스템 구성도**: [`docs/최종_시스템_구성도.png`](docs/최종_시스템_구성도.png) (다시 그리기: `python scripts/arch_diagram.py docs/최종_시스템_구성도.png`)

![최종 시스템 구성도](docs/최종_시스템_구성도.png)

### 프로젝트 설명 (문제 · 사용자 · 성공 기준 · 팀 역할 · 주차별 변경)

**문제.** AI 도구에 새 대화마다 말투 · 수준 · 형식을 다시 설명해야 하고, 도구를 바꾸면 하던 일을 처음부터 다시 말해야 한다.
**사용자.** 공부 · 글쓰기 · 자료 정리에 Claude Code · Codex · Antigravity 같은 AI 도구를 둘 이상 쓰는 학생과 일반 사용자.

**성공 기준 (수행계획서)과 결과**

| 기준 | 목표 | 결과 |
|---|---|---|
| 지침 형식 통과 | 가상 설문 20건 중 19건 이상 | 20 / 20 |
| 요구사항 반영률 | 90% 이상 | 100% |
| 지침 길이 | 200줄 이하 | 최대 107줄 |
| 지침 적용 전후 비교 | 10문항 중 7문항 이상 우세 | 10 / 10 |
| 세 도구 이어 하기 | 5회 중 4회 이상 | 5 / 5 |
| 응답 시간 차이 | 5초 이내 | 6.2초 (미달, 측정 방식 차이) |
| 동시 100건 | 429 · 5xx 0건 | 0건 |
| 비용 | 예산 7달러 이내 | 12월 0.229달러 (12/12) |

**팀 역할.** 이학준 — 설문 · 검사 규칙 · 프리셋, 프롬프트와 출력 검사, AI 공급자 2종(Gemini · Claude), 폴더 템플릿 · 참고 자료 글자 추출, 사이트 · 워크스페이스 화면, 품질 평가 · 부하 재측정.
김은수 — SAM 템플릿 · IAM · S3 · SQS · DynamoDB · 경보, 배포, 저장 · TTL · 서명 URL, 부하 시험과 한도 조정, 폴더 경량화, 자동 넘기기(Gemini → Claude) · 사람별 하루 한도, 사람 평가.
공동 — 접수 / 제작 분리, 브릿지 보안, 결함 추적, 자동 테스트, 발표.

**주차별 변경**

| 주차 | 계획 | 실제 수행 · 바뀐 점 |
|---|---|---|
| 1주차 | 설문 규격 · 프리셋 · 로컬 시험 / 상태 API 배포 | 설문 8문항 · 프리셋 7종, 1차 배포, Lambda 별 IAM 역할 분리 |
| 2주차 | 웹 설문 · AI 호출 · 검사 / HTTPS · S3 · DB · 로그 | AI 공급자 전환 · 재시도 · 기본 폴더, CloudFront(OAC) · 멱등 · 버전 · 토큰 해시. **추가:** 웹 워크스페이스와 로컬 브릿지(2차 사이트) |
| 3주차 | IAM · 실패 처리 / 로그 · 비용 / 세 도구 점검 | 운영 fallback 검증, API 점검 22/22, **AI 호출이 API 30초 제한보다 길어 접수 / 제작을 SQS 로 분리**, AI 520건 부하 시험 · 한도 조정, 크롬 로컬 연결 차단 → 브릿지가 화면 제공, 폴더 1.1GB → 46MB |
| 4주차 | 품질 평가 · 보완 · 발표 | 워크스페이스 개편과 예전 폴더 업데이트, 사람별 하루 한도, **Gemini 실패 시 Claude 자동 넘기기**, 동시 100건 재측정(거절 0), 가상 설문 20건 평가, 전후 비교 10문항, 이어 하기 5회 · 응답 시간 측정, 예산 알림은 권한 문제로 콘솔 예산(5달러)으로 대체 |

### 배포 경로와 선택 이유

수행안내서의 **경로 C (Lambda + 생성형 AI API)** 를 골랐다. 자체 모델을 학습하지 않고 외부 생성형 AI
(Gemini, 실패 시 Claude)를 짧게 호출하는 구조라 SageMaker Endpoint 나 상시 실행 컨테이너가 필요 없고,
호출이 없을 때 비용이 거의 0 이다. 대신 Lambda 실행 시간 · API Gateway 30초 제한이 있어, 접수(generate-folder)와
제작(build-folder)을 SQS 로 나눴다.

### 제출 문서

| 문서 | 위치 |
|---|---|
| API 명세 (요청 · 응답 · 오류 코드 · 호출 예시) | [`docs/api.md`](docs/api.md) |
| IAM 권한 표 · 개인정보 | [`docs/iam.md`](docs/iam.md) |
| 비용 추정과 실측 | [`docs/cost.md`](docs/cost.md) |
| AI 품질 평가 | [`docs/quality_eval.md`](docs/quality_eval.md) |
| 운영 증거 (캡처) | [`docs/evidence/`](docs/evidence/) |
| 부하 시험 · 확장 설계 | [`scripts/load_compare.md`](scripts/load_compare.md) · [`docs/scaling.md`](docs/scaling.md) |
| 환경변수 이름 | [`.env.example`](.env.example) |
| 최종 발표 자료 | `docs/발표자료.pdf` |
| 백업 시연 영상 (3분) | [영상 다운](https://drive.google.com/file/d/1RB4YUvQm7HYjrT5x328k08jE6BiGgKEs/view?usp=sharing) |

### 저장소 구조 (수행안내서 권장 구조와 대응)

| 권장 | 이 저장소 | 내용 |
|---|---|---|
| `app/` | `src/generate_folder/` · `src/build_folder/` · `src/get_folder/` · `src/layers/common/agentfolder/` · `web/` | Lambda 함수 3개, 공용 코드, 사이트 화면 |
| `model/` | `src/layers/common/agentfolder/prompts.py` · `ai.py` | 프롬프트(버전 `p1`)와 AI 호출 · 출력 검사 · 넘기기 |
| `infra/` | `template.yaml` · `samconfig.toml.example` · `scripts/publish_web.ps1` | SAM 배포 설정 |
| `tests/` | `tests/` (Python) · `acp-term/test/` (Node) | 정상 · 오류 요청, 권한, 템플릿 검사 |
| `docs/` | `docs/` | 구성도, API, IAM, 비용, 품질, 증거 |
| (추가) | `acp-term/` | 사용자 PC 의 로컬 브릿지 (워크스페이스) |

### 무엇을 하나

설문 8문항에 답하면 AI가 맞춤 지침(GUIDE.md)과 작업 상태 파일(SESSION.md)이 든 폴더를 ZIP으로
만들어 줍니다. 폴더의 `acp-term/start.cmd` 를 실행하면 브라우저 워크스페이스에서 Claude Code ·
Codex · Antigravity CLI를 바꿔 가며, 같은 지침과 진행 상황으로 이어서 일할 수 있습니다.

### AWS 구성 (SAM 템플릿 `template.yaml` 하나)

| 서비스 | 역할 |
|---|---|
| CloudFront + S3(웹) | 설문 · 워크스페이스 화면 (OAC, HTTPS) |
| API Gateway (HTTP API) | `POST /folders` · `POST /folders/{id}/regenerate` · `POST /uploads` · `GET /folders/{id}` |
| Lambda generate-folder | 설문 검사, 사람별 · 전체 하루 한도, 202 접수, SQS 넣기 |
| SQS + DLQ | 제작 대기열 (AI 호출이 API 30초 제한보다 길 수 있어 비동기), 3회 실패는 DLQ |
| Lambda build-folder | AI 호출(Gemini 3.8 Flash, 실패 시 Claude Haiku 5.5), 글자 추출, ZIP 조립 |
| Lambda get-folder | 관리 토큰 확인 후 상태 · 버전 조회, 새 15분 다운로드 링크 (AI 호출 없음) |
| S3(데이터) | 설문 JSON · 참고 자료 · 결과 ZIP (비공개, 30일 수명 주기) |
| DynamoDB | 요청 상태 · 버전 · 멱등 키 · 하루 한도 카운터 (TTL 30일, 토큰은 해시만) |
| Secrets Manager | Gemini 키 · Claude 키 (build-folder만 읽기) |
| CloudWatch · X-Ray · SNS | 구조화 로그, 지표, 경보 5개 → 메일 |

### 최종 검증 결과

| 항목 | 목표 | 결과 |
|---|---|---|
| 지침 형식 통과 (가상 설문 20건, 실제 배포) | 19건 이상 | 20 / 20 |
| 요구사항 반영률 | 90% 이상 | 100% (87 / 87) |
| 지침 길이 | 200줄 이하 | 최대 107줄 |
| 지침 적용 전후 비교 10문항 | 7문항 이상 우세 | 10 / 10 (32 → 59점 / 60) |
| 세 도구 이어 하기 (Claude · Gemini · Codex) | 5회 중 4회 이상 | 5 / 5 |
| 응답 시간 차이 (세 곳 평균) | 5초 이내 | 6.2초 — 미달 (채팅 5.7 · 터미널 11.9 · PowerShell 11.7초. 매번 새로 켜는 두 곳끼리는 0.2초) |
| 동시 100건 부하 | 거절 없이 완료 | 100 / 100, 거절 0건, 중간 34.4초 · 최대 65.8초 |
| AI 자동 넘기기 | Gemini 실패 시 Claude가 생성 | 실제 배포에서 확인 (CloudWatch `model_failover` → `mode: ai`) |

자세한 내용: [`docs/quality_eval.md`](docs/quality_eval.md) · [`scripts/load_compare.md`](scripts/load_compare.md) ·
[`docs/scaling.md`](docs/scaling.md)

### 알려진 한계

- 응답 시간 차이는 6.2초로 목표(5초)를 넘었습니다. 채팅 탭은 AI를 띄워 둔 채라 빠르고, 나머지 두 곳은
  매번 새로 켜서 느립니다. 워크스페이스가 느리게 만드는 것은 아닙니다(같은 방식끼리 0.2초 차이).
- 월 예산 알림(AWS Budgets)은 템플릿에 있지만, 배포 계정에 예산 생성이 명시적으로 거부되어
  `MonthlyBudgetUsd=0` 으로 끄고 배포했습니다. 대신 계정 주인이 콘솔에 만든 월 5달러 예산(실제 85% · 100%,
  예상 100% 알림)을 씁니다. 12월 실제 비용은 0.229달러(12/12 기준)입니다.
- 대규모 확장 시 계정 Lambda 동시 실행 한도(400)가 첫 병목입니다 (`docs/scaling.md`).

### 빠른 배포

```powershell
aws configure --profile agent-folder      # 키는 직접 입력
$env:AWS_PROFILE = "agent-folder"
copy samconfig.toml.example samconfig.toml   # 값 확인
sam build
sam deploy
.\scripts\publish_web.ps1 -StackName agent-folder-ws-dev -Region ap-northeast-2
```

자세한 순서는 아래 [배포](#배포) 절을 따릅니다. 테스트: `python -m pytest -q` · `cd acp-term && npm test`.

## 웹 터미널 (워크스페이스)

```text
[브라우저 - 이 사이트 (CloudFront)]
  └─ 워크스페이스: xterm.js 터미널 + SESSION.md 뷰어 + AI 전환 버튼
         │
         │  ws://127.0.0.1:18888?token=일회용코드   (브라우저 ↔ 내 PC 직접)
         ▼
[내 PC - acp-term (로컬 브릿지)]
  └─ WebSocket 서버 + 가상 터미널(node-pty)
         │
         ▼
[압축을 푼 작업 폴더 + Claude / Codex / Gemini CLI]
```

**대화 내용과 파일 작업은 브라우저와 PC 사이에서만 오갑니다.** AWS는 정적 화면과 설문·ZIP
생성만 담당하고 터미널 트래픽은 전혀 거치지 않습니다. 각 AI 로그인도 공식 CLI를 그대로 쓰므로
약관 문제가 없습니다.

### 브릿지 보안 (셸 권한을 넘기는 서버이므로)

| 장치 | 내용 |
|---|---|
| 바인딩 | `127.0.0.1` 에서만 듣습니다. 다른 기기는 접속 불가 |
| 출처 검사 | 생성 시점에 박힌 사이트 주소에서 온 연결만 허용 |
| 일회용 토큰 | 실행할 때마다 새로 발급되는 6자리. 불일치 시 `1008 Bad token` |
| 단일 연결 | 이미 연결된 창이 있으면 두 번째 연결은 `1008 Already connected` |
| 토큰 노출 | 주소로 들어온 토큰은 읽은 뒤 `history.replaceState` 로 주소창에서 지웁니다 |

`tests/test_packaging.py` 가 위 네 가지가 코드에 남아 있는지 검사합니다.

### 두 가지 접속 경로 (중요)

| 경로 | 주소 | 동작 |
|---|---|---|
| **1순위** | `http://127.0.0.1:18888/` | acp-term 이 워크스페이스 페이지를 직접 보냅니다. 같은 출처라 **어떤 브라우저에서도** 막히지 않습니다 |
| 2순위 | 사이트의 `워크스페이스` 화면 | HTTPS 페이지에서 `ws://127.0.0.1` 로 붙습니다. 브라우저가 막을 수 있습니다 |

2순위를 먼저 만들었다가, 실제 배포에서 HTTPS 사이트의 연결이 브라우저에 막히는 것을 보고
1순위를 추가했습니다. 자세한 내용은 아래 [배포하며 겪은 것](#배포하며-겪은-것)에 적었습니다.

### 쓰는 법

1. 사이트에서 폴더를 만들고 ZIP을 받아 압축을 풉니다.
2. Node.js 18 이상을 설치합니다. (<https://nodejs.org>)
3. 폴더 안의 `acp-term/start.cmd` 를 더블클릭합니다. 연결 코드가 뜨고 브라우저가 열립니다.
4. **워크스페이스** 화면에서 연결하면 그 폴더에서 도구를 실행할 수 있습니다.
5. 상단 버튼으로 `claude` · `codex` · `gemini` 를 전환하고, **저장** 버튼으로
   `SESSION.md` 를 갱신합니다. 왼쪽 뷰어가 1초 간격으로 그 변화를 따라갑니다.

`node-pty` 가 설치되지 않은 PC에서는 파이프 모드로 떨어집니다. 명령은 돌지만 색상과 Y/N
대화형 프롬프트가 제한되며, 화면에 그 사실을 표시합니다.

## 배포하며 겪은 것

로컬 테스트만으로는 드러나지 않고 실제 배포에서야 보인 것들입니다.

1. **HTTPS 사이트에서 `ws://127.0.0.1` 연결이 막혔습니다.** 참고한 가이드는 최신 브라우저가
   보안 예외로 허용한다고 적었지만, 확인한 브라우저에서는 요청이 네트워크로 나가지도 못하고
   끊겼습니다. 그래서 **브릿지가 워크스페이스 페이지를 직접 보내는 경로**를 1순위로 만들었습니다.
   같은 출처가 되어 혼합 콘텐츠·사설망 정책에 걸리지 않습니다. 사이트 안의 터미널도 그대로
   두어, 브라우저가 허용하면 그 경로도 쓸 수 있습니다.
2. **크롬의 사설망 프리플라이트(OPTIONS)에 답하지 않으면 업그레이드 전에 끊깁니다.**
   `ws` 서버만으로는 OPTIONS 를 처리하지 못해, http 서버를 두고 그 위에 WebSocket 을 얹은 뒤
   `Access-Control-Allow-Private-Network: true` 를 돌려주게 했습니다.
3. **브릿지가 자기가 보낸 페이지의 출처를 허용 목록에 넣지 않아** 스스로 거절했습니다.
   실행 포트의 `127.0.0.1` · `localhost` 를 자동으로 더합니다.
4. **CloudFront 무효화 경로가 Git Bash 의 경로 변환에 걸렸습니다.** `--paths "/terminal.js"` 가
   윈도 경로로 바뀌어 거절당했습니다. `MSYS_NO_PATHCONV=1` 을 붙여야 합니다.

1~3 은 `tests/test_packaging.py` 가 코드에 남아 있는지 검사합니다.

## 구성

```
브라우저 ──HTTPS──> CloudFront ──OAC──> S3 (web)        정적 화면
    │
    └──HTTPS──> API Gateway (HTTP API)
                   ├── POST /folders                        ─┐
                   ├── POST /folders/{requestId}/regenerate  ├─> Lambda GenerateFolder
                   └── GET  /folders/{requestId}             ──> Lambda GetFolder

(최종본은 접수 generate-folder → SQS → 제작 build-folder 로 나뉘었습니다. 위 "최종 제출 요약" 참고)
BuildFolder    ─> Secrets Manager (Gemini 키 · Claude 키)
                  모델 API (AI마다 정상 1회, 실패 시 1회 재시도까지 최대 2회)
                    · gemini    (운영 기본값) - REST 직접 호출, 추가 의존성 없음
                    · anthropic (Gemini 실패 시 넘기기) - anthropic SDK
                  S3 (data): requests/<id>/v00001/input.json, agent-folder.zip
                  DynamoDB: 요청·버전·멱등·일일 한도 레코드

GetFolder      ─> DynamoDB 읽기, 결과 ZIP 서명 URL 발급 (비밀 접근·쓰기 권한 없음)
```

| API | 함수 | 하는 일 |
|---|---|---|
| `POST /folders` | GenerateFolder | 설문 검사 → 요청 번호·관리 토큰 발급 → 지침 생성 → ZIP 저장. 요청 번호·버전·관리 토큰·미리보기·15분 다운로드 URL 반환 |
| `POST /folders/{requestId}/regenerate` | GenerateFolder | 관리 토큰 검증 후 수정한 설문 전체로 **새 버전** 생성. 이전 버전 보존 |
| `GET /folders/{requestId}` | GetFolder | 관리 토큰 검증 후 상태·버전 목록 반환. 완료된 버전은 미리보기와 **새** 15분 URL. `?version=N` 으로 이전 버전 조회 |

재생성·조회 토큰은 `Authorization: Bearer <관리 토큰>` 헤더로만 보냅니다.
DynamoDB에는 토큰의 SHA-256 해시만 들어갑니다.

### 관리 토큰과 다운로드 URL은 역할이 다릅니다

| | 관리 토큰 | 임시 다운로드 URL |
|---|---|---|
| 역할 | 이 요청을 재생성·재조회할 권한 | 이 버전의 ZIP 1개를 받는 주소 |
| 유효 기간 | 보관 기한(기본 30일) | 15분 |
| 전달 방법 | Authorization 헤더 | 브라우저가 그대로 열기 |
| 저장 | 서버에는 해시만, 브라우저 sessionStorage | 저장하지 않음 |

관리 토큰은 **최초 생성 응답에 한 번만** 들어갑니다. URL·쿼리스트링·로그에는 넣지 않습니다.

## 폴더 구성

```
template.yaml                     SAM 템플릿 (HTTP API · 두 함수 · 역할 2개 · 버킷 2개 · DynamoDB · CloudFront)
samconfig.toml.example            배포 매개변수 예시 (복사해 samconfig.toml 로 쓰기)
src/
  layers/common/                  Lambda 레이어 (ContentUri). sam build 가 python/ 을 붙인다
    requirements.txt              비어 있음(ASCII). 빌더가 읽는 매니페스트
    agentfolder/
    config.py       환경변수, 예산·한도
    validation.py   설문 8문항 검사, 입력 토큰 한도
    presets.py      용도별 프리셋과 선택지 (web/options.js 와 쌍)
    prompts.py      프롬프트 조립, 모델 출력 검사
    ai.py           Secrets Manager + Anthropic 호출 (시간 예산, 재시도 1회)
    templates.py    GUIDE.md / 도구별 .md / SESSION.md / README.md / .gitignore 생성, 기본 템플릿
    packaging.py    ZIP 생성
    objects.py      S3 키 결정, PutObject, 서명 URL
    store.py        DynamoDB (요청·버전·멱등·일일 한도)
    http.py         요청 파싱, 응답·CORS
    obs.py          구조화 로그와 CloudWatch(EMF) 지표, 민감 필드 차단
    errors.py       오류 분류
  generate_folder/app.py          POST /folders, POST /folders/{id}/regenerate
  get_folder/app.py               GET /folders/{id}
acp-term/                         로컬 브릿지 (WebSocket + node-pty). 개발용 원본
  server.js, package.json, start.cmd
src/layers/common/agentfolder/bridge/   ZIP에 함께 나가는 브릿지 사본 (허용 출처를 생성 시 주입)
web/                              정적 화면 (둘러보기 · 예시 · 설문 · 워크스페이스 · 결과 · 조회)
  index.html, styles.css, app.js, options.js, config.js
  terminal.js                     워크스페이스: xterm.js 연결, SESSION.md 뷰어, AI 전환 버튼
  vendor/                         xterm.js 5.5.0 + fit 애드온 (CDN 대신 직접 서빙, MIT)
  examples.js                     팀이 작성한 예시(프리셋). 정적 데이터이므로 예시 열람은 AI 호출 0회.
                                  설문 초기값만 채우고 서버로는 예시 ID를 보내지 않는다
scripts/
  local_dev.py                    AWS 없이 화면+API 를 돌려 보는 개발 서버
  publish_web.ps1                 정적 파일 업로드 + 캐시 무효화
  smoke_api.py                    배포한 API 끝-끝 확인
tests/                            pytest (가짜 DynamoDB·S3·Secrets·모델)
```

`src/layers/common/agentfolder/` 가 공통 모듈이고 Lambda 레이어로 두 함수에 붙습니다.
함수 코드(`app.py`)는 각자 자기 디렉터리에만 있습니다.

## 로컬 테스트

필요한 것: Python 3.11+ (여기서는 3.13), `pytest`, `boto3`, `pyyaml`.
AWS 자격 증명 없이 돌아갑니다. 네트워크도 쓰지 않습니다.

```powershell
python -m pip install pytest boto3 pyyaml
python -m pytest -q
```

마지막 실행 결과: **117 passed, 1 skipped** (Python 3.13.4 / pytest 9.1.1 / Windows 10).

### 화면까지 함께 돌려 보기 (AWS 없이)

진짜 Lambda 핸들러를 그대로 호출하고 DynamoDB · S3 · Secrets Manager 자리에만 메모리
가짜를 끼운 개발 서버가 있습니다. 설문 제출 → 미리보기 → ZIP 다운로드 → 조회 → 재생성을
브라우저에서 그대로 해 볼 수 있습니다.

```powershell
python scripts/local_dev.py --port 5174 --fake-ai
```

`--fake-ai` 는 고정된 테스트 응답으로 AI 경로(`mode=ai`)를 돌립니다. 플래그 없이 실행하면
모델을 부르지 않고 기본 폴더(fallback) 경로를 보여 줍니다. 실제 키로 확인하려면
`ANTHROPIC_API_KEY` 를 환경변수에 넣고 `--real-ai` 를 줍니다.
저장은 모두 메모리에 있어 서버를 끄면 사라집니다. 개발·시연 전용입니다.

무엇을 확인하는지:

| 파일 | 확인 내용 |
|---|---|
| `tests/test_validation.py` | 설문 8문항 검사, 구체적 작업 20~500자, 도구 1개 이상, 참고 자료 .md/.txt·3개·200KB, 확장자만 바꾼 바이너리 거부, 경로 포함 파일명 정리, 6,000토큰 초과 시 축소 안내, 토큰 해시 저장 |
| `tests/test_packaging.py` | 선택한 도구의 파일만 들어가는지, 도구별 지침이 공통 지침과 SESSION.md 규칙을 담는지, 참고 자료 안전 파일명, fallback 폴더의 완성도, 모델 출력 검사 |
| `tests/test_generate_handler.py` | 정상 생성, 입력 오류 반환, 중복 제출(모델 1회), 처리 중 재시도 409, 멈춘 요청 복구, 두 번 실패 후 fallback, 형식 오류 1회 재시도, 영구 오류 재시도 안 함, 시간 예산 부족, 저장 실패 기록, 일일 한도, 재생성·토큰 검증·만료, CORS, 로그에 설문·토큰·URL 없음 |
| `tests/test_get_handler.py` | 최신·지정 버전 조회, 조회 시 모델 호출 0회, 만료된 링크 뒤 새 링크 발급, 틀린 토큰 401, 만료 410, 없는 버전 404, 처리 중 상태만, fallback 표시, 기록된 키만 서명, 조회 함수는 쓰기 호출 없음 |
| `tests/test_folder_handoff.py` | ZIP을 실제로 풀어 파일 구성 확인, 한 도구가 SESSION.md를 갱신하면 다른 도구가 같은 네 항목을 읽어 이어 가는지 |
| `tests/test_*_handler.py` (의존 실패) | DynamoDB·S3 오류를 `dependency_failed` 503 으로 분류하는지 (입력 오류·알 수 없는 오류와 구분) |
| `tests/test_gemini_provider.py` | Gemini 경로가 같은 프롬프트·같은 출력 검사·같은 재시도 예산(최대 2회)을 지키는지, 키가 URL이 아닌 헤더로 가는지, 연결·읽기 타임아웃이 각각 지정되는지, 실패 시 기본 폴더로 떨어지는지 |
| `tests/test_template.py` | 업무 Lambda가 정확히 2개, 세 경로가 의도한 함수로, 역할 2개 분리, 조회 역할에 비밀·쓰기 권한 없음, S3 권한 범위, 로그 그룹 범위, 버킷 공개 차단, 수명 주기(이전 버전 포함), TTL, 스로틀, CORS 출처 |

## 배포

> 아래 명령은 이 저장소 기준입니다. 실행하지 않은 상태로 적어 둔 것이므로 처음
> 배포할 때는 출력을 확인하면서 진행하세요.

### 0. 도구와 계정 확인

```powershell
aws --version
sam --version
aws sts get-caller-identity
aws configure get region
```

개발 계정인지 `Account` 값으로 확인하고, 리전은 `ap-northeast-2`(또는 쓰려는 리전)로
맞춥니다. 계정·리전이 다르면 아래 전부를 다시 하게 됩니다.

### 1. 비밀 준비

Anthropic API 키를 Secrets Manager에 넣습니다. **키 값은 저장소·템플릿·웹 번들에 넣지 않습니다.**
이미 비밀이 있으면 ARN만 확인하면 됩니다.

비밀은 **평문 문자열**이어도 되고 JSON이어도 됩니다. 코드가 둘 다 읽습니다
(JSON이면 `AnthropicSecretJsonKey` 가 가리키는 키를, 아니면 문자열 전체를 씁니다).

PowerShell에서는 JSON을 명령줄에 직접 쓰면 따옴표가 깨집니다. 파일로 넘기세요.

```powershell
Set-Content -Path "$env:TEMP\afm-secret.json" -Value (@{ANTHROPIC_API_KEY = "<키>"} | ConvertTo-Json -Compress) -Encoding ascii
```

```powershell
aws secretsmanager create-secret --name agent-folder/anthropic --secret-string "file://$env:TEMP\afm-secret.json"
```

```powershell
Remove-Item "$env:TEMP\afm-secret.json" -Force
```

키를 바꿀 때는 `create-secret` 대신 `put-secret-value --secret-id agent-folder/anthropic --secret-string "file://..."` 를 씁니다.

**Gemini로 배포할 때**는 같은 방식으로 키 이름만 바꿔 넣고, 배포 매개변수에서
`Provider=gemini`, `AnthropicSecretJsonKey=GEMINI_API_KEY`, `ModelId=gemini-2.5-flash` 를 줍니다.

```powershell
Set-Content -Path "$env:TEMPfm-secret.json" -Value (@{GEMINI_API_KEY = "<키>"} | ConvertTo-Json -Compress) -Encoding ascii
```

```powershell
aws secretsmanager list-secrets --query "SecretList[?starts_with(Name,'agent-folder')].[Name,ARN]" --output table
```

### 2. 모델 ID 확인

지시서의 그림에 있는 `Haiku 5.5`는 후보명입니다. **계정에서 실제로 호출되는 ID**를
먼저 확인하고 그 값을 `ModelId` 매개변수로 넣습니다.

```powershell
python -m pip install anthropic
```

```powershell
$env:ANTHROPIC_API_KEY = "<키>"
```

```powershell
python -c "import anthropic,os;c=anthropic.Anthropic(api_key=os.environ['ANTHROPIC_API_KEY']);print([m.id for m in c.models.list(limit=20).data])"
```

```powershell
python -c "import anthropic,os;c=anthropic.Anthropic(api_key=os.environ['ANTHROPIC_API_KEY']);print(c.messages.create(model='claude-haiku-5-5',max_tokens=16,messages=[{'role':'user','content':'ping'}]).content[0].text)"
```

두 번째 명령이 404/400 이면 그 ID는 쓸 수 없습니다. 목록에서 나온 ID로 바꿔 다시 확인하세요.
`ANTHROPIC_API_KEY` 는 이 확인용으로 셸에만 두고, 서비스는 Secrets Manager에서만 읽습니다.

### 3. 검증 · 빌드 · 배포

```powershell
sam validate --lint --template template.yaml
```

```powershell
sam build
```

**Docker는 필요 없습니다.** 이 저장소에서 실제로 확인했습니다. `sam build` 는 함수의
아키텍처(arm64)에 맞는 리눅스 휠을 내려받습니다. Windows에서 빌드해도
`pydantic_core`·`jiter` 가 `cpython-313-aarch64-linux-gnu.so` 로 들어갑니다.
컨테이너 빌드를 쓰고 싶으면 `sam build --use-container` 도 됩니다(Docker 필요).

빌드가 끝나면 이렇게 되어 있어야 합니다. 다르면 Lambda에서 import가 깨집니다.

```
.aws-sam/build/CommonLayer/python/agentfolder/...   <- /opt/python/agentfolder
.aws-sam/build/GenerateFolderFunction/app.py + anthropic 패키지
.aws-sam/build/GetFolderFunction/app.py             <- 9KB, 모델 SDK 없음
```

> 레이어의 `ContentUri` 는 `src/layers/common` 이고 그 아래에 `python/` 디렉터리를
> **두지 않습니다.** 두면 `sam build` 가 `python/python/agentfolder` 로 이중 중첩해
> `/opt/python` 에서 import 되지 않습니다. `tests/test_template.py` 가 이 구조를 지킵니다.
>
> `requirements.txt` 에는 한글 주석을 넣지 않습니다. Windows 기본 코덱(cp949)으로 읽다가
> `sam build` 가 `'cp949' codec can't decode byte` 로 실패합니다.

```powershell
sam deploy --guided
```

`--guided` 에서 물어보는 값:

| 항목 | 넣을 값 |
|---|---|
| Stack Name | `agent-folder-maker-dev` |
| AWS Region | 1단계에서 확인한 리전 |
| `Provider` | `anthropic` (기본) 또는 `gemini` |
| `AnthropicSecretArn` | 1단계의 비밀 ARN |
| `AnthropicSecretJsonKey` | 비밀 JSON 안의 키 이름 (`ANTHROPIC_API_KEY` 또는 `GEMINI_API_KEY`) |
| `ModelId` | 공급자에 맞는 모델 ID (`claude-haiku-5-5`, `gemini-2.5-flash` 등) |
| `RetentionDays` | `30` |
| `DownloadUrlTtlSeconds` | `900` |
| `DailyGenerationLimit` | `200` (예산에 맞춰 조절) |
| `ApiRateLimit` / `ApiBurstLimit` | `5` / `10` |
| `LogRetentionDays` | `30` |
| `ExtraAllowedOrigin` | 비움 (로컬 화면에서 호출할 때만 `http://localhost:5173` 같은 값) |
| `ForceModelError` | 비움 |
| Capabilities | `CAPABILITY_IAM` 허용 |

두 번째 배포부터는 `samconfig.toml.example` 을 `samconfig.toml` 로 복사해 값을 채우고
`sam deploy` 만 실행하면 됩니다. `samconfig.toml` 은 `.gitignore` 에 있습니다.

### 4. 정적 파일 업로드와 API 주소 연결

`web/config.js` 의 `apiBaseUrl` 이 비어 있으면 화면이 아무것도 호출하지 않습니다.
아래 스크립트가 스택 출력에서 API 주소를 읽어 `config.js` 를 채운 사본을 올리고
CloudFront 캐시를 비웁니다. (저장소의 `web/config.js` 는 그대로 둡니다.)

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\publish_web.ps1 -StackName agent-folder-maker-dev -Region ap-northeast-2
```

(실행 정책이 열려 있으면 `.\scripts\publish_web.ps1 -StackName ... -Region ...` 로도 됩니다.)

직접 하려면:

```powershell
aws cloudformation describe-stacks --stack-name agent-folder-maker-dev --query "Stacks[0].Outputs" --output table
```

출력의 `ApiBaseUrl` 을 `web/config.js` 에 적고, `WebBucketName` 으로 `aws s3 sync web s3://<버킷> --delete` 한 뒤
`aws cloudfront create-invalidation --distribution-id <DistributionId> --paths "/*"` 를 실행합니다.

### 5. HTTPS 접속과 통합 확인

스택 출력 `WebUrl` (`https://<배포ID>.cloudfront.net`) 로 접속합니다. HTTP는
CloudFront가 HTTPS로 돌립니다.

```powershell
python scripts/smoke_api.py https://<api-id>.execute-api.ap-northeast-2.amazonaws.com/prod
```

스크립트가 확인하는 것: 생성 → 중복 제출(같은 버전) → 조회(새 링크) → 틀린 토큰 401 →
없는 요청 404 → 재생성(새 버전) → 이전 버전 조회 → 두 ZIP 내려받아 파일 구성.

화면에서 직접 확인할 순서:

1. 시험 준비 설문을 넣고 **폴더 만들기** → 미리보기·관리 토큰·다운로드 링크가 나오는지
2. ZIP을 받아 선택한 도구의 지침 파일과 내가 쓴 요구사항이 들어 있는지
3. **다시 받기 · 재생성** 탭에서 요청 번호·관리 토큰으로 조회 → 새 링크가 나오는지
4. 설문을 고쳐 재생성 → 버전 기록에 v1·v2가 모두 보이고 v1도 받히는지
5. 틀린 토큰, 20자 미달 작업, 파일 4개 올리기로 오류 화면 확인

fallback 경로를 실제 스택에서 보여 줘야 하면 `ForceModelError=transient` 로 재배포해
생성해 보고(화면과 DynamoDB에 `fallback` 표시), **확인한 뒤 반드시 빈 값으로 되돌립니다.**

> `sam deploy --parameter-overrides ForceModelError=transient` 처럼 **일부만** 넘기면
> 나머지 매개변수가 함께 전달되지 않아 `AnthropicSecretArn` 같은 기본값 없는 항목에서
> 배포가 실패합니다. `samconfig.toml` 의 `parameter_overrides` 에서 그 값만 고치고
> `sam deploy` 를 실행하세요. 빈 값은 `ForceModelError=""` 처럼 따옴표로 적습니다.
> 따옴표 없는 `ForceModelError=` 는 SAM 파서가 항목째로 버립니다.

```powershell
(Get-Content samconfig.toml) -replace 'ForceModelError=\S*', 'ForceModelError=transient' | Set-Content samconfig.toml -Encoding utf8; sam deploy
```

확인이 끝나면 되돌립니다.

```powershell
(Get-Content samconfig.toml) -replace 'ForceModelError=\S*', 'ForceModelError=""' | Set-Content samconfig.toml -Encoding utf8; sam deploy
```

### 6. 로그와 지표

```powershell
sam logs --stack-name agent-folder-maker-dev --name GenerateFolderFunction --tail
```

CloudWatch 지표는 네임스페이스 `agent-folder-maker-dev`(스택명)에 EMF로 들어갑니다:
`GenerationLatencyMs`(Mode 차원), `GenerationCompleted`, `FallbackCount`(ErrorClass 차원),
`ModelCallFailure`, `RequestFailure`, `IdempotentReplay`, `VersionRecovered`,
`DailyLimitRejected`, `TokenRejected`.

로그에는 요청 번호·처리 시간·오류 분류만 남고 **설문 원문·관리 토큰·서명 URL은 남지 않습니다**
(`obs.py` 의 허용 필드 목록으로 강제하고, `test_generate_handler.py` 가 확인합니다).
API Gateway 액세스 로그도 쿼리스트링을 남기지 않습니다.

## 자원 정리

발표·시연이 끝난 **직후** 정리합니다. 대상 스택은 **`agent-folder-ws-dev`** (위에서 만든 개발 스택)
하나이며, 1단계에서 만든 비밀은 다른 용도로 쓰면 남겨 둡니다.

S3 버킷은 비어 있지 않으면 삭제가 실패하므로 먼저 비웁니다. 데이터 버킷은 버전 관리가
켜져 있어 이전 버전까지 지워야 합니다.

```powershell
$web = aws cloudformation describe-stacks --stack-name agent-folder-ws-dev --query "Stacks[0].Outputs[?OutputKey=='WebBucketName'].OutputValue" --output text; aws s3 rm "s3://$web" --recursive
```

```powershell
$data = aws cloudformation describe-stacks --stack-name agent-folder-ws-dev --query "Stacks[0].Outputs[?OutputKey=='DataBucketName'].OutputValue" --output text; python -c "import boto3,sys;b=boto3.resource('s3').Bucket(sys.argv[1]);b.object_versions.delete()" $data
```

```powershell
sam delete --stack-name agent-folder-ws-dev
```

```powershell
aws secretsmanager delete-secret --secret-id agent-folder/anthropic --recovery-window-in-days 7
aws secretsmanager delete-secret --secret-id agent-folder/gemini --recovery-window-in-days 7
```

삭제 후 확인:

```powershell
aws cloudformation describe-stacks --stack-name agent-folder-ws-dev
```

`Stack with id ... does not exist` 가 나오면 정리된 것입니다.

## 비용

| 항목 | 목표 | 실제 |
|---|---|---|
| AI (Anthropic) | $2 | **측정 안 함** - 배포하지 않아 실호출이 없습니다 |
| AWS | $5 | **측정 안 함** - 같은 이유 |

비용을 누르는 장치: 생성당 모델 호출 최대 2회, 입력 6,000토큰·출력 2,000토큰 상한,
조회는 모델을 부르지 않음, 중복 제출은 저장된 결과를 반환, 일일 생성 한도
(`DailyGenerationLimit`), API 스로틀(`ApiRateLimit`/`ApiBurstLimit`), 30일 수명 주기와 TTL,
로그 보존 30일.

배포한 뒤에는 Cost Explorer 또는 예산 알림으로 실제 금액을 확인하고 이 표의 "실제" 칸을
채우세요. 토큰 사용량은 `GenerateFolder` 로그의 `inputTokens` / `outputTokens` 로 볼 수 있습니다.

## 실제 배포에서 확인한 것

`ap-northeast-2` 에 배포해 아래를 실제로 확인했습니다.

| 완료 판정 | 결과 |
|---|---|
| 업무 Lambda가 정확히 두 개, 세 경로가 의도한 함수로 | **확인** — `POST /folders` · `POST /folders/{id}/regenerate` → generate-folder, `GET /folders/{id}` → get-folder |
| 웹에서 설문 제출 → ZIP 다운로드, 선택한 도구 지침과 사용자 요구 포함 | **확인** — CloudFront 화면에서 제출 → `CLAUDE.md`·`AGENTS.md` 포함 ZIP |
| AI가 설문에 맞춰 만든 지침 | **확인** — `mode: ai`. 설문의 약점 주제·가용 시간·수준이 지침에 반영됨 |
| AI 오류를 두 번 유도하면 기본 폴더, 화면·DB에 fallback | **확인** — `ForceModelError=transient` 로 1차 실패(`retry: true`) → 2차 실패 → 기본 폴더 다운로드, DB `mode=fallback` / `isFallback=true` / `errorClass=model_unavailable` / `modelId=-`. 확인 후 빈 값으로 원복 |
| 웹 버킷·데이터 버킷 직접 접근 차단, HTTP→HTTPS 전환 | **확인** — S3 직접 호출 403 / CloudFront 200 / `http://` 는 301 리다이렉트 |
| 조회 시 AI 호출이 늘지 않음, 만료 후 새 링크로 같은 버전 | **확인** — 로그 집계로 생성 3건 = 모델 호출 3회, 조회 2건은 0회 추가. `scripts/smoke_api.py` **17/17** |
| 잘못된 토큰·없는 요청·중복 제출·재생성·이전 버전 | **확인** — 401 / 404 / 같은 버전 / v2 생성 / v1 재조회 |

### 배포해 보고서야 잡힌 결함 두 가지

로컬 테스트 114개를 모두 통과한 상태에서도 아래 둘은 전혀 드러나지 않았습니다. 가짜 S3는
서명을 하지 않고, HTTP 테스트는 `Origin` 헤더를 보내지 않기 때문입니다.

1. **S3 서명 URL의 리전 불일치** — botocore 기본 주소 방식이 레거시 글로벌 호스트
   `<버킷>.s3.amazonaws.com` 로 URL을 만들고, S3는 그것을 us-east-1 로 봅니다. 서명은
   `ap-northeast-2` 라 모든 다운로드가 `AuthorizationQueryParametersError` 로 400이 났습니다.
   `objects._client()` 에 `s3={"addressing_style": "virtual"}` 을 지정해 고쳤고,
   실제 botocore 클라이언트로 호스트를 검사하는 테스트를 넣었습니다.
2. **fallback 리허설 스위치가 한 번만 실패했음** — `ForceModelError=transient` 가
   `ModelError` 를 직접 던지는데, 재시도 대상이 `model_format` 뿐이라 재시도 없이 끝났습니다.
   완료 판정은 "두 번 유도"를 요구하므로 재시도 대상 분류를 전송 계층 오류와 같게 넓혔습니다
   (`model_unavailable` · `model_throttled` · `model_timeout` 포함). 설정 오류(`model_config`)는
   여전히 재시도하지 않습니다.
3. **CORS가 아예 설정되지 않음** — `CorsConfiguration` 안에 `!If` 를 쓰면 SAM이 CORS 블록을
   망가뜨려(`allowOrigins` 키가 사라짐) 배포된 API의 CORS가 `null` 이 됩니다. 브라우저는
   프리플라이트에서 막힙니다. 조건 함수를 빼서 고쳤고, **SAM 변환을 로컬에서 돌려
   `x-amazon-apigateway-cors` 를 검사하는 테스트**를 넣어 배포 전에 잡히도록 했습니다.

## 미검증 항목

배포해서 확인한 것은 위 절에 있습니다. 아직 확인하지 못한 것은 아래가 전부입니다.

로컬에서만 확인한 것(배포 전 단계, `scripts/local_dev.py` + Docker)도 함께 적어 둡니다.

- `sam validate --lint`, `sam build`, `sam build --use-container` 통과 (SAM CLI 1.174.0)
- `sam local invoke` 로 실제 Lambda 런타임 이미지에서 두 함수 실행 — 레이어가 `/opt` 로 붙고,
  설문 오류 400 / 멱등 키 누락 400 / 토큰 없음 401 / DynamoDB 거부 503 이 의도대로 나옴
- 로컬 개발 서버(메모리 가짜 AWS)에서 화면 전체 흐름

| 미검증 항목 | 확인 방법 | 필요한 것 |
|---|---|---|
| S3 서명 URL이 15분 뒤 실제로 만료되는지 | 링크를 받고 15분 뒤 열기 | 시간 경과 |
| DynamoDB TTL·S3 수명 주기가 30일에 실제로 지우는지 | 보관 기한 경과 관찰 (설정 자체는 배포로 확인됨) | 시간 경과 |
| API 스로틀·일일 한도가 실제로 429를 주는지 | 반복 호출 | 부하 발생 필요 |
| 조회 함수가 비밀을 못 읽는지 (AccessDenied) | 임시 코드로 호출 | 배포 변경 필요 |
| Claude Code · Codex · Gemini CLI로 폴더를 실제로 쓰는 시험 (한 도구가 "저장" → 다른 도구가 `SESSION.md` 읽고 이어 가기) | ZIP을 풀고 각 도구를 로그인해 실행 | 각 도구 설치·로그인 |
| 비용 실측 (AI $2 / AWS $5 대비) | Cost Explorer, 예산 알림 | 하루 이상 누적 필요 |

> **공급자**: 지시서는 Anthropic 키를 명시했고 그 경로가 구현돼 있습니다. 운영은 비용 때문에
> `Provider=gemini` 로 하고, Gemini가 끝내 실패하면 Claude Haiku 5.5 가 대신 만들도록
> (`FallbackProvider=anthropic`) 했습니다. 2026-12-06 실제 배포에서 Claude 경로 실호출을
> 확인했습니다(`model_failover` → `model_call_ok`, provider anthropic).

구조로 대신 확인한 것: 폴더를 실제로 풀어 파일 구성과 `SESSION.md` 네 항목 인계는
`tests/test_folder_handoff.py` 가, 템플릿의 함수 수·경로 연결·권한 범위는
`tests/test_template.py` 가 확인합니다. 둘 다 실제 도구 실행과 실제 배포를 대신하지는 않습니다.

## 설계 메모

- **멱등** - 브라우저가 제출마다 무작위 키를 만들고, 서버가 그 키로 조건부 생성합니다.
  같은 키 재제출은 저장된 결과를 반환하고 모델을 다시 부르지 않습니다. 처리 중이면 409,
  타임아웃으로 `PROCESSING` 이 남은 뒤(기본 120초)에는 같은 버전을 다시 만들어 복구합니다.
- **버전** - 재생성은 `latestVersion` 원자적 증가로 새 버전을 만들고 이전 버전은 건드리지
  않습니다. 완료된 버전은 덮어쓰지 못하도록 조건부 쓰기로 막습니다.
- **저장 순서** - ZIP·입력 JSON을 S3에 쓴 뒤 마지막에 DynamoDB를 완료로 바꿉니다.
  완료 레코드에는 반드시 실제 객체가 있습니다. 저장 실패는 `storage_put` / `storage_db` 로
  구분해 `FAILED` 로 기록하고, 사용자에게는 입력 오류와 다른 502를 돌려줍니다.
- **시간 예산** - 모델 호출 전에 남은 실행 시간에서 저장용 8초를 먼저 뺍니다. 남은 시간이
  모자라면 모델을 부르지 않고 기본 폴더로 넘어갑니다. 연결 3초 / 읽기 20초 타임아웃.
- **서명 URL** - 클라이언트가 보낸 키로는 서명하지 않습니다. DynamoDB에 기록된 키가
  `requests/<id>/v<버전>/agent-folder.zip` 형식과 일치할 때만 서명합니다.
- **공급자 전환** - 모델 호출은 `ModelClient` 하나에만 들어 있어서, 프롬프트·출력 검사·
  ZIP 템플릿·fallback·멱등·버전 관리는 공급자와 무관하게 그대로입니다. Gemini 경로는
  `http.client` 로 직접 호출해 패키지에 의존성이 늘지 않고, 연결(3초)·읽기(남은 시간에 맞춘
  최대 20초) 타임아웃을 각각 지정합니다. 키는 `x-goog-api-key` 헤더로만 보내고 URL에 넣지
  않습니다.
- **선택지 두 곳** - `presets.py` 와 `web/options.js` 가 같은 값을 들고 있고
  `test_web_options_match_presets` 가 둘을 비교합니다.

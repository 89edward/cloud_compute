# API 명세 — 에이전트 폴더 메이커

- 기본 주소: `https://x2ww1krkfi.execute-api.ap-northeast-2.amazonaws.com/prod` (API Gateway HTTP API)
- 형식: 요청 · 응답 모두 JSON (`Content-Type: application/json`)
- 호출 허용 출처(CORS 검사): 사이트 주소(CloudFront)
- 경로 4개 · 함수 2개가 받는다. 실제 AI 호출은 대기열(SQS) 뒤의 build-folder 가 한다.

| 메서드 · 경로 | 받는 함수 | 하는 일 | 성공 |
|---|---|---|---|
| `POST /uploads` | generate-folder | 참고 자료를 S3 로 바로 올릴 주소를 파일마다 발급 | 200 |
| `POST /folders` | generate-folder | 설문 검사 → 요청 번호 · 관리 토큰 발급 → 제작 대기열에 넣기 | 202 |
| `POST /folders/{requestId}/regenerate` | generate-folder | 관리 토큰 확인 후 고친 설문으로 새 버전 만들기 (이전 버전 보존) | 202 |
| `GET /folders/{requestId}` | get-folder | 관리 토큰 확인 후 상태 · 버전 조회, 완료면 새 15분 다운로드 링크 (AI 호출 없음) | 200 |

## 공통 계약

| 구분 | 필드 | 설명 |
|---|---|---|
| 요청 | `idempotencyKey` | 제출마다 브라우저가 만드는 무작위 키. 같은 키로 다시 보내면 새로 만들지 않고 처음 결과를 돌려준다 |
| 요청 | `survey` | 설문 8문항 (아래) |
| 요청 | `clientId` | 브라우저 번호 (하루 한도용, 선택). 서버는 되돌릴 수 없게 바꾼 값만 저장 |
| 요청 헤더 | `Authorization: Bearer <관리 토큰>` | 재생성 · 조회에만. 토큰은 주소창(쿼리)에 넣지 않는다 |
| 응답 | `requestId` | 요청을 끝까지 추적하는 식별자 (로그 · DB · S3 경로에 같은 값) |
| 응답 | `version` | 결과 버전 (재생성할 때마다 1씩 증가) |
| 응답 | `modelId` · `promptVersion` | 결과를 만든 모델과 프롬프트 버전 (예: `gemini-3.8-flash` · `p1`) |
| 응답 | `mode` · `isFallback` | `ai` = AI 가 만듦, `fallback` = AI 가 실패해 기본 폴더 |
| 오류 | `error.code` · `error.message` | 기계용 코드와 사용자가 읽을 문장. 입력 오류는 `error.details.fields` 에 항목별 사유 |
| 로그 | `requestId` · `status` · `durationMs` · `errorCode` · `errorClass` | CloudWatch 에 모든 요청마다 남김 (설문 원문 · 토큰 · 링크는 남기지 않음) |

## 설문 (`survey`)

| 필드 | 형식 | 규칙 |
|---|---|---|
| `purpose` | 문자열 | `exam_prep` `research` `writing` `coding` `data` `planning` `other` 중 하나 |
| `task` | 문자열 | 20~500자 |
| `level` | 문자열 | `beginner` `intermediate` `advanced` |
| `outputFormat` | 문자열 | `study_plan` `summary` `checklist` `qa_set` `draft` `report` `code` |
| `tone.language` · `tone.style` | 문자열 | `ko` `en` · `formal` `friendly` `concise` |
| `constraints` | 문자열 | 2~500자 (없으면 "특별한 제약 없음") |
| `references` | 배열 (선택) | 최대 10개, 파일당 30MB, 합계 100MB. 항목 `{name, uploadId, bytes}` (`uploadId` 는 `POST /uploads` 가 준 값) |
| `tools` | 배열 | `claude-code` `codex` `gemini-cli` 중 하나 이상 |

## 1. `POST /uploads`

```http
POST /uploads
{"files": [{"name": "07-Process.pdf", "size": 2483021}]}
```
```json
200
{"uploads": [{"uploadId": "9f2c…", "name": "07-Process.pdf", "fileName": "07-Process.pdf",
              "url": "https://<데이터 버킷>.s3.ap-northeast-2.amazonaws.com/", "fields": {"key": "uploads/9f2c…/07-Process.pdf", "...": "..."}}],
 "expiresInSeconds": 600}
```
브라우저는 받은 `url` · `fields` 로 S3 에 직접 올린다(파일 본문은 API 를 거치지 않음). 실행 파일과 한도 초과는 400.

## 2. `POST /folders`

```http
POST /folders
{"idempotencyKey": "b1c7…", "clientId": "5e0a…",
 "survey": {"purpose": "exam_prep", "task": "시스템 프로그래밍 기말고사를 강의 PDF로 공부하고 싶어요",
            "level": "beginner", "outputFormat": "study_plan",
            "tone": {"language": "ko", "style": "friendly"},
            "constraints": "강의 범위 밖 내용은 빼 주세요", "references": [], "tools": ["claude-code", "gemini-cli"]}}
```
```json
202
{"requestId": "51a985eccddd26879b", "version": 1, "status": "PROCESSING", "retentionDays": 30,
 "idempotentReplay": false, "managementToken": "…(한 번만 표시)…",
 "managementTokenNote": "이 관리 토큰은 지금 한 번만 표시됩니다. …", "notice": "…"}
```
화면은 이후 `GET /folders/{requestId}` 로 완료를 확인한다(보통 10~15초).

## 3. `POST /folders/{requestId}/regenerate`

헤더 `Authorization: Bearer <관리 토큰>`, 본문은 `POST /folders` 와 같다(새 `idempotencyKey`). 202 로
새 `version` 을 돌려준다. 이전 버전은 그대로 남아 `?version=N` 으로 조회할 수 있다.

## 4. `GET /folders/{requestId}[?version=N]`

```json
200
{"requestId": "51a985eccddd26879b", "latestVersion": 1, "retentionDays": 30, "expiresAt": 1799150155,
 "versions": [{"version": 1, "status": "COMPLETED", "mode": "ai", "isFallback": false, "createdAt": 1796558138, "completedAt": 1796558155}],
 "version": 1, "status": "COMPLETED", "mode": "ai", "isFallback": false,
 "preview": {"summary": "…", "mission": "…", "workflow": ["…"], "files": ["AGENTS.md", "CLAUDE.md", "GEMINI.md", "GUIDE.md", "SESSION.md", "…"]}, "download": {"url": "https://…(15분 서명 링크)", "expiresInSeconds": 900},
 "zipBytes": 9364070, "modelId": "gemini-3.8-flash", "promptVersion": "p1"}
```
처리 중이면 `status: "PROCESSING"` 과 안내 문장만, 실패한 버전이면 `"FAILED"` 와 재생성 안내만 준다(링크 없음).

## 오류 코드

| HTTP | `error.code` | 언제 | 사용자에게 보이는 문장 |
|---|---|---|---|
| 400 | `invalid_survey` | 설문 · 멱등 키 · 업로드 목록 형식 오류 | 설문 입력을 확인해 주세요. (+ 항목별 사유) |
| 401 | `invalid_token` | 관리 토큰이 없거나 틀림 | 관리 토큰이 올바르지 않습니다. |
| 404 | `not_found` | 없는 요청 번호 · 버전 | 요청 기록을 찾을 수 없습니다. |
| 409 | `in_progress` | 같은 요청이 처리 중 | 같은 요청이 처리 중입니다. 잠시 후 다시 조회해 주세요. |
| 410 | `expired` | 30일 보관 기한 지남 | 보관 기한이 지나 결과를 내려받을 수 없습니다. |
| 413 | `input_too_large` | 프롬프트가 입력 한도(6,000토큰) 초과 | 입력이 모델 입력 한도를 초과했습니다. 내용을 줄여 주세요. |
| 429 | `client_daily_limit` | 브라우저 하루 10건 초과 | 이 브라우저에서 오늘 만들 수 있는 폴더 수를 모두 썼습니다. |
| 429 | `ip_daily_limit` | 인터넷 주소 하루 50건 초과 | 이 네트워크에서 오늘 만들 수 있는 폴더 수를 모두 썼습니다. |
| 429 | `daily_limit` | 사이트 전체 하루 250건 초과 | 오늘 생성 한도를 모두 사용했습니다. |
| 429 | (API Gateway) | 초당 요청 한도 초과 (제출 50 · 조회 60/초) | 화면이 잠시 뒤 자동 재시도 |
| 502 | `storage_failed` | S3 · DB 저장 실패 | 결과 저장에 실패했습니다. 다시 시도해 주세요. |
| 503 | `dependency_failed` | DynamoDB · S3 · SQS 가 응답하지 않음 | 일시적인 오류로 요청을 처리하지 못했습니다. … |

AI 실패는 HTTP 오류가 아니다. Gemini 2회 → Claude 2회까지 실패하면 `mode: "fallback"` 인 기본 폴더로
완료되고, 조회 응답의 `notice` 에 그 사실을 적는다.

## 호출 예시 (PowerShell)

```powershell
$api = "https://x2ww1krkfi.execute-api.ap-northeast-2.amazonaws.com/prod"
# 오류 요청: 틀린 토큰으로 조회 → 401
Invoke-RestMethod "$api/folders/51a985eccddd26879b" -Headers @{ Authorization = "Bearer wrong" }
```
전체 흐름 자동 점검: `python scripts/smoke_api.py <API 주소>` (정상 · 오류 22항목).

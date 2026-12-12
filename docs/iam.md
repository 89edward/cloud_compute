# IAM 권한 표 — 에이전트 폴더 메이커

`template.yaml` 기준 (2026-12-06 배포본). 함수 3개는 **실행 역할을 하나씩 따로** 가지며, 관리형 정책을
붙이지 않고 필요한 Action 과 Resource 만 직접 적었다. `*` 는 X-Ray 두 줄뿐이다(X-Ray 는 자원 단위 권한이 없음).

## 호출 주체와 실행 주체

| 구분 | 누구 | 권한 |
|---|---|---|
| API 호출 | 사이트를 쓰는 사람 (브라우저) | IAM 인증 없음. 대신 CORS 출처 검사, 초당 한도(제출 50 · 조회 60), 하루 한도, 재생성 · 조회는 관리 토큰(DB 에는 SHA-256 해시만) |
| 화면 파일 | CloudFront | 웹 버킷은 비공개. CloudFront OAC 만 읽기 (S3 직접 접근은 403) |
| 함수 실행 | Lambda 실행 역할 3개 | 아래 표 |
| 배포 | IAM 사용자 `agent-folder-deploy-hakjun` (`aws configure --profile agent-folder`) | CloudFormation · SAM 배포에 필요한 권한. **Budgets 생성은 명시적 거부** → 템플릿의 예산 알림은 끄고 배포(`MonthlyBudgetUsd=0`), 계정 주인이 콘솔에서 월 5달러 예산을 따로 만듦 |

## generate-folder (접수) — `GenerateFolderRole`

| Sid | Action | Resource | 왜 |
|---|---|---|---|
| PutInputJsonOnly | `s3:PutObject` | `데이터버킷/requests/*/input.json` | 설문 원본 저장 |
| PutReferenceUploads | `s3:PutObject` | `데이터버킷/uploads/*` | 참고 자료 업로드 주소(서명 POST)를 만들 권한 |
| GetResultZipOnly | `s3:GetObject` | `데이터버킷/requests/*/agent-folder.zip` | 같은 요청을 다시 보낸 경우 결과 링크 발급 |
| SendToBuildQueue | `sqs:SendMessage` | 제작 대기열 1개 | 제작 맡기기 |
| RequestTableAccess | `dynamodb:GetItem` `Query` `PutItem` `UpdateItem` | 요청 테이블 1개 | 요청 · 버전 · 멱등 키 · 하루 한도 기록 |
| OwnLogsOnly | `logs:CreateLogStream` `PutLogEvents` | 자기 로그 그룹 `/aws/lambda/<스택>-generate-folder` | 로그 |
| Tracing | `xray:PutTraceSegments` `PutTelemetryRecords` | `*` | 추적 |

**없는 권한:** Secrets Manager(AI 키), SQS 받기, ZIP 쓰기. AI 를 부르지 않는 함수라 키에 손댈 수 없다.

## build-folder (제작) — `BuildFolderRole`

| Sid | Action | Resource | 왜 |
|---|---|---|---|
| ReadOneSecret | `secretsmanager:GetSecretValue` | Gemini 키 비밀 1개 | 기본 AI 호출 |
| ReadFallbackSecret (조건부) | `secretsmanager:GetSecretValue` | `agent-folder/anthropic-*` 비밀 1개 | Gemini 실패 시 Claude 호출. `FallbackProvider` 를 비우면 이 줄이 없어짐 |
| ReadInputJson | `s3:GetObject` | `데이터버킷/requests/*/input.json` | 설문 읽기 |
| ReadReferenceUploads | `s3:GetObject` | `데이터버킷/uploads/*` | 참고 자료 읽고 글자 추출 |
| PutResultZip | `s3:PutObject` | `데이터버킷/requests/*` | 결과 ZIP 저장 |
| ConsumeBuildQueue | `sqs:ReceiveMessage` `DeleteMessage` `GetQueueAttributes` | 제작 대기열 1개 | 일감 꺼내기 |
| RequestTableAccess | `dynamodb:GetItem` `Query` `PutItem` `UpdateItem` | 요청 테이블 1개 | 완료 · 실패 기록 |
| OwnLogsOnly | `logs:CreateLogStream` `PutLogEvents` | 자기 로그 그룹 `/aws/lambda/<스택>-build-folder` | 로그 |
| Tracing | `xray:PutTraceSegments` `PutTelemetryRecords` | `*` | 추적 |

## get-folder (조회) — `GetFolderRole`

| Sid | Action | Resource | 왜 |
|---|---|---|---|
| ReadRequestTable | `dynamodb:GetItem` `Query` | 요청 테이블 1개 | 상태 · 버전 조회 (쓰기 없음) |
| GetResultZipOnly | `s3:GetObject` | `데이터버킷/requests/*/agent-folder.zip` | 15분 다운로드 링크 서명 |
| OwnLogsOnly | `logs:CreateLogStream` `PutLogEvents` | 자기 로그 그룹 `/aws/lambda/<스택>-get-folder` | 로그 |
| Tracing | `xray:PutTraceSegments` `PutTelemetryRecords` | `*` | 추적 |

**없는 권한:** 비밀, DB 쓰기, S3 쓰기, SQS. 조회만 한다.

## 비밀과 개인정보

- AI 키 두 개(`agent-folder/gemini`, `agent-folder/anthropic`)는 Secrets Manager 에만 있다. 코드 · 템플릿 ·
  저장소 · 로그에는 비밀의 **이름**만 있다. 키는 `aws secretsmanager create-secret` 로 직접 넣었다.
- 관리 토큰은 처음 한 번만 화면에 보이고, DB 에는 SHA-256 해시만 저장한다.
- 하루 한도에 쓰는 브라우저 번호와 인터넷 주소는 HMAC-SHA256 으로 바꾼 값(앞 32자)만, 하루 단위 TTL 로 저장한다.
- 로그에는 설문 원문 · 파일 이름 · 토큰 · 다운로드 링크를 남기지 않는다(`obs.py` 허용 필드 목록).
- S3 · DynamoDB 는 30일 뒤 자동 삭제(수명 주기 · TTL).
- 대화 내용과 사용자 파일은 사용자 PC 의 브릿지와 브라우저 사이에서만 오가고 AWS 에 올라오지 않는다.

권한 범위는 `tests/test_template.py` 가 자동으로 검사한다(조회 함수에 비밀 권한이 없는지 등).

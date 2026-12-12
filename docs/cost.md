# 비용 추정과 실측 — 에이전트 폴더 메이커

예산은 수행계획서 기준 **월 7달러**다. 아래는 가정에 따른 월 예상 비용이고, 마지막 표는 Cost Explorer 실측을
적는 칸이다. 단가는 2026년 12월 서울 리전 기준으로 각 서비스 요금 페이지에서 다시 확인한다.

## 측정한 사용량 (실제 배포 로그, 2026-12-06)

| 항목 | 값 | 출처 |
|---|---|---|
| Gemini 3.8 Flash 1회 | 입력 2,118토큰 · 출력 463토큰 · 10.1초 | CloudWatch `model_call_ok` |
| Claude Haiku 5.5 1회 (넘기기 때만) | 입력 4,278토큰 · 출력 1,305토큰 · 11.6초 | CloudWatch `model_call_ok` |
| build-folder 실행 1회 | 약 17초 × 1.5GB 메모리 | `version_completed` `durationMs` 16,719 |
| 결과 ZIP 1개 | 약 9MB (참고 자료 10개 포함 시) | `zipBytes` 9,364,070 |
| 생성 1건당 AI 호출 | 정상 1회, 최대 Gemini 2회 + Claude 2회 | 코드 (`ai.py`) |
| 조회 1건당 AI 호출 | 0회 | 스모크 시험 로그 집계 |

## 월 예상 비용 (가정: 한 달 폴더 생성 500건 + 부하 · 품질 시험)

| 항목 | 계산 | 월 예상 |
|---|---|---|
| Gemini 호출 | 500건 × (입력 2,118 + 출력 463토큰) × [Gemini 단가] | 약 1~2달러 (목표: 1건당 0.002달러 이하) |
| Claude 호출 | Gemini 가 실패한 건만. 평소 0건 | 0달러 (시험 3건은 몇십 원) |
| Lambda | 500 × 17초 × 1.5GB = 약 12,750 GB-초 (+ 접수 · 조회는 1초 미만) | 프리 티어(월 40만 GB-초 · 100만 건) 안 |
| API Gateway (HTTP API) | 생성 · 조회 · 업로드 합쳐 수천 건 | 0.01달러 미만 |
| SQS · DynamoDB(온디맨드) | 요청 수천 건, 저장 수 MB | 0.1달러 미만 |
| S3 | ZIP 9MB × 500 = 약 4.5GB, 30일 뒤 자동 삭제 | 약 0.1~0.2달러 |
| CloudFront | 화면 파일 몇 MB × 방문 수 | 프리 티어 안 |
| CloudWatch | 로그 30일 보관, 경보 5개 | 약 0.5달러 이하 |
| Secrets Manager | 비밀 2개 × 0.40달러 | 0.80달러 (고정) |
| **합계** | | **약 2.5~4달러 (예산 7달러 이내)** |

## 비용을 누르는 장치

| 장치 | 막는 것 | 설정 |
|---|---|---|
| 사이트 전체 하루 250건 | AI 비용의 하루 상한 | `DailyGenerationLimit` |
| 브라우저 하루 10건 · 주소 하루 50건 | 한 사람이 하루 몫을 다 쓰는 것 | `ClientDailyLimit` · `IpDailyLimit` |
| 입력 6,000 · 출력 2,000토큰 상한 | 한 건의 비용 폭주 | `MAX_INPUT_TOKENS` · `MAX_OUTPUT_TOKENS` |
| 조회는 AI 를 부르지 않음, 같은 제출은 저장된 결과 반환 | 중복 호출 | 멱등 키 |
| Claude 는 Gemini 가 끝내 실패할 때만 | 두 번째 AI 비용 | `FallbackProvider` |
| 30일 수명 주기 · TTL, 로그 30일 | 저장 비용 누적 | `RetentionDays` · `LogRetentionDays` |
| 하루 한도 80% 경보 등 CloudWatch 경보 5개 → 메일 | 몰림 · 소진을 미리 알림 | `AlarmEmail` |
| 월 예산 알림 5달러 (실제 85% · 100%, 예상 100% → 메일) | 계정 비용 초과 | 템플릿의 `MonthlyBudgetUsd` 는 배포 계정 권한이 막혀 0 으로 끄고, 계정 주인이 콘솔에 만든 예산 `My Monthly Cost Budget` 을 씀 |
| 발표 후 스택 · 비밀 전체 삭제 | 남은 자원 비용 | README "자원 정리" |

## 실측 (Cost Explorer)

| 기간 | AWS | Gemini | Claude | 합계 | 확인한 날 |
|---|---|---|---|---|---|
| 2026-12 (1~12일) | 0.229달러 (월말 예상 0.877달러) | [$__] | [$__] | [$__] | 2026-12-12 |

AWS 는 콘솔 Billing → Cost Explorer(서비스별 보기), Gemini 는 Google AI Studio 사용량, Claude 는
Claude Console 사용량 화면에서 확인한다.

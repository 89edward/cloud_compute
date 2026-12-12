# 운영 증거 (실제 배포 서비스, 2026-12-06)

| 파일 | 보여 주는 것 |
|---|---|
| `01_정상요청_AI생성.png` | 정상 요청: 설문 제출 → "AI 생성" 결과, 요청 번호 · 버전 · 15분 다운로드 |
| `02_AI실패_기본폴더.png` | 오류 처리: AI 가 끝내 실패하면 기본 폴더(fallback)로 완료하고 안내 |
| `03_자동넘기기_CloudWatch로그.png` | CloudWatch: Gemini 2회 실패(`forced model error`) → `model_failover` → Claude Haiku 5.5 `model_call_ok` → `mode: ai` |
| `04_자동넘기기_AI생성화면.png` | 같은 요청이 사이트에서 "AI 생성"으로 끝난 화면 |
| `../최종_시스템_구성도.png` | 최종 구성도 |

다른 증거 문서: 부하 시험 `../../scripts/load_compare.md` · 품질 평가 `../quality_eval.md` ·
권한 `../iam.md` · 비용 `../cost.md` · API `../api.md`.

## 더 넣을 캡처 (발표 전)

- [ ] 오류 요청: 틀린 관리 토큰 → "관리 토큰이 올바르지 않습니다." (401)
- [ ] 저장 · 조회: DynamoDB 콘솔의 요청 항목 (status · mode · modelId · promptVersion)
- [ ] CloudWatch 경보 5개 목록
- [ ] 동시 100건 부하 시험 결과 화면
- [ ] Budgets 화면 (월 5달러 예산, 알림 3종)
- [ ] Cost Explorer 서비스별 비용

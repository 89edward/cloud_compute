// src/layers/common/python/agentfolder/presets.py 와 같은 값이어야 합니다.
// tests/test_validation.py 의 test_web_options_match_presets 가 두 파일을 비교합니다.
window.APP_OPTIONS = {
  purposes: {
    exam_prep: "시험 준비",
    research: "자료 조사",
    writing: "문서 작성",
    coding: "개발 작업",
    data: "데이터 분석",
    planning: "기획 · 일정 관리",
    other: "기타",
  },
  levels: {
    beginner: "입문 - 용어 설명과 단계별 안내가 필요하다",
    intermediate: "중급 - 핵심만 간결하게, 근거는 요청 시 제시한다",
    advanced: "숙련 - 결론과 트레이드오프 중심으로 답한다",
  },
  outputFormats: {
    study_plan: "일정표 형태의 학습 계획",
    summary: "요약 문서",
    checklist: "체크리스트",
    qa_set: "예상 문제와 해설",
    draft: "초안 문서",
    report: "보고서",
    code: "코드와 설명",
  },
  languages: {
    ko: "한국어",
    en: "English",
  },
  styles: {
    formal: "격식 있는 문어체",
    friendly: "친근한 구어체",
    concise: "군더더기 없는 단문",
  },
  // 평소 쓰는 구독 서비스 이름을 앞에 둡니다. "Claude Code" 만 보면 일반 구독자가
  // 자기와 무관한 개발자 도구로 오해합니다.
  tools: {
    "claude-code": "Claude (Claude Code로 연결)",
    codex: "ChatGPT (Codex로 연결)",
    "gemini-cli": "Gemini (Antigravity CLI로 연결)",
  },
};

window.APP_LIMITS = {
  taskMin: 20,
  taskMax: 500,
  constraintsMax: 500,
  // X-5: 어떤 형식이든 받는다. 한도는 template.yaml 파라미터와 같은 값으로 둔다.
  // 화면 검사는 친절함일 뿐이고, 실제로 막는 쪽은 서버와 S3 서명 조건이다.
  referenceMaxCount: 10,
  referenceMaxBytes: 30 * 1024 * 1024,
  referenceTotalBytes: 100 * 1024 * 1024,
  // 실행 파일은 올릴 수 없다. 서버도 같은 목록으로 막는다 (extract.py).
  referenceBlockedSuffixes: [
    ".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".ps1",
    ".vbs", ".wsf", ".lnk", ".dll", ".jar", ".reg",
  ],
};

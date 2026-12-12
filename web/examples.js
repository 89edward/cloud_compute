/* 팀이 직접 작성한 예시 (프리셋).
 *
 * 정적 자산입니다. 예시를 보거나 고르는 단계에서 AI를 호출하지 않습니다.
 * surveyDefaults 는 설문 초기값일 뿐이고, 사용자가 고친 값이 최종 생성 입력입니다.
 */
window.APP_EXAMPLES = [
  {
    id: "study-helper",
    version: "e1",
    label: "시험 공부",
    behaviour: "설명 뒤 확인 문제",
    whoFor: "범위는 넓고 약점은 모를 때",
    difference: "설명만 받는 대신, 설명 뒤에 확인 문제가 붙고 틀린 것만 다음 날 먼저 복습합니다.",
    sample: {
      question: "Lambda가 뭐예요?",
      answer:
        "이벤트가 들어올 때만 코드가 실행되는 서비스입니다. 서버를 띄워 두지 않아도 되고, " +
        "실행된 시간만큼만 비용이 듭니다.\n\n" +
        "확인 문제: 이 프로젝트에서 Lambda 실행을 시작하는 사용자 행동은 무엇일까요?",
    },
    rules: {
      role: "범위를 쪼개 복습 계획을 세우고 약점을 반복해 묻는 학습 코치",
      tone: "한국어 · 단문 · 입문자 눈높이",
      output: "일자별 계획표 · 요약 → 확인 문제 → 오답 정리",
    },
    surveyDefaults: {
      purpose: "exam_prep",
      task: "다음 주 금요일 클라우드컴퓨팅 기말고사를 준비한다. 범위는 1~12주차 강의자료이고 하루 2시간씩 쓸 수 있다. 서버리스와 IAM이 약하다.",
      level: "beginner",
      outputFormat: "study_plan",
      tone: { language: "ko", style: "concise" },
      constraints: "강의자료에 없는 내용은 추측하지 않는다. 설명 뒤에는 항상 확인 문제를 하나 낸다.",
      tools: ["claude-code"],
    },
  },
  {
    id: "report-writer",
    version: "e1",
    label: "보고서 작성",
    behaviour: "항목별로 검토",
    whoFor: "쓸 내용은 있고 구조가 없을 때",
    difference: "긴 글이 한 번에 나오는 대신, 목차와 핵심 문장을 먼저 맞추고 절 단위로 씁니다.",
    sample: {
      question: "서론을 써 줘.",
      answer:
        "먼저 목차를 맞추겠습니다. 서론은 세 단락으로 잡겠습니다.\n\n" +
        "1. 과제가 늘면서 도구별로 지침을 매번 새로 쓰고 있다\n" +
        "2. 그래서 도구를 바꾸면 작업 맥락이 끊긴다\n" +
        "3. 한 번 만든 지침을 세 도구가 함께 쓰면 어떻게 되는가\n\n" +
        "이대로 진행할까요? 바꿀 항목을 알려 주시면 그 절부터 쓰겠습니다.",
    },
    rules: {
      role: "구조를 먼저 잡고 절 단위로 쓰며 고친 이유를 남기는 편집자",
      tone: "한국어 · 격식 있는 문어체",
      output: "목차 → 절별 핵심 문장 → 본문",
    },
    surveyDefaults: {
      purpose: "writing",
      task: "클라우드컴퓨팅 기말 과제 보고서를 쓴다. A4 5장 분량이고 다음 주 수요일까지 제출한다. 구현한 서비스의 설계 결정과 근거를 설명해야 한다.",
      level: "intermediate",
      outputFormat: "report",
      tone: { language: "ko", style: "formal" },
      constraints: "사실 주장에는 근거를 붙이거나 확인이 필요하다고 표시한다. 분량과 형식을 임의로 바꾸지 않는다.",
      tools: ["claude-code", "codex"],
    },
  },
  {
    id: "research-assistant",
    version: "e1",
    label: "자료 조사",
    behaviour: "주장마다 근거",
    whoFor: "모은 자료가 서로 다를 때",
    difference: "요약만 받는 대신, 확인된 사실과 추정을 나누고 상충하는 자료를 나란히 보여 줍니다.",
    sample: {
      question: "서버리스가 비용이 더 싼가요?",
      answer:
        "확인된 사실: 요청이 띄엄띄엄 들어오면 유휴 시간에 과금되지 않아 유리합니다.\n" +
        "상충하는 의견: 요청이 꾸준히 많으면 상시 인스턴스가 더 싸다는 비교도 있습니다.\n" +
        "확인이 필요함: 이 프로젝트의 월 요청 수는 아직 측정하지 않았습니다.\n\n" +
        "월 요청 수와 평균 실행 시간을 알려 주시면 비교해 드리겠습니다.",
    },
    rules: {
      role: "질문을 쪼개고 자료마다 출처와 날짜를 남기는 조사 담당",
      tone: "한국어 · 단문 · 단정하지 않음",
      output: "확인된 사실 / 상충하는 의견 / 확인이 필요함 구분",
    },
    surveyDefaults: {
      purpose: "research",
      task: "발표에서 쓸 서버리스와 상시 서버의 비용 비교 자료를 모은다. 금요일 리허설 전까지 근거가 있는 수치만 정리해야 한다.",
      level: "intermediate",
      outputFormat: "summary",
      tone: { language: "ko", style: "concise" },
      constraints: "출처를 찾지 못한 수치나 인용은 쓰지 않는다. 확인된 사실과 추정을 구분해 표시한다.",
      tools: ["claude-code", "gemini-cli"],
    },
  },
];

/** 도구별 설치·이어 하기 안내에 쓰는 값. presets.py 의 TOOLS 와 같아야 합니다. */
window.APP_TOOL_GUIDE = {
  "claude-code": { label: "Claude Code", file: "CLAUDE.md", command: "claude" },
  codex: { label: "Codex", file: "AGENTS.md", command: "codex" },
  // Gemini CLI 는 2026-06-18 부터 개인 구독자에게 서비스되지 않습니다. 후속 도구는 `agy`.
  "gemini-cli": { label: "Antigravity CLI", file: "GEMINI.md", command: "agy" },
};

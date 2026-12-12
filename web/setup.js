/* "AI 준비하기" 화면 - 설치 · 로그인 · 요구 사양
 *
 * 정적 화면입니다. 서버를 호출하지 않습니다.
 * 생성된 폴더 안 README.md 의 "로그인" 절(templates.py 의 LOGIN_SECTION)과 같은 문구여야
 * 합니다. tests/test_template.py 가 둘을 비교합니다.
 *
 * 2026-11 공식 문서 확인. 발표 전에 다시 확인하세요.
 *   Claude Code  code.claude.com/docs/en/setup
 *   Codex        github.com/openai/codex
 *   Antigravity  antigravity.google/docs (설치 명령은 Quickstart 의 CLI 탭)
 */
window.APP_SETUP = {
  /* 한 줄로 OS · 메모리 · 남은 공간 · Node 버전을 찍습니다. winver 는 창을 띄우므로 쓰지 않습니다. */
  checkCommand:
    '(Get-CimInstance Win32_OperatingSystem).Caption; ' +
    '"RAM {0} GB" -f [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1); ' +
    '"C: free {0} GB" -f [math]::Round((Get-PSDrive C).Free/1GB,1); node -v',

  requirements: [
    { item: "운영체제", need: "Windows 10 1809 이상", how: "위 명령의 첫 줄" },
    { item: "메모리", need: "4GB 이상 (Claude Code 공식 기준)", how: "위 명령의 RAM" },
    { item: "남은 공간", need: "C 드라이브 1~2GB 이상 권장", how: "위 명령의 C: free" },
    {
      item: "Node.js",
      need: "npm으로 설치할 때만. Claude Code는 22 이상, 웹 터미널은 18 이상",
      how: "위 명령의 마지막 줄",
    },
    { item: "인터넷", need: "설치 · 로그인 · 대화 모두 필요", how: "-" },
  ],

  /* 설치 용량은 세 공식 문서 모두 밝히지 않습니다. 추측값을 쓰지 않고 팀이 재서 채웁니다. */
  diskNote: "설치 용량은 공식 문서에 없습니다. 팀이 측정해 채웁니다 (측정 예정).",

  cards: [
    {
      tool: "claude-code",
      service: "Claude",
      program: "Claude Code",
      plans: "Pro · Max · Team · Enterprise",
      planNote: "무료 플랜은 Claude Code를 쓸 수 없습니다.",
      install: "irm https://claude.ai/install.ps1 | iex",
      installNpm: "npm install -g @anthropic-ai/claude-code",
      installNpmNote: "Node 22 이상",
      installMac: "공식 문서의 macOS 명령을 쓰세요.",
      verify: "claude --version",
      verifyNote: "문제가 있으면 claude doctor",
      login: "claude",
      loginSteps: [
        "이 폴더에서 claude 를 실행하면 브라우저가 열립니다.",
        "브라우저에서 로그인하고 승인합니다.",
        "브라우저가 안 열리면 c 를 눌러 주소를 복사해 브라우저에 붙여 넣고, 나온 코드를 터미널에 붙여 넣습니다.",
      ],
      after: "폴더를 신뢰할지 물으면 이 작업 폴더에서만 Yes 를 고릅니다. /exit 로 나옵니다.",
      /* 처음 실행할 때 차례로 나오는 질문과 고를 답 (2026-12-06, 공식 문서 · 실제 화면 확인) */
      firstRun: [
        { screen: "Choose the text style … (글자 색 고르기)", answer: "아무거나 괜찮습니다. 그대로 Enter", why: "나중에 /theme 로 바꿀 수 있습니다." },
        {
          screen: "Select login method: 1. Claude account with subscription  2. Anthropic Console account  3. 3rd-party platform",
          answer: "1. Claude account with subscription",
          why: "평소 쓰는 Claude 구독(Pro · Max)으로 씁니다. 2번은 사용한 만큼 따로 돈이 나가는 개발자용입니다.",
        },
        {
          screen: "브라우저가 열리고 Claude 로그인 · Authorize 화면",
          answer: "평소 쓰는 Claude 계정으로 로그인 → Authorize(승인)",
          why: "브라우저가 안 열리면 터미널의 주소를 복사해 붙여 넣고, 브라우저에 나온 코드를 터미널의 Paste code here 에 붙여 넣습니다.",
        },
        { screen: "Login successful. Press Enter to continue", answer: "Enter", why: "" },
        { screen: "Security notes (주의 사항 안내)", answer: "읽고 Enter", why: "" },
        {
          screen: "Use Claude Code's terminal setup? (터미널 설정)",
          answer: "Yes, use recommended settings",
          why: "여러 줄 입력이 편해집니다. 이 사이트 채팅에는 영향이 없습니다.",
        },
        {
          screen: "Do you trust the files in this folder?",
          answer: "경로가 내 작업 폴더면 Yes, proceed",
          why: "경로가 C:\\WINDOWS\\system32 면 No 를 고르고, 일반 PowerShell 에서 작업 폴더로 cd 한 뒤 다시 실행합니다.",
        },
        { screen: "> 입력창이 나옴", answer: "/exit 로 나옵니다", why: "로그인 끝. 이제 사이트 작업 화면에서 Claude 를 고르면 됩니다." },
      ],
      docs: "code.claude.com/docs/en/setup",
      size: "측정 예정",
    },
    {
      tool: "codex",
      service: "ChatGPT",
      program: "Codex",
      plans: "Plus · Pro · Business · Edu · Enterprise",
      planNote: "",
      install:
        'powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 | iex"',
      installNpm: "npm install -g @openai/codex",
      installNpmNote: "",
      installMac: "curl -fsSL https://chatgpt.com/codex/install.sh | sh",
      verify: "codex --version",
      verifyNote: "",
      login: "codex",
      loginSteps: [
        "이 폴더에서 codex 를 실행합니다.",
        "Sign in with ChatGPT 를 고릅니다.",
        "브라우저에서 평소 쓰는 ChatGPT 계정으로 로그인합니다.",
      ],
      after: "로그인이 끝나면 종료합니다.",
      firstRun: [
        {
          screen: "Sign in with ChatGPT / Sign in with Device Code / Provide your own API key",
          answer: "Sign in with ChatGPT",
          why: "ChatGPT 구독에 포함된 사용량으로 씁니다. API key 는 사용한 만큼 따로 돈이 나갑니다.",
        },
        {
          screen: "브라우저가 열리고 ChatGPT 로그인 화면",
          answer: "평소 쓰는 ChatGPT 계정으로 로그인 → 계속(Continue)",
          why: "로그인 완료 화면이 나오면 브라우저 탭은 닫아도 됩니다. 브라우저가 안 열리면 터미널의 주소를 복사해 붙여 넣습니다.",
        },
        { screen: "터미널에 로그인 완료 · 안내 문구", answer: "Enter", why: "" },
        {
          screen: "Trust this folder? (이 폴더를 믿을지)",
          answer: "경로가 내 작업 폴더면 Yes",
          why: "믿지 않으면 읽기만 하는 모드로 시작해 파일을 만들지 못합니다. system32 가 보이면 No.",
        },
        {
          screen: "권한(승인 방식) 안내",
          answer: "기본값 그대로 Enter",
          why: "사이트 채팅에서는 작업 폴더 안 파일 읽기 · 쓰기를 자동으로 허용하고, 명령 실행 같은 것만 묻습니다.",
        },
        { screen: "› 입력창이 나옴", answer: "Ctrl+C 를 두 번 눌러 나옵니다", why: "로그인 끝. 이제 사이트 작업 화면에서 Codex 를 고르면 됩니다." },
      ],
      docs: "github.com/openai/codex",
      size: "측정 예정",
    },
    {
      tool: "gemini-cli",
      service: "Gemini",
      program: "Antigravity CLI",
      plans: "개인 Google 계정 Free · Pro · Ultra",
      planNote:
        "Google Workspace 계정은 Antigravity 플랜에 포함되지 않습니다. " +
        "Gemini CLI(gemini)는 2026-06-18 부터 개인 구독자에게 서비스되지 않습니다.",
      install: "irm https://antigravity.google/cli/install.ps1 | iex",
      installNpm: "",
      installNpmNote: "npm 설치 방법은 공식 문서에 없습니다.",
      installMac: "curl -fsSL https://antigravity.google/cli/install.sh | bash",
      verify: "agy --version",
      verifyNote: "",
      login: "agy",
      loginSteps: [
        "이 폴더에서 agy 를 실행합니다.",
        "브라우저에서 개인 Google 계정으로 로그인합니다.",
        "작업 폴더를 신뢰할지 물으면 신뢰를 고릅니다. 신뢰하지 않으면 지침 파일을 읽지 않습니다.",
      ],
      after: "로그인이 끝나면 종료합니다.",
      firstRun: [
        {
          screen: "설치 끝에 PATH 경고 (agy 가 PATH 에 없다는 노란 글)",
          answer: "아래 [PATH 등록] 명령을 붙여 넣고 PowerShell 을 새로 엽니다",
          why: "안 하면 'agy' 용어가 인식되지 않는다는 오류가 납니다.",
        },
        {
          screen: "PowerShell 제목에 '관리자' 가 있거나 경로가 C:\\WINDOWS\\system32",
          answer: "창을 닫고 일반 PowerShell 을 연 뒤 cd 로 작업 폴더에 가서 agy",
          why: "system32 에서 실행하면 그 폴더를 작업 폴더로 잡습니다.",
        },
        {
          screen: "Select login method: 1. Google OAuth  2. Use a Google Cloud project",
          answer: "1. Google OAuth",
          why: "2번은 회사 · 개발자용 Google Cloud 프로젝트가 있어야 합니다.",
        },
        {
          screen: "브라우저가 열리고 Google 계정 고르기 · 허용 화면",
          answer: "개인 Google 계정(@gmail.com) → 허용 → 나온 코드 복사",
          why: "학교 · 회사(Workspace) 계정은 안 됩니다. 복사한 코드를 터미널에 붙여 넣고 Enter.",
        },
        { screen: "색 테마 고르기", answer: "아무거나 괜찮습니다. 그대로 Enter", why: "" },
        {
          screen: "Eligibility check failed … Verify your account to continue",
          answer: "화면의 확인(Verify) 주소를 열어 만 18세 이상 인증 → agy 다시 실행",
          why: "그래도 안 되면 다른 개인 Google 계정으로 로그인합니다. 유료 구독이 꼭 필요한 것은 아닙니다.",
        },
        {
          screen: "작업 폴더를 신뢰할지(Trust)",
          answer: "경로가 내 작업 폴더면 신뢰(Trust)",
          why: "신뢰하지 않으면 지침 파일을 읽지 않습니다.",
        },
        { screen: "입력창과 남은 사용량(quota)이 보임", answer: "Ctrl+C 를 두 번 누르거나 창을 닫습니다", why: "로그인 끝. 이제 사이트 작업 화면에서 Gemini 를 고르면 됩니다." },
      ],
      pathFix:
        '[Environment]::SetEnvironmentVariable("Path", [Environment]::GetEnvironmentVariable("Path","User") + ";$env:LOCALAPPDATA\\agy\\bin", "User")',
      docs: "antigravity.google/docs",
      size: "측정 예정",
    },
  ],

  troubles: [
    {
      symptom: "'claude' 용어가 ... 인식되지 않습니다",
      cause: "설치가 안 됐거나, 설치 후 창을 다시 열지 않음",
      fix: "설치한 뒤 창을 모두 닫고 새 PowerShell 을 엽니다",
    },
    {
      symptom: "ENOSPC: no space left on device",
      cause: "C 드라이브 공간 부족",
      fix: "npm cache clean --force, %TEMP% 비우기, cleanmgr 로 정리한 뒤 다시 시도합니다",
    },
    {
      symptom: "이 시스템에서 스크립트를 실행할 수 없으므로",
      cause: "PowerShell 실행 정책",
      fix: "claude.cmd 처럼 .cmd 를 붙여 실행하거나 위 설치 명령을 그대로 씁니다",
    },
    {
      symptom: "신뢰 질문에 C:\\WINDOWS\\system32 가 나옴",
      cause: "관리자 PowerShell 에서 실행",
      fix: "거절하고 일반 권한 PowerShell 로 다시 엽니다",
    },
    {
      symptom: "로그인 브라우저가 안 열림",
      cause: "기본 브라우저 설정",
      fix: "화면에 찍힌 주소를 복사해 브라우저에 붙여 넣습니다",
    },
    {
      symptom: "구독에 포함되지 않음 류 오류",
      cause: "무료 플랜(Claude) 또는 Workspace 계정(Antigravity)",
      fix: "카드의 필요한 구독을 확인합니다",
    },
    {
      symptom: "'agy' 용어가 ... 인식되지 않습니다 (설치 때 PATH 경고)",
      cause: "agy 설치 폴더가 PATH 에 등록되지 않음",
      fix: "Gemini 카드의 [PATH 등록] 명령을 붙여 넣고 PowerShell 을 새로 엽니다",
    },
    {
      symptom: "Eligibility check failed",
      cause: "Google 계정 연령 확인이 안 됐거나 Workspace 계정",
      fix: "화면의 Verify 주소에서 만 18세 이상 확인 후 agy 다시 실행. 안 되면 다른 개인 Google 계정",
    },
    {
      symptom: "Gemini CLI 에서 응답이 없음",
      cause: "2026-06-18 이후 개인 구독자 서비스 중단",
      fix: "Antigravity CLI(agy) 를 설치합니다",
    },
  ],
};

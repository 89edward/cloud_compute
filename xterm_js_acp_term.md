# 웹 내장 터미널(`xterm.js`) 기반 로컬 `acp-term` 연동 가이드

본 문서는 웹사이트 내부에 어사이드(Aside) 형태의 터미널 창을 내장하고, 사용자 PC에서 실행 중인 `acp-term`과 직접 통신하여 멀티 AI(Claude, Gemini, Codex 등)를 제어하는 아키텍처 및 구현 방법을 정리한 가이드입니다.

---

## 1. 핵심 방향성 및 전체 구조

채팅 UI(말풍선, 스트리밍, 권한 승인 모달 등)를 웹에서 처음부터 구현하는 대신, **웹페이지 안에 실제 터미널 화면(`xterm.js`)을 내장하고 로컬 `acp-term`과 WebSocket으로 직결**합니다. 이를 통해 기존 AI CLI 도구들의 색상 출력, 스트리밍, 파일 수정 승인(Y/N) 프롬프트를 별도 UI 개발 없이 웹에서 그대로 활용할 수 있습니다.

```text
[우리 웹사이트 (AWS)]
  └─ 우측/하단 패널: xterm.js (웹 CMD 창) + 상단 AI 전환 버튼
         │
         │  ws://127.0.0.1:포트?token=일회용코드 (브라우저 ↔ 내 PC 직접 통신)
         ▼
[내 PC: acp-term (로컬 브릿지)]
  └─ WebSocket 서버 + 가상 터미널(PTY)
         │
         ▼
[로컬 공용 폴더 (.md 지침 파일들) + Claude / Gemini / Codex CLI]
```

* **AWS 서버:** 정적 웹페이지(HTML/JS) 제공 및 초기 설문·프로젝트 폴더(`.zip`) 생성만 담당합니다.
* **로컬 `acp-term`:** 사용자 PC에서 가상 터미널(PTY)을 실행하고, 브라우저의 `xterm.js`와 입출력을 실시간으로 중계합니다.
* **데이터 보안 및 약관 준수:** 대화 내용은 브라우저와 로컬 PC 사이에서만 오가며 AWS 서버를 거치지 않습니다. 각 AI 로그인 역시 공식 CLI 프로그램을 유지하므로 약관 문제가 발생하지 않습니다.

---

## 2. 단계별 구현 방법

### Step 1. 로컬 `acp-term`에 WebSocket + PTY 서버 추가
로컬 프로그램(`acp-term`)이 일반 콘솔 창을 띄우는 대신, 백그라운드에서 **가상 터미널(PTY)**을 열고 이를 **WebSocket**으로 노출합니다.
* **Node.js 기준:** `ws` + `node-pty`
* **Python 기준:** `websockets` + `pywinpty`

```javascript
// acp-term (Node.js 핵심 로직 예시)
const { WebSocketServer } = require('ws');
const pty = require('node-pty');
const crypto = require('crypto');

const PORT = 18888;
const TOKEN = crypto.randomBytes(3).toString('hex'); // 실행할 때마다 바뀌는 6자리 일회용 코드
const ALLOWED_ORIGIN = 'https://your-aws-site.com';  // 우리 사이트 주소만 허용

console.log(`연결 코드: ${TOKEN}`);

// 127.0.0.1(내 PC 내부)에서만 접속 허용
const wss = new WebSocketServer({ host: '127.0.0.1', port: PORT });

wss.on('connection', (ws, req) => {
  // 1. 보안 검사: Origin 및 일회용 토큰 확인
  const url = new URL(req.url, `http://127.0.0.1:${PORT}`);
  if (req.headers.origin !== ALLOWED_ORIGIN || url.searchParams.get('token') !== TOKEN) {
    ws.close(1008, 'Unauthorized');
    return;
  }

  // 2. 로컬 공용 폴더(.md 파일 위치)를 작업 디렉토리로 하여 셸 실행
  const shell = process.platform === 'win32' ? 'powershell.exe' : 'bash';
  const ptyProcess = pty.spawn(shell, [], {
    name: 'xterm-color',
    cols: 80,
    rows: 24,
    cwd: process.cwd(), // 사용자가 압축을 푼 공용 폴더 경로
    env: process.env,
  });

  // 3. 터미널 출력 → 웹 브라우저로 전송
  ptyProcess.onData((data) => ws.send(data));

  // 4. 웹 브라우저 키보드 입력 → 터미널로 전송
  ws.on('message', (msg) => ptyProcess.write(msg.toString()));

  ws.on('close', () => ptyProcess.kill());
});
```

---

### Step 2. 웹사이트에 `xterm.js`로 어사이드(사이드바) CMD 창 내장
VS Code의 내장 터미널과 동일한 라이브러리인 `xterm.js`를 사용하여 웹사이트 우측 패널에 터미널을 배치합니다.

```bash
npm install @xterm/xterm @xterm/addon-fit
```

```javascript
// 프론트엔드 (React/JS 핵심 로직 예시)
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';

function connectTerminal(containerElement, token) {
  const term = new Terminal({ cursorBlink: true, fontSize: 13 });
  const fitAddon = new FitAddon();
  term.loadAddon(fitAddon);
  term.open(containerElement);
  fitAddon.fit();

  // 내 PC의 acp-term에 직접 연결
  const ws = new WebSocket(`ws://127.0.0.1:18888?token=${token}`);

  ws.onopen = () => term.writeln('\x1b[32m[연결됨] 로컬 acp-term과 연결되었습니다.\x1b[0m\r\n');
  ws.onmessage = (event) => term.write(event.data);
  term.onData((data) => ws.send(data));

  return { term, ws };
}
```

---

### Step 3. "어사이드 AI" UX를 위한 제어 버튼 연동
순수 CMD 창 상단에 제어 버튼을 배치하여, 버튼 클릭 시 WebSocket으로 명령어 문자열을 자동 전송하도록 구성합니다.

* **`[Claude로 전환]` 버튼:** `ws.send('claude\r')` 전송 (또는 기존 세션 종료 후 인수인계 `.md`를 읽어 실행하는 `acp-term` 내부 커맨드 실행)
* **`[Gemini로 전환]` 버튼:** `ws.send('gemini\r')` 전송
* **`[지침(.md) 갱신]` 버튼:** 현재 작업 내용을 `SESSION.md`에 요약·저장하는 프롬프트 또는 명령어 자동 입력

이를 통해 **좌측에는 프로젝트 지침(`.md`) 및 진행 상황 뷰어**, **우측 어사이드 패널에는 실시간 AI 터미널**이 공존하는 워크스페이스를 완성할 수 있습니다.

---

## 3. 구현 시 필수 체크리스트

1. **HTTPS ↔ `ws://127.0.0.1` 연결 및 브라우저 권한**
   * AWS 사이트가 `https://`로 배포되어도 최신 Chrome·Edge·Firefox는 보안 예외로 `ws://127.0.0.1` 접속을 허용합니다.
   * 단, 최신 브라우저에서는 최초 1회 **"로컬 네트워크 기기 찾기/접근 허용"** 팝업이 뜰 수 있으므로 사이트 화면에 허용 안내 문구를 제공하는 것이 좋습니다.
2. **보안 설정 (Origin + 일회용 토큰) 필수 적용**
   * 로컬 WebSocket 서버는 PC의 셸 권한을 가지므로, `ALLOWED_ORIGIN` 검증과 실행마다 갱신되는 `TOKEN` 검증을 반드시 포함해야 합니다.
   * **UX 개선 팁:** 사용자가 `acp-term`을 더블클릭할 때 자동으로 `https://your-aws-site.com/workspace?token={TOKEN}` URL이 브라우저에서 열리게 만들면 토큰을 직접 입력할 필요가 없어집니다.
3. **Windows 환경에서 `node-pty` 빌드 주의**
   * `node-pty`는 C++ 네이티브 모듈을 포함하므로 Windows 환경에서 빌드 도구가 없으면 설치 오류가 발생할 수 있습니다. 팀원 간 Node.js 버전을 통일하고 시연용 PC에 미리 환경을 세팅해 두어야 합니다.

---

## 4. 개발 로드맵 및 발표 전략 (2주 반 일정 기준)

채팅 UI를 새로 구현하는 것보다 `xterm.js` + `node-pty` 조합은 핵심 코드가 약 100줄 내외로 구현 속도가 매우 빠릅니다.

| 단계 | 목표 | 세부 내용 |
| :--- | :--- | :--- |
| **1단계 (필수)** | 로컬 인수인계 완성 | 로컬 `acp-term`의 AI 간 `.md` 지침 자동 생성 및 인수인계 로직 완성 |
| **2단계 (핵심)** | 웹 터미널 내장 | `acp-term`에 WebSocket + PTY 모드 추가 및 웹사이트 우측에 `xterm.js` 연결 |
| **3단계 (시연)** | UX 및 시각화 강화 | 터미널 상단 `[AI 전환]` 버튼 추가 및 좌측 `SESSION.md` 실시간 읽기 전용 뷰어 배치 |

### 발표 어필 포인트
> "사용자 대화와 로컬 파일 작업이 AWS 서버를 일절 거치지 않는 **로컬 퍼스트(Local-First) 보안 아키텍처**로 설계했으며, 웹 브라우저 안에 터미널을 내장하여 사용자가 사이트 안에서 끊김 없이 여러 AI를 전환하며 협업할 수 있도록 구현했습니다."
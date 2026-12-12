#!/usr/bin/env node
/*
 * acp-term - 로컬 브릿지
 *
 * 웹사이트의 터미널 창(xterm.js)과 이 PC의 셸을 잇습니다.
 * 대화 내용과 파일 작업은 브라우저와 이 PC 사이에서만 오가고 AWS 서버를 거치지 않습니다.
 *
 * 보안 (셸 권한을 넘기는 서버이므로 셋 다 필수):
 *   1. 127.0.0.1 에서만 듣습니다. 외부 기기는 접속할 수 없습니다.
 *   2. Origin 이 허용 목록에 있어야 합니다.
 *   3. 실행할 때마다 바뀌는 일회용 토큰이 맞아야 합니다.
 *   4. 한 번에 한 연결만 받습니다. 두 번째 연결은 거절합니다.
 *
 * 사용:
 *   node server.js                 어디서 실행해도 작업 폴더는 이 파일의 상위 폴더
 *   node server.js --no-open       브라우저 자동 열기 끄기
 *   ACP_ORIGIN=https://... node server.js    허용 출처 지정
 *   ACP_GEMINI_CMD=gemini node server.js     Gemini 버튼 명령 되돌리기
 */

"use strict";

const crypto = require("crypto");
const fs = require("fs");
const os = require("os");
const path = require("path");
const { spawn } = require("child_process");
const http = require("http");
const { WebSocketServer } = require("ws");
const { createChat } = require("./chat");
const { createPreviewServer } = require("./preview-server");

// ---------------------------------------------------------------- 설정

const PORT = Number(process.env.ACP_PORT || 18888);
const TOKEN = crypto.randomBytes(3).toString("hex"); // 실행마다 새로 발급되는 6자리
const OPEN_BROWSER = !process.argv.includes("--no-open");

/*
 * 작업 폴더는 이 파일이 있는 폴더의 상위, 즉 ZIP을 푼 폴더입니다.
 *
 * process.cwd() 를 쓰면 안 됩니다. start.cmd 는 자기가 있는 acp-term 안에서 돌기
 * 때문에 작업 폴더가 acp-term 으로 잡히고, 거기엔 GUIDE.md 가 없어서 도구가 지침 없이
 * 시작합니다. 실제로 사용자가 매번 `cd ..` 를 해야 했습니다.
 */
const WORKDIR = path.resolve(__dirname, "..");

/*
 * [터미널] 탭의 Gemini 버튼이 칠 명령. Antigravity CLI 로 바뀌었습니다.
 * 유료 API 키 사용자는 ACP_TERM_GEMINI_CMD=gemini 로 되돌릴 수 있습니다.
 * (채팅 탭이 ACP 로 붙을 때 쓰는 명령은 acp.js 의 ACP_GEMINI_CMD 입니다. 서로 다릅니다.)
 */
const GEMINI_CMD = process.env.ACP_TERM_GEMINI_CMD || "agy";

/** 허용할 사이트 주소. 배포 주소가 바뀌면 ACP_ORIGIN 으로 넘기세요. */
const ALLOWED_ORIGINS = (process.env.ACP_ORIGIN
  ? [process.env.ACP_ORIGIN]
  : [
      // 배포한 사이트 주소는 ACP_ORIGIN 으로 넘기세요.
      // 생성 화면에서 받은 폴더 안의 acp-term 에는 그 주소가 이미 박혀 있습니다.
      "http://localhost:5174",
      "http://127.0.0.1:5174",
    ]
).map((o) => o.replace(/\/+$/, ""));

// 이 브릿지가 직접 보낸 워크스페이스 페이지도 당연히 허용합니다 (같은 출처).
ALLOWED_ORIGINS.push(`http://127.0.0.1:${PORT}`, `http://localhost:${PORT}`);

/*
 * 결과물 HTML 미리보기 전용 서버 (A-3, 2026-12-05). 워크스페이스와 다른 출처(포트)라서
 * 워크스페이스 CSP 를 물려받지 않습니다. 자세한 이유는 preview-server.js 맨 위 주석.
 * 포트를 못 열면 미리보기는 예전 방식(srcdoc)으로 돌아갑니다.
 */
const PREVIEW_PORT = Number(process.env.ACP_PREVIEW_PORT || PORT + 1);
const previewServer = createPreviewServer({
  workdir: WORKDIR,
  port: PREVIEW_PORT,
  frameAncestors: ALLOWED_ORIGINS.slice(),
});
let previewReady = false;
previewServer
  .listen()
  .then(() => {
    previewReady = true;
  })
  .catch((error) => {
    console.warn(
      `[acp-term] 미리보기 포트 ${PREVIEW_PORT} 를 열지 못했습니다 (${error.code || error.message}). ` +
        "HTML 미리보기는 간단한 방식으로 보입니다."
    );
  });

const SITE = ALLOWED_ORIGINS[0];

/*
 * 화면(사이트)과 브릿지(받은 폴더)의 버전을 맞추는 번호입니다 (U-1 7번). 화면이
 * 모르는 낮은 번호면 화면이 "새 폴더를 받으세요" 를 띄웁니다. 주고받는 메시지의
 * 종류나 모양을 바꿀 때 올립니다.
 *
 * 2 (2026-12-05): 미리보기 전용 서버 추가, 외부 게시 차단 확장. 화면이 이 번호
 *   보다 낮은 브릿지를 만나면 "새 폴더를 받으세요" 를 띄웁니다. 브릿지 파일이나
 *   폴더 설정(.claude/settings.json)을 바꾸면 이 번호를 올리고
 *   `src/layers/common/agentfolder/bridge_version.lock` 을 갱신해야 합니다
 *   (tests/test_bridge_version.py 가 확인합니다).
 */
const PROTOCOL_VERSION = 4;

// ------------------------------------------------------------ 터미널

/** node-pty 가 있으면 진짜 가상 터미널, 없으면 파이프로 대신합니다. */
function openTerminal({ cols, rows }) {
  // Windows 는 cmd 보다 기능이 많은 PowerShell 을 씁니다.
  const shell =
    process.platform === "win32" ? "powershell.exe" : process.env.SHELL || "bash";
  const args = process.platform === "win32" && /powershell/i.test(shell) ? ["-NoLogo"] : [];

  try {
    const pty = require("node-pty");
    const term = pty.spawn(shell, args, {
      name: "xterm-color",
      cols: cols || 80,
      rows: rows || 24,
      cwd: WORKDIR,
      env: process.env,
    });
    return {
      kind: "pty",
      onData: (fn) => term.onData(fn),
      onExit: (fn) => term.onExit(fn),
      write: (d) => term.write(d),
      resize: (c, r) => {
        try {
          term.resize(c, r);
        } catch (_) {
          /* 창이 이미 닫힌 경우 */
        }
      },
      kill: () => {
        try {
          term.kill();
        } catch (_) {
          /* 이미 종료됨 */
        }
      },
    };
  } catch (error) {
    // node-pty 빌드가 없는 PC에서도 시연은 되도록 하는 대비책입니다.
    // 진짜 TTY 가 아니라서 색상과 대화형 프롬프트(Y/N)는 제대로 안 나옵니다.
    console.warn("[acp-term] node-pty 를 쓸 수 없어 파이프 모드로 실행합니다.");
    console.warn("[acp-term] 색상과 대화형 프롬프트가 제한됩니다:", error.message);
    const child = spawn(shell, args, { cwd: WORKDIR, env: process.env });
    const handlers = { data: [], exit: [] };
    child.stdout.on("data", (b) => handlers.data.forEach((f) => f(b.toString())));
    child.stderr.on("data", (b) => handlers.data.forEach((f) => f(b.toString())));
    child.on("exit", (code) => handlers.exit.forEach((f) => f({ exitCode: code })));
    return {
      kind: "pipe",
      onData: (fn) => handlers.data.push(fn),
      onExit: (fn) => handlers.exit.push(fn),
      write: (d) => child.stdin.write(d),
      resize: () => {},
      kill: () => child.kill(),
    };
  }
}

// ---------------------------------------------------- 화면 껍데기 (U-1 + LNA)

/*
 * 왜 이 페이지가 필요한가.
 *
 * 화면은 사이트가 내려줍니다 (U-1). 그런데 HTTPS 사이트에서 `ws://127.0.0.1` 로
 * 붙는 것을 크롬이 **로컬 네트워크 접근(Local Network Access)** 권한으로 막습니다
 * (크롬 147 부터 WebSocket 도 이 권한을 봅니다). 사용자가 "허용" 을 눌러야 하고,
 * 한 번 "차단" 을 누르면 자물쇠에서 되돌리기 전까지 계속 막힙니다. 시연 자리에서
 * 기대기에는 불안한 조건입니다.
 *
 * 그래서 브릿지가 껍데기 페이지 하나를 내보냅니다. 페이지 출처가
 * `http://127.0.0.1:포트` 가 되므로 WebSocket 이 **같은 출처** 가 되고, 권한을
 * 아예 묻지 않습니다.
 *
 * 껍데기는 화면을 들고 있지 않습니다. 사이트의 `/workspace/` 를 받아 와 그대로
 * 붙입니다. 그래서:
 *
 *   - 폴더에는 여전히 화면 파일도, 화면용 라이브러리도 없습니다 (U-1 그대로).
 *   - 화면을 고치면 사이트만 바뀌고, 사용자는 폴더를 다시 받지 않습니다.
 *   - 사이트의 `/workspace` 로 직접 들어가는 길도 그대로 둡니다. 권한을 허용한
 *     사람은 그쪽을 써도 됩니다.
 *
 * 받아 오지 못하면(인터넷이 끊겼다든지) 예전처럼 사이트로 가라는 한 줄을 띄웁니다.
 */
const SHIM_SCRIPT = [
  '(function () {',
  '  var SITE = ' + JSON.stringify(SITE) + ';',
  '  var abs = function (u) { return u && u.charAt(0) === "/" ? SITE + u : u; };',
  '  var fail = function (why) {',
  '    document.body.textContent = "";',
  '    var p = document.createElement("p");',
  '    p.className = "boot";',
  '    p.textContent = "화면을 사이트에서 받지 못했습니다 (" + why + "). 인터넷을 확인하고 새로 고치거나, 사이트에서 바로 여세요: ";',
  '    var a = document.createElement("a");',
  '    a.href = SITE + "/workspace";',
  '    a.textContent = SITE + "/workspace";',
  '    p.appendChild(a);',
  '    document.body.appendChild(p);',
  '  };',
  '  fetch(SITE + "/workspace/", { mode: "cors", credentials: "omit" })',
  '    .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.text(); })',
  '    .then(function (html) {',
  '      var doc = new DOMParser().parseFromString(html, "text/html");',
  '      if (doc.title) document.title = doc.title;',
  '      var heads = doc.head.querySelectorAll("link[rel=stylesheet], style");',
  '      for (var i = 0; i < heads.length; i += 1) {',
  '        if (heads[i].tagName === "STYLE") {',
  '          document.head.appendChild(heads[i].cloneNode(true));',
  '        } else {',
  '          var l = document.createElement("link");',
  '          l.rel = "stylesheet";',
  '          l.href = abs(heads[i].getAttribute("href"));',
  '          document.head.appendChild(l);',
  '        }',
  '      }',
  '      /* 스크립트는 innerHTML 로 넣으면 실행되지 않습니다. 주소만 빼 두고',
  '         마크업에서 지운 뒤, 순서를 지켜 하나씩 다시 답니다. */',
  '      var found = doc.body.querySelectorAll("script");',
  '      var srcs = [];',
  '      for (var j = 0; j < found.length; j += 1) srcs.push(abs(found[j].getAttribute("src")));',
  '      for (var k = found.length - 1; k >= 0; k -= 1) found[k].parentNode.removeChild(found[k]);',
  '      document.body.className = doc.body.className;',
  '      document.body.innerHTML = doc.body.innerHTML;',
  '      (function next(n) {',
  '        if (n >= srcs.length) return;',
  '        var s = document.createElement("script");',
  '        s.src = srcs[n];',
  '        s.onload = function () { next(n + 1); };',
  '        s.onerror = function () { fail("스크립트를 받지 못했습니다"); };',
  '        document.body.appendChild(s);',
  '      })(0);',
  '    })',
  '    .catch(function (e) { fail((e && e.message) || "연결"); });',
  '})();',
].join("\n");

/** 껍데기 페이지와 그 페이지에 붙일 CSP. 인라인 스크립트는 해시로 허용합니다. */
function shimPage() {
  const hash = crypto.createHash("sha256").update(SHIM_SCRIPT, "utf8").digest("base64");
  const csp = [
    "default-src 'none'",
    `script-src 'sha256-${hash}' ${SITE}`,
    `style-src 'self' ${SITE} 'unsafe-inline'`,
    `font-src 'self' ${SITE}`,
    `img-src 'self' ${SITE} blob: data:`,
    "media-src 'self' blob:",
    "frame-src 'self' blob: http://127.0.0.1:*",
    "worker-src 'self' blob:",
    `connect-src ${SITE} ws://127.0.0.1:* ws://localhost:*`,
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors 'none'",
  ].join("; ");

  const html = [
    '<!doctype html><html lang="ko"><head><meta charset="utf-8">',
    '<meta name="viewport" content="width=device-width, initial-scale=1">',
    "<title>워크스페이스 · acp-term</title>",
    "<style>body{font:15px/1.7 -apple-system,\"Segoe UI\",\"Malgun Gothic\",sans-serif;",
    "margin:0;color:#16181d}.boot{display:grid;place-items:center;height:100vh;",
    "margin:0;text-align:center;padding:0 24px}a{color:#047857}</style>",
    "</head><body>",
    '<p class="boot">화면을 사이트에서 받아 오는 중…</p>',
    `<script>${SHIM_SCRIPT}</script>`,
    "</body></html>",
  ].join("");

  return { html, csp };
}

// -------------------------------------------------------------- 서버

/*
 * HTTPS 사이트에서 127.0.0.1 로 붙을 때 크롬은 먼저 Private Network Access
 * 프리플라이트(OPTIONS)를 보냅니다. 여기서 허용한다고 답하지 않으면 WebSocket
 * 업그레이드까지 가지도 못하고 끊깁니다. 그래서 http 서버를 먼저 두고 그 위에
 * WebSocket 서버를 얹습니다.
 */
const httpServer = http.createServer((request, response) => {
  const origin = (request.headers.origin || "").replace(/\/+$/, "");
  const allowed = ALLOWED_ORIGINS.includes(origin);

  if (request.method === "OPTIONS") {
    const headers = {
      "Access-Control-Allow-Methods": "GET,OPTIONS",
      "Access-Control-Allow-Headers": request.headers["access-control-request-headers"] || "*",
      "Access-Control-Max-Age": "600",
      Vary: "Origin",
    };
    if (allowed) {
      headers["Access-Control-Allow-Origin"] = origin;
      // 크롬이 로컬 기기 접근을 허용하기 위해 요구하는 헤더입니다.
      if (request.headers["access-control-request-private-network"] === "true") {
        headers["Access-Control-Allow-Private-Network"] = "true";
      }
    }
    response.writeHead(allowed ? 204 : 403, headers);
    response.end();
    return;
  }

  /*
   * 이 브릿지는 화면 파일을 들고 있지 않습니다 (U-1 8번). 여기서 내보내는 것은
   * 사이트의 화면을 받아 와 붙이는 껍데기 한 장뿐입니다. 자세한 이유는 위
   * `SHIM_SCRIPT` 주석을 보세요.
   */
  const pathname = decodeURIComponent((request.url || "/").split("?")[0]);

  if (request.method === "GET" && (pathname === "/" || pathname === "/index.html")) {
    const { html, csp } = shimPage();
    response.writeHead(200, {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
      "Content-Security-Policy": csp,
      "X-Content-Type-Options": "nosniff",
      "Referrer-Policy": "same-origin",
    });
    response.end(html);
    return;
  }

  response.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" });
  response.end("acp-term");
});

/*
 * 브라우저가 채팅 탭에서 보낼 수 있는 메시지 종류. 이것뿐입니다.
 * 셸 명령을 직접 실행시키는 타입은 일부러 만들지 않았습니다. 셸은 [터미널] 탭만 다룹니다.
 */
/** 감시에서 빼는 경로. 도구 캐시와 설치 폴더는 수없이 바뀝니다. */
const SKIP_WATCH = /(^|\/)(node_modules|\.git|\.chat|\.claude|\.codex|\.gemini|__pycache__|\.venv)(\/|$)/;

/*
 * [채팅] 탭에서 올 수 있는 메시지 종류. 여기 없는 것은 버립니다.
 *
 * 대화 기록(chats · chat_open …)이 빠져 있었습니다. 그래서 화면이 보낸 목록 ·
 * 복원 요청이 전부 조용히 버려졌고, 새로 고치거나 뒤로 가기로 돌아오면 왼쪽
 * 목록이 비어 있고 대화도 사라져 보였습니다 (Z-1, 2026-12-04).
 * chat.js 가 받는 종류를 늘리면 여기도 같이 늘려야 합니다. test/connection.test.mjs
 * 가 두 곳이 어긋나면 알려 줍니다.
 */
const CHAT_MESSAGES = new Set([
  "chat",
  "chats",
  "chat_new",
  "chat_open",
  "chat_rename",
  "chat_delete",
  "perm",
  "switch",
  "switch_answer",
  "save",
  "stop",
  "upload",
  "open",
  "ls",
  "config_set",
  "library",
  "download",
  "guides",
  "guide_save",
]);

/*
 * 첨부 파일은 base64 로 실려 옵니다. 30MB 파일이면 40MB 가 넘으므로 한도를 넉넉히
 * 두되, 끝없이 받지는 않도록 명시합니다 (uploads.js 가 실제 크기를 다시 봅니다).
 */
const server = new WebSocketServer({ server: httpServer, maxPayload: 48 * 1024 * 1024 });
let active = null;

/*
 * 지금 연결을 정리하고 자리를 비웁니다. 연결이 끊겼는데 close 이벤트가 늦게 오는
 * 경우에도 다음 사람이 바로 들어올 수 있게 합니다.
 */
function dropActive() {
  if (!active) return;
  const prev = active;
  active = null;
  if (prev.cleanup) {
    try {
      prev.cleanup();
    } catch (_) {}
  }
  try {
    prev.socket.terminate();
  } catch (_) {}
}

server.on("connection", (socket, request) => {
  const origin = (request.headers.origin || "").replace(/\/+$/, "");
  const url = new URL(request.url, `http://127.0.0.1:${PORT}`);

  if (!ALLOWED_ORIGINS.includes(origin)) {
    console.warn("[acp-term] 허용되지 않은 출처 거절:", origin || "(없음)");
    socket.close(1008, "Origin not allowed");
    return;
  }
  if (url.searchParams.get("token") !== TOKEN) {
    console.warn("[acp-term] 토큰 불일치로 거절");
    socket.close(1008, "Bad token");
    return;
  }
  /*
   * 연결은 하나만 받습니다. "하나"를 셀 때는 우리가 들고 있는 표시(active) 가 아니라
   * ws 가 직접 관리하는 살아 있는 소켓 목록을 봅니다.
   *
   * 표시를 믿으면 안 되는 이유: 어떤 까닭으로든 close 이벤트가 오지 않으면 표시가
   * 영원히 남아, 연결이 하나도 없는데도 모두 거절당합니다. 실제로 새로 고침만으로
   * 그 상태에 빠졌습니다. ws 의 목록은 소켓이 닫히면 알아서 비워지므로 그런 일이
   * 없습니다.
   */
  const others = [...server.clients].filter(
    (client) => client !== socket && client.readyState === client.OPEN
  );
  if (others.length) {
    console.warn("[acp-term] 이미 연결된 창이 있어 거절");
    socket.close(1008, "Already connected");
    return;
  }
  // 살아 있는 연결이 없는데 표시만 남아 있으면 여기서 정리합니다.
  if (active) dropActive();

  const cols = Number(url.searchParams.get("cols")) || 80;
  const rows = Number(url.searchParams.get("rows")) || 24;
  const term = openTerminal({ cols, rows });
  const send = (message) => {
    if (socket.readyState === socket.OPEN) socket.send(JSON.stringify(message));
  };
  // 채팅 탭. 터미널과 같은 WebSocket, 같은 검사, 같은 작업 폴더를 씁니다.
  const chat = createChat({
    workdir: WORKDIR,
    send,
    previewUrl: (rel) => (previewReady ? previewServer.urlFor(rel) : null),
  });
  active = { socket, term, chat };
  console.log(`[acp-term] 연결됨 (${term.kind} 모드) · 작업 폴더 ${WORKDIR}`);

  socket.send(
    JSON.stringify({
      t: "hello",
      protocolVersion: PROTOCOL_VERSION,
      mode: term.kind,
      cwd: WORKDIR,
      geminiCmd: GEMINI_CMD,
      shell: path.basename(
        process.platform === "win32" ? "powershell.exe" : process.env.SHELL || "bash"
      ),
    })
  );

  term.onData((data) => {
    if (socket.readyState === socket.OPEN) socket.send(data);
  });
  term.onExit(() => {
    if (socket.readyState === socket.OPEN) socket.close(1000, "Shell exited");
  });

  socket.on("message", (raw) => {
    let message;
    try {
      message = JSON.parse(raw.toString());
    } catch (_) {
      return; // 형식이 아닌 것은 무시합니다.
    }
    // [터미널] 탭
    if (message.t === "i" && typeof message.d === "string") term.write(message.d);
    else if (message.t === "r") term.resize(Number(message.c) || 80, Number(message.r) || 24);
    // [채팅] 탭. 셸 명령을 직접 실행시키는 타입은 없습니다.
    else if (CHAT_MESSAGES.has(message.t)) {
      chat.handle(message).catch((error) => {
        send({ t: "acp", e: "error", text: String((error && error.message) || error) });
      });
    }
  });

  // SESSION.md 를 지켜보다가 바뀌면 브라우저로 보냅니다. 파일은 이 PC 밖으로 나가지 않습니다.
  const sessionPath = path.join(WORKDIR, "SESSION.md");
  const pushSession = () => {
    fs.readFile(sessionPath, "utf8", (error, text) => {
      if (socket.readyState !== socket.OPEN) return;
      socket.send(JSON.stringify({ t: "session", text: error ? null : text }));
    });
  };
  pushSession();
  fs.watchFile(sessionPath, { interval: 1000 }, pushSession);

  /*
   * 작업 폴더를 지켜보다가 파일이 바뀌면 오른쪽 미리보기에 띄웁니다.
   * AI 가 ACP 도구로 쓴 파일은 chat.js 가 바로 알지만, 터미널 탭에서 만든 파일이나
   * 사용자가 직접 넣은 파일은 이 감시로만 알 수 있습니다.
   */
  let watcher = null;
  const pending = new Map();
  try {
    watcher = fs.watch(WORKDIR, { recursive: true }, (_event, name) => {
      if (!name) return;
      const rel = String(name).split(path.sep).join("/");
      if (SKIP_WATCH.test(rel)) return;
      // 저장이 여러 번 일어나므로 잠깐 모았다가 한 번만 보냅니다.
      clearTimeout(pending.get(rel));
      pending.set(rel, setTimeout(() => { pending.delete(rel); chat.touch(rel); }, 250));
    });
  } catch (_) {
    // recursive 감시를 못 하는 환경이면 도구 호출로만 띄웁니다.
    console.warn("[acp-term] 작업 폴더 감시를 쓸 수 없습니다. 미리보기는 도구 호출로만 뜹니다.");
  }

  /*
   * 이 연결에 딸린 것들을 닫는 일은 한 곳에 모읍니다. 정상 종료(close) 와
   * 죽은 연결 정리(dropActive) 가 같은 일을 해야 하기 때문입니다.
   */
  const cleanup = () => {
    fs.unwatchFile(sessionPath, pushSession);
    for (const timer of pending.values()) clearTimeout(timer);
    if (watcher) watcher.close();
    term.kill();
    chat.close();
  };
  if (active && active.socket === socket) active.cleanup = cleanup;

  socket.on("close", () => {
    console.log("[acp-term] 연결 종료. 셸과 AI 연결을 닫습니다.");
    cleanup();
    if (active && active.socket === socket) active = null;
  });
});

/*
 * 살아 있는지 30초마다 확인합니다. 브라우저가 그냥 사라지면(창 강제 종료, 절전)
 * TCP 는 한동안 열린 채로 남아 자리를 차지합니다. 답이 없으면 끊어 자리를 비웁니다.
 */
const HEARTBEAT_MS = 30000;
server.on("connection", (socket) => {
  socket.isAlive = true;
  socket.on("pong", () => {
    socket.isAlive = true;
  });
});
const heartbeat = setInterval(() => {
  if (!active) return;
  const socket = active.socket;
  if (socket.isAlive === false) {
    console.log("[acp-term] 응답이 없는 연결을 정리합니다.");
    dropActive();
    return;
  }
  socket.isAlive = false;
  try {
    socket.ping();
  } catch (_) {}
}, HEARTBEAT_MS);
if (heartbeat.unref) heartbeat.unref();

httpServer.listen(PORT, "127.0.0.1");

httpServer.on("listening", () => {
  /*
   * 두 주소 모두 같은 화면입니다. 화면 파일은 어느 쪽이든 사이트에서 옵니다.
   *
   * 기본으로 여는 것은 브릿지 주소입니다. 그 페이지에서는 WebSocket 이 같은
   * 출처라 크롬이 "로컬 네트워크 접근" 을 묻지 않습니다. 사이트 주소는 그 권한을
   * 허용한 사람을 위해 그대로 둡니다.
   */
  const bridgeLink = `http://127.0.0.1:${PORT}/`;
  const workspaceLink = `${SITE}/workspace`;
  console.log("");
  console.log("  acp-term 이 실행 중입니다.");
  console.log("  ----------------------------------------");
  console.log(`  작업 폴더 : ${WORKDIR}`);
  console.log(`  주소      : ws://127.0.0.1:${PORT}`);
  console.log(`  연결 코드 : ${TOKEN}`);
  console.log(`  허용 출처 : ${ALLOWED_ORIGINS.join(", ")}`);
  console.log("  ----------------------------------------");

  // 작업 폴더가 맞는지 바로 알려 줍니다. 없으면 도구가 지침 없이 시작합니다.
  const missing = ["GUIDE.md", "SESSION.md"].filter(
    (name) => !fs.existsSync(path.join(WORKDIR, name))
  );
  if (missing.length) {
    console.warn(`  [주의] 작업 폴더에 ${missing.join(", ")} 가 없습니다.`);
    console.warn("  [주의] 이 폴더가 생성 사이트에서 받은 ZIP을 푼 폴더인지 확인하세요.");
    console.warn("  ----------------------------------------");
  }
  console.log(`  워크스페이스 : ${bridgeLink}`);
  console.log(`  그 화면에 위 연결 코드 ${TOKEN} 을 넣으면 연결됩니다.`);
  console.log(`  (사이트에서 바로 열 수도 있습니다: ${workspaceLink}`);
  console.log(`   그때는 브라우저가 "로컬 네트워크 접근" 을 물으면 허용해 주세요.)`);
  console.log("");
  console.log("  이 창을 닫으면 연결도 끊어집니다. Ctrl+C 로 종료합니다.");
  console.log("");

  if (OPEN_BROWSER) openInBrowser(bridgeLink);
});

httpServer.on("error", (error) => {
  if (error.code === "EADDRINUSE") {
    console.error(`[acp-term] 포트 ${PORT} 가 이미 쓰이고 있습니다. 먼저 실행된 acp-term 을 닫거나`);
    console.error(`[acp-term] ACP_PORT=18890 node server.js 처럼 다른 포트로 실행하세요.`);
  } else {
    console.error("[acp-term] 오류:", error.message);
  }
  process.exit(1);
});

function openInBrowser(link) {
  const platform = os.platform();
  const command =
    platform === "win32" ? "cmd" : platform === "darwin" ? "open" : "xdg-open";
  const args = platform === "win32" ? ["/c", "start", "", link] : [link];
  try {
    spawn(command, args, { detached: true, stdio: "ignore" }).unref();
  } catch (_) {
    /* 자동으로 못 열면 위에 찍힌 주소를 직접 열면 됩니다. */
  }
}

process.on("SIGINT", () => {
  if (active) active.term.kill();
  console.log("\n[acp-term] 종료합니다.");
  process.exit(0);
});

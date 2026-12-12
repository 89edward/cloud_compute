/*
 * 워크스페이스 화면.
 *
 * 이 화면은 **사이트**가 내려줍니다 (U-1). 대화 · 파일 · 로그인은 AWS 를 거치지
 * 않습니다. 브라우저가 내 PC 의 브릿지(ws://127.0.0.1)에 직접 붙어서 주고받습니다.
 *
 * [채팅] 탭  - ACP 로 붙은 공식 프로그램과 말풍선으로 대화합니다.
 * [터미널] 탭 - 기존 PTY 그대로. 로그인과 문제 해결, ACP 가 안 될 때 대체 수단입니다.
 *
 * 둘 다 같은 WebSocket 하나를 쓰고, 같은 보안 검사(127.0.0.1 · 허용 출처 · 연결 코드 ·
 * 동시 1개)를 거칩니다. 메시지의 t 값으로 갈립니다.
 *
 * 사이트가 내려주므로 연결 코드를 미리 박아 둘 수 없습니다. 브릿지 창에 뜬 6자리를
 * 사용자가 넣습니다. 넣은 값은 이 브라우저의 sessionStorage 에만 둡니다.
 */
(() => {
  "use strict";

  /** 이 화면이 아는 브릿지 프로토콜 번호. 브릿지가 이보다 낮으면 폴더가 오래된 것입니다. */
  const NEEDS_PROTOCOL = 2;
  /* 이 화면을 내려 준 사이트 주소. 연결 프로그램 업데이트 파일도 여기 있습니다. */
  const SITE_ORIGIN = (() => {
    try {
      return new URL(document.currentScript.src).origin;
    } catch (_) {
      return location.origin;
    }
  })();
  /*
   * 결과물 · 자료 목록, 내보내기, 모델 고르기는 브릿지 3 부터 됩니다 (2026-12-06).
   * 예전(2) 폴더도 그대로 쓸 수 있게, 그때는 이 기능들만 숨깁니다.
   */
  const FULL_PROTOCOL = 4;
  let bridgeProtocol = FULL_PROTOCOL;
  const hasLibrary = () => bridgeProtocol >= 3;
  /* 지침(md) 보기 · 고치기는 브릿지 4 부터 */
  const hasGuides = () => bridgeProtocol >= 4;
  const PORT_KEY = "acp.port";
  const TOKEN_KEY = "acp.token";

  /** 연결 코드와 포트. 사용자가 넣거나 주소에 실려 옵니다. */
  let TOKEN = "";
  let PORT = "18888";
  /** Antigravity CLI 실행 명령. 붙은 뒤 브릿지가 hello 로 알려 줍니다. */
  let GEMINI_CMD = "agy acp";

  /** sessionStorage 는 사생활 보호 설정에서 막힐 수 있습니다. 막혀도 돌아가게 합니다. */
  const remember = (key, value) => {
    try {
      if (value === null) sessionStorage.removeItem(key);
      else sessionStorage.setItem(key, value);
    } catch (_) {}
  };
  const recall = (key) => {
    try {
      return sessionStorage.getItem(key) || "";
    } catch (_) {
      return "";
    }
  };

  function readConnectInfo() {
    const query = new URLSearchParams(location.search);
    const token = (query.get("token") || recall(TOKEN_KEY) || "").trim().toLowerCase();
    const port = (query.get("port") || recall(PORT_KEY) || "18888").trim();
    TOKEN = /^[0-9a-f]{6}$/.test(token) ? token : "";
    PORT = /^[0-9]{2,5}$/.test(port) ? port : "18888";
    /*
     * 2026-12-05: 주소로 받은 연결 코드를 적어 두지 않고 주소에서 지우기만 해서,
     * 새로 고침 · 뒤로 가기로 돌아오면 코드를 다시 물었다. 그 사이 대화가 사라진
     * 것처럼 보였다. 같은 탭 안에서만 기억한다 (X-4 2번).
     */
    if (TOKEN) {
      remember(TOKEN_KEY, TOKEN);
      remember(PORT_KEY, PORT);
    }
    /*
     * 주소에 연결 코드가 실려 있으면 주소창에서 지웁니다. 주소는 기록 · 공유 ·
     * 북마크에 남기 때문입니다. 값은 이미 위에서 읽어 두었습니다.
     */
    if (query.get("token") || query.get("port")) {
      try {
        history.replaceState(null, "", location.pathname);
      } catch (_) {}
    }
  }
  const $ = (id) => document.getElementById(id);
  const el = (tag, props = {}, children = []) => {
    const node = Object.assign(document.createElement(tag), props);
    for (const child of [].concat(children)) {
      if (child === null || child === undefined) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  };

  let term, fit, socket;
  let connected = false;
  /** 페이지를 떠나는 중인지. 떠날 때는 다시 붙지 않는다. */
  let leaving = false;
  /** 다시 붙기 예약. */
  let retryTimer = null;
  /** 자리가 차서 기다린 횟수. 끝없이 두드리지 않기 위한 것. */
  let waitingTurns = 0;
  /** 한 번이라도 붙은 적이 있는지. 붙은 뒤에는 입구 화면으로 되돌리지 않는다. */
  let everConnected = false;
  /** 브릿지 꺼짐 안내를 이미 적었는지. 5초마다 같은 줄을 쌓지 않기 위한 것. */
  let toldBridgeOff = false;
  /** 지금 붙어 있는 AI. 없으면 null. */
  let who = null;
  /** 답변을 받는 중인지. */
  let busy = false;
  /** 지금 글이 쌓이고 있는 말풍선. */
  let streaming = null;
  /** 이번 차례에 AI 가 만든 결과물 경로. 답이 끝나면 카드로 답니다 (X-2). */
  let turnArtifacts = [];
  /*
   * 한 번 답하는 동안 생긴 도구 호출은 카드 수십 개 대신 **한 줄**로 묶는다.
   * 답이 그 아래로 밀려나지 않게 하려는 것이다. 누르면 펼쳐서 무엇을 했는지 본다.
   */
  let toolRun = null;
  /** 방금 올린 파일. 미리보기가 저절로 열리지 않게 거른다. */
  const justUploaded = new Set();

  const TOOL_KIND_NAME = {
    read: "읽기",
    edit: "쓰기",
    delete: "지우기",
    move: "옮기기",
    search: "찾기",
    execute: "실행",
    think: "생각",
    fetch: "가져오기",
  };

  /** "작업 중…" 블록을 만들어 둡니다. 도구 호출과 생각 조각이 같이 들어갑니다. */
  function ensureToolRun() {
    if (toolRun && toolRun.box.isConnected) return toolRun;
    const list = el("ul", { className: "tool-list", hidden: true });
    const line = el("button", { type: "button", className: "tool-line" });
    const box = el("div", { className: "tools" }, [line, list]);
    line.addEventListener("click", () => {
      list.hidden = !list.hidden;
      drawToolLine();
    });
    toolRun = { box, line, list, items: new Map(), thought: "", done: false, open: false };
    add(box);
    return toolRun;
  }

  /**
   * 생각 · 진행 설명 조각을 접힌 줄 안에 이어 붙입니다 (Z-4).
   *
   * 본문과 섞으면 답이 조각마다 끊겨 보입니다. 사용자가 궁금할 때만 펼쳐
   * 보게 둡니다.
   */
  function noteThought(text) {
    if (!text) return;
    const run = ensureToolRun();
    run.thought += text;
    drawToolLine();
  }

  function noteTool(event) {
    ensureToolRun();
    const kind = TOOL_KIND_NAME[event.toolKind] || "작업";
    const title = event.title || (event.paths && event.paths[0]) || kind;
    toolRun.items.set(event.id, { kind, title, status: event.status || "pending" });
    drawToolLine();
  }

  function drawToolLine() {
    if (!toolRun) return;
    const items = [...toolRun.items.values()];
    const failed = items.filter((i) => i.status === "failed").length;
    const running = items.some((i) => i.status === "in_progress" || i.status === "pending");
    const counts = new Map();
    for (const item of items) counts.set(item.kind, (counts.get(item.kind) || 0) + 1);
    const summary = [...counts].map(([k, n]) => `${k} ${n}`).join(" · ");

    const open = !toolRun.list.hidden;
    /*
     * 도구를 하나도 부르지 않고 생각만 하는 동안에도 한 줄은 보여야 한다 (Z-4).
     * 끝난 뒤까지 "작업 중…" 으로 남겨 두면 안 된다.
     */
    const label = items.length
      ? running
        ? `작업 중… (${summary})`
        : `작업 ${items.length}개 완료`
      : toolRun.done
        ? "생각 보기"
        : "작업 중…";
    const parts = [
      el("span", { className: "caret", textContent: open ? "▾" : "▸" }),
      el("span", { textContent: label }),
    ];
    if (failed) parts.push(el("span", { className: "fail", textContent: `실패 ${failed}` }));
    toolRun.line.replaceChildren(...parts);
    toolRun.line.className = "tool-line" + (running ? " running" : "");

    toolRun.list.replaceChildren();
    for (const item of items) {
      toolRun.list.append(
        el("li", { className: item.status === "failed" ? "failed" : "" }, [
          el("span", { className: "kind", textContent: item.kind }),
          el("span", { textContent: item.title }),
        ])
      );
    }
    // 생각 조각은 이어 붙인 전체 글을 한 덩이로 둔다 (Z-4).
    if (toolRun.thought) {
      toolRun.list.append(el("li", { className: "thought", textContent: toolRun.thought }));
    }
  }
  /** 지금 화면의 작업 계획 블록 */
  let planBox = null;

  // --------------------------------------------------------------- 마크다운

  /*
   * marked 로 바꾸고 반드시 DOMPurify 로 정리한 뒤 넣습니다.
   * 답변 안의 HTML 이 이 페이지에서 그대로 실행되면 연결 코드를 가져갈 수 있습니다.
   */
  function renderMarkdown(node, text) {
    let html;
    try {
      html = window.marked.parse(text, { gfm: true, breaks: true });
    } catch (_) {
      node.textContent = text;
      return;
    }
    node.innerHTML = window.DOMPurify.sanitize(html, {
      FORBID_TAGS: ["style", "form", "input", "button", "iframe", "object", "embed"],
      FORBID_ATTR: ["style", "srcdoc"],
    });
    openLinksInNewTab(node);
    decorateCodeBlocks(node);
  }

  /*
   * 코드 블록 머리에 언어 이름과 [복사] 버튼을 답니다 (2026-12-06).
   * Claude 화면처럼, 한 번 눌러 그대로 붙여 넣을 수 있게 합니다.
   */
  const LANG_NAMES = {
    ps: "powershell", ps1: "powershell", pwsh: "powershell", powershell: "powershell",
    sh: "bash", shell: "bash", bash: "bash", zsh: "zsh", console: "bash",
    py: "python", python: "python", js: "javascript", javascript: "javascript",
    mjs: "javascript", ts: "typescript", typescript: "typescript", c: "c", h: "c",
    cpp: "c++", "c++": "c++", cc: "c++", java: "java", json: "json", html: "html",
    css: "css", sql: "sql", yaml: "yaml", yml: "yaml", md: "markdown", markdown: "markdown",
    cmd: "cmd", bat: "cmd", batch: "cmd", go: "go", rust: "rust", rs: "rust", kotlin: "kotlin",
    text: "text", txt: "text", plaintext: "text",
  };

  function guessLang(text) {
    if (/^\s*PS [A-Z]:\\|\$env:|Get-ChildItem|Set-Location|irm https?:|winget /m.test(text)) return "powershell";
    if (/^\s*#include\s*</m.test(text)) return "c";
    if (/^\s*(def |import \w+$|from \w+ import|print\()/m.test(text)) return "python";
    if (/^\s*(sudo |apt |npm |npx |cd |ls |curl |git )/m.test(text)) return "bash";
    return "";
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
    const area = el("textarea", { value: text });
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.append(area);
    area.select();
    try {
      document.execCommand("copy");
    } finally {
      area.remove();
    }
    return Promise.resolve();
  }

  function decorateCodeBlocks(node) {
    for (const pre of node.querySelectorAll("pre")) {
      if (pre.parentElement && pre.parentElement.classList.contains("codeblock")) continue;
      const code = pre.querySelector("code");
      const text = (code || pre).textContent.replace(/\n$/, "");
      const cls = code ? Array.from(code.classList).find((c) => c.startsWith("language-")) : "";
      const raw = cls ? cls.slice("language-".length).toLowerCase() : "";
      const lang = LANG_NAMES[raw] || raw || guessLang(text) || "code";
      const copy = el("button", { type: "button", className: "copy", textContent: "복사" });
      copy.addEventListener("click", () => {
        copyText(text).then(
          () => {
            copy.textContent = "복사됨 ✓";
            setTimeout(() => (copy.textContent = "복사"), 1500);
          },
          () => (copy.textContent = "복사 실패")
        );
      });
      const box = el("div", { className: "codeblock" }, [
        el("div", { className: "code-head" }, [el("span", { textContent: lang }), copy]),
      ]);
      pre.replaceWith(box);
      box.append(pre);
    }
  }

  /*
   * 답 안의 링크는 모두 새 탭으로 엽니다 (Z-2, 2026-12-04).
   *
   * 실제로 났던 일: AI 가 답에 넣은 주소를 누르자 워크스페이스 창 자체가 그
   * 주소로 갔다. 돌아왔을 때는 연결이 끊기고 화면이 비어 있었다.
   *
   * `rel` 도 같이 답니다. 새 탭이 `window.opener` 로 이 창을 건드리지 못하게
   * 하려는 것입니다. 이 창에는 연결 코드가 들어 있습니다.
   */
  function openLinksInNewTab(node) {
    for (const link of node.querySelectorAll("a[href]")) {
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
  }

  // ------------------------------------------------------------- 화면 그리기

  function atBottom() {
    const box = $("msgs");
    return box.scrollHeight - box.scrollTop - box.clientHeight < 80;
  }
  function toBottom() {
    const box = $("msgs");
    box.scrollTop = box.scrollHeight;
    $("jump").hidden = true;
  }
  /*
   * 새 글이 와도 사용자가 위로 올려 읽는 중이면 따라가지 않는다 (X-3).
   * 대신 "↓ 새 메시지" 버튼을 띄우고, 누르면 그때 맨 아래로 간다.
   */
  function add(node) {
    const stick = atBottom();
    $("msgs").append(node);
    if (stick) toBottom();
    else $("jump").hidden = false;
    return node;
  }
  function notice(text, bad) {
    add(el("p", { className: "notice" + (bad ? " bad" : ""), textContent: text }));
  }
  function divider(text) {
    // 화면의 이전 대화는 지우지 않습니다. 구분선만 넣습니다.
    add(el("p", { className: "divider" }, [text]));
  }

  function bubbleFor(role) {
    return add(el("div", { className: "bubble " + role }));
  }

  /**
   * 답이 끝났습니다. 아직 안 그린 조각까지 그린 뒤 놓습니다 (Z-4).
   *
   * 100ms 마다 그리므로, 그냥 버리면 마지막 조각 몇 개가 화면에 안 남습니다.
   */
  function endStream() {
    if (streaming) streaming.flush();
    return null;
  }

  function setBusy(on) {
    busy = on;
    $("stop").hidden = !on;
    $("send").disabled = on || !who;
    $("input").disabled = on || !who;
    $("attach").disabled = on || !who;
    for (const button of document.querySelectorAll("[data-switch]")) {
      button.disabled = !connected || on;
    }
    $("save").disabled = !connected || on || !who;
    if (!on) streaming = endStream();
  }

  function setWho(label) {
    who = label || null;
    $("who").textContent = label ? `채팅: ${label}` : "";
    $("input").disabled = !label || busy;
    $("send").disabled = !label || busy;
    $("attach").disabled = !label || busy;
    $("save").disabled = !label || busy || !connected;
  }

  // --------------------------------------------------------- 미리보기 패널

  /** 지금 패널에 떠 있는 파일 경로. */
  let shownFile = null;

  /** 미리보기 창의 탭: preview · artifacts · refs, 그리고 [지침 수정] 의 guides (2026-12-06). */
  let sideName = "preview";
  function sideTab(name) {
    sideName = name;
    for (const tab of document.querySelectorAll("[data-side]")) {
      tab.classList.toggle("is-active", tab.dataset.side === name);
    }
    for (const id of ["preview", "artifacts", "refs"]) {
      $("side-" + id).classList.toggle("is-active", id === name);
    }
    // 미리보기 위 [내보내기] 는 미리보기 탭에서만 보입니다.
    $("side").classList.toggle("side-not-preview", name !== "preview");
    if ((name === "artifacts" || name === "refs") && hasLibrary()) send({ t: "library" });
  }

  /** 지금 패널에 떠 있는 파일. [코드] 로 바꿔 볼 때 다시 씁니다 (X-2). */
  let shownPreview = null;
  /** "render" 또는 "code". */
  let previewMode = "render";

  function renderPreview(file, { reveal = true } = {}) {
    shownPreview = file;
    // 다른 파일이 오면 다시 [미리보기] 부터 보여 줍니다.
    previewMode = "render";
    drawPreview(file);
    // 패널은 사용자가 열 때만 열린다. AI 가 파일을 써도 내용만 갈아 끼우고
    // 화면을 가로채지 않는다 (대화를 넓게 읽는 것이 기본). X-2 의 결과물만 예외다.
    if (reveal) {
      sideTab("preview");
      unfold();
    }
  }

  function drawPreview(file) {
    shownFile = file.path;
    // 만든 파일 형식 그대로 내보내기 (2026-12-06). 폴더 안의 파일이면 어떤 형식이든.
    $("export").hidden = !file.path || !hasLibrary();
    markActive();
    $("preview-name").textContent = file.path;
    $("preview-size").textContent = file.bytes >= 1024
      ? `${Math.round(file.bytes / 1024)}KB`
      : `${file.bytes}B`;
    const box = $("preview-body");
    box.replaceChildren();

    // [미리보기 | 코드] 전환은 뺐습니다 (2026-12-06). 코드가 필요하면 [내보내기] 로 받아 봅니다.

    if (file.kind === "markdown") {
      renderMarkdown(box, file.text || "");
    } else if (file.kind === "html") {
      /*
       * 남이 만든 HTML 을 그대로 돌리는 자리입니다. 두 가지를 지킵니다.
       *  - allow-same-origin 을 주지 않습니다. 주면 그 HTML 이 이 페이지와 같은
       *    출처가 되어 연결 코드를 읽고 브릿지에 붙을 수 있습니다.
       *  - src 대신 srcdoc 을 씁니다. 주소를 주면 그 주소에 연결 코드를 실어야 하고,
       *    iframe 안의 스크립트가 location 에서 그걸 읽을 수 있습니다.
       */
      if (!file.bytes) {
        box.append(el("p", { className: "hint", textContent: "아직 내용이 없는 파일입니다. 코드 보기로 확인해 보세요." }));
        return;
      }
      /*
       * 2026-12-05 (A-3): srcdoc 은 이 페이지의 CSP 를 물려받아 결과물 안의
       * 스크립트가 돌지 않았고, 디자인이 빠진 채 보였다. 브릿지가 미리보기 전용
       * 서버(다른 포트)의 주소를 주면 그것으로 띄운다. 그 주소에는 연결 코드가 없고,
       * 그 HTML 이 있는 폴더 아래만 10분 동안 열린다. 주소가 없으면(옛 브릿지 ·
       * 포트를 못 연 경우) 예전처럼 srcdoc 으로 띄운다.
       */
      const frame = file.previewUrl
        ? el("iframe", { src: file.previewUrl })
        : el("iframe", { srcdoc: file.text || "" });
      frame.setAttribute("sandbox", "allow-scripts");
      frame.setAttribute("referrerpolicy", "no-referrer");
      frame.setAttribute("title", file.path);
      box.append(frame);
    } else if (file.kind === "image") {
      const url = URL.createObjectURL(toBlob(file));
      const img = el("img", { src: url, alt: file.path });
      img.addEventListener("load", () => URL.revokeObjectURL(url));
      box.append(img);
    } else if (file.kind === "pdf") {
      // Chrome 은 sandbox 안의 PDF 를 "차단함" 으로 막습니다 (2026-12-06). 미리보기 서버
      // 주소가 있으면 그것으로, 없으면 이 페이지가 만든 blob 으로 sandbox 없이 띄웁니다.
      box.append(pdfFrame(file));
    } else if (file.kind === "text") {
      box.append(el("pre", {}, [el("code", { textContent: file.text || "" })]));
    } else {
      box.append(el("p", { className: "hint", textContent: file.note || "미리볼 수 없는 파일입니다." }));
    }
  }

  function pdfFrame(file) {
    const frame = el("iframe", { src: file.previewUrl || URL.createObjectURL(toBlob(file)) });
    frame.setAttribute("title", file.path);
    frame.setAttribute("referrerpolicy", "no-referrer");
    return frame;
  }

  function toBlob(file) {
    const binary = atob(file.data || "");
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
    return new Blob([bytes], { type: file.mimeType || "application/octet-stream" });
  }

  function renderFileList(all) {
    const list = $("files");
    list.replaceChildren();
    // PDF 에서 뽑은 글자본은 AI 가 읽는 파일이다. 사용자 목록에는 원본만 보인다.
    const items = all.filter((f) => !/\.pdf\.md$/i.test(f.path));
    if (!items.length) {
      list.append(el("li", {}, [el("p", { className: "hint", textContent: "파일이 없습니다." })]));
      return;
    }
    for (const item of items) {
      const button = el("button", {
        type: "button",
        className: item.path === shownFile ? "is-active" : "",
      }, [
        el("span", { className: "name", textContent: item.path }),
        el("span", {
          className: "size",
          textContent: item.bytes >= 1024 ? `${Math.round(item.bytes / 1024)}KB` : `${item.bytes}B`,
        }),
      ]);
      button.addEventListener("click", () => send({ t: "open", path: item.path }));
      list.append(el("li", {}, [button]));
    }
  }

  // ------------------------------------------------------------- 첨부 파일

  /*
   * 올린 파일은 브릿지가 작업 폴더의 references/ 에 보관합니다. 메시지에 실어만
   * 보내면 AI 를 바꾼 순간 다음 AI 가 그 자료를 볼 수 없기 때문입니다.
   */
  /** 아직 보내지 않은 첨부. 경로 -> 칩 요소 */
  const attached = new Map();
  /** 올리는 중인 파일. 꼬리표 -> 칩 요소 */
  const uploading = new Map();
  let uploadSeq = 0;

  function chip(text, className, onRemove) {
    const node = el("span", { className: "chip" + (className ? " " + className : "") }, [
      el("code", { textContent: text }),
    ]);
    if (onRemove) {
      const close = el("button", { type: "button", textContent: "×", title: "빼기" });
      close.addEventListener("click", onRemove);
      node.append(close);
    }
    $("attached").append(node);
    $("attached").hidden = false;
    return node;
  }

  function dropChip(node) {
    node.remove();
    if (!$("attached").children.length) $("attached").hidden = true;
  }

  async function upload(file) {
    if (!who) return notice("먼저 AI 를 고르세요.", true);
    const id = `u${++uploadSeq}`;
    const waiting = chip(`📎 ${file.name} · 올리는 중…`, "pending");
    uploading.set(id, waiting);
    try {
      const buffer = await file.arrayBuffer();
      // 큰 파일에서 스택이 넘치지 않게 조각내어 base64 로 바꿉니다.
      const bytes = new Uint8Array(buffer);
      let binary = "";
      for (let i = 0; i < bytes.length; i += 0x8000) {
        binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
      }
      send({ t: "upload", id, name: file.name, data: btoa(binary) });
    } catch (error) {
      dropChip(waiting);
      uploading.delete(id);
      notice(`${file.name} 을 읽지 못했습니다.`, true);
    }
  }

  function takeFiles(list) {
    for (const file of list || []) upload(file);
  }

  // ---------------------------------------------------------- ACP 이벤트

  function onAcp(event) {
    switch (event.e) {
      case "connecting":
        // 채팅에 넣지 않는다. 상단 상태 글자로만 알린다.
        setStatus(event.preparing ? "처음 한 번 준비 중…" : `${event.label} 여는 중…`);
        setBusy(true);
        return;

      case "ready":
        setBusy(false);
        setWho(event.label);
        setStatus("연결됨", "ok");
        return;

      case "sent": {
        turnArtifacts = [];
        const lines = [el("p", { textContent: event.text })];
        for (const file of event.attachments || []) {
          lines.push(el("p", { className: "sent-file", textContent: `📎 ${file.split("/").pop()}` }));
        }
        add(el("div", { className: "bubble me" }, lines));
        return;
      }

      case "uploading": {
        // 첫 PDF 를 올릴 때 브릿지가 글자 뽑기 라이브러리를 PC 에 한 번 받습니다
        // (U-2). 몇십 초 걸릴 수 있어 칩 글을 바꿔 알립니다.
        const node = uploading.get(event.id);
        if (node && event.preparing) {
          node.textContent = node.textContent.replace("올리는 중…", "글자본 준비 중…");
        }
        return;
      }

      case "uploaded": {
        // 올리는 중 칩을 치우고, 보낼 목록에 넣습니다.
        const waiting = uploading.get(event.id);
        if (waiting) {
          dropChip(waiting);
          uploading.delete(event.id);
        }
        justUploaded.add(event.path);
        if (event.textPath) justUploaded.add(event.textPath);
        const name = event.path.split("/").pop();
        const node = chip(`📎 ${name} · 업로드됨`, "", () => {
          attached.delete(event.path);
          dropChip(node);
        });
        attached.set(event.path, node);
        if (event.note) notice(event.note);
        return;
      }

      case "upload_error": {
        const node = uploading.get(event.id);
        if (node) {
          dropChip(node);
          uploading.delete(event.id);
        }
        chip(`📎 ${event.name} · 실패 (${event.text})`, "bad", null);
        return;
      }

      case "chunk": {
        /*
         * 한 답의 조각은 모두 **한 말풍선**에 이어 붙인다 (Z-4). 조각마다
         * 줄을 만들면 답이 글자 조각마다 끊겨 보인다.
         */
        if (!streaming) {
          streaming = window.ChatStream.createStream({
            open: () => bubbleFor("ai"),
            draw: (node, text) => {
              renderMarkdown(node, text);
              if (atBottom()) toBottom();
            },
          });
        }
        streaming.push(event.text);
        return;
      }

      case "thought":
        /*
         * 생각 · 진행 설명은 본문 말풍선에 섞지 않는다 (Z-4). "작업 중…" 한 줄
         * 안에 이어 두고, 펼쳤을 때만 보인다. `.chat/` 에도 저장하지 않는다
         * (브릿지가 아예 보내지 않는다).
         */
        noteThought(event.text);
        return;

      case "tool":
        noteTool(event);
        return;

      case "plan": {
        const list = el("ul");
        for (const entry of event.entries || []) {
          const done = entry.status === "completed";
          list.append(
            el("li", { className: done ? "done" : "" }, [
              el("span", { className: "mark", textContent: done ? "[x]" : "[ ]" }),
              el("span", { textContent: entry.content || "" }),
            ])
          );
        }
        const box = el("div", { className: "plan" }, [
          el("p", { className: "title", textContent: "작업 계획" }),
          list,
        ]);
        if (planBox && planBox.isConnected) planBox.replaceWith(box);
        else add(box);
        planBox = box;
        return;
      }

      case "perm": {
        const row = el("div", { className: "row" });
        const box = el("div", { className: "perm" }, [
          el("p", { textContent: event.title || "권한 요청" }),
          event.paths && event.paths.length
            ? el("p", { className: "paths", textContent: event.paths.join(", ") })
            : null,
          row,
        ]);
        const answer = (optionId) => {
          send({ t: "perm", id: event.id, optionId });
          box.replaceWith(
            el("p", {
              className: "notice",
              textContent: optionId ? "허용했습니다." : "거절했습니다.",
            })
          );
        };
        for (const option of event.options || []) {
          const allow = option.kind === "allow_once" || option.kind === "allow_always";
          const button = el("button", {
            type: "button",
            className: "btn" + (allow ? " allow" : ""),
            textContent: option.name,
          });
          button.addEventListener("click", () => answer(option.optionId));
          row.append(button);
        }
        const cancel = el("button", { type: "button", className: "btn", textContent: "취소" });
        cancel.addEventListener("click", () => answer(null));
        row.append(cancel);
        add(box);
        return;
      }

      case "save_failed": {
        // 저장이 안 됐을 때 어떻게 할지 사용자에게 묻습니다.
        const row = el("div", { className: "row" });
        const box = el("div", { className: "perm" }, [el("p", { textContent: event.text }), row]);
        const answer = (choice, label) => {
          send({ t: "switch_answer", choice });
          box.replaceWith(el("p", { className: "notice", textContent: label }));
        };
        const options = [
          ["retry", "다시 저장 요청", true],
          ["switch", "저장 없이 전환", false],
          ["cancel", "전환 취소", false],
        ];
        for (const [choice, label, primary] of options) {
          const button = el("button", {
            type: "button",
            className: "btn" + (primary ? " allow" : ""),
            textContent: label,
          });
          button.addEventListener("click", () => answer(choice, label));
          row.append(button);
        }
        add(box);
        return;
      }

      case "login_needed":
        notice(event.text, true);
        // 로그인은 터미널에서 합니다. 탭을 열고 명령을 보여 줍니다.
        showPanel("term");
        if (term) {
          term.writeln("");
          term.writeln(`\x1b[33m[알림] ${event.label} 에 로그인하세요: ${event.command}\x1b[0m`);
        }
        return;

      case "file":
        // 업로드 때문에 패널을 열지 않는다 (W-4). 올린 파일은 칩으로만 알린다.
        if (event.path && event.path.startsWith("references/") && justUploaded.has(event.path)) {
          justUploaded.delete(event.path);
          return;
        }
        /*
         * 패널을 여는 경우는 둘뿐이다.
         *  - requested : 사용자가 파일 이름을 눌렀다.
         *  - artifact  : AI 가 결과물을 만들거나 고쳤다 (X-2, W-3 · W-4 의 예외).
         */
        if (event.artifact && event.path && !turnArtifacts.includes(event.path)) {
          turnArtifacts.push(event.path);
        }
        // 왼쪽 "자료" 에서 고른 파일은 가운데에 크게 보여 준다 (2026-12-06).
        if (event.place === "main") {
          openViewer(event);
          return;
        }
        renderPreview(event, { reveal: Boolean(event.requested || event.artifact) });
        if (event.artifact) refreshLibrary();
        return;

      case "library":
        renderLibrary(event);
        return;

      case "guides":
        renderGuides(event.files || []);
        return;

      case "guide_saved": {
        const entry = guides.get(event.path);
        if (entry && guideSaving && guideSaving.path === event.path) entry.saved = guideSaving.text;
        guideSaving = null;
        markGuideDirty();
        guideHint(
          event.live
            ? `${event.path} 를 저장했습니다. 다음 메시지부터 AI 가 다시 읽고 따릅니다.`
            : `${event.path} 를 저장했습니다. AI 를 고르면 바뀐 지침으로 시작합니다.`
        );
        return;
      }

      case "guide_error":
        guideHint(`저장하지 못했습니다: ${event.text}`, true);
        return;

      case "download":
        saveDownload(event);
        return;

      case "config":
        renderConfig(event.options || []);
        return;

      case "files":
        renderFileList(event.items || []);
        return;

      case "chats":
        renderChats(event.items || [], event.currentId);
        return;

      case "chat_history":
        clearTimeout(openTimer);
        chatId = event.id || null;
        rememberChat(chatId);
        replay(event.messages || []);
        return;

      case "file_error":
        notice(`${event.path || "파일"}: ${event.text}`, true);
        return;

      case "divider":
        // "전환 · 다음 할 일" 같은 안내는 대화에도 상태 글자에도 넣지 않는다.
        // 어느 AI 와 말하고 있는지는 위쪽 "채팅: ○○" 가 이미 보여 준다.
        return;

      case "saved":
        $("save").disabled = false;
        $("save").textContent = "저장";
        notice(
          event.result === "saved"
            ? "SESSION.md 저장됨"
            : event.result === "skipped"
              ? "아직 저장할 대화가 없습니다."
              : "SESSION.md 가 바뀌지 않았습니다."
        );
        return;

      case "notice":
        notice(event.text);
        return;

      case "busy":
        setBusy(event.on);
        return;

      case "stop":
        streaming = endStream();
        // 끝났다고 알린 뒤에 다시 그린다. 줄이 "작업 중…" 에서 멈추지 않게.
        if (toolRun) toolRun.done = true;
        drawToolLine();
        toolRun = null;
        // 이번 차례에 만든 결과물마다 카드를 한 줄씩 단다 (X-2 3번).
        for (const path of turnArtifacts) add(artifactCard({ path }));
        if (turnArtifacts.length) refreshLibrary();
        turnArtifacts = [];
        if (event.stopReason === "cancelled") notice("중단했습니다.");
        return;

      case "closed":
        renderConfig([]);
        setWho(null);
        setBusy(false);
        notice("AI 연결이 끊겼습니다. " + (event.text || ""), true);
        return;

      case "error":
        setBusy(false);
        notice(event.text, true);
        return;
    }
  }

  // ----------------------------- 예전 폴더 업데이트 안내 (2026-12-06)

  /** PowerShell 작은따옴표 문자열 */
  const psQuote = (text) => "'" + String(text).replace(/'/g, "''") + "'";

  function updateCommand(cwd) {
    const folder = cwd ? psQuote(cwd) : "(Get-Location).Path";
    return (
      `$s=${psQuote(SITE_ORIGIN)}; $f="$env:TEMP\\af-update.ps1"; ` +
      `[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; ` +
      `Invoke-WebRequest -UseBasicParsing "$s/bridge/update.ps1" -OutFile $f; ` +
      `powershell -NoProfile -ExecutionPolicy Bypass -File $f -Site $s -Folder ${folder} -Port ${Number(PORT) || 18888}`
    );
  }

  /*
   * 연결 프로그램이 이 화면보다 예전이면, 자료 · 대화를 그대로 두고 연결 프로그램만
   * 바꾸는 명령을 보여 줍니다. 너무 예전이면 연결 대신 이 안내만 보입니다.
   */
  function showUpdate(spoken, cwd) {
    const old = spoken < FULL_PROTOCOL;
    const command = updateCommand(cwd);
    for (const code of document.querySelectorAll(".update-code")) code.textContent = command;
    $("update-bar").hidden = !old || spoken < NEEDS_PROTOCOL || updateClosed;
    $("gate-update").hidden = !(spoken < NEEDS_PROTOCOL);
  }
  let updateClosed = false;
  $("update-close").addEventListener("click", () => {
    updateClosed = true;
    $("update-bar").hidden = true;
  });
  for (const button of document.querySelectorAll(".update-copy")) {
    button.addEventListener("click", () => {
      const text = button.parentElement.querySelector(".update-code").textContent;
      copyText(text).then(() => {
        button.textContent = "복사됨 ✓";
        setTimeout(() => (button.textContent = "복사"), 1500);
      });
    });
  }

  // ------------------------------------------- 내보내기 (2026-12-06)

  /** 브릿지가 보내 준 파일을 원래 이름 · 형식 그대로 내려받게 합니다. */
  function saveDownload(event) {
    const blob = toBlob({ data: event.data, mimeType: "application/octet-stream" });
    const url = URL.createObjectURL(blob);
    const link = el("a", { href: url, download: event.name || "file" });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
  }

  function exportFile(path) {
    if (!path || !hasLibrary()) return;
    send({ t: "download", path });
  }
  $("export").addEventListener("click", () => exportFile(shownFile));

  // ------------------------------------- 자료 크게 보기 (2026-12-06)

  let viewedFile = null;

  /*
   * 왼쪽 "자료" 에서 고른 파일(강의 PDF 등)을 대화 자리에 크게 보여 줍니다.
   * 오른쪽 미리보기보다 넓어 읽기 쉽습니다. [← 대화로] 로 돌아갑니다.
   */
  function openViewer(file) {
    viewedFile = file.path;
    $("view-name").textContent = file.path;
    const box = $("view-body");
    box.replaceChildren();
    if (file.kind === "pdf") {
      box.append(pdfFrame(file));
    } else if (file.kind === "html" && file.previewUrl) {
      const frame = el("iframe", { src: file.previewUrl, title: file.path });
      frame.setAttribute("sandbox", "allow-scripts");
      frame.setAttribute("referrerpolicy", "no-referrer");
      box.append(frame);
    } else if (file.kind === "image") {
      box.append(el("img", { src: URL.createObjectURL(toBlob(file)), alt: file.path }));
    } else if (file.kind === "markdown") {
      const md = el("div", { className: "md" });
      renderMarkdown(md, file.text || "");
      box.append(md);
    } else if (typeof file.text === "string") {
      box.append(el("pre", {}, [el("code", { textContent: file.text })]));
    } else {
      box.append(el("p", { className: "hint", textContent: (file.note || "여기서 볼 수 없는 형식입니다.") + " [내보내기] 로 저장해 원래 프로그램으로 열어 보세요." }));
    }
    markActive();
    showPanel("view");
  }
  $("view-back").addEventListener("click", () => {
    viewedFile = null;
    markActive();
    showPanel("chat");
  });
  $("view-export").addEventListener("click", () => exportFile(viewedFile));

  // --------------------------------- 왼쪽 목록: 대화 · 결과물 · 자료 (2026-12-06)

  let libTab = "convos";

  function showLib(name) {
    libTab = name;
    for (const tab of document.querySelectorAll("[data-lib]")) {
      tab.classList.toggle("is-active", tab.dataset.lib === name);
    }
    for (const id of ["convos", "artifacts", "refs"]) {
      $("lib-" + id).classList.toggle("is-active", id === name);
    }
    if (name !== "convos" && hasLibrary()) send({ t: "library" });
  }
  for (const tab of document.querySelectorAll("[data-lib]")) {
    tab.addEventListener("click", () => showLib(tab.dataset.lib));
  }

  function refreshLibrary() {
    const open = libTab !== "convos" || sideName === "artifacts" || sideName === "refs";
    if (open && hasLibrary()) send({ t: "library" });
  }

  /** 지금 크게 보는 파일(왼쪽)과 미리보기에 뜬 파일(오른쪽)을 목록에 표시합니다. */
  function markActive() {
    for (const item of document.querySelectorAll("#lib-artifacts .lib-item, #lib-refs .lib-item")) {
      item.classList.toggle("is-active", item.dataset.path === viewedFile);
    }
    for (const item of document.querySelectorAll("#side .lib-item")) {
      item.classList.toggle("is-active", item.dataset.path === shownFile);
    }
  }

  const ICONS = { html: "🌐", htm: "🌐", md: "📝", pdf: "📕", png: "🖼", jpg: "🖼", jpeg: "🖼", gif: "🖼", webp: "🖼", svg: "🖼", docx: "📄", doc: "📄", hwp: "📄", hwpx: "📄", pptx: "📊", ppt: "📊", xlsx: "📈", xls: "📈", csv: "📈", txt: "📃" };

  function libItem(file, onClick) {
    const name = file.path.split("/").pop();
    const ext = (name.split(".").pop() || "").toLowerCase();
    const button = el("button", { type: "button", className: "lib-item", title: file.path }, [
      el("span", { className: "ic", textContent: ICONS[ext] || "📄" }),
      el("span", { className: "nm", textContent: name }),
      el("span", { className: "sz", textContent: file.bytes >= 1024 * 1024 ? `${(file.bytes / 1048576).toFixed(1)}MB` : `${Math.max(1, Math.round(file.bytes / 1024))}KB` }),
    ]);
    button.dataset.path = file.path;
    button.addEventListener("click", onClick);
    return button;
  }

  /*
   * 같은 목록을 두 군데에 그립니다 (2026-12-06).
   *  - 왼쪽 목록에서 고르면 가운데(대화 자리)에 크게
   *  - 미리보기 창의 [아티팩트] [자료] 에서 고르면 미리보기 창에
   */
  function drawGroups(box, groups, place) {
    box.replaceChildren();
    if (!groups.length) {
      box.append(el("p", { className: "hint lib-empty", textContent: "아직 AI 가 만든 결과물이 없습니다." }));
    }
    for (const group of groups) {
      const head = el("div", {
        className: "lib-group-head" + (group.id ? " link-like" : ""),
        textContent: group.title || "제목 없는 대화",
        title: group.id ? "이 대화 열기" : "",
      });
      if (group.id) head.addEventListener("click", () => openChat(group.id));
      const wrap = el("div", { className: "lib-group" }, [head]);
      for (const file of group.files || []) {
        wrap.append(libItem(file, () => send({ t: "open", path: file.path, place })));
      }
      box.append(wrap);
    }
  }

  function drawRefs(list, refs, place) {
    list.replaceChildren();
    if (!refs.length) {
      list.append(el("li", {}, [el("p", { className: "hint lib-empty", textContent: "references/ 에 자료가 없습니다. 채팅 창에 파일을 끌어다 놓으면 여기에 모입니다." })]));
    }
    for (const file of refs) {
      list.append(el("li", {}, [libItem(file, () => send({ t: "open", path: file.path, place }))]));
    }
  }

  function renderLibrary(event) {
    const groups = event.groups || [];
    const refs = event.refs || [];
    drawGroups($("artifact-groups"), groups, "main");
    drawRefs($("ref-list"), refs, "main");
    drawGroups($("side-artifact-groups"), groups, "side");
    drawRefs($("side-ref-list"), refs, "side");
    markActive();
  }

  // ------------------------------------------- 지침 수정 (2026-12-06)
  /*
   * 지침 md 를 소제목(##)별로 나눠 보여 줍니다. 폴더를 만들 때 들어간 글(기본 지침)은
   * 읽기만 하고, 사용자는 소제목마다 덧붙일 글을 적거나 새 소제목을 만듭니다. 사용자 글은
   * 아래 표시 사이에 저장되고, 브릿지도 기본 지침이 그대로인지 다시 확인합니다.
   */
  const USER_OPEN = "<!-- 사용자 추가 -->";
  const USER_CLOSE = "<!-- /사용자 추가 -->";
  const SECTION_OPEN = "<!-- 사용자 소제목 -->";
  const SECTION_CLOSE = "<!-- /사용자 소제목 -->";
  const GUIDE_LABELS = {
    "GUIDE.md": "공통 지침 (모든 AI)",
    "CLAUDE.md": "Claude 안내",
    "AGENTS.md": "Codex 안내",
    "GEMINI.md": "Gemini 안내",
  };

  /** 파일 이름 → { saved: 폴더의 글, model: 화면에서 고치는 중인 모양 } */
  const guides = new Map();
  let guideName = null;
  /** 보낸 저장 요청. 저장됐다는 답이 오면 그 글이 "저장된 글" 이 됩니다. */
  let guideSaving = null;

  function escapeRe(text) {
    return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  /** md 글 → { sections: [{ title, base, user }], custom: [{ title, body }] } */
  function parseGuide(text) {
    const custom = [];
    const sectionRe = new RegExp(escapeRe(SECTION_OPEN) + "([\\s\\S]*?)" + escapeRe(SECTION_CLOSE), "g");
    let rest = String(text).replace(sectionRe, (_, inner) => {
      const lines = inner.replace(/^\s*\n/, "").split("\n");
      const head = lines[0] && lines[0].startsWith("## ") ? lines.shift().slice(3).trim() : "";
      custom.push({ title: head, body: lines.join("\n").trim() });
      return "";
    });
    // 코드 블록 안의 ## 은 소제목이 아닙니다.
    const parts = [];
    let current = { heading: null, lines: [] };
    let fence = false;
    for (const line of rest.split("\n")) {
      if (/^\s*(```|~~~)/.test(line)) fence = !fence;
      if (!fence && /^## /.test(line)) {
        parts.push(current);
        current = { heading: line, lines: [] };
      } else {
        current.lines.push(line);
      }
    }
    parts.push(current);
    const userRe = new RegExp("\\n*" + escapeRe(USER_OPEN) + "\\n?([\\s\\S]*?)\\n?" + escapeRe(USER_CLOSE) + "\\n*", "g");
    const sections = [];
    for (const part of parts) {
      let body = part.lines.join("\n");
      let user = "";
      body = body.replace(userRe, (_, inner) => {
        user += (user ? "\n" : "") + inner.trim();
        return "\n\n";
      });
      if (part.heading === null && !body.trim() && !user) continue;
      const first = (body.match(/^# (.+)$/m) || [])[1];
      sections.push({
        heading: part.heading,
        title: part.heading ? part.heading.slice(3).trim() : first || "머리말",
        base: body.replace(/\s+$/, ""),
        user,
      });
    }
    return { sections, custom };
  }

  /** 화면 모양 → md 글. 기본 지침 글은 받은 그대로 둡니다. */
  function buildGuide(model) {
    const out = [];
    for (const section of model.sections) {
      let chunk = (section.heading ? section.heading + "\n" : "") + section.base;
      const user = section.user.trim();
      if (user) chunk += `\n\n${USER_OPEN}\n${user}\n${USER_CLOSE}`;
      out.push(chunk.replace(/^\n+/, section.heading ? "" : ""));
    }
    for (const extra of model.custom) {
      const title = extra.title.trim() || "내 지침";
      out.push(`${SECTION_OPEN}\n## ${title}\n\n${extra.body.trim()}\n${SECTION_CLOSE}`);
    }
    return out.join("\n\n").replace(/\n{3,}/g, "\n\n") + "\n";
  }

  function guideHint(text, bad) {
    const hint = $("guide-hint");
    if (text) hint.textContent = text;
    hint.classList.toggle("bad", Boolean(bad));
  }

  /** 글자 수만큼 늘어나는 입력 칸 */
  function growArea(area) {
    area.style.height = "auto";
    area.style.height = `${Math.max(area.scrollHeight, 64)}px`;
  }

  function guideArea(value, placeholder, onInput) {
    const area = el("textarea", { className: "guide-input", value, placeholder, spellcheck: false });
    area.addEventListener("input", () => {
      onInput(area.value);
      growArea(area);
    });
    requestAnimationFrame(() => growArea(area));
    return area;
  }

  function renderGuidePage() {
    const files = $("guide-files");
    files.replaceChildren();
    for (const [name, entry] of guides) {
      const dirty = buildGuide(entry.model) !== buildGuide(parseGuide(entry.saved));
      const tab = el("button", {
        type: "button",
        className: "guide-file" + (name === guideName ? " is-active" : ""),
      }, [
        el("b", { textContent: name }),
        el("span", { textContent: (GUIDE_LABELS[name] || "") + (dirty ? " · 저장 안 함" : "") }),
      ]);
      tab.addEventListener("click", () => {
        guideName = name;
        renderGuidePage();
      });
      files.append(tab);
    }
    const box = $("guide-sections");
    box.replaceChildren();
    const entry = guides.get(guideName);
    if (!entry) {
      box.append(el("p", { className: "hint", textContent: "이 폴더에 지침 파일이 없습니다." }));
      return;
    }
    for (const section of entry.model.sections) {
      const base = el("div", { className: "guide-base md" });
      renderMarkdown(base, section.heading ? section.base : section.base.replace(/^# .+\n?/m, ""));
      box.append(
        el("article", { className: "guide-card" }, [
          el("h2", { textContent: section.title }),
          el("p", { className: "guide-label", textContent: "기본 지침 · 바꿀 수 없음" }),
          base,
          el("p", { className: "guide-label user", textContent: "덧붙일 내용" }),
          guideArea(section.user, "이 소제목에 덧붙일 지침을 적으세요. 예: 답은 표로 정리한다.", (v) => {
            section.user = v;
            markGuideDirty();
          }),
        ])
      );
    }
    entry.model.custom.forEach((extra, index) => {
      const title = el("input", { className: "guide-title-input", value: extra.title, placeholder: "새 소제목 이름" });
      title.addEventListener("input", () => {
        extra.title = title.value;
        markGuideDirty();
      });
      const remove = el("button", { type: "button", className: "btn small", textContent: "이 소제목 지우기" });
      remove.addEventListener("click", () => {
        entry.model.custom.splice(index, 1);
        renderGuidePage();
      });
      box.append(
        el("article", { className: "guide-card custom" }, [
          el("div", { className: "guide-card-head" }, [title, remove]),
          el("p", { className: "guide-label user", textContent: "내가 만든 소제목 · 자유롭게 고칠 수 있음" }),
          guideArea(extra.body, "이 소제목의 지침을 적으세요.", (v) => {
            extra.body = v;
            markGuideDirty();
          }),
        ])
      );
    });
  }

  /** 파일 탭의 "저장 안 함" 표시만 새로 그립니다 (입력 칸은 그대로). */
  function markGuideDirty() {
    const tabs = $("guide-files").querySelectorAll(".guide-file");
    let i = 0;
    for (const [name, entry] of guides) {
      const dirty = buildGuide(entry.model) !== buildGuide(parseGuide(entry.saved));
      const label = tabs[i] && tabs[i].querySelector("span");
      if (label) label.textContent = (GUIDE_LABELS[name] || "") + (dirty ? " · 저장 안 함" : "");
      i += 1;
    }
  }

  function renderGuides(files) {
    for (const file of files) {
      const old = guides.get(file.path);
      const keepDraft = old && buildGuide(old.model) !== buildGuide(parseGuide(old.saved));
      guides.set(file.path, { saved: file.text, model: keepDraft ? old.model : parseGuide(file.text) });
    }
    if (!guides.has(guideName)) guideName = files.length ? files[0].path : null;
    renderGuidePage();
  }

  function guideDirty() {
    for (const entry of guides.values()) {
      if (buildGuide(entry.model) !== buildGuide(parseGuide(entry.saved))) return true;
    }
    return false;
  }

  function openGuidePage() {
    document.body.classList.add("guide-mode");
    $("guide-page").hidden = false;
    $("guide-open").classList.add("is-active");
    send({ t: "guides" });
  }

  function closeGuidePage() {
    document.body.classList.remove("guide-mode");
    $("guide-page").hidden = true;
    $("guide-open").classList.remove("is-active");
  }

  $("guide-open").addEventListener("click", () => {
    if ($("guide-page").hidden) openGuidePage();
    else $("guide-back").click();
  });
  $("guide-back").addEventListener("click", async () => {
    if (guideDirty() && !(await ask("저장하지 않은 지침이 있습니다. 저장하지 않고 대화로 돌아갈까요?"))) return;
    for (const entry of guides.values()) entry.model = parseGuide(entry.saved);
    closeGuidePage();
  });
  $("guide-add").addEventListener("click", () => {
    const entry = guides.get(guideName);
    if (!entry) return;
    entry.model.custom.push({ title: "", body: "" });
    renderGuidePage();
    const inputs = document.querySelectorAll("#guide-sections .guide-title-input");
    if (inputs.length) inputs[inputs.length - 1].focus();
  });
  $("guide-reset").addEventListener("click", () => {
    const entry = guides.get(guideName);
    if (!entry) return;
    entry.model = parseGuide(entry.saved);
    renderGuidePage();
    guideHint("저장된 내용으로 되돌렸습니다.");
  });
  $("guide-save").addEventListener("click", () => {
    const entry = guides.get(guideName);
    if (!entry) return;
    guideSaving = { path: guideName, text: buildGuide(entry.model) };
    send({ t: "guide_save", path: guideName, text: guideSaving.text });
    guideHint("저장하는 중…");
  });

  // ------------------------------------------- 모델 고르기  // ------------------------------------------- 모델 고르기 (2026-12-06)

  /*
   * AI 가 고를 수 있는 모델 · 생각 수준을 알려 주면(ACP 세션 설정) 위쪽에
   * 고르기 상자로 보여 줍니다. 알려 주지 않는 AI 면 아무것도 보이지 않습니다.
   */
  function renderConfig(options) {
    const box = $("config");
    box.replaceChildren();
    for (const option of options) {
      const select = el("select", { title: option.name });
      select.setAttribute("aria-label", option.name);
      let groupNode = null;
      let groupName = null;
      for (const choice of option.choices || []) {
        const node = el("option", { value: choice.value, textContent: choice.name });
        if (choice.value === option.current) node.selected = true;
        if (choice.group) {
          if (choice.group !== groupName) {
            groupName = choice.group;
            groupNode = el("optgroup");
            groupNode.label = choice.group;
            select.append(groupNode);
          }
          groupNode.append(node);
        } else {
          select.append(node);
        }
      }
      select.addEventListener("change", () => {
        select.disabled = true;
        send({ t: "config_set", configId: option.id, value: select.value });
      });
      box.append(select);
    }
    box.hidden = !options.length;
  }

  // ------------------------------------------------------------ SESSION.md

  function renderSession(text) {
    const box = $("session");
    box.replaceChildren();
    if (text === null || text === undefined) {
      box.append(el("p", { className: "hint", textContent: "작업 폴더에 SESSION.md 가 아직 없습니다." }));
      return;
    }
    let found = 0;
    for (const name of ["목표", "결정", "진행 상황", "다음 할 일"]) {
      const match = text.match(
        new RegExp("^## " + name + "\\s*$([\\s\\S]*?)(?=^## |\\s*$(?![\\s\\S]))", "m")
      );
      if (!match) continue;
      found += 1;
      box.append(
        el("h4", { textContent: name }),
        el("p", { textContent: match[1].trim() || "-" })
      );
    }
    if (!found) box.append(el("p", { textContent: text.slice(0, 1200) }));
    $("updated").textContent = new Date().toLocaleTimeString("ko-KR");
  }

  // ------------------------------------------------------------ 연결·터미널

  function send(message) {
    if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message));
  }
  function setStatus(text, kind) {
    $("status").textContent = text;
    $("status").className = "tag" + (kind ? " " + kind : "");
  }
  function resize() {
    if (!fit || !term) return;
    try {
      fit.fit();
      send({ t: "r", c: term.cols, r: term.rows });
    } catch (_) {}
  }

  function showPanel(name) {
    for (const tab of document.querySelectorAll("[data-panel]")) {
      tab.classList.toggle("is-active", tab.dataset.panel === name);
    }
    $("panel-chat").classList.toggle("is-active", name === "chat");
    $("panel-term").classList.toggle("is-active", name === "term");
    $("panel-view").classList.toggle("is-active", name === "view");
    if (name === "term") {
      resize();
      term && term.focus();
    } else if (name === "chat") {
      $("input").focus();
    }
  }

  function setConnected(on) {
    connected = on;
    $("reconnect").hidden = on;
    for (const button of document.querySelectorAll("[data-send]")) button.disabled = !on;
    for (const button of document.querySelectorAll("[data-switch]")) button.disabled = !on || busy;
    $("save").disabled = !on || busy || !who;
    if (!on) setWho(null);
  }

  function connect() {
    /*
     * 이미 열려 있는 소켓이 있으면 먼저 닫습니다. 안 닫고 또 붙으면 브릿지가
     * "동시에 하나만" 규칙으로 새 소켓을 거절하고, 그 거절이 멀쩡히 붙어 있는
     * 연결의 상태 표시까지 "자리 기다리는 중" 으로 망칩니다.
     */
    if (socket && socket.readyState !== WebSocket.CLOSED) {
      const old = socket;
      old.onclose = null;
      old.onmessage = null;
      old.onerror = null;
      try {
        old.close();
      } catch (_) {}
      socket = null;
    }

    term =
      term ||
      new Terminal({
        cursorBlink: true,
        fontSize: 13,
        fontFamily: '"JetBrains Mono", Consolas, "D2Coding", monospace',
        theme: { background: "#15191c", foreground: "#f2f5f6", cursor: "#10b981" },
        scrollback: 2000,
      });
    if (!fit && window.FitAddon) {
      fit = new window.FitAddon.FitAddon();
      term.loadAddon(fit);
    }
    if (!term.element) {
      term.open($("term"));
      term.onData((d) => send({ t: "i", d }));
      window.addEventListener("resize", resize);
    }

    setStatus("연결 중…");
    socket = new WebSocket(
      `ws://127.0.0.1:${PORT}?token=${encodeURIComponent(TOKEN)}&cols=${term.cols}&rows=${term.rows}`
    );
    socket.onopen = () => resize();
    socket.onmessage = (event) => {
      const data = typeof event.data === "string" ? event.data : "";
      if (data.startsWith("{")) {
        let control = null;
        try {
          control = JSON.parse(data);
        } catch (_) {}
        if (control && control.t === "hello") {
          /*
           * 화면은 사이트에서 바로 바뀌고 브릿지는 사용자가 받은 폴더에 있습니다.
           * 그래서 둘의 버전이 어긋날 수 있습니다. 브릿지가 너무 오래됐으면 새
           * 폴더를 받으라고 알립니다 (U-1 7번).
           */
          const spoken = Number(control.protocolVersion || 0);
          showUpdate(spoken, control.cwd || "");
          if (spoken < NEEDS_PROTOCOL) {
            leaving = true;
            clearTimeout(retryTimer);
            setStatus("폴더가 오래됐습니다", "bad");
            showGate(
              true,
              "폴더가 오래됐습니다. 아래 명령으로 연결 프로그램만 업데이트하면 이 폴더를 그대로 쓸 수 있습니다.",
              true
            );
            try {
              socket.close(1000, "old bridge");
            } catch (_) {}
            return;
          }
          bridgeProtocol = spoken;
          $("lib-tabs").hidden = !hasLibrary();
          if (!hasLibrary()) showLib("convos");
          for (const tab of document.querySelectorAll(".side-lib")) tab.hidden = !hasLibrary();
          $("guide-open").hidden = !hasGuides();
          if (!hasGuides()) closeGuidePage();
          if (!hasLibrary() && (sideName === "artifacts" || sideName === "refs")) {
            sideTab("preview");
          }
          setStatus(control.mode === "pty" ? "연결됨" : "연결됨 · 파이프 모드", "ok");
          $("cwd").textContent = control.cwd || "-";
          $("cwd").title = control.cwd || "";
          if (control.geminiCmd) {
            GEMINI_CMD = control.geminiCmd;
            $("term-gemini").dataset.send = GEMINI_CMD;
            $("term-gemini").textContent = GEMINI_CMD.split(" ")[0];
          }
          waitingTurns = 0;
          toldBridgeOff = false;
          everConnected = true;
          showGate(false);
          setConnected(true);
          send({ t: "ls" });
          send({ t: "chats" });
          // 뒤로 가기·새로 고침으로 돌아왔으면 보던 대화를 그대로 되살립니다.
          const back = lastChat();
          if (back) send({ t: "chat_open", id: back });
          if (control.mode !== "pty") {
            term.writeln(
              "\x1b[33m[알림] node-pty 없이 실행 중입니다. 색상과 Y/N 프롬프트가 제한됩니다.\x1b[0m"
            );
          }
          return;
        }
        if (control && control.t === "session") return renderSession(control.text);
        if (control && control.t === "acp") return onAcp(control);
      }
      term.write(data);
    };
    socket.onclose = (event) => {
      setConnected(false);
      if (leaving) return;
      clearTimeout(retryTimer);

      /*
       * 왜 끊겼는지에 따라 다르게 대합니다. 무턱대고 계속 다시 붙으면, 코드가 틀린
       * 창이 브릿지를 끝없이 두드립니다.
       *  - 코드가 틀림  : 다시 해도 소용없다. 멈추고 새 코드를 받으라고 알린다.
       *  - 자리가 찼음  : 앞 창이 곧 닫힐 수 있다. 몇 번만 짧게 기다려 본다.
       *  - 브릿지 꺼짐  : 사용자가 start.cmd 를 켜면 이어져야 하므로 계속 기다린다.
       */
      const reason = (event && event.reason) || "";
      if (event && event.code === 1008 && /token/i.test(reason)) {
        setStatus("연결 코드가 맞지 않습니다", "bad");
        remember(TOKEN_KEY, null);
        showGate(true, "연결 코드가 맞지 않습니다. 브릿지 창에 뜬 6자리를 다시 확인해 주세요.", true);
        return;
      }
      /*
       * 브릿지가 이 사이트를 허용 출처로 모르는 경우입니다. 받은 폴더가 다른
       * 주소로 만들어졌을 때 생깁니다. 다시 붙어도 달라지지 않으므로 멈춥니다.
       */
      if (event && event.code === 1008 && /origin/i.test(reason)) {
        setStatus("이 사이트에서는 연결할 수 없습니다", "bad");
        showGate(
          true,
          "받은 폴더가 다른 주소용으로 만들어졌습니다. 이 사이트에서 폴더를 다시 받아 주세요.",
          true
        );
        return;
      }
      if (event && event.code === 1008) {
        waitingTurns += 1;
        if (waitingTurns > 6) {
          setStatus("다른 창이 연결 중", "bad");
          notice("이 PC의 다른 창이 브릿지를 쓰고 있습니다. 그 창을 닫고 [다시 연결] 을 눌러 주세요.", true);
          return;
        }
        setStatus("연결 자리 기다리는 중…", "bad");
        retryTimer = setTimeout(connect, 1500);
        return;
      }
      /*
       * 브릿지가 안 떠 있거나, 크롬이 "로컬 네트워크 접근" 을 아직 막고 있는
       * 경우입니다. 둘을 구별할 방법이 브라우저 쪽에 없어서 두 안내를 함께 둡니다.
       * 사용자가 start.cmd 를 켜면 이어져야 하므로 5초마다 계속 기다립니다 (U-1 2번).
       */
      setStatus("브릿지 꺼짐 · 다시 연결 중…", "bad");
      const offText =
        "내 PC 브릿지가 꺼져 있습니다. 폴더의 start.cmd 를 실행해 주세요. " +
        "실행했는데도 안 되면 브라우저가 묻는 '로컬 네트워크 접근' 을 허용해 주세요 " +
        "(주소창 왼쪽 자물쇠 → 사이트 설정).";
      // 아직 한 번도 못 붙었으면 입구에서 안내하고, 붙은 뒤였으면 대화를 가리지 않습니다.
      if (everConnected) {
        if (!toldBridgeOff) notice(offText, true);
        toldBridgeOff = true;
      } else {
        showGate(true, offText, true);
      }
      retryTimer = setTimeout(connect, 5000);
    };
    socket.onerror = () => setStatus("연결 실패", "bad");
  }

  // ------------------------------------------------------------------ 배선

  function submit() {
    const text = $("input").value;
    if (!text.trim() || busy || !who) return;
    const files = [...attached.keys()];
    $("input").value = "";
    $("input").style.height = "";
    for (const node of attached.values()) dropChip(node);
    attached.clear();
    send({ t: "chat", d: text, attachments: files });
  }

  // 채팅 화면 어디에 놓아도 받습니다. 브라우저가 파일을 그냥 여는 것을 막습니다.
  let dragDepth = 0;
  const chatPanel = $("panel-chat");
  const hasFiles = (event) =>
    [...((event.dataTransfer && event.dataTransfer.types) || [])].includes("Files");

  chatPanel.addEventListener("dragenter", (event) => {
    if (!hasFiles(event) || !who) return;
    event.preventDefault();
    dragDepth += 1;
    $("drop").hidden = false;
  });
  chatPanel.addEventListener("dragover", (event) => {
    if (hasFiles(event) && who) event.preventDefault();
  });
  chatPanel.addEventListener("dragleave", () => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (!dragDepth) $("drop").hidden = true;
  });
  chatPanel.addEventListener("drop", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    dragDepth = 0;
    $("drop").hidden = true;
    if (!who) return notice("먼저 AI 를 고르세요.", true);
    takeFiles(event.dataTransfer.files);
  });
  // 창 밖으로 벗어난 파일을 브라우저가 열어 버리지 않게 합니다.
  for (const name of ["dragover", "drop"]) {
    window.addEventListener(name, (event) => {
      if (hasFiles(event) && !chatPanel.contains(event.target)) event.preventDefault();
    });
  }

  // -------------------------------------------------- 패널 크기·접기·탭

  /*
   * 오른쪽 패널은 처음엔 닫혀 있다. 대화를 넓게 읽는 것이 기본이고, 파일을 볼 때만
   * 연다. 연 상태는 브라우저에 기억해 둔다 (저장이 막힌 환경이면 닫힌 채로 시작).
   */
  const PANEL_KEY = "acp:panel";

  function rememberPanel(open) {
    try {
      localStorage.setItem(PANEL_KEY, open ? "open" : "closed");
    } catch (_) {
      /* 시크릿 모드 등 */
    }
  }
  function panelWasOpen() {
    try {
      return localStorage.getItem(PANEL_KEY) === "open";
    } catch (_) {
      return false;
    }
  }

  function unfold(remember = true) {
    $("layout").classList.remove("folded");
    $("unfold").hidden = true;
    if (remember) rememberPanel(true);
  }
  function fold(remember = true) {
    $("layout").classList.add("folded");
    $("unfold").hidden = false;
    if (remember) rememberPanel(false);
    resize();
  }

  for (const tab of document.querySelectorAll("[data-side]")) {
    tab.addEventListener("click", () => sideTab(tab.dataset.side));
  }
  $("fold").addEventListener("click", fold);
  $("unfold").addEventListener("click", () => {
    unfold();
    resize();
  });
  $("refresh").addEventListener("click", () => send({ t: "ls" }));

  // 가운데 손잡이를 끌어 패널 너비를 바꿉니다.
  /*
   * 2026-12-06: 미리보기에 PDF · HTML(iframe)이 떠 있으면 마우스가 그 위로 들어갈 때
   * 이 페이지가 마우스를 놓친다. 그래서 손을 떼도 끌기가 안 끝나고 버벅였다.
   *  - 포인터를 손잡이에 붙잡아(setPointerCapture) 어디서 떼도 끝나게 하고,
   *  - 끄는 동안 iframe 이 마우스를 받지 않게 하고(body.resizing),
   *  - 너비는 한 화면에 한 번만 바꾼다(requestAnimationFrame).
   */
  let dragging = false;
  let dragX = 0;
  let dragFrame = 0;
  function applyDrag() {
    dragFrame = 0;
    const width = Math.min(Math.max(window.innerWidth - dragX - 24, 280), 760);
    document.documentElement.style.setProperty("--side-w", `${width}px`);
  }
  function endDrag() {
    if (!dragging) return;
    dragging = false;
    document.body.classList.remove("resizing");
    $("grip").classList.remove("dragging");
    resize();
  }
  $("grip").addEventListener("pointerdown", (event) => {
    dragging = true;
    dragX = event.clientX;
    try {
      $("grip").setPointerCapture(event.pointerId);
    } catch (_) {}
    document.body.classList.add("resizing");
    $("grip").classList.add("dragging");
    event.preventDefault();
  });
  $("grip").addEventListener("pointermove", (event) => {
    if (!dragging) return;
    dragX = event.clientX;
    if (!dragFrame) dragFrame = requestAnimationFrame(applyDrag);
  });
  $("grip").addEventListener("pointerup", endDrag);
  $("grip").addEventListener("pointercancel", endDrag);
  $("grip").addEventListener("lostpointercapture", endDrag);
  window.addEventListener("blur", endDrag);

  $("attach").addEventListener("click", () => $("file").click());
  $("file").addEventListener("change", (event) => {
    takeFiles(event.target.files);
    event.target.value = "";
  });

  for (const tab of document.querySelectorAll("[data-panel]")) {
    tab.addEventListener("click", () => showPanel(tab.dataset.panel));
  }
  for (const button of document.querySelectorAll("[data-switch]")) {
    button.addEventListener("click", () => {
      showPanel("chat");
      send({ t: "switch", tool: button.dataset.switch });
    });
  }
  for (const button of document.querySelectorAll("[data-send]")) {
    button.addEventListener("click", () => {
      send({ t: "i", d: button.dataset.send + "\r" });
      term && term.focus();
    });
  }
  $("save").addEventListener("click", () => {
    $("save").disabled = true;
    $("save").textContent = "저장 중…";
    send({ t: "save" });
  });
  $("send").addEventListener("click", submit);
  $("stop").addEventListener("click", () => send({ t: "stop" }));
  $("input").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  });
  $("input").addEventListener("input", (event) => {
    const box = event.target;
    box.style.height = "";
    box.style.height = Math.min(box.scrollHeight, 180) + "px";
  });
  $("reconnect").addEventListener("click", () => {
    clearTimeout(retryTimer);
    waitingTurns = 0;
    connect();
  });


  // ------------------------------------------------- 최근 대화 목록 (X-4)

  /** 마지막으로 보던 대화. 새로 고침하면 이걸 다시 엽니다. */
  const LAST_CHAT_KEY = "acp:lastChat";
  /** 지금 열려 있는 대화 ID. */
  let chatId = null;
  /** 열려 있는 점3개 메뉴. */
  let openMenu = null;

  function rememberChat(id) {
    try {
      if (id) localStorage.setItem(LAST_CHAT_KEY, id);
      else localStorage.removeItem(LAST_CHAT_KEY);
    } catch (_) {
      /* 시크릿 모드 등 */
    }
  }
  function lastChat() {
    try {
      return localStorage.getItem(LAST_CHAT_KEY);
    } catch (_) {
      return null;
    }
  }

  function closeMenu() {
    if (openMenu) openMenu.remove();
    openMenu = null;
  }

  /** 화면 안의 작은 확인 상자. 브라우저 기본 confirm() 을 쓰지 않습니다. */
  function ask(text) {
    return new Promise((resolve) => {
      $("ask-text").textContent = text;
      $("ask").hidden = false;
      const done = (answer) => {
        $("ask").hidden = true;
        $("ask-yes").onclick = null;
        $("ask-no").onclick = null;
        resolve(answer);
      };
      $("ask-yes").onclick = () => done(true);
      $("ask-no").onclick = () => done(false);
    });
  }

  function when(iso) {
    if (!iso) return "";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    const today = new Date();
    const sameDay = date.toDateString() === today.toDateString();
    return sameDay
      ? date.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit" })
      : date.toLocaleDateString("ko-KR", { month: "numeric", day: "numeric" });
  }

  function renderChats(items, activeId) {
    chatId = activeId || chatId;
    /*
     * 대화는 첫 질문을 보낼 때 브릿지가 만듭니다. 그때 오는 것이 이 목록뿐이라,
     * 여기서 적어 두지 않으면 새로 고침·뒤로 가기로 돌아왔을 때 어느 대화를
     * 되살릴지 알 수 없습니다. 대화가 사라졌던 까닭입니다 (2026-12-04).
     */
    if (chatId) rememberChat(chatId);
    const list = $("convo-list");
    list.replaceChildren();
    $("convo-empty").hidden = items.length > 0;

    for (const item of items) {
      const row = el("li");
      const button = el("button", {
        type: "button",
        className: "convo-item" + (item.id === chatId ? " is-active" : ""),
      }, [
        el("span", { className: "t", textContent: item.title || "새 대화" }),
        el("span", {
          className: "m",
          textContent: [when(item.last), item.lastAi || ""].filter(Boolean).join(" · "),
        }),
      ]);
      button.dataset.id = item.id;
      button.addEventListener("click", () => openChat(item.id));

      const more = el("button", { type: "button", className: "convo-more", title: "더 보기", textContent: "⋯" });
      more.addEventListener("click", (event) => {
        event.stopPropagation();
        const wasOpen = openMenu && openMenu.dataset.for === item.id;
        closeMenu();
        if (wasOpen) return;
        const menu = el("div", { className: "convo-menu" });
        menu.dataset.for = item.id;
        const rename = el("button", { type: "button", textContent: "이름 바꾸기" });
        rename.addEventListener("click", (e) => {
          e.stopPropagation();
          closeMenu();
          startRename(row, item);
        });
        const remove = el("button", { type: "button", className: "danger", textContent: "삭제" });
        remove.addEventListener("click", async (e) => {
          e.stopPropagation();
          closeMenu();
          const yes = await ask(`"${item.title || "새 대화"}" 대화를 지울까요? 되돌릴 수 없습니다.`);
          if (yes) send({ t: "chat_delete", id: item.id });
        });
        menu.append(rename, remove);
        row.append(menu);
        openMenu = menu;
      });

      row.append(button, more);
      list.append(row);
    }
  }

  function startRename(row, item) {
    const input = el("input", { className: "convo-rename", value: item.title || "" });
    let settled = false;
    const finish = (save) => {
      if (settled) return;
      settled = true;
      const value = input.value;
      // 어느 쪽이든 목록을 다시 받아 그립니다. 그리면 입력칸은 사라집니다.
      if (save && value.trim()) send({ t: "chat_rename", id: item.id, title: value });
      else send({ t: "chats" });
    };
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") finish(true);
      if (event.key === "Escape") finish(false);
    });
    input.addEventListener("blur", () => finish(true));
    row.replaceChildren(input);
    input.focus();
    input.select();
  }

  /** 대화를 불러오다 답이 없을 때 알리는 타이머 (A-5). */
  let openTimer = null;

  function openChat(id) {
    if (!id) return;
    rememberChat(id);
    /*
     * 2026-12-05 (A-5): 목록을 눌러도 아무 변화가 없어 보였다. 누른 순간 선택
     * 표시를 옮기고 "불러오는 중…" 을 띄운다. 브릿지가 5초 안에 답하지 않으면
     * 왜 그런지 한 줄로 알린다.
     */
    for (const item of document.querySelectorAll("#convo-list .convo-item")) {
      item.classList.toggle("is-active", item.dataset.id === id);
    }
    $("msgs").replaceChildren(el("p", { className: "hint", textContent: "불러오는 중…" }));
    clearTimeout(openTimer);
    openTimer = setTimeout(() => {
      notice("대화를 불러오지 못했습니다. 브릿지(start.cmd) 창이 켜져 있는지, 폴더가 최신인지 확인해 주세요.", true);
    }, 5000);
    send({ t: "chat_open", id });
  }

  /** 저장해 둔 메시지를 화면에 다시 그립니다. */
  function replay(messages) {
    $("msgs").replaceChildren();
    streaming = null; // 화면을 비우므로 그릴 말풍선도 없다
    toolRun = null;
    planBox = null;
    if (!messages.length) {
      notice("새 대화입니다. 위에서 AI 를 고르고 말을 걸어 보세요.");
      return;
    }
    for (const item of messages) {
      if (item.role === "me") {
        const lines = [el("p", { textContent: item.text || "" })];
        for (const file of item.files || []) {
          lines.push(el("p", { className: "sent-file", textContent: `📎 ${String(file).split("/").pop()}` }));
        }
        $("msgs").append(el("div", { className: "bubble me" }, lines));
        continue;
      }
      // 저장된 도구 요약은 한 줄로만 되살립니다 (펼칠 내용은 남기지 않습니다).
      if (item.tools && item.tools.total) {
        const label = `작업 ${item.tools.total}개 완료`;
        const parts = [el("span", { className: "caret", textContent: "▸" }), el("span", { textContent: label })];
        if (item.tools.failed) parts.push(el("span", { className: "fail", textContent: `실패 ${item.tools.failed}` }));
        const line = el("span", { className: "tool-line" }, parts);
        $("msgs").append(el("div", { className: "tools" }, [line]));
      }
      const bubble = el("div", { className: "bubble ai" });
      if (item.ai) bubble.append(el("span", { className: "by", textContent: item.ai }));
      const body = el("div");
      renderMarkdown(body, item.text || "");
      bubble.append(body);
      $("msgs").append(bubble);
      // 기록에는 경로 문자열로 남는다. 그대로 넘기면 카드에 이름이 비어 보였다.
      for (const art of item.artifacts || []) {
        $("msgs").append(artifactCard(typeof art === "string" ? { path: art } : art));
      }
    }
    toBottom();
  }

  /** 결과물 카드 한 줄 (X-2). 누르면 패널에 엽니다. */
  function artifactCard(art) {
    const open = el("button", { type: "button", className: "open", textContent: "열기" });
    open.addEventListener("click", () => send({ t: "open", path: art.path }));
    return el("div", { className: "artifact" }, [
      el("span", { textContent: "📄" }),
      el("span", { className: "nm", textContent: art.path }),
      open,
    ]);
  }

  $("new-convo").addEventListener("click", () => {
    rememberChat(null);
    send({ t: "chat_new" });
  });
  document.addEventListener("click", closeMenu);

  // ------------------------------------------------- 따라가기·왼쪽 목록 (X-3)

  /*
   * 맨 아래에 있을 때만 새 글을 따라간다. 위로 올려 읽는 중이면 "↓ 새 메시지" 를
   * 띄우고 가만히 둔다. 다시 맨 아래로 내려오면 버튼을 숨긴다.
   */
  $("msgs").addEventListener("scroll", () => {
    if (atBottom()) $("jump").hidden = true;
  });
  $("jump").addEventListener("click", toBottom);

  /* 왼쪽 "최근 대화" 목록을 접었는지도 기억한다. 기본은 펼침 (X-4). */
  const CONVOS_KEY = "acp:convos";

  function showConvos(open, remember = true) {
    $("layout").classList.toggle("no-convos", !open);
    if (remember) {
      try {
        localStorage.setItem(CONVOS_KEY, open ? "open" : "closed");
      } catch (_) {
        /* 시크릿 모드 등 */
      }
    }
    resize();
  }
  function convosWereOpen() {
    try {
      return localStorage.getItem(CONVOS_KEY) !== "closed";
    } catch (_) {
      return true;
    }
  }
  $("toggle-convos").addEventListener("click", () => {
    showConvos($("layout").classList.contains("no-convos"));
  });

  /*
   * 페이지를 떠날 때 소켓을 분명히 닫습니다. 닫지 않으면 브릿지 쪽 자리가 한동안
   * 비지 않아, 새로 고침한 사용자가 "이미 연결된 창이 있어" 거절당합니다.
   */
  window.addEventListener("pagehide", () => {
    leaving = true;
    clearTimeout(retryTimer);
    try {
      if (socket) socket.close(1000, "page left");
    } catch (_) {}
  });

  // ------------------------------------------------- 연결 입구 (U-1)

  function gateMessage(text, bad) {
    const node = $("gate-msg");
    node.textContent = text || "";
    node.hidden = !text;
    node.classList.toggle("bad", Boolean(bad));
  }

  /**
   * 연결 코드를 받는 첫 화면을 보이거나 숨깁니다.
   *
   * 이미 보이고 있으면 안내 글만 바꿉니다. 5초마다 다시 붙어 보는 동안 사용자가
   * 넣고 있던 값이 지워지거나 글자 입력 위치가 튀면 안 되기 때문입니다.
   */
  function showGate(on, message, bad) {
    const already = !$("gate").hidden;
    $("gate").hidden = !on;
    document.body.classList.toggle("gated", on);
    if (!on) return;
    gateMessage(message, bad);
    if (already) return;
    $("gate-token").value = TOKEN;
    $("gate-port").value = PORT;
    $("gate-token").focus();
  }

  function submitGate() {
    const token = $("gate-token").value.trim().toLowerCase();
    const port = $("gate-port").value.trim();
    if (!/^[0-9a-f]{6}$/.test(token)) {
      gateMessage("연결 코드는 브릿지 창에 뜬 6자리입니다 (숫자와 a~f).", true);
      return;
    }
    if (!/^[0-9]{2,5}$/.test(port)) {
      gateMessage("포트는 숫자입니다. 기본값은 18888 입니다.", true);
      return;
    }
    TOKEN = token;
    PORT = port;
    remember(TOKEN_KEY, token);
    remember(PORT_KEY, port);
    gateMessage("");
    leaving = false;
    waitingTurns = 0;
    clearTimeout(retryTimer);
    $("gate").hidden = true;
    document.body.classList.remove("gated");
    connect();
  }

  $("gate-connect").addEventListener("click", submitGate);
  for (const id of ["gate-token", "gate-port"]) {
    $(id).addEventListener("keydown", (event) => {
      if (event.key === "Enter") submitGate();
    });
  }

  readConnectInfo();
  $("term-gemini").textContent = GEMINI_CMD.split(" ")[0];
  showConvos(convosWereOpen(), false);
  if (panelWasOpen()) unfold(false);
  else fold(false);
  setConnected(false);
  if (TOKEN) connect();
  else showGate(true);
})();

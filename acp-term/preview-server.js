/*
 * 결과물 HTML 미리보기 전용 서버 (A-3, 2026-12-05).
 *
 * 실제로 난 일: AI 가 만든 HTML(95KB)이 미리보기에서 디자인이 다 빠진 채 보였다.
 * 같은 파일을 크롬에서 직접 열면 정상이었다.
 *
 * 원인: 미리보기는 `<iframe srcdoc>` 였다. srcdoc 문서는 **부모 페이지(워크스페이스)의
 * CSP 를 그대로 물려받는다.** 워크스페이스 CSP 는 `script-src` 를 우리 파일로만 묶어
 * 두었으므로, 결과물 안의 인라인 스크립트(메뉴 · 진행 표시 · 테마 등)가 돌지 않았고,
 * 글꼴도 막혔다. 결과물을 고칠 수는 없으니, 결과물이 **워크스페이스와 다른 출처**에서
 * 자기 CSP 로 돌게 한다.
 *
 * 그래서 브릿지 포트 + 1 (기본 18889)에 작은 HTTP 서버를 따로 둔다.
 *
 *   http://127.0.0.1:18889/p/<미리보기 표>/<작업 폴더 기준 경로>
 *
 * 지키는 것:
 *  - **연결 코드를 쓰지 않는다.** 미리보기 표는 파일마다 따로 뽑는 무작위 값이고 10분 뒤
 *    사라진다. iframe 안 스크립트가 이 값을 읽어도 할 수 있는 일은 "그 HTML 과 같은 폴더
 *    아래의 파일 읽기" 뿐이다. WebSocket(셸 · 채팅)은 여전히 연결 코드와 출처 검사가
 *    지킨다.
 *  - 표가 열어 주는 범위는 그 HTML 이 있는 폴더 아래뿐이다. 작업 폴더 밖, `..`, 점으로
 *    시작하는 폴더(.chat · .claude …), acp-term · node_modules 는 거절한다.
 *  - 응답마다 미리보기 전용 CSP 를 붙인다. 인라인 스크립트 · 스타일은 허용하고 바깥으로
 *    나가는 연결은 모두 막는다. 그리고 워크스페이스 화면 안에서만 띄울 수 있게
 *    frame-ancestors 를 건다.
 *  - 워크스페이스는 이 주소를 `<iframe sandbox="allow-scripts">` 로 띄운다.
 *    allow-same-origin 을 주지 않으므로 출처가 불투명해지고, 브릿지 WebSocket 의 출처
 *    검사(Origin: null 거절)도 그대로 막는다.
 */

"use strict";

const crypto = require("crypto");
const fs = require("fs");
const http = require("http");
const path = require("path");

const { resolveInside, MAX_PREVIEW_BYTES } = require("./preview");

/** 미리보기 표가 살아 있는 시간. */
const TICKET_TTL_MS = 10 * 60 * 1000;
/** 한꺼번에 기억하는 표의 수. 넘으면 오래된 것부터 버린다. */
const MAX_TICKETS = 200;

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".htm": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".gif": "image/gif",
  ".webp": "image/webp",
  ".ico": "image/x-icon",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
  ".ttf": "font/ttf",
  ".otf": "font/otf",
  ".txt": "text/plain; charset=utf-8",
  ".md": "text/plain; charset=utf-8",
  ".csv": "text/plain; charset=utf-8",
  ".mp4": "video/mp4",
  ".webm": "video/webm",
  ".mp3": "audio/mpeg",
  ".wav": "audio/wav",
  ".pdf": "application/pdf",
};

/** 표로도 열어 주지 않는 폴더. 점으로 시작하는 폴더는 따로 모두 막는다. */
const BLOCKED_DIRS = new Set(["acp-term", "node_modules", "__pycache__"]);

function blocked(rel) {
  const parts = rel.split("/");
  return parts.some((part, index) => {
    if (!part || part === "." || part === "..") return true;
    const isDir = index < parts.length - 1;
    return isDir && (part.startsWith(".") || BLOCKED_DIRS.has(part));
  });
}

/**
 * @param {{workdir: string, port: number, frameAncestors: string[], now?: () => number}} options
 */
function createPreviewServer({ workdir, port, frameAncestors, now = () => Date.now() }) {
  const root = path.resolve(workdir);
  /** 표 → { base: 열어 줄 폴더(작업 폴더 기준, 끝에 / ), expires } */
  const tickets = new Map();
  const origin = `http://127.0.0.1:${port}`;

  function sweep() {
    const t = now();
    for (const [key, value] of tickets) if (value.expires <= t) tickets.delete(key);
    while (tickets.size > MAX_TICKETS) tickets.delete(tickets.keys().next().value);
  }

  /**
   * 결과물 하나의 미리보기 주소를 만든다. 작업 폴더 밖이거나 막힌 경로면 null.
   * @param {string} relative 작업 폴더 기준 경로 (예: "결과물/가이드.html")
   */
  function urlFor(relative) {
    const rel = String(relative || "").split("\\").join("/").replace(/^\.\//, "");
    if (!rel || blocked(rel) || !resolveInside(root, rel)) return null;
    sweep();
    const ticket = crypto.randomBytes(16).toString("hex");
    const dir = rel.includes("/") ? rel.slice(0, rel.lastIndexOf("/") + 1) : "";
    tickets.set(ticket, { base: dir, expires: now() + TICKET_TTL_MS });
    const encoded = rel.split("/").map(encodeURIComponent).join("/");
    return `${origin}/p/${ticket}/${encoded}`;
  }

  /** 미리보기 문서에 붙는 CSP. 인라인은 되고, 바깥 연결은 안 된다. */
  function policy() {
    const ancestors = frameAncestors.length ? frameAncestors.join(" ") : "'none'";
    return [
      "default-src 'none'",
      "script-src 'unsafe-inline'",
      `style-src 'unsafe-inline' ${origin}`,
      `img-src data: blob: ${origin}`,
      `font-src data: ${origin}`,
      `media-src data: blob: ${origin}`,
      "connect-src 'none'",
      "form-action 'none'",
      "base-uri 'none'",
      `frame-ancestors ${ancestors}`,
    ].join("; ");
  }

  function refuse(response, status, text) {
    response.writeHead(status, {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
    });
    response.end(text);
  }

  function handle(request, response) {
    if (request.method !== "GET" && request.method !== "HEAD") {
      refuse(response, 405, "GET only");
      return;
    }
    let pathname;
    try {
      pathname = decodeURIComponent(new URL(request.url || "/", origin).pathname);
    } catch (_) {
      refuse(response, 400, "bad path");
      return;
    }
    const match = /^\/p\/([0-9a-f]{32})\/(.+)$/.exec(pathname);
    if (!match) {
      refuse(response, 404, "not found");
      return;
    }
    sweep();
    const ticket = tickets.get(match[1]);
    if (!ticket) {
      refuse(response, 403, "미리보기 주소가 만료됐습니다. 파일을 다시 열어 주세요.");
      return;
    }
    const rel = match[2];
    if (blocked(rel) || !rel.startsWith(ticket.base)) {
      refuse(response, 403, "열 수 없는 경로입니다.");
      return;
    }
    const full = resolveInside(root, rel);
    if (!full) {
      refuse(response, 404, "not found");
      return;
    }
    let stat;
    try {
      stat = fs.statSync(full);
    } catch (_) {
      refuse(response, 404, "not found");
      return;
    }
    if (!stat.isFile()) {
      refuse(response, 404, "not found");
      return;
    }
    if (stat.size > MAX_PREVIEW_BYTES * 4) {
      refuse(response, 413, "too big");
      return;
    }
    const ext = path.extname(full).toLowerCase();
    const type = MIME[ext] || "application/octet-stream";
    /*
     * PDF (2026-12-06): Chrome 의 PDF 보기는 default-src / object-src 'none' 이나
     * sandbox 아래에서 "Chrome 이 차단함" 으로 막힌다. PDF 는 스크립트를 돌리는 문서가
     * 아니므로, 어디에 끼워질 수 있는지(frame-ancestors)만 정한다.
     */
    const csp = ext === ".pdf"
      ? `frame-ancestors ${frameAncestors.length ? frameAncestors.join(" ") : "'none'"}`
      : policy();
    response.writeHead(200, {
      "Content-Type": type,
      "Content-Length": stat.size,
      "Cache-Control": "no-store",
      "Content-Security-Policy": csp,
      "X-Content-Type-Options": "nosniff",
      "Referrer-Policy": "no-referrer",
      "Cross-Origin-Resource-Policy": "cross-origin",
    });
    if (request.method === "HEAD") {
      response.end();
      return;
    }
    fs.createReadStream(full).pipe(response);
  }

  const server = http.createServer(handle);

  return {
    server,
    urlFor,
    origin,
    /** 테스트용: 지금 살아 있는 표의 수 */
    get size() {
      sweep();
      return tickets.size;
    },
    listen() {
      return new Promise((resolve, reject) => {
        server.once("error", reject);
        server.listen(port, "127.0.0.1", () => {
          server.off("error", reject);
          resolve();
        });
      });
    },
    close() {
      return new Promise((resolve) => server.close(() => resolve()));
    },
  };
}

module.exports = { createPreviewServer, TICKET_TTL_MS };

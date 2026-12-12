/*
 * 오른쪽 미리보기 패널 시험.
 *
 * 가장 중요한 것: 남이 만든 HTML 을 미리봐도 그 안의 스크립트가 브릿지에
 * 붙지 못해야 합니다. 붙으면 셸을 통째로 내주는 셈입니다.
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { after, before, describe, it } from "node:test";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const preview = require(path.join(ROOT, "preview.js"));
const WebSocket = require(path.join(ROOT, "node_modules", "ws"));

const dirs = [];
function workdir() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "acp-prev-"));
  dirs.push(dir);
  return dir;
}
after(() => {
  for (const dir of dirs) {
    try {
      fs.rmSync(dir, { recursive: true, force: true });
    } catch (_) {}
  }
});

describe("파일 읽기", () => {
  it("마크다운은 글로 돌려준다", () => {
    const dir = workdir();
    fs.writeFileSync(path.join(dir, "계획.md"), "# 계획\n\n- 하나\n", "utf8");
    const file = preview.readPreview(dir, "계획.md");
    assert.equal(file.kind, "markdown");
    assert.equal(file.path, "계획.md");
    assert.match(file.text, /# 계획/);
  });

  it("확장자로 보여 줄 방법을 고른다", () => {
    assert.equal(preview.kindOf("a.md"), "markdown");
    assert.equal(preview.kindOf("a.html"), "html");
    assert.equal(preview.kindOf("a.htm"), "html");
    assert.equal(preview.kindOf("a.png"), "image");
    assert.equal(preview.kindOf("a.pdf"), "pdf");
    assert.equal(preview.kindOf("a.py"), "text");
    assert.equal(preview.kindOf("a.zip"), "other");
  });

  it("작업 폴더 밖은 읽지 않는다", () => {
    const dir = workdir();
    for (const bad of ["../비밀.md", "../../etc/passwd", "a/../../탈출.md"]) {
      assert.throws(() => preview.readPreview(dir, bad), /작업 폴더 안의 파일만/, bad);
    }
    assert.equal(preview.resolveInside(dir, "../비밀.md"), null);
  });

  it("폴더 밖을 가리키는 링크도 막는다", () => {
    const dir = workdir();
    const outside = workdir();
    fs.writeFileSync(path.join(outside, "비밀.md"), "열면 안 되는 것", "utf8");
    try {
      fs.symlinkSync(path.join(outside, "비밀.md"), path.join(dir, "지름길.md"), "file");
    } catch (_) {
      return; // 링크를 못 만드는 환경이면 건너뜁니다
    }
    assert.equal(preview.resolveInside(dir, "지름길.md"), null);
  });

  it("너무 큰 파일은 건너뛴다", () => {
    const dir = workdir();
    fs.writeFileSync(path.join(dir, "큰.md"), Buffer.alloc(preview.MAX_PREVIEW_BYTES + 10));
    const file = preview.readPreview(dir, "큰.md");
    assert.equal(file.kind, "too_big");
    assert.match(file.note, /커서/);
  });

  it("이미지와 PDF 는 base64 로 보낸다", () => {
    const dir = workdir();
    fs.writeFileSync(path.join(dir, "그림.png"), Buffer.from([137, 80, 78, 71]));
    const file = preview.readPreview(dir, "그림.png");
    assert.equal(file.kind, "image");
    assert.equal(file.mimeType, "image/png");
    assert.equal(Buffer.from(file.data, "base64").length, 4);
    assert.equal(file.text, undefined, "그림은 글로 보내지 않는다");
  });
});

describe("파일 목록", () => {
  it("도구 캐시와 설치 폴더는 뺀다", () => {
    const dir = workdir();
    fs.writeFileSync(path.join(dir, "GUIDE.md"), "x", "utf8");
    for (const skip of ["node_modules", ".chat", ".git", "__pycache__"]) {
      fs.mkdirSync(path.join(dir, skip), { recursive: true });
      fs.writeFileSync(path.join(dir, skip, "숨길것.md"), "x", "utf8");
    }
    fs.mkdirSync(path.join(dir, "references"));
    fs.writeFileSync(path.join(dir, "references", "자료.md"), "x", "utf8");

    const items = preview.listFiles(dir).map((f) => f.path);
    assert.ok(items.includes("GUIDE.md"));
    assert.ok(items.includes("references/자료.md"));
    for (const name of items) {
      assert.ok(!name.includes("node_modules"), name);
      assert.ok(!name.includes(".chat"), name);
      assert.ok(!name.includes("__pycache__"), name);
    }
  });

  it("최근에 바뀐 파일이 위에 온다", () => {
    const dir = workdir();
    fs.writeFileSync(path.join(dir, "먼저.md"), "x", "utf8");
    const old = Date.now() / 1000 - 600;
    fs.utimesSync(path.join(dir, "먼저.md"), old, old);
    fs.writeFileSync(path.join(dir, "나중.md"), "x", "utf8");
    assert.equal(preview.listFiles(dir)[0].path, "나중.md");
  });
});

// -------------------------------------------------- 진짜 서버에 붙어 보기

describe("미리보기한 HTML 은 브릿지에 붙지 못한다", () => {
  let child;
  let token;
  let port;
  let work;

  before(async () => {
    // 임시 작업 폴더를 만들고 그 안에 브릿지를 둡니다 (작업 폴더 = server.js 의 상위).
    work = workdir();
    const bridge = path.join(work, "acp-term");
    fs.mkdirSync(bridge);
    // U-1 뒤로 폴더에는 화면 파일이 없습니다. 중계 코드만 옮깁니다.
    // packages.js 는 acp.js · uploads.js 가 require 합니다. 빠지면 브릿지가 안 뜹니다.
    for (const name of [
      "server.js",
      "chat.js",
      "chats.js",
      "acp.js",
      "uploads.js",
      "preview.js",
      "preview-server.js",
      "packages.js",
    ]) {
      fs.copyFileSync(path.join(ROOT, name), path.join(bridge, name));
    }
    fs.symlinkSync(path.join(ROOT, "node_modules"), path.join(bridge, "node_modules"), "junction");
    fs.writeFileSync(path.join(work, "GUIDE.md"), "# 지침", "utf8");
    fs.writeFileSync(path.join(work, "SESSION.md"), "# 상태", "utf8");

    port = 18900 + Math.floor(Math.random() * 90);
    child = spawn(process.execPath, [path.join(bridge, "server.js"), "--no-open"], {
      env: { ...process.env, ACP_PORT: String(port) },
      stdio: ["ignore", "pipe", "pipe"],
    });
    token = await new Promise((resolve, reject) => {
      let out = "";
      const timer = setTimeout(() => reject(new Error("브릿지가 뜨지 않았습니다: " + out)), 15000);
      child.stdout.on("data", (chunk) => {
        out += chunk.toString();
        const found = out.match(/([0-9a-f]{6})/);
        if (out.includes("acp-term") && found) {
          clearTimeout(timer);
          resolve(found[1]);
        }
      });
    });
  });

  after(() => {
    if (child) child.kill();
  });

  const connect = (options) =>
    new Promise((resolve) => {
      const socket = new WebSocket(`ws://127.0.0.1:${port}?token=${options.token}`, {
        origin: options.origin,
      });
      const done = (result) => {
        try {
          socket.close();
        } catch (_) {}
        resolve(result);
      };
      /*
       * open 만 보고 판단하면 안 됩니다. ws 는 손떨림(handshake)이 끝나면 open 을
       * 올리고, 서버의 검사는 그 뒤에 돕니다. 받아들인 연결에만 오는 hello 를 봅니다.
       */
      socket.on("message", (raw) => {
        const text = raw.toString();
        if (text.startsWith("{") && text.includes('"hello"')) done({ ok: true });
      });
      socket.on("close", (code, reason) => done({ ok: false, code, reason: String(reason) }));
      socket.on("error", () => done({ ok: false, code: 0, reason: "error" }));
      setTimeout(() => done({ ok: false, code: -1, reason: "timeout" }), 8000);
    });

  it("허용된 출처와 맞는 연결 코드면 붙는다", async () => {
    const result = await connect({ token, origin: `http://127.0.0.1:${port}` });
    assert.equal(result.ok, true, JSON.stringify(result));
  });

  it("sandbox iframe 이 보내는 Origin: null 은 거절한다", async () => {
    // allow-same-origin 을 주지 않은 iframe 안의 스크립트는 이렇게 붙으려 합니다.
    const result = await connect({ token, origin: "null" });
    assert.equal(result.ok, false);
    assert.equal(result.code, 1008);
    assert.match(result.reason, /Origin/);
  });

  it("다른 사이트에서 오는 연결도 거절한다", async () => {
    const result = await connect({ token, origin: "https://evil.example" });
    assert.equal(result.ok, false);
    assert.equal(result.code, 1008);
  });

  it("연결 코드가 틀리면 거절한다", async () => {
    const result = await connect({ token: "000000", origin: `http://127.0.0.1:${port}` });
    assert.equal(result.ok, false);
    assert.equal(result.code, 1008);
    assert.match(result.reason, /token/i);
  });
});

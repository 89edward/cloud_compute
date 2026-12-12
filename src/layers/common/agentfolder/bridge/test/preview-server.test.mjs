/*
 * 결과물 미리보기 전용 서버 (A-3, 2026-12-05).
 *
 * 왜 따로 두는가: srcdoc 미리보기는 워크스페이스 CSP 를 물려받아 결과물 안의
 * 스크립트가 돌지 않았다. 다른 출처(포트)에서 자기 CSP 로 띄우되, 열어 주는 범위는
 * 그 HTML 이 있는 폴더 아래로 좁힌다.
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { after, before, describe, it } from "node:test";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const { createPreviewServer, TICKET_TTL_MS } = require(path.join(ROOT, "preview-server.js"));

function get(url) {
  return new Promise((resolve, reject) => {
    http
      .get(url, (response) => {
        let body = "";
        response.on("data", (chunk) => (body += chunk));
        response.on("end", () => resolve({ status: response.statusCode, headers: response.headers, body }));
      })
      .on("error", reject);
  });
}

describe("미리보기 전용 서버", () => {
  let dir;
  let server;
  let clock = 1_000_000;
  const port = 19100 + Math.floor(Math.random() * 80);
  const SITE = "https://example.cloudfront.net";

  before(async () => {
    dir = fs.mkdtempSync(path.join(os.tmpdir(), "preview-server-"));
    fs.mkdirSync(path.join(dir, "결과물", "그림"), { recursive: true });
    fs.mkdirSync(path.join(dir, ".chat"));
    fs.writeFileSync(
      path.join(dir, "결과물", "가이드.html"),
      "<!doctype html><style>body{background:#123}</style><script>document.body&&1</script><p>안녕</p>",
      "utf8"
    );
    fs.writeFileSync(path.join(dir, "결과물", "그림", "a.svg"), "<svg xmlns='http://www.w3.org/2000/svg'/>", "utf8");
    fs.writeFileSync(path.join(dir, "GUIDE.md"), "# 지침", "utf8");
    fs.mkdirSync(path.join(dir, "references"));
    fs.writeFileSync(path.join(dir, "references", "강의.pdf"), "%PDF-1.4\n%%EOF\n", "latin1");
    fs.writeFileSync(path.join(dir, ".chat", "x.html"), "<p>비밀</p>", "utf8");
    server = createPreviewServer({
      workdir: dir,
      port,
      frameAncestors: [SITE, "http://127.0.0.1:18888"],
      now: () => clock,
    });
    await server.listen();
  });

  after(async () => {
    await server.close();
    fs.rmSync(dir, { recursive: true, force: true });
  });

  it("결과물 HTML 을 원본 그대로, 미리보기 전용 CSP 와 함께 내준다", async () => {
    const url = server.urlFor("결과물/가이드.html");
    assert.ok(url.startsWith(`http://127.0.0.1:${port}/p/`));
    const res = await get(url);
    assert.equal(res.status, 200);
    assert.match(res.body, /<style>body\{background:#123\}<\/style>/, "가공하지 않는다");
    assert.match(res.body, /<script>/, "스크립트도 그대로");
    const csp = res.headers["content-security-policy"];
    assert.match(csp, /script-src 'unsafe-inline'/, "결과물 안의 스크립트는 돈다");
    assert.match(csp, /connect-src 'none'/, "바깥으로는 못 나간다");
    assert.match(csp, new RegExp(`frame-ancestors ${SITE} http://127.0.0.1:18888`));
    assert.equal(res.headers["cache-control"], "no-store");
  });

  it("같은 폴더 아래의 그림은 열리고, 그 밖은 열리지 않는다", async () => {
    const url = server.urlFor("결과물/가이드.html");
    const base = url.slice(0, url.lastIndexOf("/") + 1);
    assert.equal((await get(base + "%EA%B7%B8%EB%A6%BC/a.svg")).status, 200);

    const ticketRoot = url.split("/").slice(0, 5).join("/");
    assert.equal((await get(`${ticketRoot}/GUIDE.md`)).status, 403, "HTML 폴더 밖");
    assert.equal((await get(`${ticketRoot}/.chat/x.html`)).status, 403, "점 폴더");
    const up = (await get(`${ticketRoot}/%2E%2E/%2E%2E/etc/passwd`)).status;
    assert.ok(up === 403 || up === 404, `.. 는 열리면 안 된다 (${up})`);
  });

  it("모르는 표 · 만료된 표는 거절한다", async () => {
    assert.equal((await get(`http://127.0.0.1:${port}/p/${"0".repeat(32)}/결과물/가이드.html`)).status, 403);
    const url = server.urlFor("결과물/가이드.html");
    clock += TICKET_TTL_MS + 1;
    assert.equal((await get(url)).status, 403);
  });

  it("막힌 경로는 주소를 만들지 않는다", () => {
    assert.equal(server.urlFor(".chat/x.html"), null);
    assert.equal(server.urlFor("../밖.html"), null);
    assert.equal(server.urlFor("acp-term/server.js"), null);
    assert.equal(server.urlFor("없는파일.html"), null);
  });

  it("PDF 는 application/pdf 로, Chrome PDF 보기를 막지 않는 CSP 로 준다 (2026-12-06)", async () => {
    const url = server.urlFor("references/강의.pdf");
    const res = await get(url);
    assert.equal(res.status, 200);
    assert.equal(res.headers["content-type"], "application/pdf");
    const csp = res.headers["content-security-policy"];
    assert.ok(!/default-src|object-src|sandbox/.test(csp), csp);
    assert.match(csp, /frame-ancestors https:\/\/example\.cloudfront\.net/);
  });
});

/*
 * 채팅 탭 시험. 가짜 에이전트(mock-agent.mjs)를 진짜 ACP 로 띄워 끝에서 끝까지 확인합니다.
 *
 *   node --test test/
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { after, before, describe, it } from "node:test";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { tinyPdf } from "./make-pdf.mjs";

const require = createRequire(import.meta.url);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const { createChat } = require(path.join(ROOT, "chat.js"));
const acp = require(path.join(ROOT, "acp.js"));

const MOCK = path.join(HERE, "mock-agent.mjs");

/** 가짜 에이전트를 세 도구 모두의 실행 명령으로 걸어 둡니다. */
function useMock(env = {}) {
  const prefix = Object.entries(env)
    .map(([k, v]) => `${k}=${v}`)
    .join(" ");
  for (const [tool, key] of Object.entries(acp.ENV_KEYS)) {
    // cross-env 없이 돌도록 환경변수는 process.env 로 직접 넣습니다.
    process.env[key] = process.platform === "win32" ? `node ${JSON.stringify(MOCK)}` : `node ${MOCK}`;
    void tool;
    void prefix;
  }
  for (const [k, v] of Object.entries(env)) process.env[k] = String(v);
}

function clearMockEnv() {
  for (const key of [
    "MOCK_LOGIN_FAIL",
    "MOCK_NO_SAVE",
    "MOCK_ASK",
    "MOCK_CONFIG",
    "MOCK_SLOW",
    "MOCK_NAME",
    "MOCK_IMAGES",
    "MOCK_LOAD_SESSION",
    "MOCK_THINK",
  ]) {
    delete process.env[key];
  }
}

function makeWorkdir(withSession = true) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "acp-chat-"));
  fs.writeFileSync(path.join(dir, "GUIDE.md"), "# 지침\n", "utf8");
  if (withSession) {
    fs.writeFileSync(
      path.join(dir, "SESSION.md"),
      "# 작업 상태\n\n## 목표\n\n포인터 공부\n\n## 다음 할 일\n\n- 1장을 읽는다\n",
      "utf8"
    );
  }
  return dir;
}

/** 채팅 하나를 띄우고, 보낸 메시지를 모아 주는 도우미. */
function openChat(workdir) {
  const sent = [];
  const waiters = [];
  const chat = createChat({
    workdir,
    send(message) {
      sent.push(message);
      for (const w of [...waiters]) {
        if (w.match(message)) {
          waiters.splice(waiters.indexOf(w), 1);
          w.resolve(message);
        }
      }
    },
  });
  const waitFor = (match, label = "메시지") =>
    new Promise((resolve, reject) => {
      const found = sent.find(match);
      if (found) return resolve(found);
      const timer = setTimeout(() => reject(new Error(`${label} 를 기다리다 시간이 지났습니다`)), 25000);
      waiters.push({ match, resolve: (m) => (clearTimeout(timer), resolve(m)) });
    });
  const events = (e) => sent.filter((m) => m.t === "acp" && m.e === e);
  const texts = () => events("chunk").map((m) => m.text).join("");
  return { chat, sent, waitFor, events, texts };
}

const dirs = [];
function workdir(withSession = true) {
  const dir = makeWorkdir(withSession);
  dirs.push(dir);
  return dir;
}

describe("채팅 탭", () => {
  before(() => useMock());
  after(() => {
    clearMockEnv();
    for (const dir of dirs) {
      try {
        fs.rmSync(dir, { recursive: true, force: true });
      } catch (_) {}
    }
  });

  it("도구 호출을 사이에 둔 본문은 문단이 나뉜다 (A-4)", async () => {
    const dir = workdir();
    const { chat, waitFor, texts } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    await chat.handle({ t: "chat", d: "읽고 말해 줘" });
    await waitFor((m) => m.e === "stop", "stop");

    // 앞의 글은 AI 를 고를 때 오는 첫 인사다. 이번 답만 본다.
    assert.ok(
      texts().endsWith("읽는 중입니다.\n\n다 읽었습니다. 끝."),
      "앞뒤가 붙지 않고, 같은 문단 안 조각은 그대로"
    );
    const log = fs.readdirSync(path.join(dir, ".chat")).find((name) => name.endsWith(".jsonl"));
    const saved = fs
      .readFileSync(path.join(dir, ".chat", log), "utf8")
      .split("\n")
      .filter((line) => line.trim())
      .map((line) => JSON.parse(line))
      .find((line) => line.role === "ai");
    assert.equal(saved.text, "읽는 중입니다.\n\n다 읽었습니다. 끝.", "기록에도 같은 글");
    chat.close();
  });

  it("AI 를 고르면 붙고, 보낸 말에 스트리밍으로 답한다", async () => {
    const dir = workdir();
    const { chat, waitFor, texts, events } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    await chat.handle({ t: "chat", d: "포인터가 뭐야?" });
    await waitFor((m) => m.e === "stop", "stop");

    assert.ok(events("chunk").length > 1, "여러 조각으로 와야 스트리밍이다");
    assert.match(texts(), /포인터가 뭐야/);
    assert.equal(events("sent")[0].text, "포인터가 뭐야?");
    assert.ok(events("plan").length >= 1, "작업 계획이 화면에 와야 한다");
    chat.close();
  });

  it("권한 요청을 사용자에게 묻고, 허용과 거절을 모두 전한다", async () => {
    for (const [optionId, expected] of [
      ["yes", /yes/],
      ["no", /no/],
    ]) {
      const dir = workdir();
      clearMockEnv();
      process.env.MOCK_ASK = "1";
      const { chat, waitFor, texts } = openChat(dir);
      await chat.handle({ t: "switch", tool: "claude-code" });
      await waitFor((m) => m.e === "ready", "ready");

      const prompt = chat.handle({ t: "chat", d: "파일 하나 만들어 줘" });
      const perm = await waitFor((m) => m.e === "perm", "perm");
      assert.ok(perm.options.some((o) => o.kind === "allow_once"));
      assert.ok(perm.paths.length >= 1, "어떤 파일인지 보여 줘야 한다");

      await chat.handle({ t: "perm", id: perm.id, optionId });
      await prompt;
      assert.match(texts(), expected);
      chat.close();
    }
    clearMockEnv();
  });

  it("작업 폴더 안 파일 쓰기는 묻지 않고 자동으로 허용한다 (2026-12-06)", async () => {
    const dir = workdir();
    clearMockEnv();
    process.env.MOCK_ASK = "edit";
    const { chat, waitFor, texts, events } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");
    await chat.handle({ t: "chat", d: "파일 하나 만들어 줘" });
    await waitFor((m) => m.e === "stop", "stop");
    assert.equal(events("perm").length, 0, "사용자에게 묻지 않아야 한다");
    assert.match(texts(), /yes/);
    chat.close();
    clearMockEnv();
  });

  it("AI 가 알려 준 모델 목록을 보내고, 고르면 바꾼다 (2026-12-06)", async () => {
    const dir = workdir();
    clearMockEnv();
    process.env.MOCK_CONFIG = "1";
    const { chat, waitFor, texts, events } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");
    const first = await waitFor((m) => m.e === "config" && m.options.length, "config");
    assert.equal(first.options[0].current, "fast");
    assert.deepEqual(first.options[0].choices.map((c) => c.value), ["fast", "smart"]);

    await chat.handle({ t: "config_set", configId: "model", value: "smart" });
    await waitFor((m) => m.e === "config" && m.options.length && m.options[0].current === "smart", "바뀐 config");
    await chat.handle({ t: "chat", d: "안녕" });
    await waitFor((m) => m.e === "stop", "stop");
    assert.match(texts(), /smart/);

    await chat.handle({ t: "config_set", configId: "model", value: "없는모델" });
    await waitFor((m) => m.e === "error" || m.e === "notice", "잘못된 값 거절");
    chat.close();
    clearMockEnv();
  });

  it("결과물 · 자료 목록을 주고, 파일을 원래 형식 그대로 내려 준다 (2026-12-06)", async () => {
    const dir = workdir();
    fs.mkdirSync(path.join(dir, "references"), { recursive: true });
    fs.writeFileSync(path.join(dir, "references", "강의.txt"), "강의 내용");
    const { chat, waitFor } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");
    await chat.handle({ t: "chat", d: "파일 만들어 줘: 요약.html" });
    await waitFor((m) => m.e === "stop", "stop");

    await chat.handle({ t: "library" });
    const lib = await waitFor((m) => m.e === "library", "library");
    const all = lib.groups.flatMap((g) => g.files.map((f) => f.path));
    assert.ok(all.some((p) => p.endsWith("요약.html")), "만든 결과물이 목록에 있어야 한다: " + all);
    assert.ok(lib.refs.some((f) => f.path === "references/강의.txt"));

    await chat.handle({ t: "download", path: "references/강의.txt" });
    const down = await waitFor((m) => m.e === "download", "download");
    assert.equal(down.name, "강의.txt");
    assert.equal(Buffer.from(down.data, "base64").toString("utf8"), "강의 내용");

    await chat.handle({ t: "download", path: "../밖.txt" });
    await waitFor((m) => m.e === "file_error", "밖 파일은 거절");
    chat.close();
  });

  it("지침 파일을 보여 주고, 고치면 저장한 뒤 다음 질문에 다시 읽으라고 알린다 (2026-12-06)", async () => {
    const dir = workdir();
    const { chat, waitFor, texts } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    await chat.handle({ t: "guides" });
    const list = await waitFor((m) => m.e === "guides", "guides");
    const names = list.files.map((f) => f.path);
    assert.ok(names.includes("GUIDE.md"), names.join());
    assert.ok(!names.includes("SESSION.md"), "진행 기록은 지침 목록에 없다");

    // 기본 지침을 바꾸면 거절한다.
    await chat.handle({ t: "guide_save", path: "GUIDE.md", text: "# 새 지침\n" });
    await waitFor((m) => m.e === "guide_error" && m.path === "GUIDE.md", "기본 지침 변경 거절");

    // 표시 사이에 덧붙인 글과 새 소제목은 저장한다.
    const added =
      "# 지침\n\n<!-- 사용자 추가 -->\n- 반말로 답한다\n<!-- /사용자 추가 -->\n\n" +
      "<!-- 사용자 소제목 -->\n## 내 규칙\n\n- 표로 정리한다\n<!-- /사용자 소제목 -->\n";
    await chat.handle({ t: "guide_save", path: "GUIDE.md", text: added });
    const saved = await waitFor((m) => m.e === "guide_saved", "saved");
    assert.equal(saved.live, true);
    assert.equal(fs.readFileSync(path.join(dir, "GUIDE.md"), "utf8"), added);

    await chat.handle({ t: "chat", d: "안녕" });
    await waitFor((m) => m.e === "stop", "stop");
    assert.match(texts(), /\[알림\]/, "다음 질문에 지침을 다시 읽으라는 말이 붙어야 한다");

    await chat.handle({ t: "guide_save", path: "SESSION.md", text: "x" });
    await waitFor((m) => m.e === "guide_error", "SESSION.md 는 거절");
    await chat.handle({ t: "guide_save", path: "../GUIDE.md", text: "x" });
    await waitFor((m) => m.e === "guide_error" && m.path === "../GUIDE.md", "밖은 거절");
    chat.close();
  });

  it("전환하면 먼저 저장을 시키고, SESSION.md 가 바뀌면 새 AI 로 이어 간다", async () => {
    const dir = workdir();
    const file = path.join(dir, "SESSION.md");
    const before = fs.readFileSync(file, "utf8");

    const { chat, waitFor, events } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");
    await chat.handle({ t: "chat", d: "안녕 반가워 오늘 뭐 할까" });
    await waitFor((m) => m.e === "stop", "첫 답");

    await chat.handle({ t: "switch", tool: "codex" });
    await waitFor((m) => m.e === "divider" && /전환/.test(m.text), "전환 구분선");

    assert.notEqual(fs.readFileSync(file, "utf8"), before, "SESSION.md 가 실제로 바뀌어야 한다");
    const divider = events("divider").find((m) => /전환/.test(m.text));
    assert.match(divider.text, /다음 할 일/, "구분선에 다음 할 일이 보여야 한다");
    assert.equal(events("save_failed").length, 0);
    chat.close();
  });

  it("저장이 안 되면 묻고, '저장 없이 전환'을 고르면 그대로 넘어간다", async () => {
    const dir = workdir();
    clearMockEnv();
    process.env.MOCK_NO_SAVE = "1";
    const { chat, waitFor, events } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");
    await chat.handle({ t: "chat", d: "안녕 반가워 오늘 뭐 할까" });
    await waitFor((m) => m.e === "stop", "첫 답");

    await chat.handle({ t: "switch", tool: "codex" });
    const asked = await waitFor((m) => m.e === "save_failed", "save_failed");
    assert.match(asked.text, /SESSION\.md/);

    await chat.handle({ t: "switch_answer", choice: "switch" });
    await waitFor((m) => m.e === "divider" && /저장 없이/.test(m.text), "저장 없이 전환");
    chat.close();
    clearMockEnv();
  });

  it("'전환 취소'를 고르면 전환하지 않는다", async () => {
    const dir = workdir();
    clearMockEnv();
    process.env.MOCK_NO_SAVE = "1";
    const { chat, waitFor, events } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");
    await chat.handle({ t: "chat", d: "안녕 반가워 오늘 뭐 할까" });
    await waitFor((m) => m.e === "stop", "첫 답");

    await chat.handle({ t: "switch", tool: "codex" });
    await waitFor((m) => m.e === "save_failed", "save_failed");
    await chat.handle({ t: "switch_answer", choice: "cancel" });
    await waitFor((m) => m.e === "notice" && /취소/.test(m.text), "취소 알림");

    assert.equal(
      events("divider").filter((m) => /전환/.test(m.text)).length,
      0,
      "전환 구분선이 나오면 안 된다"
    );
    chat.close();
    clearMockEnv();
  });

  it("대화가 없으면 저장을 건너뛰고 바로 전환한다", async () => {
    const dir = workdir();
    const { chat, waitFor, events } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");
    await chat.handle({ t: "switch", tool: "gemini-cli" });
    await waitFor((m) => m.e === "divider" && /전환|시작/.test(m.text), "전환");
    assert.equal(events("save_failed").length, 0);
    chat.close();
  });

  it("로그인이 안 됐으면 안내하고 원래 AI 로 돌아간다", async () => {
    const dir = workdir();
    const { chat, waitFor, events } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    clearMockEnv();
    process.env.MOCK_LOGIN_FAIL = "1";
    await chat.handle({ t: "switch", tool: "codex" });
    const told = await waitFor((m) => m.e === "login_needed", "login_needed");
    assert.match(told.text, /로그인/);
    assert.equal(told.command, "codex", "로그인 명령을 알려 줘야 한다");

    // 안내만 하고 끝내지 않고, 쓰던 AI 로 돌아가려 해야 한다.
    const tried = events("connecting").map((m) => m.tool);
    assert.deepEqual(
      tried,
      ["claude-code", "codex", "claude-code"],
      "실패한 뒤 원래 AI 로 다시 붙어야 한다"
    );
    chat.close();
    clearMockEnv();
  });

  it("중단을 누르면 답변이 멈춘다", async () => {
    const dir = workdir();
    clearMockEnv();
    process.env.MOCK_SLOW = "1";
    const { chat, waitFor, events } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    const prompt = chat.handle({ t: "chat", d: "아주 긴 설명을 해 줘 천천히" });
    await waitFor((m) => m.e === "chunk", "첫 조각");
    await chat.handle({ t: "stop" });
    await prompt;

    const stop = events("stop").at(-1);
    assert.equal(stop.stopReason, "cancelled");
    chat.close();
    clearMockEnv();
  });

  it("[저장] 버튼은 저장만 하고 전환하지 않는다", async () => {
    const dir = workdir();
    const file = path.join(dir, "SESSION.md");
    const before = fs.readFileSync(file, "utf8");
    const { chat, waitFor, events } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");
    await chat.handle({ t: "chat", d: "안녕 반가워 오늘 뭐 할까" });
    await waitFor((m) => m.e === "stop", "첫 답");

    await chat.handle({ t: "save" });
    const saved = await waitFor((m) => m.e === "saved", "saved");
    assert.equal(saved.result, "saved");
    assert.notEqual(fs.readFileSync(file, "utf8"), before);
    assert.equal(events("ready").length, 1, "AI 를 새로 열면 안 된다");
    chat.close();
  });

  it("올린 자료를 AI 가 읽고, 다른 AI 로 바꿔도 같은 자료로 답한다", async () => {
    const dir = workdir();
    const { chat, waitFor, texts, events } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    await chat.handle({
      t: "upload",
      id: "u1",
      name: "강의자료.md",
      data: Buffer.from("# 3주차\n포인터는 변수의 주소를 담는다.\n", "utf8").toString("base64"),
    });
    const up = await waitFor((m) => m.e === "uploaded", "uploaded");
    assert.equal(up.id, "u1");
    assert.equal(up.path, "references/강의자료.md");
    assert.ok(fs.existsSync(path.join(dir, up.path)), "작업 폴더에 남아야 한다");

    await chat.handle({ t: "chat", d: "이 자료 요약해 줘", attachments: [up.path] });
    await waitFor((m) => m.e === "stop", "첫 답");
    assert.match(texts(), /포인터는 변수의 주소를 담는다/, "AI 가 자료를 읽어야 한다");
    assert.deepEqual(events("sent")[0].attachments, ["references/강의자료.md"]);

    // 다른 AI 로 바꾼 뒤에도 같은 경로로 읽을 수 있어야 한다.
    const beforeSwitch = texts().length;
    await chat.handle({ t: "switch", tool: "codex" });
    await waitFor((m) => m.e === "divider" && /전환/.test(m.text), "전환");

    await chat.handle({ t: "chat", d: "아까 그 자료 다시 보자", attachments: [up.path] });
    await waitFor((m) => m.e === "stop" && events("stop").length >= 4, "두 번째 답");
    assert.match(
      texts().slice(beforeSwitch),
      /포인터는 변수의 주소를 담는다/,
      "전환한 AI 도 같은 자료를 읽어야 한다"
    );
    chat.close();
  });

  it("PDF 는 원본과 글자본 경로를 함께 알려 준다", async () => {
    const dir = workdir();
    const { chat, waitFor, texts } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    const pdf = tinyPdf();
    await chat.handle({ t: "upload", id: "p1", name: "강의.pdf", data: pdf.toString("base64") });
    const up = await waitFor((m) => m.e === "uploaded", "uploaded");
    assert.equal(up.path, "references/강의.pdf");
    assert.equal(up.textPath, "references/강의.pdf.md");

    await chat.handle({ t: "chat", d: "이 PDF 뭐라고 쓰여 있어?", attachments: [up.path] });
    await waitFor((m) => m.e === "stop", "답");
    // 글자본 경로를 메시지에 붙였으므로 AI 가 그 파일을 읽는다.
    assert.match(texts(), /Pointer means address/);
    chat.close();
  });

  it("그림은 받는다고 한 AI 에게만 그림으로도 보낸다", async () => {
    const png = Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
      "base64"
    );
    for (const [supports, expected] of [["1", /그림 1장도 받았습니다/], ["0", /자료를 읽었습니다/]]) {
      const dir = workdir();
      clearMockEnv();
      process.env.MOCK_IMAGES = supports;
      const { chat, waitFor, texts } = openChat(dir);
      await chat.handle({ t: "switch", tool: "claude-code" });
      await waitFor((m) => m.e === "ready", "ready");

      await chat.handle({ t: "upload", id: "i1", name: "그림.png", data: png.toString("base64") });
      const up = await waitFor((m) => m.e === "uploaded", "uploaded");
      await chat.handle({ t: "chat", d: "이 그림 뭐야", attachments: [up.path] });
      await waitFor((m) => m.e === "stop", "답");
      assert.match(texts(), expected, `MOCK_IMAGES=${supports}`);
      chat.close();
    }
    clearMockEnv();
  });

  it("경로 조작 이름과 큰 파일은 거절하고 이유를 알린다", async () => {
    const dir = workdir();
    const { chat, waitFor } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    await chat.handle({ t: "upload", id: "x1", name: "악성.exe", data: Buffer.from("MZ").toString("base64") });
    const bad = await waitFor((m) => m.e === "upload_error", "upload_error");
    assert.equal(bad.id, "x1");
    assert.match(bad.text, /올릴 수 없습니다/);

    // 경로를 타고 올라가려 해도 references/ 안에만 생긴다.
    await chat.handle({
      t: "upload",
      id: "x2",
      name: "../../탈출.md",
      data: Buffer.from("x").toString("base64"),
    });
    const saved = await waitFor((m) => m.e === "uploaded", "uploaded");
    assert.equal(saved.path, "references/탈출.md");
    assert.ok(!fs.existsSync(path.join(path.dirname(dir), "탈출.md")));
    chat.close();
  });

  it("대화를 .chat/ 에 남긴다", async () => {
    const dir = workdir();
    const { chat, waitFor } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");
    await chat.handle({ t: "chat", d: "기록이 남는지 보자" });
    await waitFor((m) => m.e === "stop", "stop");

    /*
     * X-4 부터 .chat/ 에는 목록 하나와 대화마다 jsonl 하나가 생깁니다.
     * 한 줄에 메시지 하나이고, 제목은 첫 질문으로 저절로 정해집니다.
     */
    const files = fs.readdirSync(path.join(dir, ".chat")).sort();
    assert.deepEqual(
      files.filter((f) => f === "index.json"),
      ["index.json"],
      "대화 목록 파일이 있어야 한다"
    );
    const logs = files.filter((f) => f.endsWith(".jsonl"));
    assert.equal(logs.length, 1, "대화 하나면 기록 파일도 하나");

    const lines = fs
      .readFileSync(path.join(dir, ".chat", logs[0]), "utf8")
      .split("\n")
      .filter((line) => line.trim())
      .map((line) => JSON.parse(line));
    assert.equal(lines[0].role, "me");
    assert.equal(lines[0].text, "기록이 남는지 보자");

    const index = JSON.parse(fs.readFileSync(path.join(dir, ".chat", "index.json"), "utf8"));
    assert.equal(index.items.length, 1);
    assert.equal(index.items[0].title, "기록이 남는지 보자");
    chat.close();
  });
});

describe("보안", () => {
  it("작업 폴더 밖의 경로를 거절한다", () => {
    const root = path.resolve("/tmp/work");
    assert.equal(acp.insideWorkdir(root, "../비밀.md"), null);
    assert.equal(acp.insideWorkdir(root, "a/../../비밀.md"), null);
    assert.ok(acp.insideWorkdir(root, "references/자료.md"));
    assert.ok(acp.insideWorkdir(root, "SESSION.md"));
  });

  it("자식 프로세스에 API 키를 넘기지 않는다", () => {
    process.env.ANTHROPIC_API_KEY = "sk-test-not-real";
    process.env.GEMINI_API_KEY = "gm-test-not-real";
    const env = acp.childEnv();
    assert.equal(env.ANTHROPIC_API_KEY, undefined);
    assert.equal(env.GEMINI_API_KEY, undefined);
    assert.equal(env.OPENAI_API_KEY, undefined);
    delete process.env.ANTHROPIC_API_KEY;
    delete process.env.GEMINI_API_KEY;
  });

  it("Gemini 는 Antigravity CLI 의 ACP 로 붙는다", () => {
    delete process.env.ACP_GEMINI_CMD;
    assert.equal(acp.DEFAULT_COMMANDS["gemini-cli"], "agy acp");
    assert.match(acp.DEFAULT_COMMANDS["claude-code"], /@agentclientprotocol\/claude-agent-acp/);
    assert.match(acp.DEFAULT_COMMANDS.codex, /@agentclientprotocol\/codex-acp/);
  });
});


/*
 * 최근 대화 목록 (X-4).
 *
 * 브라우저가 보내는 말(chats · chat_new · chat_open · chat_rename · chat_delete)에
 * 브릿지가 제대로 답하는지, 그리고 지난 대화를 고르고 다시 보냈을 때 맥락이
 * 실제로 AI 에게 넘어가는지를 봅니다. 화면 클릭 대신 이 통로를 확인합니다.
 */
describe("최근 대화 목록 (X-4)", () => {
  before(() => useMock());
  after(() => {
    clearMockEnv();
    for (const dir of dirs) {
      try {
        fs.rmSync(dir, { recursive: true, force: true });
      } catch (_) {}
    }
  });

  /** 마지막으로 보낸 chats 목록. */
  const lastList = (sent) => [...sent].reverse().find((m) => m.e === "chats");

  it("대화를 새로 만들고, 이름을 바꾸고, 지울 수 있다", async () => {
    const dir = workdir();
    const { chat, sent, waitFor } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    // 아직 아무것도 안 보냈으니 목록은 비어 있다.
    await chat.handle({ t: "chats" });
    assert.deepEqual(lastList(sent).items, []);

    await chat.handle({ t: "chat", d: "첫 번째 질문" });
    await waitFor((m) => m.e === "stop", "stop");
    const first = lastList(sent);
    assert.equal(first.items.length, 1);
    assert.equal(first.items[0].title, "첫 번째 질문", "제목은 첫 질문으로 정해진다");
    assert.equal(first.currentId, first.items[0].id, "지금 보는 대화가 표시돼야 한다");

    // 새 대화를 만들면 빈 기록과 함께 그 대화로 옮겨간다.
    await chat.handle({ t: "chat_new" });
    const opened = [...sent].reverse().find((m) => m.e === "chat_history");
    assert.deepEqual(opened.messages, []);
    assert.equal(lastList(sent).items.length, 2);
    assert.equal(lastList(sent).currentId, opened.id);

    await chat.handle({ t: "chat_rename", id: opened.id, title: "  기말 발표 준비  " });
    const renamed = lastList(sent).items.find((i) => i.id === opened.id);
    assert.equal(renamed.title, "기말 발표 준비", "앞뒤 공백은 떼고 저장한다");

    await chat.handle({ t: "chat_delete", id: opened.id });
    assert.equal(lastList(sent).items.length, 1);
    assert.equal(lastList(sent).currentId, null, "보던 대화를 지우면 빈 화면이 된다");
    assert.equal(fs.existsSync(path.join(dir, ".chat", `${opened.id}.jsonl`)), false);
    chat.close();
  });

  it("지난 대화를 열면 그때 주고받은 말을 그대로 되돌려 준다", async () => {
    const dir = workdir();
    const { chat, sent, waitFor } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");
    await chat.handle({ t: "chat", d: "포인터를 설명해 줘" });
    await waitFor((m) => m.e === "stop", "stop");

    const id = lastList(sent).items[0].id;
    await chat.handle({ t: "chat_new" });
    await chat.handle({ t: "chat_open", id });

    const history = [...sent].reverse().find((m) => m.e === "chat_history");
    assert.equal(history.id, id);
    assert.equal(history.title, "포인터를 설명해 줘");
    assert.equal(history.messages[0].role, "me");
    assert.equal(history.messages[0].text, "포인터를 설명해 줘");
    assert.equal(history.messages[1].role, "ai", "AI 답도 같이 돌아와야 한다");
    assert.ok(history.messages[1].text.length > 0);

    /*
     * 없는 대화(지운 대화)를 열라고 하면 빈 기록으로 답한다. 화면이 적어 둔
     * 대화 ID 를 지우게 하려는 것이다. 안내만 보내면 새로 고칠 때마다 같은
     * 안내가 뜨고 ID 는 그대로 남는다 (2026-12-04).
     */
    await chat.handle({ t: "chat_open", id: "0123456789ab" });
    const empty = [...sent].reverse().find((m) => m.e === "chat_history");
    assert.equal(empty.id, null);
    assert.deepEqual(empty.messages, []);
    chat.close();
  });

  it("세션 불러오기를 못 하는 AI 는 지난 대화 요약을 넘겨받는다", async () => {
    const dir = workdir();
    const { chat, sent, waitFor, texts } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");
    await chat.handle({ t: "chat", d: "구조체 정렬이 뭐야" });
    await waitFor((m) => m.e === "stop", "stop");

    const id = lastList(sent).items[0].id;
    // 다른 대화로 갔다가 돌아와서 이어 보냅니다.
    await chat.handle({ t: "chat_new" });
    await chat.handle({ t: "chat_open", id });
    await chat.handle({ t: "chat", d: "아까 것부터 이어서" });
    await waitFor((m) => m.e === "stop", "stop");

    // 가짜 에이전트가 받은 요약을 되읽어 줍니다. 즉 요약이 실제로 넘어갔다는 뜻입니다.
    assert.match(texts(), /인수인계 받았습니다/);
    assert.match(texts(), /구조체 정렬이 뭐야/);
    chat.close();
  });

  it("세션 불러오기를 하는 AI 는 지난 세션을 그대로 이어 받는다", async () => {
    const dir = workdir();
    clearMockEnv();
    process.env.MOCK_LOAD_SESSION = "1";
    const { chat, sent, waitFor } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");
    await chat.handle({ t: "chat", d: "트리 순회 알려 줘" });
    await waitFor((m) => m.e === "stop", "stop");

    const id = lastList(sent).items[0].id;
    assert.ok(lastList(sent).items[0].sessionId, "목록에 ACP 세션 ID 가 적혀 있어야 한다");

    await chat.handle({ t: "chat_new" });
    await chat.handle({ t: "chat_open", id });
    await chat.handle({ t: "chat", d: "이어받은 세션 알려 줘" });
    await waitFor((m) => m.e === "stop", "stop");

    const notices = sent.filter((m) => m.e === "notice").map((m) => m.text).join(" ");
    assert.match(notices, /그대로 이어 받았습니다/);
    clearMockEnv();
    chat.close();
  });
});


/*
 * X-2. AI 가 만든 결과물은 오른쪽 패널에 저절로 뜬다.
 *
 * W-3 · W-4 의 "패널은 기본으로 닫아 두고 업로드로는 열지 않는다" 는 그대로 두고,
 * **AI 가 만든 결과물** 하나만 예외로 둔다. 그 경계를 여기서 못박는다.
 */
describe("X-2 결과물 미리보기", () => {
  before(() => useMock());
  after(() => {
    clearMockEnv();
    for (const dir of dirs) {
      try {
        fs.rmSync(dir, { recursive: true, force: true });
      } catch (_) {}
    }
  });

  /** 패널을 열라고 보낸 파일만 추립니다. */
  const opened = (sent) => sent.filter((m) => m.e === "file" && m.artifact).map((m) => m.path);
  const touched = (sent) => sent.filter((m) => m.e === "file").map((m) => m.path);

  it("AI 가 만든 HTML 은 패널을 열고 카드로도 남는다", async () => {
    const dir = workdir();
    const { chat, sent, waitFor } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    await chat.handle({ t: "chat", d: "파일 만들어 줘: 요약.html" });
    await waitFor((m) => m.e === "stop", "stop");

    assert.deepEqual(opened(sent), ["요약.html"], "결과물이면 패널을 열어야 한다");
    const file = sent.find((m) => m.e === "file" && m.path === "요약.html");
    assert.equal(file.kind, "html");
    assert.equal(file.requested, false, "사용자가 누른 것은 아니다");

    // 대화 기록에도 결과물이 남아, 나중에 그 대화를 열면 카드가 다시 보인다.
    const log = fs
      .readdirSync(path.join(dir, ".chat"))
      .filter((name) => name.endsWith(".jsonl"))[0];
    const lines = fs
      .readFileSync(path.join(dir, ".chat", log), "utf8")
      .split("\n")
      .filter((line) => line.trim())
      .map((line) => JSON.parse(line));
    const answer = lines.find((line) => line.role === "ai");
    assert.deepEqual(answer.artifacts, ["요약.html"]);
    chat.close();
  });

  it("사용자가 올린 자료와 지침 파일로는 패널을 열지 않는다", async () => {
    const dir = workdir();
    const { chat, sent, waitFor } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    await chat.handle({
      t: "chat",
      d: "파일 만들어 줘: references/올린자료.html, SESSION.md, 보고서.pdf.md, 메모.txt",
    });
    await waitFor((m) => m.e === "stop", "stop");

    assert.deepEqual(opened(sent), [], "이것들로 패널이 열리면 W-4 가 되돌아간다");
    // 패널을 열지는 않아도 내용은 갈아 끼운다 (사용자가 패널을 열어 두었을 수 있다).
    assert.ok(touched(sent).includes("references/올린자료.html"));
    chat.close();
  });

  it("결과물이 여러 개면 마지막 것이 패널에 남고 카드는 하나씩 붙는다", async () => {
    const dir = workdir();
    const { chat, sent, waitFor } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    await chat.handle({ t: "chat", d: "파일 만들어 줘: 하나.html, 둘.md, 셋.svg" });
    await waitFor((m) => m.e === "stop", "stop");

    assert.deepEqual(opened(sent), ["하나.html", "둘.md", "셋.svg"]);
    const last = [...sent].reverse().find((m) => m.e === "file" && m.artifact);
    assert.equal(last.path, "셋.svg", "마지막 결과물이 패널에 남는다");
    chat.close();
  });

  it("같은 파일을 다시 고치면 패널 내용도 다시 보낸다", async () => {
    const dir = workdir();
    const { chat, sent, waitFor } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    await chat.handle({ t: "chat", d: "파일 만들어 줘: 요약.html" });
    await waitFor((m) => m.e === "stop", "stop");
    const first = opened(sent).length;
    assert.equal(first, 1);

    // handle 은 답이 끝나야 돌아옵니다. 따로 기다릴 것이 없습니다.
    await chat.handle({ t: "chat", d: "파일 만들어 줘: 요약.html" });

    assert.equal(opened(sent).length, first + 1, "고칠 때마다 패널이 새로 고쳐져야 한다");
    chat.close();
  });
});


/*
 * X-1. 어디가 느린지 재려면 먼저 기록이 있어야 한다.
 *
 * 기록에 대화 내용이 들어가면 안 된다. 대화는 AWS 를 거치지 않는다는 약속이
 * 기록 파일 때문에 흔들리면 안 되기 때문이다.
 */
describe("X-1 걸린 시간 기록", () => {
  before(() => useMock());
  after(() => {
    clearMockEnv();
    for (const dir of dirs) {
      try {
        fs.rmSync(dir, { recursive: true, force: true });
      } catch (_) {}
    }
  });

  const timingLines = (dir) =>
    fs
      .readFileSync(path.join(dir, ".chat", "timing.log"), "utf8")
      .split("\n")
      .filter((line) => line.trim())
      .map((line) => JSON.parse(line));

  it("대화 한 번마다 걸린 시간을 남긴다", async () => {
    const dir = workdir();
    const { chat, waitFor } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    await chat.handle({ t: "chat", d: "포인터가 뭐야?" });
    await waitFor((m) => m.e === "stop", "stop");

    const lines = timingLines(dir);
    const turn = lines[lines.length - 1];
    assert.equal(turn.tool, "claude-code");
    assert.equal(turn.auto, false);
    assert.ok(typeof turn.firstChunkMs === "number", "첫 글자까지 걸린 시간이 있어야 한다");
    assert.ok(turn.doneMs >= turn.firstChunkMs, "끝난 시각이 첫 글자보다 뒤여야 한다");
    assert.ok(turn.answerChars > 0);
    chat.close();
  });

  it("도구 호출마다 종류와 걸린 시간을 남긴다", async () => {
    const dir = workdir();
    const { chat, waitFor } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    await chat.handle({ t: "chat", d: "파일 만들어 줘: 요약.html" });
    await waitFor((m) => m.e === "stop", "stop");

    const turn = timingLines(dir).pop();
    assert.ok(turn.tools.length >= 1, "도구 호출이 기록돼야 한다");
    const call = turn.tools[0];
    assert.equal(typeof call.kind, "string");
    assert.equal(call.status, "completed");
    assert.ok(typeof call.startMs === "number");
    assert.ok(call.endMs >= call.startMs);
    chat.close();
  });

  it("기록에 주고받은 글은 넣지 않는다", async () => {
    const dir = workdir();
    const { chat, waitFor } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");

    await chat.handle({ t: "chat", d: "비밀번호는 hunter2 야" });
    await waitFor((m) => m.e === "stop", "stop");

    const raw = fs.readFileSync(path.join(dir, ".chat", "timing.log"), "utf8");
    assert.ok(!raw.includes("hunter2"), "보낸 글이 기록에 들어갔다");
    assert.ok(!raw.includes("비밀번호"), "보낸 글이 기록에 들어갔다");
    // 파일 경로도 넣지 않는다.
    assert.ok(!raw.includes("요약.html"));
    chat.close();
  });
});

/*
 * Z-1 (2026-12-04). 사용자가 겪은 일: 대화 두 번 → 결과물 링크를 눌러 다른
 * 주소로 이동 → 뒤로 가기 → 대화가 모두 사라졌다.
 *
 * 화면이 어느 대화를 되살릴지 적어 두는 일은 workspace.js 가 하고, 여기서는
 * 브릿지 쪽 약속만 본다. 되살릴 기록이 실제로 남는가, 되살린 뒤에 AI 를 고를
 * 때 인사가 끼어들지 않는가.
 */
describe("Z-1 대화 기록 복원", () => {
  before(() => useMock());
  after(() => clearMockEnv());

  it("답하는 도중에 창을 떠나도 그때까지 온 글이 남는다", async () => {
    const dir = workdir();
    process.env.MOCK_SLOW = "1";
    const first = openChat(dir);
    await first.chat.handle({ t: "switch", tool: "claude-code" });
    await first.waitFor((m) => m.e === "ready", "ready");

    // 답을 기다리지 않는다. 첫 조각이 오자마자 창을 떠난 것으로 본다.
    // AI 를 고를 때 온 인사 조각이 아니라, 이 질문에 대한 조각을 센다.
    const mark = first.sent.length;
    const asking = first.chat.handle({ t: "chat", d: "시험 범위 쉬운 설명 만들어 줘" });
    await new Promise((resolve, reject) => {
      const started = Date.now();
      const timer = setInterval(() => {
        if (first.sent.slice(mark).some((m) => m.e === "chunk")) {
          clearInterval(timer);
          resolve();
        } else if (Date.now() - started > 25000) {
          clearInterval(timer);
          reject(new Error("질문에 대한 조각을 기다리다 시간이 지났습니다"));
        }
      }, 20);
    });
    const id = [...first.sent].reverse().find((m) => m.e === "chats").currentId;
    first.chat.close();
    await asking.catch(() => {});
    delete process.env.MOCK_SLOW;

    // 돌아와서 그 대화를 다시 연다. 브릿지도 새로 붙은 상태다.
    const back = openChat(dir);
    await back.chat.handle({ t: "chat_open", id });
    const history = [...back.sent].reverse().find((m) => m.e === "chat_history");
    assert.equal(history.id, id);
    assert.equal(history.messages[0].text, "시험 범위 쉬운 설명 만들어 줘");
    const answer = history.messages[1];
    assert.ok(answer, "받던 답이 사라졌다");
    assert.equal(answer.role, "ai");
    assert.ok(answer.text.length > 0, "받던 답이 비어 있다");
    back.chat.close();
  });

  it("되살린 대화에서 AI 를 골라도 인사를 새로 하지 않는다", async () => {
    const dir = workdir();
    const { chat, sent, waitFor, texts } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");
    await chat.handle({ t: "chat", d: "포인터 설명해 줘" });
    await waitFor((m) => m.e === "stop", "stop");
    const id = [...sent].reverse().find((m) => m.e === "chats").currentId;
    chat.close();

    // 새로 고침한 뒤: 기록을 되살리고 나서 AI 를 고른다.
    const after = openChat(dir);
    await after.chat.handle({ t: "chat_open", id });
    await after.chat.handle({ t: "switch", tool: "claude-code" });
    await after.waitFor((m) => m.e === "ready", "ready");

    // 자동 인수인계는 사용자가 다음 질문을 보낼 때 한 번만 한다.
    assert.equal(after.events("chunk").length, 0, "묻지도 않았는데 AI 가 답했다");
    assert.ok(!after.texts().includes("SESSION.md"));
    void texts;

    // 이어서 보내면 그때 맥락이 넘어간다 (X-4 4번 (나)).
    await after.chat.handle({ t: "chat", d: "아까 것부터 이어서" });
    await after.waitFor((m) => m.e === "stop", "stop");
    assert.match(after.texts(), /포인터 설명해 줘/);
    after.chat.close();
  });
});

/*
 * Z-4 (2026-12-04). 생각 · 진행 설명 조각은 본문과 다른 길로 간다. 화면은 그것을
 * "작업 중…" 줄 안에 접어 두고, 기록에는 남기지 않는다.
 */
describe("Z-4 생각 조각", () => {
  before(() => useMock());
  after(() => clearMockEnv());

  it("생각 조각은 답과 따로 오고 기록에 남지 않는다", async () => {
    const dir = workdir();
    process.env.MOCK_THINK = "1";
    const { chat, waitFor, events, texts } = openChat(dir);
    await chat.handle({ t: "switch", tool: "claude-code" });
    await waitFor((m) => m.e === "ready", "ready");
    await chat.handle({ t: "chat", d: "시험 범위 설명해 줘" });
    await waitFor((m) => m.e === "stop", "stop");
    delete process.env.MOCK_THINK;

    const thoughts = events("thought").map((m) => m.text).join("");
    assert.match(thoughts, /먼저 범위를 살펴본다/, "생각 조각이 따로 오지 않았다");
    // 본문에 섞이지 않는다.
    assert.ok(!texts().includes("먼저 범위를 살펴본다"), "생각이 본문에 섞였다");

    // .chat/ 에도 남지 않는다.
    const files = fs.readdirSync(path.join(dir, ".chat"));
    const log = files.find((name) => name.endsWith(".jsonl"));
    const raw = fs.readFileSync(path.join(dir, ".chat", log), "utf8");
    assert.ok(!raw.includes("먼저 범위를 살펴본다"), "생각이 기록에 남았다");
    chat.close();
  });
});

/*
 * 대화 기록 보관 테스트 (X-4).
 *
 * 저장 · 불러오기 · 삭제 · 제목 자동 생성 · 경로 조작 차단을 확인합니다.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const chats = require(path.join(HERE, "..", "chats.js"));

function workspace() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "acp-chats-"));
}

test("대화를 만들고 메시지를 남기면 그대로 읽힌다", () => {
  const dir = workspace();
  const store = chats.createChatStore(dir);

  const entry = store.create();
  store.append(entry.id, { role: "me", text: "PDF 읽고 설명해 줘" });
  store.append(entry.id, { role: "ai", ai: "Claude Code", text: "읽었습니다." });

  const messages = store.read(entry.id);
  assert.equal(messages.length, 2);
  assert.equal(messages[0].role, "me");
  assert.equal(messages[1].ai, "Claude Code");
  // 올 때마다 바로 파일에 쓰여야 합니다. 브릿지가 꺼져도 남아야 하기 때문입니다.
  assert.ok(fs.existsSync(path.join(dir, ".chat", `${entry.id}.jsonl`)));
});

test("제목은 첫 질문 앞 30자로 저절로 정해진다", () => {
  const dir = workspace();
  const store = chats.createChatStore(dir);
  const entry = store.create();
  assert.equal(entry.title, "새 대화");

  store.append(entry.id, { role: "me", text: "가".repeat(50) });
  assert.equal(store.get(entry.id).title, "가".repeat(30) + "…");

  // 두 번째 질문으로 제목이 바뀌면 안 됩니다.
  store.append(entry.id, { role: "me", text: "다른 질문" });
  assert.equal(store.get(entry.id).title, "가".repeat(30) + "…");
});

test("이름을 바꾸고 지울 수 있다", () => {
  const dir = workspace();
  const store = chats.createChatStore(dir);
  const entry = store.create();
  store.append(entry.id, { role: "me", text: "처음" });

  store.rename(entry.id, "  기말고사 준비  ");
  assert.equal(store.get(entry.id).title, "기말고사 준비");

  store.remove(entry.id);
  assert.equal(store.get(entry.id), null);
  assert.equal(store.list().length, 0);
  assert.equal(fs.existsSync(path.join(dir, ".chat", `${entry.id}.jsonl`)), false);
});

test("목록은 최근에 쓴 대화가 위로 온다", async () => {
  const dir = workspace();
  const store = chats.createChatStore(dir);
  const first = store.create();
  store.append(first.id, { role: "me", text: "먼저" });
  await new Promise((r) => setTimeout(r, 10));
  const second = store.create();
  store.append(second.id, { role: "me", text: "나중" });

  assert.equal(store.list()[0].id, second.id);
});

test("경로 조작은 막는다", () => {
  const dir = workspace();
  const store = chats.createChatStore(dir);
  const outside = path.join(dir, "..", "몰래.jsonl");

  for (const bad of ["../몰래", "..", "/etc/passwd", "a".repeat(12) + "/../x", "ABCDEF123456"]) {
    assert.equal(store.get(bad), null, `${bad} 를 찾아 주면 안 된다`);
    assert.equal(store.read(bad).length, 0, `${bad} 를 읽어 주면 안 된다`);
    assert.doesNotThrow(() => store.append(bad, { role: "me", text: "x" }));
    assert.equal(store.remove(bad), false, `${bad} 를 지워 주면 안 된다`);
  }
  assert.equal(fs.existsSync(outside), false, "작업 폴더 밖에 파일이 생기면 안 된다");
});

test("최근 메시지 요약은 사람과 AI 를 구분해 적는다", () => {
  const dir = workspace();
  const store = chats.createChatStore(dir);
  const entry = store.create();
  store.append(entry.id, { role: "me", text: "표로 정리해 줘" });
  store.append(entry.id, { role: "ai", ai: "Codex", text: "정리했습니다." });

  const summary = store.recentSummary(entry.id, 10);
  assert.match(summary, /사용자: 표로 정리해 줘/);
  assert.match(summary, /Codex: 정리했습니다\./);
});

test("깨진 줄이 있어도 나머지는 읽힌다", () => {
  const dir = workspace();
  const store = chats.createChatStore(dir);
  const entry = store.create();
  store.append(entry.id, { role: "me", text: "하나" });
  fs.appendFileSync(path.join(dir, ".chat", `${entry.id}.jsonl`), "{깨진 줄\n", "utf8");
  store.append(entry.id, { role: "me", text: "둘" });

  const messages = store.read(entry.id);
  assert.equal(messages.length, 2);
  assert.equal(messages[1].text, "둘");
});

/*
 * ---------------------------------------------------------------------------
 * Z-1 (2026-12-04): 답하는 도중에 창을 떠나도 그때까지 온 글이 남아야 한다.
 *
 * 받는 중인 답은 jsonl 이 아니라 <대화ID>.partial.json 에 계속 덮어 쓴다.
 * 읽을 때 뒤에 붙여 돌려주고, 끝나면 지운다.
 * ---------------------------------------------------------------------------
 */

test("받는 중인 답은 끝나기 전에도 파일에 남는다", () => {
  const dir = workspace();
  const store = chats.createChatStore(dir);
  const entry = store.create();
  store.append(entry.id, { role: "me", text: "시험 범위 설명해 줘" });

  // 조각이 오는 중. 아직 끝나지 않았다.
  store.writePartial(entry.id, { role: "ai", ai: "Claude Code", text: "목차를 만들었고" });
  store.writePartial(entry.id, { role: "ai", ai: "Claude Code", text: "목차를 만들었고, 지금은" });

  const partialFile = path.join(dir, ".chat", `${entry.id}.partial.json`);
  assert.ok(fs.existsSync(partialFile), "받는 중인 답이 디스크에 없다");

  // 이 순간에 창을 떠났다가 돌아왔다고 본다.
  const messages = store.read(entry.id);
  assert.equal(messages.length, 2);
  assert.equal(messages[1].role, "ai");
  assert.equal(messages[1].text, "목차를 만들었고, 지금은");
  assert.equal(messages[1].partial, true);

  // 한 답이 여러 줄로 쌓이지 않는다. 끝난 메시지는 아직 하나뿐이다.
  const lines = fs
    .readFileSync(path.join(dir, ".chat", `${entry.id}.jsonl`), "utf8")
    .split("\n")
    .filter((line) => line.trim());
  assert.equal(lines.length, 1);
});

test("답이 끝나면 받는 중이던 글은 지워지고 한 줄만 남는다", () => {
  const dir = workspace();
  const store = chats.createChatStore(dir);
  const entry = store.create();
  store.writePartial(entry.id, { role: "ai", ai: "Codex", text: "거의 다" });
  store.append(entry.id, { role: "ai", ai: "Codex", text: "거의 다 됐습니다." });
  store.clearPartial(entry.id);

  const messages = store.read(entry.id);
  assert.equal(messages.length, 1);
  assert.equal(messages[0].text, "거의 다 됐습니다.");
  assert.equal(fs.existsSync(path.join(dir, ".chat", `${entry.id}.partial.json`)), false);
});

test("지우기 전에 멈춰 같은 글이 둘 다 남아도 한 번만 보인다", () => {
  const dir = workspace();
  const store = chats.createChatStore(dir);
  const entry = store.create();
  // 끝난 답을 적은 직후에 프로그램이 멈춘 상황: 둘 다 남아 있다.
  store.writePartial(entry.id, { role: "ai", ai: "Codex", text: "거의 다" });
  store.append(entry.id, { role: "ai", ai: "Codex", text: "거의 다 됐습니다." });

  const messages = store.read(entry.id);
  assert.equal(messages.length, 1, "같은 답이 두 번 보인다");
  assert.equal(messages[0].text, "거의 다 됐습니다.");
});

test("끊긴 답은 다음 질문보다 앞에 놓인다", () => {
  const dir = workspace();
  const store = chats.createChatStore(dir);
  const entry = store.create();
  store.append(entry.id, { role: "me", text: "첫 질문" });
  store.writePartial(entry.id, { role: "ai", ai: "Claude Code", text: "답하다 끊겼습니다" });

  // 사용자가 돌아와 다음 질문을 보낸다.
  assert.equal(store.promotePartial(entry.id), true);
  store.append(entry.id, { role: "me", text: "둘째 질문" });

  const messages = store.read(entry.id);
  assert.deepEqual(
    messages.map((m) => m.text),
    ["첫 질문", "답하다 끊겼습니다", "둘째 질문"]
  );
  assert.equal(messages[1].cut, true, "끊긴 답이라는 표시가 없다");
  assert.equal(fs.existsSync(path.join(dir, ".chat", `${entry.id}.partial.json`)), false);
});

test("대화를 지우면 받는 중이던 글도 사라진다", () => {
  const dir = workspace();
  const store = chats.createChatStore(dir);
  const entry = store.create();
  store.writePartial(entry.id, { role: "ai", ai: "Codex", text: "쓰던 중" });
  store.remove(entry.id);
  assert.equal(fs.existsSync(path.join(dir, ".chat", `${entry.id}.partial.json`)), false);
  assert.deepEqual(store.read(entry.id), []);
});

test("대화 ID 모양이 아니면 받는 중인 글도 건드리지 않는다", () => {
  const dir = workspace();
  const store = chats.createChatStore(dir);
  store.writePartial("../../남의것", { role: "ai", text: "끼어들기" });
  store.clearPartial("../../남의것");
  assert.equal(store.promotePartial("../../남의것"), false);
  const where = path.join(dir, ".chat");
  const left = fs.existsSync(where) ? fs.readdirSync(where) : [];
  assert.deepEqual(left.filter((name) => name.includes("남의것")), []);
});

/*
 * 브릿지 연결 규칙 테스트.
 *
 * 네 겹 중 세 겹을 여기서 확인합니다.
 *  - 허용 출처만 받는다
 *  - 6자리 연결 코드가 맞아야 받는다
 *  - 동시에 하나만 받는다
 * 그리고 "하나만" 이 **자리를 영원히 잠그지 않는지**도 확인합니다. 앞 창이 닫히면
 * 바로 다음 창이 들어올 수 있어야 새로 고침이 됩니다 (X-4).
 *
 * 127.0.0.1 만 듣는 것은 server.listen(PORT, "127.0.0.1") 로 고정돼 있습니다.
 */
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import WebSocket from "ws";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.join(HERE, "..");
const PORT = 18899;
const ORIGIN = `http://127.0.0.1:${PORT}`;

let child;
let token;

before(async () => {
  // --no-open 이 없으면 시험을 돌릴 때마다 진짜 브라우저 창이 뜹니다.
  child = spawn(process.execPath, [path.join(ROOT, "server.js"), "--no-open"], {
    cwd: ROOT,
    env: { ...process.env, ACP_PORT: String(PORT), ACP_ORIGIN: ORIGIN },
    stdio: ["ignore", "pipe", "pipe"],
  });
  token = await new Promise((resolve, reject) => {
    let buffer = "";
    const timer = setTimeout(() => reject(new Error("브릿지가 뜨지 않았습니다:\n" + buffer)), 20000);
    child.stdout.on("data", (chunk) => {
      buffer += String(chunk);
      const match = buffer.match(/연결 코드\s*:\s*([0-9a-f]{6})/);
      if (match) {
        clearTimeout(timer);
        resolve(match[1]);
      }
    });
    child.stderr.on("data", (chunk) => {
      buffer += String(chunk);
    });
  });
});

after(() => {
  if (child) child.kill();
});

/** 연결을 하나 열고 hello 를 받으면 성공, 닫히면 실패로 돌려줍니다. */
function open({ origin = ORIGIN, code = token } = {}) {
  return new Promise((resolve) => {
    const socket = new WebSocket(`ws://127.0.0.1:${PORT}?token=${code}&cols=80&rows=24`, {
      origin,
    });
    let settled = false;
    const done = (value) => {
      if (settled) return;
      settled = true;
      resolve({ ...value, socket });
    };
    socket.on("message", (raw) => {
      const text = String(raw);
      if (text.startsWith("{") && text.includes('"hello"')) done({ ok: true });
    });
    socket.on("close", (closeCode) => done({ ok: false, closeCode }));
    socket.on("error", () => done({ ok: false, closeCode: "error" }));
    setTimeout(() => done({ ok: false, closeCode: "timeout" }), 8000);
  });
}

/** 소켓이 실제로 닫힐 때까지 기다립니다. */
function closed(socket) {
  return new Promise((resolve) => {
    if (socket.readyState === WebSocket.CLOSED) return resolve();
    socket.on("close", resolve);
    socket.close();
    setTimeout(resolve, 2000);
  });
}

test("허용되지 않은 출처는 거절한다", async () => {
  const bad = await open({ origin: "http://evil.example" });
  assert.equal(bad.ok, false, "다른 사이트에서 붙을 수 있으면 안 된다");
  assert.equal(bad.closeCode, 1008);
});

test("연결 코드가 틀리면 거절한다", async () => {
  const bad = await open({ code: "000000" });
  assert.equal(bad.ok, false, "코드 없이 붙을 수 있으면 안 된다");
  assert.equal(bad.closeCode, 1008);
});

test("동시에 하나만 받고, 앞 창이 닫히면 자리가 바로 빈다", async () => {
  const first = await open();
  assert.equal(first.ok, true, "맞는 출처·코드면 붙어야 한다");

  const second = await open();
  assert.equal(second.ok, false, "두 번째 창은 거절해야 한다");
  assert.equal(second.closeCode, 1008);

  // 앞 창을 닫으면 다음 창이 들어올 수 있어야 한다. 이게 안 되면 새로 고침이 막힌다.
  await closed(first.socket);
  const third = await open();
  assert.equal(third.ok, true, "앞 창이 닫혔는데도 거절하면 새로 고침으로 못 돌아온다");
  await closed(third.socket);
});

/*
 * Z-1 (2026-12-04). 화면이 보내는 대화 기록 메시지가 실제로 브릿지에 닿는지.
 *
 * 닿지 않았다. server.js 의 허용 목록에 `chats` · `chat_open` 같은 종류가 빠져
 * 있어서 전부 조용히 버려졌다. chat.js 는 멀쩡했기 때문에 chat.js 를 직접 부르는
 * 시험으로는 잡히지 않았다. 그래서 여기서, 소켓을 통해 확인한다.
 */

/** 메시지를 보내고 바라는 답이 올 때까지 기다립니다. */
function ask(socket, message, match, label) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(`${label} 응답이 없습니다`)), 8000);
    socket.on("message", (raw) => {
      const text = String(raw);
      if (!text.startsWith("{")) return;
      let parsed;
      try {
        parsed = JSON.parse(text);
      } catch (_) {
        return;
      }
      if (!match(parsed)) return;
      clearTimeout(timer);
      resolve(parsed);
    });
    socket.send(JSON.stringify(message));
  });
}

test("대화 목록·복원 메시지가 브릿지에 닿는다", async () => {
  const first = await open();
  assert.equal(first.ok, true);
  const socket = first.socket;

  // 목록을 달라고 하면 목록이 온다.
  const list = await ask(socket, { t: "chats" }, (m) => m.e === "chats", "chats");
  assert.ok(Array.isArray(list.items), "목록이 배열이 아니다");

  // 새 대화를 만들고, 그 대화를 다시 열 수 있다. 새로 고침 뒤에 하는 일이 이것이다.
  const made = await ask(socket, { t: "chat_new" }, (m) => m.e === "chat_history", "chat_new");
  assert.ok(made.id, "새 대화 ID 가 없다");
  const opened = await ask(
    socket,
    { t: "chat_open", id: made.id },
    (m) => m.e === "chat_history" && m.id === made.id,
    "chat_open"
  );
  assert.deepEqual(opened.messages, []);

  // 이름을 바꾸고 지우는 길도 열려 있다.
  const renamed = await ask(
    socket,
    { t: "chat_rename", id: made.id, title: "시험 범위" },
    (m) => m.e === "chats" && m.items.some((i) => i.title === "시험 범위"),
    "chat_rename"
  );
  assert.ok(renamed);
  await ask(
    socket,
    { t: "chat_delete", id: made.id },
    (m) => m.e === "chats" && !m.items.some((i) => i.id === made.id),
    "chat_delete"
  );

  await closed(socket);
});

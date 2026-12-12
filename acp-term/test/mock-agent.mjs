/*
 * 시험용 가짜 에이전트.
 *
 * 진짜 Claude Code · Codex · Antigravity CLI 를 띄우지 않고 ACP 로만 붙어서,
 * 브릿지가 스트리밍 · 권한 · 전환 · 중단 · 미로그인을 제대로 다루는지 확인합니다.
 *
 * 환경변수로 행동을 바꿉니다.
 *   MOCK_LOGIN_FAIL=1   initialize 에서 로그인 오류를 내고 죽는다
 *   MOCK_NO_SAVE=1      저장을 시켜도 SESSION.md 를 건드리지 않는다
 *   MOCK_ASK=1          답하기 전에 권한을 먼저 묻는다 (명령 실행)
 *   MOCK_ASK=edit       작업 폴더 안 파일 쓰기 권한을 묻는다 (자동 허용돼야 함)
 *   MOCK_CONFIG=1       모델 · 생각 수준 고르기(configOptions)를 알린다
 *   MOCK_SLOW=1         중단을 시험할 수 있게 천천히 답한다
 *   MOCK_THINK=1        답 앞에 생각 조각을 몇 개 보낸다
 *   MOCK_NAME=...       답변에 넣을 이름 (어느 AI 인지 구별)
 *   MOCK_LOAD_SESSION=1 지난 세션 불러오기(session/load)를 지원한다고 알린다
 */

import fs from "node:fs";
import path from "node:path";
import { Readable, Writable } from "node:stream";
import { agent, methods, ndJsonStream, PROTOCOL_VERSION } from "@agentclientprotocol/sdk";

const NAME = process.env.MOCK_NAME || "mock";
const SESSION_FILE = "SESSION.md";

const app = agent({ name: NAME });
let cwd = process.cwd();
let cancelled = false;
/** session/load 로 되살린 세션 ID. 답변에 적어 브릿지 쪽에서 볼 수 있게 합니다. */
let loadedSession = null;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

app.onRequest(methods.agent.initialize, () => {
  if (process.env.MOCK_LOGIN_FAIL === "1") {
    // 진짜 프로그램이 로그인 안 된 채로 죽는 모습을 흉내 냅니다.
    process.stderr.write("Not authenticated. Please run login first.\n");
    setTimeout(() => process.exit(3), 10);
    throw new Error("Not authenticated");
  }
  return {
    protocolVersion: PROTOCOL_VERSION,
    agentCapabilities: {
      loadSession: process.env.MOCK_LOAD_SESSION === "1",
      // MOCK_IMAGES=1 이면 그림 첨부를 받는다고 알립니다.
      promptCapabilities: { image: process.env.MOCK_IMAGES === "1" },
    },
    agentInfo: { name: NAME, version: "0.0.1" },
  };
});

let config = [
  {
    id: "model",
    name: "Model",
    category: "model",
    type: "select",
    currentValue: "fast",
    options: [
      { value: "fast", name: "Mock Fast" },
      { value: "smart", name: "Mock Smart" },
    ],
  },
];

app.onRequest(methods.agent.session.new, ({ params }) => {
  cwd = params.cwd || cwd;
  const answer = { sessionId: `mock-${NAME}-1` };
  if (process.env.MOCK_CONFIG === "1") answer.configOptions = config;
  return answer;
});

app.onRequest(methods.agent.session.setConfigOption, ({ params }) => {
  config = config.map((option) =>
    option.id === params.configId ? { ...option, currentValue: params.value } : option
  );
  return { configOptions: config };
});

/*
 * 지난 세션 되살리기. MOCK_LOAD_SESSION=1 일 때만 받습니다. 우리가 내준 적 없는
 * ID 는 진짜 프로그램처럼 거절합니다. 브릿지가 그때 새 세션으로 넘어가는지
 * 보려는 것입니다.
 */
app.onRequest(methods.agent.session.load, ({ params }) => {
  if (process.env.MOCK_LOAD_SESSION !== "1") throw new Error("load not supported");
  if (params.sessionId !== `mock-${NAME}-1`) throw new Error("unknown session");
  cwd = params.cwd || cwd;
  loadedSession = params.sessionId;
  return {};
});

app.onNotification(methods.agent.session.cancel, () => {
  cancelled = true;
});

app.onRequest(methods.agent.session.prompt, async ({ params, client: cx }) => {
  cancelled = false;
  const sessionId = params.sessionId;
  const blocks = params.prompt || [];
  const text = blocks
    .map((block) => (block && block.type === "text" ? block.text : ""))
    .join(" ");
  const images = blocks.filter((block) => block && block.type === "image").length;

  const update = (u) => cx.notify(methods.client.session.update, { sessionId, update: u });
  const say = async (chunk) =>
    update({ sessionUpdate: "agent_message_chunk", content: { type: "text", text: chunk } });
  /* 생각 · 진행 설명 조각 (Z-4). 본문과 섞이지도, 기록에 남지도 않아야 한다. */
  const think = async (chunk) =>
    update({ sessionUpdate: "agent_thought_chunk", content: { type: "text", text: chunk } });

  // 전환할 때 자동으로 오는 저장 요청.
  if (text.includes("SESSION.md 규칙대로 저장")) {
    if (process.env.MOCK_NO_SAVE !== "1") {
      const file = path.join(cwd, SESSION_FILE);
      const before = fs.existsSync(file) ? fs.readFileSync(file, "utf8") : "# 작업 상태\n";
      await update({
        sessionUpdate: "tool_call",
        toolCallId: "t1",
        title: `${SESSION_FILE} 갱신`,
        kind: "edit",
        status: "in_progress",
        locations: [{ path: file }],
      });
      // 진짜 에이전트처럼 클라이언트에게 써 달라고 합니다. 권한 검사를 거칩니다.
      await cx.request(methods.client.fs.writeTextFile, {
        sessionId,
        path: file,
        content: before + `\n- ${NAME} 가 ${new Date().toISOString()} 에 저장했습니다.\n`,
      });
      await update({
        sessionUpdate: "tool_call_update",
        toolCallId: "t1",
        status: "completed",
      });
    }
    await say(`${NAME}: 저장했습니다.`);
    return { stopReason: "end_turn" };
  }

  /*
   * 결과물 만들기 (X-2). "HTML 요약 페이지 만들어 줘" 처럼 파일을 만들라는 말에
   * 진짜처럼 파일을 쓰고 도구 호출로 경로를 알립니다.
   *
   *   "파일 만들어 줘: 요약.html, references/몰래.html"
   * 처럼 쉼표로 여러 개를 줄 수 있습니다.
   */
  if (text.includes("파일 만들어 줘:")) {
    const names = text
      .split("파일 만들어 줘:")[1]
      .split(/[,\n]/)
      .map((piece) => piece.trim())
      .filter(Boolean);
    let n = 0;
    for (const name of names) {
      n += 1;
      const file = path.join(cwd, name);
      fs.mkdirSync(path.dirname(file), { recursive: true });
      await update({
        sessionUpdate: "tool_call",
        toolCallId: `a${n}`,
        title: `${name} 만들기`,
        kind: "edit",
        status: "in_progress",
        locations: [{ path: file }],
      });
      fs.writeFileSync(file, `<h1>${NAME}</h1>\n<p>${name}</p>\n`, "utf8");
      await update({
        sessionUpdate: "tool_call_update",
        toolCallId: `a${n}`,
        status: "completed",
      });
    }
    await say(`${NAME}: ${names.length}개 만들었습니다.`);
    return { stopReason: "end_turn" };
  }

  /*
   * 글 → 도구 → 글 (A-4). 진짜 에이전트처럼 도구 앞뒤로 본문을 나눠 보냅니다.
   * 문단 구분 없이 이어 붙이면 "읽는 중입니다.다 읽었습니다." 처럼 붙어 보입니다.
   */
  if (text.includes("읽고 말해 줘")) {
    await say("읽는 중입니다.");
    await update({ sessionUpdate: "tool_call", toolCallId: "r1", title: "GUIDE.md 읽기", kind: "read", status: "in_progress" });
    await update({ sessionUpdate: "tool_call_update", toolCallId: "r1", status: "completed" });
    await say("다 읽었습니다.");
    await say(" 끝.");
    return { stopReason: "end_turn" };
  }

  // 인수인계 (지난 대화 요약을 넘겨받는 경우). 받은 요약을 그대로 되읽어 줍니다.
  if (text.includes("직전 대화의 요약")) {
    const got = text
      .split("\n")
      .filter((line) => line.trim().startsWith("- "))
      .join(" ");
    await say(`${NAME}: 인수인계 받았습니다. ${got}`);
    return { stopReason: "end_turn" };
  }

  // 되살린 세션에서 왔는지 물어보는 말.
  if (text.includes("이어받은 세션")) {
    await say(`${NAME}: 되살린 세션은 ${loadedSession || "없음"} 입니다.`);
    return { stopReason: "end_turn" };
  }

  // 이어 하기 요청.
  if (text.includes("다음 할 일")) {
    await say(`${NAME}: SESSION.md 를 읽고 이어서 하겠습니다.`);
    return { stopReason: "end_turn" };
  }

  // 첨부가 붙어 오면 그 파일을 실제로 읽어 봅니다 (fs/read_text_file).
  const attached = [...text.matchAll(/(?:첨부|글자본): ?`([^`]+)`/g)].map((m) => m[1]);
  if (attached.length) {
    const read = [];
    for (const rel of attached) {
      if (/\.(png|jpg|jpeg|gif|webp|pdf)$/i.test(rel)) continue;
      try {
        const answer = await cx.request(methods.client.fs.readTextFile, {
          sessionId,
          path: path.join(cwd, rel),
        });
        read.push(String(answer.content || "").replace(/\s+/g, " ").slice(0, 120));
      } catch (error) {
        read.push(`읽기 실패: ${(error && error.message) || error}`);
      }
    }
    await say(`${NAME}: 자료를 읽었습니다. ${read.join(" / ")}`);
    if (images) await say(` (그림 ${images}장도 받았습니다)`);
    return { stopReason: "end_turn" };
  }

  if (process.env.MOCK_ASK === "1" || process.env.MOCK_ASK === "edit") {
    const answer = await cx.request(methods.client.session.requestPermission, {
      sessionId,
      toolCall: {
        toolCallId: "t9",
        title: process.env.MOCK_ASK === "edit" ? "Write 메모.md" : "명령을 실행할까요?",
        kind: process.env.MOCK_ASK === "edit" ? "edit" : "execute",
        status: "pending",
        locations: [{ path: path.join(cwd, "메모.md") }],
      },
      options: [
        { optionId: "yes", name: "허용", kind: "allow_once" },
        { optionId: "no", name: "거절", kind: "reject_once" },
      ],
    });
    const picked =
      answer.outcome && answer.outcome.outcome === "selected" ? answer.outcome.optionId : "cancelled";
    await say(`${NAME}: 권한 응답은 ${picked} 였습니다.`);
    return { stopReason: "end_turn" };
  }

  if (process.env.MOCK_CONFIG === "1") {
    const model = config[0].currentValue;
    await say(`${NAME}: 지금 모델은 ${model} 입니다. `);
  }

  await update({
    sessionUpdate: "plan",
    entries: [
      { content: "질문을 읽는다", priority: "high", status: "completed" },
      { content: "답을 쓴다", priority: "high", status: "in_progress" },
    ],
  });

  if (process.env.MOCK_THINK === "1") {
    for (const piece of ["먼저 ", "범위를 ", "살펴본다"]) await think(piece);
  }

  // 여러 조각으로 나눠 보내 스트리밍을 확인합니다.
  const pieces = [`${NAME}: `, "**", text.slice(0, 40), "**", " 라고 하셨군요.\n\n- 하나\n- 둘\n"];
  for (const piece of pieces) {
    if (cancelled) return { stopReason: "cancelled" };
    await say(piece);
    if (process.env.MOCK_SLOW === "1") await sleep(120);
  }
  return { stopReason: cancelled ? "cancelled" : "end_turn" };
});

const stream = ndJsonStream(Writable.toWeb(process.stdout), Readable.toWeb(process.stdin));
await app.connectWith(stream, async () => {
  await new Promise(() => {}); // 부모가 죽일 때까지 산다
});

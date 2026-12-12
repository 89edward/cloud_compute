/*
 * 채팅 탭의 일 처리: 한 번에 한 AI, 전환할 때 자동 인수인계, 대화 기록 보관.
 *
 * 이 파일은 브라우저와 직접 말하지 않습니다. server.js 가 WebSocket 으로 받은 것을
 * 넘겨 주고, send() 로 돌려줄 것을 받습니다. 덕분에 가짜 에이전트로 시험할 수 있습니다.
 */

"use strict";

const crypto = require("crypto");
const fs = require("fs");
const path = require("path");

const acp = require("./acp");
const uploads = require("./uploads");
const preview = require("./preview");
const chats = require("./chats");

const SESSION_FILE = "SESSION.md";

/** 도구 호출 종류를 사람 말로. 화면(workspace.js)과 같은 표를 씁니다. */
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
const CHAT_DIR = ".chat";
/** 내보내기로 한 번에 보내는 파일 크기 상한. */
const MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024;
/*
 * 화면에서 보고 고칠 수 있는 지침 파일 (2026-12-06). 진행 기록(SESSION.md)은
 * AI 끼리 넘겨주는 메모라 여기 넣지 않습니다.
 */
const GUIDE_FILES = ["GUIDE.md", "CLAUDE.md", "AGENTS.md", "GEMINI.md"];
const MAX_GUIDE_BYTES = 200 * 1024;
/*
 * 지침 화면은 기본 지침을 바꾸지 못하게 합니다 (2026-12-06). 사용자가 쓴 글은 아래 표시
 * 사이에만 들어갑니다. 저장할 때 표시 밖(기본 지침)이 그대로인지 여기서도 확인합니다.
 */
const USER_BLOCK = /<!-- 사용자 추가 -->[\s\S]*?<!-- \/사용자 추가 -->/g;
const USER_SECTION = /<!-- 사용자 소제목 -->[\s\S]*?<!-- \/사용자 소제목 -->/g;
function lockedPart(text) {
  return String(text).replace(USER_SECTION, " ").replace(USER_BLOCK, " ").replace(/\s+/g, " ").trim();
}

/** 전환할 때 지금 AI 에게 자동으로 보내는 말. */
const SAVE_PROMPT =
  "지금까지 상태를 SESSION.md 규칙대로 저장해. 목표 · 결정 · 진행 상황 · 다음 할 일을 갱신하고 " +
  "작업 기록에 한 줄 추가해.";

/**
 * 지난 대화를 다른 AI 로 이어 할 때 앞 내용을 넘기는 말 (X-4 4번 (나)).
 * 세션 자체를 불러오지 못할 때만 씁니다.
 */
function handoverPrompt(summary) {
  return [
    "GUIDE.md를 따르고, SESSION.md를 읽어서 하던 일을 이어서 해.",
    "아래는 직전 대화의 요약이다. 이미 한 말을 되풀이하지 말고 이어서 하라.",
    "",
    summary,
    "",
    "읽었으면 '이어서 ○○부터 하겠습니다' 처럼 1~2문장으로만 답하라.",
  ].join("\n");
}

/** 전환한 뒤 새 AI 에게 자동으로 보내는 말. */
const RESUME_PROMPT =
  "GUIDE.md를 따르고, SESSION.md를 읽어서 '다음 할 일'부터 이어서 해. " +
  "SESSION.md를 읽었으면 '이어서 ○○부터 하겠습니다' 처럼 1~2문장으로만 답하라. " +
  "계획이나 설명을 다시 늘어놓지 말고, 사용자가 물으면 그때 자세히 답하라.";

function hashOf(text) {
  return crypto.createHash("sha256").update(text || "", "utf8").digest("hex");
}

/** SESSION.md 의 수정 시각과 내용 해시. 없으면 null. */
function sessionStamp(workdir) {
  const file = path.join(workdir, SESSION_FILE);
  try {
    const stat = fs.statSync(file);
    return { mtimeMs: stat.mtimeMs, hash: hashOf(fs.readFileSync(file, "utf8")) };
  } catch (_) {
    return null;
  }
}

/** SESSION.md 의 "다음 할 일" 첫 줄. 전환 구분선에 씁니다. */
function nextStep(workdir) {
  try {
    const text = fs.readFileSync(path.join(workdir, SESSION_FILE), "utf8");
    const match = text.match(/^## 다음 할 일\s*$([\s\S]*?)(?=^## |\s*$(?![\s\S]))/m);
    if (!match) return "";
    const line = match[1]
      .split("\n")
      .map((l) => l.replace(/^[-*]\s*/, "").trim())
      .find((l) => l.length > 0);
    return (line || "").slice(0, 120);
  } catch (_) {
    return "";
  }
}

/**
 * 로그인이 안 됐을 때 나는 오류인지 가늠합니다.
 *
 * 공식 프로그램마다 문구가 달라 정확히 가를 수 없습니다. 아니라고 잘못 짚으면
 * 그냥 오류로 보이므로, 맞다고 잘못 짚는 쪽보다 안전합니다.
 */
function looksLikeLogin(message) {
  return /login|log in|auth|sign in|signin|unauthor|credential|api key|not authenticated/i.test(
    String(message || "")
  );
}

function loginHint(tool) {
  if (tool === "claude-code") return "claude";
  if (tool === "codex") return "codex";
  return "agy";
}

/**
 * 채팅 세션 관리자.
 *
 * @param {object} options
 * @param {string} options.workdir  작업 폴더 (ZIP을 푼 폴더)
 * @param {(message: object) => void} options.send  브라우저로 보낼 때
 * @param {typeof acp.startAcpSession} [options.start]  시험용 주입
 */
function createChat({ workdir, send, start = acp.startAcpSession, previewUrl = null }) {
  /** @type {object|null} 지금 붙어 있는 AI */
  let active = null;
  /** 지금 응답을 받는 중인지 */
  let busy = false;
  /** 화면에서 고친 지침 파일. 다음 질문에 다시 읽으라고 알립니다. */
  const changedGuides = new Set();
  /** 지금 차례가 자동으로 보낸 말(저장 · 인수인계)인지 */
  let autoTurn = false;
  /** 이 창에서 사용자가 한 번이라도 말을 걸었는지 (전환 시 저장을 건너뛸지 판단) */
  let hadConversation = false;
  /** 저장이 안 됐을 때 사용자의 답을 기다리는 중 */
  let pendingSwitch = null;

  /** 대화 기록 보관소 (.chat/). */
  const store = chats.createChatStore(workdir);
  /** 지금 이어 가고 있는 대화 ID. 첫 메시지 때 만들어집니다. */
  let currentId = null;
  /** 지난 대화를 골라 열었고 아직 첫 메시지를 안 보낸 상태인지. */
  let pendingResume = null;
  /** 이번 차례에 생긴 도구 호출과 결과물. 답변 한 줄과 함께 저장합니다. */
  let turnTools = new Map();
  let turnArtifacts = [];

  function emit(event) {
    send({ t: "acp", ...event });
  }

  // --------------------------------------------------------- 대화 기록 보관

  /**
   * 지금 붙어 있는 AI 와 그 ACP 세션을 이 대화에 적어 둡니다. 나중에 이 대화를
   * 다시 열었을 때 "같은 AI 의 같은 세션" 인지 보고 그대로 이어 받습니다 (X-4 4번 (가)).
   */
  function stampSession() {
    if (!currentId || !active) return;
    store.update(currentId, {
      lastAi: active.label,
      lastTool: active.tool,
      sessionId: active.sessionId,
    });
  }

  /** 대화가 없으면 하나 만듭니다. */
  function ensureConversation() {
    if (currentId && store.get(currentId)) return currentId;
    const entry = store.create();
    currentId = entry.id;
    // AI 를 먼저 고른 뒤 첫 질문을 보내는 흐름이 보통입니다. 그 세션을 바로 적어 둡니다.
    stampSession();
    sendList();
    return currentId;
  }

  /** 목록을 브라우저로 보냅니다. */
  function sendList() {
    try {
      emit({ e: "chats", items: store.list(), currentId });
    } catch (error) {
      emit({ e: "notice", text: `대화 목록을 읽지 못했습니다: ${(error && error.message) || error}` });
    }
  }

  /**
   * 메시지 한 줄을 .chat/<대화ID>.jsonl 에 남깁니다. 올 때마다 바로 씁니다.
   * AI 에게 자동으로 주지 않습니다. 기록을 못 남겨도 대화는 계속합니다.
   */
  function record(role, text, extra = {}) {
    const hasFiles = Array.isArray(extra.files) && extra.files.length > 0;
    if (!text && !hasFiles) return;
    try {
      ensureConversation();
      store.append(currentId, {
        role: role === "나" ? "me" : "ai",
        ai: role === "나" ? null : role,
        tool: role === "나" ? null : (active && active.tool) || null,
        text: String(text || ""),
        ...extra,
      });
      sendList();
    } catch (_) {
      /* 기록을 못 남겨도 대화는 계속합니다. */
    }
  }

  /*
   * 받는 중인 답을 .chat/ 에 적어 둡니다 (2026-12-04).
   *
   * 답이 끝날 때 한 번만 적으면, 10분 걸리는 답을 보다가 다른 주소로 간
   * 사용자는 그때까지 온 글을 전부 잃습니다. 그래서 조각이 올 때마다 적습니다.
   *
   * 다만 조각은 글자 몇 개씩 수백 번 옵니다. 그때마다 디스크에 쓰면 답이 느려
   * 집니다. 마지막으로 쓴 지 얼마 안 됐으면 타이머에 맡기고 넘어갑니다.
   */
  const PARTIAL_SAVE_MS = 400;
  let partialTimer = null;
  let partialAt = 0;

  function savePartial() {
    if (!currentId || !answer || autoTurn) return;
    const now = Date.now();
    const wait = PARTIAL_SAVE_MS - (now - partialAt);
    if (wait > 0) {
      if (!partialTimer) partialTimer = setTimeout(flushPartial, wait);
      return;
    }
    flushPartial();
  }

  function stopPartialTimer() {
    if (partialTimer) {
      clearTimeout(partialTimer);
      partialTimer = null;
    }
  }

  function flushPartial() {
    stopPartialTimer();
    if (!currentId || !answer || autoTurn) return;
    partialAt = Date.now();
    store.writePartial(currentId, {
      role: "ai",
      ai: (active && active.label) || null,
      tool: (active && active.tool) || null,
      text: answer,
    });
  }

  /** 받는 중인 답을 더 적지 않고 지웁니다. 끝난 답은 jsonl 에 들어갑니다. */
  function dropPartial() {
    stopPartialTimer();
    if (currentId) store.clearPartial(currentId);
  }

  /*
   * 이번 차례에 걸린 시간 (X-1). 어디가 느린지 재려는 것입니다.
   * 보낸 글과 답은 넣지 않습니다.
   */
  let turnClock = null;

  /** 보낸 때부터 지금까지 걸린 밀리초. */
  function since() {
    return turnClock ? Date.now() - turnClock.start : 0;
  }

  /** 이번 차례의 도구 호출을 "읽기 3 · 쓰기 1" 한 줄로 줄입니다 (W-1). */
  function toolSummary() {
    const items = [...turnTools.values()];
    if (!items.length) return null;
    const counts = new Map();
    for (const item of items) counts.set(item.kind, (counts.get(item.kind) || 0) + 1);
    return {
      summary: [...counts].map(([kind, n]) => `${kind} ${n}`).join(" · "),
      failed: items.filter((item) => item.status === "failed").length,
      total: items.length,
    };
  }

  // ------------------------------------------------------------ ACP 이벤트

  /** 지금 답변에 쌓인 글. 기록용입니다. */
  let answer = "";
  /** 본문 사이에 도구 호출이 끼었는지. 다음 본문 조각 앞에 빈 줄을 넣습니다 (A-4). */
  let breakBeforeNext = false;
  /** 연결 시도마다 1씩 올립니다. 버린 연결이 뒤늦게 보내는 이벤트를 무시하려는 것입니다. */
  let generation = 0;

  function onEvent(event) {
    if (event.kind === "update") {
      const update = event.update || {};
      const kind = update.sessionUpdate;

      if (kind === "agent_message_chunk" || kind === "agent_thought_chunk") {
        let text = update.content && update.content.type === "text" ? update.content.text : "";
        if (!text) return;
        if (kind === "agent_message_chunk") {
          /*
           * 도구 호출을 사이에 둔 본문은 문단을 나눕니다 (A-4, 2026-12-05).
           * 실제로 "읽는 중입니다.All manageable. Reading them.일정 섹션을 채웠습니다."
           * 처럼 앞뒤 글이 띄어쓰기도 없이 붙어 보였다. 화면과 .chat/ 기록에 같은
           * 글이 가도록 여기서 한 번만 넣는다.
           */
          if (breakBeforeNext && answer && !/\n\s*\n\s*$/.test(answer) && !/^\s*\n/.test(text)) {
            text = "\n\n" + text;
          }
          breakBeforeNext = false;
          answer += text;
          // 첫 글자가 언제 왔는지가 체감 속도를 좌우합니다.
          if (turnClock && turnClock.firstChunkMs === null) turnClock.firstChunkMs = since();
          savePartial();
        }
        emit({ e: kind === "agent_message_chunk" ? "chunk" : "thought", text });
        return;
      }
      if (kind === "tool_call" || kind === "tool_call_update") {
        if (answer) breakBeforeNext = true;
        const known = turnTools.get(update.toolCallId);
        /*
         * 끝났다는 소식(tool_call_update)에는 파일 경로를 안 싣는 AI 가 있습니다.
         * 시작할 때 받은 경로를 기억해 두었다가 그때 씁니다. 안 그러면 결과물이
         * 만들어졌는데도 미리보기에 아무것도 뜨지 않습니다.
         */
        const paths = (update.locations || []).map((l) => l && l.path).filter(Boolean);
        const where = paths.length ? paths : (known && known.paths) || [];
        turnTools.set(update.toolCallId, {
          kind: TOOL_KIND_NAME[update.kind] || (known && known.kind) || "작업",
          status: update.status || "pending",
          paths: where,
          startMs: known && known.startMs !== undefined ? known.startMs : since(),
          endMs:
            update.status === "completed" || update.status === "failed"
              ? since()
              : (known && known.endMs) ?? null,
        });
        emit({
          e: "tool",
          id: update.toolCallId,
          title: update.title,
          toolKind: update.kind,
          status: update.status,
          paths: where,
        });
        // 파일을 쓰고 끝났으면 오른쪽 미리보기에 바로 띄웁니다.
        if (update.status === "completed") {
          for (const p of where) {
            // 결과물이면 패널을 열고 카드도 답니다 (X-2).
            if (!noteArtifact(p)) showFile(p);
          }
        }
        return;
      }
      if (kind === "plan" || kind === "plan_update") {
        emit({ e: "plan", entries: update.entries || [] });
        return;
      }
      if (kind === "notice") {
        emit({ e: "notice", text: String(update.text || update.message || "") });
      }
      return;
    }

    if (event.kind === "permission") {
      emit({ e: "perm", id: event.id, title: event.title, paths: event.paths, options: event.options });
      return;
    }
    if (event.kind === "permission_auto") {
      // 작업 폴더 안 파일 읽기 · 쓰기 자동 허용은 조용히 넘어갑니다. 작업 줄에 이미 보입니다.
      if (event.paths) return;
      emit({ e: "notice", text: `${SESSION_FILE} 저장을 자동으로 허용했습니다.` });
      return;
    }
    if (event.kind === "config") {
      emit({ e: "config", tool: active && active.tool, options: event.config || [] });
      return;
    }
    if (event.kind === "closed") {
      active = null;
      busy = false;
      emit({ e: "closed", text: event.stderr || "" });
    }
  }

  // ------------------------------------------------------------- 연결·전환

  async function connect(tool, { resumeSessionId = null } = {}) {
    if (active) {
      active.close();
      active = null;
    }
    const mine = ++generation;
    const scoped = (event) => {
      if (mine !== generation) return; // 이미 버린 연결
      onEvent(event);
    };
    emit({ e: "connecting", tool, label: acp.toolLabel(tool), command: acp.commandFor(tool) });
    // 어댑터가 아직 없으면 처음 한 번만 받아 둔다. 다음부터는 바로 뜬다.
    await acp.ensureAdapter(tool, () =>
      emit({ e: "connecting", tool, label: acp.toolLabel(tool), preparing: true })
    );
    const session = await start({ tool, workdir, onEvent: scoped, resumeSessionId });
    if (mine !== generation) {
      session.close();
      throw new Error("연결이 취소됐습니다.");
    }
    active = session;
    // 이 대화가 어느 AI 의 어떤 세션으로 이어졌는지 적어 둡니다. 다음에 이어 할 때 씁니다.
    if (currentId) {
      stampSession();
      sendList();
    }
    emit({ e: "ready", tool, label: session.label, sessionId: session.sessionId });
    emit({ e: "config", tool, options: session.config || [] });
    return session;
  }

  /** 한 번 보내고 끝날 때까지 기다립니다. */
  async function runPrompt(blocks, { auto = false } = {}) {
    busy = true;
    answer = "";
    breakBeforeNext = false;
    turnTools = new Map();
    turnArtifacts = [];
    turnClock = { start: Date.now(), firstChunkMs: null };
    // 자동으로 보낸 말(저장 · 인수인계)의 답은 기록하지 않습니다. 받는 중인
    // 답도 적어 두지 않습니다.
    autoTurn = auto;
    emit({ e: "busy", on: true });
    try {
      const stopReason = await active.prompt(blocks);
      recordTiming({ auto, stopReason });
      // 답이 끝났으면 쓰기도 끝났습니다. 기다리던 결과물은 지금 엽니다 (A-3).
      flushSettling();
      emit({ e: "stop", stopReason });
      if (!auto) {
        const tools = toolSummary();
        record(active.label, answer, {
          ...(tools ? { tools } : {}),
          ...(turnArtifacts.length ? { artifacts: turnArtifacts.slice() } : {}),
        });
      }
      // 답이 끝났습니다. 끝난 답은 위에서 jsonl 에 한 줄로 적혔으니, 받는
      // 중이던 글은 지웁니다.
      dropPartial();
      return stopReason;
    } catch (error) {
      recordTiming({ auto, stopReason: "error" });
      /*
       * 여기서 받는 중이던 글을 지우지 않습니다. 끊긴 까닭이 보통 "사용자가
       * 창을 떠났다" 이기 때문입니다. 지우면 돌아온 사용자가 그때까지 온 글을
       * 잃습니다. 타이머만 멈추고 파일은 그대로 둡니다.
       */
      stopPartialTimer();
      throw error;
    } finally {
      autoTurn = false;
      busy = false;
      turnClock = null;
      emit({ e: "busy", on: false });
    }
  }

  /** 이번 차례에 걸린 시간을 .chat/timing.log 에 한 줄 남깁니다 (X-1). */
  function recordTiming({ auto, stopReason }) {
    if (!turnClock) return;
    store.appendTiming({
      tool: (active && active.tool) || null,
      auto: Boolean(auto),
      stopReason: String(stopReason || ""),
      firstChunkMs: turnClock.firstChunkMs,
      doneMs: since(),
      answerChars: answer.length,
      tools: [...turnTools.values()].map((item) => ({
        kind: item.kind,
        status: item.status,
        startMs: item.startMs ?? null,
        endMs: item.endMs ?? null,
      })),
    });
  }

  /**
   * 1~4단계: 지금 AI 에게 저장을 시키고 SESSION.md 가 실제로 바뀌었는지 본다.
   * @returns {"saved"|"unchanged"|"skipped"|"cancelled"}
   */
  async function saveState() {
    if (!active || !hadConversation) return "skipped";
    const before = sessionStamp(workdir);
    emit({ e: "divider", text: `${active.label} 에게 저장을 요청합니다.` });

    active.setAutoAllowSessionWrite(true);
    let stopReason;
    try {
      stopReason = await runPrompt(SAVE_PROMPT, { auto: true });
    } finally {
      active.setAutoAllowSessionWrite(false);
    }
    if (stopReason === "cancelled") return "cancelled";

    const after = sessionStamp(workdir);
    const changed =
      after && (!before || after.hash !== before.hash || after.mtimeMs !== before.mtimeMs);
    return changed ? "saved" : "unchanged";
  }

  /** 5~7단계: 새 AI 를 열고 이어서 하라고 시킨다. */
  async function switchTo(tool, { saved }) {
    const from = active ? active.label : null;
    const fromTool = active ? active.tool : null;
    const step = nextStep(workdir);
    try {
      await connect(tool);
    } catch (error) {
      const message = error && error.message ? error.message : String(error);
      if (looksLikeLogin(message)) {
        emit({
          e: "login_needed",
          tool,
          label: acp.toolLabel(tool),
          command: loginHint(tool),
          text: `${acp.toolLabel(tool)} 에 로그인되어 있지 않습니다. [터미널] 탭에서 로그인한 뒤 다시 시도하세요.`,
        });
      } else {
        emit({ e: "error", text: message });
      }
      // 원래 쓰던 AI 로 돌아갑니다.
      if (fromTool) {
        try {
          await connect(fromTool);
        } catch (backError) {
          emit({
            e: "error",
            text: `${acp.toolLabel(fromTool)} 로 돌아가지 못했습니다: ${
              (backError && backError.message) || backError
            }`,
          });
        }
      }
      return false;
    }

    emit({
      e: "divider",
      text:
        (from ? `${from} → ${active.label} 전환` : `${active.label} 시작`) +
        (saved === "unchanged" ? " · 저장 없이" : "") +
        (step ? ` · 다음 할 일: ${step}` : ""),
    });

    /*
     * 되살린 대화를 보고 있는 중이면 인사를 시키지 않습니다 (2026-12-04).
     *
     * 새로 고침하거나 뒤로 가기로 돌아오면 화면은 지난 대화를 되살립니다.
     * 그 뒤에 AI 를 고를 때마다 "이어서 ○○부터 하겠습니다" 가 한 줄 붙으면,
     * 사용자가 한 적 없는 말이 대화에 쌓입니다. 이어 받는 일은 사용자가 다음
     * 질문을 보낼 때 `resumeIfNeeded` 가 한 번만 합니다 (X-4 4번 (가)/(나)).
     */
    if (pendingResume) {
      emit({ e: "notice", text: "지난 대화를 이어서 쓸 수 있습니다. 그대로 물어보세요." });
      return true;
    }

    await runPrompt(RESUME_PROMPT, { auto: true });
    return true;
  }

  // ----------------------------------------------------------- 미리보기

  /** 방금 띄운 파일. 같은 파일이 연달아 오면 한 번만 보냅니다. */
  let lastShown = "";
  /** 창이 닫혔는지. 닫힌 뒤에 늦게 도는 타이머가 아무것도 보내지 않게 합니다. */
  let closedChat = false;

  /** 결과물(대화별)과 자료(references/) 목록. */
  function library() {
    const exists = (rel) => {
      const full = preview.resolveInside(workdir, rel);
      try {
        return full ? fs.statSync(full) : null;
      } catch (_) {
        return null;
      }
    };
    const seen = new Set();
    const groups = [];
    for (const item of store.list()) {
      const files = [];
      for (const message of store.read(item.id)) {
        for (const art of message.artifacts || []) {
          const rel = toRelative(typeof art === "string" ? art : art && art.path);
          if (!rel || files.some((f) => f.path === rel)) continue;
          const stat = exists(rel);
          if (!stat) continue;
          files.push({ path: rel, bytes: stat.size, mtimeMs: stat.mtimeMs });
          seen.add(rel);
        }
      }
      if (files.length) groups.push({ id: item.id, title: item.title, updatedAt: item.updatedAt, files });
    }
    // 대화에 묶이지 않은 결과물(결과물/ 폴더 등)도 빠뜨리지 않습니다.
    const all = preview.listFiles(workdir);
    const loose = all
      .filter((f) => !seen.has(f.path) && (isArtifact(f.path) || f.path.startsWith("결과물/")))
      .map((f) => ({ path: f.path, bytes: f.bytes, mtimeMs: f.mtimeMs }));
    if (loose.length) groups.push({ id: null, title: "대화에 묶이지 않은 결과물", files: loose });
    const refs = all
      .filter((f) => f.path.startsWith("references/"))
      // AI 용 글자본(원본 이름 + .md)은 숨깁니다 (W-4).
      .filter((f) => !(/\.md$/i.test(f.path) && all.some((o) => o.path === f.path.replace(/\.md$/i, ""))))
      .map((f) => ({ path: f.path, bytes: f.bytes, mtimeMs: f.mtimeMs }));
    return { groups, refs };
  }

  function showFile(target, { force = false, artifact = false, place = "side" } = {}) {
    try {
      const file = preview.readPreview(workdir, toRelative(target));
      const stamp = `${file.path}:${file.bytes}`;
      if (!force && !artifact && stamp === lastShown) return;
      lastShown = stamp;
      /*
       * HTML 은 미리보기 전용 서버 주소를 함께 보냅니다 (A-3). 화면은 이 주소가 있으면
       * 그것으로 띄우고, 없으면(포트를 못 열었을 때) 예전처럼 srcdoc 으로 띄웁니다.
       */
      if ((file.kind === "html" || file.kind === "pdf") && typeof previewUrl === "function") {
        const url = previewUrl(file.path);
        if (url) file.previewUrl = url;
      }
      /*
       * 패널을 여는 경우는 둘뿐입니다 (W-3 · W-4 유지 + X-2 예외).
       *  - force    : 사용자가 파일 이름을 눌렀다.
       *  - artifact : AI 가 결과물 파일을 만들거나 고쳤다.
       * 사용자가 올린 자료나 지침 파일이 바뀐 것으로는 열지 않습니다.
       */
      emit({ e: "file", requested: force, artifact, place: place === "main" ? "main" : "side", ...file });
    } catch (error) {
      if (force) emit({ e: "file_error", path: String(target), text: String((error && error.message) || error) });
    }
  }

  /** 결과물로 쳐서 자동으로 보여 줄 확장자 (X-2 2번). */
  const ARTIFACT_EXT = new Set([".html", ".htm", ".md", ".svg", ".png", ".jpg", ".jpeg", ".pdf"]);

  /** 결과물이 아닌 것. 지침 · 사용자가 올린 자료 · 우리 것. */
  const NOT_ARTIFACT = new Set([
    "SESSION.md",
    "GUIDE.md",
    "CLAUDE.md",
    "AGENTS.md",
    "GEMINI.md",
    "README.md",
  ]);

  /**
   * AI 가 만든 "결과물" 인지 봅니다.
   *
   * 결과물이면 오른쪽 패널을 자동으로 엽니다. 사용자가 올린 자료(references/)와
   * PDF 글자본(*.pdf.md), 대화 기록(.chat/), 브릿지 코드(acp-term/)는 아닙니다.
   * 이것들로 패널이 열리면 W-4 에서 고친 문제가 되돌아갑니다.
   */
  function isArtifact(relativePath) {
    // 윈도우 경로(역슬래시)로 와도 같은 모양으로 봅니다.
    const rel = String(relativePath || "")
      .split("\\")
      .join("/")
      .replace(/^\.\//, "");
    if (!rel || rel.startsWith("../")) return false;
    const first = rel.split("/")[0];
    if (["references", ".chat", "acp-term", "node_modules"].includes(first)) return false;
    if (first.startsWith(".")) return false;
    if (/\.pdf\.md$/i.test(rel)) return false;
    const name = rel.split("/").pop();
    if (NOT_ARTIFACT.has(name)) return false;
    const dot = name.lastIndexOf(".");
    if (dot < 0) return false;
    return ARTIFACT_EXT.has(name.slice(dot).toLowerCase());
  }

  /**
   * 결과물 하나를 기억하고 패널에 띄웁니다. 같은 파일을 여러 번 고쳐도 카드는
   * 하나만 답니다. 여러 개면 마지막 것이 패널에 남습니다 (X-2 3번).
   */
  function noteArtifact(target) {
    const rel = toRelative(target);
    if (!isArtifact(rel)) return false;
    if (!turnArtifacts.includes(rel)) turnArtifacts.push(rel);
    showWhenSettled(rel);
    return true;
  }

  /*
   * 다 쓴 뒤에만 패널을 엽니다 (A-3, 2026-12-05).
   *
   * 실제로 난 일: 패널이 잠깐 빈칸으로 열렸다가 아무것도 안 보였다. AI 가 파일을
   * 쓰는 도중(0바이트 · 반쯤 쓴 상태)에 열었기 때문이다. 크기가 0 보다 크고 0.5초
   * 동안 변하지 않을 때까지 기다렸다가 엽니다. 너무 오래 바뀌면(약 5초) 그때 상태로
   * 엽니다.
   */
  const settling = new Map();
  const SETTLE_MS = 500;
  const SETTLE_TRIES = 10;

  function sizeOf(rel) {
    try {
      const full = preview.resolveInside(workdir, rel);
      return full ? fs.statSync(full).size : -1;
    } catch (_) {
      return -1;
    }
  }

  /** 답이 끝났을 때: 기다리던 결과물을 바로 엽니다. 크기 0 인 것은 열지 않습니다. */
  function flushSettling() {
    for (const [rel, timer] of settling) {
      clearTimeout(timer);
      settling.delete(rel);
      if (sizeOf(rel) > 0) showFile(rel, { artifact: true });
    }
  }

  function showWhenSettled(rel, tries = 0, last = sizeOf(rel)) {
    clearTimeout(settling.get(rel));
    settling.set(
      rel,
      setTimeout(() => {
        settling.delete(rel);
        if (closedChat) return;
        const now = sizeOf(rel);
        if (now > 0 && now === last) {
          showFile(rel, { artifact: true });
          return;
        }
        if (tries + 1 >= SETTLE_TRIES) {
          if (now > 0) showFile(rel, { artifact: true });
          return;
        }
        showWhenSettled(rel, tries + 1, now);
      }, SETTLE_MS)
    );
  }

  /** 절대 경로로 와도 작업 폴더 기준 상대 경로로 바꿉니다. */
  function toRelative(target) {
    const text = String(target || "");
    if (!path.isAbsolute(text)) return text;
    const rel = path.relative(path.resolve(workdir), text);
    return rel.split(path.sep).join("/");
  }

  // --------------------------------------------------------------- 첨부

  /** 이번 창에서 올린 파일. 경로와 종류를 기억했다가 메시지에 붙입니다. */
  const uploaded = new Map();

  /**
   * 보낼 내용을 ACP 블록으로 만듭니다.
   *
   * 자료는 이미 references/ 에 있으므로 경로를 글로 알려 줍니다. 그래야 AI 를
   * 바꿔도 다음 AI 가 같은 파일을 읽습니다. 이미지는 그 AI 가 받는다고 할 때만
   * 그림으로도 같이 보냅니다.
   */
  function blocksFor(text, attachments) {
    const picked = (attachments || [])
      .map((p) => uploaded.get(p))
      .filter(Boolean);
    if (!picked.length) return text;

    // 경로를 백틱으로 감쌉니다. 이름에 공백이나 괄호가 있어도 AI 가 끊어 읽지 않습니다.
    const tick = "`";
    const lines = picked.map((file) =>
      file.textPath
        ? `첨부: ${tick}${file.path}${tick} (글자본: ${tick}${file.textPath}${tick})`
        : `첨부: ${tick}${file.path}${tick}`
    );
    const blocks = [{ type: "text", text: `${text}\n\n${lines.join("\n")}` }];

    if (active && active.acceptsImages) {
      for (const file of picked) {
        if (!file.mimeType) continue;
        try {
          const full = path.join(workdir, file.path);
          blocks.push({
            type: "image",
            mimeType: file.mimeType,
            data: fs.readFileSync(full).toString("base64"),
          });
        } catch (_) {
          /* 못 읽으면 글 안내만으로 갑니다. */
        }
      }
    }
    return blocks;
  }

  // ------------------------------------------------- 브라우저에서 오는 메시지

  /**
   * 고른 대화를 이어서 보내기 전에 한 번만 하는 준비 (X-4 4번).
   *
   *  (가) 같은 AI 이고 그 AI 가 세션 불러오기를 지원하면 → 그 세션을 되살린다.
   *  (나) 아니면 → 새 세션에 SESSION.md 와 최근 메시지 요약을 넘긴다.
   */
  async function resumeIfNeeded() {
    const target = pendingResume;
    if (!target) return;
    pendingResume = null;
    if (!active) return;

    const sameTool = target.lastTool && target.lastTool === active.tool;
    if (sameTool && target.sessionId && active.canLoadSession) {
      try {
        await connect(active.tool, { resumeSessionId: target.sessionId });
        if (active.resumed) {
          emit({ e: "notice", text: "지난 대화를 그대로 이어 받았습니다." });
          return;
        }
      } catch (_) {
        /* 못 살리면 아래 (나) 방식으로 갑니다. */
      }
    }

    const summary = store.recentSummary(target.id, 10);
    if (!summary) return;
    await runPrompt(handoverPrompt(summary), { auto: true });
  }

  async function handle(message) {
    const type = message && message.t;

    if (type === "chats") {
      sendList();
      return;
    }

    if (type === "chat_new") {
      const entry = store.create();
      currentId = entry.id;
      pendingResume = null;
      sendList();
      emit({ e: "chat_history", id: entry.id, title: entry.title, messages: [] });
      return;
    }

    if (type === "chat_open") {
      const entry = store.get(message.id);
      if (!entry) {
        /*
         * 지운 대화를 되살리려 한 경우입니다. 화면이 적어 둔 ID 를 지우게
         * 빈 기록으로 답합니다. 안 그러면 새로 고칠 때마다 같은 안내만 뜹니다.
         */
        emit({ e: "chat_history", id: null, title: null, messages: [] });
        return;
      }
      currentId = entry.id;
      // 이어서 보낼 때 한 번만 인수인계를 합니다. 열기만 해서는 AI 를 건드리지 않습니다.
      pendingResume = entry;
      sendList();
      emit({ e: "chat_history", id: entry.id, title: entry.title, messages: store.read(entry.id) });
      return;
    }

    if (type === "chat_rename") {
      store.rename(message.id, message.title);
      sendList();
      return;
    }

    if (type === "chat_delete") {
      const id = String(message.id || "");
      store.remove(id);
      if (currentId === id) {
        currentId = null;
        pendingResume = null;
        emit({ e: "chat_history", id: null, title: null, messages: [] });
      }
      sendList();
      return;
    }

    if (type === "chat") {
      if (!active) return emit({ e: "error", text: "먼저 AI 를 고르세요." });
      if (busy) return emit({ e: "error", text: "답변이 끝난 뒤에 보내 주세요." });
      const text = String(message.d || "").slice(0, 20000);
      if (!text.trim()) return;
      hadConversation = true;
      ensureConversation();
      // 지난번에 답하다 끊겼으면 그 글을 제자리에 넣고 넘어갑니다. 새 질문보다
      // 뒤에 보이면 안 됩니다.
      store.promotePartial(currentId);
      // 지난 대화를 골랐다면 먼저 그 맥락을 넘깁니다 (한 번만).
      if (pendingResume) {
        try {
          await resumeIfNeeded();
        } catch (error) {
          emit({ e: "notice", text: `이어 하기 준비 중 문제가 있었습니다: ${(error && error.message) || error}` });
        }
      }
      const attachments = Array.isArray(message.attachments) ? message.attachments : [];
      const noted = attachments
        .map((p) => uploaded.get(p))
        .filter(Boolean)
        .map((f) => f.path);
      record("나", noted.length ? `${text}\n\n(첨부: ${noted.join(", ")})` : text);
      emit({ e: "sent", text, attachments: noted });
      // 화면에서 지침을 고쳤으면, 다음 질문 앞에 다시 읽으라는 말을 붙입니다 (2026-12-06).
      let forAgent = text;
      if (changedGuides.size) {
        forAgent =
          `[알림] 사용자가 방금 지침 파일 ${[...changedGuides].join(", ")} 을(를) 고쳤습니다. ` +
          `답하기 전에 그 파일을 다시 읽고, 바뀐 지침을 지금부터 따르세요.\n\n${text}`;
        changedGuides.clear();
      }
      try {
        await runPrompt(blocksFor(forAgent, attachments));
      } catch (error) {
        emit({ e: "error", text: String((error && error.message) || error) });
      }
      return;
    }

    if (type === "upload") {
      // id 는 브라우저가 붙인 꼬리표입니다. 이름이 바뀌어도 어느 칩인지 찾게 해 줍니다.
      const id = String(message.id || "");
      try {
        const buffer = Buffer.from(String(message.data || ""), "base64");
        const saved = await uploads.saveUpload({
          workdir,
          name: message.name,
          buffer,
          // 첫 PDF 를 올릴 때 글자 뽑기 라이브러리를 PC 에 한 번 받습니다 (U-2).
          // 몇십 초 걸릴 수 있어 그 사실을 화면에 알립니다.
          onProgress: () => emit({ e: "uploading", id, preparing: true }),
        });
        uploaded.set(saved.path, saved);
        emit({
          e: "uploaded",
          id,
          path: saved.path,
          textPath: saved.textPath || null,
          bytes: saved.bytes,
          note: saved.note || null,
        });
      } catch (error) {
        emit({
          e: "upload_error",
          id,
          name: String(message.name || ""),
          text: String((error && error.message) || error),
        });
      }
      return;
    }

    if (type === "open") {
      showFile(String(message.path || ""), { force: true, place: message.place });
      return;
    }

    /*
     * 2026-12-06: 모델 · 생각 수준 고르기. 에이전트가 알려 준 선택지 안에서만 바꿉니다.
     */
    if (type === "config_set") {
      if (!active) return emit({ e: "error", text: "먼저 AI 를 고르세요." });
      if (busy) return emit({ e: "error", text: "답변이 끝난 뒤에 바꿔 주세요." });
      try {
        const options = await active.setConfig(String(message.configId || ""), String(message.value || ""));
        emit({ e: "config", tool: active.tool, options });
      } catch (error) {
        emit({ e: "error", text: `바꾸지 못했습니다: ${(error && error.message) || error}` });
        emit({ e: "config", tool: active.tool, options: active.config || [] });
      }
      return;
    }

    /*
     * 2026-12-06: 왼쪽 목록의 "결과물"(대화별)과 "자료"(references/).
     */
    if (type === "library") {
      try {
        emit({ e: "library", ...library() });
      } catch (error) {
        emit({ e: "error", text: `목록을 읽지 못했습니다: ${(error && error.message) || error}` });
      }
      return;
    }

    /*
     * 2026-12-06: 결과물 내보내기. 만든 파일 형식 그대로(HTML · MD · DOCX · PDF …) 내려받습니다.
     */
    if (type === "download") {
      const rel = toRelative(String(message.path || ""));
      const full = preview.resolveInside(workdir, rel);
      try {
        if (!full) throw new Error("작업 폴더 안의 파일만 내보낼 수 있습니다.");
        const stat = fs.statSync(full);
        if (!stat.isFile()) throw new Error("파일이 아닙니다.");
        if (stat.size > MAX_DOWNLOAD_BYTES) throw new Error("50MB 가 넘는 파일은 폴더에서 직접 가져가 주세요.");
        emit({
          e: "download",
          path: rel,
          name: path.basename(full),
          bytes: stat.size,
          data: fs.readFileSync(full).toString("base64"),
        });
      } catch (error) {
        emit({ e: "file_error", path: rel, text: String((error && error.message) || error) });
      }
      return;
    }

    /*
     * 2026-12-06: 지침 파일 보기 · 고치기. 정해 둔 파일만, 폴더 맨 위에 있는 것만.
     */
    if (type === "guides") {
      const files = [];
      for (const name of GUIDE_FILES) {
        const full = path.join(workdir, name);
        try {
          if (fs.statSync(full).isFile()) files.push({ path: name, text: fs.readFileSync(full, "utf8") });
        } catch (_) {}
      }
      emit({ e: "guides", files });
      return;
    }

    if (type === "guide_save") {
      const name = String(message.path || "");
      const text = String(message.text ?? "");
      try {
        if (!GUIDE_FILES.includes(name)) throw new Error("지침 파일만 고칠 수 있습니다.");
        if (Buffer.byteLength(text, "utf8") > MAX_GUIDE_BYTES) throw new Error("200KB 가 넘는 지침은 저장하지 않습니다.");
        const full = path.join(workdir, name);
        if (!fs.existsSync(full)) throw new Error("폴더에 없는 지침 파일입니다.");
        if (lockedPart(fs.readFileSync(full, "utf8")) !== lockedPart(text)) {
          throw new Error("기본 지침은 바꿀 수 없습니다. 덧붙일 내용이나 새 소제목만 저장됩니다.");
        }
        const temp = `${full}.${process.pid}.tmp`;
        fs.writeFileSync(temp, text, "utf8");
        fs.renameSync(temp, full);
        changedGuides.add(name);
        emit({ e: "guide_saved", path: name, live: Boolean(active) });
      } catch (error) {
        emit({ e: "guide_error", path: name, text: String((error && error.message) || error) });
      }
      return;
    }

    if (type === "ls") {
      try {
        emit({ e: "files", items: preview.listFiles(workdir) });
      } catch (error) {
        emit({ e: "file_error", path: "", text: String((error && error.message) || error) });
      }
      return;
    }

    if (type === "perm") {
      if (!active) return;
      active.answerPermission(String(message.id || ""), message.optionId || null);
      return;
    }

    if (type === "stop") {
      if (active) await active.cancel();
      return;
    }

    if (type === "save") {
      if (!active) return emit({ e: "error", text: "먼저 AI 를 고르세요." });
      if (busy) return emit({ e: "error", text: "답변이 끝난 뒤에 눌러 주세요." });
      const result = await saveState();
      emit({ e: "saved", result });
      return;
    }

    if (type === "switch") {
      const tool = String(message.tool || "");
      if (!acp.DEFAULT_COMMANDS[tool]) return emit({ e: "error", text: "모르는 AI 입니다." });
      if (busy) return emit({ e: "error", text: "답변이 끝난 뒤에 바꿔 주세요." });
      if (active && active.tool === tool) {
        // 지금 쓰고 있는 AI 다. 저장도 재시작도 하지 않는다.
        emit({ e: "ready", tool, label: active.label, sessionId: active.sessionId, already: true });
        emit({ e: "config", tool, options: active.config || [] });
        return;
      }

      // 아직 대화가 없으면 저장을 건너뜁니다.
      if (!active || !hadConversation) {
        await switchTo(tool, { saved: "skipped" });
        return;
      }

      let result;
      try {
        result = await saveState();
      } catch (error) {
        emit({ e: "error", text: String((error && error.message) || error) });
        return;
      }
      if (result === "cancelled") {
        emit({ e: "notice", text: "저장이 중단되어 전환을 취소했습니다." });
        return;
      }
      if (result === "unchanged") {
        // 사용자에게 어떻게 할지 묻습니다.
        pendingSwitch = { tool };
        emit({
          e: "save_failed",
          tool,
          label: acp.toolLabel(tool),
          text: `${SESSION_FILE} 가 바뀌지 않았습니다. 어떻게 할까요?`,
        });
        return;
      }
      await switchTo(tool, { saved: result });
      return;
    }

    if (type === "switch_answer") {
      const choice = String(message.choice || "");
      const target = pendingSwitch;
      pendingSwitch = null;
      if (!target) return;
      if (choice === "cancel") return emit({ e: "notice", text: "전환을 취소했습니다." });
      if (choice === "retry") {
        const result = await saveState();
        if (result === "saved") return switchTo(target.tool, { saved: result });
        pendingSwitch = target;
        return emit({
          e: "save_failed",
          tool: target.tool,
          label: acp.toolLabel(target.tool),
          text: `${SESSION_FILE} 가 여전히 바뀌지 않았습니다.`,
        });
      }
      return switchTo(target.tool, { saved: "unchanged" });
    }
  }

  return {
    handle,
    /** 작업 폴더에서 파일이 바뀌었을 때 server.js 가 알려 줍니다. */
    touch(relativePath) {
      /*
       * 경로를 안 주는 AI 도 있습니다 (X-2 1번). 답하는 동안 폴더에서 새로 생기거나
       * 바뀐 결과물은 이 감시로 잡습니다. 답하는 중이 아닐 때는 터미널 탭이나
       * 사용자가 만든 파일이므로 패널을 가로채지 않습니다.
       */
      if (busy && noteArtifact(relativePath)) return;
      showFile(relativePath);
    },
    close() {
      /*
       * 창이 닫히거나 사용자가 다른 주소로 갔습니다. 받는 중이던 답을 지금
       * 바로 적습니다. 400ms 타이머를 기다리면 그 사이에 온 글을 잃습니다.
       *
       * 답하는 중일 때만입니다. 끝난 답은 이미 jsonl 에 한 줄로 있으므로,
       * 여기서 또 적으면 같은 글이 두 군데 남습니다.
       */
      if (busy) flushPartial();
      else stopPartialTimer();
      closedChat = true;
      for (const timer of settling.values()) clearTimeout(timer);
      settling.clear();
      if (active) active.close();
      active = null;
    },
    get busy() {
      return busy;
    },
    get tool() {
      return active ? active.tool : null;
    },
    // 시험에서 들여다봅니다.
    _internals: { sessionStamp, nextStep, looksLikeLogin, SAVE_PROMPT, RESUME_PROMPT },
  };
}

module.exports = { createChat, SAVE_PROMPT, RESUME_PROMPT, CHAT_DIR, sessionStamp, nextStep, looksLikeLogin, lockedPart };

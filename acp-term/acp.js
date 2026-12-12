/*
 * ACP(Agent Client Protocol) 연결 계층.
 *
 * 공식 프로그램(Claude Code · Codex · Antigravity CLI)을 자식 프로세스로 띄우고
 * stdin/stdout 으로 JSON-RPC 를 주고받습니다. 대화 내용은 이 PC 밖으로 나가지 않습니다.
 *
 * 지켜야 할 것:
 *   - 사용자가 로그인한 계정으로 동작합니다. API 키를 자식에게 넘기지 않습니다.
 *   - 파일 읽기·쓰기는 작업 폴더 안으로만 허용합니다.
 *   - 권한 요청은 사용자에게 묻습니다. 자동 허용은 전환 중 SESSION.md 쓰기 하나뿐입니다.
 *
 * SDK 는 ESM 이고 이 파일은 CommonJS 라서 동적 import 로 불러옵니다.
 */

"use strict";

const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");
const { Readable, Writable } = require("stream");

const packages = require("./packages");

/** 세션 파일만 전환 중에 자동 허용합니다. */
const SESSION_FILE = "SESSION.md";

/*
 * 2026-11 기준 실행 명령. 옛 패키지 이름(@zed-industries/...)은 폐기됐습니다.
 * Gemini 는 Antigravity CLI 의 `agy acp` 로 붙습니다 (공식 ACP 문서).
 * 유료 Gemini API 키 사용자는 ACP_GEMINI_CMD=gemini --acp 로 되돌릴 수 있습니다.
 */
const DEFAULT_COMMANDS = {
  "claude-code": "npx -y @agentclientprotocol/claude-agent-acp@0.113.0",
  codex: "npx -y @agentclientprotocol/codex-acp@2.12.1",
  "gemini-cli": "agy acp",
};

const ENV_KEYS = {
  "claude-code": "ACP_CLAUDE_CMD",
  codex: "ACP_CODEX_CMD",
  "gemini-cli": "ACP_GEMINI_CMD",
};

const LABELS = {
  "claude-code": "Claude Code",
  codex: "Codex",
  "gemini-cli": "Antigravity CLI",
};

/** package.json 이 미리 받아 둔 에이전트. 있으면 npx 를 거치지 않습니다. */
const LOCAL_PACKAGES = {
  "claude-code": "@agentclientprotocol/claude-agent-acp",
  codex: "@agentclientprotocol/codex-acp",
};

/*
 * 설치 자리는 `packages.js` 가 정합니다 (U-2).
 *
 * 예전에는 폴더 안(`acp-term/.adapters`)에 받았습니다. 그러면 폴더를 하나 받을
 * 때마다 같은 어댑터를 다시 받아 1GB 가 쌓입니다. 이제는 PC 공용 자리
 * (`%LOCALAPPDATA%\AgentFolderMaker\adapters`)에 한 번만 받습니다. 두 번째
 * 폴더부터는 설치 없이 바로 연결됩니다.
 */
const ADAPTER_DIR = packages.packageDir();

/** 설치된 어댑터의 실행 파일. 1순위 폴더 안, 2순위 PC 공용 자리. */
function localEntry(pkg) {
  return packages.entry(pkg);
}

/**
 * 어댑터가 아직 없으면 받아 둔다. 받으면 true.
 *
 * `npx -y` 는 실행할 때마다 패키지를 확인하고 없으면 내려받습니다. AI 를 켤 때마다
 * 기다리는 원인이라, 처음 한 번만 받아 두고 다음부터는 바로 띄웁니다. 설치에
 * 실패하면 지금처럼 npx 로 갑니다.
 */
async function ensureAdapter(tool, onProgress) {
  if ((process.env[ENV_KEYS[tool]] || "").trim()) return false;
  const pkg = LOCAL_PACKAGES[tool];
  if (!pkg || localEntry(pkg)) return false;
  const pinned = (DEFAULT_COMMANDS[tool] || "").split("@").pop();
  const version = /^[0-9.]+$/.test(pinned) ? pinned : "";
  if (onProgress) onProgress();
  const ok = await packages.install(pkg, version);
  console.log("[acp-term] " + (ok ? "어댑터 설치 완료: " : "어댑터 설치 실패(npx 로 갑니다): ") + pkg);
  return ok;
}

/**
 * 실행할 명령을 argv 배열로 돌려줍니다.
 *
 * 1순위 환경변수, 2순위 `npm install` 이 미리 받아 둔 패키지, 3순위 npx.
 * npx 는 처음 받을 때 몇 분씩 걸려서 시연에 쓰기 어렵습니다.
 */
function argvFor(tool) {
  const override = (process.env[ENV_KEYS[tool]] || "").trim();
  if (override) return override.split(/\s+/);
  const pkg = LOCAL_PACKAGES[tool];
  if (pkg) {
    const entry = localEntry(pkg);
    if (entry) return [process.execPath, entry];
  }
  return (DEFAULT_COMMANDS[tool] || "").trim().split(/\s+/).filter(Boolean);
}

function commandFor(tool) {
  return argvFor(tool).join(" ");
}

function toolLabel(tool) {
  return LABELS[tool] || tool;
}

/**
 * 자식에게 넘길 환경. API 키는 빼고 넘깁니다.
 *
 * 키가 있으면 공식 프로그램이 로그인한 계정 대신 그 키를 쓰는 경우가 있습니다.
 * 이 서비스는 "사용자가 로그인한 계정으로 동작한다"가 전제입니다.
 */
function childEnv() {
  const env = { ...process.env };
  for (const key of ["ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"]) {
    delete env[key];
  }
  return env;
}

/** 작업 폴더 안인지 확인합니다. 경로 조작(../)을 막습니다. */
function insideWorkdir(workdir, target) {
  const root = path.resolve(workdir);
  const full = path.resolve(root, target);
  const rel = path.relative(root, full);
  const ok = rel === "" || (!rel.startsWith("..") && !path.isAbsolute(rel));
  return ok ? full : null;
}

/**
 * 공식 프로그램 하나와 ACP 로 연결된 세션.
 *
 * onEvent 로 화면에 그릴 것을 밀어 줍니다. 호출하는 쪽(server.js)이 그대로
 * 브라우저에 보냅니다.
 */
async function startAcpSession({ tool, workdir, onEvent, resumeSessionId = null }) {
  const argv = argvFor(tool);
  if (!argv.length) throw new Error(`${tool} 의 실행 명령을 찾지 못했습니다.`);

  const sdk = await import("@agentclientprotocol/sdk");

  // 명령은 이 파일의 기본값이나 환경변수에서만 옵니다. 브라우저가 정하지 않습니다.
  // `npx` · `agy` 같은 이름은 Windows 에서 셸을 거쳐야 찾습니다. 절대 경로는 그대로 띄웁니다.
  const child = spawn(argv[0], argv.slice(1), {
    cwd: workdir,
    env: childEnv(),
    stdio: ["pipe", "pipe", "pipe"],
    shell: process.platform === "win32" && !path.isAbsolute(argv[0]),
  });

  let stderr = "";
  child.stderr.on("data", (chunk) => {
    stderr = (stderr + chunk.toString()).slice(-4000);
  });

  const state = {
    tool,
    pending: new Map(), // 권한 요청 id -> resolve
    acceptsImages: false,
    canLoadSession: false,
    permissionSeq: 0,
    /** 전환 중에는 SESSION.md 쓰기만 자동 허용합니다. */
    autoAllowSessionWrite: false,
    closed: false,
    /** 모델 · 생각 수준 선택지 (화면의 고르기 상자). 없으면 빈 목록. */
    config: [],
  };

  const app = sdk.client({ name: "acp-term" });

  app.onNotification(sdk.methods.client.session.update, ({ params }) => {
    const update = params.update || {};
    if (update.sessionUpdate === "config_option_update") {
      state.config = normalizeConfig({ configOptions: update.configOptions });
      onEvent({ kind: "config", config: state.config });
      return;
    }
    onEvent({ kind: "update", update });
  });

  app.onRequest(sdk.methods.client.session.requestPermission, ({ params }) => {
    const title = params.toolCall && params.toolCall.title;
    const paths = ((params.toolCall && params.toolCall.locations) || [])
      .map((l) => l && l.path)
      .filter(Boolean);
    const onlySessionFile =
      paths.length > 0 && paths.every((p) => path.basename(p) === SESSION_FILE);

    /*
     * 작업 폴더 안의 파일을 읽고 쓰는 것은 묻지 않고 허용합니다 (2026-12-06).
     *
     * 실제로 난 일: Gemini(Antigravity)는 결과물을 만들 때마다 "허용"을 눌러야
     * 했고, 누르지 않고 두면 답이 멈춘 채 아무것도 생기지 않았다. 사용자가 이 폴더를
     * 작업 폴더로 고른 것이 곧 그 안의 파일 작업에 대한 동의이므로, 읽기 · 쓰기 ·
     * 고치기는 자동으로 허용합니다. 명령 실행 · 지우기 · 폴더 밖 경로 · 브릿지 자신
     * (acp-term) · 설정(.claude 등 점 폴더)은 지금처럼 사용자에게 묻습니다.
     */
    const auto = autoAllowable(workdir, params.toolCall);
    if (auto) {
      const allow =
        (params.options || []).find((o) => o.kind === "allow_once") ||
        (params.options || []).find((o) => o.kind === "allow_always");
      if (allow) {
        onEvent({ kind: "permission_auto", title, optionName: allow.name, paths: auto });
        return { outcome: { outcome: "selected", optionId: allow.optionId } };
      }
    }

    if (state.autoAllowSessionWrite && onlySessionFile) {
      const allow =
        (params.options || []).find((o) => o.kind === "allow_once") ||
        (params.options || []).find((o) => o.kind === "allow_always");
      if (allow) {
        onEvent({ kind: "permission_auto", title, optionName: allow.name });
        return { outcome: { outcome: "selected", optionId: allow.optionId } };
      }
    }

    const id = `p${++state.permissionSeq}`;
    onEvent({
      kind: "permission",
      id,
      title: title || "권한 요청",
      paths,
      options: (params.options || []).map((o) => ({
        optionId: o.optionId,
        name: o.name,
        kind: o.kind,
      })),
    });
    return new Promise((resolve) => {
      state.pending.set(id, resolve);
    });
  });

  app.onRequest(sdk.methods.client.fs.readTextFile, ({ params }) => {
    const full = insideWorkdir(workdir, params.path);
    if (!full) throw new Error("작업 폴더 밖의 파일은 읽을 수 없습니다.");
    return { content: fs.readFileSync(full, "utf8") };
  });

  app.onRequest(sdk.methods.client.fs.writeTextFile, ({ params }) => {
    const full = insideWorkdir(workdir, params.path);
    if (!full) throw new Error("작업 폴더 밖에는 쓸 수 없습니다.");
    fs.mkdirSync(path.dirname(full), { recursive: true });
    fs.writeFileSync(full, params.content, "utf8");
    return {};
  });

  const stream = sdk.ndJsonStream(
    Writable.toWeb(child.stdin),
    Readable.toWeb(child.stdout)
  );

  let releaseConnection;
  const connectionOpen = new Promise((resolve) => {
    releaseConnection = resolve;
  });

  let ready;
  let rejectStart;
  const started = new Promise((resolve, reject) => {
    ready = resolve;
    rejectStart = reject;
  });

  /*
   * 왜 못 붙었는지는 보통 자식의 stderr 에 적혀 있습니다. ACP 쪽 오류는
   * "Internal error" 로만 와서, 로그인이 안 된 것인지 가릴 수 없습니다.
   * 그래서 stderr 가 도착할 짬을 조금 주고 함께 붙여 올립니다.
   */
  function failed(error) {
    const base = (error && error.message) || String(error);
    setTimeout(() => {
      const detail = stderr.trim().slice(-400);
      rejectStart(new Error(detail ? `${base} · ${detail}` : base));
    }, 150);
  }

  child.on("exit", (code) => {
    state.closed = true;
    releaseConnection();
    failed(new Error(`${toolLabel(tool)} 가 종료됐습니다 (코드 ${code})`));
    onEvent({ kind: "closed", code, stderr: stderr.slice(-400) });
  });
  child.on("error", (error) => {
    state.closed = true;
    releaseConnection();
    failed(error);
  });

  app
    .connectWith(stream, async (cx) => {
      const hello = await cx.request(sdk.methods.agent.initialize, {
        protocolVersion: sdk.PROTOCOL_VERSION,
        clientCapabilities: {
          fs: { readTextFile: true, writeTextFile: true },
          // 터미널 기능은 주지 않습니다. 셸은 [터미널] 탭이 따로 담당합니다.
          terminal: false,
        },
        clientInfo: { name: "acp-term", version: "1.0.0" },
      });
      // 이미지를 첨부로 보낼 수 있는지는 에이전트가 알려 줍니다. 모르면 글로만 보냅니다.
      const caps = (hello && hello.agentCapabilities) || {};
      const prompts = caps.promptCapabilities || {};
      state.acceptsImages = prompts.image === true;
      state.canLoadSession = caps.loadSession === true;

      /*
       * 지난 대화를 이어 할 때는 그 AI 가 들고 있던 세션을 그대로 불러옵니다 (X-4 (가)).
       * 불러오기를 지원하지 않거나 실패하면 새 세션을 열고, 호출한 쪽이 SESSION.md 와
       * 최근 메시지 요약으로 넘겨 줍니다 ((나) 방식).
       */
      let session = null;
      let loadedId = null;
      if (resumeSessionId && state.canLoadSession) {
        try {
          const loaded = await cx.request(sdk.methods.agent.session.load, {
            sessionId: resumeSessionId,
            cwd: workdir,
            mcpServers: [],
          });
          state.config = normalizeConfig(loaded);
          loadedId = resumeSessionId;
        } catch (_) {
          loadedId = null; // 그 세션이 이미 사라졌을 수 있습니다. 새로 엽니다.
        }
      }
      if (!loadedId) {
        session = await cx.buildSession(workdir).start();
        state.config = normalizeConfig(session.newSessionResponse);
      }
      ready({ cx, session, loadedId });
      await connectionOpen;
    })
    .catch((error) => {
      state.closed = true;
      failed(error);
    });

  const { cx, session, loadedId } = await started;
  const sessionId = loadedId || session.sessionId;

  return {
    tool,
    label: toolLabel(tool),
    sessionId,
    /** 지난 세션을 그대로 불러왔는지. false 면 호출한 쪽이 인수인계를 해야 합니다. */
    resumed: Boolean(loadedId),

    /** 사용자 메시지를 보냅니다. 끝나면 stopReason 을 돌려줍니다. */
    async prompt(blocks) {
      if (session) {
        const response = await session.prompt(blocks);
        return response.stopReason;
      }
      // 불러온 세션에는 ActiveSession 래퍼가 없으므로 그대로 요청합니다.
      const prompt = typeof blocks === "string" ? [{ type: "text", text: blocks }] : blocks;
      const response = await cx.request(sdk.methods.agent.session.prompt, { sessionId, prompt });
      return response && response.stopReason;
    },

    /** 응답 중단 (화면의 [중단] 버튼). */
    async cancel() {
      try {
        await cx.notify(sdk.methods.agent.session.cancel, { sessionId });
      } catch (_) {
        /* 이미 끝났으면 무시합니다. */
      }
    },

    /** 권한 요청에 대한 사용자의 답. */
    answerPermission(id, optionId) {
      const resolve = state.pending.get(id);
      if (!resolve) return false;
      state.pending.delete(id);
      resolve(
        optionId
          ? { outcome: { outcome: "selected", optionId } }
          : { outcome: { outcome: "cancelled" } }
      );
      return true;
    },

    /** 고를 수 있는 모델 · 생각 수준. */
    get config() {
      return state.config || [];
    },

    /** 모델 등을 바꿉니다. 바뀐 뒤의 선택지를 돌려줍니다. */
    async setConfig(configId, value) {
      const option = (state.config || []).find((o) => o.id === configId);
      if (!option) throw new Error("바꿀 수 없는 설정입니다.");
      if (!option.choices.some((c) => c.value === value)) throw new Error("없는 선택지입니다.");
      if (option.via === "models") {
        await cx.request("session/set_model", { sessionId, modelId: value });
        option.current = value;
        return state.config;
      }
      const response = await cx.request(sdk.methods.agent.session.setConfigOption, {
        sessionId,
        configId,
        value,
      });
      if (response && Array.isArray(response.configOptions)) {
        state.config = normalizeConfig(response);
      } else {
        option.current = value;
      }
      return state.config;
    },

    /** 이 에이전트가 이미지 첨부를 받는지. */
    get acceptsImages() {
      return Boolean(state.acceptsImages);
    },

    /** 이 에이전트가 지난 세션 불러오기를 지원하는지. */
    get canLoadSession() {
      return Boolean(state.canLoadSession);
    },

    /** 전환 중 SESSION.md 쓰기 자동 허용을 켜고 끕니다. */
    setAutoAllowSessionWrite(on) {
      state.autoAllowSessionWrite = Boolean(on);
    },

    get closed() {
      return state.closed;
    },

    close() {
      state.closed = true;
      for (const [id, resolve] of state.pending) {
        state.pending.delete(id);
        resolve({ outcome: { outcome: "cancelled" } });
      }
      releaseConnection();
      try {
        session.dispose();
      } catch (_) {
        /* 이미 정리됨 */
      }
      try {
        child.kill();
      } catch (_) {
        /* 이미 종료됨 */
      }
    },
  };
}

/** 권한 요청에서 다루는 파일 경로를 모읍니다. 위치 목록과 흔한 입력 이름을 함께 봅니다. */
function toolPaths(toolCall) {
  const found = [];
  for (const loc of (toolCall && toolCall.locations) || []) {
    if (loc && typeof loc.path === "string") found.push(loc.path);
  }
  const raw = toolCall && toolCall.rawInput;
  if (raw && typeof raw === "object") {
    for (const key of ["path", "file_path", "filePath", "target_file", "absolute_path", "filename", "file"]) {
      if (typeof raw[key] === "string") found.push(raw[key]);
    }
  }
  return [...new Set(found)];
}

const AUTO_KINDS = new Set(["read", "edit"]);
const WRITE_WORDS = /\b(write|edit|create|save|replace|update|patch|read|view)\b|write_file|edit_file|create_file|read_file|replace_in_file/i;

/**
 * 자동 허용해도 되는 요청이면 그 경로 목록을, 아니면 null 을 돌려줍니다.
 * 종류가 읽기 · 고치기(또는 종류를 안 밝혔지만 제목이 파일 읽기 · 쓰기)이고,
 * 경로가 하나 이상이며, 모두 작업 폴더 안이고 막힌 폴더가 아닐 때만입니다.
 */
function autoAllowable(workdir, toolCall) {
  if (!toolCall) return null;
  const kind = toolCall.kind;
  const title = String(toolCall.title || "");
  const looksFileOnly = (!kind || kind === "other") && WRITE_WORDS.test(title);
  if (!AUTO_KINDS.has(kind) && !looksFileOnly) return null;
  const paths = toolPaths(toolCall);
  if (!paths.length) return null;
  const root = path.resolve(workdir);
  for (const p of paths) {
    const full = insideWorkdir(workdir, p);
    if (!full) return null;
    const rel = path.relative(root, full).split(path.sep);
    if (rel.some((part) => part.startsWith(".") || part === "acp-term")) return null;
  }
  return paths;
}

/**
 * 모델 · 생각 수준 같은 세션 설정을 화면이 쓰기 좋은 모양으로 바꿉니다 (2026-12-06).
 * ACP 표준(configOptions)과, 그 전의 실험판(models)을 모두 받습니다.
 */
function normalizeConfig(response) {
  const out = [];
  const options = (response && response.configOptions) || [];
  for (const option of options) {
    if (!option || option.type !== "select") continue;
    const category = option.category || "";
    if (!["model", "thought_level", "model_config"].includes(category) && !/model|모델/i.test(option.name || "")) continue;
    const choices = [];
    for (const entry of option.options || []) {
      if (entry && Array.isArray(entry.options)) {
        for (const inner of entry.options) choices.push({ value: inner.value, name: inner.name, group: entry.name });
      } else if (entry) {
        choices.push({ value: entry.value, name: entry.name });
      }
    }
    if (choices.length < 2) continue;
    out.push({ id: option.id, name: option.name, category, current: option.currentValue, choices, via: "config" });
  }
  const models = response && response.models;
  if (!out.some((o) => o.category === "model") && models && Array.isArray(models.availableModels) && models.availableModels.length > 1) {
    out.unshift({
      id: "__model",
      name: "모델",
      category: "model",
      current: models.currentModelId,
      choices: models.availableModels.map((m) => ({ value: m.modelId, name: m.name || m.modelId })),
      via: "models",
    });
  }
  return out;
}

module.exports = {
  autoAllowable,
  normalizeConfig,
  startAcpSession,
  ensureAdapter,
  localEntry,
  ADAPTER_DIR,
  LOCAL_PACKAGES,
  commandFor,
  argvFor,
  toolLabel,
  insideWorkdir,
  childEnv,
  DEFAULT_COMMANDS,
  ENV_KEYS,
  SESSION_FILE,
};

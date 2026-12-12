/*
 * 대화 기록 보관 (X-4).
 *
 * 대화는 작업 폴더의 .chat/ 안에만 둡니다. AWS 로 보내지 않습니다. 폴더를 옮기면
 * 대화도 따라갑니다.
 *
 *   .chat/<대화ID>.jsonl   한 줄에 메시지 하나
 *   .chat/index.json       대화 목록 (제목 · 시각 · 마지막 AI · ACP 세션ID)
 *   .chat/<대화ID>.partial.json   아직 받는 중인 답 (끝나면 지웁니다)
 *
 * 답은 조각으로 옵니다. 다 받은 뒤에 한 줄로 적으면, 답하는 도중에 창을 떠난
 * 사용자는 그때까지 온 글을 잃습니다. 그래서 받는 중인 답은 따로 한 파일에
 * 계속 덮어 쓰고, 끝났을 때 jsonl 에 한 줄로 옮깁니다. 읽을 때는 둘을 합쳐
 * 돌려줍니다 (2026-12-04).
 *
 * 대화ID 는 우리가 만든 12자리 16진수뿐입니다. 바깥에서 온 값은 그 모양인지
 * 확인한 뒤에만 파일 이름으로 씁니다. 그래야 "../../etc/passwd" 같은 것이
 * 파일 경로가 되지 않습니다.
 */

"use strict";

const crypto = require("crypto");
const fs = require("fs");
const path = require("path");

const CHAT_DIR = ".chat";
const INDEX_FILE = "index.json";
/** 받는 중인 답을 담아 두는 파일의 꼬리. */
const PARTIAL_SUFFIX = ".partial.json";
/*
 * 걸린 시간 기록 (X-1). 어디가 느린지 재려는 것입니다. 보낸 글과 답은 넣지
 * 않습니다. 시각과 도구 종류, 걸린 밀리초만 남깁니다.
 */
const TIMING_FILE = "timing.log";
/** 기록이 끝없이 커지지 않게 이 크기를 넘으면 처음부터 다시 씁니다. */
const MAX_TIMING_BYTES = 1024 * 1024;
const ID_PATTERN = /^[0-9a-f]{12}$/;
/** 한 대화에서 화면으로 되돌려 주는 최대 메시지 수. */
const MAX_REPLAY = 400;

function newId() {
  return crypto.randomBytes(6).toString("hex");
}

/** 우리가 만든 모양의 ID 만 받습니다. 아니면 null. */
function safeId(value) {
  const text = String(value || "");
  return ID_PATTERN.test(text) ? text : null;
}

/** 첫 질문 앞부분으로 제목을 짓습니다. */
function titleFrom(text) {
  const line = String(text || "")
    .replace(/\s+/g, " ")
    .trim();
  if (!line) return "새 대화";
  return line.length > 30 ? line.slice(0, 30) + "…" : line;
}

function createChatStore(workdir) {
  const dir = path.join(workdir, CHAT_DIR);
  const indexPath = path.join(dir, INDEX_FILE);

  function ensureDir() {
    fs.mkdirSync(dir, { recursive: true });
  }

  function fileFor(id) {
    const safe = safeId(id);
    if (!safe) throw new Error("대화 ID 가 올바르지 않습니다.");
    return path.join(dir, `${safe}.jsonl`);
  }

  function partialFor(id) {
    const safe = safeId(id);
    if (!safe) throw new Error("대화 ID 가 올바르지 않습니다.");
    return path.join(dir, `${safe}${PARTIAL_SUFFIX}`);
  }

  /** 목록을 읽습니다. 파일이 깨졌으면 빈 목록으로 시작합니다. */
  function readIndex() {
    try {
      const parsed = JSON.parse(fs.readFileSync(indexPath, "utf8"));
      const items = Array.isArray(parsed && parsed.items) ? parsed.items : [];
      return items.filter((item) => item && safeId(item.id));
    } catch (_) {
      return [];
    }
  }

  function writeIndex(items) {
    ensureDir();
    fs.writeFileSync(indexPath, JSON.stringify({ items }, null, 2), "utf8");
  }

  /** 최근에 쓴 것부터 돌려줍니다. */
  function list() {
    return readIndex()
      .slice()
      .sort((a, b) => String(b.last || "").localeCompare(String(a.last || "")));
  }

  function get(id) {
    const safe = safeId(id);
    if (!safe) return null;
    return readIndex().find((item) => item.id === safe) || null;
  }

  /** 새 대화를 만들고 목록에 넣습니다. */
  function create() {
    const now = new Date().toISOString();
    const entry = { id: newId(), title: "새 대화", created: now, last: now, lastAi: null, sessionId: null };
    const items = readIndex();
    items.push(entry);
    writeIndex(items);
    return entry;
  }

  /** 목록 항목의 일부만 바꿉니다. */
  function update(id, patch) {
    const safe = safeId(id);
    if (!safe) return null;
    const items = readIndex();
    const found = items.find((item) => item.id === safe);
    if (!found) return null;
    Object.assign(found, patch, { id: safe });
    writeIndex(items);
    return found;
  }

  /**
   * 메시지 한 줄을 덧붙입니다. 올 때마다 바로 파일에 씁니다. 브라우저를 닫거나
   * 브릿지가 꺼져도 남아 있어야 하기 때문입니다.
   */
  function append(id, message) {
    const safe = safeId(id);
    if (!safe) return;
    ensureDir();
    const line = { at: new Date().toISOString(), ...message };
    fs.appendFileSync(fileFor(safe), JSON.stringify(line) + "\n", "utf8");

    const patch = { last: line.at };
    if (message.ai) patch.lastAi = message.ai;
    const entry = get(safe);
    // 제목이 아직 기본값이면 첫 질문으로 짓습니다.
    if (entry && entry.title === "새 대화" && message.role === "me" && message.text) {
      patch.title = titleFrom(message.text);
    }
    update(safe, patch);
  }

  /**
   * 받는 중인 답을 적어 둡니다. 조각이 올 때마다 같은 파일에 덮어 씁니다.
   * 아직 끝나지 않은 글이라 jsonl 에 넣지 않습니다. 넣으면 한 답이 여러 줄이
   * 됩니다.
   */
  function writePartial(id, message) {
    const safe = safeId(id);
    if (!safe) return;
    try {
      ensureDir();
      const line = { at: new Date().toISOString(), partial: true, ...message };
      fs.writeFileSync(partialFor(safe), JSON.stringify(line), "utf8");
    } catch (_) {
      /* 못 남겨도 대화는 계속합니다. */
    }
  }

  /** 답이 끝났으면 지웁니다. 끝난 답은 jsonl 에 한 줄로 들어가 있습니다. */
  function clearPartial(id) {
    const safe = safeId(id);
    if (!safe) return;
    try {
      fs.rmSync(partialFor(safe));
    } catch (_) {
      /* 없으면 그만입니다. */
    }
  }

  function readPartial(id) {
    const safe = safeId(id);
    if (!safe) return null;
    try {
      const found = JSON.parse(fs.readFileSync(partialFor(safe), "utf8"));
      return found && found.text ? found : null;
    } catch (_) {
      return null;
    }
  }

  /**
   * 끊긴 답을 끝난 메시지로 옮깁니다.
   *
   * 답하는 도중에 창을 떠나면 그 답은 jsonl 에 들어가지 못합니다. 그 상태에서
   * 사용자가 다음 질문을 보내면, 받는 중이던 글을 그대로 두면 안 됩니다. 읽을
   * 때 늘 맨 뒤에 붙어서 새 질문보다 뒤에 보이게 되기 때문입니다. 그래서 다음
   * 질문을 받기 전에 제자리에 한 줄로 옮겨 둡니다. `cut` 은 끊긴 답이라는
   * 표시입니다.
   */
  function promotePartial(id) {
    const safe = safeId(id);
    if (!safe) return false;
    const found = readPartial(safe);
    if (!found) return false;
    const { partial, at, ...rest } = found;
    try {
      ensureDir();
      fs.appendFileSync(
        fileFor(safe),
        JSON.stringify({ at: at || new Date().toISOString(), ...rest, cut: true }) + "\n",
        "utf8"
      );
    } catch (_) {
      return false;
    }
    clearPartial(safe);
    return true;
  }

  /** 대화 하나의 메시지를 읽습니다. 너무 길면 뒤쪽만 돌려줍니다. */
  function read(id) {
    const safe = safeId(id);
    if (!safe) return [];
    let raw = "";
    try {
      raw = fs.readFileSync(fileFor(safe), "utf8");
    } catch (_) {
      /* 아직 끝난 메시지가 없어도 받는 중인 답은 있을 수 있습니다. */
    }
    const lines = raw.split("\n").filter((line) => line.trim());
    const tail = lines.slice(-MAX_REPLAY);
    const out = [];
    for (const line of tail) {
      try {
        out.push(JSON.parse(line));
      } catch (_) {
        /* 깨진 줄은 건너뜁니다. */
      }
    }

    /*
     * 받는 중이던 답을 뒤에 붙입니다. 답하는 도중에 창을 떠났다가 돌아온
     * 사용자가 그때까지 온 글을 보게 하려는 것입니다.
     *
     * 끝난 뒤에 지우기 전에 프로그램이 멈추면 jsonl 과 이 파일에 같은 글이
     * 둘 다 남습니다. 마지막 줄이 이 글로 시작하면 같은 답으로 보고 건너뜁니다.
     */
    const partial = readPartial(safe);
    if (partial) {
      const last = out[out.length - 1];
      const already =
        last && last.role === "ai" && String(last.text || "").startsWith(partial.text);
      if (!already) out.push(partial);
    }
    return out;
  }

  /** 대화를 지웁니다. 파일과 목록 항목 둘 다. */
  function remove(id) {
    const safe = safeId(id);
    if (!safe) return false;
    try {
      fs.unlinkSync(fileFor(safe));
    } catch (_) {
      /* 파일이 없어도 목록에서는 지웁니다. */
    }
    clearPartial(safe);
    const items = readIndex().filter((item) => item.id !== safe);
    writeIndex(items);
    return true;
  }

  /**
   * 대화 한 번에 걸린 시간을 한 줄 덧붙입니다 (X-1).
   *
   * 남기는 것: 시각 · 어떤 AI · 첫 글자까지 걸린 시간 · 전체 시간 · 도구 호출의
   * 종류와 걸린 시간. 남기지 않는 것: 보낸 글, 답, 파일 경로.
   */
  function appendTiming(record) {
    try {
      ensureDir();
      const file = path.join(dir, TIMING_FILE);
      try {
        if (fs.statSync(file).size > MAX_TIMING_BYTES) fs.rmSync(file);
      } catch (_) {
        /* 아직 없으면 그냥 만듭니다. */
      }
      const line = { at: new Date().toISOString(), ...record };
      fs.appendFileSync(file, JSON.stringify(line) + "\n", "utf8");
    } catch (_) {
      /* 기록을 못 남겨도 대화는 계속합니다. */
    }
  }

  /** 기록을 읽어 돌려줍니다. 표로 만들 때 씁니다. */
  function readTiming() {
    let raw;
    try {
      raw = fs.readFileSync(path.join(dir, TIMING_FILE), "utf8");
    } catch (_) {
      return [];
    }
    const out = [];
    for (const line of raw.split("\n")) {
      if (!line.trim()) continue;
      try {
        out.push(JSON.parse(line));
      } catch (_) {
        /* 깨진 줄은 건너뜁니다. */
      }
    }
    return out;
  }

  function rename(id, title) {
    const clean = String(title || "").replace(/\s+/g, " ").trim().slice(0, 80);
    if (!clean) return null;
    return update(id, { title: clean });
  }

  /** 마지막 메시지 몇 개를 요약해 다음 AI 에게 넘길 글을 만듭니다 (X-4 4번 (나)). */
  function recentSummary(id, count = 10) {
    const messages = read(id).slice(-count);
    if (!messages.length) return "";
    const lines = messages.map((m) => {
      const who = m.role === "me" ? "사용자" : m.ai || "AI";
      const text = String(m.text || "").replace(/\s+/g, " ").trim().slice(0, 300);
      return `- ${who}: ${text}`;
    });
    return lines.join("\n");
  }

  return {
    dir,
    list,
    get,
    create,
    update,
    append,
    writePartial,
    clearPartial,
    promotePartial,
    read,
    remove,
    rename,
    recentSummary,
    appendTiming,
    readTiming,
  };
}

module.exports = {
  createChatStore,
  CHAT_DIR,
  TIMING_FILE,
  PARTIAL_SUFFIX,
  safeId,
  titleFrom,
  MAX_REPLAY,
};

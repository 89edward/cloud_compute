/*
 * 오른쪽 미리보기 패널에 보낼 파일을 읽습니다.
 *
 * 파일은 HTTP 로 내보내지 않고 이미 열려 있는 WebSocket 으로 보냅니다.
 *
 * 왜 그렇게 하는가: HTML 미리보기는 `<iframe sandbox="allow-scripts">` 안에서 돌고,
 * 거기에 주소(src)를 주려면 그 주소에 연결 코드를 실어야 합니다. 그러면 iframe 안의
 * 스크립트가 location 에서 연결 코드를 읽어 브릿지에 붙을 수 있습니다. 내용을
 * WebSocket 으로 받아 srcdoc 에 넣으면 iframe 에 아무 주소도 주지 않게 됩니다.
 */

"use strict";

const fs = require("fs");
const path = require("path");

/** 한 번에 보낼 수 있는 미리보기 크기. 이보다 크면 건너뜁니다. */
const MAX_PREVIEW_BYTES = 5 * 1024 * 1024;

/** 파일 목록에서 빼는 폴더. */
const SKIP_DIRS = new Set([
  "node_modules",
  ".git",
  ".chat",
  ".claude",
  ".codex",
  ".gemini",
  "__pycache__",
  ".venv",
]);

const TEXT_EXT = new Set([
  ".md", ".txt", ".csv", ".tsv", ".json", ".log", ".xml", ".yml", ".yaml",
  ".c", ".h", ".cpp", ".cc", ".hpp", ".py", ".java", ".js", ".mjs", ".cjs",
  ".ts", ".tsx", ".jsx", ".css", ".sql", ".sh", ".r", ".go", ".rs", ".kt",
  ".swift", ".rb", ".php", ".ini", ".toml", ".cfg", ".gitignore", ".env",
]);

const IMAGE_TYPES = {
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".gif": "image/gif",
  ".webp": "image/webp",
  ".svg": "image/svg+xml",
  ".bmp": "image/bmp",
};

/**
 * 작업 폴더 안의 실제 경로로 바꿉니다. 밖이면 null.
 *
 * 심볼릭 링크로 빠져나가는 것도 막으려고 실제 경로(realpath)까지 봅니다.
 */
function resolveInside(workdir, relative) {
  if (typeof relative !== "string" || !relative) return null;
  const root = path.resolve(workdir);
  const full = path.resolve(root, relative);
  const rel = path.relative(root, full);
  if (rel === "" || rel.startsWith("..") || path.isAbsolute(rel)) return null;
  try {
    const realRoot = fs.realpathSync(root);
    const realFull = fs.realpathSync(full);
    const realRel = path.relative(realRoot, realFull);
    if (realRel.startsWith("..") || path.isAbsolute(realRel)) return null;
  } catch (_) {
    return null; // 없는 파일
  }
  return full;
}

/** 확장자로 어떻게 보여 줄지 정합니다. */
function kindOf(name) {
  const ext = path.extname(name).toLowerCase();
  if (ext === ".md") return "markdown";
  if (ext === ".html" || ext === ".htm") return "html";
  if (ext === ".pdf") return "pdf";
  if (IMAGE_TYPES[ext]) return "image";
  if (TEXT_EXT.has(ext) || !ext) return "text";
  return "other";
}

/**
 * 미리보기 한 건을 읽습니다.
 *
 * @returns {{path: string, kind: string, text?: string, data?: string,
 *            mimeType?: string, bytes: number, note?: string}}
 */
function readPreview(workdir, relative) {
  const full = resolveInside(workdir, relative);
  if (!full) throw new Error("작업 폴더 안의 파일만 볼 수 있습니다.");

  const stat = fs.statSync(full);
  if (stat.isDirectory()) throw new Error("폴더는 미리보기를 할 수 없습니다.");

  const rel = path.relative(path.resolve(workdir), full).split(path.sep).join("/");
  const kind = kindOf(full);
  const base = { path: rel, kind, bytes: stat.size };

  if (stat.size > MAX_PREVIEW_BYTES) {
    return { ...base, kind: "too_big", note: "파일이 커서 미리보기를 건너뜁니다." };
  }

  if (kind === "image" || kind === "pdf") {
    return {
      ...base,
      mimeType: kind === "pdf" ? "application/pdf" : IMAGE_TYPES[path.extname(full).toLowerCase()],
      data: fs.readFileSync(full).toString("base64"),
    };
  }

  if (kind === "other") {
    return { ...base, note: "미리볼 수 없는 형식입니다." };
  }

  return { ...base, text: fs.readFileSync(full, "utf8") };
}

/**
 * 작업 폴더의 파일 목록. 깊이를 제한하고 도구 캐시는 뺍니다.
 */
function listFiles(workdir, { maxDepth = 4, limit = 400 } = {}) {
  const root = path.resolve(workdir);
  const found = [];

  const walk = (dir, depth) => {
    if (depth > maxDepth || found.length >= limit) return;
    let entries;
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch (_) {
      return;
    }
    for (const entry of entries) {
      if (found.length >= limit) return;
      if (entry.name.startsWith(".") && entry.isDirectory()) {
        if (SKIP_DIRS.has(entry.name)) continue;
      }
      if (entry.isDirectory()) {
        if (SKIP_DIRS.has(entry.name)) continue;
        walk(path.join(dir, entry.name), depth + 1);
        continue;
      }
      if (!entry.isFile()) continue;
      const full = path.join(dir, entry.name);
      let stat;
      try {
        stat = fs.statSync(full);
      } catch (_) {
        continue;
      }
      found.push({
        path: path.relative(root, full).split(path.sep).join("/"),
        bytes: stat.size,
        mtimeMs: stat.mtimeMs,
        kind: kindOf(entry.name),
      });
    }
  };

  walk(root, 0);
  // 최근에 바뀐 것부터. 방금 AI 가 만든 파일이 위에 옵니다.
  found.sort((a, b) => b.mtimeMs - a.mtimeMs);
  return found;
}

module.exports = {
  readPreview,
  listFiles,
  resolveInside,
  kindOf,
  MAX_PREVIEW_BYTES,
  SKIP_DIRS,
  IMAGE_TYPES,
};

/*
 * 채팅창에 끌어다 놓은 파일을 작업 폴더에 보관합니다.
 *
 * 왜 항상 저장하는가: 메시지에만 실어 보내면 AI 를 바꾼 순간 다음 AI 는 그 자료를
 * 볼 수 없습니다. `references/` 에 남겨 두면 GUIDE.md 가 세 도구 모두에게 그 폴더를
 * 읽으라고 안내하므로 전환해도 자료가 이어집니다.
 *
 * 보안: 파일 이름은 브라우저가 보낸 값이므로 믿지 않습니다. 폴더 구분자와 `..` 를
 * 떼어 내고, 허용 확장자와 크기를 확인하고, 마지막으로 references/ 안인지 다시 봅니다.
 */

"use strict";

const fs = require("fs");
const path = require("path");
const { pathToFileURL } = require("url");

const packages = require("./packages");

const REFERENCE_DIR = "references";

/*
 * PDF 글자 뽑기 라이브러리. 폴더에 넣지 않고 PC 공용 자리에서 한 번만 받습니다
 * (U-2). pdfjs 와 그 선택 의존성은 합쳐서 70MB 가 넘어, 폴더마다 두면 폴더
 * 크기 목표(65MB)를 혼자서 넘깁니다. 받지 못하면 원본만 저장합니다.
 */
const PDF_PACKAGE = "pdfjs-dist";
const PDF_VERSION = "6.5.438";

/** 파일 하나의 크기 제한. */
const MAX_BYTES = 30 * 1024 * 1024;

/*
 * 받아들일 확장자. 텍스트 · 문서 · 이미지만 둡니다.
 * 실행 파일(.exe, .ps1, .cmd ...)은 일부러 뺐습니다. 작업 폴더는 AI 가 읽는 곳입니다.
 */
const ALLOWED = new Set([
  ".pdf",
  ".md", ".txt", ".csv", ".tsv", ".json", ".log", ".xml", ".yml", ".yaml",
  ".png", ".jpg", ".jpeg", ".gif", ".webp",
  ".c", ".h", ".cpp", ".cc", ".hpp", ".py", ".java", ".js", ".mjs", ".ts",
  ".tsx", ".jsx", ".html", ".css", ".sql", ".sh", ".r", ".go", ".rs", ".kt",
  ".swift", ".rb", ".php", ".ipynb",
]);

const IMAGE_TYPES = {
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".gif": "image/gif",
  ".webp": "image/webp",
};

/**
 * 믿을 수 있는 파일 이름으로 바꿉니다.
 *
 * 폴더를 타고 올라가려는 이름(`../../.ssh/id_rsa`, `a\\b.txt`)은 마지막 조각만 남습니다.
 * 비어 버리면 null 을 돌려주고 호출하는 쪽이 거절합니다.
 */
function safeName(raw) {
  const text = String(raw || "");
  // 윈도우와 POSIX 구분자를 모두 끊고 마지막 조각만 씁니다.
  const last = text.split(/[\\/]/).pop() || "";
  const cleaned = last
    .replace(/[\u0000-\u001f\u007f]/g, "") // 제어 문자
    .replace(/^\.+/, "") // 앞의 점 (`..`, 숨김 파일)
    .replace(/[<>:"|?*]/g, "_") // 윈도우가 싫어하는 글자
    .trim();
  if (!cleaned || cleaned === "." || cleaned === "..") return null;
  return cleaned.slice(0, 120);
}

/** 같은 이름이 있으면 `자료 (2).pdf` 처럼 번호를 붙입니다. */
function freeName(dir, name) {
  const ext = path.extname(name);
  const base = name.slice(0, name.length - ext.length) || "file";
  let candidate = name;
  for (let n = 2; fs.existsSync(path.join(dir, candidate)) && n < 1000; n += 1) {
    candidate = `${base} (${n})${ext}`;
  }
  return candidate;
}

/** references/ 안인지 마지막으로 확인합니다. */
function insideReferences(workdir, fullPath) {
  const root = path.resolve(workdir, REFERENCE_DIR);
  const rel = path.relative(root, path.resolve(fullPath));
  return rel !== "" && !rel.startsWith("..") && !path.isAbsolute(rel);
}

/**
 * PDF 에서 글자를 뽑습니다. 스캔본처럼 글자가 없으면 빈 문자열입니다.
 * pdfjs 를 쓸 수 없으면 null 을 돌려주고, 원본만 저장합니다.
 */
async function pdfText(buffer, onProgress) {
  // 없으면 PC 공용 자리에 한 번 받습니다. 받는 동안 화면에 알립니다.
  const pkg = await packages.ensure(PDF_PACKAGE, PDF_VERSION, onProgress);
  if (!pkg) return null;

  let pdfjs;
  try {
    pdfjs = await import(pathToFileURL(path.join(pkg, "legacy/build/pdf.mjs")).href);
  } catch (_) {
    return null; // 설치가 깨졌습니다. 원본만 저장합니다.
  }
  /*
   * pdfjs 는 기본 글꼴과 CJK 표를 파일로 찾습니다. 인터넷에서 받지 않도록
   * 설치된 패키지 안의 경로를 알려 줍니다. 없으면 그냥 글자만 덜 나옵니다.
   */
  const asUrl = (dir) => {
    const full = path.join(pkg, dir);
    return fs.existsSync(full) ? `${pathToFileURL(full).href}/` : undefined;
  };
  try {
    const task = pdfjs.getDocument({
      data: new Uint8Array(buffer),
      standardFontDataUrl: asUrl("standard_fonts"),
      cMapUrl: asUrl("cmaps"),
      cMapPacked: true,
      useWorkerFetch: false,
      isEvalSupported: false,
      useSystemFonts: false,
      // 글꼴을 못 찾는다는 경고가 뜨지만 글자를 뽑는 데는 지장이 없습니다. 조용히 둡니다.
      verbosity: 0,
    });
    const doc = await task.promise;
    const pages = [];
    for (let n = 1; n <= doc.numPages; n += 1) {
      const page = await doc.getPage(n);
      const content = await page.getTextContent();
      const line = content.items
        .map((item) => (typeof item.str === "string" ? item.str : ""))
        .join(" ")
        .replace(/[ \t]+/g, " ")
        .trim();
      if (line) pages.push(`## ${n}쪽\n\n${line}`);
    }
    await task.destroy();
    return pages.join("\n\n");
  } catch (error) {
    // 암호가 걸렸거나 깨진 PDF. 원본만 저장하고 넘어갑니다.
    console.warn("[acp-term] PDF glyph extraction failed:", (error && error.message) || error);
    return null;
  }
}

/**
 * 파일 하나를 보관합니다.
 *
 * @returns {Promise<{path: string, bytes: number, textPath?: string, note?: string}>}
 *          path 는 작업 폴더 기준 상대 경로입니다. 메시지에 그대로 붙입니다.
 */
async function saveUpload({ workdir, name, buffer, onProgress }) {
  const clean = safeName(name);
  if (!clean) throw new Error("파일 이름을 쓸 수 없습니다.");

  const ext = path.extname(clean).toLowerCase();
  if (!ALLOWED.has(ext)) {
    throw new Error(`${ext || "확장자 없는 파일"} 은 올릴 수 없습니다.`);
  }
  if (!buffer || buffer.length === 0) throw new Error("빈 파일입니다.");
  if (buffer.length > MAX_BYTES) {
    throw new Error(`파일이 너무 큽니다 (최대 ${Math.round(MAX_BYTES / 1024 / 1024)}MB).`);
  }

  const dir = path.join(workdir, REFERENCE_DIR);
  fs.mkdirSync(dir, { recursive: true });

  const finalName = freeName(dir, clean);
  const full = path.join(dir, finalName);
  if (!insideReferences(workdir, full)) throw new Error("저장 위치가 올바르지 않습니다.");
  fs.writeFileSync(full, buffer);

  const result = {
    path: `${REFERENCE_DIR}/${finalName}`,
    bytes: buffer.length,
    mimeType: IMAGE_TYPES[ext] || null,
  };

  if (ext === ".pdf") {
    const text = await pdfText(buffer, onProgress);
    if (text === null) {
      result.note = "PDF 글자본을 만들지 못했습니다. 원본만 저장했습니다.";
    } else if (!text.trim()) {
      // 스캔한 PDF 는 글자가 들어 있지 않습니다.
      result.note = "이 PDF 에서 글자를 찾지 못했습니다 (스캔본일 수 있습니다). 원본만 저장했습니다.";
    } else {
      const textName = freeName(dir, `${finalName}.md`);
      const textFull = path.join(dir, textName);
      if (insideReferences(workdir, textFull)) {
        fs.writeFileSync(
          textFull,
          `# ${finalName} 에서 뽑은 글\n\n원본: \`${result.path}\`\n\n${text}\n`,
          "utf8"
        );
        result.textPath = `${REFERENCE_DIR}/${textName}`;
      }
    }
  }

  return result;
}

module.exports = {
  saveUpload,
  safeName,
  freeName,
  insideReferences,
  pdfText,
  REFERENCE_DIR,
  MAX_BYTES,
  ALLOWED,
  IMAGE_TYPES,
};

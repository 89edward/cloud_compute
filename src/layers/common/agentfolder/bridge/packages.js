/*
 * PC 에 한 번만 받아 두는 패키지 자리 (U-2).
 *
 * 왜 폴더 밖에 두는가: 받은 폴더 안에 `npm install` 로 다 받으면 폴더가 1.1GB 가
 * 됩니다. 그 대부분은 AI 연결 프로그램(어댑터)과 PDF 글자 뽑기 라이브러리인데,
 * 둘 다 **폴더마다 다를 이유가 없는 것**입니다. 그래서 PC 공용 자리에 한 번만
 * 받고, 폴더는 중계 코드와 꼭 필요한 패키지만 담습니다.
 *
 *   설치 자리: %LOCALAPPDATA%\AgentFolderMaker\adapters\
 *
 * 두 번째 폴더부터는 설치 없이 바로 연결됩니다. 이 자리를 지워도 다음 실행 때
 * 다시 받습니다. 설치가 실패해도 쓰는 쪽에서 대체 경로(어댑터는 `npx -y`, PDF 는
 * 원본만 저장)로 넘어가므로 멈추지 않습니다.
 */

"use strict";

const fs = require("fs");
const os = require("os");
const path = require("path");
const { spawn } = require("child_process");

/** PC 공용 설치 자리. 테스트는 ACP_TERM_PACKAGE_DIR 로 바꿔 씁니다. */
function packageDir() {
  const override = (process.env.ACP_TERM_PACKAGE_DIR || "").trim();
  if (override) return override;
  const base =
    process.env.LOCALAPPDATA ||
    (process.platform === "darwin"
      ? path.join(os.homedir(), "Library", "Application Support")
      : process.env.XDG_DATA_HOME || path.join(os.homedir(), ".local", "share"));
  return path.join(base, "AgentFolderMaker", "adapters");
}

/**
 * 패키지를 찾는 순서.
 *
 * 1순위는 폴더 안의 node_modules 입니다. 꼭 필요한 패키지(ACP SDK · PTY)가 거기
 * 있고, 개발할 때도 그 자리를 씁니다. 2순위가 PC 공용 자리입니다.
 */
function moduleRoots() {
  return [path.join(__dirname, "node_modules"), path.join(packageDir(), "node_modules")];
}

/** 패키지가 설치된 폴더. 없으면 null. */
function find(pkg) {
  const parts = pkg.split("/");
  for (const root of moduleRoots()) {
    const base = path.join(root, ...parts);
    if (fs.existsSync(path.join(base, "package.json"))) return base;
  }
  return null;
}

/**
 * 설치된 패키지의 실행 파일 경로.
 *
 * package.json 의 exports 가 내부 파일을 막아 두는 경우가 있어 require.resolve 대신
 * node_modules 를 직접 봅니다.
 */
function entry(pkg) {
  const base = find(pkg);
  if (!base) return null;
  try {
    const meta = JSON.parse(fs.readFileSync(path.join(base, "package.json"), "utf8"));
    const bin = typeof meta.bin === "string" ? meta.bin : Object.values(meta.bin || {})[0];
    const file = path.join(base, bin || "dist/index.js");
    return fs.existsSync(file) ? file : null;
  } catch (_) {
    return null;
  }
}

/** PC 공용 자리에 한 번 설치합니다. 성공하면 true. */
function install(pkg, version) {
  return new Promise((resolve) => {
    const dir = packageDir();
    try {
      fs.mkdirSync(dir, { recursive: true });
    } catch (_) {
      resolve(false);
      return;
    }
    const spec = version ? pkg + "@" + version : pkg;
    const child = spawn(
      "npm",
      ["install", "--prefix", dir, "--no-audit", "--no-fund", "--loglevel", "error", spec],
      { stdio: "ignore", shell: process.platform === "win32" }
    );
    child.on("exit", (code) => resolve(code === 0));
    child.on("error", () => resolve(false));
  });
}

/** 없으면 받아 두고, 설치된 폴더를 돌려줍니다. 실패하면 null. */
async function ensure(pkg, version, onProgress) {
  const found = find(pkg);
  if (found) return found;
  if (onProgress) onProgress();
  const ok = await install(pkg, version);
  return ok ? find(pkg) : null;
}

module.exports = { packageDir, moduleRoots, find, entry, install, ensure };

/*
 * 설치 직후 쓰지 않는 바이너리를 지웁니다 (U-2).
 *
 * `node-pty` 는 모든 플랫폼의 미리 빌드된 바이너리를 함께 담고 옵니다.
 * 합쳐서 58MB 인데, 이 PC 에서 쓰는 것은 그중 하나뿐입니다.
 *
 *   prebuilds/win32-x64     29.7MB   <- 쓰는 것 (x64 Windows)
 *   prebuilds/win32-arm64   28.0MB   <- 안 쓰는 것
 *   prebuilds/darwin-x64     0.1MB
 *   prebuilds/darwin-arm64   0.1MB
 *
 * 폴더 크기 목표(65MB)의 절반을 안 쓰는 바이너리가 차지하므로 지웁니다.
 * `npm install` 을 다시 하면 되돌아오고, 그때 이 파일이 또 지웁니다
 * (package.json 의 postinstall).
 *
 * 지우기에 실패해도 그냥 넘어갑니다. 폴더가 조금 큰 것은 멈출 이유가 아닙니다.
 */

"use strict";

const fs = require("fs");
const path = require("path");

/** 이 PC 가 쓰는 조합. node-pty 의 폴더 이름과 같은 규칙이다. */
const KEEP = `${process.platform}-${process.arch}`;

function trimPrebuilds(moduleName) {
  const dir = path.join(__dirname, "node_modules", moduleName, "prebuilds");
  let names;
  try {
    names = fs.readdirSync(dir);
  } catch (_) {
    return 0; // 설치되지 않았거나 prebuilds 가 없다
  }
  let removed = 0;
  for (const name of names) {
    if (name === KEEP) continue;
    try {
      fs.rmSync(path.join(dir, name), { recursive: true, force: true });
      removed += 1;
    } catch (_) {
      // 쓰는 중이거나 권한이 없다. 넘어간다.
    }
  }
  return removed;
}

function main() {
  const removed = trimPrebuilds("node-pty");
  if (removed > 0) {
    console.log(`[acp-term] removed ${removed} unused prebuild(s), keeping ${KEEP}`);
  }
}

if (require.main === module) main();

module.exports = { trimPrebuilds, KEEP };

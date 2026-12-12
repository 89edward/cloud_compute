/*
 * 워크스페이스 화면 개선(W-1 ~ W-4)과 사이트로 옮긴 결과(U-1)가 되돌아가지 않도록
 * 못을 박는다.
 *
 * 화면 코드는 브라우저에서 도는 글이라, 여기서는 "그 규칙이 코드에 남아 있는가"를
 * 본다. 실제로 보이는 모습은 사람이 PC 에서 확인한다.
 *
 * U-1 뒤로 화면 파일(index.html · workspace.js · workspace.css)은 사이트
 * `web/workspace/` 에 있고, 중계 코드(chat.js · acp.js 등)만 `acp-term/` 에 있다.
 * 받은 폴더에는 web/ 이 없으므로, 화면 쪽 검사는 개발용 저장소에서만 돌린다.
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
/** 사이트의 화면 폴더. 받은 폴더에는 없다. */
const UI = path.resolve(ROOT, "..", "web", "workspace");
const hasUi = fs.existsSync(UI);

/** 화면 파일은 사이트에서, 그 밖의 것은 브릿지에서 읽는다. */
const read = (name) => {
  const fromUi = path.join(UI, name);
  if (hasUi && fs.existsSync(fromUi)) return fs.readFileSync(fromUi, "utf8");
  return fs.readFileSync(path.join(ROOT, name), "utf8");
};

/** 주석을 뺀 실제 코드만 본다. */
function code(text) {
  return text
    .split("\n")
    .filter((line) => !line.trimStart().startsWith("//") && !line.trimStart().startsWith("*"))
    .join("\n");
}

describe("W-1 채팅 가독성", () => {
  it("도구 호출은 한 줄로 묶는다", () => {
    const js = read("workspace.js");
    assert.match(js, /function noteTool/);
    assert.match(js, /function drawToolLine/);
    assert.match(js, /작업 \$\{items\.length\}개 완료/);
    assert.match(js, /작업 중…/);
    // 호출마다 카드를 따로 만들던 코드는 없어야 한다
    assert.ok(!js.includes("toolCards"), "카드를 하나씩 쌓는 방식이 남아 있다");
  });

  it("실패한 작업은 접힌 줄에 표시한다", () => {
    const js = read("workspace.js");
    assert.match(js, /실패 \$\{failed\}/);
    assert.match(read("workspace.css"), /\.tool-line \.fail/);
  });

  it("연결·전환 안내를 채팅에 넣지 않는다", () => {
    const js = code(read("workspace.js"));
    for (const banned of ["를 띄웁니다", "와 연결됐습니다"]) {
      assert.ok(!js.includes(banned), `채팅 문구가 남아 있다: ${banned}`);
    }
    // 상태 글자로는 알린다
    assert.match(js, /setStatus\("연결됨", "ok"\)/);
    // 구분선은 채팅에도 상태에도 넣지 않는다
    assert.match(js, /case "divider":[\s\S]{0,260}return;/);
    assert.ok(!js.includes('divider(event.text)'), '구분선을 아직 채팅에 넣는다');
  });

  it("오류는 채팅에 그대로 남긴다", () => {
    const js = read("workspace.js");
    assert.match(js, /case "login_needed":[\s\S]{0,200}notice\(event\.text, true\)/);
    assert.match(js, /case "error":[\s\S]{0,200}notice\(event\.text, true\)/);
  });

  it("전환 직후 첫 답변을 짧게 요청한다", () => {
    const chat = read("chat.js");
    assert.match(chat, /1~2문장으로만 답하라/);
    assert.match(chat, /계획이나 설명을 다시 늘어놓지 말고/);
  });
});

describe("W-2 응답 속도", () => {
  it("쓰고 있는 AI 를 다시 눌러도 아무 일도 하지 않는다", () => {
    const chat = read("chat.js");
    assert.match(chat, /active && active\.tool === tool/);
    assert.match(chat, /already: true/);
  });

  it("어댑터는 PC 에 한 번만 설치한다 (U-2)", () => {
    const acp = require(path.join(ROOT, "acp.js"));
    assert.equal(typeof acp.ensureAdapter, "function");
    // 폴더 안(.adapters)이 아니라 PC 공용 자리다. 폴더마다 1GB 가 쌓이지 않는다.
    assert.ok(!acp.ADAPTER_DIR.includes(".adapters"), acp.ADAPTER_DIR);
    assert.ok(acp.ADAPTER_DIR.includes("AgentFolderMaker"), acp.ADAPTER_DIR);
    assert.ok(!acp.ADAPTER_DIR.startsWith(ROOT), "받은 폴더 안이면 안 된다");
    const source = read("packages.js");
    assert.match(source, /npm[\s\S]{0,120}--prefix/);
    // 설치가 안 되면 npx 로 돌아간다
    assert.match(read("acp.js"), /npx -y @agentclientprotocol\/claude-agent-acp@/);
  });

  it("설치된 어댑터를 두 군데서 찾는다", () => {
    const source = read("packages.js");
    // 1순위 폴더 안, 2순위 PC 공용 자리.
    assert.match(source, /path\.join\(__dirname, "node_modules"\)/);
    assert.match(source, /path\.join\(packageDir\(\), "node_modules"\)/);
  });

  it("공용 자리는 환경변수로 바꿀 수 있다", () => {
    // 테스트가 사용자의 실제 %LOCALAPPDATA% 를 건드리지 않게 하는 통로다.
    const before = process.env.ACP_TERM_PACKAGE_DIR;
    try {
      process.env.ACP_TERM_PACKAGE_DIR = path.join(ROOT, "test", "tmp-pkgs");
      delete require.cache[require.resolve(path.join(ROOT, "packages.js"))];
      const packages = require(path.join(ROOT, "packages.js"));
      assert.equal(packages.packageDir(), path.join(ROOT, "test", "tmp-pkgs"));
      assert.equal(packages.find("이런-패키지는-없다"), null);
    } finally {
      if (before === undefined) delete process.env.ACP_TERM_PACKAGE_DIR;
      else process.env.ACP_TERM_PACKAGE_DIR = before;
      delete require.cache[require.resolve(path.join(ROOT, "packages.js"))];
    }
  });

  it("폴더에는 무거운 패키지를 넣지 않는다 (U-2)", () => {
    const meta = JSON.parse(read("package.json"));
    const shipped = Object.keys({ ...meta.dependencies, ...meta.optionalDependencies });
    // ACP SDK 와 WebSocket, 터미널 탭용 PTY 만 남는다.
    assert.deepEqual(shipped.sort(), ["@agentclientprotocol/sdk", "node-pty", "ws"]);
    for (const heavy of [
      "pdfjs-dist",
      "@agentclientprotocol/claude-agent-acp",
      "@agentclientprotocol/codex-acp",
    ]) {
      assert.ok(!shipped.includes(heavy), `${heavy} 는 PC 공용 자리에서 받는다`);
    }
    // 설치 직후 안 쓰는 PTY 바이너리를 지운다.
    assert.equal(meta.scripts.postinstall, "node trim.js");
  });

  it("안 쓰는 PTY 바이너리만 지운다", () => {
    const { trimPrebuilds, KEEP } = require(path.join(ROOT, "trim.js"));
    assert.equal(KEEP, `${process.platform}-${process.arch}`);
    // 설치되지 않은 패키지에 대해서는 아무 일도 하지 않는다.
    assert.equal(trimPrebuilds("이런-패키지는-없다"), 0);
  });

  it("저장 중에는 버튼이 바뀌고 다시 눌리지 않는다", () => {
    const js = read("workspace.js");
    assert.match(js, /저장 중…/);
    assert.match(js, /\$\("save"\)\.disabled = true/);
  });
});

describe("W-3 대화창", () => {
  it("패널은 기본으로 닫혀 있고 상태를 기억한다", () => {
    const js = read("workspace.js");
    assert.match(js, /PANEL_KEY/);
    assert.match(js, /localStorage/);
    // 기억된 값이 없으면 닫힌 채로 시작
    assert.match(js, /if \(panelWasOpen\(\)\) unfold\(false\);\s*\n\s*else fold\(false\);/);
  });

  it("대화 폭과 글자 크기를 읽기 좋게 둔다", () => {
    const css = read("workspace.css");
    assert.match(css, /\.msgs \{[^}]*font-size: 16px/);
    assert.match(css, /line-height: 1\.7/);
    assert.match(css, /max-width: 760px/);
    assert.match(css, /\.layout\.folded \.main \{[^}]*margin: 0 auto/);
  });
});

describe("W-4 파일 올리기", () => {
  it("업로드는 미리보기 패널을 열지 않는다", () => {
    const js = read("workspace.js");
    assert.match(js, /justUploaded/);
    assert.match(js, /case "file":[\s\S]{0,300}justUploaded\.has\(event\.path\)/);
    /*
     * AI 가 쓴 파일이라고 패널을 가로채지 않는다. 사용자가 누르거나(requested),
     * AI 가 만든 결과물일 때(artifact, X-2)만 열린다. 올린 자료는 둘 다 아니다.
     */
    assert.match(js, /reveal: Boolean\(event\.requested \|\| event\.artifact\)/);
    assert.match(read("chat.js"), /requested: force/);
  });

  it("칩으로만 알린다", () => {
    const js = read("workspace.js");
    assert.match(js, /올리는 중…/);
    assert.match(js, /업로드됨/);
    assert.match(js, /실패 \(\$\{event\.text\}\)/);
  });

  it("AI 용 글자본은 파일 목록에서 숨긴다", () => {
    const js = read("workspace.js");
    assert.ok(js.includes(".pdf\\.md$"), "글자본을 거르는 규칙이 없다");
    // 파일 자체는 그대로 만든다
    assert.match(read("uploads.js"), /\$\{finalName\}\.md/);
  });
});

/*
 * U-1. 화면은 사이트가 내려주고, 브릿지는 중계만 한다.
 */
describe("U-1 화면을 사이트로", () => {
  it("화면 파일은 사이트에 있고 브릿지에는 없다", () => {
    if (!hasUi) return;
    for (const name of ["index.html", "workspace.js", "workspace.css"]) {
      assert.ok(fs.existsSync(path.join(UI, name)), `사이트에 ${name} 이 없다`);
    }
    for (const name of ["workspace.html", "workspace.js", "workspace.css", "vendor"]) {
      assert.equal(
        fs.existsSync(path.join(ROOT, name)),
        false,
        `브릿지에 화면 파일이 남아 있다: ${name}`
      );
    }
  });

  it("브릿지는 화면을 들고 있지 않고 사이트에서 받아 온다", () => {
    const source = read("server.js");
    assert.ok(!source.includes("workspace.html"), "아직 화면 파일을 읽는다");
    assert.ok(!source.includes("__TOKEN__"), "아직 화면에 연결 코드를 박아 넣는다");
    // 껍데기는 사이트의 /workspace/ 를 받아 와 붙인다 (LNA 권한을 안 묻는 길).
    assert.match(source, /fetch\(SITE \+ "\/workspace\/"/);
    assert.match(source, /\$\{SITE\}\/workspace/);
    // 화면 마크업을 껍데기에 베껴 두면 사이트를 고쳐도 안 바뀐다.
    for (const mark of ["data-panel=", 'id="gate-token"', 'class="topbar"']) {
      assert.ok(!source.includes(mark), `껍데기가 화면 마크업을 들고 있다: ${mark}`);
    }
    // 인라인 스크립트는 해시로만 허용한다.
    assert.match(source, /sha256-\$\{hash\}/);
    assert.ok(!source.includes("script-src 'unsafe-inline'"), "스크립트를 열어 뒀다");
  });

  it("사이트 화면에서 127.0.0.1 을 직접 불러오지 않는다", () => {
    if (!hasUi) return;
    const page = read("index.html");
    // 설명 주석에는 브릿지 주소가 나온다. 실제로 도는 코드만 본다.
    const js = code(read("workspace.js"));
    // iframe · img · a · link · script 의 주소로 브릿지를 가리키면 안 된다.
    const banned = /(src|href)\s*=\s*["'`][^"'`]*127\.0\.0\.1/i;
    assert.ok(!banned.test(page), "페이지가 브릿지 주소를 직접 불러온다");
    assert.ok(!banned.test(js), "스크립트가 브릿지 주소를 직접 불러온다");
    // 브릿지로 가는 길은 WebSocket 하나뿐이다.
    const hits = [...js.matchAll(/127\.0\.0\.1/g)].length;
    assert.equal(hits, 1, "브릿지 주소를 쓰는 곳은 WebSocket 한 군데여야 한다");
    assert.match(js, /new WebSocket\(\s*`ws:\/\/127\.0\.0\.1:\$\{PORT\}/);
  });

  it("미리보기는 srcdoc 샌드박스로만 띄운다", () => {
    if (!hasUi) return;
    const js = code(read("workspace.js"));
    assert.match(js, /srcdoc:/);
    assert.ok(!js.includes("allow-same-origin"), "allow-same-origin 이 들어갔다");
    assert.match(js, /sandbox[\s\S]{0,40}allow-scripts/);
  });

  it("연결 코드는 사용자가 넣고 주소에 남기지 않는다", () => {
    if (!hasUi) return;
    const page = read("index.html");
    const js = read("workspace.js");
    assert.match(page, /id="gate-token"/);
    assert.match(page, /id="gate-port"/);
    assert.ok(!page.includes("__TOKEN__"), "화면에 연결 코드를 박아 둔 자리가 남아 있다");
    // 주소로 받은 연결 코드는 읽은 뒤 주소창에서 지운다.
    assert.match(js, /history\.replaceState/);
    // 브라우저를 닫으면 사라지는 자리에만 둔다.
    assert.match(js, /sessionStorage/);
    assert.ok(!/localStorage\.(set|get)Item\((TOKEN_KEY|"acp\.token")/.test(js));
  });

  it("브릿지가 꺼져 있으면 안내하고 계속 기다린다", () => {
    if (!hasUi) return;
    const js = read("workspace.js");
    assert.match(js, /내 PC 브릿지가 꺼져 있습니다/);
    assert.match(js, /start\.cmd 를 실행해 주세요/);
    assert.match(js, /로컬 네트워크 접근/);
    assert.match(js, /setTimeout\(connect, 5000\)/);
  });

  it("브릿지가 오래되면 연결 프로그램만 업데이트하는 명령을 보여 준다 (2026-12-06)", () => {
    const server = read("server.js");
    assert.match(server, /protocolVersion: PROTOCOL_VERSION/);
    if (!hasUi) return;
    const js = read("workspace.js");
    assert.match(js, /NEEDS_PROTOCOL/);
    assert.match(js, /FULL_PROTOCOL/);
    assert.match(js, /폴더가 오래됐습니다/);
    assert.match(js, /\/bridge\/update\.ps1/);
  });

  it("브릿지가 제 주소로 워크스페이스를 연다", () => {
    const server = read("server.js");
    // 기본은 브릿지 주소다. 같은 출처라 크롬이 로컬 네트워크 접근을 안 묻는다.
    assert.match(server, /const bridgeLink = `http:\/\/127\.0\.0\.1:\$\{PORT\}\/`/);
    assert.match(server, /const workspaceLink = `\$\{SITE\}\/workspace`/);
    assert.match(server, /if \(OPEN_BROWSER\) openInBrowser\(bridgeLink\)/);
    // start.cmd 에도 그 주소를 적어 둔다. 자동으로 안 열렸을 때 보고 열 수 있다.
    const cmd = fs.readFileSync(path.join(ROOT, "start.cmd"), "utf8");
    assert.match(cmd, /(__WORKSPACE_URL__|https?:\/\/[^\s)]+\/workspace)/);
  });
});

/*
 * X-2. 결과물은 저절로 뜨고, 원문도 볼 수 있다.
 */
describe("X-2 결과물 미리보기", () => {
  it("결과물일 때만 패널을 연다", () => {
    if (!hasUi) return;
    const js = code(read("workspace.js"));
    assert.match(js, /reveal: Boolean\(event\.requested \|\| event\.artifact\)/);
    // 업로드로 여는 길은 그대로 막혀 있다 (W-4).
    assert.match(js, /justUploaded\.has\(event\.path\)/);
  });

  it("답이 끝나면 결과물 카드를 단다", () => {
    if (!hasUi) return;
    const js = code(read("workspace.js"));
    assert.match(js, /turnArtifacts/);
    assert.match(js, /add\(artifactCard\(\{ path \}\)\)/);
    assert.match(js, /function artifactCard/);
  });

  it("미리보기 창은 결과물만 보여 주고 [코드] 전환은 없다 (2026-12-06)", () => {
    if (!hasUi) return;
    const page = read("index.html");
    const js = code(read("workspace.js"));
    assert.doesNotMatch(page, /data-view="code"/);
    assert.doesNotMatch(js, /function setPreviewMode/);
    // 코드가 필요하면 원래 형식 그대로 내보내 본다.
    assert.match(page, /id="export"/);
  });

  it("결과물을 띄우느라 페이지가 다른 주소로 가지 않는다", () => {
    if (!hasUi) return;
    const js = code(read("workspace.js"));
    assert.ok(!/location\.href\s*=/.test(js), "페이지를 다른 주소로 보내면 연결이 끊긴다");
    assert.ok(!/window\.open\(/.test(js), "새 창을 열려면 target=_blank 로 해야 한다");
  });

  it("사용자가 올린 자료와 지침 파일은 결과물이 아니다", () => {
    const chat = read("chat.js");
    assert.match(chat, /function isArtifact/);
    for (const skipped of ["references", ".chat", "acp-term"]) {
      assert.ok(chat.includes(`"${skipped}"`), `${skipped} 를 빼는 규칙이 없다`);
    }
    assert.match(chat, /pdf\\.md\$/);
    assert.match(chat, /"SESSION\.md"/);
    // 답하는 중에 폴더에서 생긴 파일도 결과물로 본다.
    assert.match(chat, /if \(busy && noteArtifact\(relativePath\)\) return/);
  });
});

/*
 * Z-1 · Z-2 · Z-4 (2026-12-04). 실제로 쓰다가 난 일을 못 박는다.
 *
 * 화면 코드는 브라우저에서 도는 글이라, 여기서는 "그 규칙이 코드에 남아 있는가"
 * 를 본다. 조각을 이어 붙이는 셈은 stream.test.mjs 가 실제로 돌려 본다.
 */
describe("Z-1 대화 기록 복원 (화면)", () => {
  it("브릿지가 알려 준 대화 ID 를 적어 둔다", () => {
    if (!hasUi) return;
    const js = code(read("workspace.js"));
    // 대화는 첫 질문 때 브릿지가 만든다. 그때 오는 목록에서 적어 두지 않으면
    // 새로 고쳤을 때 되살릴 대화를 알 수 없다.
    assert.match(js, /function renderChats[\s\S]{0,400}rememberChat\(chatId\)/);
  });

  it("연결되면 목록과 마지막 대화를 먼저 요청한다", () => {
    if (!hasUi) return;
    const js = code(read("workspace.js"));
    assert.match(js, /send\(\{ t: "chats" \}\)[\s\S]{0,300}chat_open/);
    assert.match(js, /const back = lastChat\(\)/);
  });
});

describe("Z-2 링크는 새 탭으로", () => {
  it("그린 답의 모든 링크에 target 과 rel 을 붙인다", () => {
    if (!hasUi) return;
    const js = code(read("workspace.js"));
    assert.match(js, /function openLinksInNewTab/);
    assert.match(js, /querySelectorAll\("a\[href\]"\)/);
    assert.match(js, /link\.target = "_blank"/);
    assert.match(js, /link\.rel = "noopener noreferrer"/);
  });

  it("글을 넣는 곳마다 빠짐없이 적용한다", () => {
    if (!hasUi) return;
    const js = code(read("workspace.js"));
    // innerHTML 을 쓰는 곳은 renderMarkdown 한 곳뿐이고, 그 바로 뒤에서 링크를 고친다.
    const writes = js.match(/\.innerHTML\s*=/g) || [];
    assert.equal(writes.length, 1, "글을 넣는 곳이 늘었다. 링크 처리도 함께 해야 한다");
    assert.match(js, /\.innerHTML = window\.DOMPurify\.sanitize\([\s\S]{0,200}openLinksInNewTab\(node\)/);
  });
});

describe("Z-4 답 조각 (화면)", () => {
  it("조각은 한 말풍선에 이어 붙인다", () => {
    if (!hasUi) return;
    const js = code(read("workspace.js"));
    assert.match(js, /window\.ChatStream\.createStream/);
    assert.match(js, /open: \(\) => bubbleFor\("ai"\)/);
    // 조각마다 말풍선을 새로 만들던 길은 없어야 한다.
    assert.ok(
      !/case "chunk"[\s\S]{0,400}add\(el\("p"/.test(js),
      "조각마다 줄을 만드는 코드가 남아 있다"
    );
    assert.match(read("index.html"), /workspace\/stream\.js/);
  });

  it("답이 끝나면 남은 조각까지 그린다", () => {
    if (!hasUi) return;
    const js = code(read("workspace.js"));
    assert.match(js, /function endStream[\s\S]{0,200}streaming\.flush\(\)/);
    assert.match(js, /case "stop":\s*\n\s*streaming = endStream\(\)/);
  });

  it("생각 조각은 작업 중 줄 안에 접어 둔다", () => {
    if (!hasUi) return;
    const js = code(read("workspace.js"));
    assert.match(js, /function noteThought/);
    assert.match(js, /run\.thought \+= text/);
    // 본문 말풍선으로 가지 않는다.
    assert.ok(!/case "thought":[\s\S]{0,200}bubbleFor/.test(js), "생각이 말풍선으로 간다");
    assert.match(read("workspace.css"), /\.tool-list li\.thought/);
  });
});

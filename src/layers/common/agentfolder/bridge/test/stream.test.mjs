/*
 * 조각으로 오는 답을 한 말풍선에 이어 붙이는 일 (Z-4, 2026-12-04).
 *
 * 실제로 났던 일: 답이 `목` / `차를 만들었고` / `, 지` 처럼 조각마다 한 줄씩
 * 끊겨 보였다. 그래서 여기서 못을 박는다. 조각 20개를 넣으면 말풍선은 하나고,
 * 글은 조각을 순서대로 이은 것과 같아야 한다.
 *
 * 화면 파일은 사이트 `web/workspace/` 에 있다. 받은 폴더에는 없으므로
 * 개발용 저장소에서만 돈다.
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const FILE = path.resolve(ROOT, "..", "web", "workspace", "stream.js");
const hasUi = fs.existsSync(FILE);

/** 시계와 타이머를 손으로 돌린다. 시험이 실제 시간을 기다리지 않게. */
function harness({ every = 100 } = {}) {
  let clock = 1000;
  let pending = null;
  const bubbles = [];
  const drawn = [];

  const stream = require(FILE).createStream({
    every,
    open: () => {
      const bubble = { id: bubbles.length + 1, text: "" };
      bubbles.push(bubble);
      return bubble;
    },
    draw: (bubble, text) => {
      bubble.text = text;
      drawn.push(text);
    },
    now: () => clock,
    later: (fn, ms) => {
      pending = { fn, at: clock + ms };
      return 1;
    },
    cancel: () => {
      pending = null;
    },
  });

  return {
    stream,
    bubbles,
    drawn,
    /** 시간을 흘려 잡아 둔 그리기를 실행한다. */
    tick(ms) {
      clock += ms;
      if (pending && pending.at <= clock) {
        const fn = pending.fn;
        pending = null;
        fn();
      }
    },
  };
}

describe("Z-4 답 조각 이어 붙이기", { skip: hasUi ? false : "화면 파일이 없는 폴더" }, () => {
  it("조각 20개를 넣으면 말풍선 하나에 순서대로 이어 붙는다", () => {
    const { stream, bubbles, tick } = harness();
    const pieces = [];
    for (let i = 0; i < 20; i++) pieces.push(`조각${i} `);
    for (const piece of pieces) {
      stream.push(piece);
      tick(10); // 10ms 마다 한 조각: 100ms 간격보다 자주 온다
    }
    stream.flush();

    assert.equal(bubbles.length, 1, "말풍선이 하나가 아니다");
    assert.equal(stream.text, pieces.join(""));
    assert.equal(bubbles[0].text, pieces.join(""), "화면에 그려진 글이 다르다");
  });

  it("조각마다 그리지 않는다. 100ms 에 한 번만 그린다", () => {
    const { stream, drawn, tick } = harness();
    for (let i = 0; i < 20; i++) {
      stream.push("가");
      tick(10);
    }
    // 200ms 동안 20조각. 매번 그렸으면 20번이다.
    assert.ok(drawn.length < 20, `조각마다 다시 그렸다 (${drawn.length}번)`);
    assert.ok(drawn.length >= 2, "너무 드물게 그린다");
  });

  it("그릴 때마다 그때까지 이어 붙인 전체 글을 넘긴다", () => {
    const { stream, drawn, tick } = harness();
    stream.push("처음");
    tick(10);
    stream.push(" 다음");
    tick(200);
    stream.flush();
    for (const text of drawn) {
      assert.ok("처음 다음".startsWith(text), `조각만 그렸다: ${text}`);
    }
    assert.equal(drawn[drawn.length - 1], "처음 다음");
  });

  it("끝에 온 조각도 빠지지 않는다", () => {
    const { stream, bubbles, tick } = harness();
    stream.push("앞부분");
    tick(5);
    // 100ms 가 지나기 전에 답이 끝났다. flush 가 없으면 이 글은 화면에 안 남는다.
    stream.push("마지막 글자");
    stream.flush();
    assert.equal(bubbles[0].text, "앞부분마지막 글자");
  });

  it("조각이 하나도 없으면 말풍선을 만들지 않는다", () => {
    const { stream, bubbles } = harness();
    stream.push("");
    stream.flush();
    assert.equal(bubbles.length, 0);
    assert.equal(stream.text, "");
  });
});

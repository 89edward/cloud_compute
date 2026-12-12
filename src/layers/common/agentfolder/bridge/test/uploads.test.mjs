/*
 * 채팅창 파일 올리기 시험.
 *
 * 파일 이름은 브라우저가 보낸 값이라 믿지 않습니다. 여기서 막는 것들:
 * 경로 조작, 허용하지 않는 확장자, 크기 초과, 이름 충돌.
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { after, describe, it } from "node:test";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { blankPdf, tinyPdf } from "./make-pdf.mjs";

const require = createRequire(import.meta.url);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const uploads = require(path.join(HERE, "..", "uploads.js"));

const dirs = [];
function workdir() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "acp-up-"));
  dirs.push(dir);
  return dir;
}
after(() => {
  for (const dir of dirs) {
    try {
      fs.rmSync(dir, { recursive: true, force: true });
    } catch (_) {}
  }
});

describe("파일 이름 손질", () => {
  it("폴더를 타고 올라가려는 이름은 마지막 조각만 남는다", () => {
    assert.equal(uploads.safeName("../../.ssh/id_rsa"), "id_rsa");
    assert.equal(uploads.safeName("..\\..\\windows\\system32\\drivers\\etc\\hosts"), "hosts");
    assert.equal(uploads.safeName("/etc/passwd"), "passwd");
    assert.equal(uploads.safeName("자료.md"), "자료.md");
  });

  it("점으로만 된 이름과 빈 이름은 거절한다", () => {
    assert.equal(uploads.safeName(".."), null);
    assert.equal(uploads.safeName("."), null);
    assert.equal(uploads.safeName(""), null);
    assert.equal(uploads.safeName("../.."), null);
  });

  it("윈도우가 싫어하는 글자와 제어 문자를 지운다", () => {
    assert.equal(uploads.safeName('a:b"c?d.txt'), "a_b_c_d.txt");
    assert.equal(uploads.safeName("메모\u0000.md"), "메모.md");
  });
});

describe("보관", () => {
  it("references/ 에 저장하고 상대 경로를 돌려준다", async () => {
    const dir = workdir();
    const saved = await uploads.saveUpload({
      workdir: dir,
      name: "강의자료.md",
      buffer: Buffer.from("# 1주차\n포인터는 주소다.\n", "utf8"),
    });
    assert.equal(saved.path, "references/강의자료.md");
    assert.equal(
      fs.readFileSync(path.join(dir, saved.path), "utf8"),
      "# 1주차\n포인터는 주소다.\n"
    );
  });

  it("경로 조작 이름을 줘도 references/ 밖으로 나가지 않는다", async () => {
    const dir = workdir();
    const saved = await uploads.saveUpload({
      workdir: dir,
      name: "../../탈출.md",
      buffer: Buffer.from("x", "utf8"),
    });
    assert.equal(saved.path, "references/탈출.md");
    assert.ok(fs.existsSync(path.join(dir, "references", "탈출.md")));
    assert.ok(!fs.existsSync(path.join(path.dirname(dir), "탈출.md")), "상위 폴더에 생기면 안 된다");
  });

  it("같은 이름이면 번호를 붙인다", async () => {
    const dir = workdir();
    const one = await uploads.saveUpload({ workdir: dir, name: "자료.txt", buffer: Buffer.from("1") });
    const two = await uploads.saveUpload({ workdir: dir, name: "자료.txt", buffer: Buffer.from("2") });
    assert.equal(one.path, "references/자료.txt");
    assert.equal(two.path, "references/자료 (2).txt");
    assert.equal(fs.readFileSync(path.join(dir, one.path), "utf8"), "1");
  });

  it("허용하지 않는 확장자는 거절한다", async () => {
    const dir = workdir();
    for (const name of ["설치.exe", "실행.ps1", "배치.cmd", "확장자없음"]) {
      await assert.rejects(
        () => uploads.saveUpload({ workdir: dir, name, buffer: Buffer.from("x") }),
        /올릴 수 없습니다|쓸 수 없습니다/,
        name
      );
    }
    assert.ok(!fs.existsSync(path.join(dir, "references")) || fs.readdirSync(path.join(dir, "references")).length === 0);
  });

  it("크기 제한을 넘기면 거절한다", async () => {
    const dir = workdir();
    await assert.rejects(
      () =>
        uploads.saveUpload({
          workdir: dir,
          name: "큰파일.txt",
          buffer: Buffer.alloc(uploads.MAX_BYTES + 1),
        }),
      /너무 큽니다/
    );
    assert.equal(uploads.MAX_BYTES, 30 * 1024 * 1024);
  });

  it("빈 파일은 거절한다", async () => {
    const dir = workdir();
    await assert.rejects(
      () => uploads.saveUpload({ workdir: dir, name: "빈.txt", buffer: Buffer.alloc(0) }),
      /빈 파일/
    );
  });
});

describe("PDF", () => {
  it("원본과 글자본을 함께 남긴다", async () => {
    const dir = workdir();
    const pdf = tinyPdf();
    const saved = await uploads.saveUpload({ workdir: dir, name: "강의자료.pdf", buffer: pdf });

    assert.equal(saved.path, "references/강의자료.pdf");
    assert.equal(saved.textPath, "references/강의자료.pdf.md");
    const text = fs.readFileSync(path.join(dir, saved.textPath), "utf8");
    assert.match(text, /Pointer means address/, "PDF 안의 글자가 들어 있어야 한다");
    assert.match(text, /references\/강의자료\.pdf/, "어느 원본에서 왔는지 적어 둔다");
  });

  it("글자가 없는 PDF 는 원본만 두고 그 사실을 알린다", async () => {
    const dir = workdir();
    const blank = blankPdf(); // 글자 없이 페이지만 있는 PDF
    const saved = await uploads.saveUpload({ workdir: dir, name: "스캔본.pdf", buffer: blank });
    assert.equal(saved.textPath, undefined);
    assert.match(saved.note, /글자를 찾지 못했습니다|글자본을 만들지 못했습니다/);
    assert.ok(fs.existsSync(path.join(dir, saved.path)), "원본은 남아 있어야 한다");
  });
});

describe("이미지", () => {
  it("이미지의 MIME 종류를 알려 준다", async () => {
    const dir = workdir();
    // 1x1 PNG
    const png = Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
      "base64"
    );
    const saved = await uploads.saveUpload({ workdir: dir, name: "그림.png", buffer: png });
    assert.equal(saved.mimeType, "image/png");
    const md = await uploads.saveUpload({ workdir: dir, name: "글.md", buffer: Buffer.from("x") });
    assert.equal(md.mimeType, null, "글 파일은 그림으로 보내지 않는다");
  });
});

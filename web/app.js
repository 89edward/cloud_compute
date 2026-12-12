/* 에이전트 폴더 메이커 - 화면 로직
 *
 * 이 파일은 지침이나 ZIP을 만들지 않습니다. 설문을 모아 생성 API에 보내고,
 * 서버가 돌려준 미리보기와 임시 다운로드 URL을 보여 주는 일만 합니다.
 *
 * 예시(프리셋)는 정적 데이터이고 설문 초기값을 채우는 데만 씁니다. 서버로 가는 요청
 * 형식은 직접 시작했을 때와 완전히 같습니다 - 예시 ID는 보내지 않습니다.
 *
 * 토큰 취급
 *  - 관리 토큰은 sessionStorage 에만 두고 주소창(쿼리스트링)에는 넣지 않습니다.
 *  - 서버로는 Authorization: Bearer 헤더로만 보냅니다.
 */
(() => {
  "use strict";

  const OPTIONS = window.APP_OPTIONS;
  const LIMITS = window.APP_LIMITS;
  const EXAMPLES = window.APP_EXAMPLES || [];
  const TOOL_GUIDE = window.APP_TOOL_GUIDE || {};
  const API_BASE = (window.APP_CONFIG && window.APP_CONFIG.apiBaseUrl || "").replace(/\/+$/, "");

  const $ = (id) => document.getElementById(id);
  const el = (tag, props = {}, children = []) => {
    const node = Object.assign(document.createElement(tag), props);
    for (const child of [].concat(children)) {
      if (child === null || child === undefined) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  };

  /** @type {{requestId: string, token: string}|null} */
  let session = null;
  /** 같은 제출을 다시 눌러도 이중 과금이 없도록 성공할 때까지 같은 키를 씁니다. */
  let pendingIdempotencyKey = null;
  /** 재생성 모드일 때 대상 요청 번호 */
  let regenerateTarget = null;
  /** 업로드한 참고 자료 (이름 + base64) */
  let references = [];
  //: 올리는 중인 파일 개수. 0 보다 크면 제출 버튼을 잠근다 (X-5).
  let uploadsInFlight = 0;
  /** 지금 설문에 반영된 예시 (화면 표시에만 씁니다) */
  let activePreset = null;
  /** 예시 상세에서 보고 있는 항목 */
  let openedExample = null;
  /** 결과 화면에서 보고 있는 파일 탭 */
  let activeFileTab = null;

  // ------------------------------------------------------------ 토큰 보관
  const tokenStore = {
    save(requestId, token) {
      try {
        sessionStorage.setItem("afm:" + requestId, token);
      } catch (_) {
        /* 시크릿 모드 등에서 실패해도 화면 동작은 막지 않습니다. */
      }
    },
    load(requestId) {
      try {
        return sessionStorage.getItem("afm:" + requestId) || "";
      } catch (_) {
        return "";
      }
    },
  };

  // ------------------------------------------------------------ 화면 전환
  // 결과 화면만 id 가 "result" 이고 나머지는 "view-<이름>" 입니다.
  const VIEWS = {
    home: "view-home",
    example: "view-example",
    survey: "view-survey",
    setup: "view-setup",
    workspace: "view-workspace",
    lookup: "view-lookup",
    guide: "view-guide",
    result: "result",
  };

  function showView(name) {
    for (const id of Object.values(VIEWS)) {
      const node = $(id);
      if (node) node.hidden = true;
    }
    const target = $(VIEWS[name] || VIEWS.home);
    if (target) target.hidden = false;
    // 준비하기 화면은 들어올 때마다 그립니다. 설문에서 고른 AI가 앞에 와야 합니다.
    if (name === "setup") renderSetup(checkedTools());
    if (name === "guide") renderGuide();
    for (const link of document.querySelectorAll(".navlink")) {
      link.classList.toggle("is-active", link.dataset.view === name);
    }
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  // ------------------------------------------------------------ 폼 만들기
  function fillSelect(select, entries, selected) {
    select.replaceChildren();
    for (const [value, label] of Object.entries(entries)) {
      select.append(el("option", { value, textContent: label, selected: value === selected }));
    }
  }

  function buildForm() {
    fillSelect($("purpose"), OPTIONS.purposes, "exam_prep");
    fillSelect($("level"), OPTIONS.levels, "beginner");
    fillSelect($("outputFormat"), OPTIONS.outputFormats, "study_plan");
    fillSelect($("language"), OPTIONS.languages, "ko");
    fillSelect($("style"), OPTIONS.styles, "concise");

    const tools = $("tools");
    tools.replaceChildren();
    for (const [value, label] of Object.entries(OPTIONS.tools)) {
      const input = el("input", { type: "checkbox", value, name: "tools" });
      if (value === "claude-code") input.checked = true;
      tools.append(el("label", {}, [input, label]));
    }

    const bindCount = (inputId, countId) => {
      const input = $(inputId);
      const count = $(countId);
      const update = () => (count.textContent = String(input.value.trim().length));
      input.addEventListener("input", update);
      update();
    };
    bindCount("task", "task-count");
    bindCount("constraints", "constraints-count");

    // 사용자가 손댄 항목은 '예시 값' 표시를 뗍니다.
    for (const question of document.querySelectorAll(".q[data-field]")) {
      for (const input of question.querySelectorAll("input, select, textarea")) {
        input.addEventListener("input", () => question.classList.remove("from-preset"));
        input.addEventListener("change", () => question.classList.remove("from-preset"));
      }
    }
  }

  // -------------------------------------------------------- 예시 (프리셋)
  function renderExampleCards() {
    const box = $("example-cards");
    box.replaceChildren();

    EXAMPLES.forEach((example) => {
      const card = el("article", { className: "card" }, [
        el("p", { className: "card-tag", textContent: example.behaviour }),
        el("h3", { textContent: example.label }),
        el("p", { className: "card-tagline", textContent: example.whoFor }),
        el("div", { className: "card-chips" }, [
          el("span", { className: "chip", textContent: OPTIONS.outputFormats[example.surveyDefaults.outputFormat] || "" }),
          el("span", { className: "chip", textContent: `도구 ${example.surveyDefaults.tools.length}` }),
        ]),
      ]);
      const open = el("button", { type: "button", className: "btn btn-plain", textContent: "보기" });
      open.addEventListener("click", () => openExample(example.id));
      const start = el("button", { type: "button", className: "btn btn-accent", textContent: "이 설정으로" });
      start.addEventListener("click", () => applyExample(example.id));
      card.append(el("div", { className: "card-actions" }, [start, open]));
      box.append(card);
    });

    const direct = el("article", { className: "card card-direct" }, [
      el("p", { className: "card-tag", textContent: "적은 그대로" }),
      el("h3", { textContent: "직접 만들기" }),
      el("p", { className: "card-tagline", textContent: "할 일이 분명할 때" }),
      el("div", { className: "card-chips" }, [el("span", { className: "chip", textContent: "설문 8개" })]),
    ]);
    const startDirect = el("button", { type: "button", className: "btn btn-plain", textContent: "설문으로" });
    startDirect.addEventListener("click", () => startDirectly());
    direct.append(el("div", { className: "card-actions" }, [startDirect]));
    box.append(direct);
  }

  function openExample(id) {
    const example = EXAMPLES.find((item) => item.id === id);
    if (!example) return;
    openedExample = example;

    $("example-title").textContent = example.label;
    $("example-tagline").textContent = example.whoFor;
    $("example-question").textContent = example.sample.question;
    $("example-answer").textContent = example.sample.answer;
    $("example-difference").textContent = example.difference;
    $("example-role").textContent = example.rules.role;
    $("example-tone").textContent = example.rules.tone;
    $("example-output").textContent = example.rules.output;
    $("example-status").textContent = "";
    showView("example");
  }

  function surveyHasUserInput() {
    const task = $("task").value.trim();
    if (!task) return false;
    if (!activePreset) return true;
    return task !== activePreset.surveyDefaults.task;
  }

  function applyExample(id) {
    const example = EXAMPLES.find((item) => item.id === id);
    if (!example) return;
    if (surveyHasUserInput() && !window.confirm("적은 내용을 예시 값으로 바꿀까요?")) {
      return;
    }

    const defaults = example.surveyDefaults;
    $("purpose").value = defaults.purpose;
    $("task").value = defaults.task;
    $("level").value = defaults.level;
    $("outputFormat").value = defaults.outputFormat;
    $("language").value = defaults.tone.language;
    $("style").value = defaults.tone.style;
    $("constraints").value = defaults.constraints;
    for (const box of document.querySelectorAll('#tools input[type="checkbox"]')) {
      box.checked = defaults.tools.includes(box.value);
    }
    for (const input of ["task", "constraints"]) {
      $(input).dispatchEvent(new Event("input", { bubbles: false }));
    }
    $("task-count").textContent = String(defaults.task.trim().length);
    $("constraints-count").textContent = String(defaults.constraints.trim().length);

    activePreset = example;
    markPresetFields(["purpose", "task", "level", "outputFormat", "tone", "constraints", "tools"]);
    $("preset-banner").hidden = false;
    $("preset-banner-name").textContent = example.label;
    $("survey-title").textContent = example.label;
    $("survey-lead").textContent = "고친 값이 최종 입력입니다.";
    showView("survey");
    $("task").focus();
  }

  function markPresetFields(fields) {
    for (const question of document.querySelectorAll(".q[data-field]")) {
      question.classList.toggle("from-preset", fields.includes(question.dataset.field));
    }
  }

  function clearPreset() {
    activePreset = null;
    markPresetFields([]);
    $("preset-banner").hidden = true;
    $("survey-title").textContent = "설문";
    $("survey-lead").textContent = "적은 그대로 지침이 됩니다.";
  }

  function startDirectly() {
    clearPreset();
    showView("survey");
    $("task").focus();
  }

  // --------------------------------------------------- 참고 자료 올리기

  /** 바이트 수를 사람이 읽는 말로. */
  function sizeText(bytes) {
    if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)}MB`;
    return `${Math.max(1, Math.round(bytes / 1024))}KB`;
  }

  /**
   * 고른 파일을 S3 로 바로 올린다 (X-5).
   *
   * 예전에는 파일 내용을 base64 로 바꿔 설문에 실어 보냈다. 그래서 `.md` ·
   * `.txt` · 200KB 밖에 받을 수 없었다. API Gateway 의 요청 크기 한도(약
   * 6MB) 때문이다. 이제는
   *
   *   1) `POST /uploads` 로 파일 목록(이름 · 크기)만 보내 올릴 주소를 받고,
   *   2) 그 주소로 브라우저가 S3 에 직접 올리고,
   *   3) 설문에는 업로드ID 만 적어 보낸다.
   *
   * 파일 본문은 Lambda 를 지나가지 않는다.
   */
  async function readReferences(fileList) {
    const list = $("reference-list");
    list.replaceChildren();
    references = [];

    const files = Array.from(fileList || []);
    if (!files.length) return;

    if (files.length > LIMITS.referenceMaxCount) {
      list.append(
        el("li", { className: "bad", textContent: `파일은 최대 ${LIMITS.referenceMaxCount}개까지 올릴 수 있습니다.` })
      );
      return;
    }

    // 먼저 화면에서 걸러낸다. 서버도 같은 것을 다시 본다.
    const wanted = [];
    let total = 0;
    for (const file of files) {
      const lower = file.name.toLowerCase();
      if (LIMITS.referenceBlockedSuffixes.some((s) => lower.endsWith(s))) {
        list.append(el("li", { className: "bad", textContent: `${file.name}: 실행 파일은 올릴 수 없습니다.` }));
        continue;
      }
      if (!file.size) {
        list.append(el("li", { className: "bad", textContent: `${file.name}: 빈 파일입니다.` }));
        continue;
      }
      if (file.size > LIMITS.referenceMaxBytes) {
        list.append(
          el("li", {
            className: "bad",
            textContent: `${file.name}: ${sizeText(LIMITS.referenceMaxBytes)} 를 넘습니다. (${sizeText(file.size)})`,
          })
        );
        continue;
      }
      total += file.size;
      wanted.push(file);
    }
    if (!wanted.length) return;
    if (total > LIMITS.referenceTotalBytes) {
      list.append(
        el("li", {
          className: "bad",
          textContent: `합계가 ${sizeText(LIMITS.referenceTotalBytes)} 를 넘습니다. (${sizeText(total)})`,
        })
      );
      return;
    }

    // 파일마다 한 줄. 올리는 동안 그 줄의 글만 바뀐다.
    const rows = wanted.map((file) => {
      const row = el("li", { textContent: `${file.name} (${sizeText(file.size)}) · 올리는 중…` });
      list.append(row);
      return row;
    });

    uploadsInFlight += 1;
    updateSubmitLock();
    try {
      const issued = await callApi("/uploads", {
        method: "POST",
        body: { files: wanted.map((file) => ({ name: file.name, size: file.size })) },
      });
      const slots = issued.uploads || [];
      for (let i = 0; i < wanted.length; i += 1) {
        const file = wanted[i];
        const slot = slots[i];
        if (!slot) {
          rows[i].className = "bad";
          rows[i].textContent = `${file.name}: 올릴 주소를 받지 못했습니다.`;
          continue;
        }
        try {
          await putToStorage(slot, file);
          references.push({ name: file.name, uploadId: slot.uploadId, bytes: file.size });
          rows[i].textContent = `${file.name} (${sizeText(file.size)}) · 완료`;
        } catch (_) {
          rows[i].className = "bad";
          rows[i].textContent = `${file.name}: 올리지 못했습니다. 다시 골라 주세요.`;
        }
      }
    } catch (failure) {
      const { title, items } = describeApiError(failure.status, failure.body);
      list.replaceChildren(el("li", { className: "bad", textContent: title }));
      for (const line of items) list.append(el("li", { className: "bad", textContent: line }));
    } finally {
      uploadsInFlight = Math.max(uploadsInFlight - 1, 0);
      updateSubmitLock();
    }
  }

  /** 서명 받은 주소로 파일 하나를 S3 에 올린다. */
  async function putToStorage(slot, file) {
    const form = new FormData();
    for (const [key, value] of Object.entries(slot.fields || {})) form.append(key, value);
    form.append("file", file);
    const response = await fetch(slot.url, { method: "POST", body: form });
    if (!response.ok) throw new Error(`upload failed: ${response.status}`);
  }

  /** 올리는 중에는 제출을 막는다. 업로드ID 가 없으면 설문이 거절된다. */
  function updateSubmitLock() {
    const button = $("create-submit");
    if (!button) return;
    const busy = uploadsInFlight > 0;
    button.disabled = busy;
    const status = $("create-status");
    if (status) status.textContent = busy ? "참고 자료를 올리는 중…" : "";
  }

  // ------------------------------------------------------------- 설문 모으기
  function collectSurvey() {
    return {
      purpose: $("purpose").value,
      task: $("task").value.trim(),
      level: $("level").value,
      outputFormat: $("outputFormat").value,
      tone: { language: $("language").value, style: $("style").value },
      constraints: $("constraints").value.trim(),
      references: references,
      tools: Array.from(document.querySelectorAll('#tools input[type="checkbox"]'))
        .filter((box) => box.checked)
        .map((box) => box.value),
    };
  }

  function localSurveyProblems(survey) {
    const problems = [];
    if (survey.task.length < LIMITS.taskMin) {
      problems.push(`할 일을 ${LIMITS.taskMin}자 이상 적어 주세요. (현재 ${survey.task.length}자)`);
    }
    if (!survey.constraints) problems.push("지켜야 할 것을 적어 주세요.");
    if (survey.tools.length === 0) problems.push("도구를 1개 이상 골라 주세요.");
    return problems;
  }

  // ------------------------------------------------------------- 오류 표시
  function showErrors(boxId, title, items) {
    const box = $(boxId);
    box.replaceChildren(el("strong", { textContent: title }));
    if (items && items.length) {
      box.append(el("ul", {}, items.map((text) => el("li", { textContent: text }))));
    }
    box.hidden = false;
  }

  function clearErrors(boxId) {
    const box = $(boxId);
    box.replaceChildren();
    box.hidden = true;
  }

  function describeApiError(status, body) {
    const error = (body && body.error) || {};
    const details = error.details || {};
    const items = [];
    if (Array.isArray(details.fields)) {
      for (const field of details.fields) items.push(`${field.field}: ${field.message}`);
    }
    if (Array.isArray(details.hints)) items.push(...details.hints);
    if (status === 0) items.push("네트워크 오류입니다. 연결을 확인하고 같은 버튼을 다시 눌러 주세요. 같은 요청으로 처리되어 중복 생성되지 않습니다.");
    return { title: error.message || `요청이 실패했습니다. (HTTP ${status})`, items };
  }

  // --------------------------------------------------------------- API 호출
  async function callApi(path, { method = "GET", token = null, body = null } = {}) {
    if (!API_BASE) {
      throw { status: 0, body: { error: { message: "web/config.js 의 apiBaseUrl 이 비어 있습니다. 배포 후 API 주소를 넣어 주세요." } } };
    }
    const headers = {};
    if (body) headers["Content-Type"] = "application/json";
    if (token) headers["Authorization"] = "Bearer " + token;

    let response;
    try {
      response = await fetch(API_BASE + path, {
        method,
        headers,
        body: body ? JSON.stringify(body) : undefined,
      });
    } catch (cause) {
      throw { status: 0, body: { error: { message: "서버에 연결하지 못했습니다." } }, cause };
    }
    const text = await response.text();
    let parsed = {};
    try {
      parsed = text ? JSON.parse(text) : {};
    } catch (_) {
      parsed = { error: { message: "서버 응답을 읽을 수 없습니다." } };
    }
    if (!response.ok) throw { status: response.status, body: parsed };
    return parsed;
  }

  // ------------------------------------------------- 결과: 파일별 탭 보기
  const GUIDE_FILE = "GUIDE.md";
  const SESSION_FILE = "SESSION.md";

  /** 미리보기 필드로 파일별 화면을 구성합니다. 파일 전체 내용은 ZIP 안에 있습니다. */
  function buildFileViews(preview) {
    const views = [];
    const files = preview.files || [];

    if (files.includes(GUIDE_FILE)) {
      views.push({
        file: GUIDE_FILE,
        title: "공통 지침",
        sections: [
          { label: "역할 (맡은 일)", text: preview.mission },
          { label: "진행 순서", list: preview.workflow, ordered: true },
          { label: "출력 규칙 (결과 형식)", text: preview.outputSpec },
          { label: "끝내기 전 점검", list: preview.qualityChecks },
          { label: "지켜야 할 것", list: preview.guardrails },
        ],
      });
    }

    for (const tool of preview.tools || []) {
      const guide = TOOL_GUIDE[tool];
      if (!guide || !files.includes(guide.file)) continue;
      views.push({
        file: guide.file,
        title: guide.label + " 시작 파일",
        sections: [
          { label: "한 줄 요약", text: preview.summary },
          {
            label: "먼저 할 일",
            list: [`${GUIDE_FILE} 를 읽는다`, `${SESSION_FILE} 의 "다음 할 일"부터 이어 간다`],
            ordered: true,
          },
          {
            label: "저장 규칙",
            text: `"저장" 이라고 하면 ${SESSION_FILE} 의 네 항목을 갱신한다`,
          },
          { label: "첫 프롬프트", code: preview.firstPrompt },
        ],
      });
    }

    if (files.includes(SESSION_FILE)) {
      views.push({
        file: SESSION_FILE,
        title: "작업 상태",
        sections: [
          { label: "목표", text: preview.mission },
          { label: "결정", text: "아직 없음" },
          { label: "진행 상황", text: "폴더를 받음" },
          { label: "다음 할 일", list: (preview.workflow || []).slice(0, 1) },
        ],
      });
    }
    return views;
  }

  function renderFilePane(view) {
    $("preview-filename").textContent = view.file;
    const body = $("preview-body");
    body.replaceChildren();
    for (const section of view.sections) {
      if (!section.text && !(section.list && section.list.length) && !section.code) continue;
      body.append(el("h4", { textContent: section.label }));
      if (section.code) {
        body.append(el("pre", { textContent: section.code }));
      } else if (section.list) {
        body.append(
          el(section.ordered ? "ol" : "ul", {}, section.list.map((s) => el("li", { textContent: s })))
        );
      } else {
        body.append(el("p", { className: "pre-line", textContent: section.text }));
      }
    }
    body.append(
      el("p", { className: "hint", textContent: "미리보기입니다. 전체 내용은 ZIP 안에 있습니다." })
    );
  }

  function fileViewText(view) {
    const lines = [`# ${view.file}`];
    for (const section of view.sections) {
      if (!section.text && !(section.list && section.list.length) && !section.code) continue;
      lines.push("", "## " + section.label, "");
      if (section.code) lines.push(section.code);
      else if (section.list) {
        section.list.forEach((s, i) => lines.push(section.ordered ? `${i + 1}. ${s}` : `- ${s}`));
      } else lines.push(section.text);
    }
    return lines.join("\n");
  }

  function renderPreview(preview) {
    const box = $("preview-box");
    if (!preview) {
      box.hidden = true;
      return;
    }
    box.hidden = false;

    const views = buildFileViews(preview);
    const tabs = $("preview-tabs");
    tabs.replaceChildren();

    if (!views.length) {
      $("preview-body").replaceChildren();
      $("preview-filename").textContent = "-";
    } else {
      const wanted = views.find((v) => v.file === activeFileTab) || views[0];
      activeFileTab = wanted.file;
      for (const view of views) {
        const tab = el("button", {
          type: "button",
          className: "filetab" + (view.file === activeFileTab ? " is-active" : ""),
          textContent: view.file,
          title: view.title,
        });
        tab.addEventListener("click", () => {
          activeFileTab = view.file;
          renderPreview(preview);
        });
        tabs.append(tab);
      }
      renderFilePane(wanted);
      $("preview-copy").onclick = async () => {
        const text = fileViewText(wanted);
        try {
          await navigator.clipboard.writeText(text);
          $("preview-copy").textContent = "복사됨";
          setTimeout(() => ($("preview-copy").textContent = "복사"), 1500);
        } catch (_) {
          window.prompt("아래 내용을 복사하세요", text);
        }
      };
    }

    const list = $("preview-files");
    list.replaceChildren();
    for (const file of preview.files || []) {
      list.append(el("li", { textContent: file }));
    }
  }

  // ----------------------------------------------------- AI 준비하기 화면
  // 정적 화면입니다. 서버를 호출하지 않습니다. 설문에서 고른 AI를 먼저 보여 줍니다.
  const SETUP = window.APP_SETUP || { cards: [], requirements: [], troubles: [] };
  /** 지금 열려 있는 카드. 설문에서 고른 AI가 있으면 그것으로 시작합니다. */
  let setupTab = null;

  function setupCardNode(card) {
    const row = (label, value, note) =>
      value
        ? el("div", { className: "setup-row" }, [
            el("dt", { textContent: label }),
            el("dd", {}, [value, note ? el("p", { className: "hint", textContent: note }) : null]),
          ])
        : null;
    const cmd = (text) =>
      el("div", { className: "cmd" }, [
        el("code", { textContent: text }),
        (() => {
          const button = el("button", {
            type: "button",
            className: "link",
            textContent: "복사",
          });
          button.dataset.copyText = text;
          return button;
        })(),
      ]);

    return el("div", {}, [
      el("h2", { className: "block-title", textContent: `${card.service} · ${card.program} 로 연결` }),
      el("dl", { className: "setup-rows" }, [
        row("필요한 구독", card.plans, card.planNote),
        row("Windows 설치", cmd(card.install), "PowerShell 에 붙여 넣습니다"),
        row(
          "npm 설치 (대체)",
          card.installNpm ? cmd(card.installNpm) : null,
          card.installNpmNote
        ),
        row("Mac · Linux", card.installMac.startsWith("curl") ? cmd(card.installMac) : card.installMac),
        row("설치 확인", cmd(card.verify), card.verifyNote),
        row("설치 용량", card.size),
        row(
          "로그인",
          el(
            "ol",
            { className: "setup-steps" },
            card.loginSteps.map((step) => el("li", { textContent: step }))
          ),
          card.after
        ),
        row("PATH 등록", card.pathFix ? cmd(card.pathFix) : null, "설치 때 PATH 경고가 나온 경우만"),
        row("공식 안내", card.docs),
      ]),
      card.firstRun && card.firstRun.length ? firstRunNode(card) : null,
      el("p", {
        className: "hint",
        textContent:
          "로그인 정보는 이 사이트로 보내지지 않습니다. 각 AI 회사 화면에서 직접 로그인합니다. " +
          "화면에 나오는 로그인 코드는 다른 사람과 공유하지 마세요.",
      }),
    ]);
  }

  /*
   * 처음 실행하면 차례로 나오는 질문과 고를 답 (2026-12-06).
   * 처음 쓰는 사람이 코드만 넣고 막히지 않도록, 화면에 보이는 글 그대로 적습니다.
   */
  function firstRunNode(card) {
    return el("div", { className: "first-run" }, [
      el("h3", { className: "block-title", textContent: `처음 실행하면 나오는 질문과 고를 답 (${card.program})` }),
      el("p", { className: "hint", textContent: "위에서부터 차례로 나옵니다. 버전에 따라 영어 문구가 조금 다를 수 있습니다." }),
      el("table", { className: "setup-table first-run-table" }, [
        el("thead", {}, [el("tr", {}, [el("th", { textContent: "#" }), el("th", { textContent: "화면에 나오는 것" }), el("th", { textContent: "이렇게 고르세요" })])]),
        el(
          "tbody",
          {},
          card.firstRun.map((item, index) =>
            el("tr", {}, [
              el("td", { textContent: String(index + 1) }),
              el("td", {}, [el("code", { textContent: item.screen })]),
              el("td", {}, [
                el("strong", { textContent: item.answer }),
                item.why ? el("p", { className: "hint", textContent: item.why }) : null,
              ]),
            ])
          )
        ),
      ]),
    ]);
  }

  // ------------------------------------------------- 사용 가이드 (2026-12-06)
  // 정적 화면입니다. 내용은 guide.js 에 있습니다. 그림의 빨간 번호 = 설명 번호.
  let guideDrawn = false;

  function guideShot(shot) {
    const figure = el("figure", { className: "guide-shot" }, [
      el("a", { href: shot.src, target: "_blank", rel: "noopener", title: "새 탭에서 크게 보기" }, [
        el("img", { src: shot.src, alt: shot.alt || "", loading: "lazy" }),
      ]),
      el("figcaption", { textContent: (shot.caption ? shot.caption + " · " : "") + "그림을 누르면 새 탭에서 크게 볼 수 있습니다." }),
    ]);
    const list = el(
      "ol",
      { className: "guide-items" },
      (shot.items || []).map((item) =>
        el("li", {}, [
          el("span", { className: "guide-n", textContent: String(item.n) }),
          el("div", {}, [
            el("strong", { textContent: item.name }),
            el("p", { textContent: item.text }),
          ]),
        ])
      )
    );
    return el("div", { className: "guide-figure" }, [figure, list]);
  }

  function renderGuide() {
    if (guideDrawn) return;
    const data = window.APP_GUIDE || { chapters: [] };
    const toc = $("guide-toc");
    const body = $("guide-body");
    if (!toc || !body) return;
    toc.replaceChildren(el("p", { className: "block-title", textContent: "목차" }));
    const tocList = el("ol", {});
    toc.append(tocList);
    data.chapters.forEach((chapter, index) => {
      const id = "guide-" + chapter.id;
      const link = el("button", { type: "button", className: "link", textContent: chapter.title });
      link.addEventListener("click", () => $(id).scrollIntoView({ behavior: "smooth", block: "start" }));
      tocList.append(el("li", {}, [link]));
      const section = el("section", { className: "block guide-chapter", id }, [
        el("p", { className: "guide-step", textContent: `${index + 1} / ${data.chapters.length}` }),
        el("h2", { textContent: chapter.title }),
        chapter.lead ? el("p", { className: "guide-lead", textContent: chapter.lead }) : null,
      ]);
      if (chapter.steps && chapter.steps.length) {
        section.append(
          el("div", { className: "guide-steps" }, [
            el("p", { className: "block-title", textContent: "이렇게 하세요" }),
            el("ol", {}, chapter.steps.map((step) => el("li", { textContent: step }))),
          ])
        );
      }
      for (const shot of chapter.shots || []) section.append(guideShot(shot));
      if (chapter.tips && chapter.tips.length) {
        section.append(
          el("div", { className: "guide-tips" }, [
            el("p", { className: "block-title", textContent: "알아 두기" }),
            el("ul", {}, chapter.tips.map((tip) => el("li", { textContent: tip }))),
          ])
        );
      }
      body.append(section);
    });
    guideDrawn = true;
  }

  function renderSetup(selected) {
    if (!$("setup-check")) return;
    $("setup-check").textContent = SETUP.checkCommand || "";
    $("setup-disk").textContent = SETUP.diskNote || "";

    const req = $("setup-req");
    req.replaceChildren();
    for (const item of SETUP.requirements) {
      req.append(
        el("tr", {}, [
          el("td", { textContent: item.item }),
          el("td", { textContent: item.need }),
          el("td", {}, [el("code", { textContent: item.how })]),
        ])
      );
    }

    const trouble = $("setup-trouble");
    trouble.replaceChildren();
    for (const item of SETUP.troubles) {
      trouble.append(
        el("tr", {}, [
          el("td", {}, [el("code", { textContent: item.symptom })]),
          el("td", { textContent: item.cause }),
          el("td", { textContent: item.fix }),
        ])
      );
    }

    // 설문에서 고른 AI를 앞으로. 아직 안 골랐으면 기본 순서 그대로.
    const chosen = (selected || []).filter((t) => SETUP.cards.some((c) => c.tool === t));
    const cards = chosen
      .map((t) => SETUP.cards.find((c) => c.tool === t))
      .concat(SETUP.cards.filter((c) => !chosen.includes(c.tool)));
    if (!cards.length) return;
    if (!cards.some((c) => c.tool === setupTab)) setupTab = cards[0].tool;

    const tabs = $("setup-tabs");
    tabs.replaceChildren();
    for (const card of cards) {
      const tab = el("button", {
        type: "button",
        className: "filetab" + (card.tool === setupTab ? " is-active" : ""),
        textContent: card.service,
        title: card.program,
      });
      tab.addEventListener("click", () => {
        setupTab = card.tool;
        renderSetup(selected);
      });
      tabs.append(tab);
    }
    $("setup-card").replaceChildren(setupCardNode(cards.find((c) => c.tool === setupTab)));
  }

  /** 설문에서 지금 체크된 AI. 준비하기 화면의 카드 순서에 씁니다. */
  function checkedTools() {
    return Array.from(document.querySelectorAll('#tools input[type="checkbox"]'))
      .filter((box) => box.checked)
      .map((box) => box.value);
  }

  // --------------------------------------------- 결과: 설치 · 이어 하기
  function renderInstallSteps(tools) {
    const selected = (tools || []).filter((t) => TOOL_GUIDE[t]);
    const first = selected[0] ? TOOL_GUIDE[selected[0]] : null;
    const second = selected[1] ? TOOL_GUIDE[selected[1]] : null;

    const setupLink = el("button", {
      type: "button",
      className: "link",
      textContent: "AI 준비하기 열기",
    });
    setupLink.addEventListener("click", () => {
      setupTab = selected[0] || null;
      showView("setup");
      renderSetup(selected);
    });

    const steps = $("install-steps");
    steps.replaceChildren(
      el("li", {}, ["ZIP 압축 풀기"]),
      el("li", {}, ["AI 설치와 로그인 ", setupLink]),
      el("li", {}, [
        "그 폴더에서 ",
        el("code", { textContent: first ? first.command : "claude" }),
        " 실행 → ",
        el("code", { textContent: first ? first.file : "CLAUDE.md" }),
        " 를 읽습니다",
      ])
    );

    const box = $("handoff");
    box.replaceChildren(el("h4", { textContent: "그대로 말하면 됩니다" }));
    const line = (order, who, text, note) =>
      el("div", { className: "handoff-step" }, [
        el("span", { className: "handoff-order", textContent: String(order) }),
        el("div", {}, [
          el("span", { className: "handoff-who", textContent: who }),
          el("p", { className: "handoff-say", textContent: text }),
          note ? el("p", { className: "hint", textContent: note }) : null,
        ]),
      ]);

    box.append(
      line(1, first ? first.label : "첫 번째 도구", "지금 할 일을 세 줄로 정리해서 보여줘.", null),
      line(2, first ? first.label : "첫 번째 도구", "여기까지 저장해 줘.", `${SESSION_FILE} 갱신`),
      second
        ? line(3, second.label, "지난 작업부터 이어가자.", `폴더에서 ${second.command} 실행`)
        : line(3, "다른 도구", "지난 작업부터 이어가자.", "도구를 더 고르면 쓸 수 있습니다")
    );
  }

  // ---------------------------------------------------------------- 렌더링
  function renderVersions(versions) {
    const box = $("versions-box");
    const body = $("versions-table").querySelector("tbody");
    body.replaceChildren();
    if (!versions || versions.length === 0) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    for (const item of versions) {
      const done = item.status === "COMPLETED";
      const button = el("button", {
        type: "button",
        className: "link",
        textContent: done ? "이 버전 받기" : "-",
        disabled: !done,
      });
      if (done) button.addEventListener("click", () => lookup(item.version));
      body.append(
        el("tr", {}, [
          el("td", { textContent: "v" + item.version }),
          el("td", { textContent: item.status === "COMPLETED" ? "완료" : item.status === "PROCESSING" ? "처리 중" : "실패" }),
          el("td", { textContent: item.mode === "fallback" ? "기본 폴더(fallback)" : item.mode === "ai" ? "AI 생성" : "-" }),
          el("td", { textContent: item.completedAt ? new Date(item.completedAt * 1000).toLocaleString("ko-KR") : "-" }),
          el("td", {}, [button]),
        ])
      );
    }
  }

  function renderResult(data, { token = null } = {}) {
    showView("result");

    const fallback = Boolean(data.isFallback) || data.mode === "fallback";
    const badge = $("result-mode");
    badge.textContent = data.status !== "COMPLETED"
      ? (data.status === "PROCESSING" ? "처리 중" : "실패")
      : fallback ? "기본 폴더 (fallback)" : "AI 생성";
    badge.className = "tag " + (data.status !== "COMPLETED" ? "" : fallback ? "fallback" : "ai");

    $("meta-request-id").textContent = data.requestId || "-";
    $("meta-version").textContent = data.version ? "v" + data.version : "-";
    $("meta-status").textContent =
      data.status === "COMPLETED" ? "완료" : data.status === "PROCESSING" ? "처리 중" : data.status || "-";
    $("meta-expires").textContent = data.expiresAt
      ? new Date(data.expiresAt * 1000).toLocaleDateString("ko-KR") + " 까지"
      : (data.retentionDays ? data.retentionDays + "일" : "-");

    const notice = $("notice");
    const messages = [data.notice, data.message].filter(Boolean);
    if (data.idempotentReplay) {
      messages.push("이미 처리된 요청입니다. AI를 다시 호출하지 않았습니다.");
    }
    if (data.managementTokenReturned === false && !tokenStore.load(data.requestId)) {
      messages.push("관리 토큰은 최초 응답에만 표시됩니다.");
    }
    notice.textContent = messages.join(" ");
    notice.hidden = messages.length === 0;

    const tokenBox = $("token-box");
    if (data.managementToken) {
      $("meta-token").textContent = data.managementToken;
      tokenBox.hidden = false;
    } else {
      tokenBox.hidden = true;
    }

    const downloadBox = $("download-box");
    if (data.download && data.download.url) {
      const link = $("download-link");
      link.href = data.download.url;
      link.setAttribute("download", data.download.fileName || "agent-folder.zip");
      $("download-expiry").textContent = `${Math.round((data.download.expiresInSeconds || 900) / 60)}분 후 만료`;
      downloadBox.hidden = false;
    } else {
      downloadBox.hidden = true;
    }

    activeFileTab = null;
    renderPreview(data.preview);
    renderVersions(data.versions);
    renderInstallSteps((data.preview && data.preview.tools) || collectSurvey().tools);
    $("next-steps").hidden = data.status !== "COMPLETED";

    const activeToken = token || (data.requestId ? tokenStore.load(data.requestId) : "");
    if (data.requestId && activeToken) {
      session = { requestId: data.requestId, token: activeToken };
      $("lookup-request-id").value = data.requestId;
      $("lookup-token").value = activeToken;
      fillVersionSelect(data.versions, data.latestVersion);
      $("regenerate-box").hidden = false;
    } else {
      $("regenerate-box").hidden = true;
    }
  }

  function fillVersionSelect(versions, latestVersion) {
    const select = $("lookup-version");
    const current = select.value;
    select.replaceChildren(el("option", { value: "", textContent: "최신 완료 버전" }));
    const list = versions && versions.length
      ? versions.map((v) => v.version)
      : Array.from({ length: latestVersion || 0 }, (_, i) => i + 1);
    for (const version of list) {
      select.append(el("option", { value: String(version), textContent: "v" + version }));
    }
    select.value = current;
  }

  // ------------------------------------------------------------- 생성 제출
  async function submitSurvey(event) {
    event.preventDefault();
    clearErrors("create-errors");

    const survey = collectSurvey();
    const problems = localSurveyProblems(survey);
    if (problems.length) {
      showErrors("create-errors", "설문에서 수정할 항목이 있습니다.", problems);
      return;
    }

    if (!pendingIdempotencyKey) {
      pendingIdempotencyKey =
        (window.crypto && crypto.randomUUID && crypto.randomUUID()) ||
        String(Date.now()) + Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2);
    }

    if (uploadsInFlight > 0) {
      showErrors("create-errors", "참고 자료를 올리는 중입니다.", ["끝나면 다시 눌러 주세요."]);
      return;
    }

    const button = $("create-submit");
    const status = $("create-status");
    button.disabled = true;
    status.textContent = regenerateTarget ? "새 버전 생성 중…" : "생성 중…";

    const body = { idempotencyKey: pendingIdempotencyKey, survey, clientId: browserId() };
    try {
      let data;
      if (regenerateTarget) {
        data = await postWithRetry(
          `/folders/${encodeURIComponent(regenerateTarget.requestId)}/regenerate`,
          { method: "POST", token: regenerateTarget.token, body },
          (seconds) => (status.textContent = `요청이 몰려 ${seconds}초 뒤 다시 보냅니다…`)
        );
        tokenStore.save(data.requestId, regenerateTarget.token);
        renderResult(data, { token: regenerateTarget.token });
        if (data.status !== "COMPLETED") followProgress(data.requestId, regenerateTarget.token);
      } else {
        data = await postWithRetry(
          "/folders",
          { method: "POST", body },
          (seconds) => (status.textContent = `요청이 몰려 ${seconds}초 뒤 다시 보냅니다…`)
        );
        if (data.managementToken) tokenStore.save(data.requestId, data.managementToken);
        const token = data.managementToken || tokenStore.load(data.requestId);
        renderResult(data, { token });
        if (data.status !== "COMPLETED") followProgress(data.requestId, token);
      }
      pendingIdempotencyKey = null;
      regenerateTarget = null;
      button.textContent = "폴더 만들기";
      status.textContent = "";
    } catch (failure) {
      const { status: code, body: errorBody } = failure;
      if (code === 429 && isQuotaError(errorBody)) {
        // 하루 한도(전체 · 브라우저 · 주소)는 다시 보내도 안 된다. 서버 안내를 그대로 보여 준다.
        status.textContent = "";
        const { title, items } = describeApiError(code, errorBody);
        showErrors("create-errors", title, items);
      } else if (code === 429) {
        status.textContent = "";
        showErrors("create-errors", "지금 요청이 많습니다.", [
          "자동으로 두 번 다시 보냈지만 받아들여지지 않았습니다.",
          "잠시 후 '폴더 만들기'를 다시 눌러 주세요.",
        ]);
      } else {
        const { title, items } = describeApiError(code, errorBody);
        showErrors("create-errors", title, items);
        status.textContent = "";
      }
      // 400/413 같은 입력 오류는 설문을 고쳐 다시 내는 것이므로 키를 새로 만듭니다.
      if (code >= 400 && code < 500 && code !== 409 && code !== 429) pendingIdempotencyKey = null;
    } finally {
      button.disabled = false;
    }
  }

  /*
   * 제출이 한도에 걸리면(429) 잠깐 뒤 스스로 다시 보낸다.
   * 제출 한도는 AI 비용 상한 역할을 겸하므로 올리지 않는다. 대신 몰린 순간을
   * 사용자가 다시 누르지 않아도 넘어가게 한다. 멱등 키가 같으므로 두 번 만들지 않는다.
   */
  const SUBMIT_RETRY_LIMIT = 2;

  function pause(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  /*
   * 사람별 하루 한도 (2026-12-06). 브라우저마다 무작위 번호를 하나 만들어 두고
   * 폴더를 만들 때 함께 보낸다. 서버는 이 번호를 알아볼 수 없게 바꿔 하루만 센다.
   * 개인 정보가 아니다: 이 브라우저 안에서 만든 의미 없는 값이다.
   */
  const BROWSER_ID_KEY = "afm:browserId";
  function browserId() {
    try {
      let id = localStorage.getItem(BROWSER_ID_KEY);
      if (!id || !/^[A-Za-z0-9-]{8,64}$/.test(id)) {
        id = (window.crypto && crypto.randomUUID && crypto.randomUUID()) ||
          "b-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 12);
        localStorage.setItem(BROWSER_ID_KEY, id);
      }
      return id;
    } catch (_) {
      return undefined; // 저장소를 못 쓰면 주소 기준 한도만 걸린다.
    }
  }

  const QUOTA_CODES = new Set(["daily_limit", "client_daily_limit", "ip_daily_limit"]);
  function isQuotaError(body) {
    return Boolean(body && body.error && QUOTA_CODES.has(body.error.code));
  }

  async function postWithRetry(path, options, onWait) {
    for (let attempt = 0; ; attempt += 1) {
      try {
        return await callApi(path, options);
      } catch (failure) {
        if (failure.status !== 429 || isQuotaError(failure.body) || attempt >= SUBMIT_RETRY_LIMIT) throw failure;
        const wait = 2000 + Math.floor(Math.random() * 2000);
        if (onWait) onWait(Math.round(wait / 1000), attempt + 1);
        await pause(wait);
      }
    }
  }

  // --------------------------------------------------- 만드는 중 따라가기
  /*
   * 제출은 이제 접수(202)만 하고 끝난다. 폴더는 대기열을 거쳐 뒤에서 만들어진다.
   * 화면이 상태를 물어보며 기다리다가, 끝나면 결과를 그대로 보여 준다.
   */
  const POLL_FAST_MS = 2000;   // 처음 10초
  const POLL_SLOW_MS = 3000;   // 그 뒤
  const POLL_FAST_WINDOW_MS = 10000;
  const POLL_LIMIT_MS = 180000; // 3분

  /** 지금 돌고 있는 추적을 멈추는 함수. 새 제출이 오면 이전 것을 끈다. */
  let stopFollowing = null;

  function followProgress(requestId, token) {
    if (stopFollowing) stopFollowing();
    let cancelled = false;
    stopFollowing = () => {
      cancelled = true;
    };

    const started = Date.now();
    const tick = async () => {
      if (cancelled) return;
      const waited = Date.now() - started;
      if (waited > POLL_LIMIT_MS) {
        setProgress("생각보다 오래 걸립니다. 잠시 후 '다시 받기'로 확인해 주세요.", true);
        return;
      }
      try {
        const data = await callApi(`/folders/${encodeURIComponent(requestId)}`, { token });
        if (cancelled) return;
        if (data.status === "COMPLETED") {
          renderResult(data, { token });
          return;
        }
        if (data.status === "FAILED") {
          setProgress("만들지 못했습니다. '설문 고치기'로 다시 만들어 주세요.", true);
          return;
        }
        setProgress(`폴더를 만드는 중입니다 (보통 10~30초) · ${Math.round(waited / 1000)}초 지남`);
      } catch (failure) {
        // 조회가 한 번 실패해도 멈추지 않는다. 다음 차례에 다시 묻는다.
        if (cancelled) return;
      }
      setTimeout(tick, waited < POLL_FAST_WINDOW_MS ? POLL_FAST_MS : POLL_SLOW_MS);
    };
    setProgress("폴더를 만드는 중입니다 (보통 10~30초)");
    setTimeout(tick, POLL_FAST_MS);
  }

  function setProgress(text, stop = false) {
    const notice = $("notice");
    notice.textContent = text;
    notice.hidden = false;
    $("meta-status").textContent = stop ? "확인 필요" : "만드는 중";
    if (stop && stopFollowing) stopFollowing();
  }

  // ------------------------------------------------------------- 조회
  async function lookup(version, { silent = false } = {}) {
    const requestId = $("lookup-request-id").value.trim();
    const token = $("lookup-token").value.trim() || (session && session.token) || "";
    if (!requestId || !token) {
      showErrors("lookup-errors", "요청 번호와 관리 토큰을 입력해 주세요.", []);
      return;
    }
    clearErrors("lookup-errors");
    const status = $("lookup-status");
    if (!silent) status.textContent = "조회 중…";

    const chosen = version || $("lookup-version").value;
    const query = chosen ? `?version=${encodeURIComponent(chosen)}` : "";
    try {
      const data = await callApi(`/folders/${encodeURIComponent(requestId)}${query}`, { token });
      tokenStore.save(requestId, token);
      renderResult(data, { token });
      status.textContent = "";
    } catch (failure) {
      const { title, items } = describeApiError(failure.status, failure.body);
      showErrors("lookup-errors", title, items);
      status.textContent = "";
    }
  }

  // ------------------------------------------------------------- 버튼
  function startRegenerate() {
    const requestId = $("meta-request-id").textContent.trim();
    const token = (session && session.token) || tokenStore.load(requestId);
    if (!requestId || !token) {
      showErrors("lookup-errors", "관리 토큰이 필요합니다.", []);
      showView("lookup");
      return;
    }
    regenerateTarget = { requestId, token };
    pendingIdempotencyKey = null;
    $("create-submit").textContent = "재생성";
    $("regenerate-status").textContent = "고친 뒤 '재생성'을 누르세요";
    showView("survey");
    $("task").focus();
  }

  function wireCopyButtons() {
    document.addEventListener("click", async (event) => {
      // data-copy 는 다른 요소의 글을, data-copy-text 는 적어 둔 글을 그대로 복사합니다.
      const button = event.target.closest("button[data-copy], button[data-copy-text]");
      if (!button) return;
      const value = button.dataset.copyText
        ? button.dataset.copyText
        : $(button.dataset.copy).textContent.trim();
      try {
        await navigator.clipboard.writeText(value);
        const before = button.textContent;
        button.textContent = "복사됨";
        setTimeout(() => (button.textContent = before), 1500);
      } catch (_) {
        window.prompt("아래 값을 복사하세요", value);
      }
    });
  }

  function init() {
    buildForm();
    renderExampleCards();
    wireCopyButtons();

    $("survey-form").addEventListener("submit", submitSurvey);
    $("references").addEventListener("change", (event) => readReferences(event.target.files));
    $("lookup-form").addEventListener("submit", (event) => {
      event.preventDefault();
      lookup();
    });
    $("regenerate-button").addEventListener("click", startRegenerate);
    $("preset-clear").addEventListener("click", clearPreset);
    $("hero-browse").addEventListener("click", () =>
      $("example-cards").scrollIntoView({ behavior: "smooth", block: "start" })
    );
    $("hero-direct").addEventListener("click", startDirectly);
    $("brand").addEventListener("click", () => showView("home"));
    $("example-start").addEventListener("click", () => openedExample && applyExample(openedExample.id));
    $("example-copy").addEventListener("click", async () => {
      if (!openedExample) return;
      const rules = openedExample.rules;
      const text = `역할: ${rules.role}\n말투 · 언어: ${rules.tone}\n출력 규칙: ${rules.output}`;
      try {
        await navigator.clipboard.writeText(text);
        $("example-status").textContent = "복사됨";
      } catch (_) {
        window.prompt("아래 내용을 복사하세요", text);
      }
    });

    for (const link of document.querySelectorAll("[data-view]")) {
      link.addEventListener("click", () => showView(link.dataset.view));
    }

    window.APP_SHOW_VIEW = showView;
    showView("home");

    if (!API_BASE) {
      showErrors("create-errors", "API 주소가 설정되지 않았습니다.", [
        "web/config.js 의 apiBaseUrl 을 채워 주세요.",
      ]);
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();

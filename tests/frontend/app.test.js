/* Comprehensive DOM & behavior tests for static/app.js with V8 coverage via c8. */

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { describe, it } = require("node:test");
const { JSDOM } = require("jsdom");

const ROOT_DIR = path.resolve(__dirname, "../..");
const INDEX_HTML = fs.readFileSync(path.join(ROOT_DIR, "templates/index.html"), "utf8");
const APP_JS_PATH = path.join(ROOT_DIR, "static/app.js");
const APP_JS_CODE = fs.readFileSync(APP_JS_PATH, "utf8");

function makeAppState(overrides = {}) {
  return {
    profile: {
      cefr_level: "A2+",
      diagnostic_completed: true,
      diagnostic_score: 3,
      streak_days: 2,
      last_study_date: "2026-12-28",
    },
    vocab_counts: { total: 400, known: 350, learning: 10, unknown: 40 },
    due_reviews_count: 1,
    mastered_topics_count: 1,
    total_topics_count: 15,
    language_mode: "pt_explanations",
    next_topic_id: "g02_present_simple_3rd",
    next_topic_title: "Present Simple (he/she/it)",
    next_topic_toefl: "Academic Discussion",
    settings: {
      ai_provider: "openrouter",
      ai_model: "openai/gpt-4o-mini",
      primary_provider: "openrouter",
      secondary_provider: "gemini",
      has_api_key: true,
      key_preview: "sk-o...",
      ai_enabled: true,
      providers: {
        openrouter: { has_api_key: true, key_preview: "sk-o...", model: "openai/gpt-4o-mini" },
        gemini: { has_api_key: true, key_preview: "AIza...", model: "gemini-2.5-flash" },
      },
    },
    ...overrides,
  };
}

function makeLessonsData() {
  return {
    phase_1: [
      {
        id: "g01_pronouns_be",
        title: "Pronouns & to be",
        module: "Modulo 1",
        order: 1,
        status: "mastered",
        best_score: 1.0,
        toefl_link: "Build a Sentence",
        new_vocab: [{ lemma: "punctual", pt_meaning: "pontual" }],
      },
      {
        id: "g02_present_simple_3rd",
        title: "Present Simple (he/she/it)",
        module: "Modulo 1",
        order: 2,
        status: "unlocked",
        best_score: 0.5,
        toefl_link: "Academic Discussion",
        new_vocab: [{ lemma: "schedule", pt_meaning: "agenda" }],
      },
      {
        id: "g03_locked",
        title: "Locked Topic",
        module: "Modulo 1",
        order: 3,
        status: "locked",
        best_score: 0,
        toefl_link: "Email",
        new_vocab: [],
      },
    ],
    phase_2_preview: [{ section: "Reading", tasks: ["Complete the Words", "Daily Life"] }],
  };
}

function makeAnalysis(sentence = "She reads a reliable book.", status = "i_plus_1") {
  return {
    sentence,
    status,
    new_word: status === "i_plus_1" ? "reliable" : null,
    unknown_count: status === "i_plus_1" ? 1 : status === "review" ? 0 : 2,
    unknown_lemmas: status === "too_hard" ? ["x", "y"] : status === "i_plus_1" ? ["reliable"] : [],
    tokens: [
      { text: "She", is_word: true, lemma: "she", pt_meaning: "ela", is_known: true, is_i_plus_1: false, is_proper_noun: false },
      { text: " ", is_word: false },
      { text: "reliable", is_word: true, lemma: "reliable", pt_meaning: "confiável", is_known: false, is_i_plus_1: status === "i_plus_1", is_proper_noun: false },
      { text: " ", is_word: false },
      { text: "NASA", is_word: true, lemma: "nasa", pt_meaning: "", is_known: false, is_i_plus_1: false, is_proper_noun: true },
      { text: ".", is_word: false },
    ],
  };
}

function flushPromises(ticks = 6) {
  let p = Promise.resolve();
  for (let i = 0; i < ticks; i += 1) {
    p = p.then(() => new Promise((r) => setImmediate(r)));
  }
  return p;
}

async function waitForSelector(doc, selector, maxTicks = 30) {
  for (let i = 0; i < maxTicks; i += 1) {
    const el = doc.querySelector(selector);
    if (el) return el;
    await new Promise((r) => setImmediate(r));
  }
  return doc.querySelector(selector);
}

function createFakeTimers() {
  let nextId = 1;
  const tasks = new Map();
  const fakeSetTimeout = (fn, ms) => {
    const id = nextId++;
    tasks.set(id, { fn, ms, interval: false });
    return id;
  };
  const fakeClearTimeout = (id) => tasks.delete(id);
  const fakeSetInterval = (fn, ms) => {
    const id = nextId++;
    tasks.set(id, { fn, ms, interval: true });
    return id;
  };
  const fakeClearInterval = (id) => tasks.delete(id);
  const runAll = () => {
    for (const [id, t] of [...tasks.entries()]) {
      if (!t.interval) {
        tasks.delete(id);
        t.fn();
      }
    }
  };
  const tickInterval = () => {
    for (const t of [...tasks.values()]) {
      if (t.interval) t.fn();
    }
  };
  return { fakeSetTimeout, fakeClearTimeout, fakeSetInterval, fakeClearInterval, runAll, tickInterval, tasks };
}

function mountApp(routes = {}, options = {}) {
  const dom = new JSDOM(INDEX_HTML, {
    url: "http://127.0.0.1:5000/",
    pretendToBeVisual: true,
  });
  const win = dom.window;
  const doc = win.document;
  const timers = createFakeTimers();

  const fetchCalls = [];
  const defaultRoutes = {
    "GET /api/state": () => ({ ok: true, status: 200, json: makeAppState() }),
    "GET /api/lessons": () => ({ ok: true, status: 200, json: makeLessonsData() }),
    "GET /api/reviews/due": () => ({
      ok: true,
      status: 200,
      json: { cards: [{ item_key: "vocab:punctual", prompt: "punctual", answer: "pontual", context_sentence: "He is punctual." }] },
    }),
    "GET /api/errors/recurring": () => ({
      ok: true,
      status: 200,
      json: { total_errors: 0, items: [] },
    }),
    ...routes,
  };

  win.fetch = async (url, opts = {}) => {
    const method = (opts.method || "GET").toUpperCase();
    const u = String(url);
    const keyExact = `${method} ${u}`;
    const keyBase = `${method} ${u.split("?")[0]}`;
    fetchCalls.push({ method, url: u, body: opts.body ? JSON.parse(opts.body) : null });
    const handler = defaultRoutes[keyExact] || defaultRoutes[keyBase];
    if (!handler) {
      throw new Error(`Unexpected fetch: ${keyExact}`);
    }
    const resp = await handler(u, opts);
    return {
      ok: resp.ok !== undefined ? resp.ok : resp.status < 400,
      status: resp.status || 200,
      json: async () => resp.json,
    };
  };

  win.confirm = options.confirm || (() => true);
  win.URL.createObjectURL = () => "blob:mock-url";
  win.URL.revokeObjectURL = () => {};
  win.HTMLElement.prototype.getBoundingClientRect = function () {
    return options.rect || { left: 100, top: 100, right: 180, bottom: 120, width: 80, height: 20 };
  };
  const origAnchorClick = win.HTMLAnchorElement.prototype.click;
  win.HTMLAnchorElement.prototype.click = function () {
    if (this.hasAttribute("download")) return;
    return origAnchorClick.call(this);
  };
  if (options.clipboard !== undefined) {
    Object.defineProperty(win.navigator, "clipboard", {
      value: options.clipboard,
      configurable: true,
    });
  }
  if (options.execCommand) {
    doc.execCommand = options.execCommand;
  }

  // Expose app code inside vm context linked to jsdom window
  const context = vm.createContext({
    window: win,
    document: doc,
    navigator: win.navigator,
    HTMLElement: win.HTMLElement,
    URLSearchParams: win.URLSearchParams,
    URL: win.URL,
    Blob: win.Blob,
    console,
    fetch: win.fetch,
    setTimeout: timers.fakeSetTimeout,
    clearTimeout: timers.fakeClearTimeout,
    setInterval: timers.fakeSetInterval,
    clearInterval: timers.fakeClearInterval,
    Date,
    Math,
    JSON,
    Object,
    Array,
    Set,
    Map,
    Number,
    String,
    Boolean,
    Error,
    Promise,
  });

  // Execute unmodified static/app.js with exact file path for c8 V8 coverage
  vm.runInContext(APP_JS_CODE, context, { filename: APP_JS_PATH });

  const fire = (el, type, init = {}) => {
    const ev = new win.Event(type, { bubbles: true, cancelable: true, ...init });
    el.dispatchEvent(ev);
    return ev;
  };
  const keydown = (el, key) => {
    const ev = new win.KeyboardEvent("keydown", { key, bubbles: true, cancelable: true });
    el.dispatchEvent(ev);
    return ev;
  };

  return { dom, win, doc, timers, fetchCalls, fire, keydown, context };
}

describe("Lexis i+1 frontend (static/app.js)", () => {
  it("boots to today view with hard default difficulty, count selection, generation status, and failover badge", async () => {
    let resolveStart;
    const { doc, timers, fetchCalls, fire } = mountApp({
      "POST /api/ai-practice/start": () =>
        new Promise((res) => {
          resolveStart = res;
        }),
    });
    await flushPromises();

    assert.equal(doc.getElementById("meta-level").textContent, "A2+");
    assert.equal(doc.getElementById("ai-practice-difficulty-select").value, "hard");

    // Change count to 5 and switch default to easy then back to hard
    const countSel = doc.getElementById("ai-practice-count-select");
    countSel.value = "5";
    fire(countSel, "change");
    assert.match(doc.getElementById("start-ai-practice-btn").textContent, /5 questões/);

    const diffSel = doc.getElementById("ai-practice-difficulty-select");
    diffSel.value = "easy";
    fire(diffSel, "change");
    diffSel.value = "hard";
    fire(diffSel, "change");

    const topicSel = doc.getElementById("ai-practice-topic-select");
    topicSel.value = "g02_present_simple_3rd";
    fire(topicSel, "change");

    // Start AI practice -> displays live generation status with method and elapsed counter
    doc.getElementById("start-ai-practice-btn").click();
    assert.ok(doc.querySelector("[data-ai-gen-status]"));
    assert.match(doc.querySelector("[data-ai-gen-status]").textContent, /5 frases/);
    assert.match(doc.querySelector("[data-ai-gen-status]").textContent, /OpenRouter/);
    assert.match(doc.querySelector("[data-ai-gen-status]").textContent, /Fallback automático/);

    timers.tickInterval();
    assert.equal(doc.querySelector("[data-ai-gen-elapsed]").textContent, "1s");

    resolveStart({
      ok: true,
      status: 200,
      json: {
        session_id: "ais1",
        mode: "single_topic",
        topics: [{ id: "g02_present_simple_3rd", title: "Present Simple (he/she/it)" }],
        meta: { provider: "gemini", model: "gemini-2.5-flash", failover_used: true, failover_reason: "openrouter: HTTP 429" },
        questions: [
          {
            id: "aiq_1",
            type: "complete_word",
            prompt_pt: "Complete a palavra:",
            prompt_hard_pt: "Complete a palavra:",
            sentence: "She che___ daily.",
            prefix: "che",
            base_word: "check",
            tokens_analysis: makeAnalysis("She che___ daily."),
          },
          {
            id: "aiq_2",
            type: "sentence_order",
            prompt_pt: "Ordene:",
            prompt_hard_pt: "Ordene as palavras:",
            tokens: ["ready.", "is", "She"],
            base_word: "be",
          },
          {
            id: "aiq_3",
            type: "translate_pt_en",
            prompt_pt: "Traduza:",
            prompt_hard_pt: "Traduza para o inglês:",
            sentence_pt: "Ela trabalha todo dia.",
            base_word: "work",
          },
          {
            id: "aiq_4",
            type: "error_correction",
            prompt_pt: "Corrija:",
            prompt_hard_pt: "Corrija a frase:",
            sentence: "She work daily.",
            base_word: "work",
          },
          {
            id: "aiq_5",
            type: "fill_blank",
            prompt_pt: "Conjugue (work):",
            prompt_hard_pt: "Complete a lacuna:",
            sentence: "She ___ daily.",
            base_word: "work",
          },
        ],
      },
    });
    await flushPromises();

    // Sent count=5 and topic_id
    const startCall = fetchCalls.find((c) => c.url === "/api/ai-practice/start");
    assert.deepEqual(startCall.body, { count: 5, topic_id: "g02_present_simple_3rd" });
    // Badge shows actual failover AI
    assert.match(doc.querySelector("[data-ai-method-badge]").textContent, /Gemini/);
    // Default is HARD: base_word chip hidden!
    assert.equal(doc.querySelector("[data-base-word-hint]"), null);

    // Toggle this single question to EASY while preserving draft
    const inp = doc.getElementById("ai-answer-input");
    inp.value = "cks";
    doc.querySelector('[data-set-difficulty="easy"]').click();
    assert.ok(doc.querySelector("[data-base-word-hint]"));
    assert.match(doc.querySelector("[data-base-word-hint]").textContent, /check/);
    assert.equal(doc.getElementById("ai-answer-input").value, "cks");

    // Toggle back to HARD is locked once EASY was selected on this question!
    const hardBtn = doc.querySelector('[data-set-difficulty="hard"]');
    assert.equal(hardBtn.disabled, true);
    hardBtn.click();
    assert.ok(doc.querySelector("[data-base-word-hint]"));
    assert.equal(doc.querySelector('[data-set-difficulty="easy"]').getAttribute("aria-pressed"), "true");
  });

  it("handles full AI practice flow, summary controls, and error popup with Ver mais + copy", async () => {
    const longErr = "Erro detalhado do provedor. ".repeat(15) + "FINAL_MARKER";
    const { doc, timers, fire, keydown } = mountApp(
      {
        "POST /api/ai-practice/start": () => ({
          ok: true,
          status: 200,
          json: {
            session_id: "ais2",
            mode: "smart_mix",
            topics: [],
            meta: { provider: "openrouter", model: "openai/gpt-4o-mini", failover_used: false },
            questions: [
              { id: "aiq_1", type: "complete_word", prompt_pt: "Complete:", prompt_hard_pt: "Complete a palavra:", sentence: "She che___.", prefix: "che", base_word: "check" },
              { id: "aiq_2", type: "sentence_order", prompt_pt: "Ordene:", prompt_hard_pt: "Ordene as palavras:", tokens: ["is", "She"] },
            ],
          },
        }),
        "POST /api/ai-practice/ais2/answer": (_u, opts) => {
          const b = JSON.parse(opts.body);
          if (b.question_id === "aiq_1") {
            return {
              ok: true,
              status: 200,
              json: { is_correct: false, explanation: "Erro.", correct_answer: "checks", b2_rewrite: "She reviews.", source: "openrouter", added_to_srs: true, failover_used: true },
            };
          }
          return {
            ok: true,
            status: 200,
            json: { is_correct: true, explanation: "OK.", correct_answer: "She is", b2_rewrite: "She is here.", source: "deterministic_fallback", added_to_srs: false },
          };
        },
        "POST /api/ai-practice/ais2/complete": () => ({
          ok: true,
          status: 200,
          json: { total: 2, correct_count: 1, score: 0.5, srs_added_count: 1, error_tags: ["he_she_it"], streak_days: 3 },
        }),
        "POST /api/settings/test": () => ({
          ok: true,
          status: 200,
          json: { valid: false, provider: "openrouter", model: "openai/gpt-4o-mini", status_code: 429, message: longErr, detail: "EXTRA_DETAIL_LINE" },
        }),
        "GET /api/settings": () => ({ ok: true, status: 200, json: makeAppState().settings }),
        "GET /api/settings/key": () => ({ ok: true, status: 200, json: { has_api_key: true, ai_provider: "openrouter", api_key: "sk-test" } }),
      },
      { clipboard: { writeText: async () => {} } }
    );
    await flushPromises();

    // Start AI practice
    doc.getElementById("start-ai-practice-btn").click();
    await flushPromises();
    const inp = doc.getElementById("ai-answer-input");
    inp.value = "ck";
    keydown(inp, "Enter");
    await flushPromises();
    assert.match(doc.body.textContent, /che \+ ck/);
    assert.match(doc.body.textContent, /OpenRouter/);
    doc.getElementById("next-ai-btn").click();

    // Sentence order pick & remove
    doc.querySelector('[data-ai-pick="1"]').click();
    doc.querySelector('[data-ai-remove="0"]').click();
    doc.querySelector('[data-ai-pick="1"]').click();
    doc.querySelector('[data-ai-pick="0"]').click();
    doc.getElementById("submit-ai-btn").click();
    await flushPromises();
    doc.getElementById("complete-ai-btn").click();
    await flushPromises();

    // Summary view controls
    const sumCount = doc.getElementById("ai-practice-summary-count-select");
    sumCount.value = "15";
    fire(sumCount, "change");
    assert.match(doc.getElementById("ai-practice-new-btn").textContent, /15 questões/);
    const sumDiff = doc.getElementById("ai-practice-summary-difficulty-select");
    sumDiff.value = "easy";
    fire(sumDiff, "change");

    // Go to Settings and test key -> long error shows Ver mais -> open modal & copy & close
    doc.querySelector('[data-nav="settings"]').click();
    const testKeyBtn = await waitForSelector(doc, "#test-key-btn");
    testKeyBtn.click();
    await flushPromises();

    const moreBtn = doc.querySelector(".error-show-more-btn");
    assert.ok(moreBtn);
    moreBtn.click();
    assert.equal(doc.getElementById("error-modal-backdrop").hidden, false);
    assert.match(doc.getElementById("error-modal-body").textContent, /FINAL_MARKER/);
    assert.match(doc.getElementById("error-modal-body").textContent, /EXTRA_DETAIL_LINE/);

    doc.getElementById("error-modal-copy").click();
    await flushPromises();
    assert.equal(doc.getElementById("error-modal-copy").textContent, "Copiado!");
    timers.runAll();

    // Escape closes modal
    keydown(doc, "Escape");
    assert.equal(doc.getElementById("error-modal-backdrop").hidden, true);
  });

  it("handles boot failure with inline Ver mais modal", async () => {
    const { doc } = mountApp({
      "GET /api/state": () => ({
        ok: false,
        status: 500,
        json: { error: "Falha crítica. ".repeat(20) + "BOOT_TAIL", detail: "Stack info" },
      }),
    });
    await flushPromises();
    assert.match(doc.body.textContent, /Erro ao iniciar/);
    const btn = doc.querySelector(".error-show-more-btn");
    assert.ok(btn);
    btn.click();
    assert.equal(doc.getElementById("error-modal-backdrop").hidden, false);
    assert.match(doc.getElementById("error-modal-body").textContent, /BOOT_TAIL/);
  });

  it("covers diagnostic, lessons, curriculum, vocabulary, popover, and settings interactions", async () => {
    let diagDone = false;
    const { doc, timers, fire, keydown } = mountApp(
      {
        "GET /api/state": () => ({ ok: true, status: 200, json: makeAppState({ profile: { cefr_level: "A2", diagnostic_completed: diagDone, streak_days: 1 }, language_mode: "bilingual_en_primary" }) }),
        "GET /api/diagnostic": () => ({
          ok: true,
          status: 200,
          json: {
            questions: [
              { id: "d1", type: "fill_blank", toefl_link: "Grammar", prompt_pt: "P1", sentence: "She ___." },
              { id: "d2", type: "sentence_order", toefl_link: "Order", prompt_pt: "P2", tokens: ["is", "She"] },
              { id: "d3", type: "complete_word", toefl_link: "Spell", prompt_pt: "P3", sentence: "nec___", prefix: "nec" },
            ],
          },
        }),
        "POST /api/diagnostic/submit": () => {
          diagDone = true;
          return {
            ok: true,
            status: 200,
            json: {
              score: 2,
              total: 3,
              cefr_level: "A2+",
              feedback: [
                { toefl_link: "Grammar", is_correct: true, user_answer: "is", correct_answer: "is", explanation_pt: "OK" },
                { toefl_link: "Order", is_correct: false, user_answer: "", correct_answer: "She is", explanation_pt: "Errou" },
              ],
            },
          };
        },
        "POST /api/lessons/g02_present_simple_3rd/start": () => ({
          ok: true,
          status: 200,
          json: {
            session_id: "ls1",
            language_mode: "pt_explanations",
            topic: { id: "g02_present_simple_3rd", title: "Present Simple", toefl_link: "Email", explanation: "Exp", toefl_tip: "Tip" },
            recycled_labels: ["he/she/it"],
            examples: [makeAnalysis("She reads daily.")],
            exercises: [
              { id: "e1", type: "complete_word", prompt: "Complete (check):", prompt_hard: "Complete a palavra:", sentence: "She che___.", prefix: "che", base_word: "check" },
              { id: "e2", type: "sentence_order", prompt: "Order:", prompt_hard: "Ordene as palavras:", tokens: ["is", "She"] },
              { id: "e3", type: "free_write", prompt: "Write:", prompt_hard: "Write:", sentence: "" },
            ],
          },
        }),
        "POST /api/lessons/g02_present_simple_3rd/extra-i1": () => ({
          ok: true,
          status: 200,
          json: { sentence: "She reads a reliable book.", pt_translation: "Ela lê.", source: "gemini", failover_used: true, analysis: makeAnalysis() },
        }),
        "POST /api/sessions/ls1/hint": () => ({ ok: true, status: 200, json: { hint: "Use -s" } }),
        "POST /api/sessions/ls1/answer": (_u, opts) => {
          const b = JSON.parse(opts.body);
          if (b.exercise_id === "e1") {
            return {
              ok: true,
              status: 200,
              json: {
                is_correct: false,
                used_hint: true,
                explanation: "Erro",
                correct_answer: "checks",
                remedial_exercise: { id: "rem1", type: "fill_blank", remedial: true, prompt: "Reforço", prompt_hard: "Complete a lacuna:", sentence: "She ___.", base_word: "be" },
              },
            };
          }
          if (b.exercise_id === "e3") {
            return {
              ok: true,
              status: 200,
              json: {
                is_correct: true,
                used_hint: false,
                explanation: "OK",
                correct_answer: "",
                writing_feedback: { grammar_spelling: "OK", naturalness_vocab: "OK", b2_rewrite: "Better" },
              },
            };
          }
          return { ok: true, status: 200, json: { is_correct: true, used_hint: false, explanation: "OK", correct_answer: "is" } };
        },
        "POST /api/sessions/ls1/complete": () => ({
          ok: true,
          status: 200,
          json: { mastered: true, score: 0.85, unassisted_correct: 3, total: 4, raw_correct: 3, hints_used: 1, unlocked_topics: ["g03"], promoted_vocab: [{ lemma: "schedule", pt_meaning: "agenda" }] },
        }),
        "POST /api/analyze-sentence": (_u, opts) => {
          const s = JSON.parse(opts.body).sentence;
          if (s === "rev") return { ok: true, status: 200, json: makeAnalysis(s, "review") };
          if (s === "hard") return { ok: true, status: 200, json: makeAnalysis(s, "too_hard") };
          return { ok: true, status: 200, json: makeAnalysis(s, "i_plus_1") };
        },
        "POST /api/reviews/answer": () => ({ ok: true, status: 200, json: { ok: true } }),
        "GET /api/vocabulary": () => ({
          ok: true,
          status: 200,
          json: {
            counts: { total: 2, known: 1, learning: 0, unknown: 1 },
            items: [
              { lemma: "book", pt_meaning: "livro", cefr: "A1", status: "known" },
              { lemma: "reliable", pt_meaning: "confiável", cefr: "B1", status: "unknown" },
            ],
          },
        }),
        "POST /api/vocabulary/toggle": () => ({ ok: true, status: 200, json: { ok: true } }),
        "GET /api/settings": () => ({ ok: true, status: 200, json: makeAppState().settings }),
        "GET /api/settings/key": () => ({ ok: true, status: 200, json: { has_api_key: true, ai_provider: "openrouter", api_key: "sk-1" } }),
        "POST /api/settings": () => ({ ok: true, status: 200, json: makeAppState().settings }),
        "GET /api/export": () => ({ ok: true, status: 200, json: { profile: {} } }),
        "POST /api/reset": () => ({ ok: true, status: 200, json: { ok: true } }),
      },
      { execCommand: () => true }
    );
    await flushPromises();

    // Diagnostic flow
    const d1 = doc.querySelector('[data-diag-input="d1"]');
    d1.value = "is";
    fire(d1, "input");
    doc.querySelector('[data-diag-pick="d2"][data-token-idx="1"]').click();
    doc.querySelector('[data-diag-remove="d2"]').click();
    doc.querySelector('[data-diag-pick="d2"][data-token-idx="1"]').click();
    fire(doc.getElementById("diagnostic-form"), "submit");
    await flushPromises();
    doc.getElementById("diag-continue-btn").click();
    await flushPromises();

    // Today: review card + quick analyze variants
    doc.getElementById("reveal-review-btn").click();
    doc.querySelector('[data-review-grade="1"]').click();
    await flushPromises();
    for (const sample of ["rev", "hard", "i1"]) {
      doc.getElementById("quick-analyze-input").value = sample;
      doc.getElementById("quick-analyze-btn").click();
      await flushPromises();
    }

    // Start lesson
    doc.getElementById("start-next-btn").click();
    await flushPromises();
    // Extra i+1 example + failover toast
    doc.getElementById("extra-i1-btn").click();
    await flushPromises();
    // Word popover open, toggle, close
    const tok = doc.querySelector('.word-token[data-word-lemma="reliable"]');
    tok.click();
    doc.getElementById("pop-toggle-btn").click();
    await flushPromises();
    const properTok = doc.querySelector('.word-token[data-proper="1"]');
    keydown(properTok, "Enter");
    assert.equal(doc.getElementById("pop-toggle-btn").hidden, true);
    doc.getElementById("pop-close").click();

    // Lesson difficulty toggle preserving draft
    doc.getElementById("exercise-answer-input").value = "cks";
    doc.querySelector('[data-lesson-difficulty="easy"]').click();
    assert.equal(doc.getElementById("exercise-answer-input").value, "cks");
    assert.ok(doc.querySelector("[data-base-word-hint]"));
    doc.getElementById("hint-ex-btn").click();
    await flushPromises();
    doc.getElementById("submit-ex-btn").click();
    await flushPromises();
    doc.getElementById("next-ex-btn").click();
    doc.getElementById("submit-ex-btn").click(); // remedial
    await flushPromises();
    doc.getElementById("next-ex-btn").click();
    doc.querySelector('[data-builder-pick="1"]').click();
    doc.querySelector('[data-builder-remove="0"]').click();
    doc.querySelector('[data-builder-pick="1"]').click();
    doc.getElementById("submit-ex-btn").click();
    await flushPromises();
    doc.getElementById("next-ex-btn").click();
    doc.getElementById("exercise-answer-input").value = "She studies daily.";
    doc.getElementById("submit-ex-btn").click();
    await flushPromises();
    doc.getElementById("complete-lesson-btn").click();
    await flushPromises();
    doc.getElementById("lesson-done-home").click();
    await flushPromises();

    // Curriculum view
    doc.querySelector('[data-nav="curriculum"]').click();
    const startG02 = await waitForSelector(doc, '[data-start-topic="g02_present_simple_3rd"]');
    startG02.click();
    const exitLesson = await waitForSelector(doc, "#exit-lesson-btn");
    exitLesson.click();
    await flushPromises();

    // Vocabulary view: filter, sort, search, toggle
    doc.querySelector('[data-nav="vocabulary"]').click();
    const cefrSort = await waitForSelector(doc, '[data-vocab-sort="cefr"]');
    cefrSort.click();
    await flushPromises();
    doc.querySelector('[data-vocab-sort="cefr"]').click();
    await flushPromises();
    doc.querySelector('[data-vocab-sort="pt_meaning"]').click();
    await flushPromises();
    doc.getElementById("vf-known").checked = true;
    fire(doc.getElementById("vf-known"), "change");
    await flushPromises();
    const sInp = doc.getElementById("vocab-search-input");
    sInp.value = "book";
    fire(sInp, "input");
    timers.runAll();
    await flushPromises();
    doc.querySelector("[data-vocab-toggle]").click();
    await flushPromises();

    // Settings view: switch tabs, eye toggle, priority selects, save, clear, export, reset
    doc.querySelector('[data-nav="settings"]').click();
    const prim = await waitForSelector(doc, "#primary-provider-select");
    const sec = doc.getElementById("secondary-provider-select");
    prim.value = "gemini";
    fire(prim, "change");
    sec.value = "gemini";
    fire(sec, "change");
    doc.getElementById("prov-gemini").checked = true;
    fire(doc.getElementById("prov-gemini"), "change");
    doc.getElementById("toggle-key-visibility").click();
    assert.equal(doc.getElementById("ai-key-input").type, "text");
    fire(doc.getElementById("settings-form"), "submit");
    await flushPromises();
    doc.getElementById("clear-key-btn").click();
    await flushPromises();
    doc.getElementById("export-btn").click();
    await flushPromises();
    doc.getElementById("reset-all-btn").click();
    await flushPromises();
  });

  it("covers all error paths, toast interactions, clipboard fallbacks, and remaining view branches", async () => {
    // 1. Helpers + fallback clipboard + toast pause/resume + error modal without meta + popover Escape & clamp
    const { win, doc, timers, fire, keydown, context } = mountApp(
      {
        "POST /api/reviews/answer": () => ({ ok: false, status: 500, json: { error: "Review fail. ".repeat(15) + "REV_END" } }),
        "POST /api/analyze-sentence": () => ({ ok: false, status: 500, json: { error: "Analyze fail" } }),
        "POST /api/lessons/g02_present_simple_3rd/start": () => ({ ok: false, status: 400, json: { error: "Start lesson fail" } }),
        "POST /api/ai-practice/start": () => ({ ok: false, status: 502, json: { error: "Start AI fail", detail: "AI detail" } }),
        "GET /api/vocabulary": () => ({ ok: true, status: 200, json: { counts: { total: 0, known: 0, learning: 0, unknown: 0 }, items: [] } }),
        "POST /api/vocabulary/toggle": () => ({ ok: false, status: 500, json: { error: "Toggle fail" } }),
        "GET /api/settings": () => ({ ok: true, status: 200, json: null }),
        "GET /api/settings/key": () => ({ ok: true, status: 200, json: { has_api_key: false, ai_provider: "openrouter", api_key: "" } }),
        "POST /api/settings/test": () => {
          throw new Error("Network down");
        },
        "POST /api/settings": () => ({ ok: false, status: 400, json: { error: "Settings fail" } }),
        "GET /api/export": () => ({ ok: false, status: 500, json: { error: "Export fail" } }),
        "POST /api/reset": () => ({ ok: false, status: 500, json: { error: "Reset fail" } }),
        "GET /api/state": () => ({
          ok: true,
          status: 200,
          json: makeAppState({
            settings: {
              ai_enabled: false,
              has_api_key: false,
              primary_provider: "openrouter",
              secondary_provider: "gemini",
              providers: { openrouter: { has_api_key: false }, gemini: { has_api_key: false } },
            },
          }),
        }),
      },
      {
        clipboard: {
          writeText: async () => {
            throw new Error("denied");
          },
        },
        execCommand: () => {
          throw new Error("no execCommand");
        },
        rect: { left: 100, top: 800, right: 180, bottom: 820, width: 80, height: 20 },
      }
    );
    await flushPromises();

    // Cover direct helper branches via vm context
    const infoDisabled = vm.runInContext('getActiveAIMethodInfo({ ai_enabled: false })', context);
    assert.equal(infoDisabled.isAI, false);
    const infoSec = vm.runInContext('getActiveAIMethodInfo({ ai_enabled: true, primary_provider: "openrouter", secondary_provider: "gemini", providers: { openrouter: { has_api_key: false }, gemini: { has_api_key: true, model: "gemini-2.5-flash" } } })', context);
    assert.equal(infoSec.provider, "gemini");
    const infoFallbackKey = vm.runInContext('getActiveAIMethodInfo({ ai_enabled: true, primary_provider: "openrouter", secondary_provider: "none", has_api_key: true, ai_model: "m1", providers: {} })', context);
    assert.equal(infoFallbackKey.provider, "openrouter");
    const infoNoKey = vm.runInContext('getActiveAIMethodInfo({ ai_enabled: true, primary_provider: "openrouter", secondary_provider: "none", has_api_key: false, providers: {} })', context);
    assert.equal(infoNoKey.isAI, false);
    assert.match(vm.runInContext('formatGenerationResultMethod({ provider: "local" })', context), /Outro método/);
    assert.match(vm.runInContext('formatErrorPreview("line1\\nline2", 140).preview', context), /…$/);
    assert.equal(vm.runInContext('formatErrorPreview("short", 140).isTruncated', context), false);
    assert.equal(vm.runInContext('renderAnnotatedTokens("plain text")', context), "plain text");

    // Modal without meta + clipboard rejection + execCommand catch fallback
    vm.runInContext('openErrorModal({ title: "T", message: "Full body" })', context);
    assert.equal(doc.getElementById("error-modal-meta").hidden, true);
    doc.getElementById("error-modal-copy").click();
    await flushPromises();
    assert.equal(doc.getElementById("error-modal-copy").textContent, "Falha ao copiar");
    doc.getElementById("error-modal-close").click();

    // Error toast hover/focus pause & resume + Ver mais button + close button
    doc.getElementById("reveal-review-btn").click();
    doc.querySelector('[data-review-grade="0"]').click();
    await flushPromises();
    const toast = doc.getElementById("toast");
    assert.equal(toast.hidden, false);
    fire(toast, "mouseenter");
    fire(toast, "mouseleave");
    fire(toast, "focusin");
    fire(toast, "focusout");
    const toastMore = toast.querySelector(".toast-more-btn");
    assert.ok(toastMore);
    toastMore.click();
    assert.equal(doc.getElementById("error-modal-backdrop").hidden, false);
    doc.getElementById("error-modal-ok").click();

    // Quick analyze error + close toast button
    doc.getElementById("quick-analyze-input").value = "She reads.";
    doc.getElementById("quick-analyze-btn").click();
    await flushPromises();
    doc.querySelector(".toast-close-btn").click();
    assert.equal(toast.hidden, true);

    // Start lesson error
    doc.getElementById("start-next-btn").click();
    await flushPromises();

    // aiReady=false -> goto settings button
    doc.getElementById("goto-settings-ai-btn").click();
    const testBtn = await waitForSelector(doc, "#test-key-btn");
    // Input events clear previous test result
    fire(doc.getElementById("ai-key-input"), "input");
    fire(doc.getElementById("ai-model-input"), "input");
    // Test key throws network error
    testBtn.click();
    await flushPromises();
    assert.match(doc.getElementById("test-key-result").textContent, /Network down/);
    // Save / clear / export / reset errors
    fire(doc.getElementById("settings-form"), "submit");
    await flushPromises();
    doc.getElementById("clear-key-btn").click();
    await flushPromises();
    doc.getElementById("export-btn").click();
    await flushPromises();
    doc.getElementById("reset-all-btn").click();
    await flushPromises();

    // Trigger popover clamp & Escape close
    const fakeTok = doc.createElement("span");
    fakeTok.setAttribute("data-word-lemma", "reliable");
    fakeTok.setAttribute("data-word-status", "unknown");
    fakeTok.setAttribute("data-proper", "0");
    doc.body.appendChild(fakeTok);
    vm.runInContext('openPopoverForToken(document.querySelector("[data-word-lemma=reliable]"))', context);
    vm.runInContext('startAIPractice()', context);
    await flushPromises();
    vm.runInContext('showToast("x")', context);
    doc.body.dispatchEvent(new win.MouseEvent("click", { bubbles: true }));
    keydown(doc, "Escape");
    vm.runInContext('popoverEl.hidden = false', context);
    keydown(doc, "Escape");
    assert.equal(doc.getElementById("word-popover").hidden, true);
    // Cover settings fallback when providers is omitted
    vm.runInContext('state.settings = { ai_provider: "openrouter", primary_provider: "openrouter", secondary_provider: "none", ai_enabled: false, has_api_key: false }; renderSettingsView();', context);
    assert.ok(doc.getElementById("settings-form"));
  });

  it("covers lesson errors, AI practice errors, reannotate on AI practice, valid key test, and local fallback", async () => {
    const { doc, keydown } = mountApp({
      "POST /api/diagnostic/submit": () => ({ ok: false, status: 400, json: { error: "Diag fail" } }),
      "POST /api/ai-practice/start": () => ({
        ok: true,
        status: 200,
        json: {
          session_id: "ais_err",
          mode: "smart_mix",
          topics: [],
          meta: { provider: "openrouter", model: "m" },
          questions: [
            { id: "q1", type: "translate_pt_en", prompt_pt: "Traduza:", prompt_hard_pt: "Traduza:", sentence_pt: "Ola" },
            { id: "q2", type: "error_correction", prompt_pt: "Corrija:", prompt_hard_pt: "Corrija:", sentence: "She work.", tokens_analysis: makeAnalysis("She work.") },
          ],
        },
      }),
      "POST /api/ai-practice/ais_err/answer": () => ({ ok: false, status: 500, json: { error: "Grade fail" } }),
      "POST /api/ai-practice/ais_err/complete": () => ({ ok: false, status: 500, json: { error: "Complete AI fail" } }),
      "POST /api/analyze-sentence": () => ({ ok: true, status: 200, json: makeAnalysis() }),
      "POST /api/vocabulary/toggle": () => ({ ok: true, status: 200, json: { ok: true } }),
      "POST /api/lessons/g02_present_simple_3rd/start": () => ({
        ok: true,
        status: 200,
        json: {
          session_id: "ls_err",
          topic: { id: "g02_present_simple_3rd", title: "T", toefl_link: "L", explanation: "E", toefl_tip: "Tip" },
          recycled_labels: [],
          examples: [makeAnalysis()],
          exercises: [{ id: "ex1", type: "fill_blank", prompt: "P", prompt_hard: "Complete:", sentence: "She ___." }],
        },
      }),
      "POST /api/lessons/g02_present_simple_3rd/extra-i1": () => ({
        ok: true,
        status: 200,
        json: { sentence: "Fallback.", pt_translation: "PT", source: "local_fallback", analysis: makeAnalysis() },
      }),
      "POST /api/sessions/ls_err/hint": () => ({ ok: false, status: 500, json: { error: "Hint fail" } }),
      "POST /api/sessions/ls_err/answer": () => ({ ok: false, status: 500, json: { error: "Answer fail" } }),
      "POST /api/sessions/ls_err/complete": () => ({ ok: false, status: 500, json: { error: "Complete fail" } }),
      "GET /api/settings": () => ({ ok: true, status: 200, json: makeAppState().settings }),
      "GET /api/settings/key": () => ({ ok: true, status: 200, json: { has_api_key: true, ai_provider: "openrouter", api_key: "sk-ok" } }),
      "POST /api/settings/test": () => ({ ok: true, status: 200, json: { valid: true, message: "OK 120ms" } }),
    });
    await flushPromises();

    // Start AI practice -> q1 (translate_pt_en) -> grade fail
    doc.getElementById("start-ai-practice-btn").click();
    await flushPromises();
    doc.getElementById("submit-ai-btn").click();
    await flushPromises();
    // Advance to q2 (error_correction) with token click -> reannotate AI practice
    // First navigate to lesson for lesson errors + Enter submit + local_fallback
    doc.getElementById("exit-ai-btn").click();
    await flushPromises();
    doc.getElementById("start-next-btn").click();
    await flushPromises();
    doc.getElementById("extra-i1-btn").click();
    await flushPromises();
    assert.match(doc.body.textContent, /banco local validado i\+1/);
    doc.getElementById("hint-ex-btn").click();
    await flushPromises();
    keydown(doc.getElementById("exercise-answer-input"), "Enter");
    await flushPromises();

    // Valid key test in Settings
    doc.querySelector('[data-nav="settings"]').click();
    const tBtn = await waitForSelector(doc, "#test-key-btn");
    tBtn.click();
    await flushPromises();
    assert.match(doc.getElementById("test-key-result").textContent, /Chave válida/);
  });

  it("covers remaining complete/reannotate/popover error branches", async () => {
    const { doc, context } = mountApp({
      "POST /api/ai-practice/start": () => ({
        ok: true,
        status: 200,
        json: {
          session_id: "ais_r",
          mode: "smart_mix",
          topics: [],
          meta: { provider: "openrouter", model: "m" },
          questions: [
            { id: "q1", type: "error_correction", prompt_pt: "Corrija:", prompt_hard_pt: "Corrija:", sentence: "She work.", tokens_analysis: makeAnalysis("She work.") },
          ],
        },
      }),
      "POST /api/ai-practice/ais_r/answer": () => ({ ok: true, status: 200, json: { is_correct: true, explanation: "ok", correct_answer: "She works.", source: "openrouter" } }),
      "POST /api/ai-practice/ais_r/complete": () => ({ ok: false, status: 500, json: { error: "Complete AI err" } }),
      "POST /api/analyze-sentence": () => ({ ok: true, status: 200, json: makeAnalysis() }),
      "POST /api/vocabulary/toggle": (_u, opts) => {
        if (JSON.parse(opts.body).status === "unknown") {
          return { ok: false, status: 500, json: { error: "Toggle pop fail" } };
        }
        return { ok: true, status: 200, json: { ok: true } };
      },
      "POST /api/lessons/g02_present_simple_3rd/start": () => ({
        ok: true,
        status: 200,
        json: {
          session_id: "ls_r",
          topic: { id: "g02_present_simple_3rd", title: "T", toefl_link: "L", explanation: "E", toefl_tip: "Tip" },
          recycled_labels: [],
          examples: [makeAnalysis()],
          exercises: [{ id: "ex1", type: "fill_blank", prompt: "P", prompt_hard: "Complete:", sentence: "She ___." }],
        },
      }),
      "POST /api/lessons/g02_present_simple_3rd/extra-i1": () => ({ ok: false, status: 500, json: { error: "Extra fail" } }),
      "POST /api/sessions/ls_r/answer": () => ({ ok: true, status: 200, json: { is_correct: true, used_hint: false, explanation: "ok", correct_answer: "is" } }),
      "POST /api/sessions/ls_r/complete": () => ({ ok: false, status: 500, json: { error: "Complete lesson err" } }),
      "GET /api/vocabulary": () => ({
        ok: true,
        status: 200,
        json: { counts: { total: 1, known: 1, learning: 0, unknown: 0 }, items: [{ lemma: "book", pt_meaning: "livro", cefr: "A1", status: "known" }] },
      }),
      "GET /api/diagnostic": () => ({ ok: true, status: 200, json: { questions: [{ id: "d1", type: "fill_blank", toefl_link: "G", prompt_pt: "P", sentence: "S" }] } }),
      "POST /api/diagnostic/submit": () => ({ ok: false, status: 400, json: { error: "Diag err" } }),
      "GET /api/settings": () => ({ ok: true, status: 200, json: makeAppState().settings }),
      "GET /api/settings/key": () => ({ ok: true, status: 200, json: { has_api_key: false, ai_provider: "openrouter", api_key: "" } }),
    });
    await flushPromises();

    // AI practice q1 -> reannotate on popover toggle (status=known succeeds) -> answer -> complete fails
    doc.getElementById("start-ai-practice-btn").click();
    await flushPromises();
    doc.querySelector('.word-token[data-word-lemma="reliable"]').click();
    doc.getElementById("pop-toggle-btn").click();
    await flushPromises();
    doc.getElementById("submit-ai-btn").click();
    await flushPromises();
    doc.getElementById("complete-ai-btn").click();
    await flushPromises();
    // Re-generate error from summary view (covers renderAIPracticeView while loading)
    doc.getElementById("exit-ai-btn").click();
    await flushPromises();

    // Lesson extra-i1 fail + complete fail
    doc.getElementById("start-next-btn").click();
    await flushPromises();
    doc.getElementById("extra-i1-btn").click();
    await flushPromises();
    doc.getElementById("submit-ex-btn").click();
    await flushPromises();
    doc.getElementById("complete-lesson-btn").click();
    await flushPromises();

    // Vocabulary toggle fail + popover toggle fail
    doc.querySelector('[data-nav="vocabulary"]').click();
    const vbtn = await waitForSelector(doc, "[data-vocab-toggle]");
    vbtn.click();
    await flushPromises();

    // Trigger popover toggle while on vocabulary view (covers lines 599-600)
    vm.runInContext('state.popoverTarget = { lemma: "reliable", isKnown: false }', context);
    doc.getElementById("pop-toggle-btn").click();
    await flushPromises();
    // Trigger popover toggle error (known -> unknown fails)
    vm.runInContext('state.popoverTarget = { lemma: "book", isKnown: true }', context);
    doc.getElementById("pop-toggle-btn").click();
    await flushPromises();

    // Diagnostic submit error
    doc.querySelector('[data-nav="settings"]').click();
    await waitForSelector(doc, "#redo-diag-btn");
    doc.getElementById("redo-diag-btn").click();
    const dform = await waitForSelector(doc, "#diagnostic-form");
    dform.dispatchEvent(new doc.defaultView.Event("submit", { bubbles: true, cancelable: true }));
    await flushPromises();

    // Cover startAIPractice error path + loading render while on ai_practice summary
    vm.runInContext('state.view = "ai_practice"; state.activeAIPractice = { session_id: "s", questions: [], responses: {}, summary: { total: 1, correct_count: 1, score: 1, srs_added_count: 0, streak_days: 1, error_tags: [] }, meta: { provider: "openrouter", model: "m" } };', context);
    vm.runInContext('startAIPractice(null, 5)', context);
    await flushPromises();
    // Cover Escape closing error modal when open
    vm.runInContext('openErrorModal({ title: "T", message: "M" })', context);
    doc.dispatchEvent(new doc.defaultView.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    assert.equal(doc.getElementById("error-modal-backdrop").hidden, true);
    // Cover startAIPractice fail directly
    vm.runInContext('startAIPractice(null, 5)', context);
    await flushPromises();
  });

  it("uses a calm rotation speed for inline loading spinner", () => {
    const css = fs.readFileSync(path.join(ROOT_DIR, "static/styles.css"), "utf8");
    const match = css.match(/\.inline-spinner\s*\{[^}]*animation:\s*spin\s+([0-9.]+)s/s);
    assert.ok(match, "Expected .inline-spinner spin animation rule in styles.css");
    assert.equal(Number(match[1]), 3, `Expected calm spinner duration 3s, got ${match[1]}s`);
  });

  it("covers remaining helper, UI state, fallback, and edge-case branches to 100%", async () => {
    const { win, doc, timers, fire, context } = mountApp(
      {
        "GET /api/state": () => ({
          ok: true,
          status: 200,
          json: makeAppState({
            mastered_topics_count: 0,
            total_topics_count: 0,
            next_topic_id: "missing_topic",
            settings: {
              ai_provider: "gemini",
              ai_model: "",
              primary_provider: "gemini",
              secondary_provider: "openrouter",
              has_api_key: true,
              key_preview: "AIza...",
              ai_enabled: true,
              providers: {
                openrouter: { has_api_key: true, key_preview: "sk-o...", model: "" },
                gemini: { has_api_key: true, key_preview: "AIza...", model: "" },
              },
            },
          }),
        }),
        "GET /api/lessons": () => ({
          ok: true,
          status: 200,
          json: {
            phase_1: [
              {
                id: "g01",
                title: "T1",
                module: "M1",
                order: 1,
                status: "custom_status",
                best_score: 0,
                toefl_link: "L",
                new_vocab: [],
              },
            ],
            phase_2_preview: [],
          },
        }),
        "GET /api/reviews/due": () => ({
          ok: true,
          status: 200,
          json: { cards: [{ item_key: "k1", prompt: "word", answer: "palavra" }] },
        }),
        "GET /api/settings": () => ({
          ok: true,
          status: 200,
          json: {
            ai_provider: "gemini",
            ai_model: "gemini-2.5-flash",
            primary_provider: "gemini",
            secondary_provider: "none",
            has_api_key: true,
            key_preview: "AIza...",
            ai_enabled: true,
            providers: {
              openrouter: { has_api_key: true, key_preview: "sk-o...", model: "" },
              gemini: { has_api_key: true, key_preview: "AIza...", model: "foo/bar" },
            },
          },
        }),
        "GET /api/settings/key": () => ({ ok: true, status: 200, json: {} }),
        "POST /api/settings": () => ({
          ok: true,
          status: 200,
          json: {
            ai_provider: "openrouter",
            primary_provider: "openrouter",
            secondary_provider: "none",
            has_api_key: false,
            ai_enabled: false,
            providers: { openrouter: { has_api_key: false }, gemini: { has_api_key: false } },
          },
        }),
        "POST /api/settings/test": () => ({ ok: true, status: 200, json: { valid: true } }),
        "POST /api/lessons/missing_topic/start": () => ({ ok: true, status: 200, json: { session_id: "ls_m", topic: { id: "missing_topic", title: "T", toefl_link: "L", explanation: "E", toefl_tip: "Tip" }, recycled_labels: [], examples: [], exercises: [{ id: "em1", type: "error_correction", prompt: "P", prompt_hard: "PH", sentence: "She work." }] } }),
        "POST /api/lessons/missing_topic/extra-i1": () => ({ ok: true, status: 200, json: { sentence: "She reads.", pt_translation: "Ela lê.", source: "openrouter", failover_used: true, analysis: makeAnalysis() } }),
        "POST /api/sessions/ls_m/answer": () => ({ ok: true, status: 200, json: { is_correct: false, used_hint: false, explanation: "err", correct_answer: "She works." } }),
        "POST /api/sessions/ls_m/complete": () => ({ ok: true, status: 200, json: { mastered: false, score: 0.2, unassisted_correct: 0, total: 1, raw_correct: 0, hints_used: 0, unlocked_topics: [], promoted_vocab: [] } }),
        "POST /api/ai-practice/start": () => ({ ok: true, status: 200, json: { session_id: "ai_b", mode: "single_topic", topics: [], meta: { provider: "openrouter", model: "", failover_used: true, failover_reason: "" }, questions: [{ id: "qb1", type: "unknown_type", prompt_pt: "P", sentence: "S." }, { id: "qb2", type: "error_correction", prompt_pt: "", sentence: "" }, { id: "qb3", type: "translate_pt_en", prompt_pt: "Traduza", sentence_pt: "Oi" }] } }),
        "POST /api/ai-practice/ai_b/answer": () => ({ ok: true, status: 200, json: { is_correct: true, explanation: "ok", correct_answer: "S", source: "gemini", failover_used: true } }),
        "POST /api/analyze-sentence": () => ({ ok: true, status: 200, json: makeAnalysis() }),
        "POST /api/vocabulary/toggle": () => ({ ok: true, status: 200, json: { ok: true } }),
        "GET /api/vocabulary": () => ({
          ok: true,
          status: 200,
          json: {
            counts: { total: 202, known: 1, learning: 1, unknown: 200 },
            items: Array.from({ length: 202 }, (_, i) => ({
              lemma: i === 0 ? "alpha" : i === 1 ? "" : `w${String(i).padStart(3, "0")}`,
              pt_meaning: i === 0 ? "" : "m",
              cefr: i === 0 ? "" : i === 1 ? "Z9" : "A1",
              status: i === 0 ? "learning" : "unknown",
            })),
          },
        }),
        "POST /api/diagnostic/submit": () => ({ ok: false, status: 500, json: { message: "Msg only" } }),
        "POST /api/reset": () => ({ ok: false, status: 500, json: {} }),
      },
      { confirm: () => false }
    );
    await flushPromises();

    // Direct helper branches
    vm.runInContext(`
      formatProviderLabel("custom");
      formatProviderLabel("");
      getActiveAIMethodInfo({ ai_enabled: true, primary_provider: "gemini", secondary_provider: "openrouter", providers: { gemini: { has_api_key: true, model: "" }, openrouter: { has_api_key: true, model: "" } }, ai_model: "" });
      getActiveAIMethodInfo({ ai_enabled: true, primary_provider: "openrouter", secondary_provider: "gemini", providers: { openrouter: { has_api_key: false }, gemini: { has_api_key: true } } });
      getActiveAIMethodInfo({ ai_enabled: true, primary_provider: "openrouter", secondary_provider: "none", has_api_key: true, providers: null });
      getActiveAIMethodInfo({ ai_enabled: true, primary_provider: "openrouter", secondary_provider: "none", has_api_key: false });
      formatGenerationResultMethod(null);
      formatGenerationResultMethod({});
      formatGenerationResultMethod({ provider: "openrouter", model: "", failover_used: true });
      formatSubmittedCompleteWord(null, null);
      formatSubmittedCompleteWord("pre", "");
      formatSubmittedCompleteWord("pre", "prefix");
      getItemDifficulty({ difficulties: { a: "easy" } }, "a");
      getDisplayPrompt({ prompt_pt: "P" }, "hard", "prompt_pt");
      getDisplayPrompt({}, "hard", "prompt_pt");
      getDisplayPrompt({}, "easy", "prompt_pt");
      renderGenerationStatusHtml({ ai_enabled: true, primary_provider: "openrouter", secondary_provider: "none", has_api_key: true, providers: {} }, 0, 1);
      esc(null);
      composeFullErrorText(null, null);
      composeFullErrorText("abc", "b");
      formatErrorPreview(null, 10);
      formatErrorPreview("short", 10);
      openErrorModal({ title: "T", message: null });
      closeErrorModal();
      closeErrorModal();
      lastErrorModalText = "";
      document.getElementById("error-modal-copy").click();
      openErrorModal({ title: "T", message: "M" });
      document.getElementById("error-modal-backdrop").dispatchEvent(new window.Event("click", { bubbles: true }));
      openErrorModal({ title: "T", message: "M" });
      document.getElementById("error-modal-body").dispatchEvent(new window.Event("click", { bubbles: true }));
      closeErrorModal();
      renderInlineError(document.getElementById("toast"), { heading: "", message: "x", detail: "x" });
      showToast(null);
      showErrorToast("str error");
      showErrorToast(null);
      showErrorToast(new Error("e"), { detail: "d" });
      const prevApp = state.appState; state.appState = null; updateHeaderMeta(); state.appState = prevApp;
      renderAnnotatedTokens(null);
      renderAnnotatedTokens({ tokens: [{ is_word: true, text: "Run", lemma: "", is_known: true, is_i_plus_1: false, is_proper_noun: false }] });
      openPopoverForToken(document.createElement("span"));
      const knownTok = document.createElement("span");
      knownTok.setAttribute("data-word-lemma", "go");
      knownTok.setAttribute("data-word-status", "known");
      knownTok.setAttribute("data-proper", "0");
      openPopoverForToken(knownTok);
      state.activeLesson = null;
      reannotateActiveLessonSentences();
      state.popoverTarget = null;
      document.getElementById("pop-toggle-btn").click();
      sortVocabItems([{ lemma: "", cefr: "" }, { lemma: "b", cefr: "Z9" }, { lemma: "a", cefr: "" }], "cefr", "asc");
      sortVocabItems([{ lemma: "b", pt_meaning: "" }, { lemma: "", pt_meaning: "" }], "pt_meaning", "asc");
      state.activeAIPractice = null; renderAIPracticeView();
      state.activeLesson = null; renderLessonView();
      state.lessonsData = null; renderCurriculumView();
      const prevSt = state.appState; state.appState = null; renderVocabularyView(); state.appState = prevSt;
      state.savedKeys = null; renderSettingsView();
      state.view = "other";
    `, context);

    // Toast mouse/focus events with no active timer
    const toast = doc.getElementById("toast");
    vm.runInContext("hideToast()", context);
    fire(toast, "mouseenter");
    fire(toast, "mouseleave");
    fire(toast, "focusin");
    fire(toast, "focusout");
    vm.runInContext('showToast("err", { isError: true, detail: "err" })', context);
    assert.equal(toast.querySelector(".toast-more-btn"), null);
    vm.runInContext("hideToast()", context);

    // API error fallback branches: message field vs HTTP status
    await assert.rejects(() => vm.runInContext('api("/api/diagnostic/submit", { method: "POST" })', context), /Msg only/);
    await assert.rejects(() => vm.runInContext('api("/api/reset", { method: "POST" })', context), /Erro HTTP 500/);

    // Today view: empty quick analyze + count/diff invalid fallback + review without context_sentence
    await vm.runInContext('navigate("today")', context);
    await flushPromises();
    doc.getElementById("quick-analyze-input").value = "   ";
    doc.getElementById("quick-analyze-btn").click();
    const countSel = doc.getElementById("ai-practice-count-select");
    countSel.value = "";
    fire(countSel, "change");
    vm.runInContext('state.practiceDifficulty = "easy"; renderTodayView();', context);
    assert.equal(doc.getElementById("ai-practice-difficulty-select").value, "easy");
    await vm.runInContext('startAIPractice(null, null)', context);
    await flushPromises();
    // AI practice q1 unknown_type + failover toast + toggle difficulty with empty P.difficulties/P.drafts
    vm.runInContext('state.practiceDifficulty = "hard"; state.activeAIPractice.difficulties = null; state.activeAIPractice.drafts = null; renderAIPracticeView();', context);
    doc.querySelector('[data-set-difficulty="easy"]').click();
    doc.getElementById("submit-ai-btn").click();
    await flushPromises();
    doc.getElementById("next-ai-btn").click();
    // q2 error_correction with empty sentence/prompt
    doc.getElementById("submit-ai-btn").click();
    await flushPromises();
    doc.getElementById("next-ai-btn").click();
    // q3 translate_pt_en answered view
    doc.getElementById("submit-ai-btn").click();
    await flushPromises();
    // Summary view with easy difficulty + empty summary count select
    vm.runInContext('state.activeAIPractice.summary = { total: 1, correct_count: 1, score: 1, srs_added_count: 0, streak_days: 1, error_tags: [] }; state.practiceDifficulty = "easy"; renderAIPracticeView();', context);
    const scs = doc.getElementById("ai-practice-summary-count-select");
    scs.value = "";
    fire(scs, "change");
    const sds = doc.getElementById("ai-practice-summary-difficulty-select");
    sds.value = "hard";
    fire(sds, "change");
    // startAIPractice while on unrelated view (e.g., curriculum)
    vm.runInContext('state.view = "curriculum";', context);
    await vm.runInContext('startAIPractice(null, 5)', context);
    await flushPromises();

    // Lesson: openrouter extra-i1 + error_correction + non-mastered summary + retry
    await vm.runInContext('startLesson("missing_topic")', context);
    await flushPromises();
    doc.getElementById("extra-i1-btn").click();
    await flushPromises();
    assert.match(doc.body.textContent, /OpenRouter validado i\+1/);
    vm.runInContext('state.activeLesson.difficulties = null; state.activeLesson.drafts = null; renderLessonView();', context);
    doc.querySelector('[data-lesson-difficulty="easy"]').click();
    doc.getElementById("submit-ex-btn").click();
    await flushPromises();
    doc.getElementById("complete-lesson-btn").click();
    await flushPromises();
    assert.match(doc.body.textContent, /Revisão necessária/);
    doc.getElementById("lesson-retry-btn").click();
    await flushPromises();

    // Curriculum with custom status
    await vm.runInContext('navigate("curriculum")', context);
    await flushPromises();
    assert.match(doc.body.textContent, /custom_status/);

    // Vocabulary with >200 items, learning filter, unknown filter, asc->desc toggle
    vm.runInContext('state.vocabFilter = "learning"; state.vocabSortBy = "lemma"; state.vocabSortDir = "desc";', context);
    await vm.runInContext('navigate("vocabulary")', context);
    await flushPromises();
    assert.match(doc.body.textContent, /Exibindo 200 de 202/);
    doc.querySelector('[data-vocab-sort="lemma"]').click();
    await flushPromises();
    vm.runInContext('state.vocabFilter = "unknown"; renderVocabularyView();', context);
    assert.equal(doc.getElementById("vf-unknown").checked, true);

    // Diagnostic builder fallback when diagnosticBuilders entry is missing
    vm.runInContext('state.diagnosticQuestions = [{ id: "dx", type: "sentence_order", toefl_link: "G", prompt_pt: "P", tokens: ["a"] }]; state.diagnosticBuilders = {}; state.diagnosticResult = null; renderDiagnosticView();', context);
    assert.ok(doc.querySelector('[data-diag-zone="dx"]'));

    // Settings with gemini primary + secondary=none + saved empty keys + confirm=false on reset + openrouter/gemini test errors
    await vm.runInContext('navigate("settings")', context);
    await flushPromises();
    const prim = doc.getElementById("primary-provider-select");
    const sec = doc.getElementById("secondary-provider-select");
    prim.value = "gemini";
    sec.value = "gemini";
    fire(prim, "change");
    prim.value = "openrouter";
    sec.value = "openrouter";
    fire(prim, "change");
    // Radio switch to openrouter with empty model
    doc.getElementById("ai-model-input").value = "";
    doc.getElementById("prov-openrouter").checked = true;
    fire(doc.getElementById("prov-openrouter"), "change");
    // Radio switch back to gemini with empty model
    doc.getElementById("ai-model-input").value = "";
    doc.getElementById("prov-gemini").checked = true;
    fire(doc.getElementById("prov-gemini"), "change");
    // Valid key test with no message
    doc.getElementById("ai-model-input").value = "";
    doc.getElementById("test-key-btn").click();
    await flushPromises();
    assert.match(doc.getElementById("test-key-result").textContent, /Chave válida/);
    // Invalid key test without provider/model/status_code/message/detail
    const origFetch = win.fetch;
    context.fetch = win.fetch = async (url, opts) => {
      if (String(url) === "/api/settings/test") {
        return { ok: false, status: 400, json: async () => ({ valid: false, error: "Only error" }) };
      }
      return origFetch(url, opts);
    };
    doc.getElementById("test-key-btn").click();
    await flushPromises();
    assert.match(doc.getElementById("test-key-result").textContent, /Only error/);
    context.fetch = win.fetch = async (url, opts) => {
      if (String(url) === "/api/settings/test") {
        return { ok: false, status: 400, json: async () => ({ valid: false, provider: "gemini" }) };
      }
      return origFetch(url, opts);
    };
    doc.getElementById("test-key-btn").click();
    await flushPromises();
    assert.match(doc.getElementById("test-key-result").textContent, /Não foi possível validar a chave/);
    // Network error with empty message on gemini
    context.fetch = win.fetch = async (url, opts) => {
      if (String(url) === "/api/settings/test") {
        throw new Error("");
      }
      return origFetch(url, opts);
    };
    doc.getElementById("test-key-btn").click();
    await flushPromises();
    assert.match(doc.getElementById("test-key-result").textContent, /Erro de conexão ao validar a chave/);
    context.fetch = win.fetch = origFetch;
    // Submit settings with empty model + clear key + reset cancelled (confirm=false)
    doc.getElementById("ai-model-input").value = "";
    fire(doc.getElementById("settings-form"), "submit");
    await flushPromises();
    doc.getElementById("clear-key-btn").click();
    await flushPromises();
    doc.getElementById("reset-all-btn").click();
    await flushPromises();

    // Cover settings role="salva" (neither primary nor secondary)
    vm.runInContext(`
      state.settings = {
        ai_provider: "openrouter", primary_provider: "openrouter", secondary_provider: "none",
        ai_enabled: false, has_api_key: false,
        providers: { openrouter: { has_api_key: true, key_preview: "sk", model: "m" }, gemini: { has_api_key: true, key_preview: "AI", model: "gemini-2.5-flash" } }
      };
      renderSettingsView();
      document.getElementById("prov-gemini").checked = true;
      document.getElementById("prov-gemini").dispatchEvent(new window.Event("change", { bubbles: true }));
    `, context);
    assert.match(doc.getElementById("ai-key-label").textContent, /salva/);

    // Cover final 13 branches for 100% branch coverage
    vm.runInContext(`
      getActiveAIMethodInfo({ ai_enabled: true, primary_provider: "openrouter", secondary_provider: "gemini", providers: { openrouter: { has_api_key: true, model: "m" } } });
      renderInlineError(document.getElementById("toast"), { message: "", detail: "d" });
      showToast("", { isError: true, detail: "d" });
      hideToast();
      sortVocabItems([{ lemma: "", cefr: "A1" }, { lemma: "", cefr: "A1" }], "cefr", "asc");
      sortVocabItems([{ lemma: "", pt_meaning: "" }, { lemma: "", pt_meaning: "" }], "pt_meaning", "asc");
      const prevLd = state.lessonsData; state.lessonsData = null; renderTodayView(); state.lessonsData = prevLd;
      state.settings = {
        ai_provider: "gemini", primary_provider: "gemini", secondary_provider: "openrouter",
        ai_enabled: true, has_api_key: true,
        providers: { openrouter: { has_api_key: true, key_preview: "sk", model: "m" }, gemini: { has_api_key: true, key_preview: "AI", model: "gemini-2.5-flash" } }
      };
      renderSettingsView();
    `, context);
    // Clear key while activeProvider === "gemini" and while activeProvider === "openrouter"
    doc.getElementById("clear-key-btn").click();
    await flushPromises();
    vm.runInContext('renderSettingsView();', context);
    doc.getElementById("prov-openrouter").checked = true;
    fire(doc.getElementById("prov-openrouter"), "change");
    doc.getElementById("clear-key-btn").click();
    await flushPromises();
    // Lesson difficulty toggle back to hard
    await vm.runInContext('startLesson("missing_topic")', context);
    await flushPromises();
    doc.querySelector('[data-lesson-difficulty="hard"]').click();
    // Popover toggle known -> unknown and unknown -> known succeeding
    vm.runInContext('state.popoverTarget = { lemma: "book", isKnown: true }; state.view = "today";', context);
    doc.getElementById("pop-toggle-btn").click();
    await flushPromises();
    vm.runInContext('state.popoverTarget = { lemma: "reliable", isKnown: false }; state.view = "today";', context);
    doc.getElementById("pop-toggle-btn").click();
    await flushPromises();
    // startAIPractice with aiPracticeCount=0 and failing on today, curriculum, ai_practice (summary null & summary truthy)
    const origFetch2 = win.fetch;
    context.fetch = win.fetch = async (url, opts) => {
      if (String(url) === "/api/ai-practice/start") {
        return { ok: false, status: 500, json: async () => ({ error: "boom" }) };
      }
      return origFetch2(url, opts);
    };
    vm.runInContext('state.aiPracticeCount = 0; state.view = "today";', context);
    await vm.runInContext('startAIPractice(null, null)', context);
    await flushPromises();
    vm.runInContext('state.aiPracticeCount = 0; state.view = "curriculum";', context);
    await vm.runInContext('startAIPractice(null, null)', context);
    await flushPromises();
    vm.runInContext('state.view = "ai_practice"; state.activeAIPractice = { summary: null, questions: [{ id: "q1", type: "fill_blank", prompt_pt: "P", sentence: "S" }], currentIndex: 0, responses: {} };', context);
    await vm.runInContext('startAIPractice(null, 5)', context);
    await flushPromises();
    vm.runInContext('state.view = "ai_practice"; state.activeAIPractice = { summary: { total: 1, correct_count: 1, score: 1, srs_added_count: 0, streak_days: 1, error_tags: [] }, questions: [], responses: {}, meta: { provider: "openrouter", model: "m" } };', context);
    await vm.runInContext('startAIPractice(null, 5)', context);
    await flushPromises();
    context.fetch = win.fetch = origFetch2;

    // Boot error with empty message/detail/status
    const bootEmpty = mountApp({
      "GET /api/state": () => {
        throw new Error("");
      },
    });
    await flushPromises();
    assert.match(bootEmpty.doc.body.textContent, /Falha ao carregar o aplicativo/);
    timers.runAll();
  });

  it("imports JSON backup from settings and handles empty, invalid, cancelled, and failed imports", async () => {
    let confirmAnswer = false;
    let importResp = {
      ok: true,
      status: 200,
      json: { ok: true, summary: { topics_imported: 2, vocabulary_imported: 10, srs_cards_imported: 3 } },
    };
    const { doc, fire, fetchCalls } = mountApp(
      {
        "GET /api/settings": () => ({ ok: true, status: 200, json: makeAppState().settings }),
        "GET /api/settings/key": () => ({ ok: true, status: 200, json: { has_api_key: false, ai_provider: "openrouter", api_key: "" } }),
        "POST /api/import": () => importResp,
      },
      { confirm: () => confirmAnswer }
    );
    await flushPromises();
    doc.querySelector('[data-nav="settings"]').click();
    const importBtn = await waitForSelector(doc, "#import-btn");
    const fileInput = doc.getElementById("import-file-input");

    let fileClickCount = 0;
    fileInput.click = () => {
      fileClickCount += 1;
    };
    importBtn.click();
    assert.equal(fileClickCount, 1);

    const setMockFiles = (files) => {
      Object.defineProperty(fileInput, "files", { value: files, configurable: true });
    };

    // No file selected
    setMockFiles([]);
    fire(fileInput, "change");
    await flushPromises();
    assert.equal(fetchCalls.filter((c) => c.url === "/api/import").length, 0);

    // Invalid JSON file
    setMockFiles([{ text: async () => "{invalid-json" }]);
    fire(fileInput, "change");
    await flushPromises();
    assert.match(doc.getElementById("toast").textContent, /Arquivo JSON inválido/);

    // Cancelled by user confirmation
    confirmAnswer = false;
    setMockFiles([{ text: async () => JSON.stringify({ profile: { cefr_level: "B1" } }) }]);
    fire(fileInput, "change");
    await flushPromises();
    assert.equal(fetchCalls.filter((c) => c.url === "/api/import").length, 0);

    // Valid import succeeding
    confirmAnswer = true;
    setMockFiles([{ text: async () => JSON.stringify({ profile: { cefr_level: "B1" } }) }]);
    fire(fileInput, "change");
    await flushPromises();
    assert.equal(fetchCalls.filter((c) => c.url === "/api/import").length, 1);
    assert.match(doc.getElementById("toast").textContent, /Backup importado: 2 tópico/);

    // API error during import
    importResp = { ok: false, status: 400, json: { error: "Backup inválido" } };
    const refreshedInput = doc.getElementById("import-file-input");
    Object.defineProperty(refreshedInput, "files", {
      value: [{ text: async () => JSON.stringify({ foo: "bar" }) }],
      configurable: true,
    });
    fire(refreshedInput, "change");
    await flushPromises();
    assert.match(doc.getElementById("toast").textContent, /Backup inválido/);
  });

  it("renders recurring errors panel with empty state, items, review shortcut, and fallback branches", async () => {
    const { doc, context } = mountApp({
      "GET /api/errors/recurring": () => ({
        ok: true,
        status: 200,
        json: {
          total_errors: 5,
          items: [
            {
              tag: "he_she_it",
              label: "Concordância he/she/it",
              count: 3,
              lesson_count: 2,
              ai_count: 1,
              topic_id: "g02_present_simple_3rd",
              topic_title: "Present Simple",
              topic_unlocked: true,
            },
            {
              tag: "unknown_tag",
              label: "",
              count: 0,
              lesson_count: 0,
              ai_count: 0,
              topic_id: null,
              topic_title: null,
              topic_unlocked: false,
            },
          ],
        },
      }),
      "POST /api/lessons/g02_present_simple_3rd/start": () => ({
        ok: true,
        status: 200,
        json: {
          session_id: "ls_rev",
          topic: { id: "g02_present_simple_3rd", title: "Present Simple", toefl_link: "Email", explanation: "E", toefl_tip: "T" },
          recycled_labels: [],
          examples: [],
          exercises: [{ id: "e1", type: "fill_blank", prompt: "P", prompt_hard: "PH", sentence: "She ___." }],
        },
      }),
    });
    await flushPromises();

    const panel = doc.getElementById("recurring-errors-panel");
    assert.ok(panel);
    assert.match(panel.textContent, /Concordância he\/she\/it/);
    assert.match(panel.textContent, /unknown_tag/);
    assert.match(panel.textContent, /5 total/);
    assert.match(panel.textContent, /2 lição · 1 IA/);

    // Review button opens the mapped lesson
    doc.querySelector('[data-review-error-topic="g02_present_simple_3rd"]').click();
    await flushPromises();
    assert.match(doc.body.textContent, /Present Simple/);

    // Empty and null fallback branches
    vm.runInContext("state.recurringErrors = null; renderTodayView();", context);
    assert.match(doc.getElementById("recurring-errors-panel").textContent, /Nenhum erro recorrente/);
    vm.runInContext('state.recurringErrors = { total_errors: 0, items: "bad" }; renderTodayView();', context);
    assert.match(doc.getElementById("recurring-errors-panel").textContent, /Nenhum erro recorrente/);
  });

  it("displays and updates working models dropdown in settings and handles switching providers", async () => {
    const { doc, fire, context } = mountApp({
      "GET /api/settings": () => ({
        ok: true,
        status: 200,
        json: {
          ...makeAppState().settings,
          working_models: {
            openrouter: ["openai/gpt-4o-mini", "google/gemini-2.0-flash-001"],
            gemini: [],
          },
        },
      }),
      "GET /api/settings/key": () => ({
        ok: true,
        status: 200,
        json: { has_api_key: true, ai_provider: "openrouter", api_key: "sk-1" },
      }),
      "POST /api/settings/test": () => ({
        ok: true,
        status: 200,
        json: {
          valid: true,
          provider: "openrouter",
          model: "anthropic/claude-3.5-haiku",
          message: "OK",
          working_models: {
            openrouter: ["anthropic/claude-3.5-haiku", "openai/gpt-4o-mini", "google/gemini-2.0-flash-001"],
            gemini: [],
          },
        },
      }),
    });
    await flushPromises();
    doc.querySelector('[data-nav="settings"]').click();
    const arrowBtn = await waitForSelector(doc, "#model-dropdown-btn");
    const menu = doc.getElementById("working-models-menu");
    const modelInput = doc.getElementById("ai-model-input");

    assert.equal(arrowBtn.hidden, false);
    assert.equal(menu.hidden, true);
    assert.equal(arrowBtn.getAttribute("aria-expanded"), "false");

    // Clicking the right-side arrow opens and toggles closed the dropdown menu anchored inside the input box
    arrowBtn.click();
    assert.equal(menu.hidden, false);
    assert.equal(arrowBtn.getAttribute("aria-expanded"), "true");
    arrowBtn.click();
    assert.equal(menu.hidden, true);
    assert.equal(arrowBtn.getAttribute("aria-expanded"), "false");
    arrowBtn.click();
    assert.equal(menu.querySelectorAll("[data-model-option]").length, 2);

    // Selecting an option fills the input, closes menu, and clears test result
    menu.querySelector('[data-model-option="google/gemini-2.0-flash-001"]').click();
    assert.equal(modelInput.value, "google/gemini-2.0-flash-001");
    assert.equal(menu.hidden, true);
    assert.equal(arrowBtn.getAttribute("aria-expanded"), "false");

    // Pressing Escape or clicking outside closes an open menu
    arrowBtn.click();
    assert.equal(menu.hidden, false);
    doc.body.dispatchEvent(new doc.defaultView.Event("click", { bubbles: true }));
    assert.equal(menu.hidden, true);
    arrowBtn.click();
    assert.equal(menu.hidden, false);
    doc.dispatchEvent(new doc.defaultView.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    assert.equal(menu.hidden, true);

    // Switching to Gemini (empty working_models list) hides arrow button and menu
    doc.getElementById("prov-gemini").checked = true;
    fire(doc.getElementById("prov-gemini"), "change");
    assert.equal(arrowBtn.hidden, true);
    assert.equal(menu.hidden, true);

    // Switching back to OpenRouter restores arrow button; valid test updates menu immediately
    doc.getElementById("prov-openrouter").checked = true;
    fire(doc.getElementById("prov-openrouter"), "change");
    assert.equal(arrowBtn.hidden, false);
    modelInput.value = "anthropic/claude-3.5-haiku";
    doc.getElementById("test-key-btn").click();
    await flushPromises();
    assert.equal(menu.querySelectorAll("[data-model-option]").length, 3);
    assert.match(menu.textContent, /anthropic\/claude-3\.5-haiku/);

    // Cover state.settings null branch on valid test update
    vm.runInContext("state.settings = null;", context);
    doc.getElementById("test-key-btn").click();
    await flushPromises();
    assert.equal(menu.querySelectorAll("[data-model-option]").length, 3);

    // Cover non-array working_models fallback
    vm.runInContext(
      'state.settings = { ai_provider: "openrouter", primary_provider: "openrouter", secondary_provider: "none", working_models: { openrouter: null, gemini: null } }; renderSettingsView();',
      context
    );
    assert.equal(doc.getElementById("model-dropdown-btn").hidden, true);
  });

  it("shows hints on AI practice and pre-fills first 2 starter words in easy sentence_order mode", async () => {
    const { doc, context } = mountApp({
      "POST /api/ai-practice/start": () => ({
        ok: true,
        status: 200,
        json: {
          session_id: "ais_hint",
          mode: "smart_mix",
          topics: [],
          meta: { provider: "openrouter", model: "m" },
          questions: [
            {
              id: "aiq_ord",
              type: "sentence_order",
              prompt_pt: "Ordene:",
              prompt_hard_pt: "Ordene as palavras:",
              tokens: ["book.", "reads", "a", "She"],
              starter_tokens: ["She", "reads"],
            },
          ],
        },
      }),
      "POST /api/ai-practice/ais_hint/hint": () => ({
        ok: true,
        status: 200,
        json: { question_id: "aiq_ord", hint: "Comece com: She reads.", used_hint: true },
      }),
      "POST /api/ai-practice/ais_hint/answer": () => ({
        ok: true,
        status: 200,
        json: { is_correct: true, explanation: "OK", correct_answer: "She reads a book.", source: "openrouter" },
      }),
      "POST /api/lessons/g02_present_simple_3rd/start": () => ({
        ok: true,
        status: 200,
        json: {
          session_id: "ls_ord",
          topic: { id: "g02_present_simple_3rd", title: "T", toefl_link: "L", explanation: "E", toefl_tip: "Tip" },
          recycled_labels: [],
          examples: [],
          exercises: [
            {
              id: "ex_ord",
              type: "sentence_order",
              prompt: "Ordene:",
              prompt_hard: "Ordene as palavras:",
              tokens: ["daily.", "reads", "She"],
              starter_tokens: ["She", "reads"],
            },
          ],
        },
      }),
    });
    await flushPromises();

    // Default is HARD -> builder starts empty
    doc.getElementById("start-ai-practice-btn").click();
    await flushPromises();
    assert.equal(doc.querySelectorAll("[data-ai-remove]").length, 0);

    // Toggle to EASY -> auto-places first 2 starter words into builder zone!
    doc.querySelector('[data-set-difficulty="easy"]').click();
    const placedAI = [...doc.querySelectorAll("[data-ai-remove]")].map((el) => el.textContent);
    assert.deepEqual(placedAI, ["She", "reads"]);

    // Once switched to EASY, HARD stays disabled and starter words remain placed!
    const aiHardBtn = doc.querySelector('[data-set-difficulty="hard"]');
    assert.equal(aiHardBtn.disabled, true);
    // Even if forced via DOM (removing disabled), JS guard still refuses easy -> hard!
    aiHardBtn.removeAttribute("disabled");
    aiHardBtn.click();
    assert.deepEqual(
      [...doc.querySelectorAll("[data-ai-remove]")].map((el) => el.textContent),
      ["She", "reads"]
    );

    // Click Ver dica in AI practice -> displays hint box and disables button
    const aiHintBtn = doc.getElementById("hint-ai-btn");
    assert.ok(aiHintBtn);
    aiHintBtn.click();
    await flushPromises();
    assert.match(doc.querySelector(".hint-box").textContent, /Comece com: She reads/);
    assert.equal(doc.getElementById("hint-ai-btn").disabled, true);

    // Hint success with P.hints initially null (covers initialization branch)
    vm.runInContext("state.activeAIPractice.hints = null; renderAIPracticeView();", context);
    doc.getElementById("hint-ai-btn").click();
    await flushPromises();
    assert.match(doc.querySelector(".hint-box").textContent, /Comece com: She reads/);

    // Hint error branch + cross-realm helper check
    const origFetch = doc.defaultView.fetch;
    context.fetch = doc.defaultView.fetch = async (url, opts) => {
      if (String(url).endsWith("/hint")) {
        return { ok: false, status: 500, json: async () => ({ error: "Hint boom" }) };
      }
      return origFetch(url, opts);
    };
    vm.runInContext("state.activeAIPractice.hints = null; renderAIPracticeView();", context);
    doc.getElementById("hint-ai-btn").click();
    await flushPromises();
    assert.match(doc.getElementById("toast").textContent, /Hint boom/);
    context.fetch = doc.defaultView.fetch = origFetch;

    // Submit answer with hint displays hint note and sends used_hint=true
    vm.runInContext('state.activeAIPractice.hints = { aiq_ord: "Comece com: She reads." }; renderAIPracticeView();', context);
    let capturedAnswerBody = null;
    const prevFetch = doc.defaultView.fetch;
    context.fetch = doc.defaultView.fetch = async (url, opts) => {
      if (String(url).endsWith("/answer")) {
        capturedAnswerBody = JSON.parse(opts.body);
      }
      return prevFetch(url, opts);
    };
    doc.getElementById("submit-ai-btn").click();
    await flushPromises();
    context.fetch = doc.defaultView.fetch = prevFetch;
    assert.equal(capturedAnswerBody.used_hint, true);
    assert.equal(capturedAnswerBody.difficulty, "easy");
    assert.match(doc.querySelector(".feedback-box").textContent, /dica/i);

    // Lesson sentence_order: switching to EASY also pre-fills first 2 starter words
    doc.getElementById("exit-ai-btn").click();
    await flushPromises();
    doc.getElementById("start-next-btn").click();
    await flushPromises();
    assert.equal(doc.querySelectorAll("[data-builder-remove]").length, 0);
    doc.querySelector('[data-lesson-difficulty="easy"]').click();
    const placedLesson = [...doc.querySelectorAll("[data-builder-remove]")].map((el) => el.textContent);
    assert.deepEqual(placedLesson, ["She", "reads"]);
    const lessonHardBtn = doc.querySelector('[data-lesson-difficulty="hard"]');
    assert.equal(lessonHardBtn.disabled, true);
    // Even if forced via DOM (removing disabled), JS guard still refuses easy -> hard!
    lessonHardBtn.removeAttribute("disabled");
    lessonHardBtn.click();
    assert.deepEqual(
      [...doc.querySelectorAll("[data-builder-remove]")].map((el) => el.textContent),
      ["She", "reads"]
    );

    // Starting directly in EASY mode pre-fills starters on both AI practice and lessons
    vm.runInContext('state.practiceDifficulty = "easy";', context);
    await vm.runInContext('startAIPractice()', context);
    await flushPromises();
    assert.deepEqual(
      [...doc.querySelectorAll("[data-ai-remove]")].map((el) => el.textContent),
      ["She", "reads"]
    );
    await vm.runInContext('startLesson("g02_present_simple_3rd")', context);
    await flushPromises();
    assert.deepEqual(
      [...doc.querySelectorAll("[data-builder-remove]")].map((el) => el.textContent),
      ["She", "reads"]
    );

    // Advancing via next-ai-btn / next-ex-btn to an EASY sentence_order pre-fills starters
    vm.runInContext(`
      state.view = "ai_practice";
      state.activeAIPractice = {
        session_id: "ais_n",
        mode: "smart_mix",
        topics: [],
        meta: { provider: "openrouter", model: "m" },
        currentIndex: 0,
        difficulties: { q2: "easy" },
        hints: {},
        responses: { q1: { is_correct: true, explanation: "ok", correct_answer: "x", source: "openrouter", submitted: "x" } },
        questions: [
          { id: "q1", type: "fill_blank", prompt_pt: "P", sentence: "S" },
          { id: "q2", type: "sentence_order", prompt_pt: "Ordene:", tokens: ["daily.", "reads", "She"], starter_tokens: ["She", "reads"] }
        ]
      };
      renderAIPracticeView();
    `, context);
    doc.getElementById("next-ai-btn").click();
    assert.deepEqual(
      [...doc.querySelectorAll("[data-ai-remove]")].map((el) => el.textContent),
      ["She", "reads"]
    );

    vm.runInContext(`
      state.view = "lesson";
      state.activeLesson = {
        session_id: "ls_n",
        topic: { id: "g02", title: "T", toefl_link: "L", explanation: "E", toefl_tip: "Tip" },
        recycled_labels: [],
        examples: [],
        currentIndex: 0,
        difficulties: { e2: "easy" },
        hints: {},
        responses: { e1: { is_correct: true, used_hint: false, explanation: "ok", correct_answer: "x", submitted: "x" } },
        exercises: [
          { id: "e1", type: "fill_blank", prompt: "P", sentence: "S" },
          { id: "e2", type: "sentence_order", prompt: "Ordene:", tokens: ["daily.", "reads", "She"], starter_tokens: ["She", "reads"] }
        ]
      };
      renderLessonView();
    `, context);
    doc.getElementById("next-ex-btn").click();
    assert.deepEqual(
      [...doc.querySelectorAll("[data-builder-remove]")].map((el) => el.textContent),
      ["She", "reads"]
    );

    // Helper direct branch coverage for buildStarterSelection
    const caseInsensitive = vm.runInContext('buildStarterSelection(["she", "reads"], ["She", "missing"])', context);
    assert.equal(caseInsensitive.length, 1);
    assert.equal(vm.runInContext('buildStarterSelection(null, null)', context).length, 0);
  });

  it("renders logs tab with filtering, Ver mais modal, refresh, and clear actions", async () => {
    let logsData = {
      counts: { total: 2, error: 1, warning: 1, info: 0 },
      items: [
        {
          id: 2,
          level: "warning",
          source: "ai_practice_grade",
          message: "IA indisponível — correção determinística usada.",
          detail: "openrouter: HTTP 429 " + "UPSTREAM_DETAIL ".repeat(12),
          created_at: "2026-12-29T19:40:00+00:00",
        },
        {
          id: 1,
          level: "error",
          source: "settings_test",
          message: "Falha na validação da chave.",
          detail: "",
          created_at: "2026-12-29T19:30:00+00:00",
        },
      ],
    };
    let confirmOk = true;
    const { doc, fire, context } = mountApp(
      {
        "GET /api/logs": () => ({ ok: true, status: 200, json: logsData }),
        "POST /api/logs/clear": () => {
          logsData = { counts: { total: 0, error: 0, warning: 0, info: 0 }, items: [] };
          return { ok: true, status: 200, json: { ok: true, deleted: 2 } };
        },
      },
      { confirm: () => confirmOk }
    );
    await flushPromises();

    // Navigate to Logs tab
    const navLink = doc.querySelector('[data-nav="logs"]');
    assert.ok(navLink);
    navLink.click();
    const listEl = await waitForSelector(doc, "#logs-list");
    assert.match(listEl.textContent, /IA indisponível/);
    assert.match(listEl.textContent, /Falha na validação da chave/);

    // Filter radio changes reload logs (error, warning, info)
    doc.getElementById("lf-error").checked = true;
    fire(doc.getElementById("lf-error"), "change");
    await flushPromises();
    doc.getElementById("lf-info").checked = true;
    fire(doc.getElementById("lf-info"), "change");
    await flushPromises();
    doc.getElementById("lf-warning").checked = true;
    fire(doc.getElementById("lf-warning"), "change");
    await flushPromises();

    // Clicking Ver mais opens the modal with full technical detail
    const moreBtn = doc.querySelector("#logs-list .error-show-more-btn");
    assert.ok(moreBtn);
    moreBtn.click();
    assert.equal(doc.getElementById("error-modal-backdrop").hidden, false);
    assert.match(doc.getElementById("error-modal-body").textContent, /UPSTREAM_DETAIL/);
    doc.getElementById("error-modal-ok").click();

    // Cover fallback branches for loadLogs / renderLogsView / missing modal entry / cancelled clear
    logsData = { items: null, counts: null };
    doc.getElementById("refresh-logs-btn").click();
    await flushPromises();
    vm.runInContext(
      'state.logsCounts = null; state.logsItems = null; renderLogsView();',
      context
    );
    vm.runInContext(
      'state.logsCounts = { total: 1, error: 0, warning: 0, info: 1 }; state.logsItems = [{ id: 9, level: "", source: "", message: "", detail: "d", created_at: "" }]; renderLogsView();',
      context
    );
    doc.querySelector("#logs-list .error-show-more-btn").click();
    doc.getElementById("error-modal-ok").click();
    vm.runInContext(
      'state.logsItems = [{ id: 10, level: "custom", source: "s", message: "m", detail: "d", created_at: "" }]; renderLogsView();',
      context
    );
    const customBtn = doc.querySelector("#logs-list .error-show-more-btn");
    customBtn.setAttribute("data-log-detail-idx", "99");
    customBtn.click();
    confirmOk = false;
    doc.getElementById("clear-logs-btn").click();
    await flushPromises();
    confirmOk = true;

    // Clear logs with confirmation
    doc.getElementById("clear-logs-btn").click();
    await flushPromises();
    assert.match(doc.body.textContent, /Nenhum log registrado/);
  });

  it("shows pending AI review UI with Logs link and retry button on translate_pt_en fallback", async () => {
    let attempt = 0;
    const { doc } = mountApp({
      "POST /api/ai-practice/start": () => ({
        ok: true,
        status: 200,
        json: {
          session_id: "ais_tr",
          mode: "smart_mix",
          topics: [],
          meta: { provider: "openrouter", model: "m" },
          questions: [
            {
              id: "q_tr",
              type: "translate_pt_en",
              prompt_pt: "Traduza:",
              prompt_hard_pt: "Traduza para o inglês:",
              sentence_pt: "Nós estamos na faculdade.",
            },
          ],
        },
      }),
      "POST /api/ai-practice/ais_tr/answer": () => {
        attempt += 1;
        if (attempt === 1) {
          return {
            ok: true,
            status: 200,
            json: {
              is_correct: null,
              needs_ai_review: true,
              explanation: "IA indisponível no momento.",
              correct_answer: "We are at college.",
              b2_rewrite: "We are at college.",
              source: "deterministic_fallback",
              added_to_srs: false,
            },
          };
        }
        if (attempt === 2) {
          return { ok: false, status: 502, json: { error: "Retry failed" } };
        }
        return {
          ok: true,
          status: 200,
          json: {
            is_correct: true,
            explanation: "Tradução correta e natural.",
            correct_answer: "We are at the university.",
            b2_rewrite: "We are currently attending university.",
            source: "openrouter",
            added_to_srs: false,
          },
        };
      },
      "GET /api/logs": () => ({
        ok: true,
        status: 200,
        json: { counts: { total: 0, error: 0, warning: 0, info: 0 }, items: [] },
      }),
    });
    await flushPromises();

    doc.getElementById("start-ai-practice-btn").click();
    await flushPromises();
    doc.getElementById("ai-answer-input").value = "We are at the university";
    doc.getElementById("submit-ai-btn").click();
    await flushPromises();

    const box = doc.querySelector(".feedback-box");
    assert.ok(box.classList.contains("is-pending"));
    assert.match(box.textContent, /IA indisponível/i);
    assert.ok(doc.querySelector("[data-open-logs]"));
    const retryBtn = doc.getElementById("retry-ai-grade-btn");
    assert.ok(retryBtn);

    // Retry failing shows error toast and restores button
    retryBtn.click();
    await flushPromises();
    assert.match(doc.getElementById("toast").textContent, /Retry failed/);
    assert.equal(doc.getElementById("retry-ai-grade-btn").disabled, false);

    // Retry grading with AI succeeds and shows green correct feedback!
    doc.getElementById("retry-ai-grade-btn").click();
    await flushPromises();
    assert.ok(doc.querySelector(".feedback-box").classList.contains("is-correct"));
    assert.match(doc.querySelector(".feedback-box").textContent, /Tradução correta/);

    // Cover "(em branco)" branch on retry
    doc.getElementById("ai-answer-input")?.remove?.();
    const { doc: doc2, context: ctx2 } = mountApp({
      "POST /api/ai-practice/start": () => ({
        ok: true,
        status: 200,
        json: {
          session_id: "ais_b",
          mode: "smart_mix",
          topics: [],
          meta: { provider: "openrouter", model: "m" },
          questions: [{ id: "qb", type: "translate_pt_en", prompt_pt: "P", sentence_pt: "S" }],
        },
      }),
      "POST /api/ai-practice/ais_b/answer": () => ({
        ok: true,
        status: 200,
        json: { is_correct: null, needs_ai_review: true, explanation: "e", correct_answer: "a", source: "deterministic_fallback" },
      }),
    });
    await flushPromises();
    doc2.getElementById("start-ai-practice-btn").click();
    await flushPromises();
    doc2.getElementById("submit-ai-btn").click();
    await flushPromises();
    doc2.getElementById("retry-ai-grade-btn").click();
    await flushPromises();
    assert.ok(ctx2);
  });
});

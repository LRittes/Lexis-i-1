/* Lexis i+1 SPA: zero dependencies, progressive TOEFL iBT 2026 trainer */

const state = {
  view: "today",
  appState: null,
  lessonsData: null,
  dueReviews: [],
  reviewIndex: 0,
  reviewRevealed: false,
  diagnosticQuestions: [],
  diagnosticAnswers: {},
  diagnosticBuilders: {},
  diagnosticResult: null,
  activeLesson: null, // { session_id, topic, recycled_labels, examples, exercises, currentIndex, answers, hints, remedialAdded, summary }
  activeAIPractice: null, // { session_id, mode, topics, meta, questions, currentIndex, responses, summary }
  aiPracticeTopicFilter: "",
  aiPracticeLoading: false,
  builderSelected: [],
  extraExample: null,
  vocabFilter: "all",
  vocabQuery: "",
  vocabSortBy: "lemma",
  vocabSortDir: "asc",
  vocabItems: [],
  settings: null,
  savedKeys: { openrouter: "", gemini: "" },
  popoverTarget: null,
};

const rootEl = document.getElementById("app-root");
const metaLevelEl = document.getElementById("meta-level");
const metaKnownEl = document.getElementById("meta-known");
const popoverEl = document.getElementById("word-popover");
const toastEl = document.getElementById("toast");

let toastTimer = null;

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function showToast(message) {
  toastEl.textContent = message;
  toastEl.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toastEl.hidden = true;
  }, 2400);
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `Erro HTTP ${res.status}`);
  }
  return data;
}

function updateHeaderMeta() {
  if (!state.appState) return;
  metaLevelEl.textContent = state.appState.profile.cefr_level;
  metaKnownEl.textContent = `${state.appState.vocab_counts.known} palavras`;
  document.querySelectorAll(".nav-link").forEach((link) => {
    const target = link.getAttribute("data-nav");
    link.classList.toggle(
      "is-active",
      target === state.view || ((state.view === "lesson" || state.view === "ai_practice") && target === "today")
    );
  });
}

function renderAnnotatedTokens(analysis, sentenceId = "") {
  if (!analysis || !Array.isArray(analysis.tokens)) {
    return esc(typeof analysis === "string" ? analysis : "");
  }
  return analysis.tokens
    .map((tok) => {
      if (!tok.is_word) return esc(tok.text);
      const classes = ["word-token"];
      if (tok.is_i_plus_1) {
        classes.push("is-plus-one");
      } else if (!tok.is_known && !tok.is_proper_noun) {
        classes.push("is-unknown");
      }
      const lemma = tok.lemma || tok.text.toLowerCase();
      const status = tok.is_known ? "known" : "unknown";
      return `<span class="${classes.join(" ")}" data-word-lemma="${esc(lemma)}" data-word-surface="${esc(tok.text)}" data-word-meaning="${esc(tok.pt_meaning || "")}" data-word-status="${status}" data-proper="${tok.is_proper_noun ? "1" : "0"}" data-sentence-id="${esc(sentenceId)}" role="button" tabindex="0">${esc(tok.text)}</span>`;
    })
    .join("");
}

function closePopover() {
  popoverEl.hidden = true;
  state.popoverTarget = null;
}

function openPopoverForToken(el) {
  const lemma = el.getAttribute("data-word-lemma");
  if (!lemma) return;
  const meaning = el.getAttribute("data-word-meaning") || "Sem tradução cadastrada.";
  const isKnown = el.getAttribute("data-word-status") === "known";
  const isProper = el.getAttribute("data-proper") === "1";

  state.popoverTarget = { lemma, isKnown, meaning };
  document.getElementById("pop-lemma").textContent = lemma;
  document.getElementById("pop-meaning").textContent = meaning;
  document.getElementById("pop-status").textContent = isProper
    ? "Nome próprio (ignorado no cálculo i+1)."
    : isKnown
    ? "Status atual: conhecida"
    : "Status atual: desconhecida (+1)";

  const toggleBtn = document.getElementById("pop-toggle-btn");
  if (isProper) {
    toggleBtn.hidden = true;
  } else {
    toggleBtn.hidden = false;
    toggleBtn.textContent = isKnown ? "Marcar como não sei" : "Marcar como conhecida";
  }

  popoverEl.hidden = false;
  const rect = el.getBoundingClientRect();
  const popWidth = 260;
  let left = rect.left + rect.width / 2 - popWidth / 2;
  left = Math.max(12, Math.min(left, window.innerWidth - popWidth - 12));
  let top = rect.bottom + 8;
  if (top + 165 > window.innerHeight) {
    top = Math.max(12, rect.top - 155);
  }
  popoverEl.style.left = `${left}px`;
  popoverEl.style.top = `${top}px`;
}

async function reannotateActiveLessonSentences() {
  if (!state.activeLesson) return;
  const updated = [];
  for (const ex of state.activeLesson.examples) {
    const res = await api("/api/analyze-sentence", {
      method: "POST",
      body: JSON.stringify({ sentence: ex.text }),
    });
    updated.push(res);
  }
  state.activeLesson.examples = updated;

  if (state.extraExample) {
    const extraRes = await api("/api/analyze-sentence", {
      method: "POST",
      body: JSON.stringify({ sentence: state.extraExample.sentence }),
    });
    state.extraExample.analysis = extraRes;
  }
}

document.getElementById("pop-close").addEventListener("click", closePopover);
document.getElementById("pop-toggle-btn").addEventListener("click", async () => {
  if (!state.popoverTarget) return;
  const nextStatus = state.popoverTarget.isKnown ? "unknown" : "known";
  const lemma = state.popoverTarget.lemma;
  try {
    await api("/api/vocabulary/toggle", {
      method: "POST",
      body: JSON.stringify({ lemma, status: nextStatus }),
    });
    closePopover();
    state.appState = await api("/api/state");
    updateHeaderMeta();
    if (state.view === "lesson" && state.activeLesson) {
      await reannotateActiveLessonSentences();
      renderLessonView();
    } else if (state.view === "ai_practice" && state.activeAIPractice) {
      for (const q of state.activeAIPractice.questions) {
        if (q.tokens_analysis && q.sentence) {
          q.tokens_analysis = await api("/api/analyze-sentence", {
            method: "POST",
            body: JSON.stringify({ sentence: q.sentence }),
          });
        }
      }
      renderAIPracticeView();
    } else if (state.view === "vocabulary") {
      await loadVocabulary();
    }
    showToast(`"${lemma}" marcada como ${nextStatus === "known" ? "conhecida" : "não sei"}.`);
  } catch (err) {
    showToast(err.message);
  }
});

document.addEventListener("click", (ev) => {
  const token = ev.target.closest(".word-token");
  if (token) {
    ev.stopPropagation();
    openPopoverForToken(token);
    return;
  }
  if (!ev.target.closest("#word-popover")) {
    closePopover();
  }
});

document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape") closePopover();
  if (ev.key === "Enter" && ev.target.classList && ev.target.classList.contains("word-token")) {
    openPopoverForToken(ev.target);
  }
});

// ---------------- Data loaders ----------------
async function refreshCoreState() {
  state.appState = await api("/api/state");
  updateHeaderMeta();
}

async function navigate(view) {
  closePopover();
  state.view = view;
  updateHeaderMeta();

  if (view === "diagnostic") {
    const data = await api("/api/diagnostic");
    state.diagnosticQuestions = data.questions;
    state.diagnosticResult = null;
    state.diagnosticAnswers = {};
    state.diagnosticBuilders = {};
    state.diagnosticQuestions.forEach((q) => {
      if (q.type === "sentence_order") state.diagnosticBuilders[q.id] = [];
    });
    renderDiagnosticView();
    return;
  }

  if (view === "today") {
    await refreshCoreState();
    const [lessons, due] = await Promise.all([api("/api/lessons"), api("/api/reviews/due")]);
    state.lessonsData = lessons;
    state.dueReviews = due.cards;
    state.reviewIndex = 0;
    state.reviewRevealed = false;
    renderTodayView();
    return;
  }

  if (view === "curriculum") {
    await refreshCoreState();
    state.lessonsData = await api("/api/lessons");
    renderCurriculumView();
    return;
  }

  if (view === "vocabulary") {
    await refreshCoreState();
    await loadVocabulary();
    return;
  }

  if (view === "settings") {
    await refreshCoreState();
    const [settingsData, orKeyData, gemKeyData] = await Promise.all([
      api("/api/settings"),
      api("/api/settings/key?provider=openrouter"),
      api("/api/settings/key?provider=gemini"),
    ]);
    state.settings = settingsData;
    state.savedKeys = {
      openrouter: orKeyData.api_key || "",
      gemini: gemKeyData.api_key || "",
    };
    renderSettingsView();
  }
}

async function loadVocabulary() {
  const params = new URLSearchParams();
  if (state.vocabFilter !== "all") params.set("status", state.vocabFilter);
  if (state.vocabQuery.trim()) params.set("q", state.vocabQuery.trim());
  params.set("sort_by", state.vocabSortBy);
  params.set("sort_dir", state.vocabSortDir);
  const data = await api(`/api/vocabulary?${params.toString()}`);
  state.vocabItems = data.items;
  if (state.appState) {
    state.appState.vocab_counts = data.counts;
    updateHeaderMeta();
  }
  renderVocabularyView();
}

const CEFR_RANK = {
  A1: 10,
  "A2-": 19,
  A2: 20,
  "A2+": 21,
  "B1-": 29,
  B1: 30,
  "B1+": 31,
  "B2-": 39,
  B2: 40,
  "B2+": 41,
  C1: 50,
  C2: 60,
};

function sortVocabItems(items, sortBy, sortDir) {
  const mult = sortDir === "desc" ? -1 : 1;
  return [...items].sort((a, b) => {
    if (sortBy === "cefr") {
      const ra = CEFR_RANK[String(a.cefr || "").toUpperCase()] ?? 99;
      const rb = CEFR_RANK[String(b.cefr || "").toUpperCase()] ?? 99;
      if (ra !== rb) return (ra - rb) * mult;
      return String(a.lemma || "").localeCompare(String(b.lemma || ""), "pt-BR", { sensitivity: "base" });
    }
    const va = String(a[sortBy] || "");
    const vb = String(b[sortBy] || "");
    const cmp = va.localeCompare(vb, "pt-BR", { sensitivity: "base" });
    if (cmp !== 0) return cmp * mult;
    return String(a.lemma || "").localeCompare(String(b.lemma || ""), "pt-BR", { sensitivity: "base" });
  });
}

async function startLesson(topicId) {
  closePopover();
  try {
    const data = await api(`/api/lessons/${topicId}/start`, { method: "POST" });
    state.activeLesson = {
      ...data,
      currentIndex: 0,
      responses: {},
      hints: {},
      summary: null,
    };
    state.builderSelected = [];
    state.extraExample = null;
    state.view = "lesson";
    updateHeaderMeta();
    renderLessonView();
  } catch (err) {
    showToast(err.message);
  }
}

// ---------------- Views ----------------
function renderDiagnosticView() {
  if (state.diagnosticResult) {
    const res = state.diagnosticResult;
    const rows = res.feedback
      .map(
        (item, idx) => `
      <div class="diagnostic-item">
        <div class="row-between">
          <h3>Questão ${idx + 1} (${esc(item.toefl_link)})</h3>
          <span class="status-text ${item.is_correct ? "mastered" : "locked"}" style="${item.is_correct ? "" : "color: var(--err-ink);"}">${item.is_correct ? "Correta" : "Incorreta"}</span>
        </div>
        <p class="small muted">Sua resposta: ${esc(item.user_answer || "(em branco)")} | Correta: <strong>${esc(item.correct_answer)}</strong></p>
        <p class="small">${esc(item.explanation_pt)}</p>
      </div>`
      )
      .join("");

    rootEl.innerHTML = `
      <div class="page-header">
        <h1>Diagnóstico concluído</h1>
        <p class="muted">Pontuação: <strong class="tabular">${res.score}/${res.total}</strong>. Nível inicial calibrado: <strong>${esc(res.cefr_level)}</strong>.</p>
      </div>
      <section class="panel">
        ${rows}
        <div class="action-row">
          <button type="button" class="btn-primary" id="diag-continue-btn">Ir para o plano de hoje</button>
        </div>
      </section>`;
    document.getElementById("diag-continue-btn").addEventListener("click", () => navigate("today"));
    return;
  }

  const itemsHtml = state.diagnosticQuestions
    .map((q, idx) => {
      let inputHtml = "";
      if (q.type === "sentence_order") {
        const chosen = state.diagnosticBuilders[q.id] || [];
        const chosenIdxSet = new Set(chosen.map((c) => c.idx));
        inputHtml = `
          <div class="builder-zone" data-diag-zone="${esc(q.id)}">
            ${chosen.length === 0 ? '<span class="small muted">Clique nos blocos abaixo na ordem correta.</span>' : chosen.map((c, pos) => `<button type="button" class="token-chip" data-diag-remove="${esc(q.id)}" data-pos="${pos}">${esc(c.text)}</button>`).join("")}
          </div>
          <div class="builder-bank">
            ${q.tokens.map((t, ti) => `<button type="button" class="token-chip" data-diag-pick="${esc(q.id)}" data-token-idx="${ti}" data-token-text="${esc(t)}" ${chosenIdxSet.has(ti) ? "disabled" : ""}>${esc(t)}</button>`).join("")}
          </div>`;
      } else if (q.type === "complete_word") {
        inputHtml = `
          <div class="spelling-row">
            <span class="spelling-prefix">${esc(q.prefix)}</span>
            <input type="text" class="spelling-input" data-diag-input="${esc(q.id)}" value="${esc(state.diagnosticAnswers[q.id] || "")}" placeholder="complete a palavra">
          </div>`;
      } else {
        inputHtml = `<input type="text" data-diag-input="${esc(q.id)}" value="${esc(state.diagnosticAnswers[q.id] || "")}" placeholder="Digite sua resposta em inglês">`;
      }

      return `
        <div class="diagnostic-item">
          <div class="row-between">
            <h3>Questão ${idx + 1}</h3>
            <span class="small muted">${esc(q.toefl_link)}</span>
          </div>
          <p>${esc(q.prompt_pt)}</p>
          ${q.type !== "sentence_order" ? `<p class="i1-sentence" style="border:0; padding-top:0;">${esc(q.sentence)}</p>` : ""}
          ${inputHtml}
        </div>`;
    })
    .join("");

  rootEl.innerHTML = `
    <div class="page-header">
      <h1>Teste diagnóstico rápido</h1>
      <p class="muted">Cinco questões curtas para calibrar seu ponto de partida na Fase 1 (A2 para B2, foco TOEFL iBT 2026).</p>
    </div>
    <section class="panel">
      <form id="diagnostic-form">
        ${itemsHtml}
        <div class="action-row">
          <button type="submit" class="btn-primary">Corrigir diagnóstico</button>
        </div>
      </form>
    </section>`;

  rootEl.querySelectorAll("[data-diag-input]").forEach((inp) => {
    inp.addEventListener("input", () => {
      state.diagnosticAnswers[inp.getAttribute("data-diag-input")] = inp.value;
    });
  });

  rootEl.querySelectorAll("[data-diag-pick]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const qid = btn.getAttribute("data-diag-pick");
      const ti = Number(btn.getAttribute("data-token-idx"));
      const txt = btn.getAttribute("data-token-text");
      state.diagnosticBuilders[qid].push({ idx: ti, text: txt });
      state.diagnosticAnswers[qid] = state.diagnosticBuilders[qid].map((c) => c.text).join(" ");
      renderDiagnosticView();
    });
  });

  rootEl.querySelectorAll("[data-diag-remove]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const qid = btn.getAttribute("data-diag-remove");
      const pos = Number(btn.getAttribute("data-pos"));
      state.diagnosticBuilders[qid].splice(pos, 1);
      state.diagnosticAnswers[qid] = state.diagnosticBuilders[qid].map((c) => c.text).join(" ");
      renderDiagnosticView();
    });
  });

  document.getElementById("diagnostic-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      const result = await api("/api/diagnostic/submit", {
        method: "POST",
        body: JSON.stringify({ answers: state.diagnosticAnswers }),
      });
      state.diagnosticResult = result;
      await refreshCoreState();
      renderDiagnosticView();
    } catch (err) {
      showToast(err.message);
    }
  });
}

function renderTodayView() {
  const s = state.appState;
  const pct = s.total_topics_count > 0 ? Math.round((s.mastered_topics_count / s.total_topics_count) * 100) : 0;
  const nextTopic = state.lessonsData?.phase_1?.find((t) => t.id === s.next_topic_id);
  const newWordList = nextTopic?.new_vocab?.map((v) => `${v.lemma} (${v.pt_meaning})`).join(", ") || "";

  let reviewHtml = "";
  if (state.dueReviews.length > 0 && state.reviewIndex < state.dueReviews.length) {
    const card = state.dueReviews[state.reviewIndex];
    reviewHtml = `
      <section class="panel" id="review-panel">
        <div class="row-between">
          <h2>Revisão espaçada do dia</h2>
          <span class="small muted tabular">${state.reviewIndex + 1} de ${state.dueReviews.length}</span>
        </div>
        <p class="i1-sentence" style="border:0; padding-bottom:0.25rem;">${esc(card.prompt)}</p>
        ${card.context_sentence ? `<p class="small muted">${esc(card.context_sentence)}</p>` : ""}
        ${
          state.reviewRevealed
            ? `<div class="review-answer-area">
                 <p><strong>${esc(card.answer)}</strong></p>
                 <div class="action-row">
                   <button type="button" class="btn-primary btn-compact" data-review-grade="1">Lembrei corretamente</button>
                   <button type="button" class="btn-secondary btn-compact" data-review-grade="0">Errei, revisar amanhã</button>
                 </div>
               </div>`
            : `<div class="action-row">
                 <button type="button" class="btn-secondary" id="reveal-review-btn">Mostrar resposta</button>
               </div>`
        }
      </section>`;
  } else {
    reviewHtml = `
      <section class="panel">
        <h2>Revisão espaçada</h2>
        <p class="muted">Nenhuma revisão pendente para hoje. Novos cartões são criados conforme você domina tópicos.</p>
      </section>`;
  }

  const aiReady = Boolean(s.settings?.ai_enabled && s.settings?.has_api_key);
  const availableTopics = (state.lessonsData?.phase_1 || []).filter((t) => t.status !== "locked");
  const topicOptionsHtml = availableTopics
    .map(
      (t) =>
        `<option value="${esc(t.id)}" ${state.aiPracticeTopicFilter === t.id ? "selected" : ""}>${t.order}. ${esc(t.title)}</option>`
    )
    .join("");

  const aiPracticeCardHtml = `
    <section class="panel" id="ai-practice-panel">
      <h2>Prática com IA (10 questões)</h2>
      <p class="small muted">Gera 10 questões inéditas e validadas no motor i+1 (completar, traduzir PT para EN, corrigir frase, ordenar frase e ortografia). Toda correção vem da IA e seus erros entram na revisão espaçada.</p>
      ${
        aiReady
          ? `<div class="settings-field" style="margin-top:0.75rem; margin-bottom:0.5rem;">
               <label for="ai-practice-topic-select">Foco das questões</label>
               <select id="ai-practice-topic-select">
                 <option value="" ${!state.aiPracticeTopicFilter ? "selected" : ""}>Mix inteligente (tópicos dominados + atual + erros recentes)</option>
                 ${topicOptionsHtml}
               </select>
             </div>
             <div class="action-row">
               <button type="button" class="btn-primary" id="start-ai-practice-btn" ${state.aiPracticeLoading ? "disabled" : ""}>
                 ${state.aiPracticeLoading ? "Gerando e validando 10 questões i+1..." : "Praticar com IA (10 questões)"}
               </button>
             </div>`
          : `<p class="small muted" style="margin-top:0.5rem;">Ative o modo híbrido e salve sua chave da OpenRouter ou Gemini em Configurações para liberar esta prática.</p>
             <div class="action-row">
               <button type="button" class="btn-secondary btn-compact" id="goto-settings-ai-btn">Abrir Configurações</button>
             </div>`
      }
    </section>`;

  rootEl.innerHTML = `
    <div class="page-header">
      <h1>Prática diária</h1>
      <p class="muted">Nível ${esc(s.profile.cefr_level)}. Modo atual: ${s.language_mode === "bilingual_en_primary" ? "bilíngue (inglês predominante)" : "explicações em português com exemplos em inglês"}.</p>
    </div>

    <div class="split-grid">
      <div>
        <section class="panel">
          <h2>Próxima lição recomendada</h2>
          <p><strong>${esc(s.next_topic_title)}</strong></p>
          <p class="small muted">Conexão TOEFL 2026: ${esc(s.next_topic_toefl)}.</p>
          ${newWordList ? `<p class="small muted">Palavra nova (+1): ${esc(newWordList)}.</p>` : ""}
          <p class="small muted">Critério de conclusão: pelo menos 80% de acertos sem uso de dica.</p>
          <div class="action-row">
            <button type="button" class="btn-primary" id="start-next-btn">Iniciar lição</button>
          </div>
        </section>
        ${aiPracticeCardHtml}
        ${reviewHtml}
      </div>

      <div>
        <section class="panel">
          <h2>Progresso da Fase 1</h2>
          <div class="progress-track" aria-label="Progresso na Fase 1">
            <div class="progress-fill" style="width:${pct}%"></div>
          </div>
          <div class="stat-line">
            <span class="muted">Tópicos dominados</span>
            <strong class="tabular">${s.mastered_topics_count} / ${s.total_topics_count}</strong>
          </div>
          <div class="stat-line">
            <span class="muted">Palavras conhecidas (i)</span>
            <strong class="tabular">${s.vocab_counts.known}</strong>
          </div>
          <div class="stat-line">
            <span class="muted">Em aprendizado / não sei</span>
            <strong class="tabular">${s.vocab_counts.learning + s.vocab_counts.unknown}</strong>
          </div>
          <div class="stat-line">
            <span class="muted">Sequência de estudo</span>
            <strong class="tabular">${s.profile.streak_days} dia(s)</strong>
          </div>
        </section>

        <section class="panel">
          <h2>Testar frase no motor i+1</h2>
          <p class="small muted">Cole uma frase em inglês para conferir se ela respeita o limite de no máximo 1 palavra desconhecida.</p>
          <input type="text" id="quick-analyze-input" placeholder="Ex.: She reads a reliable book.">
          <div class="action-row">
            <button type="button" class="btn-secondary btn-compact" id="quick-analyze-btn">Analisar frase</button>
          </div>
          <div id="quick-analyze-out"></div>
        </section>
      </div>
    </div>`;

  document.getElementById("start-next-btn").addEventListener("click", () => startLesson(s.next_topic_id));

  const topicSelect = document.getElementById("ai-practice-topic-select");
  if (topicSelect) {
    topicSelect.addEventListener("change", () => {
      state.aiPracticeTopicFilter = topicSelect.value;
    });
  }

  const startAIBtn = document.getElementById("start-ai-practice-btn");
  if (startAIBtn) {
    startAIBtn.addEventListener("click", () => startAIPractice(state.aiPracticeTopicFilter || null));
  }

  const gotoSettingsBtn = document.getElementById("goto-settings-ai-btn");
  if (gotoSettingsBtn) {
    gotoSettingsBtn.addEventListener("click", () => navigate("settings"));
  }

  const revealBtn = document.getElementById("reveal-review-btn");
  if (revealBtn) {
    revealBtn.addEventListener("click", () => {
      state.reviewRevealed = true;
      renderTodayView();
    });
  }

  rootEl.querySelectorAll("[data-review-grade]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const card = state.dueReviews[state.reviewIndex];
      const isCorrect = btn.getAttribute("data-review-grade") === "1";
      await api("/api/reviews/answer", {
        method: "POST",
        body: JSON.stringify({ item_key: card.item_key, is_correct: isCorrect }),
      });
      state.reviewIndex += 1;
      state.reviewRevealed = false;
      await refreshCoreState();
      renderTodayView();
    });
  });

  document.getElementById("quick-analyze-btn").addEventListener("click", async () => {
    const text = document.getElementById("quick-analyze-input").value.trim();
    if (!text) return;
    const res = await api("/api/analyze-sentence", {
      method: "POST",
      body: JSON.stringify({ sentence: text }),
    });
    const out = document.getElementById("quick-analyze-out");
    const statusLabel =
      res.status === "i_plus_1"
        ? `Ideal i+1: 1 palavra nova (${res.new_word}).`
        : res.status === "review"
        ? "Revisão: todas as palavras já são conhecidas."
        : `Acima do limite: ${res.unknown_count} palavras desconhecidas (${res.unknown_lemmas.join(", ")}).`;
    out.innerHTML = `<div class="panel-subtle" style="margin-top:0.85rem;"><div class="i1-sentence" style="border:0; padding:0 0 0.4rem;">${renderAnnotatedTokens(res, "quick")}</div><p class="small muted">${esc(statusLabel)}</p></div>`;
  });
}

async function startAIPractice(topicId = null) {
  closePopover();
  state.aiPracticeLoading = true;
  if (state.view === "today") renderTodayView();
  try {
    const data = await api("/api/ai-practice/start", {
      method: "POST",
      body: JSON.stringify(topicId ? { topic_id: topicId } : {}),
    });
    state.activeAIPractice = {
      ...data,
      currentIndex: 0,
      responses: {},
      summary: null,
    };
    state.builderSelected = [];
    state.view = "ai_practice";
    updateHeaderMeta();
    if (data.meta?.failover_used) {
      showToast(`Chave primária atingiu limite. Usando ${data.meta.provider === "gemini" ? "Gemini" : "OpenRouter"} automaticamente.`);
    }
    renderAIPracticeView();
  } catch (err) {
    showToast(err.message);
  } finally {
    state.aiPracticeLoading = false;
    if (state.view === "today") renderTodayView();
  }
}

function renderAIPracticeView() {
  const P = state.activeAIPractice;
  if (!P) return navigate("today");

  const typeLabels = {
    fill_blank: "Completar lacuna",
    translate_pt_en: "Escrever em inglês (PT para EN)",
    error_correction: "Corrigir a frase",
    sentence_order: "Ordenar frase",
    complete_word: "Ortografia (Complete the Words)",
  };

  if (P.summary) {
    const sum = P.summary;
    const pct = Math.round(sum.score * 100);
    const errText =
      sum.error_tags && sum.error_tags.length > 0
        ? `<p class="small muted">Pontos que mais pedem revisão: ${esc(sum.error_tags.join(", "))}.</p>`
        : `<p class="small muted">Nenhum erro registrado nesta bateria.</p>`;
    rootEl.innerHTML = `
      <div class="page-header">
        <h1>Prática com IA concluída</h1>
        <p class="muted">Pontuação final: <strong class="tabular">${sum.correct_count}/${sum.total} (${pct}%)</strong>.</p>
      </div>
      <section class="panel">
        <div class="stat-line">
          <span class="muted">Erros adicionados à revisão espaçada (SRS)</span>
          <strong class="tabular">${sum.srs_added_count}</strong>
        </div>
        <div class="stat-line">
          <span class="muted">Sequência de estudo</span>
          <strong class="tabular">${sum.streak_days} dia(s)</strong>
        </div>
        <div class="stat-line">
          <span class="muted">Provedor e modelo</span>
          <span class="small muted">${esc(P.meta?.provider || "ia")} / ${esc(P.meta?.model || "")}</span>
        </div>
        <hr class="divider">
        ${errText}
        <p class="small muted">Esta prática reforça retenção e sequência diária sem pular a trava oficial da Fase 1.</p>
        <div class="action-row">
          <button type="button" class="btn-primary" id="ai-practice-new-btn">Gerar mais 10 questões</button>
          <button type="button" class="btn-secondary" id="ai-practice-home-btn">Voltar para Hoje</button>
        </div>
      </section>`;
    document.getElementById("ai-practice-new-btn").addEventListener("click", () => startAIPractice(state.aiPracticeTopicFilter || null));
    document.getElementById("ai-practice-home-btn").addEventListener("click", () => navigate("today"));
    return;
  }

  const q = P.questions[P.currentIndex];
  const resp = P.responses[q.id] || null;
  const totalQ = P.questions.length;
  const progressPct = Math.round(((P.currentIndex + (resp ? 1 : 0)) / totalQ) * 100);
  const sentenceDisplay = q.tokens_analysis
    ? `<p class="i1-sentence" style="border:0; padding-top:0;">${renderAnnotatedTokens(q.tokens_analysis, q.id)}</p>`
    : q.sentence
    ? `<p class="i1-sentence" style="border:0; padding-top:0;">${esc(q.sentence)}</p>`
    : "";

  let inputHtml = "";
  if (!resp) {
    if (q.type === "sentence_order") {
      const chosenIdxSet = new Set(state.builderSelected.map((c) => c.idx));
      inputHtml = `
        <div class="builder-zone" id="ai-builder-zone">
          ${state.builderSelected.length === 0 ? '<span class="small muted">Clique nos blocos abaixo na ordem correta.</span>' : state.builderSelected.map((c, pos) => `<button type="button" class="token-chip" data-ai-remove="${pos}">${esc(c.text)}</button>`).join("")}
        </div>
        <div class="builder-bank">
          ${q.tokens.map((t, ti) => `<button type="button" class="token-chip" data-ai-pick="${ti}" data-token-text="${esc(t)}" ${chosenIdxSet.has(ti) ? "disabled" : ""}>${esc(t)}</button>`).join("")}
        </div>`;
    } else if (q.type === "complete_word") {
      inputHtml = `
        ${sentenceDisplay}
        <div class="spelling-row">
          <span class="spelling-prefix">${esc(q.prefix)}</span>
          <input type="text" id="ai-answer-input" class="spelling-input" placeholder="complete a palavra" autocomplete="off">
        </div>`;
    } else if (q.type === "translate_pt_en") {
      inputHtml = `
        <p class="i1-sentence" style="border:0; padding-top:0;">${esc(q.sentence_pt)}</p>
        <input type="text" id="ai-answer-input" placeholder="Escreva a frase em inglês" autocomplete="off">`;
    } else {
      inputHtml = `
        ${sentenceDisplay}
        <input type="text" id="ai-answer-input" placeholder="${q.type === "error_correction" ? "Reescreva a frase corrigida em inglês" : "Digite a palavra que completa a lacuna"}" autocomplete="off">`;
    }
  } else {
    inputHtml = `
      ${q.type === "translate_pt_en" ? `<p class="i1-sentence" style="border:0; padding-top:0;">${esc(q.sentence_pt)}</p>` : sentenceDisplay}
      <p class="small muted">Sua resposta: <strong>${esc(resp.submitted)}</strong></p>`;
  }

  let feedbackHtml = "";
  if (resp) {
    const srcText =
      resp.source === "openrouter"
        ? "OpenRouter"
        : resp.source === "gemini"
        ? "Gemini"
        : "fallback determinístico";
    feedbackHtml = `
      <div class="feedback-box ${resp.is_correct ? "is-correct" : "is-wrong"}">
        <p><strong>${resp.is_correct ? "Correto." : "Incorreto."}</strong> <span class="small muted">(Correção: ${esc(srcText)}${resp.added_to_srs ? ", enviado ao SRS" : ""})</span></p>
        <p class="small">${esc(resp.explanation)}</p>
        ${!resp.is_correct ? `<p class="small"><strong>Resposta de referência:</strong> ${esc(resp.correct_answer)}</p>` : ""}
        ${resp.b2_rewrite ? `<div class="writing-part small"><strong>Versão nível B2:</strong> ${esc(resp.b2_rewrite)}</div>` : ""}
      </div>`;
  }

  const isLast = P.currentIndex >= totalQ - 1;
  rootEl.innerHTML = `
    <div class="page-header">
      <div class="row-between">
        <h1>Prática com IA</h1>
        <button type="button" class="btn-quiet" id="exit-ai-btn">Voltar</button>
      </div>
      <p class="muted">${P.mode === "single_topic" ? `Foco: ${esc(P.topics[0]?.title || "")}` : "Mix inteligente (tópicos dominados, atual e erros recentes)"}. Frases validadas no motor i+1.</p>
    </div>

    <section class="panel">
      <div class="row-between">
        <h2>Questão ${P.currentIndex + 1} de ${totalQ}</h2>
        <span class="small muted">${esc(typeLabels[q.type] || q.type)}</span>
      </div>
      <div class="progress-track">
        <div class="progress-fill" style="width:${progressPct}%"></div>
      </div>
      <p>${esc(q.prompt_pt)}</p>
      ${inputHtml}
      ${feedbackHtml}
      <div class="action-row">
        ${
          !resp
            ? `<button type="button" class="btn-primary" id="submit-ai-btn">Corrigir com IA</button>`
            : isLast
            ? `<button type="button" class="btn-primary" id="complete-ai-btn">Finalizar bateria</button>`
            : `<button type="button" class="btn-primary" id="next-ai-btn">Próxima questão</button>`
        }
      </div>
    </section>`;

  document.getElementById("exit-ai-btn").addEventListener("click", () => navigate("today"));

  if (!resp) {
    rootEl.querySelectorAll("[data-ai-pick]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.builderSelected.push({
          idx: Number(btn.getAttribute("data-ai-pick")),
          text: btn.getAttribute("data-token-text"),
        });
        renderAIPracticeView();
      });
    });

    rootEl.querySelectorAll("[data-ai-remove]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.builderSelected.splice(Number(btn.getAttribute("data-ai-remove")), 1);
        renderAIPracticeView();
      });
    });

    const inputEl = document.getElementById("ai-answer-input");
    if (inputEl) {
      inputEl.focus();
      inputEl.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") {
          ev.preventDefault();
          document.getElementById("submit-ai-btn").click();
        }
      });
    }

    document.getElementById("submit-ai-btn").addEventListener("click", async () => {
      const btn = document.getElementById("submit-ai-btn");
      const answer =
        q.type === "sentence_order"
          ? state.builderSelected.map((c) => c.text).join(" ")
          : (document.getElementById("ai-answer-input")?.value || "").trim();
      btn.disabled = true;
      btn.textContent = "Corrigindo...";
      try {
        const result = await api(`/api/ai-practice/${P.session_id}/answer`, {
          method: "POST",
          body: JSON.stringify({ question_id: q.id, answer }),
        });
        P.responses[q.id] = { ...result, submitted: answer || "(em branco)" };
        if (result.failover_used) {
          showToast(`Chave primária atingiu limite. Corrigido via ${result.source === "gemini" ? "Gemini" : "OpenRouter"}.`);
        }
        renderAIPracticeView();
      } catch (err) {
        btn.disabled = false;
        btn.textContent = "Corrigir com IA";
        showToast(err.message);
      }
    });
  } else if (isLast) {
    document.getElementById("complete-ai-btn").addEventListener("click", async () => {
      try {
        const summary = await api(`/api/ai-practice/${P.session_id}/complete`, { method: "POST" });
        P.summary = summary;
        await refreshCoreState();
        renderAIPracticeView();
      } catch (err) {
        showToast(err.message);
      }
    });
  } else {
    document.getElementById("next-ai-btn").addEventListener("click", () => {
      P.currentIndex += 1;
      state.builderSelected = [];
      renderAIPracticeView();
    });
  }
}

function renderLessonView() {
  const L = state.activeLesson;
  if (!L) return navigate("today");

  if (L.summary) {
    const sum = L.summary;
    const scorePct = Math.round(sum.score * 100);
    const unlockedText =
      sum.unlocked_topics && sum.unlocked_topics.length > 0
        ? `<p>Próximo tópico liberado na trilha.</p>`
        : "";
    const promotedText =
      sum.promoted_vocab && sum.promoted_vocab.length > 0
        ? `<p class="small muted">Vocabulário promovido para conhecido e agendado no SRS: ${sum.promoted_vocab.map((v) => `${esc(v.lemma)} (${esc(v.pt_meaning)})`).join(", ")}.</p>`
        : "";

    rootEl.innerHTML = `
      <div class="page-header">
        <h1>${sum.mastered ? "Tópico dominado" : "Revisão necessária"}</h1>
        <p class="muted">${esc(L.topic.title)}</p>
      </div>
      <section class="panel">
        <div class="stat-line">
          <span class="muted">Pontuação sem ajuda (meta: 80%)</span>
          <strong class="tabular">${scorePct}% (${sum.unassisted_correct}/${sum.total})</strong>
        </div>
        <div class="stat-line">
          <span class="muted">Acertos totais (incluindo dicas)</span>
          <strong class="tabular">${sum.raw_correct}/${sum.total}</strong>
        </div>
        <div class="stat-line">
          <span class="muted">Dicas usadas</span>
          <strong class="tabular">${sum.hints_used}</strong>
        </div>
        <hr class="divider">
        ${
          sum.mastered
            ? `<p>Critério de domínio atingido sem ajuda.</p>${unlockedText}${promotedText}`
            : `<p>Este tópico permanece em andamento porque a taxa sem ajuda ficou abaixo de 80%. Os itens errados ou resolvidos com dica foram agendados para revisão.</p>`
        }
        <div class="action-row">
          <button type="button" class="btn-primary" id="lesson-done-home">Voltar para Hoje</button>
          ${!sum.mastered ? `<button type="button" class="btn-secondary" id="lesson-retry-btn">Refazer lição agora</button>` : ""}
        </div>
      </section>`;
    document.getElementById("lesson-done-home").addEventListener("click", () => navigate("today"));
    const retryBtn = document.getElementById("lesson-retry-btn");
    if (retryBtn) retryBtn.addEventListener("click", () => startLesson(L.topic.id));
    return;
  }

  const ex = L.exercises[L.currentIndex];
  const resp = L.responses[ex.id] || null;
  const hint = L.hints[ex.id] || null;
  const totalEx = L.exercises.length;
  const progressPct = Math.round(((L.currentIndex + (resp ? 1 : 0)) / totalEx) * 100);

  const examplesHtml = L.examples
    .map((exAna, i) => `<div class="i1-sentence">${renderAnnotatedTokens(exAna, `ex_${i}`)}</div>`)
    .join("");

  const sourceLabel = (src) => {
    if (src === "openrouter") return "OpenRouter validado i+1";
    if (src === "gemini") return "Gemini validado i+1";
    return "banco local validado i+1";
  };

  const extraHtml = state.extraExample
    ? `<div class="panel-subtle" style="margin-top:0.85rem;">
         <div class="i1-sentence" style="border:0; padding:0 0 0.25rem;">${renderAnnotatedTokens(state.extraExample.analysis, "extra")}</div>
         <p class="small muted">${esc(state.extraExample.pt_translation)} (fonte: ${sourceLabel(state.extraExample.source)})</p>
       </div>`
    : "";

  let exerciseInputHtml = "";
  if (!resp) {
    if (ex.type === "sentence_order") {
      const chosenIdxSet = new Set(state.builderSelected.map((c) => c.idx));
      exerciseInputHtml = `
        <div class="builder-zone" id="builder-zone">
          ${state.builderSelected.length === 0 ? '<span class="small muted">Clique nas palavras abaixo para montar a frase.</span>' : state.builderSelected.map((c, pos) => `<button type="button" class="token-chip" data-builder-remove="${pos}">${esc(c.text)}</button>`).join("")}
        </div>
        <div class="builder-bank">
          ${ex.tokens.map((t, ti) => `<button type="button" class="token-chip" data-builder-pick="${ti}" data-token-text="${esc(t)}" ${chosenIdxSet.has(ti) ? "disabled" : ""}>${esc(t)}</button>`).join("")}
        </div>`;
    } else if (ex.type === "complete_word") {
      exerciseInputHtml = `
        <p class="i1-sentence" style="border:0; padding-top:0;">${esc(ex.sentence)}</p>
        <div class="spelling-row">
          <span class="spelling-prefix">${esc(ex.prefix)}</span>
          <input type="text" id="exercise-answer-input" class="spelling-input" placeholder="complete o restante" autocomplete="off">
        </div>`;
    } else if (ex.type === "free_write") {
      exerciseInputHtml = `
        <textarea id="exercise-answer-input" placeholder="Escreva sua frase completa em inglês..."></textarea>`;
    } else {
      exerciseInputHtml = `
        <p class="i1-sentence" style="border:0; padding-top:0;">${esc(ex.sentence)}</p>
        <input type="text" id="exercise-answer-input" placeholder="${ex.type === "error_correction" ? "Reescreva a frase corrigida em inglês" : "Digite a resposta exata"}" autocomplete="off">`;
    }
  } else {
    exerciseInputHtml =
      ex.type === "sentence_order" || ex.type === "free_write"
        ? `<p class="small muted">Resposta enviada: <strong>${esc(resp.submitted)}</strong></p>`
        : `<p class="i1-sentence" style="border:0; padding-top:0;">${esc(ex.sentence)}</p><p class="small muted">Resposta enviada: <strong>${esc(resp.submitted)}</strong></p>`;
  }

  let feedbackHtml = "";
  if (resp) {
    let writingBlock = "";
    if (resp.writing_feedback) {
      writingBlock = `
        <div class="writing-grid">
          <div class="writing-part small"><strong>Gramática e ortografia:</strong> ${esc(resp.writing_feedback.grammar_spelling)}</div>
          <div class="writing-part small"><strong>Naturalidade e vocabulário:</strong> ${esc(resp.writing_feedback.naturalness_vocab)}</div>
          <div class="writing-part small"><strong>Versão nível B2:</strong> ${esc(resp.writing_feedback.b2_rewrite)}</div>
        </div>`;
    }
    feedbackHtml = `
      <div class="feedback-box ${resp.is_correct ? "is-correct" : "is-wrong"}">
        <p><strong>${resp.is_correct ? "Correto." : "Incorreto."}</strong> ${resp.used_hint ? "(Com dica: não conta para a meta de 80% sem ajuda.)" : ""}</p>
        <p class="small">${esc(resp.explanation)}</p>
        ${!resp.is_correct && ex.type !== "free_write" ? `<p class="small"><strong>Resposta correta:</strong> ${esc(resp.correct_answer)}</p>` : ""}
        ${writingBlock}
      </div>`;
  }

  const isLast = L.currentIndex >= totalEx - 1;

  rootEl.innerHTML = `
    <div class="page-header">
      <div class="row-between">
        <h1>${esc(L.topic.title)}</h1>
        <button type="button" class="btn-quiet" id="exit-lesson-btn">Voltar</button>
      </div>
      <p class="muted">Conexão TOEFL 2026: ${esc(L.topic.toefl_link)}.${L.recycled_labels.length ? ` Reciclando: ${esc(L.recycled_labels.join(", "))}.` : ""}</p>
    </div>

    <section class="panel">
      <h2>Explicação objetiva</h2>
      <p>${esc(L.topic.explanation)}</p>
      <p class="small muted">${esc(L.topic.toefl_tip)}</p>
      <hr class="divider">
      <div class="row-between">
        <h3>Exemplos i+1 (clique em qualquer palavra)</h3>
        <button type="button" class="btn-secondary btn-compact" id="extra-i1-btn">Gerar exemplo extra i+1</button>
      </div>
      ${examplesHtml}
      ${extraHtml}
    </section>

    <section class="panel">
      <div class="row-between">
        <h2>${ex.remedial ? "Exercício de reforço simplificado" : `Exercício ${L.currentIndex + 1} de ${totalEx}`}</h2>
        <span class="small muted tabular">${progressPct}%</span>
      </div>
      <div class="progress-track">
        <div class="progress-fill" style="width:${progressPct}%"></div>
      </div>
      <p>${esc(ex.prompt)}</p>
      ${exerciseInputHtml}
      ${hint ? `<div class="hint-box"><strong>Dica:</strong> ${esc(hint)} (Este item não contará para o domínio sem ajuda.)</div>` : ""}
      ${feedbackHtml}
      <div class="action-row">
        ${
          !resp
            ? `<button type="button" class="btn-primary" id="submit-ex-btn">Verificar resposta</button>
               <button type="button" class="btn-quiet" id="hint-ex-btn" ${hint ? "disabled" : ""}>Ver dica</button>`
            : isLast
            ? `<button type="button" class="btn-primary" id="complete-lesson-btn">Finalizar e ver domínio</button>`
            : `<button type="button" class="btn-primary" id="next-ex-btn">Próximo exercício</button>`
        }
      </div>
    </section>`;

  document.getElementById("exit-lesson-btn").addEventListener("click", () => navigate("today"));

  document.getElementById("extra-i1-btn").addEventListener("click", async () => {
    try {
      const extra = await api(`/api/lessons/${L.topic.id}/extra-i1`, { method: "POST" });
      state.extraExample = extra;
      if (extra.failover_used) {
        showToast(`Chave primária atingiu limite. Gerado via ${extra.source === "gemini" ? "Gemini" : "OpenRouter"}.`);
      }
      renderLessonView();
    } catch (err) {
      showToast(err.message);
    }
  });

  if (!resp) {
    rootEl.querySelectorAll("[data-builder-pick]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.builderSelected.push({
          idx: Number(btn.getAttribute("data-builder-pick")),
          text: btn.getAttribute("data-token-text"),
        });
        renderLessonView();
      });
    });

    rootEl.querySelectorAll("[data-builder-remove]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.builderSelected.splice(Number(btn.getAttribute("data-builder-remove")), 1);
        renderLessonView();
      });
    });

    const inputEl = document.getElementById("exercise-answer-input");
    if (inputEl && ex.type !== "free_write") {
      inputEl.focus();
      inputEl.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") {
          ev.preventDefault();
          document.getElementById("submit-ex-btn").click();
        }
      });
    }

    document.getElementById("hint-ex-btn").addEventListener("click", async () => {
      try {
        const res = await api(`/api/sessions/${L.session_id}/hint`, {
          method: "POST",
          body: JSON.stringify({ exercise_id: ex.id }),
        });
        L.hints[ex.id] = res.hint;
        renderLessonView();
      } catch (err) {
        showToast(err.message);
      }
    });

    document.getElementById("submit-ex-btn").addEventListener("click", async () => {
      const answer =
        ex.type === "sentence_order"
          ? state.builderSelected.map((c) => c.text).join(" ")
          : (document.getElementById("exercise-answer-input")?.value || "").trim();
      try {
        const result = await api(`/api/sessions/${L.session_id}/answer`, {
          method: "POST",
          body: JSON.stringify({ exercise_id: ex.id, answer }),
        });
        L.responses[ex.id] = { ...result, submitted: answer || "(em branco)" };
        if (result.remedial_exercise) {
          const already = L.exercises.some((item) => item.id === result.remedial_exercise.id);
          if (!already) {
            L.exercises.splice(L.currentIndex + 1, 0, result.remedial_exercise);
            showToast("Dois erros seguidos: inserido exercício de reforço.");
          }
        }
        renderLessonView();
      } catch (err) {
        showToast(err.message);
      }
    });
  } else if (isLast) {
    document.getElementById("complete-lesson-btn").addEventListener("click", async () => {
      try {
        const summary = await api(`/api/sessions/${L.session_id}/complete`, { method: "POST" });
        L.summary = summary;
        await refreshCoreState();
        renderLessonView();
      } catch (err) {
        showToast(err.message);
      }
    });
  } else {
    document.getElementById("next-ex-btn").addEventListener("click", () => {
      L.currentIndex += 1;
      state.builderSelected = [];
      renderLessonView();
    });
  }
}

function renderCurriculumView() {
  const phase1 = state.lessonsData?.phase_1 || [];
  const phase2 = state.lessonsData?.phase_2_preview || [];

  const modules = {};
  phase1.forEach((t) => {
    if (!modules[t.module]) modules[t.module] = [];
    modules[t.module].push(t);
  });

  const statusLabels = {
    mastered: "Dominado",
    unlocked: "Disponível",
    in_progress: "Em andamento",
    locked: "Bloqueado",
  };

  const modulesHtml = Object.entries(modules)
    .map(
      ([modName, items]) => `
      <section class="panel">
        <h2>${esc(modName)}</h2>
        <ul class="lesson-list">
          ${items
            .map(
              (t) => `
            <li class="lesson-row">
              <div class="lesson-info">
                <h3>${t.order}. ${esc(t.title)}</h3>
                <div class="lesson-meta">TOEFL 2026: ${esc(t.toefl_link)} | Vocabulário alvo: ${t.new_vocab.map((v) => esc(v.lemma)).join(", ")}${t.best_score > 0 ? ` | Melhor: ${Math.round(t.best_score * 100)}%` : ""}</div>
              </div>
              <div style="display:flex; align-items:center; gap:0.75rem;">
                <span class="status-text ${t.status}">${statusLabels[t.status] || t.status}</span>
                ${t.status !== "locked" ? `<button type="button" class="btn-secondary btn-compact" data-start-topic="${esc(t.id)}">${t.status === "mastered" ? "Revisar" : "Estudar"}</button>` : ""}
              </div>
            </li>`
            )
            .join("")}
        </ul>
      </section>`
    )
    .join("");

  const phase2Html = phase2
    .map(
      (sec) => `
      <div class="lesson-row" style="align-items:flex-start;">
        <div class="lesson-info">
          <h3>${esc(sec.section)}</h3>
          <p class="small muted">${sec.tasks.map((tk) => esc(tk)).join(" | ")}</p>
        </div>
        <span class="status-text locked">Etapa 2</span>
      </div>`
    )
    .join("");

  rootEl.innerHTML = `
    <div class="page-header">
      <h1>Trilha progressiva</h1>
      <p class="muted">Cada tópico recicla automaticamente estruturas já dominadas e exige 80% de acerto sem ajuda para liberar o próximo.</p>
    </div>
    ${modulesHtml}
    <section class="panel">
      <h2>Prévia da Fase 2: tarefas TOEFL iBT 2026</h2>
      <p class="small muted">Formato obrigatório pós-janeiro de 2026 (~90 minutos, escala 1 a 6 alinhada ao CEFR). Será liberada após a consolidação da Fase 1.</p>
      ${phase2Html}
    </section>`;

  rootEl.querySelectorAll("[data-start-topic]").forEach((btn) => {
    btn.addEventListener("click", () => startLesson(btn.getAttribute("data-start-topic")));
  });
}

function renderVocabularyView() {
  const counts = state.appState?.vocab_counts || { total: 0, known: 0, learning: 0, unknown: 0 };
  const sortedItems = sortVocabItems(state.vocabItems, state.vocabSortBy, state.vocabSortDir);
  const sortHeader = (col, label) => {
    const active = state.vocabSortBy === col;
    const ariaSort = active ? (state.vocabSortDir === "asc" ? "ascending" : "descending") : "none";
    const arrow = active ? (state.vocabSortDir === "asc" ? "↑" : "↓") : "";
    return `<th aria-sort="${ariaSort}"><button type="button" class="sort-btn ${active ? "is-sorted" : ""}" data-vocab-sort="${col}">${esc(label)}${arrow ? `<span class="sort-indicator" aria-hidden="true">${arrow}</span>` : ""}</button></th>`;
  };
  const rows = sortedItems
    .slice(0, 200)
    .map(
      (item) => `
      <tr>
        <td>${esc(item.lemma)}</td>
        <td>${esc(item.pt_meaning)}</td>
        <td class="muted">${esc(item.cefr)}</td>
        <td>
          <button type="button" class="btn-secondary btn-compact" data-vocab-toggle="${esc(item.lemma)}" data-vocab-next="${item.status === "known" ? "unknown" : "known"}">
            ${item.status === "known" ? "Conhecida (mudar)" : item.status === "learning" ? "Aprendendo (marcar conhecida)" : "Não sei (marcar conhecida)"}
          </button>
        </td>
      </tr>`
    )
    .join("");

  rootEl.innerHTML = `
    <div class="page-header">
      <h1>Léxico i+1</h1>
      <p class="muted">Calibre seu vocabulário conhecido ("i") a qualquer momento. As alterações recalculam imediatamente todas as frases.</p>
    </div>
    <section class="panel">
      <div class="vocab-toolbar">
        <div class="segmented" role="radiogroup" aria-label="Filtrar vocabulário">
          <input type="radio" name="vfilter" id="vf-all" value="all" ${state.vocabFilter === "all" ? "checked" : ""}>
          <label for="vf-all">Todas (${counts.total})</label>
          <input type="radio" name="vfilter" id="vf-known" value="known" ${state.vocabFilter === "known" ? "checked" : ""}>
          <label for="vf-known">Conhecidas (${counts.known})</label>
          <input type="radio" name="vfilter" id="vf-learning" value="learning" ${state.vocabFilter === "learning" ? "checked" : ""}>
          <label for="vf-learning">Aprendendo (${counts.learning})</label>
          <input type="radio" name="vfilter" id="vf-unknown" value="unknown" ${state.vocabFilter === "unknown" ? "checked" : ""}>
          <label for="vf-unknown">Não sei (${counts.unknown})</label>
        </div>
        <input type="search" id="vocab-search-input" class="vocab-search" value="${esc(state.vocabQuery)}" placeholder="Buscar palavra ou tradução...">
      </div>
      <table class="vocab-table">
        <thead>
          <tr>
            ${sortHeader("lemma", "Palavra")}
            ${sortHeader("pt_meaning", "Tradução")}
            ${sortHeader("cefr", "CEFR")}
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          ${rows || '<tr><td colspan="4" class="muted">Nenhuma palavra encontrada para este filtro.</td></tr>'}
        </tbody>
      </table>
      ${sortedItems.length > 200 ? `<p class="small muted" style="margin-top:0.75rem;">Exibindo 200 de ${sortedItems.length} itens. Use a busca para refinar.</p>` : ""}
    </section>`;

  rootEl.querySelectorAll("[data-vocab-sort]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const col = btn.getAttribute("data-vocab-sort");
      if (state.vocabSortBy === col) {
        state.vocabSortDir = state.vocabSortDir === "asc" ? "desc" : "asc";
      } else {
        state.vocabSortBy = col;
        state.vocabSortDir = "asc";
      }
      loadVocabulary();
    });
  });

  rootEl.querySelectorAll('input[name="vfilter"]').forEach((radio) => {
    radio.addEventListener("change", () => {
      state.vocabFilter = radio.value;
      loadVocabulary();
    });
  });

  const searchInp = document.getElementById("vocab-search-input");
  let debounce = null;
  searchInp.addEventListener("input", () => {
    state.vocabQuery = searchInp.value;
    clearTimeout(debounce);
    debounce = setTimeout(() => loadVocabulary(), 180);
  });

  rootEl.querySelectorAll("[data-vocab-toggle]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const lemma = btn.getAttribute("data-vocab-toggle");
      const next = btn.getAttribute("data-vocab-next");
      await api("/api/vocabulary/toggle", {
        method: "POST",
        body: JSON.stringify({ lemma, status: next }),
      });
      await loadVocabulary();
    });
  });
}

const EYE_OPEN_SVG = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>`;
const EYE_OFF_SVG = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.733 5.076a10.744 10.744 0 0 1 11.205 6.575 1 1 0 0 1 0 .696 10.747 10.747 0 0 1-1.444 2.49"/><path d="M14.084 14.158a3 3 0 0 1-4.242-4.242"/><path d="M17.479 17.499a10.75 10.75 0 0 1-15.417-5.151 1 1 0 0 1 0-.696 10.75 10.75 0 0 1 4.446-5.143"/><path d="m2 2 20 20"/></svg>`;

function renderSettingsView() {
  const cfg = state.settings || {
    ai_provider: "openrouter",
    ai_model: "google/gemini-2.0-flash-001",
    primary_provider: "openrouter",
    secondary_provider: "gemini",
    has_api_key: false,
    key_preview: "",
    ai_enabled: false,
    providers: {
      openrouter: { has_api_key: false, key_preview: "", model: "google/gemini-2.0-flash-001" },
      gemini: { has_api_key: false, key_preview: "", model: "gemini-2.5-flash" },
    },
  };
  const providersInfo = cfg.providers || {
    openrouter: { has_api_key: false, key_preview: "", model: "google/gemini-2.0-flash-001" },
    gemini: { has_api_key: false, key_preview: "", model: "gemini-2.5-flash" },
  };
  const savedPrimary = cfg.primary_provider === "gemini" ? "gemini" : "openrouter";
  const savedSecondary =
    cfg.secondary_provider === "openrouter" || cfg.secondary_provider === "gemini"
      ? cfg.secondary_provider
      : "none";
  const defaultModels = {
    openrouter: "google/gemini-2.0-flash-001",
    gemini: "gemini-2.5-flash",
  };
  const providerModels = {
    openrouter: providersInfo.openrouter?.model || defaultModels.openrouter,
    gemini:
      providersInfo.gemini?.model && !String(providersInfo.gemini.model).includes("/")
        ? providersInfo.gemini.model
        : defaultModels.gemini,
  };
  const savedKeys = state.savedKeys || { openrouter: "", gemini: "" };
  const isOpenRouter = savedPrimary === "openrouter";
  const getSavedSuffix = (prov) => {
    const info = providersInfo[prov];
    if (!info || !info.has_api_key) return "(não configurada)";
    const role = savedPrimary === prov ? "primária" : savedSecondary === prov ? "secundária" : "salva";
    return `(${role}: ${info.key_preview})`;
  };
  const getStatusText = (prov) => {
    const info = providersInfo[prov];
    const label = prov === "openrouter" ? "OpenRouter" : "Gemini";
    return info?.has_api_key ? `${label}: configurada (${info.key_preview})` : `${label}: não configurada`;
  };

  rootEl.innerHTML = `
    <div class="page-header">
      <h1>Configurações</h1>
      <p class="muted">Configure uma ou ambas as chaves de IA. Se a chave primária atingir o limite (429 ou falta de crédito), a secundária assume automaticamente.</p>
    </div>

    <section class="panel">
      <h2>Modo híbrido com IA</h2>
      <form id="settings-form">
        <div class="settings-field">
          <label for="primary-provider-select">Chave primária</label>
          <select id="primary-provider-select">
            <option value="openrouter" ${savedPrimary === "openrouter" ? "selected" : ""}>OpenRouter</option>
            <option value="gemini" ${savedPrimary === "gemini" ? "selected" : ""}>Gemini direto</option>
          </select>
        </div>
        <div class="settings-field">
          <label for="secondary-provider-select">Chave secundária (fallback automático ao atingir limite)</label>
          <select id="secondary-provider-select">
            <option value="gemini" ${savedSecondary === "gemini" ? "selected" : ""}>Gemini direto</option>
            <option value="openrouter" ${savedSecondary === "openrouter" ? "selected" : ""}>OpenRouter</option>
            <option value="none" ${savedSecondary === "none" ? "selected" : ""}>Desativada (somente primária)</option>
          </select>
        </div>
        <p class="small muted" style="margin-bottom:1rem;">${esc(getStatusText("openrouter"))} | ${esc(getStatusText("gemini"))}</p>
        <hr class="divider">
        <div class="settings-field">
          <label>Editar e testar chave do provedor</label>
          <div class="segmented" role="radiogroup" aria-label="Provedor de IA">
            <input type="radio" name="ai_provider" id="prov-openrouter" value="openrouter" ${isOpenRouter ? "checked" : ""}>
            <label for="prov-openrouter">OpenRouter</label>
            <input type="radio" name="ai_provider" id="prov-gemini" value="gemini" ${!isOpenRouter ? "checked" : ""}>
            <label for="prov-gemini">Gemini direto</label>
          </div>
        </div>
        <div class="settings-field" id="ai-model-field">
          <label for="ai-model-input" id="ai-model-label">Modelo (${isOpenRouter ? "OpenRouter" : "Gemini"})</label>
          <input type="text" id="ai-model-input" value="${esc(providerModels[savedPrimary])}" placeholder="${isOpenRouter ? "Ex.: google/gemini-2.0-flash-001 ou openai/gpt-4o-mini" : "Ex.: gemini-2.5-flash"}">
        </div>
        <div class="settings-field">
          <label for="ai-key-input" id="ai-key-label">Chave da API ${isOpenRouter ? "OpenRouter" : "Gemini"} ${esc(getSavedSuffix(savedPrimary))}</label>
          <div class="password-wrap">
            <input type="password" id="ai-key-input" value="${esc(savedKeys[savedPrimary] || "")}" placeholder="${isOpenRouter ? "sk-or-v1-..." : "AIza..."}" autocomplete="off">
            <button type="button" class="eye-toggle-btn" id="toggle-key-visibility" aria-label="Mostrar chave" aria-pressed="false" title="Mostrar chave">${EYE_OPEN_SVG}</button>
          </div>
        </div>
        <label class="checkbox-row">
          <input type="checkbox" id="ai-enabled-check" ${cfg.ai_enabled ? "checked" : ""}>
          <span>Ativar modo híbrido (toda frase gerada pela IA continua validada pela regra estrita i+1)</span>
        </label>
        <div class="action-row">
          <button type="submit" class="btn-primary">Salvar configurações</button>
          <button type="button" class="btn-secondary" id="test-key-btn">Testar chave</button>
          <button type="button" class="btn-secondary" id="clear-key-btn" ${providersInfo[savedPrimary]?.has_api_key ? "" : "hidden"}>Remover chave desta aba</button>
        </div>
        <div id="test-key-result" hidden></div>
      </form>
    </section>

    <section class="panel">
      <h2>Dados locais e diagnóstico</h2>
      <p class="small muted">Todos os dados ficam salvos localmente em SQLite.</p>
      <div class="action-row">
        <button type="button" class="btn-secondary" id="export-btn">Exportar progresso (JSON)</button>
        <button type="button" class="btn-secondary" id="redo-diag-btn">Refazer diagnóstico</button>
        <button type="button" class="btn-secondary btn-danger" id="reset-all-btn">Zerar progresso</button>
      </div>
    </section>`;

  const primarySel = document.getElementById("primary-provider-select");
  const secondarySel = document.getElementById("secondary-provider-select");
  const modelLabel = document.getElementById("ai-model-label");
  const modelInput = document.getElementById("ai-model-input");
  const keyLabel = document.getElementById("ai-key-label");
  const keyInput = document.getElementById("ai-key-input");
  const eyeBtn = document.getElementById("toggle-key-visibility");
  const clearBtn = document.getElementById("clear-key-btn");
  const testResultEl = document.getElementById("test-key-result");
  const testKeyBtn = document.getElementById("test-key-btn");
  let activeProvider = savedPrimary;
  const draftKeys = { openrouter: savedKeys.openrouter || "", gemini: savedKeys.gemini || "" };

  const setKeyVisible = (visible) => {
    keyInput.type = visible ? "text" : "password";
    eyeBtn.innerHTML = visible ? EYE_OFF_SVG : EYE_OPEN_SVG;
    eyeBtn.setAttribute("aria-label", visible ? "Ocultar chave" : "Mostrar chave");
    eyeBtn.setAttribute("aria-pressed", visible ? "true" : "false");
    eyeBtn.setAttribute("title", visible ? "Ocultar chave" : "Mostrar chave");
  };

  eyeBtn.addEventListener("click", () => {
    setKeyVisible(keyInput.type === "password");
  });

  const clearTestResult = () => {
    testResultEl.hidden = true;
    testResultEl.innerHTML = "";
  };

  primarySel.addEventListener("change", () => {
    if (secondarySel.value === primarySel.value) {
      secondarySel.value = primarySel.value === "openrouter" ? "gemini" : "openrouter";
    }
  });

  secondarySel.addEventListener("change", () => {
    if (secondarySel.value === primarySel.value) {
      secondarySel.value = "none";
    }
  });

  rootEl.querySelectorAll('input[name="ai_provider"]').forEach((radio) => {
    radio.addEventListener("change", () => {
      providerModels[activeProvider] = modelInput.value.trim() || defaultModels[activeProvider];
      draftKeys[activeProvider] = keyInput.value.trim();
      activeProvider = radio.value === "gemini" ? "gemini" : "openrouter";
      const orSelected = activeProvider === "openrouter";
      modelLabel.textContent = `Modelo (${orSelected ? "OpenRouter" : "Gemini"})`;
      modelInput.value = providerModels[activeProvider];
      modelInput.placeholder = orSelected
        ? "Ex.: google/gemini-2.0-flash-001 ou openai/gpt-4o-mini"
        : "Ex.: gemini-2.5-flash";
      keyLabel.textContent = `Chave da API ${orSelected ? "OpenRouter" : "Gemini"} ${getSavedSuffix(activeProvider)}`;
      keyInput.value = draftKeys[activeProvider];
      keyInput.placeholder = orSelected ? "sk-or-v1-..." : "AIza...";
      clearBtn.hidden = !providersInfo[activeProvider]?.has_api_key;
      setKeyVisible(false);
      clearTestResult();
    });
  });

  keyInput.addEventListener("input", () => {
    draftKeys[activeProvider] = keyInput.value.trim();
    clearTestResult();
  });
  modelInput.addEventListener("input", () => {
    providerModels[activeProvider] = modelInput.value.trim();
    clearTestResult();
  });

  testKeyBtn.addEventListener("click", async () => {
    const selectedProvider = activeProvider;
    const modelVal = modelInput.value.trim() || defaultModels[selectedProvider];
    const keyVal = keyInput.value.trim();

    testKeyBtn.disabled = true;
    testKeyBtn.textContent = "Testando conexão...";
    clearTestResult();

    try {
      const payload = { ai_provider: selectedProvider, ai_model: modelVal };
      if (keyVal) payload.api_key = keyVal;
      const res = await fetch("/api/settings/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      const isOk = Boolean(res.ok && data.valid);
      testResultEl.className = `feedback-box ${isOk ? "is-correct" : "is-wrong"}`;
      testResultEl.innerHTML = `<p class="small"><strong>${isOk ? "Chave válida." : "Falha na validação."}</strong> ${esc(data.message || data.error || "Não foi possível validar a chave.")}</p>`;
      testResultEl.hidden = false;
    } catch (err) {
      testResultEl.className = "feedback-box is-wrong";
      testResultEl.innerHTML = `<p class="small"><strong>Falha na validação.</strong> ${esc(err.message)}</p>`;
      testResultEl.hidden = false;
    } finally {
      testKeyBtn.disabled = false;
      testKeyBtn.textContent = "Testar chave";
    }
  });

  document.getElementById("settings-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    providerModels[activeProvider] = modelInput.value.trim() || defaultModels[activeProvider];
    draftKeys[activeProvider] = keyInput.value.trim();
    const aiEnabled = document.getElementById("ai-enabled-check").checked;
    const body = {
      primary_provider: primarySel.value,
      secondary_provider: secondarySel.value,
      openrouter_model: providerModels.openrouter,
      gemini_model: providerModels.gemini,
      ai_enabled: aiEnabled,
    };
    if (draftKeys.openrouter) body.openrouter_api_key = draftKeys.openrouter;
    if (draftKeys.gemini) body.gemini_direct_api_key = draftKeys.gemini;

    state.settings = await api("/api/settings", { method: "POST", body: JSON.stringify(body) });
    const [orKeyData, gemKeyData] = await Promise.all([
      api("/api/settings/key?provider=openrouter"),
      api("/api/settings/key?provider=gemini"),
    ]);
    state.savedKeys = {
      openrouter: orKeyData.api_key || "",
      gemini: gemKeyData.api_key || "",
    };
    showToast("Configurações salvas.");
    renderSettingsView();
  });

  clearBtn.addEventListener("click", async () => {
    state.settings = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({ clear_api_key: true, clear_provider: activeProvider }),
    });
    const [orKeyData, gemKeyData] = await Promise.all([
      api("/api/settings/key?provider=openrouter"),
      api("/api/settings/key?provider=gemini"),
    ]);
    state.savedKeys = {
      openrouter: orKeyData.api_key || "",
      gemini: gemKeyData.api_key || "",
    };
    showToast(`Chave de ${activeProvider === "openrouter" ? "OpenRouter" : "Gemini"} removida.`);
    renderSettingsView();
  });

  document.getElementById("export-btn").addEventListener("click", async () => {
    const data = await api("/api/export");
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "lexis-i-plus-1-backup.json";
    a.click();
    URL.revokeObjectURL(url);
  });

  document.getElementById("redo-diag-btn").addEventListener("click", () => navigate("diagnostic"));

  document.getElementById("reset-all-btn").addEventListener("click", async () => {
    if (!window.confirm("Tem certeza que deseja zerar todo o progresso e voltar ao diagnóstico?")) return;
    await api("/api/reset", { method: "POST" });
    await refreshCoreState();
    showToast("Progresso reiniciado.");
    navigate("diagnostic");
  });
}

// Navigation links
document.querySelectorAll("[data-nav]").forEach((link) => {
  link.addEventListener("click", (ev) => {
    ev.preventDefault();
    navigate(link.getAttribute("data-nav"));
  });
});

// Boot
(async function init() {
  try {
    await refreshCoreState();
    if (!state.appState.profile.diagnostic_completed) {
      await navigate("diagnostic");
    } else {
      await navigate("today");
    }
  } catch (err) {
    rootEl.innerHTML = `<section class="panel"><h1>Erro ao iniciar</h1><p class="muted">${esc(err.message)}</p></section>`;
  }
})();

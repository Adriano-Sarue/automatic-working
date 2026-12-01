"use strict";
/* ===== utilidades ===== */
const $ = (s, r = document) => r.querySelector(s);
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v === true) el.setAttribute(k, "");
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const c of kids.flat()) if (c != null && c !== false) el.append(c.nodeType ? c : document.createTextNode(String(c)));
  return el;
}
async function api(path, opts = {}) {
  const o = { method: opts.method || "GET", headers: {} };
  if (opts.body instanceof FormData) o.body = opts.body;
  else if (opts.body !== undefined) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(opts.body); }
  let r;
  try { r = await fetch(path, o); } catch (e) { throw { message: "Não consegui falar com o programa. Ele ainda está aberto?" }; }
  let j = null;
  try { j = await r.json(); } catch (e) { /* download */ }
  if (r.status === 401 && j && j.login_required) { showAuth(); throw { status: 401, message: j.error, data: j }; }
  if (!r.ok) throw { status: r.status, message: (j && j.error) || "Erro " + r.status, data: j };
  return j;
}
function toast(msg, bad) {
  const t = h("div", { class: "toast" + (bad ? " err" : "") }, msg);
  $("#toasts").append(t);
  setTimeout(() => t.remove(), bad ? 7000 : 3500);
}
function closeModal() { $("#modalRoot").replaceChildren(); }
function modal(title, body, foot, wide) {
  const ov = h("div", { class: "overlay", onmousedown: e => { if (e.target === ov) closeModal(); } },
    h("div", { class: "modal" + (wide ? " wide" : "") },
      h("div", { class: "m-head" }, h("h2", {}, title), h("button", { class: "x-btn", onclick: closeModal }, "×")),
      h("div", { class: "m-body" }, body), h("div", { class: "m-foot" }, foot)));
  $("#modalRoot").replaceChildren(ov);
  return ov;
}
const STATUS = { uploaded: ["Anexado", ""], analyzing: ["Identificando questões…", "amber"], analyzed: ["Questões identificadas", "green"],
  answering: ["Respondendo…", "amber"], reviewing: ["Revisando…", "amber"], paused: ["Pausado", "amber"], done: ["Respondido", "green"], error: ["Erro", "red"] };
const TYPES = { objetiva: "objetiva", discursiva: "discursiva", calculo: "cálculo", verdadeiro_falso: "V ou F", completar: "completar", outra: "outra" };

/* ===== estado ===== */
const S = { auto: (function () { try { return localStorage.getItem("auto") === "1"; } catch (e) { return false; } })(), mode: "local", user: null, doc: null, docs: [], prefs: loadPrefs(), prefsConfirmed: {}, poll: null, lastSig: "", settings: null };
function loadPrefs() {
  try { return Object.assign({ length: "media", custom: "", register: "natural", only_alternatives: false, step_by_step: false, explanations: true,
    level: "medio", lines: 0, detail: 3, writing_style: "neutro", language: "Português do Brasil", auto_review: true, batch: true }, JSON.parse(localStorage.getItem("prefs") || "{}")); }
  catch (e) { return { length: "media", custom: "", register: "natural", only_alternatives: false, step_by_step: false, explanations: true, level: "medio", lines: 0, detail: 3, writing_style: "neutro", language: "Português do Brasil", auto_review: true, batch: true }; }
}
function savePrefs() { try { localStorage.setItem("prefs", JSON.stringify(S.prefs)); } catch (e) {} }

/* ===== histórico / documento ===== */
async function refreshHistory() {
  const { docs } = await api("/api/docs");
  S.docs = docs;
  const box = $("#history");
  box.replaceChildren(...(docs.length ? docs.map(d => h("div", { class: "hist" + (S.doc && S.doc.id === d.id ? " active" : ""), onclick: () => openDoc(d.id) },
    h("div", { class: "nm" }, h("b", { title: d.name }, d.name), h("span", {}, `${(STATUS[d.status] || [d.status])[0]}${d.total ? ` · ${d.done}/${d.total}` : ""}`)),
    h("button", { class: "x", title: "Excluir este documento", onclick: e => { e.stopPropagation(); deleteDoc(d); } }, "🗑")))
    : [h("div", { class: "muted" }, "Nenhum documento ainda.")]));
}
async function refreshUsage() {
  try {
    const u = await api("/api/usage");
    $("#usageBox").textContent = `Hoje: ${u.today.requests} / ${u.limits.requests_per_day} chamadas às IAs`;
  } catch (e) {}
}
async function openDoc(id) {
  S.lastSig = "";
  S.doc = await api("/api/docs/" + id);
  await renderDoc(true);
  refreshHistory();
  startPolling();
}
async function deleteDoc(d) {
  if (!confirm(`Excluir "${d.name}" e todas as respostas? Isso não pode ser desfeito.`)) return;
  await api("/api/docs/" + d.id, { method: "DELETE" });
  if (S.doc && S.doc.id === d.id) { S.doc = null; render(); }
  refreshHistory();
  toast("Documento excluído.");
}
async function kick() {   // atualiza a tela na hora e começa a acompanhar o progresso
  try { S.doc = await api("/api/docs/" + S.doc.id); await renderDoc(false); } catch (e) {}
  startPolling();
}
function startPolling() {
  clearInterval(S.poll);
  let tick = 0;
  S.poll = setInterval(async () => {
    if (!S.doc) return;
    if (++tick % 6 === 0) refreshHistory();
    try {
      const d = await api("/api/docs/" + S.doc.id);
      S.doc = d;
      await renderDoc(false);
      if (!d.busy && !["analyzing", "answering", "reviewing", "paused"].includes(d.status)) { clearInterval(S.poll); refreshHistory(); refreshUsage(); }
    } catch (e) { clearInterval(S.poll); }
  }, 700);
}

/* ===== upload ===== */
async function upload(file) {
  if (!file) return;
  const fd = new FormData(); fd.append("file", file);
  toast("Enviando " + file.name + "…");
  try {
    S.doc = await api("/api/docs", { method: "POST", body: fd });
    S.lastSig = ""; await renderDoc(true); refreshHistory();
    identify(S.auto);   // pede a autorização, identifica as questões e (modo automático) já responde tudo
  } catch (e) { toast(e.message, true); }
}

/* ===== consentimento (privacidade) ===== */
async function withConsent(call, opts = {}) {
  try { return await call(false); }
  catch (e) {
    if (e.status !== 428) throw e;
    const ok = await askConsent(e.data.need_consent, opts);
    if (ok === "local") return "local";
    if (!ok) return null;
    return await call(true);
  }
}
function askConsent(info, opts) {
  return new Promise(resolve => {
    const chk = h("input", { type: "checkbox", id: "chkConsent" });
    const anyBlocked = info.providers.some(p => p.blocked);
    const usable = info.providers.filter(p => !p.blocked);
    const body = [
      h("p", {}, `Para analisar “${info.doc}” (${info.pages} página(s)), o conteúdo do arquivo`, info.sends_images ? " (incluindo imagens das páginas)" : "", " será enviado pela internet para:"),
      ...info.providers.map(p => h("div", { class: "provrow" },
        h("b", {}, p.label), h("span", { class: "muted" }, p.model), h("span", { class: "grow" }),
        p.local ? h("span", { class: "chip green" }, "local — nada sai do seu PC") : null,
        p.blocked ? h("span", { class: "chip red" }, "PAGO · bloqueado") : p.paid ? h("span", { class: "chip amber" }, "PAGO") : p.cost === "free_tier" ? h("span", { class: "chip green" }, "gratuito com limites") : h("span", { class: "chip green" }, "gratuito"))),
      info.providers.length ? null : h("div", { class: "alert" }, "Nenhuma IA configurada. Abra “Configurações de IA”, cadastre uma chave e habilite um provedor."),
      h("p", { class: "muted" }, `A primeira da lista é a principal; as seguintes só são usadas se a anterior falhar. Estimativa: cerca de ${info.estimate_requests} chamadas (limite por documento: ${info.limits.requests_per_doc}, por dia: ${info.limits.requests_per_day}).`),
      anyBlocked ? h("div", { class: "alert" }, "Provedores marcados como PAGO ficam bloqueados até você autorizar serviços pagos em Configurações de IA. Eles NÃO serão usados.") : null,
      info.providers.some(p => p.paid && !p.blocked) ? h("div", { class: "alert" }, "Atenção: há provedor PAGO habilitado. O uso pode gerar cobrança na sua conta do provedor.") : null,
      h("label", { class: "switch" }, chk, "Autorizo o envio deste documento para os provedores acima."),
    ];
    const go = h("button", { class: "btn primary", disabled: true, onclick: () => { closeModal(); resolve(true); } }, "Autorizar e continuar");
    chk.addEventListener("change", () => go.disabled = !chk.checked || !usable.length);
    const foot = [h("button", { class: "btn", onclick: () => { closeModal(); resolve(false); } }, "Cancelar")];
    if (opts.allowLocal) foot.push(h("button", { class: "btn", title: "Reconhece questões numeradas por regras simples, sem enviar nada", onclick: () => { closeModal(); resolve("local"); } }, "Detectar sem IA (nada é enviado)"));
    foot.push(go);
    modal("Autorizar envio para a IA", body, foot);
  });
}

/* ===== ações ===== */
async function identify(auto) {
  if (!S.doc) return;
  if (S.doc.questions.length && !confirm("Identificar de novo apaga as respostas atuais. Continuar?")) return;
  auto = auto === true;
  if (auto) S.prefsConfirmed[S.doc.id] = true;
  try {
    const r = await withConsent(c => api(`/api/docs/${S.doc.id}/analyze`, { method: "POST", body: { consent: c, auto: auto, prefs: S.prefs } }), { allowLocal: !auto });
    if (r === "local") await api(`/api/docs/${S.doc.id}/analyze`, { method: "POST", body: { local: true } });
    if (r) kick();
  } catch (e) { toast(e.message, true); }
}
async function answerAll() {
  if (!S.doc) return toast("Anexe um arquivo primeiro.", true);
  if (!S.doc.questions.length) return toast("Ainda não há questões identificadas. Use “identificar questões”.", true);
  if (!S.prefsConfirmed[S.doc.id]) return openPrefs(true);
  try {
    const r = await withConsent(c => api(`/api/docs/${S.doc.id}/answer`, { method: "POST", body: { prefs: S.prefs, consent: c } }));
    if (r) kick();
  } catch (e) { toast(e.message, true); }
}
async function pauseResume() {
  if (!S.doc) return;
  try { await api(`/api/docs/${S.doc.id}/${S.doc.status === "paused" ? "resume" : "pause"}`, { method: "POST", body: {} }); kick(); }
  catch (e) { toast(e.message, true); }
}
async function reviewAll() {
  if (!S.doc) return;
  try { const r = await withConsent(c => api(`/api/docs/${S.doc.id}/review`, { method: "POST", body: { consent: c } })); if (r) kick(); }
  catch (e) { toast(e.message, true); }
}
async function redo(q, second) {
  try {
    const r = await withConsent(c => api(`/api/docs/${S.doc.id}/questions/${q.id}/redo`, { method: "POST", body: { consent: c, second_opinion: !!second } }));
    if (r) kick();
  } catch (e) { toast(e.message, true); }
}
async function download(fmt) {
  if (!S.doc) return toast("Nenhum documento aberto.", true);
  if (!S.doc.questions.some(q => q.answer)) return toast("Ainda não há respostas para baixar.", true);
  try {
    const r = await fetch(`/api/docs/${S.doc.id}/export?format=${fmt}`);
    if (!r.ok) { let m = "Erro ao gerar o arquivo."; try { m = (await r.json()).error || m; } catch (e) {} throw { message: m }; }
    const blob = await r.blob();
    const cd = r.headers.get("Content-Disposition") || "";
    const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
    const a = h("a", { href: URL.createObjectURL(blob), download: m ? decodeURIComponent(m[1]) : "respondido." + (fmt === "original" ? "pdf" : fmt) });
    document.body.append(a); a.click(); a.remove();
    toast("Arquivo gerado. O original não foi alterado.");
  } catch (e) { toast(e.message, true); }
}

/* ===== edição ===== */
function openEdit(q) {
  const st = h("textarea", { class: "field", rows: 5 }); st.value = q.statement;
  const an = h("textarea", { class: "field", rows: 7 }); an.value = (q.answer && q.answer.text) || "";
  const lt = h("input", { class: "field", maxlength: 12, placeholder: "ex.: C" }); lt.value = (q.answer && q.answer.letter) || "";
  const save = h("button", { class: "btn primary", onclick: async () => {
    try {
      const patch = {};
      if (st.value.trim() !== q.statement) patch.statement = st.value;
      if (an.value !== ((q.answer && q.answer.text) || "") || lt.value.toUpperCase() !== ((q.answer && q.answer.letter) || "").toUpperCase()) { patch.answer_text = an.value; patch.letter = lt.value; }
      if (Object.keys(patch).length) S.doc = await api(`/api/docs/${S.doc.id}/questions/${q.id}`, { method: "PUT", body: patch });
      closeModal(); renderDoc(true); refreshHistory();
    } catch (e) { toast(e.message, true); }
  } }, "Salvar");
  modal(`Editar — questão ${q.number}`, [
    h("label", { class: "fl" }, "Enunciado (corrija se a IA leu errado)", st),
    h("label", { class: "fl" }, "Resposta (o que vai para o documento)", an),
    q.alternatives.length ? h("label", { class: "fl" }, "Alternativa correta (letra, para destacar no documento)", lt) : null,
    h("div", { class: "muted" }, "Respostas editadas por você nunca são sobrescritas pela revisão automática."),
  ], [h("button", { class: "btn", onclick: closeModal }, "Cancelar"), save]);
}

/* ===== personalização ===== */
function openPrefs(thenAnswer) {
  const P = S.prefs;
  const seg = (name, opts, val) => h("div", { class: "seg" }, ...opts.map(([v, t]) =>
    h("label", {}, h("input", { type: "radio", name, value: v, checked: String(val) === String(v) }), h("span", {}, t))));
  const sw = (id, text, val) => h("label", { class: "switch" }, h("input", { type: "checkbox", id, checked: !!val }), text);
  const custom = h("textarea", { class: "field", id: "p_custom", rows: 3, placeholder: "Ex.: Responda como se fosse um aluno do 9º ano, em até 4 linhas, sem usar listas." }); custom.value = P.custom;
  const lines = h("input", { class: "field", id: "p_lines", type: "number", min: 0, max: 200, placeholder: "0 = sem limite" }); lines.value = P.lines || "";
  const detail = h("input", { type: "range", id: "p_detail", min: 1, max: 5, value: P.detail });
  const lang = h("input", { class: "field", id: "p_lang", list: "langs" }); lang.value = P.language;
  const sel = (id, opts, val) => { const s = h("select", { class: "field", id }, ...opts.map(([v, t]) => h("option", { value: v, selected: v === val }, t))); return s; };
  const body = [
    h("div", {}, h("div", { class: "sec-title" }, "Tamanho da resposta"), seg("length", [["curta", "Curtas"], ["media", "Médias"], ["longa", "Longas"], ["personalizada", "Personalizadas"]], P.length)),
    h("label", { class: "fl" }, "Suas instruções (obrigatórias em “Personalizadas”; nas outras valem como instrução extra)", custom),
    h("div", {}, h("div", { class: "sec-title" }, "Linguagem"), seg("register", [["natural", "Natural (simples, nível escolar)"], ["formal", "Formal (elaborada, acadêmica)"]], P.register)),
    h("div", { class: "row" },
      h("label", { class: "fl" }, "Nível de escolaridade", sel("p_level", [["fundamental1", "Fundamental I"], ["fundamental2", "Fundamental II"], ["medio", "Ensino Médio"], ["superior", "Superior"], ["posgraduacao", "Pós-graduação"]], P.level)),
      h("label", { class: "fl" }, "Estilo de escrita", sel("p_style", [["neutro", "Neutro"], ["didatico", "Didático"], ["objetivo", "Objetivo"], ["academico", "Acadêmico"], ["descontraido", "Descontraído"]], P.writing_style))),
    h("div", { class: "row" },
      h("label", { class: "fl" }, "Linhas por resposta (máximo)", lines),
      h("label", { class: "fl" }, "Nível de detalhamento (1 a 5)", detail),
      h("label", { class: "fl" }, "Idioma das respostas", lang)),
    h("datalist", { id: "langs" }, ...["Português do Brasil", "English", "Español", "Français", "Deutsch", "Italiano"].map(l => h("option", { value: l }))),
    h("div", {}, h("div", { class: "sec-title" }, "Conteúdo"),
      sw("p_only", "Somente alternativas (apenas letra e resposta nas objetivas)", P.only_alternatives),
      sw("p_steps", "Passo a passo (mostrar cálculos e desenvolvimento)", P.step_by_step),
      sw("p_expl", "Incluir explicações", P.explanations),
      sw("p_batch", "Modo econômico: várias questões por chamada (gasta bem menos da cota gratuita; pode errar um pouco mais em questões longas)", P.batch),
      sw("p_review", "Revisar automaticamente as respostas depois (usa mais chamadas)", P.auto_review)),
    h("div", { class: "muted" }, "Instruções específicas de uma única questão: use o campo “Instrução para esta questão” em cada cartão."),
  ];
  const collect = () => {
    const g = id => $("#" + id);
    S.prefs = { length: document.querySelector("input[name=length]:checked").value, custom: g("p_custom").value,
      register: document.querySelector("input[name=register]:checked").value, level: g("p_level").value, writing_style: g("p_style").value,
      lines: parseInt(g("p_lines").value || "0", 10) || 0, detail: parseInt(g("p_detail").value, 10), language: g("p_lang").value || "Português do Brasil",
      only_alternatives: g("p_only").checked, step_by_step: g("p_steps").checked, explanations: g("p_expl").checked, auto_review: g("p_review").checked, batch: g("p_batch").checked };
    if (S.prefs.length === "personalizada" && !S.prefs.custom.trim()) { toast("Escreva suas instruções em “Personalizadas”.", true); return false; }
    savePrefs(); if (S.doc) S.prefsConfirmed[S.doc.id] = true; return true;
  };
  const foot = [h("button", { class: "btn", onclick: closeModal }, "Cancelar"),
    h("button", { class: "btn" + (thenAnswer ? "" : " primary"), onclick: () => { if (collect()) { closeModal(); toast("Preferências salvas."); } } }, "Salvar")];
  if (S.doc) foot.push(h("button", { class: "btn primary", onclick: () => { if (collect()) { closeModal(); answerAll(); } } }, "Salvar e responder tudo"));
  modal("Personalizar respostas", body, foot);
}

/* ===== configurações de IA ===== */
async function openSettings() {
  S.settings = await api("/api/settings");
  const cfg = S.settings, cat = cfg.catalog;
  const order = [cfg.primary, ...cfg.fallback_order.filter(p => p !== cfg.primary)];
  Object.keys(cat).forEach(p => { if (!order.includes(p)) order.push(p); });
  const draft = { primary: cfg.primary, order, allow_paid: cfg.allow_paid, providers: {} };
  const costChip = (pid, p) => {
    if (cat[pid].cost === "paid") return h("span", { class: "chip amber" }, "PAGO");
    if (pid === "openrouter") return h("span", { class: "chip " + (p.model.endsWith(":free") ? "green" : "amber") }, p.model.endsWith(":free") ? "modelo gratuito" : "modelo PAGO");
    return h("span", { class: "chip green" }, cat[pid].cost === "free" ? "gratuito" : "gratuito com limites");
  };
  const listBox = h("div", { style: "display:flex;flex-direction:column;gap:12px" });
  const draw = () => {
    listBox.replaceChildren(...draft.order.map((pid, idx) => {
      const p = cfg.providers[pid], c = cat[pid];
      const d = draft.providers[pid] = draft.providers[pid] || { enabled: p.enabled, model: p.model, base_url: p.base_url, vision: p.vision, api_key: "" };
      const key = h("input", { class: "field", type: "password", autocomplete: "off", placeholder: p.has_key ? `Chave salva (${p.key_hint}) — deixe vazio para manter` : (c.no_key ? "Não precisa de chave" : "Cole sua chave de API aqui"), oninput: e => d.api_key = e.target.value });
      const model = h("input", { class: "field", list: "m_" + pid, value: d.model, oninput: e => d.model = e.target.value });
      const dl = h("datalist", { id: "m_" + pid }, ...c.models.map(m => h("option", { value: m })));
      const base = h("input", { class: "field", value: d.base_url, oninput: e => d.base_url = e.target.value });
      const vis = h("select", { class: "field", onchange: e => d.vision = e.target.value }, ...[["auto", "Detectar sozinho"], ["yes", "Sim, lê imagens"], ["no", "Não lê imagens"]].map(([v, t]) => h("option", { value: v, selected: d.vision === v }, t)));
      const status = h("span", { class: "muted" });
      const withSave = async fn => { // salva rascunho deste provedor antes de testar
        await saveProviders(draft, true);
        try { await fn(); } catch (e) { status.textContent = "✗ " + e.message; status.style.color = "var(--red)"; }
      };
      return h("div", { class: "pcard" + (draft.primary === pid ? " primary" : "") },
        h("h4", {}, c.label, costChip(pid, d.model ? { model: d.model } : p),
          draft.primary === pid ? h("span", { class: "chip green" }, "principal") : h("span", { class: "chip" }, `reserva ${idx}`),
          h("span", { class: "grow" }),
          h("button", { class: "btn sm", disabled: idx === 0, title: "Subir na ordem de fallback", onclick: () => { [draft.order[idx - 1], draft.order[idx]] = [draft.order[idx], draft.order[idx - 1]]; if (idx === 1 && false) {} draw(); } }, "↑"),
          h("button", { class: "btn sm", disabled: idx === draft.order.length - 1, title: "Descer", onclick: () => { [draft.order[idx + 1], draft.order[idx]] = [draft.order[idx], draft.order[idx + 1]]; draw(); } }, "↓")),
        h("div", { class: "muted" }, c.note, " ", h("a", { href: c.key_url, target: "_blank", rel: "noopener noreferrer", style: "color:var(--green2)" }, c.no_key ? "Baixar/instalar" : "Obter chave")),
        h("div", { class: "row" },
          h("label", { class: "switch" }, h("input", { type: "checkbox", checked: d.enabled, onchange: e => d.enabled = e.target.checked }), "Habilitada"),
          h("label", { class: "switch" }, h("input", { type: "radio", name: "primary", checked: draft.primary === pid, onchange: () => { draft.primary = pid; draw(); } }), "Provedor principal")),
        c.no_key ? null : h("label", { class: "fl" }, "Chave de API", key),
        h("div", { class: "row" }, h("label", { class: "fl" }, "Modelo", model, dl), h("label", { class: "fl" }, "Lê imagens?", vis)),
        S.mode === "saas" ? null : h("details", {}, h("summary", { class: "muted", style: "cursor:pointer" }, "Endereço do servidor (avançado)"), h("label", { class: "fl" }, "URL base", base)),
        p.shared_key ? h("div", { class: "muted" }, "✓ O site já oferece uma chave compartilhada gratuita para este provedor — você pode usá-la sem cadastrar a sua (há limite diário por usuário).") : null,
        h("div", { class: "q-actions" },
          h("button", { class: "btn sm", onclick: () => withSave(async () => { status.textContent = "Testando…"; const r = await api("/api/settings/test/" + pid, { method: "POST", body: {} }); status.textContent = "✓ Funcionando (resposta: " + r.reply + ")"; status.style.color = "var(--green2)"; }) }, "Testar conexão"),
          h("button", { class: "btn sm", onclick: () => withSave(async () => { status.textContent = "Buscando…"; const r = await api("/api/settings/models/" + pid); dl.replaceChildren(...r.models.map(m => h("option", { value: m }))); status.textContent = `✓ ${r.models.length} modelos disponíveis (clique no campo Modelo para ver)`; status.style.color = "var(--green2)"; }) }, "Listar modelos"),
          status));
    }));
  };
  draw();
  const paid = h("input", { type: "checkbox", checked: draft.allow_paid });
  paid.addEventListener("change", () => {
    if (paid.checked && !confirm("ATENÇÃO: serviços pagos (Claude, ChatGPT, DeepSeek e modelos pagos do OpenRouter) são cobrados por uso diretamente pelo provedor, no seu cartão/saldo. Este programa não controla o valor cobrado. Deseja permitir o uso de serviços pagos?")) paid.checked = false;
    draft.allow_paid = paid.checked;
  });
  const autoBox = h("input", { type: "checkbox", checked: S.auto, onchange: e => { S.auto = e.target.checked; try { localStorage.setItem("auto", S.auto ? "1" : "0"); } catch (x) {} } });
  const consentBox = h("input", { type: "checkbox", checked: !!cfg.auto_consent });
  const lim = cfg.limits;
  const li = (k, label) => h("label", { class: "fl" }, label, h("input", { class: "field", type: "number", min: 1, value: lim[k], oninput: e => lim[k] = parseInt(e.target.value || "1", 10) }));
  const ret = h("input", { class: "field", type: "number", min: 0, value: cfg.retention_days, oninput: e => cfg.retention_days = parseInt(e.target.value || "0", 10) });
  const tokenOut = h("div", {});
  const genToken = async () => {
    try {
      const st = await api("/api/ext/token");
      if (st.has_token && !confirm("Já existe um token. Gerar outro invalida o anterior (a extensão precisará ser reconectada). Continuar?")) return;
      const r = await api("/api/ext/token", { method: "POST", body: {} });
      const inp = h("input", { class: "field", readonly: true, value: r.token, onclick: e => e.target.select() });
      tokenOut.replaceChildren(
        h("label", { class: "fl" }, "Seu token (aparece só agora — copie!)", inp),
        h("div", { class: "q-actions" }, h("button", { class: "btn sm", onclick: e => navigator.clipboard.writeText(r.token).then(() => e.target.textContent = "✓ Copiado") }, "Copiar token")),
        h("div", { class: "muted" }, "Endereço para colar na extensão: ", h("b", {}, location.origin)));
    } catch (e) { toast(e.message, true); }
  };
  const revokeToken = async () => { try { await api("/api/ext/token", { method: "DELETE" }); tokenOut.replaceChildren(); toast("Token revogado: a extensão perdeu o acesso."); } catch (e) { toast(e.message, true); } };
  const body = [
    h("div", { class: "alert info" }, (S.mode === "saas" ? "Suas chaves ficam criptografadas no servidor, só na sua conta, e nunca são mostradas de novo. " : "Suas chaves ficam salvas só neste computador (pasta “dados”) e nunca são mostradas de novo. ") + "Priorize as opções gratuitas (Groq, Gemini, OpenRouter “:free”). A ordem abaixo é a ordem do fallback automático: se a principal falhar, o programa tenta a seguinte."),
    listBox,
    h("div", { class: "sec-title" }, "Automático"),
    h("label", { class: "switch" }, autoBox, "Modo automático: ao anexar um arquivo, identificar as questões e responder tudo sozinho (usa o estilo salvo em “Personalizar respostas”)"),
    h("label", { class: "switch" }, consentBox, "Autorizar de antemão o envio para as IAs habilitadas (não perguntar a cada documento). Só marque se você confia nas IAs listadas."),
    h("div", { class: "muted" }, cfg.ocr ? "✓ Leitor de imagens local (OCR) instalado: IAs que só leem texto também resolvem prints e digitalizados (com pequenas perdas de acento)." : "Leitor de imagens local (OCR) não instalado: prints e digitalizados só funcionam com IA que lê imagens (Gemini, Claude, ChatGPT…). Veja o LEIA-ME, seção “Leitor de imagens”."),
    h("div", { class: "sec-title" }, "Cobranças"),
    h("label", { class: "switch" }, paid, "Permitir serviços PAGOS (por padrão ficam bloqueados — nada é cobrado sem esta autorização)"),
    h("div", { class: "sec-title" }, "Limites de consumo"),
    h("div", { class: "row" }, li("requests_per_day", "Chamadas por dia (todas as IAs)"), li("requests_per_doc", "Chamadas por documento"), li("max_output_tokens", "Tamanho máximo de cada resposta (tokens)")),
    h("div", { class: "sec-title" }, "Extensão do Chrome"),
    h("div", { class: "muted" }, "A extensão lê a página (ou o trecho selecionado) e mostra as respostas num painel lateral. Ela se conecta com um token pessoal."),
    h("div", { class: "q-actions" }, h("button", { class: "btn sm", onclick: genToken }, "Gerar token da extensão"), h("button", { class: "btn sm danger", onclick: revokeToken }, "Revogar token")),
    tokenOut,
    h("div", { class: "sec-title" }, "Privacidade"),
    h("label", { class: "fl" }, "Apagar documentos automaticamente após (dias; 0 = nunca)", ret),
    h("div", {}, h("button", { class: "btn danger sm", onclick: clearAll }, "Apagar todos os documentos e histórico agora")),
  ];
  const save = h("button", { class: "btn primary", onclick: async () => {
    try { await saveProviders(draft, false, { limits: lim, retention_days: cfg.retention_days, auto_consent: consentBox.checked }); toast("Configurações salvas."); closeModal(); refreshUsage(); }
    catch (e) { toast(e.message, true); }
  } }, "Salvar");
  modal("Configurações de IA", body, [h("button", { class: "btn", onclick: closeModal }, "Fechar"), save], true);
}
async function saveProviders(draft, quiet, extra) {
  const providers = {};
  for (const [pid, d] of Object.entries(draft.providers)) providers[pid] = { enabled: d.enabled, model: d.model, base_url: d.base_url, vision: d.vision, api_key: d.api_key || undefined };
  const body = Object.assign({ providers, primary: draft.primary, fallback_order: draft.order.filter(p => p !== draft.primary), allow_paid: draft.allow_paid }, extra || {});
  const r = await api("/api/settings", { method: "PUT", body });
  S.settings = r;
  for (const d of Object.values(draft.providers)) d.api_key = "";
  Object.entries(r.providers).forEach(([pid, p]) => { if (S.settings.providers[pid]) S.settings.providers[pid].has_key = p.has_key; });
  return r;
}
async function clearAll() {
  if (!confirm("Apagar TODOS os documentos, respostas e o histórico? Isso não pode ser desfeito.")) return;
  await api("/api/docs", { method: "DELETE" });
  S.doc = null; render(); refreshHistory(); toast("Tudo apagado.");
}

/* ===== renderização ===== */
function render() { renderDoc(true); }
async function renderDoc(full) {
  const d = S.doc;
  $("#empty").hidden = !!d; $("#work").hidden = !d;
  const busy = d && ["analyzing", "answering", "reviewing", "paused"].includes(d.status);
  $("#btnAnswerAll").disabled = !d || busy || !d.questions.length;
  $("#btnReview").disabled = !d || busy || !d.questions.some(q => q.answer);
  $("#btnPause").disabled = !busy;
  $("#btnPause").textContent = d && d.status === "paused" ? "▶ Retomar processamento" : "⏸ Pausar processamento";
  $("#btnPrefs").disabled = false;
  $("#btnDownload").disabled = !d || busy || !d.questions.some(q => q.answer);
  if (!d) return;
  const sig = JSON.stringify([d.id, d.updated, d.status, d.busy]);
  if (!full && sig === S.lastSig) return;
  S.lastSig = sig;
  $("#docName").textContent = d.name;
  const [stxt, scls] = STATUS[d.status] || [d.status, ""];
  const chip = $("#docStatus"); chip.textContent = stxt; chip.className = "chip " + scls;
  const answered = d.questions.filter(q => q.answer).length;
  $("#docMeta").textContent = `${d.kind.toUpperCase()} · ${(d.size / 1024).toFixed(0)} KB · ${d.pages.length} ${d.virtual_pages ? "bloco(s) de texto" : "página(s)"}`;
  $("#qCount").textContent = d.questions.length ? `${answered}/${d.questions.length} respondidas` : "";
  // progresso
  const pr = d.progress || {}, pb = $("#progressBox");
  pb.hidden = !busy;
  if (busy) {
    const pct = pr.total ? Math.round(100 * pr.done / pr.total) : (d.status === "analyzing" ? 8 : 0);
    $("#progressMsg").textContent = d.status === "paused" ? "Pausado — clique em “Retomar processamento”" : (pr.message || "Processando…");
    $("#progressPct").textContent = pr.total ? `${pr.done}/${pr.total} · ${pct}%` : "";
    $("#progressBar").style.width = Math.max(pct, 4) + "%";
    $(".bar", pb).classList.toggle("paused", d.status === "paused");
  }
  const ab = $("#alertBox");
  if (d.error && !busy) { ab.hidden = false; ab.className = "alert"; ab.textContent = d.error; }
  else if (!busy && pr.message && ["analyze", "review"].includes(pr.phase)) { ab.hidden = false; ab.className = "alert info"; ab.textContent = pr.message; }
  else ab.hidden = true;
  if (full || !$("#preview").firstChild) await renderPreview(d);
  if (full) S.enterList = true;
  renderQuestions(d);
}
async function renderPreview(d) {
  const box = $("#preview");
  if (d.kind === "pdf") box.replaceChildren(h("iframe", { src: `/api/docs/${d.id}/file#toolbar=0`, title: "Pré-visualização do PDF" }), h("div", { class: "muted", style: "padding:8px" }, "Sem pré-visualização? ", h("a", { href: `/api/docs/${d.id}/file`, target: "_blank", rel: "noopener", style: "color:var(--green2)" }, "abrir o original em outra aba")));
  else if (d.kind === "image") box.replaceChildren(h("img", { src: `/api/docs/${d.id}/page/1.png`, alt: "Imagem enviada" }));
  else { try { const t = await api(`/api/docs/${d.id}/text`); box.replaceChildren(h("pre", {}, t.text)); } catch (e) { box.textContent = "Sem pré-visualização."; } }
}
function renderQuestions(d) {
  const box = $("#questions");
  const f = document.activeElement;
  if (f && box.contains(f) && f.tagName === "TEXTAREA") return;   // não atrapalha quem está digitando
  if (!d.questions.length) {
    box.replaceChildren(h("div", { class: "muted" }, ["analyzing"].includes(d.status) ? "Lendo o documento…" : "Nenhuma questão identificada ainda. Clique em “identificar questões” ou personalize e responda."));
    return;
  }
  box.classList.toggle("enter", S.enterList === true); S.enterList = false;
  const busyDoc = d.busy || ["analyzing", "answering", "reviewing", "paused"].includes(d.status);
  box.replaceChildren(...d.questions.map(q => {
    const a = q.answer, letter = a && a.letter ? a.letter.toUpperCase() : "";
    const conf = a && !a.skipped ? Math.round((a.confidence || 0) * 100) : null;
    const chips = [h("span", { class: "chip" }, TYPES[q.type] || q.type), h("span", { class: "chip" }, "pág. " + q.page)];
    if (q.status !== "ok") chips.push(h("span", { class: "chip amber" }, q.status));
    if (q.state === "working") chips.push(h("span", { class: "chip amber" }, h("span", { class: "spin" }), " respondendo"));
    if (conf !== null) chips.push(h("span", { class: "chip " + (conf >= 75 ? "green" : conf >= 50 ? "amber" : "red") }, "confiança " + conf + "%"));
    if (a && a.edited) chips.push(h("span", { class: "chip" }, "editada por você"));
    if (a && a.review) { const r = a.review.status; if (r === "ok") chips.push(h("span", { class: "chip green" }, "revisada ✓")); else if (r === "corrigida") chips.push(h("span", { class: "chip amber" }, "corrigida na revisão")); else if (r === "duvida") chips.push(h("span", { class: "chip amber" }, "dúvida na revisão")); }
    if (a && a.verification && a.verification.status === "ok") chips.push(h("span", { class: "chip green" }, "cálculo conferido ✓"));
    if (a && a.second_opinion) chips.push(h("span", { class: "chip " + (a.second_opinion.agree === false ? "red" : "green") }, a.second_opinion.agree === false ? "2ª análise discorda" : a.second_opinion.agree ? "2ª análise confirma" : "2ª análise feita"));
    const instr = h("textarea", { class: "instr", rows: 1, placeholder: "Instrução para esta questão (ex.: responda em 3 linhas)…" }); instr.value = q.custom_instruction || "";
    instr.addEventListener("change", async () => { try { S.doc = await api(`/api/docs/${d.id}/questions/${q.id}`, { method: "PUT", body: { custom_instruction: instr.value } }); toast("Instrução salva. Use “Refazer questão” para aplicar."); } catch (e) { toast(e.message, true); } });
    const ansEl = a ? h("div", { class: "ans" + (a.skipped ? " skip" : "") }, a.text) : (q.state === "error" ? h("div", { class: "ans err" }, q.error || "Erro") : null);
    return h("div", { class: "q" + (q.state === "working" ? " working" : "") },
      h("div", { class: "q-head" }, h("b", {}, "Questão " + q.number), ...chips),
      q.context ? h("div", { class: "ctx" }, q.context) : null,
      h("div", { class: "stmt" }, q.statement),
      q.note ? h("div", { class: "note" }, "⚠ " + q.note) : null,
      q.alternatives.length ? h("div", { class: "alts" }, ...q.alternatives.map(al => h("div", { class: "alt" + (letter && al.letter.toUpperCase() === letter && q.type !== "verdadeiro_falso" ? " ok" : "") }, `${al.letter}) ${al.text}`))) : null,
      ansEl,
      a && a.doubt ? h("div", { class: "note" }, "⚠ " + a.doubt) : null,
      a && a.second_opinion && a.second_opinion.agree !== true ? h("div", { class: "note" }, "2ª análise (" + (a.second_opinion.provider || "?") + "): " + a.second_opinion.text) : null,
      a && a.provider ? h("div", { class: "muted", style: "margin-top:4px" }, `Respondida por ${a.provider} · ${a.model}`) : null,
      instr,
      h("div", { class: "q-actions" },
        h("button", { class: "btn sm", disabled: busyDoc, onclick: () => openEdit(q) }, "✎ Editar resposta"),
        h("button", { class: "btn sm", disabled: busyDoc, onclick: () => redo(q, false) }, "↻ Refazer questão"),
        a && !a.skipped ? h("button", { class: "btn sm", disabled: busyDoc, title: "Nova análise independente (de preferência por outra IA)", onclick: () => redo(q, true) }, "⚖ Segunda análise") : null));
  }));
}

/* ===== eventos ===== */
$("#btnAttach").onclick = () => $("#fileInput").click();
$("#fileInput").onchange = e => { upload(e.target.files[0]); e.target.value = ""; };
$("#dropzone").onclick = () => $("#fileInput").click();
["dragenter", "dragover"].forEach(ev => document.addEventListener(ev, e => { e.preventDefault(); $("#dropzone").classList.add("over"); }));
["dragleave", "drop"].forEach(ev => document.addEventListener(ev, e => { e.preventDefault(); if (ev === "drop" || e.target === document.documentElement) $("#dropzone").classList.remove("over"); }));
document.addEventListener("drop", e => { const f = e.dataTransfer.files[0]; if (f) upload(f); });
document.addEventListener("paste", e => {
  const tag = (e.target.tagName || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || $("#modalRoot").firstChild) return;
  const txt = (e.clipboardData && e.clipboardData.getData("text")) || "";
  if (txt.trim().length >= 10 && !((e.clipboardData.items || [])[0] || {}).type?.startsWith("image/")) { e.preventDefault(); openPaste(txt); }
});
document.addEventListener("paste", e => { const it = [...(e.clipboardData || {}).items || []].find(i => i.type.startsWith("image/")); if (it) { const f = it.getAsFile(); upload(new File([f], "captura-de-tela.png", { type: f.type })); } });
$("#btnPrefs").onclick = () => openPrefs(false);
$("#btnAnswerAll").onclick = answerAll;
$("#btnPause").onclick = pauseResume;
$("#btnReview").onclick = reviewAll;
$("#btnSettings").onclick = openSettings;
$("#btnClearAll").onclick = clearAll;
$("#btnIdentify").onclick = () => identify(false);
$("#btnCancel").onclick = async () => { try { await api(`/api/docs/${S.doc.id}/cancel`, { method: "POST", body: {} }); toast("Cancelando…"); } catch (e) { toast(e.message, true); } };
$("#btnDownload").onclick = e => { e.stopPropagation(); $("#dlMenu").classList.toggle("open"); };
document.addEventListener("click", () => $("#dlMenu").classList.remove("open"));
$("#dlMenu").querySelectorAll("button").forEach(b => b.onclick = () => download(b.dataset.fmt));
document.addEventListener("keydown", e => { if (e.key === "Escape") closeModal(); });

/* ===== colar texto ===== */
function openPaste(prefill) {
  const ta = h("textarea", { class: "field paste-area", placeholder: "Cole aqui as questões (com enunciados e alternativas)…" });
  ta.value = prefill || "";
  const count = h("span", { class: "muted" });
  const go = h("button", { class: "btn primary", disabled: true, onclick: () => { const t = ta.value.trim(); closeModal(); upload(new File([t], "texto-colado.txt", { type: "text/plain" })); } }, "Continuar");
  const upd = () => { const n = ta.value.trim().length; count.textContent = n ? `${n} caracteres` : ""; go.disabled = n < 10; };
  ta.addEventListener("input", upd); upd();
  modal("Colar texto", [h("div", { class: "muted" }, "Cole o texto das atividades. Ele será tratado como um arquivo de texto: você confere as questões identificadas e autoriza o envio à IA antes de qualquer coisa."), ta, count],
    [h("button", { class: "btn", onclick: closeModal }, "Cancelar"), go]);
  setTimeout(() => ta.focus(), 60);
}
$("#btnPaste").onclick = () => openPaste();
$("#btnPaste2").onclick = e => { e.stopPropagation(); openPaste(); };

/* ===== contas (modo site/SaaS) ===== */
function showAuth(info) {
  info = info || S.meInfo || {};
  let mode = "login";
  const email = h("input", { class: "field", type: "email", autocomplete: "email", placeholder: "voce@email.com" });
  const pass = h("input", { class: "field", type: "password", autocomplete: "current-password", placeholder: "Senha (mínimo 8 caracteres)" });
  const invite = h("input", { class: "field", placeholder: "Código de convite" });
  const msg = h("div", { class: "alert", hidden: true });
  const go = h("button", { class: "btn primary", onclick: submit }, "Entrar");
  const tabs = h("div", { class: "tabs seg" });
  const draw = () => {
    tabs.replaceChildren(...[["login", "Entrar"], ["signup", "Criar conta"]].filter(([m]) => m === "login" || info.signup !== false).map(([m, t]) =>
      h("label", {}, h("input", { type: "radio", name: "am", checked: mode === m, onchange: () => { mode = m; go.textContent = m === "login" ? "Entrar" : "Criar conta"; invite.hidden = !(m === "signup" && info.invite); pass.autocomplete = m === "login" ? "current-password" : "new-password"; } }), h("span", {}, t))));
  };
  draw(); invite.hidden = true;
  async function submit() {
    msg.hidden = true; go.disabled = true;
    try {
      const r = await fetch("/api/auth/" + mode, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email: email.value, password: pass.value, invite: invite.value }) });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || "Erro");
      location.reload();
    } catch (e) { msg.textContent = e.message; msg.hidden = false; go.disabled = false; }
  }
  [email, pass, invite].forEach(i => i.addEventListener("keydown", e => { if (e.key === "Enter") submit(); }));
  const ov = h("div", { class: "overlay" }, h("div", { class: "modal", style: "width:min(440px,100%)" },
    h("div", { class: "m-head", style: "justify-content:center;background:#000;border-radius:20px 20px 0 0" }, h("img", { class: "auth-logo", src: "/static/logo.png", alt: "Automatic Study System" })),
    h("div", { class: "m-body" }, tabs, h("label", { class: "fl" }, "E-mail", email), h("label", { class: "fl" }, "Senha", pass), invite, msg,
      h("div", { class: "auth-note" }, "Seus documentos ficam guardados no servidor deste site, só na sua conta, e são apagados automaticamente após alguns dias. Eles só são enviados à IA depois que você autorizar.")),
    h("div", { class: "m-foot" }, go)));
  $("#modalRoot").replaceChildren(ov);
  setTimeout(() => email.focus(), 50);
}
async function logout() { await fetch("/api/auth/logout", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }); location.reload(); }
async function deleteAccount() {
  if (!confirm("Excluir sua conta e TODOS os seus documentos e chaves? Isso não pode ser desfeito.")) return;
  const pw = prompt("Digite sua senha para confirmar:");
  if (pw == null) return;
  try { await api("/api/me", { method: "DELETE", body: { password: pw } }); location.reload(); } catch (e) { toast(e.message, true); }
}
$("#btnLogout").onclick = logout;
$("#btnDeleteAccount").onclick = deleteAccount;

(async function boot() {
  try {
    const r = await fetch("/api/me"); S.meInfo = await r.json();
    S.mode = S.meInfo.mode; S.user = S.meInfo.user;
    document.body.dataset.mode = S.mode;
    if (S.mode === "saas") {
      if (!S.user) { renderDoc(true); return showAuth(S.meInfo); }
      $("#userBox").hidden = false; $("#userEmail").textContent = S.user.email;
    }
  } catch (e) {}
  refreshHistory(); refreshUsage(); renderDoc(true);
})();

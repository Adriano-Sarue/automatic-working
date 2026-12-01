"use strict";
const $ = s => document.querySelector(s);
const h = (tag, attrs = {}, ...kids) => { const e = document.createElement(tag); for (const [k, v] of Object.entries(attrs)) { if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else if (v !== false && v != null) e.setAttribute(k, v); } for (const c of kids.flat()) if (c != null && c !== false) e.append(c.nodeType ? c : document.createTextNode(String(c))); return e; };
let CFG = { server: "", token: "" };
let BUSY = false;
const params = new URLSearchParams(location.search);   // ?tabId=N permite apontar a aba (usado nos testes)

/* ---------- armazenamento / API ---------- */
async function loadCfg() { const r = await chrome.storage.local.get(["server", "token", "prefs", "shot"]); CFG.server = r.server || ""; CFG.token = r.token || ""; return r; }
async function api(path, opts = {}) {
  const o = { method: opts.method || "GET", headers: { Authorization: "Bearer " + CFG.token } };
  if (opts.form) o.body = opts.form; else if (opts.body !== undefined) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(opts.body); }
  let r; try { r = await fetch(CFG.server + path, o); } catch (e) { throw { message: "Não consegui falar com " + CFG.server + ". Ele está no ar? A permissão para esse endereço foi concedida?" }; }
  let j = null; try { j = await r.json(); } catch (e) {}
  if (!r.ok) throw { status: r.status, message: (j && j.error) || "Erro " + r.status, data: j };
  return j;
}
const normServer = s => { s = s.trim().replace(/\/+$/, ""); if (!/^https?:\/\//.test(s)) s = "https://" + s; return s; };

/* ---------- configuração ---------- */
function show(view) { $("#vSettings").hidden = view !== "settings"; $("#vMain").hidden = view !== "main"; }
async function saveCfg() {
  const msg = $("#cfgMsg"); msg.hidden = true;
  try {
    const server = normServer($("#inServer").value), token = $("#inToken").value.trim();
    if (!token.startsWith("rs_")) throw { message: "O token começa com “rs_”. Gere um em Configurações → Extensão do Chrome." };
    const origin = new URL(server).origin + "/*";
    const ok = await chrome.permissions.contains({ origins: [origin] }) || await chrome.permissions.request({ origins: [origin] });
    if (!ok) throw { message: "Sem permissão para acessar esse endereço. Clique em Permitir quando o Chrome perguntar." };
    CFG = { server, token };
    const me = await api("/api/me");
    await chrome.storage.local.set({ server, token });
    msg.className = "msg ok"; msg.textContent = "Conectado" + (me.user ? " como " + me.user.email : "") + "."; msg.hidden = false;
    setTimeout(() => show("main"), 700);
  } catch (e) { msg.className = "msg"; msg.textContent = e.message || String(e); msg.hidden = false; }
}

/* ---------- leitura da página ---------- */
async function targetTab() {
  if (params.get("tabId")) return chrome.tabs.get(+params.get("tabId"));
  const [t] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  return t;
}
function pageExtractor() {   // roda DENTRO da página
  const sel = String(window.getSelection ? window.getSelection() : "").trim();
  if (sel.length > 20) return { selection: true, text: sel.slice(0, 60000), title: document.title };
  const body = document.body ? document.body.innerText : "";
  // inclui o texto alternativo de imagens (úteis em questões com figuras)
  const alts = [...document.images].map(i => i.alt).filter(a => a && a.length > 3).slice(0, 30);
  return { selection: false, text: (body + (alts.length ? "\n\n[Imagens: " + alts.join(" | ") + "]" : "")).slice(0, 60000), title: document.title };
}
async function readPage(tab, forceShot) {
  if (!tab || !tab.id) throw { message: "Nenhuma aba ativa encontrada." };
  if (/^(chrome|chrome-extension|edge|about|devtools):|^https:\/\/chromewebstore\.google\.com/.test(tab.url || "")) throw { message: "O Chrome não permite ler esta página (páginas internas e a Chrome Web Store). Abra a página com as questões." };
  let frames;
  try { frames = await chrome.scripting.executeScript({ target: { tabId: tab.id, allFrames: true }, func: pageExtractor }); }
  catch (e) { throw { needAccess: true, message: "Sem acesso a esta aba. Clique no ícone da extensão enquanto estiver nela, ou use “Permitir em todos os sites”." }; }
  const parts = frames.map(f => f.result).filter(r => r && r.text && r.text.trim().length > 0);
  const sel = parts.find(p => p.selection);
  let text = sel ? sel.text : parts.map(p => p.text.trim()).filter((t, i, a) => a.indexOf(t) === i).join("\n\n----\n\n");
  text = text.replace(/\n{3,}/g, "\n\n").trim();
  const title = (parts[0] && parts[0].title) || tab.title || "pagina";
  if (forceShot || text.length < 200) {
    let url;
    try { url = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "png" }); }
    catch (e) { if (!forceShot && text.length > 20) return { kind: "text", text, title }; throw { needAccess: true, message: "Não consegui capturar a tela desta aba. Clique no ícone da extensão enquanto estiver nela." }; }
    const blob = await (await fetch(url)).blob();
    return { kind: "image", blob, url, title };
  }
  return { kind: "text", text, title, selection: !!sel };
}

/* ---------- fluxo ---------- */
function setStatus(msg, pct, bad) {
  const s = $("#status"); s.hidden = !msg; s.replaceChildren();
  if (!msg) return;
  s.append(h("div", { style: bad ? "color:var(--red)" : "" }, msg));
  if (pct != null) s.append(h("div", { class: "bar" }, h("i", { style: `width:${Math.max(5, pct)}%` })));
}
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function waitDoc(id, okStatuses, label) {
  for (;;) {
    const d = await api("/api/docs/" + id);
    if (okStatuses.includes(d.status) && !d.busy) return d;
    if (d.status === "error") throw { message: d.error || "Erro ao processar." };
    const p = d.progress || {};
    setStatus(`${label} ${p.message || ""}`, p.total ? 100 * p.done / p.total : null);
    await sleep(800);
  }
}
async function start() {
  if (BUSY) return; BUSY = true; $("#btnRead").disabled = true;
  $("#results").replaceChildren(); $("#confirm").hidden = true;
  try {
    setStatus("Lendo a página…", 5);
    const page = await readPage(await targetTab(), $("#chkShot").checked);
    setStatus("Preparando…", 10);
    const form = new FormData();
    if (page.kind === "text") form.append("file", new File([`Página: ${page.title}\n\n${page.text}`], "pagina.txt", { type: "text/plain" }));
    else form.append("file", new File([page.blob], "captura.png", { type: "image/png" }));
    const doc = await api("/api/docs", { method: "POST", form });
    const info = await api(`/api/docs/${doc.id}/consent-info`);
    setStatus(null);
    await askConfirm(doc, info, page);
  } catch (e) {
    setStatus(e.message || String(e), null, true);
    if (e.needAccess) $("#status").append(h("div", { class: "actions" }, h("button", { onclick: allowAll }, "Permitir em todos os sites")));
    BUSY = false; $("#btnRead").disabled = false;
  }
}
async function allowAll() {
  const ok = await chrome.permissions.request({ origins: ["<all_urls>"] });
  setStatus(ok ? "Permissão concedida. Clique em “Ler esta página” de novo." : "Permissão negada.", null, !ok);
}
function finish() { BUSY = false; $("#btnRead").disabled = false; }
function askConfirm(doc, info, page) {
  const box = $("#confirm"); box.hidden = false; box.replaceChildren();
  const usable = info.providers.filter(p => !p.blocked);
  const cancel = async () => { box.hidden = true; try { await api("/api/docs/" + doc.id, { method: "DELETE" }); } catch (e) {} finish(); };
  box.append(h("div", { class: "card" },
    h("h4", {}, page.kind === "image" ? "Será enviada uma captura de tela" : (page.selection ? "Será enviado o trecho selecionado" : "Será enviado o texto desta página")),
    h("div", { class: "preview" }, page.kind === "image" ? h("img", { src: page.url }) : page.text.slice(0, 700) + (page.text.length > 700 ? "…" : "")),
    h("div", { class: "muted small", style: "margin-top:8px" }, "O conteúdo acima será enviado para:"),
    ...info.providers.map(p => h("div", { class: "prov" }, h("b", {}, p.label), h("span", { class: "muted" }, p.model), h("span", { class: "grow" }),
      p.blocked ? h("span", { class: "chip r" }, "PAGO · bloqueado") : p.paid ? h("span", { class: "chip a" }, "PAGO") : h("span", { class: "chip g" }, p.local ? "local" : "gratuito"))),
    usable.length ? null : h("div", { class: "msg" }, "Nenhuma IA habilitada. Configure uma no site (⚙ Configurações de IA)."),
    h("div", { class: "muted small" }, `Estimativa: ~${info.estimate_requests} chamadas.`),
    h("div", { class: "actions" },
      h("button", { class: "primary", disabled: !usable.length, onclick: () => { box.hidden = true; run(doc); } }, "Autorizar e responder"),
      h("button", { onclick: cancel }, "Cancelar"))));
}
async function run(doc) {
  try {
    const prefs = { length: $("#pLength").value, register: $("#pRegister").value, only_alternatives: $("#pOnly").checked,
      step_by_step: $("#pSteps").checked, explanations: $("#pExpl").checked, auto_review: false, batch: $("#pBatch").checked };
    chrome.storage.local.set({ prefs, shot: $("#chkShot").checked, del: $("#pDelete").checked });
    await api(`/api/docs/${doc.id}/analyze`, { method: "POST", body: { consent: true } });
    let d = await waitDoc(doc.id, ["analyzed"], "Identificando questões…");
    if (!d.questions.length) { setStatus("Não encontrei questões nesta página. Tente selecionar o trecho com as questões, ou use a captura de tela.", null, true); return await maybeDelete(doc.id); }
    await api(`/api/docs/${doc.id}/answer`, { method: "POST", body: { prefs, consent: true } });
    d = await waitDoc(doc.id, ["done"], "Respondendo…");
    setStatus(null); render(d);
    await maybeDelete(doc.id, d);
  } catch (e) { setStatus(e.message || String(e), null, true); }
  finally { finish(); }
}
async function maybeDelete(id, d) {
  if ($("#pDelete").checked) { try { await api("/api/docs/" + id, { method: "DELETE" }); if (d) $("#results").append(h("div", { class: "muted small" }, "✓ O documento foi apagado do servidor.")); } catch (e) {} }
  else if (d) $("#results").append(h("div", { class: "actions" }, h("button", { onclick: () => chrome.tabs.create({ url: CFG.server + "/" }) }, "Abrir no site (editar / baixar)")));
}
function render(d) {
  const box = $("#results"); box.replaceChildren();
  const copyAll = h("button", { onclick: () => navigator.clipboard.writeText(d.questions.map(q => `Questão ${q.number}: ${q.answer ? q.answer.text : "—"}`).join("\n\n")).then(() => copyAll.textContent = "✓ Copiado") }, "Copiar todas");
  box.append(h("div", { class: "actions" }, h("b", {}, `${d.questions.length} questão(ões)`), h("span", { class: "grow" }), copyAll));
  for (const q of d.questions) {
    const a = q.answer, conf = a && !a.skipped ? Math.round((a.confidence || 0) * 100) : null;
    box.append(h("div", { class: "card" },
      h("h4", {}, "Questão " + q.number, a && a.letter ? h("span", { class: "chip g" }, "Alternativa " + a.letter) : null,
        conf !== null ? h("span", { class: "chip " + (conf >= 75 ? "g" : conf >= 50 ? "a" : "r") }, conf + "%") : null,
        a && a.verification && a.verification.status === "ok" ? h("span", { class: "chip g" }, "cálculo ✓") : null),
      h("div", { class: "stmt" }, q.statement),
      a ? h("div", { class: "ans" }, a.text) : h("div", { class: "note" }, "Sem resposta."),
      a && a.doubt ? h("div", { class: "note" }, "⚠ " + a.doubt) : null,
      a ? h("div", { class: "actions" }, h("button", { onclick: e => navigator.clipboard.writeText(a.text).then(() => e.target.textContent = "✓ Copiado") }, "Copiar")) : null));
  }
  box.append(h("div", { class: "muted small" }, "Confira as respostas: a IA pode errar."));
}

/* ---------- inicialização ---------- */
$("#btnCfg").onclick = () => { $("#inServer").value = CFG.server; $("#inToken").value = ""; show("settings"); };
$("#btnSave").onclick = saveCfg;
$("#btnRead").onclick = start;
(async () => {
  const r = await loadCfg();
  if (r.prefs) { $("#pLength").value = r.prefs.length || "media"; $("#pRegister").value = r.prefs.register || "natural"; $("#pOnly").checked = !!r.prefs.only_alternatives; $("#pSteps").checked = !!r.prefs.step_by_step; $("#pExpl").checked = r.prefs.explanations !== false; $("#pBatch").checked = r.prefs.batch !== false; }
  $("#chkShot").checked = !!r.shot;
  if (r.del === false) $("#pDelete").checked = false;
  $("#inServer").value = CFG.server;
  show(CFG.server && CFG.token ? "main" : "settings");
})();

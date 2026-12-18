/* Paper Library web UI. Every visible string comes from the i18n catalog (GET /api/i18n), so switching language
   re-renders everything without a reload. Paper titles and notes stay in their original language. */
"use strict";

const $ = (sel) => document.querySelector(sel);
const state = { q: "", tag: "", year: "", sort: "relevance", page: 1, showHidden: false, issue: "", selected: "" };
let S = {};            // UI strings for the current language
let cfg = {};          // /api/settings payload
let facets = { tags: [], years: [] };
let lastResults = null;
let lastPaper = null;
let searchTimer = null;

// ---------- i18n ----------
function t(key, vars) {
  let s = S[key] !== undefined ? S[key] : key;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => (vars[k] !== undefined ? vars[k] : m));
  return s;
}
function tagLabel(tag) {
  return cfg.settings && cfg.settings.translate_tags && S["tag." + tag] ? S["tag." + tag] : tag;
}
async function loadStrings(lang) {
  const r = await api("/api/i18n?lang=" + encodeURIComponent(lang));
  S = r.strings;
  document.documentElement.lang = r.lang;
  document.title = t("ui.app_title");
  document.querySelectorAll("[data-i18n]").forEach((el) => (el.textContent = t(el.dataset.i18n)));
  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => (el.placeholder = t(el.dataset.i18nPlaceholder)));
  document.querySelectorAll("[data-i18n-title]").forEach((el) => (el.title = t(el.dataset.i18nTitle)));
  document.querySelectorAll("[data-i18n-aria]").forEach((el) => el.setAttribute("aria-label", t(el.dataset.i18nAria)));
}

// ---------- API ----------
async function api(url, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  let r;
  try {
    r = await fetch(url, opts);
  } catch (e) {
    showOffline(true);
    throw e;
  }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}

// ---------- helpers ----------
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function markSnippet(s) {
  return esc(s).replace(/\x02/g, "<mark>").replace(/\x03/g, "</mark>");
}
function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) e.setAttribute(k, v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) e.append(k.nodeType ? k : String(k));
  return e;
}
function toast(msg) {
  const box = $("#toast");
  box.textContent = msg;
  box.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (box.hidden = true), 2600);
}
async function copy(text, msg) {
  try {
    await navigator.clipboard.writeText(text);
  } catch (e) {
    const ta = el("textarea", {}, text);
    document.body.append(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
  toast(msg || t("ui.copied"));
}
function authorsShort(a) {
  if (!a || !a.length) return "";
  return a.length > 3 ? a.slice(0, 3).join(", ") + " " + t("ui.and_more_authors", { n: a.length - 3 }) : a.join(", ");
}
function isRaw(summary) {
  return (summary || "").startsWith("Abstract (from");
}

// ---------- theme ----------
function applyTheme() {
  const th = (cfg.settings && cfg.settings.theme) || "system";
  if (th === "system") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.dataset.theme = th;
}

// ---------- URL hash keeps the view (back/forward, reload) ----------
function writeHash() {
  const p = new URLSearchParams();
  if (state.q) p.set("q", state.q);
  if (state.tag) p.set("tag", state.tag);
  if (state.year) p.set("year", state.year);
  if (state.sort !== "relevance") p.set("sort", state.sort);
  if (state.page > 1) p.set("page", state.page);
  if (state.issue) p.set("issue", state.issue);
  if (state.showHidden) p.set("all", "1");
  if (state.selected) p.set("id", state.selected);
  const h = p.toString();
  if (location.hash.slice(1) !== h) history.replaceState(null, "", h ? "#" + h : location.pathname);
}
function readHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  state.q = p.get("q") || "";
  state.tag = p.get("tag") || "";
  state.year = p.get("year") || "";
  state.sort = p.get("sort") || "relevance";
  state.page = parseInt(p.get("page") || "1", 10) || 1;
  state.issue = p.get("issue") || "";
  state.showHidden = p.get("all") === "1";
  state.selected = p.get("id") || "";
}

// ---------- filters ----------
function renderFilters() {
  const tagSel = $("#f-tag");
  tagSel.replaceChildren(el("option", { value: "" }, t("ui.all_tags")));
  const tags = facets.tags.slice().sort((a, b) => b[1] - a[1] || tagLabel(a[0]).localeCompare(tagLabel(b[0])));
  for (const [tag, n] of tags) tagSel.append(el("option", { value: tag }, `${tagLabel(tag)} (${n})`));
  if (state.tag && !facets.tags.some((x) => x[0] === state.tag)) tagSel.append(el("option", { value: state.tag }, tagLabel(state.tag)));
  tagSel.value = state.tag;

  const yearSel = $("#f-year");
  yearSel.replaceChildren(el("option", { value: "" }, t("ui.all_years")));
  for (const [y, n] of facets.years) yearSel.append(el("option", { value: y || "none" }, `${y || t("ui.no_year")} (${n})`));
  yearSel.value = state.year;

  $("#f-sort").value = state.sort;
  if (document.activeElement !== $("#q")) $("#q").value = state.q; // 不打断正在输入的内容

  const dl = $("#tag-list");
  dl.replaceChildren(...facets.tags.map(([tag]) => el("option", { value: tag }, tagLabel(tag))));

  const chip = $("#issue-chip");
  chip.hidden = !state.issue;
  if (state.issue) $("#issue-chip-text").textContent = t("ui.filter_issue", { name: t("issue." + state.issue) });
  $("#btn-clear").hidden = !(state.q || state.tag || state.year || state.issue || state.sort !== "relevance");
}

async function loadFacets() {
  facets = await api("/api/tags");
}

// ---------- results ----------
async function runSearch() {
  writeHash();
  const p = new URLSearchParams({ q: state.q, tag: state.tag, year: state.year, sort: state.sort, page: state.page, issue: state.issue });
  if (state.showHidden) p.set("show_hidden", "1");
  const seq = (runSearch.seq = (runSearch.seq || 0) + 1);
  const res = await api("/api/search?" + p);
  if (seq !== runSearch.seq) return; // 只渲染最新一次搜索
  lastResults = res;
  state.page = res.page;
  renderResults();
}

function renderResults() {
  const res = lastResults;
  if (!res) return;
  const list = $("#list");
  list.replaceChildren();
  for (const r of res.results) {
    const meta = [r.year || "", authorsShort(r.authors), r.venue].filter(Boolean).join(" · ");
    const li = el("li", { class: "item" + (r.id === state.selected ? " selected" : ""), tabindex: "0", "data-id": r.id },
      el("div", { class: "title" }, r.title || r.id),
      meta ? el("div", { class: "meta" }, meta) : null);
    const snip = el("div", { class: "snippet" });
    if (r.snippet) snip.innerHTML = markSnippet(r.snippet);
    else snip.textContent = (r.summary || "").slice(0, 220) + ((r.summary || "").length > 220 ? "…" : "");
    if (snip.textContent) li.append(snip);
    if (r.tags.length) li.append(el("div", { class: "tags" }, r.tags.slice(0, 6).map((g) => el("span", { class: "tag" + (g === state.tag ? " on" : "") }, tagLabel(g)))));
    li.addEventListener("click", () => selectPaper(r.id));
    li.addEventListener("keydown", (e) => { if (e.key === "Enter") selectPaper(r.id); });
    list.append(li);
  }
  $("#empty").hidden = res.results.length > 0;
  const start = res.total ? (res.page - 1) * res.page_size + 1 : 0;
  const end = (res.page - 1) * res.page_size + res.results.length;
  $("#count").textContent = t("ui.results_range", { start, end, total: res.total });
  $("#pageinfo").textContent = t("ui.page", { page: res.page, pages: res.pages });
  $("#prev").disabled = res.page <= 1;
  $("#next").disabled = res.page >= res.pages;
  const note = $("#hidden-note");
  note.hidden = !(res.hidden > 0 || state.showHidden);
  $("#hidden-note-text").textContent = state.showHidden ? t("ui.hidden_shown") : t("ui.hidden_note", { n: res.hidden });
  $("#btn-toggle-hidden").textContent = state.showHidden ? t("ui.hide_again") : t("ui.show_hidden");
  if (state.showHidden && !(cfg.settings.hidden_tags || []).length) note.hidden = true;
}

// ---------- detail ----------
async function selectPaper(id) {
  state.selected = id;
  writeHash();
  document.querySelectorAll("#list .item").forEach((li) => li.classList.toggle("selected", li.dataset.id === id));
  try {
    lastPaper = await api("/api/paper?id=" + encodeURIComponent(id));
  } catch (e) {
    lastPaper = null;
    state.selected = "";
  }
  renderDetail();
}

function linkList(r) {
  const links = [];
  if (r.arxiv) {
    links.push([t("ui.link_arxiv"), "https://arxiv.org/abs/" + r.arxiv]);
    links.push([t("ui.link_pdf"), "https://arxiv.org/pdf/" + r.arxiv]);
  }
  if (r.doi) links.push([t("ui.link_doi"), "https://doi.org/" + r.doi]);
  const seen = new Set(links.map((l) => l[1]));
  for (const u of r.urls || []) {
    if (seen.has(u)) continue;
    let host = t("ui.link_web");
    try { host = new URL(u).hostname.replace(/^www\./, ""); } catch (e) { /* keep label */ }
    links.push([host, u]);
  }
  return links;
}

function renderDetail() {
  const box = $("#detail");
  const r = lastPaper;
  if (!r) {
    box.replaceChildren(el("p", { class: "empty" }, t("ui.select_paper")));
    box.classList.remove("open");
    return;
  }
  box.classList.add("open");
  const dash = t("ui.unknown");
  const facts = el("dl", { class: "facts" },
    el("dt", {}, t("ui.authors")), el("dd", {}, r.authors.length ? r.authors.join(", ") : dash),
    el("dt", {}, t("ui.year")), el("dd", {}, r.year || dash),
    el("dt", {}, t("ui.venue")), el("dd", {}, r.venue || dash),
    el("dt", {}, t("ui.added")), el("dd", {}, r.added || dash),
    el("dt", {}, t("ui.id")), el("dd", { class: "mono" }, r.id));
  const links = linkList(r);
  const summary = el("div", { class: "summary" });
  if (!r.summary) summary.append(el("p", { class: "muted" }, t("ui.no_summary")));
  else {
    if (isRaw(r.summary)) summary.append(el("p", { class: "warn small" }, t("ui.raw_abstract_note")));
    const text = el("p", { class: "summary-text" + (r.summary.length > 900 ? " clamp" : "") }, r.summary);
    summary.append(text);
    if (r.summary.length > 900) {
      const more = el("button", { class: "link" }, t("ui.show_more"));
      more.addEventListener("click", () => {
        const c = text.classList.toggle("clamp");
        more.textContent = c ? t("ui.show_more") : t("ui.show_less");
      });
      summary.append(more);
    }
  }
  box.replaceChildren(
    el("div", { class: "detail-head" },
      el("h2", {}, r.title || r.id),
      el("button", { class: "icon close-detail", title: t("ui.close"), "aria-label": t("ui.close"), onclick: () => { lastPaper = null; state.selected = ""; writeHash(); renderDetail(); renderResults(); } }, "×")),
    facts,
    links.length ? el("div", { class: "links" }, links.map(([label, url]) => el("a", { href: url, target: "_blank", rel: "noopener" }, label + " ↗"))) : null,
    el("h3", {}, t("ui.summary")), summary,
    el("h3", {}, t("ui.findings")),
    r.findings.length ? el("ul", { class: "findings" }, r.findings.map((f) => el("li", {}, f))) : el("p", { class: "muted" }, t("ui.no_findings")),
    el("h3", {}, t("ui.tags")),
    el("div", { class: "tags" }, r.tags.map((g) => el("button", { class: "tag", title: g, onclick: () => setFilter({ tag: g }) }, tagLabel(g)))),
    el("div", { class: "detail-actions" },
      el("button", { onclick: () => copy(r.bibtex) }, t("ui.copy_bibtex")),
      el("button", { onclick: () => copy(r.id) }, t("ui.copy_id")),
      el("button", { onclick: () => openPaperForm(r) }, t("ui.edit"))));
}

// ---------- add / edit ----------
let editingId = null;
function openPaperForm(rec) {
  editingId = rec ? rec.id : null;
  const f = $("#paper-form");
  f.reset();
  $("#paper-form-title").textContent = rec ? t("ui.edit_title") : t("ui.add_title");
  $("#paper-form-note").textContent = rec ? t("ui.edit_note") : t("ui.merge_note");
  $("#paper-form-error").hidden = true;
  if (rec) {
    f.title.value = rec.title || "";
    f.authors.value = (rec.authors || []).join("; ");
    f.year.value = rec.year || "";
    f.venue.value = rec.venue || "";
    f.arxiv.value = rec.arxiv || "";
    f.doi.value = rec.doi || "";
    f.urls.value = (rec.urls || []).join("\n");
    f.summary.value = rec.summary || "";
    f.findings.value = (rec.findings || []).join("\n");
    f.tags.value = (rec.tags || []).join(", ");
  }
  $("#dlg-paper").showModal();
  f.title.focus();
}

async function submitPaperForm(e) {
  e.preventDefault();
  const f = $("#paper-form");
  const err = $("#paper-form-error");
  const rec = {
    title: f.title.value, authors: f.authors.value.split(";"), year: f.year.value.trim(), venue: f.venue.value,
    arxiv: f.arxiv.value.trim(), doi: f.doi.value.trim(), urls: f.urls.value.split("\n"), summary: f.summary.value,
    findings: f.findings.value.split("\n"), tags: f.tags.value.split(","),
  };
  if (!(rec.title.trim() || rec.arxiv || rec.doi)) { err.textContent = t("ui.need_id"); err.hidden = false; return; }
  if (rec.year && !/^\d{4}$/.test(rec.year)) { err.textContent = t("ui.bad_year"); err.hidden = false; return; }
  try {
    let saved;
    if (editingId) {
      saved = (await api("/api/update", { id: editingId, fields: rec })).record;
      toast(t("ui.saved"));
    } else {
      const res = await api("/api/add", rec);
      saved = res.record;
      toast(res.new ? t("ui.added_new", { title: saved.title || saved.id }) : t("ui.merged", { title: saved.title || saved.id }));
    }
    $("#dlg-paper").close();
    await loadFacets();
    renderFilters();
    await runSearch();
    await selectPaper(saved.id);
  } catch (ex) {
    err.textContent = t("ui.error", { msg: ex.message });
    err.hidden = false;
  }
}

// ---------- settings ----------
function renderSettingsForm() {
  const f = $("#settings-form");
  const s = cfg.settings;
  const langSel = $("#s-language");
  langSel.replaceChildren(el("option", { value: "auto" }, t("ui.lang_auto", { name: cfg.system_language_name })));
  for (const [code, name] of Object.entries(cfg.languages)) langSel.append(el("option", { value: code }, name));
  langSel.value = s.language;
  f.theme.value = s.theme;
  f.page_size.value = String(s.page_size);
  if (f.page_size.value !== String(s.page_size)) { f.page_size.append(el("option", {}, String(s.page_size))); f.page_size.value = String(s.page_size); }
  f.translate_tags.checked = !!s.translate_tags;
  f.hidden_tags.value = (s.hidden_tags || []).join(", ");
}

async function saveSettings(changes) {
  const before = cfg.language;
  cfg = await api("/api/settings", changes);
  applyTheme();
  if (cfg.language !== before) await loadStrings(cfg.language);
  renderSettingsForm();
  renderFilters();
  await runSearch();
  renderDetail();
  if ($("#dlg-overview").open) renderOverview();
  toast(t("ui.settings_saved"));
}

// ---------- overview ----------
let lastStats = null;
async function openOverview() {
  lastStats = await api("/api/stats");
  renderOverview();
  if (!$("#dlg-overview").open) $("#dlg-overview").showModal();
}
function renderOverview() {
  const st = lastStats;
  if (!st) return;
  $("#ov-total").textContent = t("ui.total_papers", { n: st.total });
  const q = $("#ov-quality");
  q.replaceChildren(...Object.entries(st.lint).map(([issue, n]) =>
    el("li", {}, el("button", { class: "link" + (n ? "" : " zero"), disabled: n ? false : "disabled",
      onclick: () => { $("#dlg-overview").close(); setFilter({ issue, q: "", tag: "", year: "", showHidden: true }); } },
    el("span", {}, t("issue." + issue)), el("b", {}, t("ui.count", { n }))))));
  const max = Math.max(1, ...st.years.map((y) => y[1]));
  $("#ov-years").replaceChildren(...st.years.map(([y, n]) =>
    el("button", { class: "bar", onclick: () => { $("#dlg-overview").close(); setFilter({ year: y || "none" }); } },
      el("span", { class: "bar-label" }, y || t("ui.no_year")),
      el("span", { class: "bar-track" }, el("span", { class: "bar-fill", style: `width:${(100 * n) / max}%` })),
      el("span", { class: "bar-n" }, String(n)))));
  $("#ov-tags").replaceChildren(...st.tags.map(([g, n]) =>
    el("button", { class: "tag", title: g, onclick: () => { $("#dlg-overview").close(); setFilter({ tag: g }); } }, `${tagLabel(g)} · ${n}`)));
}

// ---------- state changes ----------
function setFilter(changes) {
  Object.assign(state, changes, { page: 1 });
  renderFilters();
  runSearch();
}

async function exportBibtex() {
  const p = new URLSearchParams({ q: state.q, tag: state.tag, year: state.year, sort: state.sort, issue: state.issue });
  if (state.showHidden) p.set("show_hidden", "1");
  const res = await api("/api/bibtex?" + p);
  await copy(res.bibtex, t("ui.export_done", { n: res.count }));
}

// ---------- heartbeat: the server exits ~2 min after the last page is gone ----------
function showOffline(on) { $("#offline").hidden = !on; }
async function heartbeat() {
  try {
    await fetch("/api/heartbeat", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    showOffline(false);
  } catch (e) {
    showOffline(true);
  }
}

// ---------- wiring ----------
function wire() {
  $("#q").addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => setFilter({ q: e.target.value.trim() }), 200);
  });
  $("#f-tag").addEventListener("change", (e) => setFilter({ tag: e.target.value }));
  $("#f-year").addEventListener("change", (e) => setFilter({ year: e.target.value }));
  $("#f-sort").addEventListener("change", (e) => setFilter({ sort: e.target.value }));
  $("#issue-chip-x").addEventListener("click", () => setFilter({ issue: "" }));
  $("#btn-clear").addEventListener("click", () => setFilter({ q: "", tag: "", year: "", issue: "", sort: "relevance" }));
  $("#btn-toggle-hidden").addEventListener("click", () => setFilter({ showHidden: !state.showHidden }));
  $("#prev").addEventListener("click", () => { state.page--; runSearch(); $(".results").scrollTop = 0; });
  $("#next").addEventListener("click", () => { state.page++; runSearch(); $(".results").scrollTop = 0; });
  $("#btn-add").addEventListener("click", () => openPaperForm(null));
  $("#btn-overview").addEventListener("click", openOverview);
  $("#btn-export").addEventListener("click", exportBibtex);
  $("#btn-settings").addEventListener("click", () => { renderSettingsForm(); $("#dlg-settings").showModal(); });
  $("#btn-reconnect").addEventListener("click", () => location.reload());
  $("#paper-form").addEventListener("submit", submitPaperForm);
  document.querySelectorAll("dialog .cancel").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));
  document.querySelectorAll("dialog").forEach((d) => d.addEventListener("click", (e) => { if (e.target === d) d.close(); }));

  const sf = $("#settings-form");
  sf.language.addEventListener("change", () => saveSettings({ language: sf.language.value }));
  sf.theme.addEventListener("change", () => saveSettings({ theme: sf.theme.value }));
  sf.page_size.addEventListener("change", () => saveSettings({ page_size: parseInt(sf.page_size.value, 10) }));
  sf.translate_tags.addEventListener("change", () => saveSettings({ translate_tags: sf.translate_tags.checked }));
  sf.hidden_tags.addEventListener("change", () => saveSettings({ hidden_tags: sf.hidden_tags.value.split(",") }));

  document.addEventListener("keydown", (e) => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
    if (e.key === "/" && !typing && !document.querySelector("dialog[open]")) { e.preventDefault(); $("#q").focus(); $("#q").select(); }
    if (e.key === "Escape" && document.activeElement === $("#q") && $("#q").value) { $("#q").value = ""; setFilter({ q: "" }); }
    if (!typing && !document.querySelector("dialog[open]") && (e.key === "j" || e.key === "k" || e.key === "ArrowDown" || e.key === "ArrowUp")) {
      const items = [...document.querySelectorAll("#list .item")];
      if (!items.length) return;
      let i = items.findIndex((li) => li.dataset.id === state.selected);
      i = e.key === "j" || e.key === "ArrowDown" ? Math.min(items.length - 1, i + 1) : Math.max(0, i - 1);
      e.preventDefault();
      items[i].focus();
      selectPaper(items[i].dataset.id);
    }
  });
  window.addEventListener("hashchange", () => { readHash(); renderFilters(); runSearch(); if (state.selected) selectPaper(state.selected); });
}

async function init() {
  readHash();
  wire();
  try {
    cfg = await api("/api/settings");
    applyTheme();
    await Promise.all([loadStrings(cfg.language), loadFacets()]);
  } catch (e) {
    return;
  }
  renderFilters();
  await runSearch();
  if (state.selected) selectPaper(state.selected);
  heartbeat();
  setInterval(heartbeat, 15000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) heartbeat(); });
}

init();

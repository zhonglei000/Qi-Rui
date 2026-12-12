"use strict";

/* ops-kb v3 · 三栏工作站（按 mock-c）
   左：品牌 / 速记 / 搜索 / 类型胶囊 / 按日期分组列表 / 计数
   中：默认阅读态（md.js 渲染），点「编辑」变 标题 input + 正文 textarea
   右：属性 / 证据链 / 关联 / 变更点（全部从 GET /api/entry 的 meta + body 抽取）
   接口沿用 CONTRACT.md §4；markdown 渲染器在 md.js（window.KBMD）；本文件不写静态 import，便于 node --check。 */

const TYPES = [
  { id: "all", label: "全部" },
  { id: "scratch", label: "随手记" },
  { id: "incident", label: "事故" },
  { id: "problem", label: "问题" },
  { id: "runbook", label: "手册" }
];
const TYPE_LABEL = {
  scratch: "随手记", incident: "事故", problem: "问题", change: "变更",
  runbook: "运行手册", guide: "文档", system: "系统"
};
const TYPE_COLOR = {
  incident: "#b8452e", runbook: "#0f5c55", guide: "#37558c",
  scratch: "#8a847d", problem: "#8a6d2f", change: "#6d4f8c", system: "#8a847d"
};
/* 全站唯一一份状态中文词表：列表徽标 / 右栏信息 / 筛选 / 编辑页都从这里取。 */
const STATUS_LABELS = {
  open: "待处理", mitigated: "已缓解", closed: "已关闭",
  "known-error": "已知问题", fixed: "已修复",
  planned: "已计划", done: "已完成", "rolled-back": "已回滚",
  draft: "草稿", verified: "已验证", deprecated: "已废弃",
  active: "在用", archived: "已归档"
};
const STATUS_TONES = {
  verified: "s-ok", closed: "s-ok", done: "s-ok", fixed: "s-ok", active: "s-ok",
  open: "s-warn", mitigated: "s-warn", planned: "s-warn", "known-error": "s-warn",
  draft: "s-muted", deprecated: "s-muted", archived: "s-muted", "rolled-back": "s-muted"
};
/* 唯一取值出口：scratch 没有状态，返回空串（不画徽标 / 不显示信息行）。 */
function statusLabel(type, status) {
  const s = String(status || "").trim();
  if (!s) { return ""; }
  if (String(type || "").trim() === "scratch") { return ""; }
  return STATUS_LABELS[s] || s;
}

const $ = function (id) { return document.getElementById(id); };

const shellEl = $("shell"), sideEl = $("side"), listEl = $("list"), foldersEl = $("folders"), listCloseEl = $("list-close"), listCloseLabelEl = $("list-close-label");
const btnMenu = $("btn-menu"), btnInfo = $("btn-info"), infoDrawerEl = $("info-drawer"), infoCloseEl = $("info-close");
const tbViewEl = $("tb-view"), tbEditEl = $("tb-edit"), btnWidth = $("btn-width");
const wpopEl = $("wpop"), wpopValEl = $("wpop-val"), wpopRangeEl = $("wpop-range");
const searchPopEl = $("search-pop"), searchScrimEl = $("search-scrim"), searchInputEl = $("search-input");
const searchListEl = $("search-list"), searchFootEl = $("search-foot"), searchMetaEl = $("search-meta");
const btnAsk = $("btn-ask"), aiBodyEl = $("ai-body"), aiBadgeEl = $("ai-badge");
const aiPanelEl = $("ai-panel"), aiLogEl = $("ai-log"), aiInputEl = $("ai-input"), aiFormEl = $("ai-form"), aiMetaEl = $("ai-meta"), aiCloseEl = $("ai-close");
const draftBarEl = $("draft-bar"), draftTextEl = $("draft-text"), pHistoryEl = $("p-history"), btnTrash = $("btn-trash");
const draftRestoreEl = $("draft-restore"), draftDiscardEl = $("draft-discard"), modalCloseEl = $("modal-close");
const btnToc = $("btn-toc"), tocEl = $("toc"), tocListEl = $("toc-list"), tplMenuEl = $("tpl-menu"), pLinksEl = $("p-links");
const listTitleEl = $("list-title"), listCountEl = $("list-count");
const compViewEl = $("comp-view"), compGridEl = $("comp-grid"), compChipEl = $("comp-chip"), compChipNameEl = $("comp-chip-name");
const compPageEl = $("comp-page");
const compModalEl = $("comp-modal"), compPanelEl = $("comp-modal-panel"), compMaskEl = $("comp-modal-mask");
const compListEl = $("cm-list"), compPreviewEl = $("cm-preview"), compSubmitEl = $("cm-gen");
const compCancelEl = $("cm-cancel"), compCloseEl = $("cm-close");
const railHomeEl = $("btn-rail-home"), railAllEl = $("btn-rail-all"), railHelpEl = $("btn-rail-help"), railSettingsEl = $("btn-rail-settings");
const btnExportMd = $("btn-export-md"), btnExportHtml = $("btn-export-html"), btnExportZip = $("btn-export-zip");
const todosViewEl = $("todos-view"), auditViewEl = $("audit-view"), notesViewEl = $("notes-view");
const railTodosEl = $("btn-rail-todos"), railAuditEl = $("btn-rail-audit");
const railFavEl = $("btn-rail-fav"), btnPinEl = $("btn-pin"), btnAiDraftEl = $("btn-ai-draft"), draftOutEl = $("draft-out");
const modalEl = $("modal"), modalScrimEl = $("modal-scrim"), modalTitleEl = $("modal-title"), modalBodyEl = $("modal-body"), modalFootEl = $("modal-foot");
const quickEl = $("quick"), quickErrEl = $("quick-err"), searchEl = $("search"), newBtn = $("btn-new");
const midEl = $("mid"), readEl = $("read"), editEl = $("edit"), emptyEl = $("empty");
const homeEl = $("home");
const h1El = $("h1"), metaEl = $("meta"), bodyEl = $("body");
const titleInputEl = $("title-input"), bodyInputEl = makeBodyInputAdapter($("body-input")), editHintEl = $("edit-hint");
const edFolderBtn = $("ed-folder");
const btnEdit = $("btn-edit"), btnCancel = $("btn-cancel"), btnSave = $("btn-save"), btnImport = $("btn-import");
const btnDelete = $("btn-delete");
const confirmScrimEl = $("confirm-scrim"), confirmCancelEl = $("confirm-cancel"), confirmOkEl = $("confirm-ok");
const guardScrimEl = $("guard-scrim"), guardSaveEl = $("guard-save"), guardDiscardEl = $("guard-discard"), guardCancelEl = $("guard-cancel"), guardNoteEl = $("guard-note");
const confirmTitleEl = $("confirm-title");
/* v19 FE-1：草稿拦截 / 双栏差异 / 保存冲突 三层 */
const draftScrimEl = $("draft-scrim"), draftNoteEl = $("draft-note");
const draftPromptRestoreEl = $("draft-prompt-restore"), draftPromptDiffEl = $("draft-prompt-diff"), draftPromptDiscardEl = $("draft-prompt-discard");
const draftDiffScrimEl = $("draft-diff-scrim"), draftDiffStatsEl = $("draft-diff-stats"), draftDiffBodyEl = $("draft-diff-body");
const draftDiffApplyEl = $("draft-diff-apply"), draftDiffCloseEl = $("draft-diff-close"), draftDiffXEl = $("draft-diff-x");
const conflictScrimEl = $("conflict-scrim"), conflictNoteEl = $("conflict-note");
const conflictOverwriteEl = $("conflict-overwrite"), conflictCopyEl = $("conflict-copy"), conflictDiffEl = $("conflict-diff");
const flashEl = $("flash");
const pPropsEl = $("p-props"), pEvidenceEl = $("p-evidence"), pRelatedEl = $("p-related"), pChangesEl = $("p-changes");
const scrimEl = $("scrim"), drawerEl = $("drawer"), drawerCloseEl = $("drawer-close"), pasteEl = $("paste");
const parseBtn = $("btn-parse"), parseErrEl = $("parse-err"), parseOutEl = $("parse-out");
const cmdsEl = $("cmds"), outPaneEl = $("outpane"), reviewEl = $("review");
const impTitleEl = $("imp-title"), impImpactEl = $("imp-impact"), impMsgEl = $("imp-msg"), impSaveBtn = $("btn-save-import");
const tabTranscript = $("tab-transcript"), tabWechat = $("tab-wechat");
const tabBatch = $("tab-batch"), paneBatch = $("pane-batch");
const tabHtml = $("tab-html"), paneHtml = $("pane-html");
const tabFiles = $("tab-files"), paneFiles = $("pane-files");
const paneTranscript = $("pane-transcript"), paneWechat = $("pane-wechat");
const wxModeEl = $("wx-mode"), wxPasteBoxEl = $("wx-paste-box"), wxUrlBoxEl = $("wx-url-box");
const wxHtmlEl = $("wx-html"), wxUrlEl = $("wx-url"), wxParseBtn = $("wx-parse"), wxTryBtn = $("wx-try");
const wxErrEl = $("wx-err"), wxHintEl = $("wx-hint"), wxHintTextEl = $("wx-hint-text");
const wxPreviewEl = $("wx-preview"), wxTitleEl = $("wx-title"), wxMetaEl = $("wx-meta");
const wxWarnEl = $("wx-warnings"), wxMdEl = $("wx-md"), wxSaveBtn = $("wx-save");
const wxSaveHintEl = $("wx-save-hint"), wxParseHintEl = $("wx-parse-hint");
const wxNoteEl = $("wx-note"), bmIngestEl = $("bm-ingest"), bmCopyEl = $("bm-copy"), bmNoteEl = $("bm-note");

const state = {
  entries: [],
  serverIds: null,
  query: "",
  /* folderPath：null = 全部笔记，"" = 未分类，其他 = 文件夹路径（含子孙） */
  folderPath: null,
  folders: [],
  unfiled: 0,
  folderTotal: null,
  folderPinned: null,
  editRevision: null,
  foldersOk: null,
  folderError: "",
  folderCollapsed: {},
  listError: null,
  /* v19 FE-3：服务端分页状态（listPaged = 后端确实回了 total） */
  page: 1,
  listTotal: 0,
  listHasMore: false,
  listPageSize: 50,
  listPaged: false,
  listBodyReads: null,
  selected: null,
  current: null,
  mode: "read",
  dirty: false,
  pendingDelete: null,
  rss: 0,
  drawer: { data: null, sel: null },
  /* 组件目录点进来后的前端筛选（entry.systems 命中），null = 不过滤 */
  compFilter: null,
  /* 多条件筛选：风险/环境/组件走服务端，状态在前端按已知集合过滤 */
  filter: { risk: [], env: [], system: "", status: [] }
};
/* 列表正在使用的类型（chips / 侧栏 / 筛选面板共用） */
let uiChip = "all";
let flashTimer = null;
let loadToken = 0;
let componentsData = null;
let compTags = [];        /* tag-candidates 最近一次结果 */
let compSelected = [];    /* 面板里勾选的标签 */
let compConfirmed = false; /* 已看过 dry_run 预览，下一次点「生成」才落盘 */
let filterDraft = null;   /* 筛选面板里尚未应用的草稿 */
/* 首屏 folders/entries 的超时：慢链路（隧道/移动网络）8s 太紧，放宽到 15s，
   超时后仍给出可点重试而不是永久「载入中」 */
const FIRST_LOAD_TIMEOUT_MS = 15000;

/* ---------- 网络层：非 2xx 与网络失败都转成可读的 ApiError ---------- */

class ApiError extends Error {
  constructor(message, status, payload) {
    super(message);
    this.name = "ApiError";
    this.status = status || 0;
    this.payload = payload || null;
  }
}
/* ---------- 登录失效（401）：一处跳转，别在首页刷一排红字 ---------- */
let authRedirecting = false;

/* 跳转前清掉界面状态：不把上一份笔记的标题/正文留在已失效的页面里 */
function resetUiForAuth() {
  try {
    if (confirmScrimEl) { confirmScrimEl.hidden = true; }
    if (guardScrimEl) { guardScrimEl.hidden = true; }
    if (drawerEl) { drawerEl.classList.remove("open"); }
    if (infoDrawerEl) { infoDrawerEl.classList.remove("open"); }
    if (aiPanelEl) { aiPanelEl.classList.remove("open"); }
    if (searchPopEl) { searchPopEl.hidden = true; }
  } catch (err) { /* 清理失败不影响跳转 */ }
  state.entries = [];
  state.current = null;
  state.selected = null;
  state.dirty = false;
  if (h1El) { h1El.textContent = ""; }
  if (bodyEl) { bodyEl.textContent = ""; }
  if (listEl) { listEl.textContent = ""; }
  if (listCountEl) { listCountEl.textContent = ""; }
}

/* 并发请求同时 401 时只跳一次；已经在 /login 上就不再跳（否则会自循环） */
function authExpired(status) {
  if (status !== 401 || authRedirecting) { return; }
  if (location.pathname.indexOf("/login") === 0) { return; }
  authRedirecting = true;
  resetUiForAuth();
  location.replace("/login?next=" + encodeURIComponent(location.pathname + location.search + location.hash));
}

async function api(path, options) {
  /* KB_AUTH_REDIRECT：未登录（401）直接跳登录页，不要把失败伪装成"跨域" */

  const opt = options || {};
  const init = { method: opt.method || "GET", headers: {} };
  if (opt.body !== undefined) {
    init.headers["Content-Type"] = "application/json; charset=utf-8";
    init.body = JSON.stringify(opt.body);
  }
  /* 首屏接口带 timeoutMs：慢链路下不要无限转圈，超时按网络失败抛出，由调用方渲染「重试」 */
  let timer = null;
  if (opt.timeoutMs) {
    const ctrl = new AbortController();
    init.signal = ctrl.signal;
    timer = setTimeout(function () { ctrl.abort(); }, opt.timeoutMs);
  }
  let res;
  let data = null;
  try {
    res = await fetch(path, init);
    const ctype = res.headers.get("content-type") || "";
    if (ctype.indexOf("application/json") >= 0) {
      const body = await res.text();
      try { data = JSON.parse(body); } catch (err) { data = null; }
    }
  } catch (err) {
    if (err && err.name === "AbortError") {
      throw new ApiError("请求超时（" + Math.round(opt.timeoutMs / 1000) + " 秒未响应）", 0);
    }
    throw new ApiError("无法连接知识库，请检查网络后重试", 0);
  } finally {
    if (timer) { clearTimeout(timer); }
  }
  if (!res.ok) {
    if (res.status === 401) { authExpired(401); }
    const msg = res.status === 401
      ? "登录已失效，正在跳转登录页…"
      : ((data && (data.error || data.detail)) || "HTTP " + res.status + (res.statusText ? " " + res.statusText : ""));
    throw new ApiError(msg, res.status, data);
  }
  return data;
}

/* ---------- DOM / 文本小工具 ---------- */

function el(tag, props, children) {
  const node = document.createElement(tag);
  if (props) {
    Object.keys(props).forEach(function (key) {
      const val = props[key];
      if (val === null || val === undefined || val === false) { return; }
      if (key === "class") { node.className = val; } else if (key === "text") { node.textContent = val; }
      else if (key === "dataset") { Object.assign(node.dataset, val); }
      else if (key === "onclick") { node.addEventListener("click", val); }
      else { node.setAttribute(key, val === true ? "" : String(val)); }
    });
  }
  if (children) {
    (Array.isArray(children) ? children : [children]).forEach(function (child) {
      if (child === null || child === undefined || child === false) { return; }
      node.appendChild(typeof child === "string" || typeof child === "number"
        ? document.createTextNode(String(child)) : child);
    });
  }
  return node;
}
function clear(node) { if (node) { while (node.firstChild) { node.removeChild(node.firstChild); } } }
function pad2(n) { return n < 10 ? "0" + n : String(n); }
function fmtDate(d) { return d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate()); }
function hm(mtime) {
  const ts = Number(mtime || 0);
  if (!ts) { return ""; }
  const d = new Date(ts * 1000);
  return pad2(d.getHours()) + ":" + pad2(d.getMinutes());
}
function dayKey(dateStr) {
  const now = new Date();
  const yest = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
  if (dateStr === fmtDate(now)) { return "今天"; }
  if (dateStr === fmtDate(yest)) { return "昨天"; }
  return dateStr || "未标注日期";
}
function sortedEntries(items) {
  return items.slice().sort(function (a, b) {
    const da = String(a.date || ""), db = String(b.date || "");
    if (da !== db) { return da < db ? 1 : -1; }
    return Number(b.mtime || 0) - Number(a.mtime || 0);
  });
}
function wireImages(host) {
  Array.prototype.forEach.call(host.querySelectorAll("img"), function (img) {
    img.addEventListener("error", function () {
      const box = el("span", { class: "img-fail", text: "图片加载失败：" + (img.getAttribute("src") || "") });
      if (img.parentNode) { img.parentNode.replaceChild(box, img); }
    });
  });
}
/* ---------- 代码块「复制」：事件委托，一篇文章 20+ 块也只绑一次 ---------- */

function legacyCopy(text) {
  return new Promise(function (resolve, reject) {
    const ta = document.createElement("textarea");
    ta.value = text; ta.setAttribute("readonly", "");
    ta.style.position = "fixed"; ta.style.top = "-1000px";
    document.body.appendChild(ta); ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
    document.body.removeChild(ta);
    if (ok) { resolve(); } else { reject(new Error("execCommand copy failed")); }
  });
}
function copyText(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    return navigator.clipboard.writeText(text).catch(function () { return legacyCopy(text); });
  }
  return legacyCopy(text);
}
function markCopied(btn, msg) {
  btn.textContent = msg; if (btn.__copyTimer) { clearTimeout(btn.__copyTimer); }
  btn.__copyTimer = setTimeout(function () { btn.textContent = "复制"; }, 1500);
}
function bindCodeCopy(host) {
  if (!host) { return; } host.addEventListener("click", function (ev) {
    const btn = ev.target && ev.target.closest ? ev.target.closest(".code-copy") : null;
    if (!btn || !host.contains(btn)) { return; }
    const wrap = btn.closest(".code-wrap"), codeEl = wrap ? wrap.querySelector("code") : null;
    let raw = "";
    if (codeEl) {
      const cells = codeEl.querySelectorAll(".ct");
      raw = cells.length
        ? Array.prototype.map.call(cells, function (n) { return n.textContent; }).join("\n")
        : codeEl.textContent;
    }
    const text = raw.replace(/^\n+/, "").replace(/\s+$/, "");
    copyText(text).then(function () { markCopied(btn, "已复制 ✓"); }, function () { markCopied(btn, "复制失败"); });
  });
}
function renderMd(text) {
  const md = window.KBMD;
  if (md && typeof md.render === "function") { return md.render(text); }
  const box = document.createElement("div");
  box.textContent = String(text || "");
  return "<p>" + box.innerHTML.replace(/\n/g, "<br>") + "</p>";
}
function flash(message, isError, ms) {
  flashEl.textContent = message || "";
  flashEl.hidden = !message;
  flashEl.classList.toggle("err", !!isError);
  if (flashTimer) { clearTimeout(flashTimer); }
  if (message) { flashTimer = setTimeout(function () { flashEl.hidden = true; flashEl.textContent = ""; }, ms || 1500); }
}

function charCountOf(entry) {
  if (!entry) { return 0; }
  if (entry.chars !== null && entry.chars !== undefined) { return Number(entry.chars); }
  /* 统计字数时空白（空格/换行/制表）应被去掉，旧写成 /s/g 只删字面量 s */
  return String(entry.excerpt || "").replace(/\s/g, "").length;
}
function fmtChars(n) {
  var v = Number(n);
  if (!isFinite(v) || v < 0) { return "— 字"; }
  if (v >= 10000) { return (v / 10000).toFixed(1) + "w 字"; }
  if (v >= 1000) { return (v / 1000).toFixed(1) + "k 字"; }
  return v + " 字";
}

/* ---------- 右栏抽取（纯字符串处理，任何输入都返回数组，不抛异常） ---------- */

function evidenceLine(line) {
  const both = /^\s*[-*+]\s*\[seq\s*([^\]]+)\]\s*(.+?)\s*(?:——|--|—)\s*(.+?)\s*$/.exec(line);
  if (both) { return { seq: both[1].trim(), excerpt: both[2].trim(), why: both[3].trim() }; }
  const only = /^\s*[-*+]\s*\[seq\s*([^\]]+)\]\s*(.+?)\s*$/.exec(line);
  if (only) { return { seq: only[1].trim(), excerpt: only[2].trim(), why: "" }; }
  return null;
}

/* 优先取带「—— 理由」的证据行；退而取「## 证据链」小节；再退而取全文 - [seq N] 行。
   不带理由的行往往属于「## 变更点」，不在证据链里重复一次。 */
function extractEvidence(body) {
  try {
    const lines = String(body || "").split(/\r?\n/);
    const pick = function (pred) {
      const out = [];
      lines.forEach(function (line) { const item = evidenceLine(line); if (item && pred(item)) { out.push(item); } });
      return out;
    };
    const withWhy = pick(function (item) { return !!item.why; });
    if (withWhy.length) { return withWhy; }
    const inSection = sectionItems(body, "证据链").map(function (raw) { return evidenceLine("- " + raw); }).filter(Boolean);
    if (inSection.length) { return inSection; }
    return pick(function () { return true; });
  } catch (err) { return []; }
}

/* 取「## 名字」小节里的 - 列表项（到下一个标题为止）。 */
function sectionItems(body, name) {
  try {
    const out = [];
    let on = false;
    String(body || "").split(/\r?\n/).forEach(function (line) {
      const head = /^\s*#{1,6}\s*(.+?)\s*$/.exec(line);
      if (head) { on = head[1].trim() === name; return; }
      const item = on ? /^\s*[-*+]\s+(.+?)\s*$/.exec(line) : null;
      if (item) { out.push(item[1]); }
    });
    return out;
  } catch (err) { return []; }
}
function extractChanges(body) {
  try {
    return sectionItems(body, "变更点").map(function (raw) {
      const m = /^\[seq\s*([^\]]+)\]\s*(.*)$/.exec(raw);
      return m ? { seq: m[1].trim(), text: m[2].trim() } : { seq: "", text: raw };
    });
  } catch (err) { return []; }
}

/* ---------- 左栏：文件夹树 / 列表 / 计数（契约 docs/folders-spec.md） ---------- */

let foldersWarned = false;

/* 前端只做同一套规范化（去空白段 / 折叠斜杠）；合法性仍以后端为准，这里提前给出可读错误 */
function normFolder(raw) {
  return String(raw == null ? "" : raw).split("/")
    .map(function (seg) { return seg.trim(); })
    .filter(function (seg) { return seg.length > 0; })
    .join("/");
}
function folderParts(path) {
  const p = normFolder(path);
  return p ? p.split("/") : [];
}
function validateFolder(path) {
  if (path.length > 200) { return { ok: false, error: "文件夹路径太长（最多 200 个字符）" }; }
  const parts = folderParts(path);
  for (let i = 0; i < parts.length; i++) {
    const seg = parts[i];
    if (seg.length > 40) { return { ok: false, error: "每层文件夹名最多 40 个字符：" + seg }; }
    if (/[\u0000-\u001f\u007f]/.test(seg)) { return { ok: false, error: "文件夹名不能包含控制字符" }; }
    if (seg === "." || seg === ".." || seg.charAt(0) === ".") { return { ok: false, error: "文件夹名不能是 . / .. 或以 . 开头" }; }
  }
  return { ok: true, error: "" };
}

/* GET /api/folders 是扁平的 path+count；这里补出树与子树合计（父级含全部子孙） */
function folderTree() {
  const root = { children: [], byName: {} };
  (state.folders || []).forEach(function (f) {
    const parts = folderParts(f.path);
    if (!parts.length) { return; }
    let node = root, acc = "";
    parts.forEach(function (part) {
      acc = acc ? acc + "/" + part : part;
      let child = node.byName[part];
      if (!child) {
        child = { name: part, path: acc, own: 0, count: 0, children: [], byName: {} };
        node.byName[part] = child;
        node.children.push(child);
      }
      node = child;
    });
    node.own += Math.max(0, Number(f.count) || 0);
  });
  (function sum(node) {
    node.children.sort(function (a, b) { return a.name.localeCompare(b.name, "zh"); });
    let total = node.own;
    node.children.forEach(function (child) { total += sum(child); });
    node.count = total;
    return total;
  })(root);
  return root.children;
}

function folderRow(node, depth, hasChildren, isUnfiled) {
  const selected = state.folderPath !== null && state.folderPath === node.path;
  const row = el("div", { class: "frow" + (selected ? " on" : ""), dataset: { path: node.path } });
  row.style.paddingLeft = (Math.min(depth, 5) * 11) + "px";
  const collapsed = !!state.folderCollapsed[node.path];
  const caret = el("button", {
    class: "fcaret" + (hasChildren ? "" : " leaf"), type: "button",
    text: hasChildren ? (collapsed ? "\u25b8" : "\u25be") : "\u00b7",
    title: hasChildren ? (collapsed ? "展开" : "折叠") : "",
    "aria-label": hasChildren ? (collapsed ? "展开 " + node.path : "折叠 " + node.path) : ""
  });
  if (hasChildren) {
    caret.addEventListener("click", function (ev) {
      ev.stopPropagation();
      state.folderCollapsed[node.path] = !state.folderCollapsed[node.path];
      renderFolders();
    });
  }
  const name = el("button", { class: "fnode", type: "button", title: node.path || "未分类" }, [
    el("span", { class: "fname", text: node.name }),
    el("span", { class: "fcount", text: String(node.count) })
  ]);
  name.addEventListener("click", function () { selectFolder(node.path); });
  row.appendChild(caret);
  row.appendChild(name);
  if (!isUnfiled) {
    const add = el("button", {
      class: "fadd", type: "button", text: "\uff0b",
      title: "在「" + node.path + "」下新建笔记", "aria-label": "在 " + node.path + " 新建笔记"
    });
    add.addEventListener("click", function (ev) {
      ev.stopPropagation();
      createInFolder(node.path);
    });
    row.appendChild(add);
    /* 更多：重命名 / 删除（删除仍只注销空文件夹，绝不碰笔记） */
    const more = el("button", {
      class: "fadd fmore", type: "button", text: "⋯",
      title: "更多：重命名 / 删除", "aria-label": "「" + node.path + "」的更多操作"
    });
    more.addEventListener("click", function (ev) {
      ev.stopPropagation();
      openFolderMenu(node, more);
    });
    row.appendChild(more);
  }
  /* 拖动落点：把笔记移到本行对应的文件夹（未分类行 path="" → 清空归属） */
  row.addEventListener("dragover", function (ev) {
    if (!draggingEntryId) { return; }
    ev.preventDefault();
    if (ev.dataTransfer) { ev.dataTransfer.dropEffect = "move"; }
    row.classList.add("drop-on");
  });
  row.addEventListener("dragleave", function () { row.classList.remove("drop-on"); });
  row.addEventListener("drop", function (ev) {
    ev.preventDefault();
    row.classList.remove("drop-on");
    const id = (ev.dataTransfer && ev.dataTransfer.getData("text/plain")) || draggingEntryId;
    draggingEntryId = null;
    if (id) { moveEntryToFolder(id, node.path); }
  });
  return row;
}

/* 拖拽移动：把一篇笔记的归属改到 folderPath（空串 = 未分类）。只 PUT folder，不动正文。 */
async function moveEntryToFolder(id, folderPath) {
  const target = normFolder(folderPath);
  try {
    const current = state.current && state.current.id === id ? state.current : null;
    const hit = state.entries.filter(function (e) { return e.id === id; })[0];
    const now = current ? noteFolder(current) : (hit ? normFolder(hit.folder) : null);
    if (now === target) {
      flash("已经在这个文件夹里");
      return;
    }
    await api("/api/entry/" + encodeURIComponent(id), { method: "PUT", body: { folder: target } });
    if (current) {
      current.meta = Object.assign({}, current.meta || {}, { folder: target });
      metaLine(current);
    }
    await loadFolders();
    await loadList();
    flash("已移动到「" + (target || "未分类") + "」");
  } catch (err) {
    flash((err && err.message) || "移动失败", true);
  }
}

/* 文件夹行的「⋯」菜单：同一时刻只留一个，点别处 / Esc / 再点 ⋯ 都关 */
let folderMenuEl = null;
let folderMenuBtn = null;
let folderMenuCleanup = null;
function closeFolderMenu() {
  if (folderMenuEl && folderMenuEl.parentNode) { folderMenuEl.parentNode.removeChild(folderMenuEl); }
  folderMenuEl = null;
  folderMenuBtn = null;
  if (folderMenuCleanup) { folderMenuCleanup(); folderMenuCleanup = null; }
}
function openFolderMenu(node, btn) {
  if (folderMenuEl && folderMenuBtn === btn) { closeFolderMenu(); return; }
  closeFolderMenu();
  const menu = el("div", { class: "fmenu", role: "menu" });
  const rename = el("button", { type: "button", text: "重命名", role: "menuitem" });
  rename.addEventListener("click", function () {
    closeFolderMenu();
    openRenameFolderDialog(node.path);
  });
  const del = el("button", { class: "danger", type: "button", text: "删除", role: "menuitem" });
  del.addEventListener("click", function () {
    closeFolderMenu();
    askDeleteFolder(node.path, node.count);
  });
  menu.appendChild(rename);
  menu.appendChild(del);
  document.body.appendChild(menu);
  folderMenuEl = menu;
  folderMenuBtn = btn;
  /* 视口夹取：照 openWidthPop() 的写法，别让菜单掉出窗口 */
  const r = btn.getBoundingClientRect();
  const MW = 132, PAD = 8;
  const mh = menu.offsetHeight || 78;
  let left = r.right - MW;
  if (left + MW > window.innerWidth - PAD) { left = window.innerWidth - MW - PAD; }
  left = Math.max(PAD, left);
  let top = r.bottom + 4;
  if (top + mh > window.innerHeight - PAD) { top = r.top - mh - 4; }
  top = Math.max(PAD, Math.min(top, window.innerHeight - mh - PAD));
  menu.style.left = Math.round(left) + "px";
  menu.style.top = Math.round(top) + "px";
  const onDocDown = function (ev) {
    if (menu.contains(ev.target) || btn.contains(ev.target)) { return; }
    closeFolderMenu();
  };
  const onKey = function (ev) {
    if (ev.key !== "Escape") { return; }
    closeFolderMenu();
    btn.focus();
  };
  const onReflow = function () { closeFolderMenu(); };
  document.addEventListener("mousedown", onDocDown, true);
  document.addEventListener("keydown", onKey);
  window.addEventListener("resize", onReflow);
  window.addEventListener("scroll", onReflow, true);
  folderMenuCleanup = function () {
    document.removeEventListener("mousedown", onDocDown, true);
    document.removeEventListener("keydown", onKey);
    window.removeEventListener("resize", onReflow);
    window.removeEventListener("scroll", onReflow, true);
  };
}

/* 重命名文件夹：复用 #fnew-input 那套 openModal 模式；改名会带上整个子树 */
function openRenameFolderDialog(path) {
  const from = normFolder(path);
  const input = el("input", {
    type: "text", id: "frename-input", autocomplete: "off", spellcheck: "false",
    value: from, placeholder: "例如 学习/K8s"
  });
  const errEl = el("p", { class: "fmove-err" });
  errEl.hidden = true;
  const box = el("div", { class: "fmove" }, [
    el("label", { class: "fld" }, [el("span", { text: "新文件夹路径" }), input]),
    errEl,
    el("p", { class: "fhint", text: "原名「" + from + "」；改名会带上整个子树，也可以用 / 换到别的父级" })
  ]);
  const cancel = el("button", { class: "btn", type: "button", text: "取消", onclick: closeModal });
  const ok = el("button", { class: "btn btn-primary", type: "button", text: "重命名" });
  ok.addEventListener("click", function () { submitRenameFolder(from, input.value, errEl, ok); });
  input.addEventListener("keydown", function (ev) {
    if (ev.key === "Enter") { ev.preventDefault(); submitRenameFolder(from, input.value, errEl, ok); }
  });
  input.addEventListener("input", function () { errEl.hidden = true; });
  openModal("重命名文件夹", [box], [cancel, ok]);
  input.focus();
  try { input.select(); } catch (err) { /* 忽略：个别浏览器不支持 select */ }
}

async function submitRenameFolder(from, raw, errEl, btn) {
  const to = normFolder(raw);
  if (!to) {
    errEl.textContent = "新路径不能为空。";
    errEl.hidden = false;
    return;
  }
  const check = validateFolder(to);
  if (!check.ok) {
    errEl.textContent = check.error;
    errEl.hidden = false;
    return;
  }
  if (to === from) { closeModal(); flash("路径没有变化"); return; }
  errEl.hidden = true;
  const cur = state.current;
  const curFolder = cur ? noteFolder(cur) : "";
  if (btn) { btn.disabled = true; }
  try {
    const res = await api("/api/folder", { method: "PUT", body: { path: from, to: to } });
    const next = normFolder(res && res.path) || to;
    closeModal();
    await loadFolders();
    await loadList();
    /* 打开中的笔记若落在被改名的子树里，meta.folder 跟着改（后端已把笔记一起改盘） */
    if (cur && state.current === cur && curFolder) {
      let moved = "";
      if (curFolder === from) { moved = next; }
      else if (curFolder.indexOf(from + "/") === 0) { moved = next + curFolder.slice(from.length); }
      if (moved) {
        cur.meta = Object.assign({}, cur.meta || {}, { folder: moved });
        metaLine(cur);
      }
    }
    /* 选中的正是被改名的这条（或它的子孙）时，跟着换到新路径 */
    if (state.folderPath !== null) {
      const sel = normFolder(state.folderPath);
      if (sel === from) { selectFolder(next); }
      else if (sel.indexOf(from + "/") === 0) { selectFolder(next + sel.slice(from.length)); }
    }
    flash("已重命名为「" + next + "」");
  } catch (err) {
    errEl.textContent = folderCreateError(err).replace(/^创建文件夹失败：/, "重命名失败：");
    errEl.hidden = false;
    if (btn) { btn.disabled = false; }
  }
}

function renderFolders() {
  if (!foldersEl) { return; }
  clear(foldersEl);
  if (state.foldersOk === null) {
    foldersEl.appendChild(el("p", { class: "fhint", text: "载入文件夹…" }));
    return;
  }
  const degraded = state.foldersOk === false;
  const unfiledCount = degraded
    ? state.entries.filter(function (e) { return !normFolder(e.folder); }).length
    : state.unfiled;
  /* 「全部笔记」是归零位：排最上面；未分类（显式筛选项）紧随其后 */
  const total = state.folderTotal ?? (degraded ? (listTotal ?? state.entries.length) : 0);
  const all = el("div", { class: "frow fall" + (state.folderPath === null ? " on" : ""), dataset: { path: "__all__" } });
  const allBtn = el("button", { class: "fnode", type: "button", title: "全部笔记" }, [
    el("span", { class: "fname", text: "全部笔记" }),
    el("span", { class: "fcount", text: String(total) })
  ]);
  allBtn.addEventListener("click", function () { selectFolder(null); });
  all.appendChild(el("span", { class: "fcaret leaf", text: "\u00b7" }));
  all.appendChild(allBtn);
  foldersEl.appendChild(all);
  foldersEl.appendChild(folderRow({ path: "", name: "未分类", count: unfiledCount }, 0, false, true));
  if (degraded) {
    foldersEl.appendChild(el("p", { class: "fhint warn", text: "文件夹加载失败：" + (state.folderError || "请求失败") + "。已退回「全部笔记」，可点下面重试。" }));
    foldersEl.appendChild(el("button", { class: "btn fhint-retry", type: "button", text: "重试加载文件夹", onclick: function () { retryFolders(); } }));
  } else {
    const walk = function (nodes, depth) {
      nodes.forEach(function (node) {
        const hasChildren = node.children.length > 0;
        foldersEl.appendChild(folderRow(node, depth, hasChildren, false));
        if (hasChildren && !state.folderCollapsed[node.path]) { walk(node.children, depth + 1); }
      });
    };
    walk(folderTree(), 1);
    if (!state.folders.length) {
      foldersEl.appendChild(el("p", { class: "fhint", text: "还没有文件夹，笔记默认在未分类" }));
    }
    /* 常驻入口：树里还没有任何文件夹行时，也有地方建第一个文件夹 */
    const newRow = el("div", { class: "frow fnewrow" });
    const newBtn = el("button", { class: "fnew", type: "button", title: "新建文件夹，并在里面写第一条笔记" }, [
      el("span", { class: "fnew-plus", text: "\uff0b" }),
      el("span", { class: "fnew-label", text: "新建文件夹" })
    ]);
    newBtn.addEventListener("click", openNewFolderDialog);
    newRow.appendChild(newBtn);
    foldersEl.appendChild(newRow);
  }
}

function selectFolder(path) {
  const next = path === null ? null : normFolder(path);
  if (next !== null && next !== "" && state.foldersOk === false) { return; }
  state.folderPath = next;
  exitComponentsView();
  renderFolders();
  /* URL 是真相来源：只写 hash，列表/标题/选中态都由 applyView 渲染 */
  goList({ folder: next });
  /* 手机：抽屉选完文件夹就收起，换成列表滑入面板；桌面/平板维持原行为 */
  if (listPanelMedia()) { closeListDrawer(); openListPanel(); }
  else if (window.matchMedia && window.matchMedia("(max-width: 900px)").matches) { closeListDrawer(); }
}

async function loadFolders() {
  try {
    const data = await api("/api/folders", { timeoutMs: FIRST_LOAD_TIMEOUT_MS });
    const list = Array.isArray(data && data.folders) ? data.folders : [];
    state.folders = list.map(function (f) {
      return { path: normFolder(f && f.path), count: Math.max(0, Number(f && f.count) || 0) };
    }).filter(function (f) { return !!f.path; });
    state.unfiled = Math.max(0, Number(data && data.unfiled) || 0);
    state.folderTotal = Math.max(0, Number(data && data.total) || 0);
    state.folderPinned = data?.pinned ?? null;
    uiSyncCounts();
    state.foldersOk = true;
    state.folderError = "";
  } catch (err) {
    /* 文件夹树降级，列表仍按地址中的文件夹由服务端筛选。 */
    state.foldersOk = false;
    state.folders = [];
    state.folderTotal = state.folderPinned = null;
    uiSyncCounts();
    state.folderError = (err && err.message) || "请求失败";
    if (!foldersWarned) {
      foldersWarned = true;
      console.warn("[folders] GET /api/folders 不可用（" + (err && err.status ? "HTTP " + err.status : "网络") + "：" + state.folderError + "），仅降级侧栏文件夹树");
    }
  }
  renderFolders();
}

/* 首屏失败后的唯一出路：把 folders/entries 一起重来一遍（不刷新整页） */
async function retryFolders() {
  state.foldersOk = null;
  state.folderError = "";
  state.listError = null;
  renderFolders();
  await loadFolders();
  await loadList();
  if (viewMode === "home") { renderHome(); renderPanel(); }
}

/* v19 FE-3：常规列表一律走服务端分页（page/page_size），不再整库 limit=200 */
const LIST_PAGE_SIZE = 50;
function entriesUrl() {
  let url = "/api/entries?page=" + Math.max(1, Number(state.page) || 1) + "&page_size=" + LIST_PAGE_SIZE;
  if (state.folderPath !== null) {
    url += "&folder=" + encodeURIComponent(state.folderPath) + "&subtree=1";
  }
  if (uiChip && uiChip !== "all") { url += "&type=" + encodeURIComponent(uiChip); }
  const f = state.filter || { risk: [], env: [], system: "" };
  if (f.risk && f.risk.length) { url += "&risk=" + encodeURIComponent(f.risk.join(",")); }
  if (f.env && f.env.length) { url += "&env=" + encodeURIComponent(f.env.join(",")); }
  if (f.system) { url += "&system=" + encodeURIComponent(f.system); }
  const q = String(state.query || "").trim();
  if (q) { url += "&q=" + encodeURIComponent(q); }
  if (f.tag) { url += "&tag=" + encodeURIComponent(f.tag); }
  if (f.status?.length) { url += "&status=" + encodeURIComponent(f.status.join(",")); }
  if (pinnedOnly) { url += "&pinned=1"; }
  if (state.compFilter) { url += "&component=" + encodeURIComponent(state.compFilter); }
  return url;
}
/* 分页条：共 N 篇 · 第 x/y 页 + 上一页/下一页（首末页 disabled） */
function listPageCount() {
  const size = Number(state.listPageSize) || LIST_PAGE_SIZE;
  return Math.max(1, Math.ceil((Number(state.listTotal) || 0) / size));
}
function renderPager() {
  const pagerEl = $("pager");
  if (!pagerEl) { return; }
  const total = Number(state.listTotal) || 0;
  const pages = listPageCount();
  const page = Math.min(Math.max(1, Number(state.page) || 1), pages);
  const hide = listLoading || !state.listPaged || !!state.listError || total <= 0;
  if (hide) { pagerEl.hidden = true; return; }
  pagerEl.hidden = false;
  const infoEl = $("pager-info"), prevEl = $("pager-prev"), nextEl = $("pager-next");
  if (infoEl) { infoEl.textContent = "共 " + total + " 篇 · 第 " + page + "/" + pages + " 页"; }
  if (prevEl) {
    prevEl.disabled = page <= 1;
    prevEl.onclick = function () { goPage(page - 1); };
  }
  if (nextEl) {
    nextEl.disabled = page >= pages;
    nextEl.onclick = function () { goPage(page + 1); };
  }
}
function goPage(n) {
  const pages = listPageCount();
  const want = Math.min(Math.max(1, Number(n) || 1), pages);
  if (want === (Number(state.page) || 1)) { return; }
  goList({ page: want });
}

function visibleEntries() {
  const q = state.query.trim().toLowerCase();
  const comp = state.compFilter;
  return state.entries.filter(function (e) {
    if (comp && !(e.systems || []).some(name => String(name).trim().toLowerCase() === comp.toLowerCase())) { return false; }
    const statusFilter = (state.filter && state.filter.status) || [];
    if (statusFilter.length && !statusFilter.includes(String(e.status || "").trim().toLowerCase())) { return false; }
    if (pinnedOnly && !e.pinned) { return false; }
    if (!q) { return true; }
    if (state.serverIds && state.serverIds.q === q && state.serverIds.ids[e.id]) { return true; }
    return ((e.title || "") + " " + (e.excerpt || "")).toLowerCase().indexOf(q) >= 0;
  });
}
/* 拖拽移动：当前被拖动的笔记 id（dragstart 写入，dragend / drop 清空） */
let draggingEntryId = null;

function cardNode(entry) {
  const kind = cardTypeOf(entry);
  const conf = CARD_TYPE[kind] || CARD_TYPE.doc;
  const node = el("button", { class: "item card", type: "button", dataset: { id: entry.id, kind: kind }, title: entry.title || "" });
  if (entry.pinned) { node.classList.add("pinned"); }
  const ico = el("span", { class: "c-ico c-type " + conf.ico });
  ico.appendChild(iconSvg(kind));
  node.appendChild(ico);
  const main = el("span", { class: "c-main" });
  main.appendChild(el("span", { class: "c-title", text: (entry.pinned ? "★ " : "") + (entry.title || "（无标题）") }));
  main.appendChild(el("span", { class: "c-desc", text: cardDescOf(entry) }));
  const foot = el("span", { class: "c-foot" });
  const tags = (entry.tags || []).map(String).filter(Boolean);
  if (tags.length) {
    tags.slice(0, 2).forEach(function (t) {
      foot.appendChild(el("span", { class: "c-tag " + tagTone(t), text: "#" + t, title: "#" + t }));
    });
  } else {
    const folder = normFolder(entry.folder);
    foot.appendChild(el("span", { class: "c-tag", text: folder ? folder.split("/").pop() : "未分类", title: folder || "未分类" }));
  }
  const tEl = el("span", { class: "c-time", text: relTime(entry.mtime, entry.date) });
  tEl.title = String(entry.date || "") + (entry.mtime ? " " + hm(entry.mtime) : "");
  foot.appendChild(tEl);
  main.appendChild(foot);
  node.appendChild(main);
  const badges = cardBadges(entry);
  if (badges.length) {
    const box = el("span", { class: "c-badges" });
    badges.forEach(function (badge) {
      box.appendChild(el("span", { class: "c-badge " + badge.tone, text: badge.text, title: badge.title }));
    });
    node.appendChild(box);
    node.classList.add("has-badges");
    node.style.setProperty("--c-badge-space", (badges.length >= 3 ? 158 : badges.length === 2 ? 108 : 56) + "px");
  }
  node.addEventListener("click", function () { selectEntry(entry.id); closeListDrawer(); closeListPanel(); });
  /* 拖拽移动：把卡片拖到左栏文件夹行上（落点由 folderRow 接住） */
  node.setAttribute("draggable", "true");
  node.addEventListener("dragstart", function (ev) {
    draggingEntryId = entry.id;
    node.classList.add("dragging");
    if (ev.dataTransfer) {
      ev.dataTransfer.setData("text/plain", entry.id);
      ev.dataTransfer.effectAllowed = "move";
    }
  });
  node.addEventListener("dragend", function () {
    draggingEntryId = null;
    node.classList.remove("dragging");
  });  return node;
}
function markSelected() {
  Array.prototype.forEach.call(listEl.querySelectorAll(".item"), function (n) { n.classList.toggle("on", n.dataset.id === state.selected); });
}
function renderList() {
  clear(listEl);
  if (state.listError) {
    if (listCountEl) { listCountEl.textContent = "—"; }
    listEl.appendChild(el("div", { class: "list-msg" }, [
      el("p", { text: "列表加载失败：" + state.listError.message }),
      el("button", { class: "btn", type: "button", text: "重试", onclick: function () { loadList(); } })
    ]));
    syncListCloseLabel(null);
    renderFilterBar();
    renderPager();
    return;
  }
  if (listLoading) {
    if (listCountEl) { listCountEl.textContent = "…"; }
    syncListCloseLabel(null);
    renderFilterBar();
    listEl.appendChild(el("p", { class: "list-msg", role: "status", text: "正在加载笔记…" }));
    renderPager();
    return;
  }
  const items = sortedEntries(visibleEntries()).filter(function (e) {
    return (!uiChip || uiChip === "all") ? true : String(e.type || "").trim() === uiChip;
  });
  const folder = state.folderPath;
  const label = folder === null ? "全部笔记" : (folder === "" ? "未分类" : folder);
  const title = listTitleText(label);
  if (listTitleEl) { listTitleEl.textContent = title; listTitleEl.title = title; }
  const count = state.listPaged ? state.listTotal : items.length;
  if (listCountEl) { listCountEl.textContent = count + " 篇"; }
  uiSyncCounts();
  syncListCloseLabel(count);
  renderFilterBar();
  if (!items.length) {
    const filtering = hasActiveFilter() || (uiChip && uiChip !== "all");
    const emptyText = filtering
      ? "没有符合筛选条件的笔记，换个条件或清除筛选。"
      : state.compFilter
        ? "这个组件下还没有笔记。"
        : pinnedOnly
          ? "还没有收藏的笔记，可在阅读页点击星标收藏。"
          : folder !== null
            ? "这个文件夹下还没有笔记。"
            : "还没有笔记，点击「新建笔记」开始。";
    listEl.appendChild(el("p", { class: "list-msg", text: emptyText }));
    renderPager();
    return;
  }
  const pinnedItems = items.filter(function (e) { return !!e.pinned; });
  const restItems = items.filter(function (e) { return !e.pinned; });
  if (pinnedItems.length) {
    listEl.appendChild(el("div", { class: "grp", text: "置顶 · " + pinnedItems.length }));
    pinnedItems.forEach(function (entry) { listEl.appendChild(cardNode(entry)); });
  }
  let lastKey = null;
  restItems.forEach(function (entry) {
    const key = dayKey(entry.date);
    if (key !== lastKey) { lastKey = key; listEl.appendChild(el("div", { class: "grp", text: key })); }
    listEl.appendChild(cardNode(entry));
  });
  if (listNextOffset !== null) {
    listEl.appendChild(el("button", {
      class: "btn list-more", type: "button", disabled: listAppending,
      text: listAppending ? "正在加载…" : "加载更多",
      onclick: function () { loadList(listNextOffset); }
    }));
  }
  markSelected();
  queueCardDescs(items);
  renderPager();
}
let listRequest = 0;
let listLoading = true;
let listAppending = false;
let listTotal = null;
let listNextOffset = null;
async function loadList(offset = null) {
  const url = entriesUrl();
  const append = offset !== null;
  if (append && (listLoading || listAppending || url !== lastListUrl || offset !== listNextOffset)) { return; }
  const request = ++listRequest;
  const scroll = listEl.scrollTop;
  lastListUrl = url;
  listLoading = !append;
  listAppending = append;
  state.listError = null;
  renderList();
  if (append) { listEl.scrollTop = scroll; }
  try {
    const data = await api(url, { timeoutMs: FIRST_LOAD_TIMEOUT_MS });
    if (request !== listRequest) { return; }
    state.entries = Array.isArray(data && data.entries) ? data.entries : [];
    state.listError = null;
    /* 只有分页请求才会带 total/page_size/has_more；老后端退化为不分页 */
    const paged = !!(data && typeof data.total === "number" && data.total >= 0);
    state.listPaged = paged;
    state.listTotal = paged ? Math.floor(data.total) : state.entries.length;
    state.listPageSize = (data && Number(data.page_size)) || LIST_PAGE_SIZE;
    state.listHasMore = !!(data && data.has_more);
    state.listBodyReads = (data && typeof data.body_reads === "number") ? data.body_reads : null;
  } catch (err) {
    if (request !== listRequest) { return; }
    state.entries = []; state.listError = err;
    state.listPaged = false; state.listTotal = 0; state.listHasMore = false; state.listBodyReads = null;
    /* 把真实失败原因暴露出来，不要伪装成"还没有笔记" */
    var code = err && (err.status || (err.message || "").match(/\b(4\d\d|5\d\d)\b/));
    var why = code ? ("HTTP " + code) : (err && err.message ? err.message : "请求失败");
    var hint = (String(why).indexOf("401") >= 0 || String(why).indexOf("403") >= 0)
      ? "未登录或登录已过期（请刷新并输入用户名密码）"
      : (String(why).indexOf("5") === 0 || String(why).indexOf("HTTP 5") >= 0)
        ? "服务端异常，稍后重试"
        : "网络或跨域问题";
    console.error("[list] " + why + " — " + hint);
    try { flash("笔记加载失败：" + hint, true); } catch (e) {}
  } finally {
    if (request === listRequest) {
      listLoading = false;
      listAppending = false;
    }
  }
  /* 越界页码（删条目/切筛选后总数变小）回落到末页，hash 同步 */
  if (state.listPaged && !state.listError && (Number(state.page) || 1) > listPageCount()) {
    state.page = listPageCount();
    goList({ page: state.page });
    return;
  }
  renderList(); renderPanel();
  if (append) { listEl.scrollTop = scroll; }
  if (viewMode === "list" && state.mode === "read" && !state.current) { renderEmpty(); }
  if (state.foldersOk === false) { renderFolders(); }
}
/* 历史调用点写的是 loadEntries()，实际列表刷新实现是 loadList() */
function loadEntries() { return loadList(); }
/* ---------- 组件目录（#/components）：按 systems 聚合，筛选复用列表数据 ---------- */
const COMP_TYPE_LABEL = Object.assign({ command: "命令" }, TYPE_LABEL);
const COMP_TYPE_TONE = {
  incident: "ct-pink", problem: "ct-orange", change: "ct-purple",
  runbook: "ct-green", command: "ct-cyan", guide: "ct-blue", system: "ct-violet"
};

function exitComponentsView() {
  if (sideEl) { sideEl.classList.remove("comp-mode"); }
  if (compViewEl) { compViewEl.hidden = true; }
  if (compPageEl) { compPageEl.hidden = true; }
  const navEl = $("ui-nav-components");
  if (navEl) { navEl.classList.remove("active"); }
}
function renderCompChip() {
  if (!compChipEl) { return; }
  const name = state.compFilter;
  compChipEl.hidden = !name;
  if (name && compChipNameEl) { compChipNameEl.textContent = name; }
  if (name) { compChipEl.title = "清除组件筛选：" + name; }
}
function clearCompFilter() {
  if (state.compFilter) { goList({ component: null }); }
}
function filterByComponent(name) {
  goList({ component: String(name || "") });
  if (window.matchMedia("(max-width: 900px)").matches) { openListDrawer(); }
}

/* 列表标题：收藏 / 组件 / 文件夹，再按当前类型 chip 追加后缀 */
function listTitleText(folderLabel) {
  const base = pinnedOnly ? "收藏" : (state.compFilter || folderLabel);
  if (uiChip && uiChip !== "all") {
    const typeLabel = COMP_TYPE_LABEL[uiChip] || TYPE_LABEL[uiChip] || uiChip;
    return base + " · " + typeLabel;
  }
  return base;
}
/* ---------- 多条件筛选：类型 / 风险 / 环境 / 组件 / 状态 ---------- */
const RISK_LABELS = { low: "低", medium: "中", high: "高" };
const ENV_LABELS = { prod: "生产", staging: "预发", lab: "实验", any: "通用" };
const FILTER_TYPES = [
  { id: "incident", label: "故障" }, { id: "problem", label: "问题" },
  { id: "change", label: "变更" }, { id: "runbook", label: "Runbook" },
  { id: "command", label: "命令" }, { id: "guide", label: "文档" },
  { id: "system", label: "系统" }, { id: "scratch", label: "随手记" }
];
/* 每个类型的已知状态集（后端没有 states 接口，按现有状态词表收敛） */
const TYPE_STATUS_OPTIONS = {
  incident: ["open", "mitigated", "closed"],
  problem: ["open", "known-error", "fixed"],
  change: ["planned", "done", "rolled-back"],
  runbook: ["draft", "verified", "deprecated"],
  command: ["draft", "verified", "deprecated"],
  guide: ["draft", "active", "archived"],
  system: ["active", "archived"],
  scratch: []
};

function hasActiveFilter() {
  const f = state.filter || {};
  return !!((f.risk && f.risk.length) || (f.env && f.env.length) || f.system || f.tag || (f.status && f.status.length));
}
function filterModalVisible() {
  const m = $("filter-modal");
  return !!(m && !m.hidden);
}
function renderFilterBar() {
  const bar = $("filter-bar");
  if (!bar) { return; }
  const items = [];
  const f = state.filter || {};
  if (f.risk && f.risk.length) {
    items.push({ key: "risk", k: "风险", v: f.risk.map(function (x) { return RISK_LABELS[x] || x; }).join("、") });
  }
  if (f.env && f.env.length) {
    items.push({ key: "env", k: "环境", v: f.env.map(function (x) { return ENV_LABELS[x] || x; }).join("、") });
  }
  if (f.tag) { items.push({ key: "tag", k: "标签", v: f.tag }); }
  if (f.system) { items.push({ key: "system", k: "组件", v: f.system }); }
  if (f.status && f.status.length) {
    items.push({ key: "status", k: "状态", v: f.status.map(function (x) { return statusLabel("", x) || x; }).join("、") });
  }
  clear(bar);
  if (!items.length) { bar.hidden = true; return; }
  bar.hidden = false;
  bar.appendChild(el("span", { class: "fb-k", text: "筛选中：" }));
  items.forEach(function (it) {
    const chip = el("span", { class: "fb-item" });
    chip.appendChild(el("span", { class: "fb-t", text: it.k + " " + it.v }));
    const x = el("button", { class: "fb-x", type: "button", title: "移除" + it.k + "筛选", "aria-label": "移除" + it.k + "筛选", text: "✕" });
    x.addEventListener("click", function () { clearFilterKey(it.key); });
    chip.appendChild(x);
    bar.appendChild(chip);
  });
  const all = el("button", { class: "fb-clear", type: "button", text: "清除全部" });
  all.addEventListener("click", clearAllFilters);
  bar.appendChild(all);
}
function clearFilterKey(key) {
  const f = state.filter;
  if (key === "risk") { f.risk = []; }
  else if (key === "env") { f.env = []; }
  else if (key === "tag") { f.tag = ""; }
  else if (key === "system") { f.system = ""; }
  else if (key === "status") { f.status = []; }
  /* 走 goList 才会把筛选段写回 hash（U-09）：刷新/后退能还原 */
  goList({ type: uiChip, folder: state.folderPath, filter: state.filter });
}
function clearAllFilters() {
  state.filter = emptyFilter();
  uiChip = "all";
  uiSyncChips();
  uiSyncTypeNav();
  goList({ type: "all", folder: state.folderPath, filter: state.filter });
}
function filterDraftFromState() {
  const f = state.filter || {};
  return {
    tag: f.tag || "",
    type: (uiChip && uiChip !== "all") ? uiChip : "",
    risk: (f.risk || []).slice(),
    env: (f.env || []).slice(),
    system: f.system || "",
    status: (f.status || []).slice()
  };
}
function openFilterModal() {
  if (!filterModalVisible()) {
    filterDraft = filterDraftFromState();
    renderFilterGroups();
  }
  const modal = $("filter-modal");
  if (modal) { modal.hidden = false; }
  document.body.classList.add("comp-modal-open");
  const first = $("filter-close");
  if (first && first.focus) { first.focus(); }
  if (!componentsData || !componentsData.items) { loadFilterComponents(); }
}
function closeFilterModal() {
  const modal = $("filter-modal");
  if (modal) { modal.hidden = true; }
  document.body.classList.remove("comp-modal-open");
  const btn = $("ui-filter");
  if (btn && btn.focus) { btn.focus(); }
}
async function loadFilterComponents() {
  try {
    const data = await api("/api/components");
    const items = Array.isArray(data && data.items) ? data.items : [];
    componentsData = Object.assign({ scanned: 0, degraded: false }, componentsData || {}, { items: items });
  } catch (err) {
    componentsData = Object.assign({ scanned: 0, degraded: false }, componentsData || {}, { items: [] });
  }
  if (filterModalVisible()) { renderFilterGroups(); }
}
function fgGroup(title) {
  const group = el("div", { class: "fg" });
  group.appendChild(el("div", { class: "fg-t", text: title }));
  return group;
}
function fgOptButton(label, on, onclick) {
  const btn = el("button", { class: "fg-opt" + (on ? " on" : ""), type: "button", "aria-pressed": on ? "true" : "false", text: label });
  btn.addEventListener("click", onclick);
  return btn;
}
function fgOptCheck(label, on, onchange) {
  const input = el("input", { type: "checkbox", class: "fg-check" });
  input.checked = !!on;
  input.addEventListener("change", function () { onchange(input.checked); });
  const wrap = el("label", { class: "fg-opt" + (on ? " on" : "") }, [input, el("span", { text: label })]);
  return wrap;
}
function renderFilterGroups() {
  const host = $("filter-groups");
  if (!host || !filterDraft) { return; }
  clear(host);
  const draft = filterDraft;

  const typeGroup = fgGroup("类型");
  const typeOpts = el("div", { class: "fg-opts" });
  typeOpts.appendChild(fgOptButton("全部", !draft.type, function () {
    draft.type = "";
    draft.status = [];
    renderFilterGroups();
  }));
  FILTER_TYPES.forEach(function (t) {
    typeOpts.appendChild(fgOptButton(t.label, draft.type === t.id, function () {
      draft.type = (draft.type === t.id) ? "" : t.id;
      const allowed = TYPE_STATUS_OPTIONS[draft.type] || [];
      draft.status = draft.status.filter(function (s) { return allowed.indexOf(s) >= 0; });
      renderFilterGroups();
    }));
  });
  typeGroup.appendChild(typeOpts);
  host.appendChild(typeGroup);

  const riskGroup = fgGroup("风险");
  const riskOpts = el("div", { class: "fg-opts" });
  ["low", "medium", "high"].forEach(function (risk) {
    riskOpts.appendChild(fgOptCheck(RISK_LABELS[risk], draft.risk.indexOf(risk) >= 0, function (on) {
      draft.risk = on ? draft.risk.filter(function (x) { return x !== risk; }).concat([risk]) : draft.risk.filter(function (x) { return x !== risk; });
      renderFilterGroups();
    }));
  });
  riskGroup.appendChild(riskOpts);
  host.appendChild(riskGroup);

  const envGroup = fgGroup("环境");
  const envOpts = el("div", { class: "fg-opts" });
  ["prod", "staging", "lab", "any"].forEach(function (env) {
    envOpts.appendChild(fgOptCheck(ENV_LABELS[env], draft.env.indexOf(env) >= 0, function (on) {
      draft.env = on ? draft.env.filter(function (x) { return x !== env; }).concat([env]) : draft.env.filter(function (x) { return x !== env; });
      renderFilterGroups();
    }));
  });
  envGroup.appendChild(envOpts);
  host.appendChild(envGroup);

  const sysGroup = fgGroup("组件");
  const items = (componentsData && componentsData.items) || null;
  if (!items) {
    sysGroup.appendChild(el("span", { class: "fg-hint", text: "组件名单加载中…" }));
  } else {
    const sel = el("select", { class: "fg-sel", id: "filter-system", "aria-label": "按组件筛选" });
    sel.appendChild(el("option", { value: "", text: "不限组件" }));
    items.slice().sort(function (a, b) { return String(a.name).localeCompare(String(b.name)); }).forEach(function (item) {
      sel.appendChild(el("option", { value: item.name, text: item.name + "（" + (Number(item.count) || 0) + " 篇）" }));
    });
    sel.value = draft.system || "";
    sel.addEventListener("change", function () { draft.system = sel.value; });
    sysGroup.appendChild(sel);
  }
  host.appendChild(sysGroup);

  const stGroup = fgGroup("状态");
  if (!draft.type) {
    stGroup.appendChild(el("span", { class: "fg-hint", text: "先选一个类型，再按状态筛。" }));
  } else {
    const opts = TYPE_STATUS_OPTIONS[draft.type] || [];
    if (!opts.length) {
      stGroup.appendChild(el("span", { class: "fg-hint", text: "这个类型没有可筛的状态。" }));
    } else {
      const stOpts = el("div", { class: "fg-opts" });
      opts.forEach(function (st) {
        stOpts.appendChild(fgOptCheck(statusLabel(draft.type, st) || st, draft.status.indexOf(st) >= 0, function (on) {
          draft.status = on ? draft.status.filter(function (x) { return x !== st; }).concat([st]) : draft.status.filter(function (x) { return x !== st; });
          renderFilterGroups();
        }));
      });
      stGroup.appendChild(stOpts);
    }
  }
  host.appendChild(stGroup);
}
function applyFilterModal() {
  if (!filterDraft) { return; }
  state.filter = {
    tag: filterDraft.tag,
    risk: filterDraft.risk.slice(),
    env: filterDraft.env.slice(),
    system: filterDraft.system || "",
    status: filterDraft.status.slice()
  };
  uiChip = filterDraft.type || "all";
  if (state.compFilter) { state.compFilter = null; renderCompChip(); }
  uiSyncChips();
  uiSyncTypeNav();
  closeFilterModal();
  goList({ type: uiChip, folder: state.folderPath, filter: state.filter });
}
function filterTrapFocus(ev) {
  const panel = $("filter-panel");
  if (!panel) { return; }
  const nodes = Array.prototype.slice.call(panel.querySelectorAll("button, input, select, textarea, [tabindex]:not([tabindex=\"-1\"])"))
    .filter(function (n) { return !n.disabled && n.offsetParent !== null; });
  if (!nodes.length) { ev.preventDefault(); return; }
  const first = nodes[0], last = nodes[nodes.length - 1];
  if (ev.shiftKey && document.activeElement === first) { ev.preventDefault(); last.focus(); }
  else if (!ev.shiftKey && document.activeElement === last) { ev.preventDefault(); first.focus(); }
}

/* ==================================================================
   P0 · ⚙ 设置弹层：账号 / 二次验证（TOTP）/ AI 外发 / 备份
   复用 #filter-modal 的 comp-modal 视觉与交互（遮罩点击、Esc、Tab 焦点陷阱）。
   所有失败都就地显示在这一层里，不靠 1.5 秒就消失的 flash。
   ================================================================== */
let settingsData = { totp: null, ai: null, setup: null };
let settingsErrors = { account: "", totp: "", ai: "" };
let settingsToken = 0;

function settingsModalVisible() {
  const m = $("settings-modal");
  return !!(m && !m.hidden);
}
function settingsMsgOf(err) {
  return (err && err.message) ? String(err.message) : "未知错误";
}
function openSettings() {
  const modal = $("settings-modal");
  if (!modal) { return; }
  modal.hidden = false;
  document.body.classList.add("comp-modal-open");
  const first = $("settings-close");
  if (first && first.focus) { first.focus(); }
  renderSettings();
  loadSettings();
}
function closeSettings() {
  const modal = $("settings-modal");
  if (modal) { modal.hidden = true; }
  document.body.classList.remove("comp-modal-open");
  const btn = $("btn-rail-settings");
  if (btn && btn.focus) { btn.focus(); }
}
function settingsTrapFocus(ev) {
  const panel = $("settings-panel");
  if (!panel) { return; }
  const nodes = Array.prototype.slice.call(panel.querySelectorAll("button, input, select, textarea, a[href], [tabindex]:not([tabindex=\"-1\"])"))
    .filter(function (n) { return !n.disabled && n.offsetParent !== null; });
  if (!nodes.length) { ev.preventDefault(); return; }
  const first = nodes[0], last = nodes[nodes.length - 1];
  if (ev.shiftKey && document.activeElement === first) { ev.preventDefault(); last.focus(); }
  else if (!ev.shiftKey && document.activeElement === last) { ev.preventDefault(); first.focus(); }
}
function settingsSec(title, desc) {
  const box = el("section", { class: "set-sec" });
  box.appendChild(el("div", { class: "set-sec-t", text: title }));
  if (desc) { box.appendChild(el("p", { class: "set-sec-d", text: desc })); }
  return box;
}
function settingsErr(text) {
  return text ? el("p", { class: "set-err", text: text }) : null;
}
function settingsCopyBtn(text, label) {
  const btn = el("button", { class: "cm-btn", type: "button", text: label || "复制" });
  btn.addEventListener("click", function () {
    copyText(String(text || "")).then(function () { markCopied(btn, "已复制 ✓"); },
      function () { markCopied(btn, "复制失败"); });
  });
  return btn;
}
async function loadSettings() {
  const token = ++settingsToken;
  const pair = await Promise.all([
    api("/api/totp/status").then(function (v) { return { ok: true, v: v }; }, function (e) { return { ok: false, e: e }; }),
    api("/api/ai/status").then(function (v) { return { ok: true, v: v }; }, function (e) { return { ok: false, e: e }; })
  ]);
  if (token !== settingsToken) { return; }
  if (pair[0].ok) { settingsData.totp = pair[0].v || {}; settingsErrors.totp = ""; }
  else { settingsData.totp = null; settingsErrors.totp = "二次验证状态读取失败：" + settingsMsgOf(pair[0].e); }
  if (pair[1].ok) { settingsData.ai = pair[1].v || {}; settingsErrors.ai = ""; }
  else { settingsData.ai = null; settingsErrors.ai = "AI 状态读取失败：" + settingsMsgOf(pair[1].e); }
  renderSettings();
}
async function refreshTotpStatus() {
  try {
    settingsData.totp = (await api("/api/totp/status")) || {};
    settingsErrors.totp = "";
  } catch (err) {
    settingsErrors.totp = "状态刷新失败：" + settingsMsgOf(err);
  }
  renderSettings();
}
async function settingsLogout(btn) {
  btn.disabled = true;
  settingsErrors.account = "";
  try {
    await api("/api/logout", { method: "POST" });
    location.replace("/login");
  } catch (err) {
    settingsErrors.account = "退出失败：" + settingsMsgOf(err);
    btn.disabled = false;
    renderSettings();
  }
}
async function settingsTotpSetup(btn) {
  btn.disabled = true;
  try {
    settingsData.setup = (await api("/api/totp/setup", { method: "POST" })) || {};
    settingsErrors.totp = "";
  } catch (err) {
    settingsErrors.totp = "生成密钥失败：" + settingsMsgOf(err);
  }
  renderSettings();
}
async function settingsTotpEnable(input, btn) {
  const code = String((input && input.value) || "").trim();
  if (!/^\d{6}$/.test(code)) {
    settingsErrors.totp = "请输入 6 位数字验证码";
    renderSettings();
    return;
  }
  btn.disabled = true;
  try {
    await api("/api/totp/enable", { method: "POST", body: { code: code } });
    settingsData.setup = null;
    settingsErrors.totp = "";
    uiToast("二次验证已启用", "下次登录会要求输入 6 位验证码");
    await refreshTotpStatus();
  } catch (err) {
    settingsErrors.totp = "启用失败：" + settingsMsgOf(err);
    renderSettings();
  }
}
async function settingsTotpDisable(input, btn) {
  const password = String((input && input.value) || "");
  if (!password) {
    settingsErrors.totp = "请输入登录密码";
    renderSettings();
    return;
  }
  btn.disabled = true;
  try {
    await api("/api/totp/disable", { method: "POST", body: { password: password } });
    settingsErrors.totp = "";
    uiToast("二次验证已停用");
    await refreshTotpStatus();
  } catch (err) {
    settingsErrors.totp = "停用失败：" + settingsMsgOf(err);
    renderSettings();
  }
}
async function settingsToggleAi(enabled, btn) {
  btn.disabled = true;
  try {
    await api("/api/admin/ai-enabled", { method: "POST", body: { enabled: !!enabled } });
    settingsErrors.ai = "";
    settingsData.ai = (await api("/api/ai/status")) || {};
    renderSettings();
    uiToast(enabled ? "已允许 AI 外发" : "已停用 AI 外发");
  } catch (err) {
    settingsErrors.ai = "切换失败：" + settingsMsgOf(err);
    btn.disabled = false;
    renderSettings();
  }
}
function renderSettingsTotp(host) {
  const sec = settingsSec("二次验证（TOTP）", "用验证器 App 生成的 6 位码作为登录第二因子。");
  const errLine = settingsErr(settingsErrors.totp);
  if (errLine) { sec.appendChild(errLine); }
  const totp = settingsData.totp;
  if (!totp) {
    sec.appendChild(el("p", { class: "set-sec-d", text: "状态读取中…" }));
    host.appendChild(sec);
    return;
  }
  if (totp.enabled) {
    sec.appendChild(el("p", { class: "set-status", text: "已启用" }));
    const pass = el("input", { type: "password", class: "set-in", placeholder: "登录密码", autocomplete: "current-password" });
    const off = el("button", { class: "cm-btn", type: "button", text: "停用" });
    off.addEventListener("click", function () { settingsTotpDisable(pass, off); });
    sec.appendChild(el("div", { class: "set-row" }, [pass, off]));
    host.appendChild(sec);
    return;
  }
  sec.appendChild(el("p", { class: "set-status", text: "未启用" }));
  const setup = settingsData.setup;
  if (!setup) {
    const gen = el("button", { class: "cm-btn", type: "button", text: "生成密钥" });
    gen.addEventListener("click", function () { settingsTotpSetup(gen); });
    sec.appendChild(el("div", { class: "set-row" }, [gen]));
    host.appendChild(sec);
    return;
  }
  sec.appendChild(el("p", { class: "set-sec-d", text: "把密钥手动敲进验证器 App（本页不画二维码），或复制下面的 otpauth 链接。" }));
  const secretRow = el("div", { class: "set-row" });
  secretRow.appendChild(el("code", { class: "set-mono", text: String(setup.secret || "") }));
  secretRow.appendChild(settingsCopyBtn(setup.secret, "复制密钥"));
  sec.appendChild(secretRow);
  if (setup.otpauth) {
    const oaRow = el("div", { class: "set-row" });
    oaRow.appendChild(el("code", { class: "set-mono", text: String(setup.otpauth) }));
    oaRow.appendChild(settingsCopyBtn(setup.otpauth, "复制链接"));
    sec.appendChild(oaRow);
  }
  const codes = Array.isArray(setup.recovery_codes) ? setup.recovery_codes : [];
  if (codes.length) {
    sec.appendChild(el("p", { class: "set-sec-d", text: "一次性恢复码（每个只能用一次，抄下来离线保存）：" }));
    const ul = el("ul", { class: "set-codes" });
    codes.forEach(function (c) { ul.appendChild(el("li", { text: String(c) })); });
    sec.appendChild(ul);
    sec.appendChild(el("div", { class: "set-row" }, [settingsCopyBtn(codes.join("\n"), "复制全部恢复码")]));
  }
  const code = el("input", { class: "set-in", type: "text", inputmode: "numeric", maxlength: "6", placeholder: "6 位验证码", autocomplete: "one-time-code" });
  const on = el("button", { class: "cm-btn cm-primary", type: "button", text: "启用" });
  on.addEventListener("click", function () { settingsTotpEnable(code, on); });
  sec.appendChild(el("div", { class: "set-row" }, [code, on]));
  host.appendChild(sec);
}
function renderSettings() {
  const host = $("settings-body");
  if (!host) { return; }
  clear(host);

  /* 1 · 账号 */
  const acc = settingsSec("账号", "单用户实例：这台实例只有你一个账户，笔记只存在本机 vault。");
  const logout = el("button", { class: "cm-btn", type: "button", text: "退出登录" });
  logout.addEventListener("click", function () { settingsLogout(logout); });
  acc.appendChild(el("div", { class: "set-row" }, [logout]));
  const accErr = settingsErr(settingsErrors.account);
  if (accErr) { acc.appendChild(accErr); }
  host.appendChild(acc);

  /* 2 · 二次验证 */
  renderSettingsTotp(host);

  /* 3 · AI 外发 */
  const aiSec = settingsSec("AI 外发", "AI 问答/摘要会把命中的笔记片段发给模型服务；这里可以整体停掉外发。");
  const aiErr = settingsErr(settingsErrors.ai);
  if (aiErr) { aiSec.appendChild(aiErr); }
  const ai = settingsData.ai;
  if (!ai) {
    aiSec.appendChild(el("p", { class: "set-sec-d", text: "状态读取中…" }));
  } else {
    const disabled = !!ai.ai_disabled;
    const statusText = disabled ? "已停用" : (ai.enabled ? "可用" : "未配置（没有模型 key）");
    aiSec.appendChild(el("p", { class: "set-status", text: "当前：" + statusText }));
    if (disabled && ai.ai_disabled_detail) {
      aiSec.appendChild(el("p", { class: "set-sec-d", text: String(ai.ai_disabled_detail) }));
    }
    const toggle = el("button", { class: "cm-btn", type: "button", text: disabled ? "允许 AI 外发" : "停用 AI 外发" });
    toggle.addEventListener("click", function () { settingsToggleAi(disabled, toggle); });
    aiSec.appendChild(el("div", { class: "set-row" }, [toggle]));
  }
  host.appendChild(aiSec);

  /* 4 · 备份 */
  const bak = settingsSec("备份", "整库打包 zip（排除 _derived/_trash），下载的是当前 vault 的完整副本。");
  const dl = el("a", { class: "cm-btn set-dl", href: "/api/export/archive", download: "kb-backup.zip", text: "下载备份" });
  bak.appendChild(el("div", { class: "set-row" }, [dl]));
  host.appendChild(bak);
}

async function showComponents() {
  if (typeof closeDrawer === "function") { closeDrawer(); }
  if (sideEl) { sideEl.classList.add("comp-mode"); }
  if (compViewEl) { compViewEl.hidden = false; }
  const navEl = $("ui-nav-components");
  if (navEl) { navEl.classList.add("active"); }
  if (listTitleEl) { listTitleEl.textContent = "组件目录"; listTitleEl.title = "组件目录"; }
  if (listCountEl) { listCountEl.textContent = "…"; }
  if (compGridEl) {
    clear(compGridEl);
    compGridEl.appendChild(el("p", { class: "comp-msg", text: "加载中…" }));
  }
  if (window.matchMedia("(max-width: 900px)").matches && typeof openListDrawer === "function") { openListDrawer(); }
  let data;
  try {
    data = await api("/api/components");
  } catch (err) {
    if (compGridEl) {
      clear(compGridEl);
      compGridEl.appendChild(el("p", { class: "comp-msg", text: "组件目录加载失败：" + ((err && err.message) || "请求失败") }));
    }
    if (listCountEl) { listCountEl.textContent = "加载失败"; }
    return;
  }
  componentsData = {
    items: Array.isArray(data && data.items) ? data.items : [],
    scanned: Number(data && data.scanned) || 0,
    degraded: !!(data && data.degraded)
  };
  renderComponents();
}
function renderComponents() {
  if (!compGridEl) { return; }
  const data = componentsData || { items: [], scanned: 0, degraded: false };
  clear(compGridEl);
  if (listCountEl) { listCountEl.textContent = data.items.length + " 个组件"; }
  if (data.degraded) {
    compGridEl.appendChild(el("p", { class: "comp-warn", text: "只扫描了前 " + data.scanned + " 篇笔记，统计可能不完整。" }));
  }
  if (!data.items.length) {
    compGridEl.appendChild(el("p", { class: "comp-msg", text: "还没有组件。在笔记里填 systems 字段就会出现在这里。" }));
    return;
  }
  data.items.forEach(function (item) { compGridEl.appendChild(compCard(item)); });
}
function compCard(item) {
  const card = el("button", { class: "comp-card", type: "button", title: "查看组件 " + item.name + " 的笔记" });
  card.appendChild(el("span", { class: "comp-card-top" }, [
    el("span", { class: "comp-name", text: item.name }),
    el("span", { class: "comp-count", text: (Number(item.count) || 0) + " 篇" })
  ]));
  const types = el("span", { class: "comp-types" });
  const dist = item.types || {};
  Object.keys(dist).sort(function (a, b) {
    return (dist[b] - dist[a]) || (a < b ? -1 : a > b ? 1 : 0);
  }).forEach(function (type) {
    types.appendChild(el("span", {
      class: "comp-tt " + (COMP_TYPE_TONE[type] || "ct-muted"),
      text: (COMP_TYPE_LABEL[type] || type || "其他") + " " + dist[type]
    }));
  });
  card.appendChild(types);
  card.appendChild(el("span", { class: "comp-date", text: item.updated ? "最近更新 " + item.updated : "最近更新 —" }));
  card.addEventListener("click", function () {
    /* 组件详情也进 hash：#/components/<名字>，刷新/后退都能落回同一页 */
    if (item.docId) { goHash("#/components/" + encodeURIComponent(item.name)); return; }
    filterByComponent(item.name);
  });
  return card;
}
/* ---------- 组件页：组件笔记的 aggregate 分组 ---------- */
const COMP_PAGE_ORDER = [
  ["incident", "故障案例"], ["runbook", "Runbook"], ["command", "命令"], ["guide", "文档"],
  ["problem", "问题"], ["change", "变更"], ["scratch", "随手记"], ["system", "组件笔记"]
];
let compPageToken = 0;
async function showComponentPage(docId, name) {
  if (!compPageEl) { return; }
  viewMode = "comp-page";
  const colEl = document.querySelector(".col");
  if (colEl) { colEl.classList.remove("wide"); }
  hideAllPanes();
  compPageEl.hidden = false;
  if (tocEl) { tocEl.hidden = true; }
  midEl.scrollTop = 0;
  clear(compPageEl);
  compPageEl.appendChild(el("p", { class: "cp-loading", text: "正在汇总 " + name + " 的组件笔记…" }));
  const token = ++compPageToken;
  let data;
  try {
    data = await api("/api/entry/" + encodeURIComponent(docId) + "/aggregate");
  } catch (err) {
    if (token !== compPageToken) { return; }
    clear(compPageEl);
    compPageEl.appendChild(el("p", { class: "cp-loading", text: "组件页加载失败：" + ((err && err.message) || "请求失败") }));
    return;
  }
  if (token !== compPageToken) { return; }
  renderCompPage(name, data || {});
}
function renderCompPage(name, data) {
  if (!compPageEl) { return; }
  clear(compPageEl);
  const groups = data.groups || {};
  const total = Number(data.total) || 0;
  const head = el("div", { class: "cp-head" }, [
    el("p", { class: "cp-kicker", text: "组件" }),
    el("h1", { class: "cp-title", text: data.component || name || "组件" }),
    el("p", { class: "cp-sub", text: "共 " + total + " 篇相关笔记" })
  ]);
  compPageEl.appendChild(head);
  if (data.degraded) {
    compPageEl.appendChild(el("p", { class: "cp-warn", text: "组件关联只扫描了部分笔记，统计可能不完整。" }));
  }
  const wrap = el("div", { class: "cp-groups" });
  COMP_PAGE_ORDER.slice(0, 4).forEach(function (pair) {
    wrap.appendChild(compPageGroup(pair[1], groups[pair[0]] || []));
  });
  COMP_PAGE_ORDER.slice(4).forEach(function (pair) {
    const rows = groups[pair[0]] || [];
    if (rows.length) { wrap.appendChild(compPageGroup(pair[1], rows)); }
  });
  compPageEl.appendChild(wrap);
}
function compPageGroup(title, rows) {
  const sec = el("section", { class: "cp-group" });
  sec.appendChild(el("div", { class: "cp-group-t" }, [
    el("span", { text: title }),
    el("span", { class: "cp-num", text: String(rows.length) })
  ]));
  if (!rows.length) {
    sec.appendChild(el("p", { class: "cp-empty", text: "暂无" }));
    return sec;
  }
  rows.forEach(function (row) {
    const kind = cardTypeOf(row);
    const conf = CARD_TYPE[kind] || CARD_TYPE.doc;
    const ico = el("span", { class: "cp-ico " + conf.ico });
    ico.appendChild(iconSvg(kind));
    const item = el("button", { class: "cp-item", type: "button", title: row.title || row.id }, [
      ico,
      el("span", { class: "cp-item-t", text: row.title || row.id }),
      el("span", { class: "cp-item-m", text: [statusLabel(row.type, row.status) || row.status || "", row.date || ""].filter(Boolean).join(" · ") })
    ]);
    item.addEventListener("click", function () { selectEntry(row.id); });
    sec.appendChild(item);
  });
  return sec;
}
function bindComponents() {
  const nav = $("ui-nav-components");
  if (nav) {
    nav.addEventListener("click", function () {
      if (location.hash === "#/components") { showComponents(); return; }
      location.hash = "#/components";
    });
  }
  if (compChipEl) { compChipEl.addEventListener("click", clearCompFilter); }
  const genBtn = $("comp-gen");
  if (genBtn) { genBtn.addEventListener("click", openCompModal); }
  if (compMaskEl) { compMaskEl.addEventListener("click", closeCompModal); }
  if (compCancelEl) { compCancelEl.addEventListener("click", closeCompModal); }
  if (compCloseEl) { compCloseEl.addEventListener("click", closeCompModal); }
  if (compSubmitEl) { compSubmitEl.addEventListener("click", submitCompTags); }
  document.addEventListener("keydown", function (ev) {
    if (!compModalVisible()) { return; }
    if (ev.key === "Escape") { ev.preventDefault(); closeCompModal(); return; }
    if (ev.key === "Tab") { compTrapFocus(ev); }
  });
}

/* ---------- 从标签生成组件关联：勾选 → dry_run 预览 → 二次确认才落盘 ---------- */
function compModalVisible() { return !!(compModalEl && !compModalEl.hidden); }
function closeCompModal() {
  if (!compModalEl) { return; }
  compModalEl.hidden = true;
  document.body.classList.remove("comp-modal-open");
  const gen = $("comp-gen");
  if (gen && gen.focus) { gen.focus(); }
}
function compSyncFoot() {
  if (compSubmitEl) { compSubmitEl.disabled = !compSelected.length; }
}
function compResetConfirm() {
  compConfirmed = false;
  if (compSubmitEl) { compSubmitEl.textContent = "生成"; }
  if (compPreviewEl) { compPreviewEl.hidden = true; compPreviewEl.textContent = ""; }
}
function compTrapFocus(ev) {
  if (!compPanelEl) { return; }
  const items = Array.prototype.filter.call(
    compPanelEl.querySelectorAll("button, input, [tabindex]:not([tabindex='-1'])"),
    function (node) { return !node.disabled && node.offsetParent !== null; });
  if (!items.length) { return; }
  const first = items[0], last = items[items.length - 1];
  if (ev.shiftKey && document.activeElement === first) { ev.preventDefault(); last.focus(); }
  else if (!ev.shiftKey && document.activeElement === last) { ev.preventDefault(); first.focus(); }
}
async function openCompModal() {
  if (!compModalEl) { return; }
  compTags = [];
  compSelected = [];
  compResetConfirm();
  compSyncFoot();
  compModalEl.hidden = false;
  document.body.classList.add("comp-modal-open");
  if (compPanelEl && compPanelEl.focus) { compPanelEl.focus(); }
  if (!compListEl) { return; }
  clear(compListEl);
  compListEl.appendChild(el("p", { class: "cm-msg", text: "加载标签…" }));
  let data;
  try {
    data = await api("/api/components/tag-candidates");
  } catch (err) {
    clear(compListEl);
    compListEl.appendChild(el("p", { class: "cm-msg", text: "标签加载失败：" + ((err && err.message) || "请求失败") }));
    return;
  }
  compTags = Array.isArray(data && data.items) ? data.items : [];
  renderCompTagList(data);
}
function renderCompTagList(data) {
  if (!compListEl) { return; }
  clear(compListEl);
  if (data && data.degraded) {
    compListEl.appendChild(el("p", { class: "cm-warn", text: "只扫描了前 " + (Number(data.scanned) || 0) + " 篇笔记，标签可能不全。" }));
  }
  if (!compTags.length) {
    compListEl.appendChild(el("p", { class: "cm-msg", text: "还没有标签。先给笔记打上 tags，再回来生成组件。" }));
    return;
  }
  compTags.forEach(function (item) {
    const box = el("input", { type: "checkbox", class: "cm-check" });
    box.addEventListener("change", function () {
      const at = compSelected.indexOf(item.tag);
      if (box.checked && at < 0) { compSelected.push(item.tag); }
      if (!box.checked && at >= 0) { compSelected.splice(at, 1); }
      compResetConfirm();
      compSyncFoot();
    });
    const kids = [box,
      el("span", { class: "cm-name", text: item.tag }),
      el("span", { class: "cm-count", text: (Number(item.count) || 0) + " 篇" })];
    if (item.linked) { kids.push(el("span", { class: "cm-linked", text: "已关联" })); }
    compListEl.appendChild(el("label", { class: "cm-row" }, kids));
  });
}
async function submitCompTags() {
  if (!compSelected.length) { return; }
  const tags = compSelected.slice();
  if (compSubmitEl) { compSubmitEl.disabled = true; }
  try {
    if (!compConfirmed) {
      const preview = await api("/api/components/from-tags", { method: "POST", body: { tags: tags, dry_run: true } });
      compConfirmed = true;
      if (compPreviewEl) {
        compPreviewEl.hidden = false;
        compPreviewEl.textContent = preview.updated
          ? "将更新 " + preview.updated + " 篇笔记" + (preview.skipped ? "，跳过 " + preview.skipped + " 篇（已关联）" : "")
          : "没有可更新的笔记（选中的标签都已关联）。";
      }
      if (compSubmitEl) { compSubmitEl.textContent = "确认生成"; compSubmitEl.disabled = false; }
      return;
    }
    const result = await api("/api/components/from-tags", { method: "POST", body: { tags: tags, dry_run: false } });
    closeCompModal();
    uiToast("已关联 " + (Number(result.updated) || 0) + " 篇笔记",
            result.skipped ? "跳过 " + result.skipped + " 篇（已关联过）" : "");
    await showComponents();
  } catch (err) {
    compResetConfirm();
    compSyncFoot();
    uiToast("生成失败", (err && err.message) || "请求失败");
  }
}

async function refreshHealth() {
  try { state.rss = Number((await api("/api/health")).rss_mb) || 0; } catch (err) { state.rss = 0; }
}

/* ---------- 中栏：阅读态 / 编辑态 ---------- */

/* 当前笔记的文件夹：meta 里显式写了 folder（含空串=未分类）就以它为准，否则回落到列表项 */
function noteFolder(current) {
  if (!current) { return ""; }
  const meta = current.meta || {};
  if (Object.prototype.hasOwnProperty.call(meta, "folder")) { return normFolder(meta.folder); }
  const hit = state.entries.filter(function (e) { return e.id === current.id; })[0];
  return normFolder(hit && hit.folder);
}
/* 编辑态看不到阅读视图的 .meta，工具栏这个位置按钮承担同一件事 */
function syncEditorFolder(current) {
  if (!edFolderBtn) { return; }
  const cur = current || state.current;
  if (!cur) { edFolderBtn.hidden = true; return; }
  const folder = noteFolder(cur);
  edFolderBtn.hidden = false;
  edFolderBtn.textContent = (folder || "未分类") + " \u203a";
  edFolderBtn.title = "所在文件夹：" + (folder || "未分类") + "（点击移动）";
  edFolderBtn.setAttribute("aria-label", "移动笔记，当前文件夹 " + (folder || "未分类"));
}
function metaLine(current) {
  const meta = (current && current.meta) || {};
  const hit = state.entries.filter(function (e) { return e.id === current.id; })[0];
  const date = meta.date || (hit && hit.date) || "";
  const time = hm(hit && hit.mtime);
  const folder = noteFolder(current);
  clear(metaEl);
  /* 面包屑：全部笔记 / 文件夹路径，整块可点，打开「移动到…」 */
  const crumb = el("button", { class: "crumb", type: "button", title: "移动到…（当前：" + (folder || "未分类") + "）" });
  crumb.appendChild(el("span", { class: "cname", text: "全部笔记" }));
  const parts = folder ? folder.split("/") : [];
  if (!parts.length) {
    crumb.appendChild(el("span", { class: "csep", text: "/" }));
    crumb.appendChild(el("span", { class: "cname", text: "未分类" }));
  } else {
    parts.forEach(function (part) {
      crumb.appendChild(el("span", { class: "csep", text: "/" }));
      crumb.appendChild(el("span", { class: "cname", text: part }));
    });
  }
  crumb.addEventListener("click", openMoveDialog);
  const crumbHost = document.getElementById("ui-crumbs") || metaEl;
  if (crumbHost !== metaEl) { clear(crumbHost); }
  crumbHost.appendChild(crumb);
  const when = date || (hit && hit.date) || (/^\d{4}-\d{2}-\d{2}/.test(current.id || "") ? current.id.slice(0, 10) : "");
  const rel = hit ? relTime(hit.mtime, when) : "";
  const bits = [];
  if (when) { bits.push("创建 " + when); }
  if (rel) { bits.push("更新 " + rel); }
  const status = statusLabel(meta.type || current.type, meta.status);
  if (status) { bits.push(status); }
  bits.forEach(function (t, i) {
    if (i) { metaEl.appendChild(el("span", { class: "sep", text: "·" })); }
    metaEl.appendChild(el("span", { text: t }));
  });
  syncEditorFolder(current);
}
/* ---------- 首页 ---------- */
function homeStats() {
  const list = state.entries || [];
  const now = Date.now() / 1000;
  const week = list.filter(function (e) { return e.mtime && now - e.mtime < 7 * 86400; }).length;
  const untagged = list.filter(function (e) { return !(e.tags && e.tags.length) && !(e.systems && e.systems.length); }).length;
  const todayStr = (function () {
    const d = new Date();
    return d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2);
  })();
  const today = list.filter(function (e) { return (e.date || (e.id || "").slice(0, 10)) === todayStr; }).length;
  return { total: state.folderTotal ?? list.length, week: week, untagged: untagged, today: today };
}

function homeShortcut(label, icon, onclick) {
  return el("button", { class: "home-act", type: "button", onclick: onclick }, [
    el("span", { class: "home-act-ic", text: icon }),
    el("span", { text: label })
  ]);
}

/* 手机端抽屉默认收起：/api/folders 失败时抽屉里的重试看不见，就在首页顶部补一条可见的「重试」。 */
function homeLoadFailBanner() {
  if (!matchMedia("(max-width:768px)").matches) { return null; }
  if (!(state.foldersOk === false || state.listError)) { return null; }
  const why = state.folderError || (state.listError && state.listError.message) || "请求失败";
  const wrap = el("div", { class: "home-fail" });
  wrap.appendChild(el("p", { class: "home-fail-t", text: "首屏加载失败：" + why + "。" }));
  wrap.appendChild(el("button", { class: "btn home-fail-btn", type: "button", text: "重试",
    onclick: function () { retryFolders(); } }));
  return wrap;
}

let homeDataToken = 0;
function homeSec(title) {
  const sec = el("section", { class: "home-sec" });
  sec.appendChild(el("h2", { class: "home-sec-t", text: title }));
  return sec;
}
function homeReviewRows() {
  return ((auditData && auditData.expiring) || []).slice().sort(function (a, b) {
    return (Number(a.days) || 0) - (Number(b.days) || 0);
  }).slice(0, 5);
}
function fillHomeReview() {
  const host = $("home-review");
  if (!host) { return; }
  clear(host);
  const rows = homeReviewRows();
  if (!rows.length) {
    host.appendChild(el("p", { class: "home-empty", text: "没有需要复核的文档" }));
    return;
  }
  rows.forEach(function (row) {
    const days = Number(row.days) || 0;
    const when = days < 0 ? "已过期 " + (-days) + " 天" : "还有 " + days + " 天";
    const item = el("button", { class: "home-item home-review-item", type: "button", title: row.title || row.id }, [
      el("span", { class: "home-ico" }, iconSvg("runbook")),
      el("span", { class: "home-item-t", text: row.title || row.id }),
      el("span", { class: "home-item-m" + (days < 0 ? " is-over" : ""), text: when })
    ]);
    item.addEventListener("click", function () { selectEntry(row.id); });
    host.appendChild(item);
  });
}
function fillHomeTodo() {
  const count = $("home-todo-count");
  if (count && todoData) {
    count.textContent = String(todoData.open ?? (todoData.items || []).filter(function (t) { return !t.done; }).length);
  }
  const host = $("home-todo");
  if (!host) { return; }
  clear(host);
  if (!todoData) {
    host.appendChild(el("p", { class: "home-empty", text: "待办加载中…" }));
    return;
  }
  const items = todoData.items || [];
  const open = Number(todoData.open) || items.filter(function (t) { return !t.done; }).length;
  const total = Number(todoData.total) || items.length;
  const row = el("button", { class: "home-todo-row", type: "button", title: "打开待办" }, [
    el("span", { class: "home-todo-n", text: String(open) }),
    el("span", { class: "home-todo-k", text: "项未完成" }),
    el("span", { class: "home-todo-m", text: "共 " + total + " 项 · 查看待办 ›" })
  ]);
  row.addEventListener("click", function () { goHash("#/todos"); });
  host.appendChild(row);
}
function fillHomeCheck() {
  const host = $("home-check");
  if (!host) { return; }
  clear(host);
  const stats = (auditData && auditData.stats) || {};
  [["untagged", "未打标签"], ["deadlinks", "死链"], ["duplicates", "重复标题"],
   ["pending_review", "待复核手册"]].forEach(function (pair) {
    const n = Number(stats[pair[0]]) || ((auditData && auditData[pair[0]]) || []).length;
    const cell = el("button", { class: "home-check-i", type: "button", title: "查看" + pair[1] }, [
      el("b", { text: String(n) }), el("span", { text: pair[1] })
    ]);
    cell.addEventListener("click", function () { goAudit(pair[0]); });
    host.appendChild(cell);
  });
  const go = el("button", { class: "home-check-go", type: "button", text: "打开体检 ›" });
  go.addEventListener("click", function () { goHash("#/audit"); });
  host.appendChild(go);
}
async function loadHomeData() {
  const token = ++homeDataToken;
  const tasks = [];
  if (!auditData) {
    tasks.push(api("/api/audit").then(function (d) { auditData = d || null; }).catch(function () {}));
  }
  if (!todoData) {
    tasks.push(api("/api/todos").then(function (d) { todoData = d || null; }).catch(function () {}));
  }
  if (tasks.length) { await Promise.all(tasks); }
  if (token !== homeDataToken || viewMode !== "home") { return; }
  fillHomeReview();
  fillHomeTodo();
  fillHomeCheck();
}

function renderHome() {
  if (!homeEl) { return; }
  clear(homeEl);
  const fail = homeLoadFailBanner();
  if (fail) { homeEl.appendChild(fail); }
  const stats = homeStats();
  const head = el("header", { class: "home-head" }, [
    el("h1", { class: "home-h1", text: "知识工作台" }),
    el("p", { class: "home-sub", text: (function () {
      const d = new Date();
      return d.getFullYear() + " 年 " + (d.getMonth() + 1) + " 月 " + d.getDate() + " 日 · 今天新增 " + stats.today + " 篇";
    })() })
  ]);
  const heroActions = el("div", { class: "home-hero-actions" }, [
    el("button", { class: "home-create", type: "button", text: "＋ 新建笔记",
      onclick: function () { newBtn.click(); } }),
    el("button", { class: "home-import", type: "button", text: "导入文件",
      onclick: function () { openDrawer(); setDrawerTab("files"); } })
  ]);
  head.appendChild(heroActions);
  homeEl.appendChild(head);


  const metaLine = el("div", { class: "home-meta" });
  [["" + stats.total, "篇笔记", function () {
     pinnedOnly = false;
     state.compFilter = null;
     renderCompChip();
     goList({ type: "all", folder: null, filter: emptyFilter() });
   }],
   ["—", "未完成待办", function () { todoData = null; goHash("#/todos"); }, "home-todo-count"],
   ["" + stats.untagged, "待补标签", function () { goAudit("untagged"); }]]
    .forEach(function (row) {
      const cell = el("button", { class: "home-meta-i", type: "button", title: "查看 " + row[1] }, [
        el("b", { id: row[3], text: row[0] }), el("span", { text: row[1] })
      ]);
      cell.addEventListener("click", row[2]);
      metaLine.appendChild(cell);
    });
  homeEl.appendChild(metaLine);

  const ask = el("input", { class: "home-ask", type: "text", id: "home-ask",
    placeholder: "向知识库提问…", "aria-label": "向知识库提问", autocomplete: "off", spellcheck: "false" });
  const lastId = lastEntryId();
  const lastEntry = lastId && (state.entries || []).filter(function (e) { return e.id === lastId; })[0];
  if (lastEntry) {
    const rec = progressMap[lastId] || {};
    const pct = rec.ratio ? Math.round(rec.ratio * 100) : 0;
    const chars = charCountOf(lastEntry);
    const mins = Math.max(1, Math.round((chars * (1 - (rec.ratio || 0))) / 400));
    const track = el("span", { class: "home-band-bar" });
    track.appendChild(el("i", { style: "width:" + Math.max(4, pct) + "%" }));
    const band = el("button", { class: "home-band", type: "button", onclick: function () { selectEntry(lastId); } }, [
      el("span", { class: "home-band-k", text: "继续阅读" }),
      el("span", { class: "home-band-t", text: lastEntry.title || lastEntry.id }),
      el("span", { class: "home-band-m", text: (pct ? "读到 " + pct + "%" : "从头开始") + " · 剩约 " + mins + " 分钟" }),
      track
    ]);
    homeEl.appendChild(band);
  }
  const askForm = el("form", { class: "home-question" }, [
    ask, el("button", { class: "home-question-submit", type: "submit", text: "提问" })
  ]);
  askForm.addEventListener("submit", function (ev) {
    ev.preventDefault();
    const q = ask.value.trim();
    if (!q) { ask.focus(); return; }
    ask.value = "";
    openAsk();
    if (aiInputEl) { aiInputEl.value = q; }
    runAsk();
  });
  homeEl.appendChild(askForm);

  const review = homeSec("今日复核");
  review.appendChild(el("div", { id: "home-review" }));

  const todo = homeSec("待办");
  todo.appendChild(el("div", { id: "home-todo" }));

  const recent = el("section", { class: "home-sec home-recent" });
  const recentList = (state.entries || []).slice().sort(function (a, b) { return (b.mtime || 0) - (a.mtime || 0); }).slice(0, 12);
  recent.appendChild(el("h2", { class: "home-sec-t", text: "最近编辑" }));
  if (!recentList.length) {
    recent.appendChild(el("p", { class: "home-empty", text: "还没有笔记，点击「新建笔记」开始。" }));
  }
  recentList.forEach(function (entry) {
    const row = el("button", { class: "home-item", type: "button",
      onclick: function () { selectEntry(entry.id); } });
    row.appendChild(el("span", { class: "home-ico" }, iconSvg(cardTypeOf(entry))));
    row.appendChild(el("span", { class: "home-item-t", text: entry.title || entry.id }));
    row.appendChild(el("span", { class: "home-item-m", text: (entry.date || "") + " · " + fmtChars(charCountOf(entry)) }));
    recent.appendChild(row);
  });

  const check = homeSec("体检");
  check.appendChild(el("div", { class: "home-check", id: "home-check" }));
  const followup = el("div", { class: "home-followup" }, [review, todo, check]);
  homeEl.appendChild(el("div", { class: "home-dashboard" }, [recent, followup]));

  fillHomeReview();
  fillHomeTodo();
  fillHomeCheck();
  loadHomeData();
}

function showHome() {
  if (!homeEl) { return; }
  exitComponentsView();
  if (state.current && !state.current.id) {
    if (draftHasContent()) { flushDraft(); } else { dropDraft(NEW_KEY); }
  }
  if (bootSettled) { closeListPanel(); }
  viewMode = "home";
  state.current = null;
  state.mode = "read";
  readEl.hidden = true;
  editEl.hidden = true;
  emptyEl.hidden = true;
  homeEl.hidden = false;
  const colEl = document.querySelector(".col");
  if (colEl) { colEl.classList.add("wide"); }
  if (tocEl) { tocEl.hidden = true; }
  renderTocIdle();
  if (todosViewEl) { todosViewEl.hidden = true; }
  if (auditViewEl) { auditViewEl.hidden = true; }
  midEl.scrollTop = 0;
  renderHome();
  renderPanel();
}

function renderEmpty() {
  readEl.hidden = true;
  editEl.hidden = true;
  emptyEl.hidden = false;
  if (state.listError) {
    emptyEl.textContent = "读不到笔记列表：" + state.listError.message;
  } else if (listLoading) {
    emptyEl.textContent = "正在加载笔记…";
  } else if (state.current === null && state.entries.length) {
    emptyEl.textContent = "还没有选中笔记。打开笔记列表选择一条，或新建笔记。";
  } else {
    emptyEl.textContent = "还没有笔记，点击「新建笔记」开始。";
  }
}
/* ---------- 正文头部：风险 / 有效期 / 命令体（不进 paintBody 分片路径） ---------- */
function currentMetaValue(cur, key) {
  if (!cur) { return ""; }
  const meta = (cur && cur.meta) || {};
  if (meta[key] !== undefined && meta[key] !== null && meta[key] !== "") { return meta[key]; }
  const hit = (state.entries || []).filter(function (e) { return e.id === cur.id; })[0];
  return hit ? hit[key] : "";
}
const REVIEW_LABELS = { verified: "通过复核", changes: "需要修订", deprecated: "停用" };

function announceRunbookReview(entry, outcome) {
  if (outcome !== "verified") {
    uiToast("复核已登记", REVIEW_LABELS[outcome]);
  } else if (entry.review?.pending) {
    uiToast("已登记，仍待复核", entry.review.reason);
  } else {
    uiToast("复核已通过", [entry.review?.verify_env, entry.review?.verify_version].filter(Boolean).join(" · "));
  }
}

function showRunbookReview(entry) {
  const log = (entry.reviews || []).slice().reverse().map(function (item) {
    return el("li", {}, [
      el("strong", { text: String(item.at || "").slice(0, 10) + " · " + (item.reviewer || "快捷复核") + " · " + REVIEW_LABELS[item.outcome] }),
      el("p", { text: [item.environment, item.version, item.evidence].filter(Boolean).join(" · ") }),
      el("small", { text: item.next_review ? "下次复核 " + item.next_review : item.outcome === "deprecated" ? "已停用" : "" })
    ]);
  });
  const history = el("details", { class: "review-history" }, [
    el("summary", { text: "复核历史（" + log.length + "）" }), el("ol", {}, log)
  ]);
  const outcome = el("select", { required: true });
  Object.keys(REVIEW_LABELS).forEach(function (key) {
    outcome.appendChild(el("option", { value: key, text: REVIEW_LABELS[key] }));
  });
  const reviewer = el("input", { required: true, maxlength: 80, autocomplete: "off" });
  const environment = el("input", { required: true, maxlength: 120, value: entry.meta.env || entry.meta.verify_env || "" });
  const version = el("input", { maxlength: 120, placeholder: "例如 Kubernetes 1.34", value: entry.meta.version || entry.meta.verify_version || "" });
  const evidence = el("textarea", { required: true, maxlength: 2000, rows: 4 });
  const next = el("input", { type: "date", required: true });
  const now = new Date();
  next.min = fmtDate(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1));
  next.value = fmtDate(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 90));
  const field = (label, control) => el("label", { class: "fld" }, [el("span", { text: label }), control]);
  const environmentField = field("验证环境", environment);
  const versionField = field("适用版本", version);
  const nextField = field("下次复核", next);
  outcome.addEventListener("change", function () {
    environmentField.hidden = versionField.hidden = outcome.value !== "verified";
    environment.required = !environmentField.hidden;
    nextField.hidden = outcome.value === "deprecated";
    next.required = !nextField.hidden;
    if (!next.required) { next.value = ""; }
  });

  const error = el("p", { class: "err", role: "alert" });
  const form = el("form", { id: "runbook-review-form", class: "runbook-review-form" }, [
    field("结论", outcome), field("复核人", reviewer), environmentField, versionField,
    field("验证证据或修订说明", evidence), nextField, error
  ]);
  const save = el("button", { class: "btn", type: "submit", form: form.id, text: "登记复核" });
  form.addEventListener("submit", async function (ev) {
    ev.preventDefault();
    save.disabled = true;
    error.textContent = "";
    const submittedOutcome = outcome.value;
    try {
      const updated = await api("/api/entry/" + encodeURIComponent(entry.id) + "/review", {
        method: "POST", body: {
          revision: entry.revision, outcome: submittedOutcome, reviewer: reviewer.value,
          environment: environment.value, version: version.value,
          evidence: evidence.value, next_review: next.value
        }
      });
      auditData = null;
      closeModal();
      if (state.current === entry && state.mode === "read") {
        state.current = updated;
        renderRead();
        renderPanel();
        loadHistory();
      }
      announceRunbookReview(updated, submittedOutcome);
      if (viewMode === "audit") { await renderAudit(); }
      await loadList();
    } catch (err) {
      error.textContent = err.message;
    } finally { save.disabled = false; }
  });
  openModal("复核运行手册 · " + entry.meta.title, [history, form], [
    el("button", { class: "btn-mini", type: "button", text: "关闭", onclick: closeModal }), save
  ]);
}

function renderReadAlerts(cur) {
  const host = $("read-alerts");
  if (!host) { return; }
  clear(host);
  if (!cur) { host.hidden = true; return; }
  const risk = String(currentMetaValue(cur, "risk") || "").trim().toLowerCase();
  const expires = String(currentMetaValue(cur, "expires") || "").trim();
  const type = String(currentMetaValue(cur, "type") || "").trim();
  const command = String(((cur.meta || {}).command) || "").trim();
  if (cur.id && type === "runbook") {
    host.appendChild(el("button", { class: "btn-mini", type: "button", text: "复核运行手册",
      onclick: function () { showRunbookReview(cur); } }));
    const latest = (cur.reviews || []).at(-1);
    if (latest?.outcome === "verified") {
      host.appendChild(el("p", { class: "ra", text: "最近验证 " + latest.environment + " · " + latest.version }));
    }
  }
  const env = String(currentMetaValue(cur, "env") || "").trim().toLowerCase();
  const readonly = isReadonlyEntry({ readonly: currentMetaValue(cur, "readonly") });
  if (risk === "high") {
    host.appendChild(el("div", { class: "ra ra-risk", role: "note" }, [
      el("span", { class: "ra-ico", text: "!" }),
      el("span", { text: "高风险操作，先在本地/预发验证" })
    ]));
  }
  const days = expiresDays(expires);
  if (days !== null && days < 0) {
    host.appendChild(el("div", { class: "ra ra-exp", role: "note" }, [
      el("span", { class: "ra-ico", text: "!" }),
      el("span", { text: "本文已于 " + expires + " 过期，结论可能失效" })
    ]));
  } else if (days !== null && days <= 30) {
    host.appendChild(el("div", { class: "ra ra-exp", role: "note" }, [
      el("span", { class: "ra-ico", text: "!" }),
      el("span", { text: "将在 " + days + " 天后到期" })
    ]));
  }
  /* v19 §4.19：只有服务端派生的 review.pending 才能决定横幅，非 runbook 永不出现 */
  if (type === "runbook" && cur.review && cur.review.pending === true) {
    const reason = String(cur.review.reason || "").trim();
    const go = el("button", { class: "ra-act", type: "button", text: "去复核" });
    go.addEventListener("click", function () { openVerifyModal(); });
    host.appendChild(el("div", { class: "ra ra-exp ra-review", role: "note" }, [
      el("span", { class: "ra-ico", text: "!" }),
      el("span", { class: "ra-text", text: "当前版本待复核" + (reason ? " · " + reason : "") }),
      go
    ]));
  }
  if (type === "command" && command) {
    const head = el("div", { class: "command-head" });
    head.appendChild(el("span", { class: "command-k", text: "命令" }));
    if (readonly) { head.appendChild(el("span", { class: "c-badge s-muted", text: "只读" })); }
    if (env) { head.appendChild(el("span", { class: "c-badge s-muted", text: ENV_LABELS[env] || env })); }
    const copy = el("button", { class: "command-copy", type: "button", text: "复制" });
    copy.addEventListener("click", function () {
      copyText(command).then(function () { uiToast("命令已复制", command); },
        function () { uiToast("复制失败", "请手动选中命令复制"); });
    });
    head.appendChild(copy);
    host.appendChild(el("div", { class: "command-box" }, [
      head,
      el("pre", { class: "command-body", text: command })
    ]));
  }
  host.hidden = !host.firstChild;
}

function renderRead() {
  const current = state.current;
  if (!current) { renderEmpty(); return; }
  if (homeEl) { homeEl.hidden = true; }
  emptyEl.hidden = true;
  editEl.hidden = true;
  const colElRead = document.querySelector(".col");
  if (colElRead) { colElRead.classList.remove("wide"); }
  if (todosViewEl) { todosViewEl.hidden = true; }
  if (auditViewEl) { auditViewEl.hidden = true; }
  readEl.hidden = false;
  h1El.textContent = current.meta.title || "（无标题）";
  metaLine(current);
  try { renderReadAlerts(current); } catch (e2) { /* 提示失败不影响正文 */ }
  try { uiRenderDoc(); } catch (e) {}
  /* md.js 先整体转义原文再生结构标签，这里是唯一一处 innerHTML，内容已不可能携带用户 HTML */
  paintBody();
}
function autoGrowBody() {
  if (bodyInputEl.editor || bodyInputEl.value.length > 30000) { return; }
  bodyInputEl.style.height = "auto";
  bodyInputEl.style.height = Math.max(bodyInputEl.scrollHeight, 420) + "px";
}
/* 只有「和已保存内容不一致」的那份才算草稿：进编辑时留的底不算，避免状态行谎报 */
function liveDraft(cur) {
  if (!cur) { return null; }
  const d = readDraft(entryKey(cur));
  if (!d) { return null; }
  if (!cur.id) { return d; }
  const sameTitle = String(d.title || "") === String((cur.meta && cur.meta.title) || "");
  const sameBody = String(d.body || "") === String(cur.body || "");
  return sameTitle && sameBody ? null : d;
}

function updateEditHint() {
  const chars = String(bodyInputEl.value || "").replace(/\s/g, "").length;
  const draft = liveDraft(state.current);
  let saved = "已保存";
  if (state.dirty) { saved = "未保存"; }
  if (draft) { saved = "草稿已保存 " + hhmm(draft.at); }
  editHintEl.textContent = [saved, chars + " 字", shortcut("S") + " 保存到库"].join(" · ");
}
/* ---------- 编辑定位：双击哪一段就编辑哪一段，保存后回到原处 ---------- */
function blockIndexOf(el) {
  if (!el || !bodyEl) { return 0; }
  var node = el;
  while (node && node.parentNode !== bodyEl) { node = node.parentNode; }
  if (!node) { return 0; }
  return Math.max(0, Array.prototype.indexOf.call(bodyEl.children, node));
}

function sourceOffsetForText(text, hintRatio) {
  var body = (state.current && state.current.body) || "";
  var needle = String(text || "").replace(/\s+/g, " ").trim().slice(0, 40);
  if (!needle) { return -1; }
  var hay = body.replace(/\s+/g, " ");
  var start = Math.round(Math.max(0, Math.min(1, hintRatio || 0)) * hay.length);
  var best = -1;
  for (var probe = needle; probe.length >= 8; probe = probe.slice(0, Math.max(8, Math.floor(probe.length * 0.7)))) {
    var at = hay.indexOf(probe);
    while (at >= 0) {
      if (best < 0 || Math.abs(at - start) < Math.abs(best - start)) { best = at; }
      at = hay.indexOf(probe, at + 1);
    }
    if (best >= 0) { return Math.min(best, body.length); }
  }
  return -1;
}

function caretForElement(el) {
  /* 按"第几个块 / 总块数"估算偏移：8 万字文档上做全文 indexOf 会把主线程卡住 */
  var total = (bodyEl && bodyEl.children.length) || 1;
  var ratio = Math.max(0, Math.min(1, blockIndexOf(el) / total));
  var doc = (state.current && state.current.body) || "";
  return Math.round(doc.length * ratio);
}

function focusBodyAt(offset) {
  if (!bodyInputEl) { return; }
  var pos = Math.max(0, Math.min(bodyInputEl.value.length, offset || 0));
  bodyInputEl.focus();
  try { bodyInputEl.setSelectionRange(pos, pos); } catch (err) { /* 忽略 */ }
  var lineNo = bodyInputEl.value.slice(0, pos).split("\n").length - 1;
  midEl.scrollTop = Math.max(0, lineNo * 24 - 120);
}

function scrollToBlock(index) {
  if (!bodyEl) { return; }
  var kids = bodyEl.children;
  if (!kids.length) { return; }
  var node = kids[Math.max(0, Math.min(kids.length - 1, index))];
  if (!node || !node.getBoundingClientRect) { return; }
  var top = node.getBoundingClientRect().top - midEl.getBoundingClientRect().top + midEl.scrollTop - 80;
  midEl.scrollTop = Math.max(0, top);
}


function setMode(mode, opts) {
  const editing = mode === "edit";
  const current = state.current;
  if (editing && !current) { flash("还没有选中笔记", true); return; }
  /* v19：进编辑前先看有没有草稿——有就三选（恢复/比较/丢弃），既不静默覆盖也不静默丢 */
  if (editing && state.mode !== "edit" && !(opts && opts.skipDraftGate)) {
    const pending = pendingDraft(current);
    if (pending) { openDraftPrompt(current, pending); return; }
  }
  state.mode = editing ? "edit" : "read";
  state.editRevision = editing ? (current.revision ?? null) : null;
  /* 只在编辑态收窄顶栏/工具栏（≤480px 的布局钩子） */
  document.documentElement.classList.toggle("is-editing", editing);
  tbViewEl.hidden = editing; tbEditEl.hidden = !editing;
  syncHeaderHeight();  /* 编辑态顶栏多一行（保存/退出），窄屏要按真实高度让出位置 */
  if (!editing) {
    var backIndex = state.editAnchorIndex;
    var backFraction = null;
    if (bodyInputEl && editEl && !editEl.hidden) {
      var allLines = bodyInputEl.value.split("\n").length || 1;
      var caretLine = bodyInputEl.value.slice(0, bodyInputEl.selectionStart || 0).split("\n").length - 1;
      backFraction = Math.max(0, Math.min(1, caretLine / allLines));
    }
    state.dirty = false; renderRead(); syncDraftBar();
    (function (frac, idx) {
      setTimeout(function () {
        if (frac != null) {
          var max = midEl.scrollHeight - midEl.clientHeight;
          midEl.scrollTop = Math.max(0, Math.round(max * frac) - 60);
        } else if (idx != null) {
          scrollToBlock(idx);
        }
      }, 0);
    })(backFraction, backIndex);
    state.editAnchorIndex = null;
    return;
  }
  readEl.hidden = true; emptyEl.hidden = true; editEl.hidden = false;
  if (todosViewEl) { todosViewEl.hidden = true; }
  if (auditViewEl) { auditViewEl.hidden = true; }
  titleInputEl.value = current.meta.title || "";
  bodyInputEl.value = current.body || "";
  ED_UNDO.stack.length = 0;
  ED_UNDO.redo.length = 0;
  ED_UNDO.last = 0;
  state.dirty = false;
  /* v19：进编辑只记基线，不写草稿；title/body 偏离基线才落 localStorage */
  state.editBase = {
    title: String((current.meta && current.meta.title) || ""),
    body: editorText(current.body),
    mtime: currentMtimeSec(current)
  };
  syncEditorFolder(current);
  updateEditHint();
  autoGrowBody();
  edSetMode(edMode);
  mountEditorCM();
  if (state.pendingCaret != null) {
    focusBodyAt(state.pendingCaret);
    state.pendingCaret = null;
  } else {
    var viewTop = midEl.scrollTop + 80, pick = null;
    Array.prototype.forEach.call(bodyEl.children, function (node) {
      var box = node.getBoundingClientRect();
      if (!pick && box.bottom > viewTop) { pick = node; }
    });
    if (pick) { focusBodyAt(caretForElement(pick)); }
    else {
      titleInputEl.focus();
      try { titleInputEl.setSelectionRange(titleInputEl.value.length, titleInputEl.value.length); } catch (err) { /* 忽略 */ }
    }
  }
}
async function selectEntry(id) {
  /* P0：切走之前先问一句，不许静默丢掉编辑中的输入 */
  if (id !== (state.current && state.current.id) && !(await guardDirty("switch"))) { return false; }
  /* 每次真正切篇都推进一代：搜索命中的轮询定位看到换代就停，避免把高亮标到别的笔记里 */
  hitGen++;
  clearHitMarks();
  exitComponentsView();
  if (state.current && !state.current.id) { await flushDraft(); }
  rememberScroll();
  const token = ++loadToken;
  state.selected = id; markSelected();
  try {
    const data = await api("/api/entry/" + encodeURIComponent(id));
    if (token !== loadToken) { return; }
    state.current = {
      id: id,
      meta: (data && data.meta) || {},
      body: (data && data.body) || "",
      review: (data && data.review) || null,
      /* v19：服务端文件 mtime（秒）。深链 #/entry/<id> 时列表根本没加载过，
         保存基线只能靠这个字段，不能再从 state.entries 里翻 */
      mtime: (data && Number(data.mtime)) || null,
      revision: (data && data.revision) || null,
      tasks: (data && Array.isArray(data.tasks)) ? data.tasks : [],
      reviews: (data && Array.isArray(data.reviews)) ? data.reviews : []
    };
    viewMode = "read";
    closeListPanel();
    rememberLastEntry(id, data.meta.title);
    setEntryHash(id);
    ai.summary = null; renderAiBlock();
    setMode("read"); renderPanel(); midEl.scrollTop = 0;
    syncDraftBar(); loadHistory(); loadLinks(); loadChain(); restoreScroll(id);
    return true;
  } catch (err) {
    if (token !== loadToken) { return; }
    state.current = null; renderPanel();
    /* P0：读失败不能只 flash 一下再留白——正文区留一张持久错误卡（重试 / 回列表） */
    renderReadError(id, err);
    flash(err.status === 404 ? "这条笔记不存在（可能已被删除）。" : "读不到这条笔记：" + err.message, true);
    return false;
  }
}
/* ---------- P0：读失败的持久错误态（不覆盖整个应用，只占正文） ---------- */
function renderReadError(id, err) {
  const notFound = Number(err && err.status) === 404;
  const msg = (err && err.message) ? String(err.message) : "未知错误";
  if (homeEl) { homeEl.hidden = true; }
  if (emptyEl) { emptyEl.hidden = true; }
  if (editEl) { editEl.hidden = true; }
  if (todosViewEl) { todosViewEl.hidden = true; }
  if (auditViewEl) { auditViewEl.hidden = true; }
  const colEl = document.querySelector(".col");
  if (colEl) { colEl.classList.remove("wide"); }
  if (readEl) { readEl.hidden = false; }
  if (h1El) { h1El.textContent = "读不到这条笔记"; }
  if (metaEl) {
    clear(metaEl);
    metaEl.appendChild(el("span", { class: "err", text: String(id || "") }));
  }
  if (!bodyEl) { return; }
  clear(bodyEl);
  const card = el("div", { class: "read-error", role: "alert" }, [
    el("div", { class: "read-error-t", text: "读不到这条笔记" }),
    el("p", { class: "read-error-d", text: msg }),
    el("p", { class: "read-error-h", text: notFound ? "它可能已被删除，去回收站看看。" : "服务端或网络暂时不可用，可以重试一次。" })
  ]);
  const actions = el("div", { class: "read-error-a" });
  const retry = el("button", { class: "btn btn-primary", type: "button", text: "重试" });
  retry.addEventListener("click", function () { selectEntry(id); });
  const back = el("button", { class: "btn", type: "button", text: "回到列表" });
  back.addEventListener("click", function () { showListView(); });
  actions.appendChild(retry);
  actions.appendChild(back);
  card.appendChild(actions);
  bodyEl.appendChild(card);
  if (midEl) { midEl.scrollTop = 0; }
}
async function showSaveConflict(current) {
  writeDraftNow();
  try {
    const latest = await api("/api/entry/" + encodeURIComponent(current.id));
    if (state.current !== current || state.mode !== "edit") { return; }
    const compare = el("div", { class: "revision-compare" }, [
      el("section", {}, [el("h3", { text: "服务器 · " + latest.meta.title }), el("pre", { text: latest.body })]),
      el("section", {}, [el("h3", { text: "我的草稿 · " + titleInputEl.value }), el("pre", { text: bodyInputEl.value })])
    ]);
    openModal("保存冲突", [
      el("p", { text: "服务器上已有更新。草稿已保留，请核对两份内容并手动合并，再保存。" }),
      compare
    ], [
      el("button", { class: "btn-mini", type: "button", text: "取消", onclick: closeModal }),
      el("button", { class: "btn", type: "button", text: "以最新版本为基准继续编辑", onclick: function () {
        if (state.current !== current || state.mode !== "edit") { closeModal(); return; }
        state.current = latest;
        state.editRevision = latest.revision;
        writeDraftNow();
        closeModal();
        bodyInputEl.focus();
      } })
    ]);
  } catch (err) {
    flash("无法读取服务器最新版本，草稿已保留：" + err.message, true);
  }
}

function editorText(body) {
  return String(body || "").replace(/\r\n?/g, "\n");
}

async function saveEntry() {
  if (btnSave.disabled) { return false; }
  const current = state.current;
  if (!current) { flash("还没有选中笔记", true); return false; }
  if (!current.id) {
    if (!draftHasContent()) { flash("空白笔记不落库：写点内容再保存", true); titleInputEl.focus(); return false; }
    btnSave.disabled = true;
    try {
      const id = await flushDraft();
      if (id && state.current === current && !hasUnsaved()) { await selectEntry(id); flash("已保存"); return true; }
      return false;
    } finally { btnSave.disabled = false; }
  }
  const title = titleInputEl.value.trim();
  if (!title) { flash("标题不能为空", true); titleInputEl.focus(); return false; }
  const body = String(bodyInputEl.value || "");
  btnSave.disabled = true;
  try {
    const payload = { meta: { title }, revision: state.editRevision };
    const original = String(current.body || "");
    if (body !== editorText(original) || state.editRevision !== current.revision) {
      payload.body = original.includes("\r\n") && !original.replace(/\r\n/g, "").includes("\n")
        ? body.replace(/\n/g, "\r\n") : body;
    }
    const saved = await api("/api/entry/" + encodeURIComponent(current.id), { method: "PUT", body: payload });
    current.meta.title = title;
    if ("body" in payload) { current.body = payload.body; }
    current.revision = saved.revision;
    auditData = null;
    if (state.current !== current || state.mode !== "edit") { return true; }
    state.editRevision = saved.revision;
    state.editBase = { title, body, mtime: null };
    if (titleInputEl.value.trim() !== title || bodyInputEl.value !== body) {
      writeDraftNow(true);
      flash("已保存提交时的版本，后续输入仍在草稿中");
      return false;
    }
    dropDraft(current.id);
    state.dirty = false; setMode("read"); renderPanel(); flash("已保存");
    try {
      if (await refreshCurrentEntry() && state.mode === "read") { renderRead(); renderPanel(); }
    } catch (_) { /* 正文已经保存 */ }
    await loadList();
    loadChain();
    loadFolders();
    syncDraftBar();
    return true;
  } catch (err) {
    /* 409 = 别人先改了：不覆盖、不丢草稿，弹三选 */
    if (err && Number(err.status) === 409) {
      if (state.current === current && state.mode === "edit") { openConflict(err.payload); }
      return false;
    }
    flash("保存失败：" + err.message, true);
    return false;
  } finally {
    btnSave.disabled = false;
  }
}

/* ---------- 删除：轻确认层（不用原生 confirm） ---------- */

function openConfirm() {
  const current = state.current;
  if (!current) { flash("还没有选中笔记", true); return; }
  if (!current.id) { flash("这条还没入库，不用删（离开就没了）", true); return; }
  /* P0：确认框出现时正文必须还在——丢弃留到用户真点「删除」那一刻 */
  confirmAction = null;
  setConfirmNote(hasUnsaved() ? "编辑中的内容还没入库，删除会一并丢弃。" : "");
  confirmTitleEl.textContent = "删除这条笔记？";
  confirmOkEl.textContent = "删除";
  setConfirmOkMode(true);
  state.pendingDelete = current.id; confirmScrimEl.hidden = false; confirmCancelEl.focus();
}
function closeConfirm(restoreFocus) {
  if (confirmScrimEl.hidden) { return; }
  /* askConfirm() 的 Promise 在取消/点遮罩/ESC 时以 false 收口 */
  if (confirmResolve) { const done = confirmResolve; confirmResolve = null; done(false); }
  confirmScrimEl.hidden = true; state.pendingDelete = null; confirmAction = null;
  if (restoreFocus !== false && btnDelete) { btnDelete.focus(); }
}
async function deleteEntry() {
  const id = state.pendingDelete;
  if (!id) { closeConfirm(false); return; }
  /* 到这一步用户已经确认删除：此刻才允许丢弃未保存内容 */
  if (state.mode === "edit") { await guardDirty("delete", { implicit: true }); }
  const before = sortedEntries(visibleEntries());
  const index = before.findIndex(function (e) { return e.id === id; });
  confirmOkEl.disabled = true; confirmCancelEl.disabled = true;
  try {
    await api("/api/entry/" + encodeURIComponent(id), { method: "DELETE" });
  } catch (err) {
    confirmOkEl.disabled = false; confirmCancelEl.disabled = false; closeConfirm(false);
    flash("删除失败：" + err.message, true);
    return;
  }
  confirmOkEl.disabled = false; confirmCancelEl.disabled = false; closeConfirm(false);
  state.entries = state.entries.filter(function (e) { return e.id !== id; });
  state.selected = null; state.current = null;
  await loadList();
  loadFolders();
  const rest = sortedEntries(visibleEntries());
  const next = rest.length ? rest[Math.min(index < 0 ? 0 : index, rest.length - 1)] : null;
  if (next) { await selectEntry(next.id); } else { setMode("read"); renderPanel(); }
  flash("已移入回收站");
}

/* ---------- 右栏：属性 / 证据链 / 关联 / 变更点 ---------- */

function appendRows(host, rows) {
  rows.forEach(function (row) {
    const value = row[1] === null || row[1] === undefined || row[1] === "" ? "—" : String(row[1]);
    host.appendChild(el("div", { class: "kv-line", title: row[0] + " " + value },
      [el("b", { text: row[0] }), el("span", value === "—" ? { class: "none", text: "—" } : { text: value })]));
  });
}
function appendNone(host, text) { host.appendChild(el("span", { class: "none", text: text || "—" })); }
/* 阅读态状态控件：唯一一份词表 + 唯一的写入口（PUT /api/entry/<id> meta.status）。 */
let statusSaving = false;
function entryTypeOf(entry) {
  return String((entry && ((entry.meta && entry.meta.type) || entry.type)) || "").trim();
}
function statusOptionsOf(entry) {
  const opts = TYPE_STATUS_OPTIONS[entryTypeOf(entry)] || [];
  return Array.isArray(opts) ? opts : [];
}
function syncStatusUi() {
  const sel = document.getElementById("ui-status");
  const row = document.getElementById("row-status");
  if (!sel || !row) { return; }
  const cur = state.current;
  const opts = statusOptionsOf(cur);
  const current = String(currentMetaValue(cur, "status") || "");
  const editable = !!cur && opts.length > 0;
  row.hidden = !editable;
  if (!editable) { clear(sel); sel.disabled = true; return; }
  const keep = current;
  clear(sel);
  sel.appendChild(el("option", { value: "", text: "—" }));
  opts.forEach(function (st) {
    /* Runbook 的 verified 只能由「记录一次复核」写；选择器里保留可见但禁用，
       否则用户从下拉直接标已验证，后端会按 §4.19 返回 400。 */
    if (entryTypeOf(cur) === "runbook" && st === "verified") {
      sel.appendChild(el("option", {
        value: st, text: "已验证（请用复核入口）", disabled: true,
        title: "请用「记录一次复核」标记已验证"
      }));
      return;
    }
    sel.appendChild(el("option", { value: st, text: statusLabel(entryTypeOf(cur), st) || st }));
  });
  if (keep && opts.indexOf(keep) < 0) {
    sel.appendChild(el("option", { value: keep, text: statusLabel(entryTypeOf(cur), keep) || keep }));
  }
  sel.value = keep;
  sel.disabled = statusSaving;
  sel.title = "切换状态（立即写回）";
}
function applyStatusEverywhere(cur, next) {
  if (!cur) { return; }
  if (!cur.meta) { cur.meta = {}; }
  cur.meta.status = next;
  (state.entries || []).forEach(function (e) { if (e && e.id === cur.id) { e.status = next; } });
  if (state.current === cur) {
    metaLine(cur);
    renderPanel();
    uiRenderInfo();
  }
  renderList();
}
async function setEntryStatus(next) {
  const cur = state.current;
  if (!cur || !cur.id) { return; }
  const type = entryTypeOf(cur);
  const opts = statusOptionsOf(cur);
  if (opts.indexOf(next) < 0) {
    flash("不支持的状态：" + next, true);
    syncStatusUi();
    return;
  }
  const prev = String(currentMetaValue(cur, "status") || "");
  if (next === prev) { syncStatusUi(); return; }
  if (statusSaving) { return; }
  statusSaving = true;
  applyStatusEverywhere(cur, next);
  syncStatusUi();
  try {
    await updateEntryMetadata(cur, { meta: { status: next } });
    await loadList();
    flash("状态已改为「" + (statusLabel(type, next) || next) + "」");
  } catch (err) {
    applyStatusEverywhere(cur, prev);
    flash("改状态失败：" + err.message + "，已恢复为「" + (statusLabel(type, prev) || "未设置") + "」", true);
  } finally {
    statusSaving = false;
    syncStatusUi();
  }
}

/* ---------- v19 FE-2：Runbook 复核闭环 ---------- */

async function refreshCurrentEntry() {
  const cur = state.current;
  if (!cur || !cur.id) { return null; }
  const data = await api("/api/entry/" + encodeURIComponent(cur.id));
  if (state.current !== cur) { return null; }
  cur.meta = (data && data.meta) || {};
  cur.body = (data && data.body) || "";
  cur.review = (data && data.review) || null;
  cur.mtime = (data && Number(data.mtime)) || null;
  cur.revision = data.revision;
  cur.tasks = data.tasks || [];
  cur.reviews = data.reviews || [];
  return cur;
}

let verifyReturnFocus = null;
let verifyTarget = null;

function verifyModalVisible() {
  const host = $("verify-scrim");
  return !!host && !host.hidden;
}

function showVerifyErr(text) {
  const box = $("verify-err");
  if (!box) { return; }
  if (!text) { box.hidden = true; box.textContent = ""; return; }
  box.textContent = text;
  box.hidden = false;
}

function trapFocusIn(ev, host) {
  if (!host || ev.key !== "Tab") { return; }
  const all = Array.prototype.slice.call(host.querySelectorAll(
    'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'
  )).filter(function (node) {
    return !node.disabled && node.getClientRects().length > 0;
  });
  if (!all.length) { return; }
  const first = all[0], last = all[all.length - 1];
  if (ev.shiftKey && document.activeElement === first) { ev.preventDefault(); last.focus(); }
  else if (!ev.shiftKey && document.activeElement === last) { ev.preventDefault(); first.focus(); }
}

function openVerifyModal() {
  const cur = state.current;
  const host = $("verify-scrim");
  if (!host) { return; }
  if (!cur || !cur.id) { flash("先选中一篇 Runbook", true); return; }
  if (entryTypeOf(cur) !== "runbook") { flash("仅 Runbook 支持验证", true); return; }
  verifyTarget = { id: cur.id, revision: cur.revision };
  const meta = cur.meta || {};
  const envSel = $("verify-env"), verInput = $("verify-version");
  const evInput = $("verify-evidence"), oldBox = $("verify-old");
  if (envSel) { envSel.value = String(meta.env || meta.verify_env || "prod"); }
  if (verInput) { verInput.value = String(meta.version || meta.verify_version || ""); }
  if (evInput) { evInput.value = ""; }
  showVerifyErr("");
  if (oldBox) {
    clear(oldBox);
    const at = String(meta.verify_at || "").trim();
    const raw = meta.verify_evidence;
    const list = Array.isArray(raw) ? raw.map(String) : (raw ? [String(raw)] : []);
    if (at || list.length) {
      oldBox.appendChild(el("div", { class: "verify-old-h", text: at ? "上次复核 · " + at : "历史复核证据" }));
      const bits = [];
      if (meta.verify_env) { bits.push("环境 " + meta.verify_env); }
      if (meta.verify_version) { bits.push("版本 " + meta.verify_version); }
      if (bits.length) { oldBox.appendChild(el("div", { class: "verify-old-meta", text: bits.join(" · ") })); }
      if (list.length) {
        const ul = el("ul", { class: "verify-old-list" });
        list.forEach(function (item) { ul.appendChild(el("li", { text: item })); });
        oldBox.appendChild(ul);
      } else {
        oldBox.appendChild(el("div", { class: "verify-old-empty", text: "没有留下证据" }));
      }
    } else {
      oldBox.appendChild(el("div", { class: "verify-old-empty", text: "尚无历史复核记录" }));
    }
  }
  verifyReturnFocus = document.activeElement;
  host.hidden = false;
  setTimeout(function () { if (verInput) { try { verInput.focus(); verInput.select(); } catch (e) { /* 忽略 */ } } }, 0);
}

function closeVerifyModal(restoreFocus) {
  const host = $("verify-scrim");
  if (host) { host.hidden = true; }
  showVerifyErr("");
  if (restoreFocus !== false && verifyReturnFocus && verifyReturnFocus.focus) {
    try { verifyReturnFocus.focus(); } catch (e) { /* 忽略 */ }
  }
  verifyReturnFocus = null;
  verifyTarget = null;
}

async function submitVerify() {
  const cur = state.current;
  const target = verifyTarget;
  if (!cur || cur.id !== target?.id) { closeVerifyModal(); return; }
  const env = String(($("verify-env") || {}).value || "").trim();
  const version = String(($("verify-version") || {}).value || "").trim();
  const raw = String(($("verify-evidence") || {}).value || "");
  if (!env) { showVerifyErr("请填写验证环境。"); return; }
  const lines = raw.split(/\r?\n/).map(function (s) { return s.trim(); }).filter(Boolean);
  if (lines.length > 20) { showVerifyErr("证据最多 20 条，当前 " + lines.length + " 条。"); return; }
  for (let i = 0; i < lines.length; i++) {
    const n = Array.from(lines[i]).length;
    if (n > 200) { showVerifyErr("第 " + (i + 1) + " 条证据 " + n + " 字，单条最多 200 字。"); return; }
  }
  const btn = $("verify-submit");
  if (btn) { btn.disabled = true; btn.textContent = "提交中…"; }
  try {
    const res = await api("/api/entry/" + encodeURIComponent(cur.id) + "/verify", {
      method: "POST", body: { env, version, evidence: lines, revision: target.revision }
    });
    const updated = res.runbook;
    auditData = null;
    if (verifyTarget === target) { closeVerifyModal(false); }
    if (state.current === cur) {
      state.current = updated;
      if (state.mode === "read") {
        renderRead(); renderPanel(); uiRenderInfo(); loadChain(); loadHistory();
      }
    }
    announceRunbookReview(updated, "verified");
    await loadList();
  } catch (err) {
    const detail = err && err.payload && err.payload.detail;
    const msg = (err && err.message) || "提交失败";
    showVerifyErr(msg + (detail && detail !== msg ? "（" + detail + "）" : ""));
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "提交复核"; }
  }
}

/* ---------- v19 FE-2：故障—问题—变更—Runbook 关联链 ---------- */

const CHAIN_TYPE_ORDER = ["incident", "problem", "change", "runbook", "guide", "system"];
const CHAIN_TYPE_LABEL = {
  incident: "故障", problem: "问题", change: "变更",
  runbook: "Runbook", guide: "文档", system: "组件"
};
let chainSeq = 0;
let chainData = null;
let chainCandidates = null;
let chainBusy = false;

function relationsOf(cur) {
  const raw = cur && cur.meta && cur.meta.relations;
  const list = Array.isArray(raw) ? raw : (raw ? String(raw).split(",") : []);
  return list.map(function (s) { return String(s).trim(); }).filter(Boolean);
}

function relationKey(raw) {
  const s = String(raw || "").trim();
  const i = s.indexOf(":");
  if (i < 0) { return s; }
  return s.slice(0, i).trim().toLowerCase() + ":" + s.slice(i + 1).trim();
}

async function loadChain() {
  const cur = state.current;
  const seq = ++chainSeq;
  if (!cur || !cur.id) { chainData = null; renderChain(); return; }
  try {
    const data = await api("/api/entry/" + encodeURIComponent(cur.id) + "/chain");
    if (seq !== chainSeq || state.current !== cur) { return; }
    chainData = data || { id: cur.id, chain: [], broken: [] };
  } catch (err) {
    if (seq !== chainSeq || state.current !== cur) { return; }
    chainData = { id: cur.id, chain: [], broken: [], error: (err && err.message) || "请求失败" };
  }
  renderChain();
}

function chainRow(node, outbound) {
  const exists = !!node.exists;
  const row = el("div", {
    class: "chain-row" + (exists ? "" : " is-deleted"),
    role: exists ? "button" : null,
    tabindex: exists ? "0" : null,
    title: exists ? (node.title || node.id) : (node.id + "（已删除）")
  });
  row.appendChild(el("span", { class: "chain-title ell", text: node.title || node.id || "（无标题）" }));
  if (!exists) {
    row.appendChild(el("span", { class: "c-badge s-muted", text: "已删除" }));
  } else {
    const label = statusLabel(node.type, node.status);
    row.appendChild(el("span", {
      class: "c-badge " + (STATUS_TONES[node.status] || "s-muted"),
      text: label || "无状态"
    }));
    row.addEventListener("click", function (ev) {
      if (ev.target && ev.target.closest && ev.target.closest(".chain-x")) { return; }
      goEntry(node.id);
    });
    row.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); goEntry(node.id); }
    });
  }
  if (outbound) {
    const x = el("button", {
      class: "chain-x", type: "button", title: "删除这条关联",
      "aria-label": "删除这条关联", text: "✕"
    });
    x.addEventListener("click", function (ev) {
      ev.stopPropagation();
      removeRelation(node.type + ":" + node.id, x);
    });
    row.appendChild(x);
  }
  return row;
}

function renderChain() {
  const host = $("ui-chain");
  if (!host) { return; }
  clear(host);
  const cur = state.current;
  if (!cur || !cur.id) {
    host.appendChild(el("span", { class: "empty-row", text: "未选择笔记" }));
    return;
  }
  if (chainData && chainData.error) {
    host.appendChild(el("p", { class: "chain-note chain-bad", text: "关联读取失败：" + chainData.error }));
    return;
  }
  if (!chainData || chainData.id !== cur.id) {
    host.appendChild(el("span", { class: "empty-row", text: "正在读取关联…" }));
    return;
  }
  const nodes = Array.isArray(chainData.chain) ? chainData.chain : [];
  const broken = Array.isArray(chainData.broken) ? chainData.broken : [];
  const outKeys = {};
  relationsOf(cur).forEach(function (raw) { outKeys[relationKey(raw)] = true; });
  const groups = {};
  nodes.forEach(function (node) {
    const type = String(node.type || "").trim();
    if (!groups[type]) { groups[type] = []; }
    groups[type].push(node);
  });
  const order = CHAIN_TYPE_ORDER.concat(Object.keys(groups).filter(function (t) {
    return CHAIN_TYPE_ORDER.indexOf(t) < 0;
  }));
  let shown = 0;
  order.forEach(function (type) {
    const list = groups[type] || [];
    if (!list.length) { return; }
    shown += list.length;
    const group = el("div", { class: "chain-group" });
    group.appendChild(el("div", { class: "chain-gtitle" }, [
      el("span", { text: CHAIN_TYPE_LABEL[type] || type }),
      el("span", { class: "chain-gcount", text: String(list.length) })
    ]));
    list.forEach(function (node) {
      const key = String(node.type || "").trim() + ":" + String(node.id || "").trim();
      group.appendChild(chainRow(node, !!outKeys[key] || !!outKeys[relationKey(key)]));
    });
    host.appendChild(group);
  });
  if (!shown && !broken.length) {
    host.appendChild(el("span", { class: "empty-row", text: "暂无关联" }));
  }
  if (broken.length) {
    host.appendChild(el("p", { class: "chain-note chain-warn", text: broken.length + " 条关系指向不存在的笔记" }));
  }
  if (chainData.degraded) {
    host.appendChild(el("p", { class: "chain-note", text: "仅扫描前 500 篇" }));
  }
}

function chainPanelVisible() {
  const panel = $("chain-add-panel");
  return !!panel && !panel.hidden;
}

function showChainErr(text) {
  const box = $("chain-err");
  if (!box) { return; }
  if (!text) { box.hidden = true; box.textContent = ""; return; }
  box.textContent = text;
  box.hidden = false;
}

async function loadChainCandidates() {
  const host = $("chain-results");
  if (host) { clear(host); host.appendChild(el("span", { class: "empty-row", text: "正在读取笔记…" })); }
  try {
    const data = await api("/api/entries?limit=200");
    chainCandidates = (data && data.entries) || [];
  } catch (err) {
    chainCandidates = [];
    showChainErr("读取笔记列表失败：" + ((err && err.message) || "请求失败"));
  }
  renderChainResults();
}

function renderChainResults() {
  const host = $("chain-results");
  if (!host) { return; }
  clear(host);
  const cur = state.current;
  const type = String(($("chain-type") || {}).value || "incident");
  const q = String(($("chain-q") || {}).value || "").trim().toLowerCase();
  if (!chainCandidates) { host.appendChild(el("span", { class: "empty-row", text: "正在读取笔记…" })); return; }
  const used = {};
  relationsOf(cur).forEach(function (raw) { used[relationKey(raw)] = true; });
  const list = chainCandidates.filter(function (entry) {
    if (!entry || entry.id === (cur && cur.id)) { return false; }
    if (String(entry.type || "") !== type) { return false; }
    if (used[relationKey(type + ":" + entry.id)]) { return false; }
    if (!q) { return true; }
    const text = (String(entry.title || "") + " " + String(entry.id || "") + " " +
      (Array.isArray(entry.tags) ? entry.tags.join(" ") : "")).toLowerCase();
    return text.indexOf(q) >= 0;
  });
  const limit = 12;
  if (!list.length) {
    host.appendChild(el("span", { class: "empty-row", text: "没有可添加的" + (CHAIN_TYPE_LABEL[type] || type) + "笔记" }));
    return;
  }
  list.slice(0, limit).forEach(function (entry) {
    const btn = el("button", { class: "chain-res", type: "button", title: entry.title || entry.id }, [
      el("span", { class: "chain-res-title ell", text: entry.title || entry.id }),
      el("span", { class: "chain-res-id ell", text: entry.id })
    ]);
    btn.addEventListener("click", function () { addRelation(type, entry.id); });
    host.appendChild(btn);
  });
  if (list.length > limit) {
    host.appendChild(el("span", { class: "empty-row", text: "还有 " + (list.length - limit) + " 条，输入关键词缩小范围" }));
  }
}

async function openChainPanel() {
  const cur = state.current;
  if (!cur || !cur.id) { flash("先选中一篇笔记", true); return; }
  const panel = $("chain-add-panel");
  if (!panel) { return; }
  panel.hidden = false;
  showChainErr("");
  chainCandidates = null;
  const q = $("chain-q");
  if (q) { q.value = ""; }
  await loadChainCandidates();
  if (q) { q.focus(); }
}

function closeChainPanel() {
  const panel = $("chain-add-panel");
  if (panel) { panel.hidden = true; }
  showChainErr("");
}

async function addRelation(type, id) {
  const cur = state.current;
  if (!cur || !cur.id) { return; }
  const key = relationKey(type + ":" + id);
  const list = relationsOf(cur);
  if (list.some(function (raw) { return relationKey(raw) === key; })) {
    showChainErr("这条已经关联过了");
    return;
  }
  if (chainBusy) { return; }
  chainBusy = true;
  showChainErr("");
  const hit = (chainCandidates || []).filter(function (e) { return e && e.id === id; })[0];
  try {
    await api("/api/entry/" + encodeURIComponent(cur.id), {
      method: "PUT", body: { meta: { relations: list.concat([type + ":" + id]) } }
    });
    cur.meta.relations = list.concat([type + ":" + id]);
    try { await refreshCurrentEntry(); } catch (e) { /* 本地已合并，chain 仍会重取 */ }
    await loadChain();
    renderChainResults();
    uiToast("已添加关联", (CHAIN_TYPE_LABEL[type] || type) + " · " + ((hit && hit.title) || id));
  } catch (err) {
    showChainErr("添加失败：" + ((err && err.message) || "请求失败"));
  } finally {
    chainBusy = false;
  }
}

async function removeRelation(rawKey, btn) {
  const cur = state.current;
  if (!cur || !cur.id || chainBusy) { return; }
  const key = relationKey(rawKey);
  const list = relationsOf(cur);
  const next = list.filter(function (raw) { return relationKey(raw) !== key; });
  if (next.length === list.length) { flash("这条关系不在当前笔记里", true); return; }
  chainBusy = true;
  if (btn) { btn.disabled = true; }
  try {
    await api("/api/entry/" + encodeURIComponent(cur.id), {
      method: "PUT", body: { meta: { relations: next } }
    });
    cur.meta.relations = next;
    try { await refreshCurrentEntry(); } catch (e) { /* 本地已更新 */ }
    await loadChain();
    renderChainResults();
    uiToast("已删除关联", rawKey);
  } catch (err) {
    flash("删除关联失败：" + ((err && err.message) || "请求失败"), true);
  } finally {
    chainBusy = false;
    if (btn) { btn.disabled = false; }
  }
}

function renderPanel() {
  const current = state.current;
  const meta = (current && current.meta) || {}, body = (current && current.body) || "";
  clear(pPropsEl); clear(pEvidenceEl); clear(pRelatedEl); clear(pChangesEl);

  appendRows(pPropsEl, [
    ["状态", statusLabel(meta.type || (current && current.type), meta.status) || "—"],
    ["组件", meta.component || meta.components || "—"],
    ["影响", meta.impact || "—"],
    ["发布时间", meta.published_at || "—"]
  ]);

  syncPinBtn();
  if (pPropsEl && typeof propChips === "function") {
    pPropsEl.appendChild(propChips("标签", "tags", (meta.tags || []).map(String)));
    pPropsEl.appendChild(propChips("系统", "systems", (meta.systems || []).map(String)));
  }
  if (!current) { appendNone(pEvidenceEl); appendNone(pRelatedEl); appendNone(pChangesEl); return; }

  const evidence = extractEvidence(body);
  if (!evidence.length) { appendNone(pEvidenceEl, "暂无（导入排障记录可自动生成）"); }
  else evidence.forEach(function (ev) {
    const full = "[seq " + ev.seq + "] " + ev.excerpt + (ev.why ? " —— " + ev.why : "");
    const box = el("div", { class: "ev", title: full }, [el("div", { class: "ev-t" }, [el("span", { class: "seq", text: "[seq " + ev.seq + "]" }), el("span", { class: "ex", text: ev.excerpt })])]);
    if (ev.why) { box.appendChild(el("div", { class: "why", text: ev.why, title: ev.why })); }
    pEvidenceEl.appendChild(box);
  });

  const related = (meta.related || []).map(String);
  if (!related.length) { appendNone(pRelatedEl); }
  else related.forEach(function (id) {
    const hit = state.entries.filter(function (e) { return e.id === id; })[0];
    const label = (hit && hit.title) || id;
    const node = el("button", { class: "rel" + (hit ? "" : " is-id"), type: "button", text: label, title: label });
    if (hit) { node.addEventListener("click", function () { selectEntry(id); }); }
    pRelatedEl.appendChild(node);
  });

  const changes = extractChanges(body);
  if (!changes.length) { appendNone(pChangesEl); }
  else changes.forEach(function (c) {
    const full = (c.seq ? "[seq " + c.seq + "] " : "") + c.text;
    pChangesEl.appendChild(el("div", { class: "chg", title: full }, [c.seq ? el("span", { class: "seq", text: "[seq " + c.seq + "]" }) : null, c.text]));
  });
  try { uiRenderDoc(); } catch (e) {}
}

/* ---------- 左栏速记：Enter 即创建一条 scratch ---------- */

function setQuickErr(text) { quickErrEl.textContent = text || ""; quickErrEl.hidden = !text; }
async function createScratch(raw) {
  const text = String(raw || "").trim();
  if (!text) { quickEl.focus(); return; }
  setQuickErr(""); quickEl.disabled = true;
  try {
    const firstLine = text.split(/\r?\n/).filter(function (l) { return l.trim(); })[0] || text;
    const title = firstLine.replace(/^#{1,6}\s+/, "").trim().slice(0, 60);
    const res = await api("/api/entry", { method: "POST", body: { type: "scratch", title: title, body: text } });
    if (!res || !res.id) { throw new ApiError("后端没有返回 id", 502, res); }
    quickEl.value = "";
    await loadList();
    loadFolders();
    await selectEntry(res.id);
  } catch (err) {
    setQuickErr(err.status === 400 ? "创建失败：标题必填（" + err.message + "）" : "创建失败：" + err.message);
  } finally {
    quickEl.disabled = false;
    quickEl.focus();
  }
}

/* ---------- 在指定文件夹里新建（树节点悬浮的「＋」/ 树底部「＋ 新建文件夹」） ---------- */

/* 新建深层路径后要能立刻看到节点：把该路径的每一层祖先（含自身）从折叠表里清掉 */
function expandFolderAncestors(path) {
  const parts = folderParts(path);
  let acc = "";
  for (let i = 0; i < parts.length; i++) {
    acc = acc ? acc + "/" + parts[i] : parts[i];
    delete state.folderCollapsed[acc];
  }
}

async function openNewFolderDialog() {
  const input = el("input", {
    type: "text", id: "fnew-input", list: "fnew-opts", autocomplete: "off", spellcheck: "false",
    placeholder: "例如 学习/K8s"
  });
  const datalist = el("datalist", { id: "fnew-opts" });
  state.folders.forEach(function (f) { datalist.appendChild(el("option", { value: f.path })); });
  const errEl = el("p", { class: "fmove-err" });
  errEl.hidden = true;
  const box = el("div", { class: "fmove" }, [
    el("label", { class: "fld" }, [el("span", { text: "新文件夹路径" }), input]),
    datalist,
    errEl,
    el("p", { class: "fhint", text: "用 / 分层（例如 学习/K8s）；创建后会在该文件夹里新建一条笔记并进入编辑" })
  ]);
  const cancel = el("button", { class: "btn", type: "button", text: "取消", onclick: closeModal });
  const ok = el("button", { class: "btn btn-primary", type: "button", text: "创建" });
  ok.addEventListener("click", function () { submitNewFolder(input.value, errEl, ok); });
  input.addEventListener("keydown", function (ev) {
    if (ev.key === "Enter") { ev.preventDefault(); submitNewFolder(input.value, errEl, ok); }
  });
  input.addEventListener("input", function () { errEl.hidden = true; });
  openModal("新建文件夹", [box], [cancel, ok]);
  input.focus();
}

async function submitNewFolder(raw, errEl, btn) {
  const path = normFolder(raw);
  if (!path) {
    errEl.textContent = "请先输入文件夹路径；不填路径的笔记属于「未分类」，请用左栏「＋」或顶部随手记。";
    errEl.hidden = false;
    return;
  }
  const check = validateFolder(path);
  if (!check.ok) {
    errEl.textContent = check.error;
    errEl.hidden = false;
    return;
  }
  errEl.hidden = true;
  if (btn) { btn.disabled = true; }
  try {
    /* 先落库：只建文件夹，不产生笔记；已存在时后端返回 200 + created:false，按成功处理 */
    await api("/api/folder", { method: "POST", body: { path: path } });
  } catch (err) {
    errEl.textContent = folderCreateError(err);
    errEl.hidden = false;
    if (btn) { btn.disabled = false; }
    return;
  }
  try {
    /* loadFolders 自己吞掉失败（退化不抛），成功后左栏立即出现这个 count 0 的空文件夹 */
    await loadFolders();
    await createInFolder(path);
    closeModal();
  } finally {
    if (btn) { btn.disabled = false; }
  }
}

/* 后端把失败原因放在 error/detail（422 的 detail 是数组）；取不到可读字符串时退回 ApiError 文案 */
function folderCreateError(err) {
  const payload = (err && err.payload) || null;
  const raw = payload ? (payload.error || payload.detail) : "";
  if (typeof raw === "string" && raw.trim()) { return "创建文件夹失败：" + raw.trim(); }
  if (Array.isArray(raw)) {
    const parts = raw.map(function (it) { return it && (it.msg || it.message); }).filter(Boolean);
    if (parts.length) { return "创建文件夹失败：" + parts.join("；"); }
  }
  const msg = err && typeof err.message === "string" ? err.message : "";
  return "创建文件夹失败：" + (msg && msg.indexOf("[object") < 0 ? msg : "HTTP " + ((err && err.status) || "网络错误"));
}

/* 确认层的副标题是「移入回收站…」，删文件夹时要说清楚不碰笔记 */
function setConfirmNote(html) {
  const note = confirmScrimEl && confirmScrimEl.querySelector(".confirm p");
  if (!note) { return; }
  if (note.dataset.origHtml == null) { note.dataset.origHtml = note.innerHTML; }
  note.innerHTML = html || note.dataset.origHtml;
}
/* 纯文本多行副标题：标题里可能带 < >，一律走 textContent，不拼 HTML */
function setConfirmNoteLines(lines) {
  const note = confirmScrimEl && confirmScrimEl.querySelector(".confirm p");
  if (!note) { return; }
  if (note.dataset.origHtml == null) { note.dataset.origHtml = note.innerHTML; }
  note.textContent = "";
  (lines || []).forEach(function (line, i) {
    if (i) { note.appendChild(document.createElement("br")); }
    note.appendChild(document.createTextNode(String(line)));
  });
}
/* 危险操作给红按钮，普通询问给主按钮；避免上一次的样式残留 */
function setConfirmOkMode(danger) {
  confirmOkEl.classList.toggle("btn-danger", !!danger);
  confirmOkEl.classList.toggle("btn-primary", !danger);
}
/* 返回 Promise<boolean>：点确认=true，取消/遮罩/ESC=false */
function askConfirm(opts) {
  const o = opts || {};
  return new Promise(function (resolve) {
    confirmTitleEl.textContent = o.title || "确认操作？";
    if (o.lines && o.lines.length) { setConfirmNoteLines(o.lines); }
    else { setConfirmNote(o.note || ""); }
    confirmOkEl.textContent = o.ok || "确定";
    setConfirmOkMode(o.danger !== false);
    state.pendingDelete = null;
    confirmResolve = resolve;
    confirmAction = function () {
      const done = confirmResolve;
      confirmResolve = null;
      if (done) { done(true); }
    };
    confirmScrimEl.hidden = false;
    confirmOkEl.focus();
  });
}

/* 删文件夹：先看计数，非空直接拒绝（避免误以为删了壳、实际连带内容） */
function askDeleteFolder(path, count) {
  const n = Number(count) || 0;
  if (n > 0) {
    flash("「" + path + "」里还有 " + n + " 篇笔记，先把它们移到别的文件夹再删", true);
    return;
  }
  confirmTitleEl.textContent = "删除文件夹「" + path + "」？";
  setConfirmNote("只注销这个空文件夹，不会删除任何笔记。");
  confirmOkEl.textContent = "删除文件夹";
  setConfirmOkMode(true);
  state.pendingDelete = null;
  confirmAction = function () { doDeleteFolder(path); };
  confirmScrimEl.hidden = false;
  confirmOkEl.focus();
}

async function doDeleteFolder(path) {
  try {
    await api("/api/folder?path=" + encodeURIComponent(path), { method: "DELETE" });
    flash("已删除文件夹「" + path + "」");
  } catch (err) {
    const payload = (err && err.payload) || null;
    const raw = payload ? (payload.error || payload.detail) : "";
    flash("删除文件夹失败：" + ((typeof raw === "string" && raw.trim()) ? raw.trim() : err.message), true);
  }
  await loadFolders();
  if (state.folderPath === path) { selectFolder(null); }
}

async function createInFolder(path) {
  const folder = normFolder(path);
  if (state.current && !state.current.id && draftHasContent()) { await flushDraft(); }
  if (folder) { expandFolderAncestors(folder); }
  startDraft(folder);
  if (titleInputEl) { titleInputEl.select(); }
  return true;
}

/* ---------- 笔记头部面包屑 → 「移动到…」对话框 ---------- */
function openMoveDialog() {
  const current = state.current;
  if (!current) { flash("还没有选中笔记", true); return; }
  if (!current.id) { flash("保存后才能移动", true); return; }
  const cur = normFolder((current.meta && current.meta.folder) || "");
  const input = el("input", { type: "text", id: "fmove-input", list: "fmove-opts", autocomplete: "off", spellcheck: "false", value: cur, placeholder: "例如 Linux/Nginx；留空表示未分类" });
  const datalist = el("datalist", { id: "fmove-opts" });
  const known = [];
  state.folders.forEach(function (f) { if (known.indexOf(f.path) < 0) { known.push(f.path); } });
  if (cur && known.indexOf(cur) < 0) { known.push(cur); }
  known.sort();
  known.forEach(function (p) { datalist.appendChild(el("option", { value: p })); });
  const errEl = el("p", { class: "fmove-err" });
  errEl.hidden = true;
  const choices = [""].concat(known);
  const list = el("div", { class: "fmove-list" });
  choices.forEach(function (p) {
    const opt = el("button", { class: "fmove-opt" + (p === cur ? " on" : ""), type: "button", dataset: { path: p } });
    opt.appendChild(el("span", { class: "fmove-name", text: p || "未分类" }));
    opt.appendChild(el("span", { class: "fmove-count", text: p ? "" : String(state.unfiled) }));
    opt.addEventListener("click", function () {
      input.value = p;
      errEl.hidden = true;
      Array.prototype.forEach.call(list.querySelectorAll(".fmove-opt"), function (n) { n.classList.toggle("on", n === opt); });
      input.focus();
    });
    list.appendChild(opt);
  });
  const box = el("div", { class: "fmove" }, [
    el("label", { class: "fld" }, [el("span", { text: "文件夹路径" }), input]),
    datalist,
    errEl,
    el("p", { class: "fhint", text: "已有文件夹（点击填入，也可以手输新路径）" }),
    list
  ]);
  const cancel = el("button", { class: "btn", type: "button", text: "取消", onclick: closeModal });
  const ok = el("button", { class: "btn btn-primary", type: "button", text: "移动" });
  ok.addEventListener("click", function () { submitMove(input.value, errEl, ok); });
  input.addEventListener("keydown", function (ev) {
    if (ev.key === "Enter") { ev.preventDefault(); submitMove(input.value, errEl, ok); }
  });
  openModal("移动到文件夹", [box], [cancel, ok]);
  input.focus();
  try { input.setSelectionRange(input.value.length, input.value.length); } catch (err) { /* 忽略 */ }
}

async function submitMove(raw, errEl, btn) {
  const current = state.current;
  if (!current) { closeModal(); return; }
  const path = normFolder(raw);
  const check = validateFolder(path);
  if (!check.ok) {
    errEl.textContent = check.error; errEl.hidden = false;
    return;
  }
  errEl.hidden = true;
  if (btn) { btn.disabled = true; }
  const meta = Object.assign({}, current.meta || {});
  meta.folder = path;  /* 空串 = 移出到未分类（后端按契约不落盘该键） */
  try {
    await updateEntryMetadata(current, { folder: path });
    current.meta = meta;
    closeModal();
    metaLine(current);
    renderPanel();
    await loadFolders();
    await loadList();
    flash(path ? "已移动到「" + path + "」" : "已移出到未分类");
  } catch (err) {
    errEl.textContent = "移动失败：" + (err && err.message ? err.message : "未知错误");
    errEl.hidden = false;
  } finally {
    if (btn) { btn.disabled = false; }
  }
}

/* ---------- 抽屉：属性（ⓘ）/ 移动端列表（☰）/ 导入（粘贴 → /api/parse → 复盘 → /api/import） ---------- */

/* ---------- S31：命令条状态胶囊 ---------- */
async function refreshPills() {
  const dot = $("health-dot"), txt = $("health-text"), pill = $("health-pill");
  try {
    const data = await api("/api/health");
    state.rss = Number(data && data.rss_mb) || 0;
    if (txt) { txt.textContent = "服务正常"; }
    if (pill) {
      pill.classList.remove("bad"); pill.classList.add("ok");
      pill.title = "服务正常 · RSS " + Math.round(state.rss) + "MB · 共 " + (Number(data && data.count) || 0) + " 篇";
    }
  } catch (err) {
    if (txt) { txt.textContent = "服务不可用"; }
    if (pill) { pill.classList.remove("ok"); pill.classList.add("bad"); pill.title = String(err.message || err); }
  }
  try {
    const t = await api("/api/todos");
    const open = Number(t && t.open) || ((t && t.items) || []).filter(function (x) { return !x.done; }).length;
    todoData = t || null;
    const el2 = $("todo-count");
    if (el2) { el2.textContent = String(open); }
  } catch (err) { /* 待办接口不可用就不显示数字 */ }
  const aiEl = $("ai-count");
  if (aiEl) {
    aiEl.textContent = ai.disabled ? "已关闭" : (ai.enabled ? (ai.used + "/" + ai.limit) : "未配置");
    const pill2 = $("ai-pill");
    if (pill2) { pill2.title = ai.disabled ? "AI 外发已关闭" : (ai.enabled ? ("AI 今日已用 " + ai.used + "/" + ai.limit) : "AI 未配置"); }
    updateAiSwitch();
  }
}

/* ---------- P3：收藏置顶 / 版本对比 / AI 草稿 ---------- */
let pinnedOnly = false;
let draftData = null;

function togglePinnedOnly() {
  if (currentRoute().view === "list") { goList({ pinned: !pinnedOnly }); return; }
  goList({ type: "all", folder: null, filter: emptyFilter(), pinned: true, component: null });
}
async function updateEntryMetadata(current, patch) {
  const previous = current.revision;
  const saved = await api("/api/entry/" + encodeURIComponent(current.id), {
    method: "PUT", body: { ...patch, revision: previous }
  });
  current.revision = saved.revision;
  if (state.current === current && state.mode === "edit" && state.editRevision === previous) {
    state.editRevision = saved.revision;
    writeDraftNow();
  }
}

async function togglePin() {
  const current = state.current;
  if (!current) { flash("还没有选中笔记", true); return; }
  if (!current.id) { flash("保存后才能置顶", true); return; }
  const before = /^(true|yes|1|on|是)$/i.test(String(current.meta.pinned).trim());
  const next = Object.assign({}, current.meta, { pinned: !before });
  current.meta = next;
  renderPanel(); renderList();
  try {
    await updateEntryMetadata(current, { meta: { pinned: next.pinned } });
    await Promise.all([loadList(), loadFolders()]);
    flash(next.pinned ? "已置顶" : "已取消置顶");
  } catch (err) {
    current.meta = Object.assign({}, current.meta, { pinned: before });
    renderPanel(); renderList();
    flash("置顶失败，已回滚：" + err.message, true);
  }
}
function syncPinBtn() {
  if (!btnPinEl) { return; }
  const pinned = /^(true|yes|1|on|是)$/i.test(String(state.current?.meta?.pinned).trim());
  btnPinEl.textContent = pinned ? "★" : "☆";
  btnPinEl.title = pinned ? "取消收藏" : "收藏";
  btnPinEl.classList.toggle("on", pinned);
}

async function openDiff(from, to) {
  const current = state.current;
  if (!current) { return; }
  openModal("版本对比", [el("p", { class: "d-stats", text: "加载中…" })], [el("button", { class: "btn-mini", type: "button", text: "关闭", onclick: closeModal })]);
  try {
    const q = "/api/entry/" + encodeURIComponent(current.id) + "/diff?from=" + encodeURIComponent(from) + "&to=" + encodeURIComponent(to);
    const data = await api(q);
    const lines = (data && data.lines) || [];
    const stats = (data && data.stats) || { add: 0, del: 0, same: 0 };
    const box = el("div", { class: "d-body" });
    lines.forEach(function (ln, i) {
      const cls = ln.op === "add" ? "d-add" : (ln.op === "del" ? "d-del" : "d-same");
      const sign = ln.op === "add" ? "+" : (ln.op === "del" ? "-" : " ");
      box.appendChild(el("div", { class: "d-line " + cls }, [
        el("span", { class: "d-no", text: String(i + 1) }),
        el("span", { text: sign + " " + (ln.text || "") })
      ]));
    });
    const foot = [
      el("span", { class: "d-stats", text: "+" + (stats.add || 0) + " / -" + (stats.del || 0) }),
      el("span", { class: "pane-spacer" }),
      el("button", { class: "btn-mini", type: "button", text: "关闭", onclick: closeModal }),
      el("button", { class: "btn", type: "button", text: "恢复这一版", onclick: function () { askRevert(to); } })
    ];
    openModal("版本对比  +" + (stats.add || 0) + " / -" + (stats.del || 0), [box], foot);
    modalEl.classList.add("diff");
  } catch (err) {
    openModal("版本对比", [el("p", { class: "d-stats", text: "对比失败：" + err.message })], [el("button", { class: "btn-mini", type: "button", text: "关闭", onclick: closeModal })]);
  }
}

function aiDraftErr(err) {
  if (!err) { return "生成失败"; }
  if (err.status === 503) { return "AI 未配置（后端没有 key）"; }
  if (err.status === 502) { return "模型调用失败，稍后再试"; }
  if (err.status === 413) { return "转录太长（超过 12k 字符）"; }
  if (err.status === 400) { return "没有可用的转录内容"; }
  return "生成失败：" + err.message;
}
async function runAiDraft() {
  const text = pasteEl.value.trim();
  if (!text) { setImpMsg("先粘贴转录内容，再生成草稿。"); return; }
  btnAiDraftEl.disabled = true;
  const old = btnAiDraftEl.textContent;
  btnAiDraftEl.textContent = "生成中…";
  setImpMsg("");
  try {
    const data = await api("/api/ai/incident-draft", { method: "POST", body: { text: text, title: impTitleEl.value.trim() || undefined } });
    draftData = data || null;
    renderDraft();
  } catch (err) {
    draftData = { error: aiDraftErr(err) };
    renderDraft();
  }
  btnAiDraftEl.disabled = false;
  btnAiDraftEl.textContent = old;
}
function renderDraft() {
  if (!draftOutEl) { return; }
  clear(draftOutEl);
  if (!draftData) { draftOutEl.hidden = true; return; }
  draftOutEl.hidden = false;
  if (draftData.error) {
    draftOutEl.appendChild(el("p", { class: "err", text: draftData.error }));
    return;
  }
  const head = el("div", { class: "draft-head" }, [
    el("span", { class: "draft-title", text: draftData.title || "AI 草稿" }),
    el("span", { class: "d-stats", text: (draftData.sections || []).length + " 个小节" }),
    el("span", { class: "pane-spacer" })
  ]);
  const apply = el("button", { class: "btn-primary", type: "button", text: "用这份草稿填写表单", onclick: applyDraft });
  head.appendChild(apply);
  draftOutEl.appendChild(head);
  const md = el("div", { class: "draft-md body" });
  md.innerHTML = renderMd(draftData.markdown || "");
  draftOutEl.appendChild(md);
  const ev = (draftData.evidence || []);
  const evBox = el("div", { class: "draft-ev" });
  evBox.appendChild(el("div", { class: "d-stats", text: "证据（" + ev.length + "）" }));
  ev.forEach(function (e) {
    evBox.appendChild(el("div", { class: "draft-ev-row" }, [
      el("span", { class: "draft-ev-no", text: "L" + (e.line || 0) }),
      el("span", { text: e.quote || "" })
    ]));
  });
  draftOutEl.appendChild(evBox);
}
function applyDraft() {
  if (!draftData || draftData.error) { return; }
  if (draftData.title) { impTitleEl.value = draftData.title; }
  setImpMsg("已填入表单，点「保存为 incident」写入");
  flash("已用 AI 草稿填写表单");
}

/* ---------- P2：待办中心 / 整理页 / 图片直传 ---------- */
let todoData = null;
let todoOnlyOpen = false;
let auditData = null;
let auditKind = "untagged";
const AUDIT_SECTIONS = {
  untagged: "未打标签", deadlinks: "死链", duplicates: "重复标题",
  stale: "90 天未动", expiring: "即将到期", pending_review: "待复核手册"
};
function goAudit(kind, page = 1) {
  const hash = kind === "untagged" ? "#/audit" : "#/audit?kind=" + encodeURIComponent(kind);
  goHash(kind === "pending_review" && page > 1 ? hash + "&page=" + page : hash);
}

function hideAllPanes() {
  [readEl, editEl, homeEl, emptyEl, todosViewEl, auditViewEl, notesViewEl].forEach(function (n) { if (n) { n.hidden = true; } });
}
function paneHead(title, statText, withToggle) {
  const head = el("div", { class: "pane-head" }, [
    el("span", { class: "pane-title", text: title }),
    el("span", { class: "pane-stat", text: statText }),
    el("span", { class: "pane-spacer" })
  ]);
  if (withToggle) {
    const btn = el("button", { class: "pane-toggle" + (todoOnlyOpen ? " on" : ""), type: "button", text: todoOnlyOpen ? "只看未完成" : "全部待办" });
    btn.addEventListener("click", function () { todoOnlyOpen = !todoOnlyOpen; renderTodos(); });
    head.appendChild(btn);
  }
  return head;
}
async function showTodos() {
  viewMode = "todos";
  hideAllPanes();
  todosViewEl.hidden = false;
  if (tocEl) { tocEl.hidden = true; }
  midEl.scrollTop = 0;
  todoNoteCache = null;
  todoData = null;
  renderTodos();
}
/* 待办归属候选独立于当前列表筛选。 */
let todoNoteCache = null;
async function todoNoteOptions() {
  if (todoNoteCache) { return todoNoteCache; }
  let list = [];
  try {
    let offset = 0;
    do {
      const data = await api("/api/entries?limit=200&offset=" + offset, { timeoutMs: FIRST_LOAD_TIMEOUT_MS });
      list = list.concat(data.entries || []);
      offset = data.next_offset ?? null;
    } while (offset !== null);
  } catch (err) {
    list = Array.isArray(state.entries) ? state.entries.slice() : [];
  }
  list = list.slice().sort(function (a, b) {
    const ua = String((a && (a.updated || a.date)) || "");
    const ub = String((b && (b.updated || b.date)) || "");
    if (ua !== ub) { return ua < ub ? 1 : -1; }
    return Number((b && b.mtime) || 0) - Number((a && a.mtime) || 0);
  });
  todoNoteCache = list;
  return list;
}
async function renderTodos() {
  if (!todosViewEl) { return; }
  clear(todosViewEl);
  if (!todoData) {
    todosViewEl.appendChild(el("p", { class: "pane-stat", text: "加载中…" }));
    try { todoData = await api("/api/todos"); }
    catch (err) {
      clear(todosViewEl);
      todosViewEl.appendChild(el("p", { class: "pane-stat", text: "待办加载失败：" + err.message }));
      return;
    }
    clear(todosViewEl);
  }
  const items = (todoData && todoData.items) || [];
  const total = Number(todoData && todoData.total) || items.length;
  const open = Number(todoData && todoData.open) || items.filter(function (t) { return !t.done; }).length;
  /* 新建待办：追加 "- [ ] 内容" 到选定笔记末尾
     P0：归属必须是用户明确选中的那一篇——不再偷偷写进「列表第一条」 */
  const curNote = (state.current && state.current.id) ? state.current : null;
  const noteList = await todoNoteOptions();
  const addBox = el("form", { class: "todo-add" });
  const addInput = el("input", { type: "text", placeholder: "写一条待办，回车添加…", class: "todo-add-input" });
  const addSel = el("select", { class: "todo-add-note" });
  if (!curNote) { addSel.appendChild(el("option", { value: "", text: "选择笔记…" })); }
  const seen = {};
  if (curNote) {
    seen[curNote.id] = true;
    addSel.appendChild(el("option", {
      value: curNote.id,
      text: "当前笔记：" + ((curNote.meta && curNote.meta.title) || curNote.id)
    }));
  }
  noteList.forEach(function (e2) {
    if (!e2 || !e2.id || seen[e2.id]) { return; }
    seen[e2.id] = true;
    const date = String(e2.updated || e2.date || "");
    addSel.appendChild(el("option", { value: e2.id, text: (e2.title || e2.id) + (date ? " · " + date : "") }));
  });
  addSel.value = curNote ? curNote.id : "";
  if (addSel.selectedIndex < 0) { addSel.selectedIndex = 0; }
  const addMsg = el("p", { class: "todo-add-msg err" });
  addMsg.hidden = true;
  function todoAddMsg(text) {
    addMsg.textContent = text || "";
    addMsg.hidden = !text;
  }
  addBox.appendChild(addInput);
  addBox.appendChild(addSel);
  addBox.appendChild(el("button", { type: "submit", class: "btn", text: "添加" }));
  addBox.appendChild(addMsg);
  addBox.addEventListener("submit", async function (ev) {
    ev.preventDefault();
    const text = (addInput.value || "").trim();
    const id = addSel.value;
    /* 不允许静默 return：缺内容/缺笔记都在表单里说清楚 */
    if (!text) { todoAddMsg("先写一条待办内容"); addInput.focus(); return; }
    if (!id) { todoAddMsg("先选择写进哪篇笔记"); addSel.focus(); return; }
    todoAddMsg("");
    addInput.disabled = true;
    try {
      const cur = await api("/api/entry/" + encodeURIComponent(id));
      const body = (cur && cur.body) || "";
      const next = body.replace(/\s+$/, "") + "\n\n- [ ] " + text + "\n";
      await api("/api/entry/" + encodeURIComponent(id), { method: "PUT", body: { body: next, revision: cur.revision } });
      todoData = null;
      todoNoteCache = null;
      flash("已添加待办");
      await renderTodos();
    } catch (err) {
      flash("添加失败：" + (err && err.message ? err.message : "未知错误"), true);
      addInput.disabled = false;
    }
  });
  todosViewEl.appendChild(addBox);
  todosViewEl.appendChild(paneHead("待办中心", "未完成 " + open + " / 共 " + total, true));
  const shown = todoOnlyOpen ? items.filter(function (t) { return !t.done; }) : items;
  if (!shown.length) { todosViewEl.appendChild(el("p", { class: "pane-stat", text: "没有待办" })); return; }
  const groups = [];
  const index = {};
  shown.forEach(function (t) {
    if (!index[t.id]) { index[t.id] = { id: t.id, title: t.title, items: [] }; groups.push(index[t.id]); }
    index[t.id].items.push(t);
  });
  groups.forEach(function (g) {
    const box = el("div", { class: "todo-group" });
    const openCount = g.items.filter(function (t) { return !t.done; }).length;
    const head = el("button", { class: "todo-grouphead", type: "button" }, [
      el("span", { text: g.title || g.id }),
      el("span", { class: "todo-open", text: "未完成 " + openCount })
    ]);
    head.addEventListener("click", function () { jumpToTodo(g.id, g.items[0] && g.items[0].line); });
    box.appendChild(head);
    g.items.forEach(function (t) {
      const row = el("div", { class: "todo-row" + (t.done ? " done" : "") });
      const boxEl = el("input", { class: "task-box", type: "checkbox", "aria-label": t.text || "待办" });
      boxEl.checked = !!t.done;
      boxEl.addEventListener("change", function () { toggleTodo(t, boxEl.checked); });
      row.appendChild(boxEl);
      row.appendChild(el("span", { class: "todo-text", text: t.text || "" }));
      box.appendChild(row);
    });
    todosViewEl.appendChild(box);
  });
}
function patchTask(id, task, revision, done) {
  return api("/api/entry/" + encodeURIComponent(id) + "/task", {
    method: "PATCH", body: { line: task.line, revision, done }
  });
}

async function toggleTodo(item, checked) {
  try {
    const updated = await patchTask(item.id, item, item.revision, checked);
    if (state.current?.id === item.id && state.mode !== "edit") {
      state.current = updated;
      if (viewMode === "read") { paintBody(); }
    }
  } catch (err) {
    flash("勾选失败：" + err.message, true);
  }
  todoData = null;
  if (viewMode === "todos") { await renderTodos(); }
  refreshPills();
}
async function jumpToTodo(id, line) {
  hideAllPanes();
  await selectEntry(id);
  const total = Math.max(1, ((state.current && state.current.body) || "").split("\n").length);
  const ratio = Math.min(1, Math.max(0, (Number(line) || 1) / total));
  midEl.scrollTop = Math.round((midEl.scrollHeight - midEl.clientHeight) * ratio);
}

async function showAudit() {
  viewMode = "audit";
  hideAllPanes();
  auditViewEl.hidden = false;
  if (tocEl) { tocEl.hidden = true; }
  midEl.scrollTop = 0;
  await renderAudit();
}

let notesFilter = { since: 0 };

function showNotes(opts) {
  notesFilter = opts || { since: 0 };
  viewMode = "notes";
  hideAllPanes();
  if (notesViewEl) { notesViewEl.hidden = false; }
  if (tocEl) { tocEl.hidden = true; }
  midEl.scrollTop = 0;
  renderNotes();
}

function renderNotes() {
  if (!notesViewEl) { return; }
  clear(notesViewEl);
  const since = notesFilter.since || 0;
  const now = Date.now() / 1000;
  const rows = (state.entries || []).filter(function (e) {
    return !since || (e.mtime && now - e.mtime < since * 86400);
  }).sort(function (a, b) { return (b.mtime || 0) - (a.mtime || 0); });
  notesViewEl.appendChild(paneHead(since ? "本周新增" : "全部笔记", "共 " + rows.length + " 篇", false));
  if (!rows.length) { notesViewEl.appendChild(el("p", { class: "pane-stat", text: since ? "本周还没有新增" : "还没有笔记" })); return; }
  rows.forEach(function (entry) {
    const row = el("button", { class: "notes-row", type: "button" });
    row.appendChild(el("span", { class: "dot " + (entry.type || ""), text: "" }));
    row.appendChild(el("span", { class: "notes-title", text: entry.title || entry.id }));
    row.appendChild(el("span", { class: "notes-meta", text: (entry.date || "") + " · " + fmtChars(entry.chars) }));
    row.addEventListener("click", function () { goEntry(entry.id); });
    notesViewEl.appendChild(row);
  });
}

function auditEmptyText(kind) {
  return { untagged: "没有未打标签的笔记", deadlinks: "没有死链", duplicates: "没有重复标题", stale: "没有 90 天未动的笔记", expiring: "没有即将到期的笔记",
    pending_review: "没有待复核的运行手册" }[kind] || "没有内容";
}
async function renderAudit() {
  if (!auditViewEl) { return; }
  clear(auditViewEl);
  if (!auditData) {
    auditViewEl.appendChild(el("p", { class: "pane-stat", text: "体检中…" }));
    const route = currentRoute();
    const url = route.auditKind === "pending_review"
      ? "/api/audit?pending_page=" + route.page : "/api/audit";
    try {
      const data = await api(url, { timeoutMs: FIRST_LOAD_TIMEOUT_MS });
      if (currentRoute().key !== route.key) { return; }
      auditData = data;
    } catch (err) {
      if (currentRoute().key !== route.key) { return; }
      clear(auditViewEl);
      auditViewEl.appendChild(el("p", { class: "pane-stat", text: "体检失败：" + err.message }));
      return;
    }
    clear(auditViewEl);
  }
  const stats = (auditData && auditData.stats) || {};
  const cards = Object.entries(AUDIT_SECTIONS);
  const grid = el("div", { class: "audit-cards" });
  cards.forEach(function (c) {
    const n = Number(stats[c[0]]) || ((auditData && auditData[c[0]]) || []).length;
    const card = el("button", { class: "audit-card" + (auditKind === c[0] ? " on" : ""), type: "button" }, [
      el("span", { class: "audit-num", text: String(n) }),
      el("span", { class: "audit-label", text: c[1] })
    ]);
    card.addEventListener("click", function () { goAudit(c[0]); });
    grid.appendChild(card);
  });
  auditViewEl.appendChild(paneHead("知识库体检", "共 " + (stats.total || 0) + " 篇", false));
  auditViewEl.appendChild(grid);
  const list = (auditData && auditData[auditKind]) || [];
  const pendingPages = auditData?.pending_review_pagination;
  if (auditKind === "pending_review" && pendingPages?.pages > 1) {
    const { page, pages } = pendingPages;
    const nav = el("div", { class: "pager", role: "group", "aria-label": "待复核手册分页" }, [
      el("button", { class: "pager-btn", type: "button", text: "上一页", disabled: page <= 1,
        onclick: function () { goAudit("pending_review", page - 1); } }),
      el("span", { class: "pager-info", text: "第 " + page + "/" + pages + " 页" }),
      el("button", { class: "pager-btn", type: "button", text: "下一页", disabled: page >= pages,
        onclick: function () { goAudit("pending_review", page + 1); } })
    ]);
    auditViewEl.appendChild(nav);
  }
  if (!list.length) { auditViewEl.appendChild(el("p", { class: "pane-stat", text: auditEmptyText(auditKind) })); return; }
  list.forEach(function (row) {
    if (auditKind === "untagged") {
      const line = el("div", { class: "audit-row" }, [el("span", { class: "audit-main", text: row.title || row.id })]);
      const btn = el("button", { class: "pane-toggle", type: "button", text: "补标签" });
      btn.addEventListener("click", function (ev) { ev.stopPropagation(); goEntry(row.id).then(function () { openInfo(); }); });
      line.appendChild(btn);
      auditViewEl.appendChild(line);
    } else if (auditKind === "deadlinks") {
      const line = el("div", { class: "audit-row" }, [
        el("span", { class: "audit-main", text: (row.from_title || row.from) + " → " + row.target })
      ]);
      line.addEventListener("click", function () { goEntry(row.from); });
      auditViewEl.appendChild(line);
    } else if (auditKind === "duplicates") {
      const box = el("div", { class: "audit-group" });
      const head = el("div", { class: "audit-row" }, [el("span", { class: "audit-main", text: row.title + "（" + (row.ids || []).length + " 篇）" })]);
      head.addEventListener("click", function () { goEntry((row.ids || [])[0]); });
      box.appendChild(head);
      (row.ids || []).forEach(function (idv) { box.appendChild(el("div", { class: "audit-row" }, [el("span", { class: "audit-side", text: idv })])); });
      auditViewEl.appendChild(box);
    } else if (auditKind === "pending_review") {
      const open = el("button", { class: "pane-toggle", type: "button", text: "查看手册",
        "aria-label": "查看手册 " + (row.title || row.id), onclick: function () { goEntry(row.id); } });
      auditViewEl.appendChild(el("div", { class: "audit-row" }, [
        el("span", { class: "audit-main", text: row.title || row.id }),
        el("span", { class: "audit-side", text: row.reason || "" }), open
      ]));
    } else if (auditKind === "expiring") {
      const days = Number(row.days);
      const known = !isNaN(days);
      const expired = known && days < 0;
      const side = (row.expires || "—") + " · " + (expired ? "已过期 " + Math.abs(days) + " 天" : (known ? days + " 天" : "—"));
      const line = el("div", { class: "audit-row", title: (row.title || row.id) + " · " + side }, [
        el("span", { class: "audit-main", text: row.title || row.id }),
        el("span", { class: "audit-side" + (expired ? " over" : ""), text: side })
      ]);
      line.addEventListener("click", function () { goEntry(row.id); });
      if (row.type === "runbook") {
        line.appendChild(el("button", { class: "pane-toggle", type: "button", text: "复核",
          onclick: async function (ev) {
            ev.stopPropagation();
            try { showRunbookReview(await api("/api/entry/" + encodeURIComponent(row.id))); }
            catch (err) { flash("无法读取手册：" + err.message, true); }
          } }));
      }
      auditViewEl.appendChild(line);
    } else {
      const line = el("div", { class: "audit-row" }, [
        el("span", { class: "audit-main", text: row.title || row.id }),
        el("span", { class: "audit-side", text: (row.days || 0) + " 天" })
      ]);
      line.addEventListener("click", function () { goEntry(row.id); });
      auditViewEl.appendChild(line);
    }
  });
}
/* uploadImage() 复用文件里已有的一份（CONTRACT §4.13 /api/upload） */

/* ---------- P1：大纲 / 待办 / 导出 / 模板 / 双向链接 ---------- */
let tocHeads = [];
let tplItems = null;
let linksSeq = 0;

/* 右栏空态：真实元素（伪元素会继承 .toc-list::before 的 1px 竖线宽度 → 逐字竖排） */
function renderTocIdle() {
  if (!tocListEl) { return; }
  clear(tocListEl);
  tocHeads = [];
  tocListEl.appendChild(el("p", { class: "toc-empty", text: "先打开一篇笔记" }));
}

/* U-13：h1–h6 全部进大纲；h4–h6 的视觉缩进在 CSS 里封顶到三级 */
const TOC_SEL = "h1, h2, h3, h4, h5, h6";
function tocLevelOf(h) {
  const n = parseInt(String((h && h.tagName) || "").slice(1), 10);
  return n >= 1 && n <= 6 ? n : 2;
}
function renderToc(painting) {
  if (!tocListEl) { return; }
  /* 首页/无选中笔记：任何时机的 renderToc 都不该塞进正文标题，统一渲染空态 */
  if (!state.current || viewMode === "home") { renderTocIdle(); return; }
  clear(tocListEl);
  tocHeads = Array.prototype.slice.call(bodyEl.querySelectorAll(TOC_SEL));
  if (!tocHeads.length) {
    /* 分片还在上屏时，先不急着报「没有小标题」：后面的分片可能还有标题 */
    if (!painting) { tocListEl.appendChild(el("p", { class: "none", text: "这篇没有小标题" })); }
    return;
  }
  tocHeads.forEach(function (h, i) {
    h.id = "toc-" + i;
    const lvl = tocLevelOf(h);
    /* textContent 天然把行内 <code> 压成纯文本，大纲里不会出现等宽字体 */
    const btn = el("button", { class: "toc-item lvl-" + lvl, type: "button" }, [
      el("span", { class: "toc-t", text: (h.textContent || "").replace(/\s+/g, " ").trim() })
    ]);
    btn.addEventListener("click", function () {
      /* 屏外块被 content-visibility 跳过时 getBoundingClientRect 是估算值，改用 scrollIntoView，
         标题落位由 #body h1/h2/h3 的 scroll-margin-top 兜住。
         长文档用瞬时滚动：平滑滚动途中屏外块按估算高度补位，落点会漂几千 px。 */
      const big = !!bodyEl && bodyEl.children.length > 400;
      try { h.scrollIntoView({ block: "start", behavior: big ? "auto" : "smooth" }); } catch (err) { h.scrollIntoView(); }
      closeTocSheet();
    });
    tocListEl.appendChild(btn);
  });
  syncTocActive();
}
function syncTocActive() {
  if (!tocHeads.length || !tocListEl) { return; }
  const top = (midEl ? midEl.getBoundingClientRect().top : 0) + 100;
  let active = 0;
  tocHeads.forEach(function (h, i) { if (h.getBoundingClientRect().top <= top) { active = i; } });
  Array.prototype.forEach.call(tocListEl.querySelectorAll(".toc-item"), function (n, i) { n.classList.toggle("on", i === active); });
}
let tocManual = false;
let viewMode = "read";
function toggleToc() {
  if (!tocEl) { return; }
  /* 窄屏右栏本来就 display:none，指示灯换成可关的覆盖层 */
  if (window.matchMedia && window.matchMedia("(max-width: 899px)").matches) {
    if (tocEl.classList.contains("toc-sheet")) { closeTocSheet(); } else { openTocSheet(); }
    return;
  }
  tocManual = true;
  tocEl.hidden = !tocEl.hidden;
  if (!tocEl.hidden) { renderToc(); syncTocActive(); }
}
const TOC_MIN_COL = 560; /* 给大纲留位后，正文至少还要有这么多宽 */
const TOC_BUDGET = 220; /* 大纲自身 196 + 与正文的 24 间距 */ /* 给大纲留位后，正文至少还要有这么多宽 */
function syncTocAuto() {
  if (!tocEl || tocManual) { return; }
  /* 判据是「让大纲占位后正文还剩多宽」，不是窗口宽度或用户选的档位：
     正文列是 flex 可收缩的，所以宽档下大纲不必消失（旧规则 readWidth>=860 就藏，是错的） */
  /* 用 #mid 的宽度算，不看 .col 当下的宽度：.col 会随大纲显隐伸缩，
     拿它当判据会形成「藏了→正文变宽→又该显示」的回环 */
  const mid = document.querySelector("#mid");
  /* 右栏已独立成 224 的那一列，判据改成「正文列自身还剩多宽」：
     1440 下正文 600、1400 下 560 都够 560；1399 下 559 触发隐藏，
     与用户拍板的「≤1399 隐藏右栏」一致（CSS 媒体查询同档兜底） */
  const avail = mid ? mid.clientWidth : window.innerWidth;
  tocEl.hidden = avail < TOC_MIN_COL;
}

function decorateTasks() {
  const current = state.current;
  if (!current?.tasks?.length) { return; }
  const candidates = new Map();
  const template = document.createElement("template");
  current.tasks.forEach(function (task) {
    template.innerHTML = renderMd(task.text);
    const key = template.content.textContent.trim();
    const matches = candidates.get(key) || [];
    matches.push(task);
    candidates.set(key, matches);
  });
  const rows = [];
  const labels = new Map();
  bodyEl.querySelectorAll("li").forEach(function (li) {
    if (li.closest("blockquote")) { return; }
    if (li.dataset.taskLabel !== undefined) {
      const label = li.dataset.taskLabel;
      labels.set(label, (labels.get(label) || 0) + 1);
      return;
    }
    const content = li.firstElementChild?.tagName === "P" ? li.firstElementChild : li;
    const firstText = content.firstChild?.textContent || "";
    const marker = /^\[([ xX])\]\s*/.exec(firstText);
    if (!marker || content.firstChild.nodeType !== Node.TEXT_NODE) { return; }
    const label = Array.from(content.childNodes).filter(node => !/^(UL|OL)$/.test(node.nodeName))
      .map(node => node.textContent).join("").slice(marker[0].length).trim();
    labels.set(label, (labels.get(label) || 0) + 1);
    rows.push({ li, content, firstText, marker, label });
  });
  rows.forEach(function ({ li, content, firstText, marker, label }) {
    if (li.classList.contains("task")) { return; }
    const matches = candidates.get(label) || [];
    const checked = marker[1].toLowerCase() === "x";
    const task = labels.get(label) === 1 && matches.length === 1 && matches[0].done === checked
      ? matches[0] : null;
    const box = el("input", { class: "task-box", type: "checkbox", "aria-label": label || "待办" });
    box.checked = marker[1].toLowerCase() === "x";
    box.disabled = !task;
    if (!task) { box.title = "请在待办中心勾选这条待办"; }
    if (task) {
      box.addEventListener("change", async function () {
        box.disabled = true;
        try {
          const updated = await patchTask(current.id, task, current.revision, box.checked);
          todoData = null;
          if (state.current === current && state.mode !== "edit") {
            state.current = updated;
            paintBody();
          }
          refreshPills();
        } catch (err) {
          box.checked = task.done;
          box.disabled = false;
          if (err.status === 409 && state.current === current && state.mode !== "edit") {
            await selectEntry(current.id);
          }
          flash("勾选失败：" + err.message, true);
        }
      });
    }
    li.dataset.taskLabel = label;
    content.firstChild.textContent = firstText.slice(marker[0].length);
    content.insertBefore(box, content.firstChild);
    li.classList.add("task");
  });
}

function findEntryByName(name) {
  const key = String(name || "").trim().toLowerCase();
  if (!key) { return null; }
  return state.entries.filter(function (e) {
    return String(e.id).toLowerCase() === key || String(e.title || "").trim().toLowerCase() === key;
  })[0] || null;
}
function decorateWiki() {
  if (!bodyEl) { return; }
  /* 同理：源文里没有 [[ 就跳过 TreeWalker（十万节点上约 200ms） */
  if (String((state.current && state.current.body) || "").indexOf("[[") < 0) { return; }
  const walker = document.createTreeWalker(bodyEl, NodeFilter.SHOW_TEXT, null);
  const nodes = [];
  while (walker.nextNode()) {
    const node = walker.currentNode;
    if (!node.nodeValue || node.nodeValue.indexOf("[[") < 0) { continue; }
    const p = node.parentNode;
    if (p && p.closest && p.closest("pre, code")) { continue; }
    nodes.push(node);
  }
  nodes.forEach(function (node) {
    const text = node.nodeValue;
    const parts = [];
    const re = /\[\[([^\]]+)\]\]/g;
    let last = 0, m;
    while ((m = re.exec(text))) {
      if (m.index > last) { parts.push(document.createTextNode(text.slice(last, m.index))); }
      const hit = findEntryByName(m[1]);
      const a = el("a", { class: "wiki" + (hit ? "" : " missing"), text: m[1], title: hit ? (hit.title || hit.id) : "目标不存在" });
      if (hit) {
        a.setAttribute("href", "#/entry/" + encodeURIComponent(hit.id));
        a.addEventListener("click", function (ev) { ev.preventDefault(); goEntry(hit.id); });
      } else {
        a.setAttribute("href", "#");
        a.addEventListener("click", function (ev) { ev.preventDefault(); flash("目标不存在：[[" + m[1] + "]]", true); });
      }
      parts.push(a);
      last = m.index + m[0].length;
    }
    if (!parts.length) { return; }
    if (last < text.length) { parts.push(document.createTextNode(text.slice(last))); }
    const frag = document.createDocumentFragment();
    parts.forEach(function (p) { frag.appendChild(p); });
    node.parentNode.replaceChild(frag, node);
  });
}
/* 阅读器使用现有 Markdown 渲染器 */
function enhanceReader() {
  wireImages(bodyEl);
  decorateTasks();
  decorateWiki();
  Array.prototype.forEach.call(bodyEl.querySelectorAll("pre > code"), function (code) {
    /* md-v2 的代码块自带行号(<span class="cl">)，不要再高亮重写 innerHTML，否则行号会被压平 */
    if (code.querySelector(".cl")) { return; }
    const cls = code.className || "";
    const hit = /language-([\w-]+)/.exec(cls);
    const lang = hit ? hit[1] : "";
    if (lang && window.KBMD && window.KBMD.highlight) {
      try { code.innerHTML = window.KBMD.highlight(window.KBMD.escapeHtml(code.textContent), lang); } catch (err) { /* 忽略 */ }
    }
    const pre = code.parentNode;
    if (!pre || !pre.parentNode || pre.parentNode.classList.contains("code-wrap")) { return; }
    /* md-v2 已经给了行号与复制按钮，别再包一层把行号冲掉 */
    if (pre.querySelector(".cl") || pre.parentNode.querySelector(".code-copy")) { return; }
    const wrap = document.createElement("div");
    wrap.className = "code-wrap";
    const bar = document.createElement("div");
    bar.className = "code-bar";
    bar.innerHTML = (lang ? '<span class="code-lang">' + lang + "</span>" : "") + '<button type="button" class="code-copy">复制</button>';
    pre.parentNode.insertBefore(wrap, pre);
    wrap.appendChild(bar);
    wrap.appendChild(pre);
  });
  renderToc();
  syncTocAuto();
}

const HUGE_HTML = 400 * 1024;
const PAINT_FIRST = 64;
const PAINT_MAX = 1500;
const PAINT_QUIET_MS = 140;
const PAINT_DEFER_MAX = 1500;
let paintToken = 0;
let lastUserScroll = 0;
function paintBody() {
  const current = state.current;
  const mdText = (current && current.body) || "";
  const html = renderMd(mdText);
  const token = ++paintToken;
  if (html.length < HUGE_HTML) {
    bodyEl.innerHTML = html;
    enhanceReader();
    return;
  }
  /* 超大文档（实测 1.3MB）：整篇 innerHTML 会一次性布局上万块，首屏要等 5s。
     先解析进 <template>（惰性，不触发布局），再按帧把节点搬上屏：首屏一两帧就出来，
     滚动手感与普通文档一致（不用 content-visibility，那条路会让滚动变卡）。 */
  const tpl = document.createElement("template");
  tpl.innerHTML = html;
  const nodes = Array.prototype.slice.call(tpl.content.childNodes);
  bodyEl.innerHTML = "";
  let at = 0;
  let chunk = PAINT_FIRST;
  let deferStart = 0;
  (function step() {
    if (token !== paintToken) { return; }
    /* 用户在滚就先把追加让出去：整块布局会和滚动手势抢主线程（实测滚着追加 worst 657ms）*/
    const quiet = Date.now() - lastUserScroll;
    if (quiet < PAINT_QUIET_MS) {
      if (!deferStart) { deferStart = Date.now(); }
      if (Date.now() - deferStart < PAINT_DEFER_MAX) { requestAnimationFrame(step); return; }
    } else {
      deferStart = 0;
    }
    const end = Math.min(nodes.length, at + chunk);
    const frag = document.createDocumentFragment();
    for (; at < end; at += 1) { frag.appendChild(nodes[at]); }
    bodyEl.appendChild(frag);
    /* U-12：一片上屏就同步一片大纲，不等全篇渲染完（painting=true 时不报空态） */
    renderToc(true);
    chunk = Math.min(chunk * 2, PAINT_MAX);
    if (at < nodes.length) { requestAnimationFrame(step); } else { enhanceReader(); }
  })();
}

function exportOne(format) {
  const current = state.current;
  if (!current) { flash("还没有选中笔记", true); return; }
  if (!current.id) { flash("保存后才能导出", true); return; }
  const a = document.createElement("a");
  a.href = "/api/entry/" + encodeURIComponent(current.id) + "/export?format=" + format;
  a.setAttribute("download", current.id + (format === "html" ? ".html" : ".md"));
  document.body.appendChild(a); a.click(); a.remove();
  flash("已开始下载 " + (format === "html" ? "HTML" : "Markdown"));
}
function exportAll() {
  const a = document.createElement("a");
  a.href = "/api/export/archive";
  a.setAttribute("download", "kb-archive.zip");
  document.body.appendChild(a); a.click(); a.remove();
  flash("已开始下载 zip");
}

function tplMenuBtn(text, fn) {
  const b = el("button", { class: "tpl-item", type: "button", text: text });
  b.addEventListener("click", fn);
  return b;
}
function closeTplMenu() { if (tplMenuEl) { tplMenuEl.hidden = true; } }
/* U-10 · 新建时可选类型：六类知识 + 普通笔记（scratch），标签与左侧导航/FILTER_TYPES 同口径 */
const NEW_TYPES = [
  { id: "scratch", label: "普通笔记" },
  { id: "incident", label: "故障" },
  { id: "problem", label: "问题" },
  { id: "change", label: "变更" },
  { id: "runbook", label: "Runbook" },
  { id: "command", label: "命令" },
  { id: "guide", label: "文档" }
];
function newTypeId(type) {
  const t = String(type || "");
  return NEW_TYPES.some(function (x) { return x.id === t; }) ? t : "scratch";
}
function newTypeLabel(type) {
  const t = newTypeId(type);
  const hit = NEW_TYPES.filter(function (x) { return x.id === t; })[0];
  return hit ? hit.label : t;
}
function renderTplMenu() {
  clear(tplMenuEl);
  tplMenuEl.appendChild(el("p", { class: "tpl-head", text: "新建笔记 · 选类型" }));
  NEW_TYPES.forEach(function (t) {
    tplMenuEl.appendChild(tplMenuBtn(t.label, function () { closeTplMenu(); newBlankEntry(t.id); }));
  });
  tplMenuEl.appendChild(el("p", { class: "tpl-head", text: "或从模板开始" }));
  tplMenuEl.appendChild(tplMenuBtn("空白", function () { closeTplMenu(); quickEl.focus(); }));
  if (!tplItems) { tplMenuEl.appendChild(el("p", { class: "none", text: "加载模板…" })); return; }
  tplItems.forEach(function (it) {
    tplMenuEl.appendChild(tplMenuBtn(it.title ? it.name + " · " + it.title : it.name, function () { closeTplMenu(); instantiate(it); }));
  });
}
async function loadTemplates() {
  try { const data = await api("/api/templates"); tplItems = (data && data.items) || []; }
  catch (err) { tplItems = []; }
  if (tplMenuEl && !tplMenuEl.hidden) { renderTplMenu(); }
}
/* ---------- 新建 = 本地草稿，空白不落库（2026-12-05 用户反馈） ---------- */
const NEW_KEY = "__new__";
function entryKey(entry) { return (entry && entry.id) || NEW_KEY; }
function guessTitle(text) {
  const line = String(text || "").split(/\r?\n/).filter(function (l) { return l.trim(); })[0] || "";
  return line.replace(/^#{1,6}\s+/, "").replace(/^[-*+]\s+/, "").trim().slice(0, 60);
}
function draftHasContent() {
  if (!state.current || state.current.id) { return false; }
  const t = titleInputEl ? titleInputEl.value.trim() : "";
  const b = bodyInputEl ? String(bodyInputEl.value || "") : "";
  return !!(t || b.trim());
}
/* 把当前草稿落库；空草稿直接丢弃。返回 id 或 null */
async function flushDraft() {
  if (!state.current || state.current.id) { return null; }
  if (!draftHasContent()) { dropDraft(NEW_KEY); return null; }
  const current = state.current;
  const body = String(bodyInputEl.value || "");
  const title = titleInputEl.value.trim() || guessTitle(body) || "未命名笔记";
  const meta = state.current.meta || {};
  const payload = { type: meta.type || "scratch", title: title, body: body };
  const folder = normFolder(meta.folder);
  const postMeta = {};
  if (folder) { payload.folder = folder; postMeta.folder = folder; }
  /* 初始状态随类型落盘：不传 status 时服务端会按 DEFAULT_STATUS 自己写，和草稿口径可能不一致 */
  if (meta.status) { postMeta.status = meta.status; }
  if (Object.keys(postMeta).length) { payload.meta = postMeta; }
  try {
    const res = await api("/api/entry", { method: "POST", body: payload });
    const id = res && (res.id || (res.entry && res.entry.id));
    if (!id) { throw new ApiError("后端没有返回 id", 502, res); }
    if (state.current !== current) { return id; }
    dropDraft(NEW_KEY);
    current.id = id;
    current.meta = Object.assign({}, meta, { title });
    current.body = body;
    current.revision = res.revision;
    state.editRevision = res.revision;
    state.dirty = hasUnsaved();
    if (state.dirty) { writeDraftNow(); }
    await loadList();
    loadFolders();
    return id;
  } catch (err) {
    flash("保存失败：" + (err && err.message ? err.message : "未知错误"), true);
    return null;
  }
}
function startDraft(folder, type) {
  const f = normFolder(folder);
  const t = newTypeId(type);
  const meta = { type: t, title: "", tags: [], systems: [], related: [] };
  if (t !== "scratch") {
    const opts = TYPE_STATUS_OPTIONS[t] || [];
    /* 只取已有词表里的第一个合法状态，不新造状态名 */
    if (opts.length) { meta.status = opts[0]; }
  }
  if (f) { meta.folder = f; }
  state.selected = null;
  markSelected();
  state.current = { id: null, meta: meta, body: "" };
  state.dirty = false;
  viewMode = "read";
  if (homeEl) { homeEl.hidden = true; }
  if (tocEl) { tocEl.hidden = true; }
  const colEl = document.querySelector(".col");
  if (colEl) { colEl.classList.remove("wide"); }
  setMode("edit");
  midEl.scrollTop = 0;
  syncDraftBar();
  loadHistory();
  loadLinks();
  renderPanel();
  flash(f ? "草稿：" + newTypeLabel(t) + " · 写在「" + f + "」下（有内容才入库）" : "草稿：" + newTypeLabel(t) + " · 写点内容再保存（空白不留痕）");
}
/* 所有「新建」入口共用这一处：先落盘上一条有内容的草稿，再按所选类型开新草稿 */
async function newBlankEntry(type) {
  const t = newTypeId(type);
  if (state.current && !state.current.id && draftHasContent()) { await flushDraft(); }
  startDraft("", t);
}

function openTplMenu() {
  const r = newBtn.getBoundingClientRect();
  tplMenuEl.hidden = false;
  tplMenuEl.style.top = Math.round(r.bottom + 6) + "px";
  tplMenuEl.style.left = Math.round(Math.max(8, r.left - 150)) + "px";
  renderTplMenu();
  if (!tplItems) { loadTemplates(); }
}
async function instantiate(item) {
  try {
    const res = await api("/api/templates/" + encodeURIComponent(item.name) + "/instantiate", { method: "POST", body: { title: item.title || "新条目" } });
    if (!res || !res.id) { throw new Error("后端没有返回 id"); }
    await loadList();
    await selectEntry(res.id);
    setMode("edit");
    flash("已按模板 " + item.name + " 新建");
  } catch (err) { flash("新建失败：" + err.message, true); }
}

async function loadLinks() {
  if (!pLinksEl) { return; }
  const token = ++linksSeq;
  const current = state.current;
  if (!current || !current.id) { state.uiLinks = null; clear(pLinksEl); pLinksEl.appendChild(el("span", { class: "none", text: "保存后才有引用关系" })); try { uiRenderInfo(); } catch (e) {} return; }
  try {
    const data = await api("/api/entry/" + encodeURIComponent(current.id) + "/links");
    if (token !== linksSeq) { return; }
    clear(pLinksEl);
    const back = (data && data.backlinks) || [];
    const out = (data && data.outgoing) || [];
    state.uiLinks = { back: back, out: out };
    pLinksEl.appendChild(el("div", { class: "none", text: "被引用（" + back.length + "）" }));
    if (!back.length) { pLinksEl.appendChild(el("span", { class: "none", text: "暂无" })); }
    back.forEach(function (b) {
      const row = el("div", { class: "link-row" }, [el("span", { class: "link-title", text: b.title || b.id }), el("span", { class: "link-ctx", text: (b.contexts && b.contexts[0]) || "" })]);
      row.addEventListener("click", function () { goEntry(b.id); });
      pLinksEl.appendChild(row);
    });
    pLinksEl.appendChild(el("div", { class: "none", text: "链接到（" + out.length + "）" }));
    out.forEach(function (o) {
      const row = el("div", { class: "link-row" }, [el("span", { class: "link-title", text: (o.title || o.id) + (o.exists ? "" : "（不存在）") })]);
      row.addEventListener("click", function () { if (o.exists) { goEntry(o.id); } else { flash("目标不存在", true); } });
      pLinksEl.appendChild(row);
    });
    try { uiRenderInfo(); } catch (e) {}
  } catch (err) {
    if (token !== linksSeq) { return; }
    clear(pLinksEl);
    pLinksEl.appendChild(el("span", { class: "none", text: "不可用：" + err.message }));
  }
}

/* ---------- P0：草稿 / 版本历史 / 回收站 / 标签系统 ---------- */
const DRAFT_PREFIX = "kb.draft.";
let confirmAction = null;
let confirmResolve = null;

function draftKey(id) { return DRAFT_PREFIX + id; }
function readDraft(id) {
  try {
    const raw = localStorage.getItem(draftKey(id));
    if (!raw) { return null; }
    const d = JSON.parse(raw);
    return d && typeof d.at === "number" ? d : null;
  } catch (err) { return null; }
}
function writeDraft(id, title, body, baseMtime, revision) {
  const base = baseMtime == null ? null : Number(baseMtime);
  try {
    localStorage.setItem(draftKey(id), JSON.stringify({
      title: title, body: body, at: Date.now(), revision,
      base_mtime: base != null && isFinite(base) ? Math.floor(base) : null
    }));
  } catch (err) { /* 隐私模式忽略 */ }
}
function dropDraft(id) {
  try { localStorage.removeItem(draftKey(id)); } catch (err) { /* 忽略 */ }
  syncDraftBar();
  if (state.mode === "edit") { updateEditHint(); }
}
function hhmm(ts) {
  const d = new Date(Number(ts) || 0);
  return pad2(d.getHours()) + ":" + pad2(d.getMinutes());
}
function fmtTs(ts) {
  const s = String(ts || "");
  return s.length === 15 ? s.slice(0, 4) + "-" + s.slice(4, 6) + "-" + s.slice(6, 8) + " " + s.slice(9, 11) + ":" + s.slice(11, 13) : s;
}
/* 每次输入同步落 localStorage（不再等 1200ms 防抖）：任何时刻刷新/关标签页都能恢复。
   v19：只有内容真的偏离「打开编辑时的基线」才写——进编辑不动键盘不留草稿。 */
function writeDraftNow(force) {
  const cur = state.current;
  if (!cur || state.mode !== "edit") { return false; }
  const base = state.editBase;
  const title = titleInputEl.value;
  const body = bodyInputEl.value;
  if (!force && base && title === base.title && body === base.body) { return false; }
  writeDraft(entryKey(cur), title, body, base ? base.mtime : null, state.editRevision);
  return true;
}
function scheduleDraft() {
  if (!writeDraftNow()) { return; }
  updateEditHint();
}
function entryMtime(id) {
  const hit = state.entries.filter(function (e) { return e.id === id; })[0];
  return hit && hit.mtime ? Number(hit.mtime) * 1000 : 0;
}
/* 服务器文件 mtime（秒）；列表没带就返回 null，调用方宁可不带 base_mtime 也不瞎猜 */
function entryMtimeSec(id) {
  if (!id) { return null; }
  const ms = entryMtime(id);
  return ms ? Math.floor(ms / 1000) : null;
}
/* 保存基线：优先当前条目自带的服务端 mtime，取不到才回落到列表里的那份 */
function currentMtimeSec(cur) {
  const c = cur || state.current;
  if (!c) { return null; }
  const m = Number(c.mtime);
  if (m > 0) { return Math.floor(m); }
  return entryMtimeSec(c.id);
}
function syncDraftBar() {
  if (!draftBarEl) { return; }
  const current = state.current;
  const draft = current && state.mode === "read" ? readDraft(entryKey(current)) : null;
  if (!draft) { draftBarEl.hidden = true; return; }
  const sameTitle = String(draft.title || "") === String(current.meta.title || "");
  const sameBody = String(draft.body || "") === String(current.body || "");
  const newer = !current.id || !entryMtime(current.id) || draft.at > entryMtime(current.id);
  if ((sameTitle && sameBody) || !newer) { draftBarEl.hidden = true; return; }
  let extra = "";
  if (draft.base_mtime != null && current.id) {
    const nowSec = entryMtimeSec(current.id);
    if (nowSec != null && Number(draft.base_mtime) !== nowSec) { extra = " · 服务器已更新，保存会冲突"; }
  }
  draftTextEl.textContent = "这条有未保存的草稿（" + hhmm(draft.at) + "）" + extra;
  draftBarEl.hidden = false;
}
function restoreDraft() {
  const current = state.current;
  const draft = current && readDraft(entryKey(current));
  if (!draft) { flash("没有可恢复的草稿", true); return; }
  /* 阅读态草稿条是用户显式点的「恢复」，不再走拦截弹层 */
  applyDraftToEditor(draft);
}
function discardDraft() {
  const current = state.current;
  if (!current) { return; }
  dropDraft(entryKey(current));
  if (draftBarEl) { draftBarEl.hidden = true; }
  flash("已丢弃草稿");
}

/* ---------- v19 FE-1：草稿拦截 / 双栏差异 / 保存冲突（三个入口同一个草稿对象） ---------- */
let draftPromptPending = null;   /* { key, draft } */
let conflictPending = null;      /* { id, title, body } */
let draftDiffApplyFn = null;
let draftDiffCloseFn = null;

/* 有草稿且与服务器版本不同才拦（内容一致 = 没有要恢复的东西） */
function pendingDraft(cur) {
  const d = liveDraft(cur);
  return d || null;
}
function draftTimeText(ts) {
  const d = new Date(Number(ts) || 0);
  return (d.getMonth() + 1) + "-" + d.getDate() + " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes());
}
function charCount(text) { return String(text == null ? "" : text).replace(/\s/g, "").length; }

function openDraftPrompt(cur, draft) {
  draftPromptPending = { key: entryKey(cur), draft: draft };
  const draftTitle = String(draft.title || "").trim();
  const parts = [
    "草稿保存于 " + draftTimeText(draft.at),
    "草稿 " + charCount(draft.body) + " 字 / 服务器当前 " + charCount(cur.body) + " 字"
  ];
  if (draftTitle && draftTitle !== String((cur.meta && cur.meta.title) || "")) {
    parts.push("标题也不同：" + draftTitle.slice(0, 20));
  }
  if (draft.base_mtime != null && cur.id) {
    const nowSec = entryMtimeSec(cur.id);
    if (nowSec != null && Number(draft.base_mtime) !== nowSec) { parts.push("服务器版本已变化"); }
  }
  draftNoteEl.textContent = parts.join(" · ");
  draftScrimEl.hidden = false;
  if (draftPromptRestoreEl) { draftPromptRestoreEl.focus(); }
}
function closeDraftPrompt() {
  draftPromptPending = null;
  draftScrimEl.hidden = true;
}
/* 把草稿灌进编辑器（进编辑 + 覆盖输入框 + 立即落盘保底） */
function applyDraftToEditor(draft) {
  const cur = state.current;
  if (!cur || !draft) { return; }
  if (state.mode !== "edit") { setMode("edit", { skipDraftGate: true }); }
  titleInputEl.value = draft.title || "";
  bodyInputEl.value = draft.body || "";
  state.editRevision = draft.revision ?? null;
  if (state.editBase) { state.editBase.mtime = draft.base_mtime ?? null; }
  state.dirty = true;
  autoGrowBody();
  updateEditHint();
  writeDraftNow(true);
  if (draftBarEl) { draftBarEl.hidden = true; }
}
function draftPromptRestore() {
  const p = draftPromptPending;
  const cur = state.current;
  if (!p || !cur) { closeDraftPrompt(); return; }
  const draft = p.draft;
  closeDraftPrompt();
  applyDraftToEditor(draft);
  flash("已恢复草稿（" + draftTimeText(draft.at) + "）");
}
function draftPromptDiff() {
  const p = draftPromptPending;
  const cur = state.current;
  if (!p || !cur) { closeDraftPrompt(); return; }
  const draft = p.draft;
  draftScrimEl.hidden = true;
  openDraftDiff(String(cur.body || ""), String(draft.body || ""), function () {
    draftPromptPending = null;
    applyDraftToEditor(draft);
  }, function () {
    if (draftPromptPending) { draftScrimEl.hidden = false; }
  });
}
function draftPromptDiscard() {
  const p = draftPromptPending;
  if (!p) { closeDraftPrompt(); return; }
  dropDraft(p.key);
  closeDraftPrompt();
  if (draftBarEl) { draftBarEl.hidden = true; }
  flash("已丢弃草稿");
}

/* --- 按行 LCS：逐行标注「仅左 / 仅右 / 相同」，不引外部库 --- */
function splitLines(text) { return String(text == null ? "" : text).replace(/\r\n?/g, "\n").split("\n"); }
function lineOps(leftText, rightText) {
  const a = splitLines(leftText), b = splitLines(rightText);
  const n = a.length, m = b.length;
  const ops = [];
  if (n * m > 500000) {
    /* 超长文档不做 O(n*m)：按位置对齐，保证按钮可用且不卡主线程 */
    const max = Math.max(n, m);
    for (let i = 0; i < max; i++) {
      const la = i < n ? a[i] : null, rb = i < m ? b[i] : null;
      if (la === rb) { ops.push({ op: "same", left: la, right: rb }); }
      else {
        if (la !== null) { ops.push({ op: "del", left: la, right: null }); }
        if (rb !== null) { ops.push({ op: "add", left: null, right: rb }); }
      }
    }
    return ops;
  }
  const W = m + 1;
  const dp = new Int32Array((n + 1) * W);
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      dp[i * W + j] = a[i] === b[j]
        ? dp[(i + 1) * W + j + 1] + 1
        : Math.max(dp[(i + 1) * W + j], dp[i * W + j + 1]);
    }
  }
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) { ops.push({ op: "same", left: a[i], right: b[j] }); i++; j++; }
    else if (dp[(i + 1) * W + j] >= dp[i * W + j + 1]) { ops.push({ op: "del", left: a[i], right: null }); i++; }
    else { ops.push({ op: "add", left: null, right: b[j] }); j++; }
  }
  while (i < n) { ops.push({ op: "del", left: a[i], right: null }); i++; }
  while (j < m) { ops.push({ op: "add", left: null, right: b[j] }); j++; }
  return ops;
}
function openDraftDiff(leftText, rightText, onApply, onClose) {
  const ops = lineOps(leftText, rightText);
  let changed = 0;
  clear(draftDiffBodyEl);
  ops.forEach(function (o) {
    if (o.op !== "same") { changed++; }
    const leftCls = o.op === "del" ? "dd-del" : (o.op === "add" ? "dd-blank" : "dd-same");
    const rightCls = o.op === "add" ? "dd-add" : (o.op === "del" ? "dd-blank" : "dd-same");
    draftDiffBodyEl.appendChild(el("div", { class: "dd-cell " + leftCls, text: o.op === "add" ? "" : o.left }));
    draftDiffBodyEl.appendChild(el("div", { class: "dd-cell " + rightCls, text: o.op === "del" ? "" : o.right }));
  });
  draftDiffStatsEl.textContent = "差异 " + changed + " 行";
  draftDiffApplyFn = onApply || null;
  draftDiffCloseFn = onClose || null;
  draftDiffScrimEl.hidden = false;
  if (draftDiffApplyEl) { draftDiffApplyEl.focus(); }
  draftDiffBodyEl.scrollTop = 0;
}
function closeDraftDiff(notify) {
  draftDiffScrimEl.hidden = true;
  const fn = draftDiffCloseFn;
  draftDiffApplyFn = null;
  draftDiffCloseFn = null;
  if (notify !== false && fn) { fn(); }
}
function draftDiffApply() {
  const fn = draftDiffApplyFn;
  closeDraftDiff(false);
  if (fn) { fn(); }
}

/* --- 保存冲突（409）：覆盖 / 另存为副本 / 比较；三条分支都不删草稿 --- */
function openConflict(payload) {
  const cur = state.current;
  if (!cur || !cur.id) { return; }
  conflictPending = {
    id: cur.id,
    revision: payload?.server_revision,
    title: String(titleInputEl.value || "").trim() || String((cur.meta && cur.meta.title) || ""),
    body: String(bodyInputEl.value || "")
  };
  const sm = payload && payload.server_mtime;
  /* 服务端回的错误原文（如「条目已被外部修改」）直接带进弹层，别让用户去猜 */
  const reason = String((payload && (payload.error || payload.detail)) || "").trim();
  let note = (reason ? reason + "。" : "") + "服务器上的这个文件已经变了（别处保存过）。你的修改还在草稿里，不会丢。";
  if (sm != null && isFinite(Number(sm))) { note += " 服务器 mtime：" + Math.floor(Number(sm)) + "。"; }
  conflictNoteEl.textContent = note;
  conflictScrimEl.hidden = false;
  if (conflictOverwriteEl) { conflictOverwriteEl.focus(); }
}
function closeConflict() {
  conflictPending = null;
  conflictScrimEl.hidden = true;
}
async function conflictOverwrite() {
  const p = conflictPending;
  const cur = state.current;
  if (!p || !cur || cur.id !== p.id) { closeConflict(); return; }
  conflictOverwriteEl.disabled = true;
  try {
    const saved = await api("/api/entry/" + encodeURIComponent(p.id), {
      method: "PUT", body: { meta: { title: p.title }, body: p.body, revision: p.revision ?? null }
    });
    cur.meta.title = p.title;
    cur.body = p.body;
    cur.revision = saved.revision;
    if (state.current !== cur || state.mode !== "edit") {
      if (conflictPending === p) { closeConflict(); }
      return;
    }
    state.editRevision = saved.revision;
    state.editBase = { title: p.title, body: p.body, mtime: null };
    if (titleInputEl.value.trim() !== p.title || bodyInputEl.value !== p.body) {
      writeDraftNow(true);
      closeConflict();
      flash("已保存冲突弹窗中的版本，后续输入仍在草稿中");
      return;
    }
    dropDraft(cur.id);
    state.dirty = false;
    closeConflict();
    setMode("read");
    renderPanel();
    flash("已覆盖保存");
    try {
      if (await refreshCurrentEntry() && state.mode === "read") { renderRead(); renderPanel(); }
    } catch (_) { /* 正文已经保存 */ }
    await loadList();
    loadChain();
    loadFolders();
    syncDraftBar();
  } catch (err) {
    if (err.status === 409) {
      if (state.current === cur && state.mode === "edit") { openConflict(err.payload); }
    } else { flash("覆盖保存失败：" + err.message, true); }
  } finally {
    conflictOverwriteEl.disabled = false;
  }
}
/* 服务端当前只有 POST /api/entry；v19 约定 POST /api/entries，先按新契约发，405/404 回退 */
async function createEntryCompat(payload) {
  try {
    return await api("/api/entries", { method: "POST", body: payload });
  } catch (err) {
    if (err && (err.status === 405 || err.status === 404)) {
      return await api("/api/entry", { method: "POST", body: payload });
    }
    throw err;
  }
}
async function conflictCopy() {
  const p = conflictPending;
  const cur = state.current;
  if (!p) { return; }
  const meta = cur.meta || {};
  const title = (p.title || meta.title || "未命名笔记") + "（副本）";
  const payload = { type: meta.type || "scratch", title: title, body: p.body };
  const folder = normFolder(meta.folder);
  if (folder) { payload.folder = folder; }
  const postMeta = {};
  if (meta.status) { postMeta.status = meta.status; }
  if (Object.keys(postMeta).length) { payload.meta = postMeta; }
  conflictCopyEl.disabled = true;
  try {
    const res = await createEntryCompat(payload);
    const newId = res && (res.id || (res.entry && res.entry.id));
    if (!newId) { throw new ApiError("后端没有返回 id", 502, res); }
    closeConflict();
    flash("已另存为副本：" + title);
    await loadList();
    loadFolders();
    syncDraftBar();
  } catch (err) {
    flash("另存为副本失败：" + (err && err.message ? err.message : "未知错误"), true);
  } finally {
    conflictCopyEl.disabled = false;
  }
}
async function conflictDiff() {
  const p = conflictPending;
  const cur = state.current;
  if (!p || !cur) { closeConflict(); return; }
  let serverBody = String(cur.body || "");
  try {
    const fresh = await api("/api/entry/" + encodeURIComponent(p.id));
    if (fresh && typeof fresh.body === "string") { serverBody = fresh.body; }
  } catch (err) { /* 拿不到服务器版就用打开时那份，差异仍然可读 */ }
  conflictScrimEl.hidden = true;
  openDraftDiff(serverBody, p.body, function () {
    titleInputEl.value = p.title;
    bodyInputEl.value = p.body;
    state.dirty = true;
    autoGrowBody();
    updateEditHint();
    writeDraftNow(true);
  }, function () {
    if (conflictPending) { conflictScrimEl.hidden = false; }
  });
}

/* ---------- P0 未保存守卫：Esc / 切笔记 / 删除 / 刷新 都不许静默丢内容 ---------- */
const GUARD_NOTE = {
  esc: "退出编辑会丢掉刚才的输入。",
  switch: "切换笔记会丢掉刚才的输入。",
  delete: "删除这条笔记会连带丢掉刚才的输入。",
  unload: "刷新或关标签页会丢掉刚才的输入。",
  route: "离开编辑去别的视图会丢掉刚才的输入。"
};
let guardPending = null;

/* 编辑态下「输入」和「已保存内容」不一致，是唯一可信的脏判据 */
function hasUnsaved() {
  const cur = state.current;
  if (!cur || state.mode !== "edit") { return false; }
  const title = titleInputEl ? titleInputEl.value : "";
  const body = bodyInputEl ? String(bodyInputEl.value || "") : "";
  if (title !== String((cur.meta && cur.meta.title) || "")) { return true; }
  return body !== editorText(cur.body);
}

function askDirty(reason) {
  return new Promise(function (resolve) {
    guardPending = resolve;
    if (guardNoteEl) { guardNoteEl.textContent = GUARD_NOTE[reason] || GUARD_NOTE.esc; }
    guardScrimEl.hidden = false;
    if (guardSaveEl) { guardSaveEl.focus(); }
  });
}

function resolveGuard(choice) {
  if (!guardPending) { return; }
  const done = guardPending;
  guardPending = null;
  guardScrimEl.hidden = true;
  done(choice);
}

/* 放弃修改：清草稿 + 输入回滚到已保存内容（只有用户显式选了才走到这里） */
function discardEditorChanges() {
  const cur = state.current;
  if (!cur) { return; }
  dropDraft(entryKey(cur));
  if (titleInputEl) { titleInputEl.value = (cur.meta && cur.meta.title) || ""; }
  if (bodyInputEl) { bodyInputEl.value = cur.body || ""; }
  state.dirty = false;
  if (state.mode === "edit") { autoGrowBody(); updateEditHint(); }
}

/* 守卫：true = 允许离开；false = 留在编辑态（选「取消」不产生任何副作用） */
async function guardDirty(reason, opts) {
  /* implicit：调用方已经问过（删除确认框已写明会一并丢弃），不再二次弹框 */
  if (opts && opts.implicit) { discardEditorChanges(); return true; }
  if (!hasUnsaved()) { return true; }
  if (guardPending) { return false; }
  const choice = await askDirty(reason);
  if (choice === "cancel") { return false; }
  if (choice === "save") { return await saveEntry(); }
  discardEditorChanges();
  return true;
}

/* 版本历史 */
let historySeq = 0;
async function loadHistory() {
  if (!pHistoryEl) { return; }
  if (state.current && !state.current.id) {
    clear(pHistoryEl);
    pHistoryEl.appendChild(el("span", { class: "none", text: "保存后才有版本历史" }));
    return;
  }
  const token = ++historySeq;
  const current = state.current;
  if (!current) { clear(pHistoryEl); pHistoryEl.appendChild(el("span", { class: "none", text: "—" })); return; }
  try {
    const data = await api("/api/entry/" + encodeURIComponent(current.id) + "/history");
    if (token !== historySeq) { return; }
    clear(pHistoryEl);
    const items = (data && data.items) || [];
    if (!items.length) { pHistoryEl.appendChild(el("span", { class: "none", text: "还没有历史版本" })); return; }
    items.forEach(function (it, idx) {
      const older = idx + 1 < items.length ? items[idx + 1].ts : "";   /* 历史是新→旧，下一项就是上一版 */
      const row = el("div", { class: "hist-row" }, [
        el("span", { class: "hist-ts", text: fmtTs(it.ts) }),
        el("span", { class: "hist-meta", text: (Number(it.chars) || 0) + " 字" }),
        el("button", { class: "btn-mini", type: "button", text: "查看", onclick: function () { openHistoryPreview(it); } })
      ]);
      if (older) {
        const diffBtn = el("button", { class: "btn-mini hist-diff", type: "button", text: "对比" });
        diffBtn.addEventListener("click", function () { openDiff(older, it.ts); });
        row.appendChild(diffBtn);
      }
      pHistoryEl.appendChild(row);
    });
  } catch (err) {
    if (token !== historySeq) { return; }
    clear(pHistoryEl);
    pHistoryEl.appendChild(el("span", { class: "none", text: "历史不可用：" + err.message }));
  }
}
async function openHistoryPreview(item) {
  const current = state.current;
  if (!current) { return; }
  openModal("历史版本 " + fmtTs(item.ts), [el("p", { class: "none", text: "加载中…" })], []);
  try {
    const data = await api("/api/entry/" + encodeURIComponent(current.id) + "/history/" + encodeURIComponent(item.ts));
    const wrap = el("div", { class: "body" });
    wrap.innerHTML = renderMd((data && data.body) || "");
    openModal("历史版本 " + fmtTs(item.ts), [wrap], [
      el("button", { class: "btn-mini", type: "button", text: "取消", onclick: closeModal }),
      el("button", { class: "btn", type: "button", text: "恢复这一版", onclick: function () { askRevert(item.ts); } })
    ]);
  } catch (err) {
    openModal("历史版本", [el("p", { class: "none", text: "读取失败：" + err.message })], [el("button", { class: "btn-mini", type: "button", text: "关闭", onclick: closeModal })]);
  }
}
function askRevert(ts) {
  closeModal();
  confirmTitleEl.textContent = "恢复到 " + fmtTs(ts) + " 的版本？";
  confirmOkEl.textContent = "恢复";
  setConfirmOkMode(false);
  confirmAction = function () { doRevert(ts); };
  confirmScrimEl.hidden = false;
  confirmOkEl.focus();
}
async function doRevert(ts) {
  const current = state.current;
  if (!current || !ts) { return; }
  try {
    await api("/api/entry/" + encodeURIComponent(current.id) + "/revert", { method: "POST", body: { ts: ts } });
    await selectEntry(current.id);
    flash("已恢复到 " + fmtTs(ts).slice(11) + " 的版本");
    loadHistory();
  } catch (err) { flash("恢复失败：" + err.message, true); }
}

/* 回收站（U-20：每条露出原文件夹/删除日期，单条彻底删除 + 清空，均二次确认） */
function trashSubText(it) {
  const folder = String((it && it.folder) || "").trim() || "未分类";
  let date = String((it && (it.deleted_on || it.deleted_at)) || "").trim();
  if (/^\d{4}-\d{2}-\d{2}/.test(date)) { date = date.slice(0, 10); }
  if (!date) { date = "—"; }
  return folder + " · " + date;
}
function trashPurgeFailed(failed) {
  return (failed || []).map(function (f) { return (f && (f.error || f.path)) || String(f); }).join("；");
}
async function openTrash() {
  openModal("回收站", [], [el("button", { class: "btn-mini", type: "button", text: "关闭", onclick: closeModal })]);
  await loadTrash();
}
async function loadTrash() {
  clear(modalBodyEl);
  modalBodyEl.appendChild(el("p", { class: "none", text: "加载中…" }));
  let items;
  try {
    const data = await api("/api/trash");
    items = (data && data.items) || [];
  } catch (err) {
    clear(modalBodyEl);
    modalBodyEl.appendChild(el("p", { class: "none", text: "回收站不可用：" + err.message }));
    return;
  }
  renderTrash(items);
}
function renderTrash(items) {
  clear(modalBodyEl);
  if (!items.length) { modalBodyEl.appendChild(el("p", { class: "none", text: "回收站是空的" })); return; }
  modalBodyEl.appendChild(el("div", { class: "trash-head" }, [
    el("span", { class: "trash-meta", text: "共 " + items.length + " 条" }),
    el("button", { class: "btn-mini btn-danger", type: "button", text: "清空回收站", onclick: function () { purgeAllTrash(items.length); } })
  ]));
  items.forEach(function (it) {
    const row = el("div", { class: "trash-row" }, [
      el("div", { class: "trash-main" }, [
        el("span", { class: "trash-title", text: it.title || it.id || it.path }),
        el("span", { class: "trash-sub", text: trashSubText(it) })
      ]),
      el("button", { class: "btn-mini", type: "button", text: "恢复", onclick: function () { restoreTrash(it.path, row); } }),
      el("button", { class: "btn-mini btn-danger", type: "button", text: "彻底删除", onclick: function () { purgeTrash(it, row); } })
    ]);
    modalBodyEl.appendChild(row);
  });
}
async function restoreTrash(path, row) {
  try {
    await api("/api/trash/restore", { method: "POST", body: { path: path } });
    if (row && row.parentNode) { row.parentNode.removeChild(row); }
    flash("已恢复");
    loadList();
    loadTrash();
  } catch (err) { flash("恢复失败：" + err.message, true); }
}
async function purgeTrash(it, row) {
  const name = it.title || it.id || it.path;
  const ok = await askConfirm({
    title: "彻底删除《" + name + "》？",
    lines: ["这条笔记会从磁盘删除，无法恢复（不会留在回收站）。", "文件：" + it.path],
    ok: "彻底删除",
    danger: true
  });
  if (!ok) { return; }
  try {
    const res = await api("/api/trash/purge", { method: "POST", body: { path: it.path } });
    const removed = Number(res && res.removed) || 0;
    const failed = (res && res.failed) || [];
    if (removed < 1) { flash("彻底删除失败：" + (failed.length ? trashPurgeFailed(failed) : "服务器未删除任何文件"), true); return; }
    flash("已彻底删除 " + removed + " 条");
    await loadTrash();
    loadList();
  } catch (err) { flash("彻底删除失败：" + err.message, true); }
}
async function purgeAllTrash(count) {
  const n = Number(count) || 0;
  const ok = await askConfirm({
    title: "清空回收站？",
    lines: ["将彻底删除回收站里的 " + n + " 条笔记，删除后无法恢复。", "此操作不可撤销。"],
    ok: "清空回收站",
    danger: true
  });
  if (!ok) { return; }
  try {
    const res = await api("/api/trash/purge", { method: "POST", body: { all: true } });
    const removed = Number(res && res.removed) || 0;
    const failed = (res && res.failed) || [];
    if (failed.length) { flash("已清空 " + removed + " 条，失败 " + failed.length + " 条：" + trashPurgeFailed(failed), true); }
    else { flash("已清空回收站，共删除 " + removed + " 条"); }
    await loadTrash();
    loadList();
  } catch (err) { flash("清空失败：" + err.message, true); }
}

/* 通用浮层 */
async function openTagManager() {
  try {
    const data = await api("/api/tags");
    const source = el("select", { required: true });
    source.appendChild(el("option", { value: "", text: "选择原标签" }));
    (data.items || []).forEach(function (item) {
      source.appendChild(el("option", { value: item.name, text: item.name + "（" + item.count + " 篇" + (item.active === false ? " · 已停用" : "") + "）" }));
    });
    const target = el("input", { required: true, maxlength: 80, autocomplete: "off" });
    const status = el("p", { role: "status", text: "停用标签只会从“标签生成组件”候选中隐藏，不会删除已有笔记标签。" });
    const toggle = el("button", { class: "btn-mini", type: "button", disabled: true, text: "停用标签" });
    function syncTagToggle() {
      const item = (data.items || []).filter(function (row) { return row.name === source.value; })[0];
      toggle.disabled = !item;
      toggle.textContent = item && item.active === false ? "重新启用标签" : "停用标签";
      if (item) { status.textContent = item.count + " 篇笔记使用此标签。停用只会将其从新建组件的标签候选中隐藏，不会删除已有标签。"; }
    }
    source.addEventListener("change", syncTagToggle);
    toggle.addEventListener("click", async function () {
      const item = (data.items || []).filter(function (row) { return row.name === source.value; })[0];
      if (!item) { return; }
      toggle.disabled = true;
      try {
        await api("/api/tags", { method: "PATCH", body: { name: item.name, active: item.active === false } });
        closeModal();
        flash(item.active === false ? "标签已重新启用" : "标签已停用");
        openTagManager();
      } catch (err) { status.textContent = err.message; toggle.disabled = false; }
    });
    const form = el("form", { id: "tag-manager-form", class: "runbook-review-form" }, [
      el("label", { class: "fld" }, [el("span", { text: "原标签" }), source]),
      el("label", { class: "fld" }, [el("span", { text: "目标标签" }), target]), status
    ]);
    const save = el("button", { class: "btn", type: "submit", form: form.id, text: "重命名或合并" });
    form.addEventListener("submit", async function (ev) {
      ev.preventDefault();
      save.disabled = true;
      try {
        const result = await api("/api/tags", { method: "PUT", body: { from: source.value, to: target.value } });
        auditData = null;
        if (state.current?.id && state.mode === "read") {
          const before = state.current;
          const fresh = await api("/api/entry/" + encodeURIComponent(before.id));
          if (state.current === before && state.mode === "read") {
            state.current = fresh;
            renderRead();
            renderPanel();
          }
        }
        const failed = result.failed || [];
        if (failed.length) {
          status.textContent = "已更新 " + result.updated + " 篇，失败的笔记：" + failed.join("、");
        } else if (result.state_error) {
          status.textContent = "标签笔记已更新，但停用状态迁移失败：" + result.state_error + "。请重新打开标签管理并检查目标标签状态。";
        } else {
          closeModal();
          flash("已更新 " + result.updated + " 篇笔记的标签");
        }
        loadList();
      } catch (err) { status.textContent = err.message; }
      finally { save.disabled = false; }
    });
    openModal("标签管理", [form], [
      el("button", { class: "btn-mini", type: "button", text: "关闭", onclick: closeModal }), toggle, save
    ]);
  } catch (err) { flash("标签加载失败：" + err.message, true); }
}

const GRAPH_RELATION_LABELS = {
  outgoing: "当前知识链接到", backlink: "引用当前知识", system: "同一组件", tag: "共享标签"
};
const ACTIVITY_LABELS = {
  created: "新建知识", updated: "更新知识", deleted: "移入回收站", restored: "恢复知识",
  purged: "彻底删除", reverted: "恢复历史版本", runbook_reviewed: "复核 Runbook",
  tag_renamed: "合并或重命名标签", tag_toggled: "启用或停用标签", component_generated: "从标签生成组件"
};

async function openEntryGraph() {
  const current = state.current;
  if (!current || !current.id) { flash("请先保存知识，再查看关系图", true); return; }
  openModal("知识关系图", [el("p", { class: "none", text: "正在整理关联知识…" })], [
    el("button", { class: "btn-mini", type: "button", text: "关闭", onclick: closeModal })
  ]);
  try {
    const data = await api("/api/entry/" + encodeURIComponent(current.id) + "/graph");
    if (state.current !== current || modalEl.hidden) { return; }
    const nodes = new Map((data.nodes || []).map(function (node) { return [node.id, node]; }));
    const center = nodes.get(data.center) || { id: current.id, title: current.meta.title || current.id, type: current.meta.type };
    const groups = { outgoing: [], backlink: [], system: [], tag: [] };
    (data.edges || []).forEach(function (edge) {
      const key = edge.kind;
      if (groups[key] && nodes.has(edge.to)) { groups[key].push(nodes.get(edge.to)); }
    });
    clear(modalBodyEl);
    const layout = el("div", { class: "kg-layout" });
    layout.appendChild(el("div", { class: "kg-center" }, [
      el("span", { class: "kg-kicker", text: "当前知识" }),
      el("strong", { text: center.title || center.id }),
      el("small", { text: [TYPE_LABEL[center.type] || center.type || "知识", center.id].filter(Boolean).join(" · ") })
    ]));
    Object.keys(groups).forEach(function (kind) {
      const unique = Array.from(new Map(groups[kind].map(function (node) { return [node.id, node]; })).values());
      const section = el("section", { class: "kg-group" });
      section.appendChild(el("div", { class: "kg-group-title" }, [
        el("strong", { text: GRAPH_RELATION_LABELS[kind] }),
        el("span", { text: String(unique.length) })
      ]));
      if (!unique.length) { section.appendChild(el("p", { class: "kg-empty", text: "暂无关联" })); }
      unique.forEach(function (node) {
        const item = el("button", { class: "kg-node", type: "button" }, [
          el("span", { class: "kg-node-type", text: TYPE_LABEL[node.type] || node.type || "知识" }),
          el("strong", { text: node.title || node.id }),
          el("small", { text: node.id })
        ]);
        item.addEventListener("click", function () { closeModal(); goEntry(node.id); });
        section.appendChild(item);
      });
      layout.appendChild(section);
    });
    modalBodyEl.appendChild(layout);
    if (data.truncated || data.degraded) {
      modalBodyEl.appendChild(el("p", { class: "kg-note", text: "关系结果已限制展示范围或部分条目无法解析；可通过标签、组件和正文链接继续查找。" }));
    }
  } catch (err) {
    clear(modalBodyEl);
    modalBodyEl.appendChild(el("p", { class: "none", text: "关系图加载失败：" + ((err && err.message) || "请求失败") }));
  }
}

async function openActivityLog() {
  openModal("个人操作记录", [el("p", { class: "none", text: "正在读取操作记录…" })], [
    el("button", { class: "btn-mini", type: "button", text: "关闭", onclick: closeModal })
  ]);
  try {
    const data = await api("/api/activity?limit=100");
    if (modalEl.hidden) { return; }
    clear(modalBodyEl);
    const rows = data.items || [];
    if (!rows.length) {
      modalBodyEl.appendChild(el("p", { class: "none", text: "还没有记录。新建、修改、删除、恢复和 Runbook 复核会在这里留下记录。" }));
      return;
    }
    const list = el("ol", { class: "activity-list" });
    rows.forEach(function (row) {
      const content = el("div", { class: "activity-main" }, [
        el("strong", { text: ACTIVITY_LABELS[row.action] || row.action || "操作" }),
        el("span", { text: [row.title, row.detail].filter(Boolean).join(" · ") || row.id || "知识库" }),
        el("time", { text: String(row.at || "").replace("T", " ").replace("+00:00", " UTC") })
      ]);
      const li = el("li", { class: "activity-item" }, [content]);
      if (row.id) {
        li.classList.add("is-link");
        li.title = "打开对应知识";
        li.addEventListener("click", function () { closeModal(); goEntry(row.id); });
      }
      list.appendChild(li);
    });
    modalBodyEl.appendChild(list);
    modalBodyEl.appendChild(el("p", { class: "kg-note", text: "记录仅包含时间、操作类型和知识标题等元数据，不保存正文或 AI 对话内容。" }));
  } catch (err) {
    clear(modalBodyEl);
    modalBodyEl.appendChild(el("p", { class: "none", text: "操作记录加载失败：" + ((err && err.message) || "请求失败") }));
  }
}

function openModal(title, nodes, footNodes) {
  modalTitleEl.textContent = title;
  clear(modalBodyEl);
  (nodes || []).forEach(function (n) { modalBodyEl.appendChild(n); });
  clear(modalFootEl);
  (footNodes || []).forEach(function (n) { modalFootEl.appendChild(n); });
  modalEl.hidden = false;
  modalScrimEl.hidden = false;
}
function closeModal() {
  modalEl.hidden = true;
  modalScrimEl.hidden = true;
  modalEl.classList.remove("diff");
}

/* 标签 / 系统 chips 编辑 */
function applyMetaList(field, values) {
  const current = state.current;
  if (!current) { return; }
  const before = Object.assign({}, current.meta);
  const next = Object.assign({}, current.meta);
  next[field] = values;
  current.meta = next;
  renderPanel();
  updateEntryMetadata(current, { meta: { [field]: values } })
    .then(function () { loadList(); flash("已更新" + (field === "tags" ? "标签" : "系统")); })
    .catch(function (err) {
      if (state.current && state.current.id === current.id) { state.current.meta = before; renderPanel(); }
      flash("更新失败，已回滚：" + err.message, true);
    });
}
function propChips(label, field, items) {
  const line = el("div", { class: "kv-line" });
  line.appendChild(el("b", { text: label }));
  const box = el("span", { class: "chips-edit" });
  const input = el("input", { class: "chip-input", type: "text", placeholder: "回车添加" });
  function paint(values) {
    Array.prototype.slice.call(box.querySelectorAll(".chip-edit")).forEach(function (n) { n.remove(); });
    values.forEach(function (v) {
      const chip = el("span", { class: "chip-edit" });
      chip.appendChild(el("span", { text: v }));
      const x = el("button", { class: "chip-x", type: "button", text: "×", title: "删除 " + v });
      x.addEventListener("click", function () {
        applyMetaList(field, values.filter(function (k) { return k !== v; }));
      });
      chip.appendChild(x);
      box.insertBefore(chip, input);
    });
  }
  box.appendChild(input);
  paint(items);
  input.addEventListener("keydown", function (ev) {
    if (ev.key !== "Enter") { return; }
    ev.preventDefault();
    const v = input.value.trim();
    if (!v) { return; }
    input.value = "";
    if (items.indexOf(v) >= 0) { return; }
    applyMetaList(field, items.concat([v]));
  });
  line.appendChild(box);
  return line;
}

/* ---------- AI：摘要（ⓘ 抽屉）+ 问答（✦ 浮层） ---------- */
const ai = { enabled: false, used: 0, limit: 200, summary: null, busy: false, askBusy: false, askData: null, prev: null, thread: [], pendingQ: "", tocWas: true,
  showOptions: false,
  disabled: false, toggleNote: "",
  opts: { level: "standard", view: "tech" },
};
/* v19 FE-3：会话落在服务端（<KB_STATE_DIR>/ai-sessions/<sid>.json），前端只记住 session_id */
const AI_SID_KEY = "kb.ai.session_id";
function aiSessionId() {
  try { return localStorage.getItem(AI_SID_KEY) || ""; } catch (err) { return ""; }
}
function aiSessionStore(sid) {
  try {
    if (sid) { localStorage.setItem(AI_SID_KEY, String(sid)); }
    else { localStorage.removeItem(AI_SID_KEY); }
  } catch (err) { /* 隐私模式下不可写：退化成仅本页内存 */ }
}
function aiAskBody(q, mode, sid = aiSessionId()) {
  const body = { q: q };
  if (mode) { body.mode = mode; }
  if (sid) { body.session_id = sid; }
  return body;
}
function aiRememberSession(data) {
  if (data && data.session_id) { aiSessionStore(data.session_id); }
}
const AI_CITE_STATUS = {
  current: "匹配原版本", changed: "来源已更新", missing: "来源已删除",
  unknown: "无法核验版本", checking: "正在核验"
};
const aiCiteChecks = [];

async function fetchCitationVersions(ids) {
  const data = await api("/api/ai/citation-versions", {
    method: "POST", body: { ids }, timeoutMs: FIRST_LOAD_TIMEOUT_MS
  });
  return new Map((data?.items || []).map(item => [item.id, item]));
}
function citationStatus(cite, source) {
  if (source?.state === "missing") { return "missing"; }
  if (source?.state !== "present" || !source.version || !cite.version) { return "unknown"; }
  return cite.version === source.version ? "current" : "changed";
}
async function refreshCitationLabels() {
  const checks = aiCiteChecks.splice(0);
  const ids = [...new Set(checks.map(check => check.cite.id))];
  try {
    const versions = new Map();
    for (let start = 0; start < ids.length; start += 100) {
      const batch = await fetchCitationVersions(ids.slice(start, start + 100));
      batch.forEach((item, id) => versions.set(id, item));
    }
    checks.forEach(({cite, paint}) => paint(citationStatus(cite, versions.get(cite.id))));
  } catch (_) {
    checks.forEach(({paint}) => paint("unknown"));
  }
}
function aiVersionedCite(cite, className, detail = "") {
  const title = String(cite.title || cite.id);
  const version = String(cite.version || "").slice(0, 8);
  const label = title + (version ? " v" + version : "");
  const chip = el("button", { class: className, type: "button" });
  const paint = function (status) {
    const reason = AI_CITE_STATUS[status];
    if (detail) {
      chip.replaceChildren(el("span", { class: "t", text: label }),
        el("span", { class: "m", text: detail + " · " + reason }));
    } else {
      chip.textContent = label + " · " + reason;
    }
    chip.dataset.citeStatus = status;
    chip.title = reason + (status === "changed" ? "，点击打开当前笔记" : "");
  };
  paint("checking");
  if (!aiCiteChecks.length) { queueMicrotask(refreshCitationLabels); }
  aiCiteChecks.push({cite, paint});
  chip.addEventListener("click", async function () {
    chip.disabled = true;
    try {
      const versions = await fetchCitationVersions([cite.id]);
      if (!chip.isConnected) { return; }
      const status = citationStatus(cite, versions.get(cite.id));
      paint(status);
      if (status === "missing") { uiToast("来源已删除", title); return; }
      if (!(await aiOpenCite(cite.id))) { return; }
      if (status === "changed") { uiToast("已打开当前笔记", "引用版本 v" + version + " 已更新"); }
      if (status === "unknown") { uiToast("已打开当前笔记", "无法核验历史引用版本"); }
    } catch (_) {
      paint("unknown");
      uiToast("暂时无法核验引用", "请重试");
    } finally {
      chip.disabled = false;
    }
  });
  return chip;
}
function aiCiteRowEl(cites) {
  const list = (cites || []).filter(cite => typeof cite?.id === "string" && cite.id);
  if (!list.length) { return null; }
  const row = el("div", { class: "w1-cite-row" });
  row.appendChild(el("span", { class: "w1-cites-k", text: "引用" }));
  list.forEach(cite => row.appendChild(aiVersionedCite(cite, "w1-cite")));
  return row;
}
function aiOpenCite(id) {
  if (wbkIsOpen()) { wbkClose(true); }
  return goEntry(id);
}
function aiErrText(err) {
  if (!err) { return "调用失败"; }
  if (err.status === 503) { return ((err.payload || {}).error === "AI 已关闭") ? "AI 已关闭" : "AI 未配置"; }
  if (err.status === 429) { return "今日额度已用完"; }
  if (err.status === 502) { return "模型调用失败，稍后再试"; }
  return "调用失败：" + err.message;
}
function aiCiteChip(cite) {
  /* 后端 summarize 的 cites 是字符串数组，ask 的是 {id, seq}，两种都要吃 */
  if (typeof cite?.id === "string" && cite.id) { return aiVersionedCite(cite, "cite"); }
  const id = typeof cite === "string" ? cite : (cite && cite.id);
  const seq = (cite && typeof cite === "object") ? cite.seq : null;
  const hit = state.entries.filter(function (e) { return e.id === id; })[0];
  const label = "[" + ((hit && hit.title) || id || "未知") + (seq ? "#" + seq : "") + "]";
  const chip = el("button", { class: "cite", type: "button", text: label, title: label });
  chip.addEventListener("click", function () { goEntry(id); });
  return chip;
}
async function goEntry(id) {
  if (!id) { return; }
  closeAsk();
  return selectEntry(id);
}
function updateAiSwitch() {
  const sw = $("ai-switch");
  if (!sw) { return; }
  sw.textContent = ai.disabled ? "AI 关" : "AI 开";
  sw.classList.toggle("pill-ok", ai.disabled);
  sw.title = ai.disabled ? "AI 外发已关闭（点此打开）" : "AI 外发已开启（点此关闭）";
}
async function toggleAi() {
  const next = !!ai.disabled;
  try {
    await api("/api/admin/ai-enabled", { method: "POST", body: { enabled: next } });
    ai.toggleNote = "";
  } catch (err) {
    ai.toggleNote = (err && err.status === 404)
      ? "服务端没有开关接口，请手动改 /var/lib/kb/ai.disabled"
      : "开关失败：" + ((err && err.message) || err);
  }
  await loadAiStatus();
}
function aiOnOffRow() {
  const row = el("div", { class: "ai-actions" });
  row.appendChild(el("button", {
    class: "btn ai-switch", type: "button",
    text: ai.disabled ? "打开 AI 外发" : "关闭 AI 外发",
    onclick: function () { toggleAi(); },
  }));
  row.appendChild(el("span", { class: "ai-note", text: ai.disabled ? "外发已关闭" : "外发已开启" }));
  return row;
}
function aiEgressLine(data) {
  if (!data || typeof data.sent_chars !== "number") { return null; }
  const redacted = Number(data.redacted) || 0;
  return el("p", {
    class: "ai-note",
    text: "本次发送 " + data.sent_chars + " 字给外部模型" + (redacted ? "（脱敏 " + redacted + " 处）" : ""),
  });
}
function renderAiBlock() {
  if (!aiBodyEl) { return; }
  clear(aiBodyEl);
  if (aiBadgeEl) { aiBadgeEl.hidden = !(ai.summary && ai.summary.cached); }
  aiBodyEl.appendChild(aiOnOffRow());
  if (ai.toggleNote) { aiBodyEl.appendChild(el("p", { class: "ai-note", text: ai.toggleNote })); }
  if (ai.disabled) {
    aiBodyEl.appendChild(el("p", { class: "ai-note", text: "AI 外发已关闭：关闭期间不会把任何正文发往外部模型" }));
    return;
  }
  if (!ai.enabled) { aiBodyEl.appendChild(el("p", { class: "ai-note", text: "AI 未配置" })); return; }
  if (ai.busy) { aiBodyEl.appendChild(el("p", { class: "ai-note", text: "生成中…" })); return; }
  if (ai.showOptions) { renderAiOptions(); return; }
  const data = ai.summary;
  if (!data) {
    aiBodyEl.appendChild(el("button", { class: "btn ai-go", type: "button", text: "生成摘要", onclick: function () { runSummarize(); } }));
    return;
  }
  if (data.error) {
    aiBodyEl.appendChild(el("p", { class: "ai-note err", text: data.error }));
    const opts = el("div", { class: "ai-actions" });
  opts.appendChild(el("button", {
    class: "btn ai-again", type: "button", text: "重新生成",
    onclick: function () { ai.showOptions = true; renderAiBlock(); }
  }));
  aiBodyEl.appendChild(opts);
    return;
  }
  if (data.tldr && data.tldr.length) {
    const ul = el("ul", { class: "ai-tldr" });
    data.tldr.slice(0, 3).forEach(function (t) { ul.appendChild(el("li", { text: t })); });
    aiBodyEl.appendChild(ul);
  }
  if (data.keywords && data.keywords.length) {
    const box = el("div", { class: "ai-chips" });
    data.keywords.forEach(function (k) { box.appendChild(el("span", { class: "chip-kw", text: k })); });
    aiBodyEl.appendChild(box);
  }
  if (data.cause) { aiBodyEl.appendChild(el("p", { class: "ai-cause", text: data.cause })); }
  if (data.cites && data.cites.length) {
    const box = el("div", { class: "ai-chips" });
    data.cites.forEach(function (c) { box.appendChild(aiCiteChip(c)); });
    aiBodyEl.appendChild(box);
  }
  const egress = aiEgressLine(data);
  if (egress) { aiBodyEl.appendChild(egress); }
  aiBodyEl.appendChild(el("button", { class: "btn ai-again", type: "button", text: "重新生成", onclick: function () { runSummarize(); } }));
}
async function runSummarize(opts) {
  const current = state.current;
  if (!current || ai.busy) { return; }
  const o = opts || {};
  ai.busy = true; ai.showOptions = false; renderAiBlock();
  try {
    const body = { id: current.id };
    if (o.force) { body.force = true; }
    if (o.level) { body.level = o.level; }
    if (o.view) { body.view = o.view; }
    const data = await api("/api/ai/summarize", { method: "POST", body: body });
    ai.summary = Object.assign({}, data, { error: "" });
    loadAiStatus();
  } catch (err) {
    ai.summary = { error: aiErrText(err) };
  }
  ai.busy = false; renderAiBlock();
}

function aiOptionRow(label, key, values) {
  const row = el("div", { class: "ai-opt-row" }, [el("span", { class: "ai-opt-label", text: label })]);
  values.forEach(function (pair) {
    const on = (ai.opts[key] || "") === pair[0];
    row.appendChild(el("button", {
      class: "chip-opt" + (on ? " on" : ""), type: "button", text: pair[1],
      onclick: function () { ai.opts[key] = pair[0]; renderAiBlock(); }
    }));
  });
  return row;
}

function renderAiOptions() {
  aiBodyEl.appendChild(el("p", { class: "ai-note", text: "选详细程度与视角后再生成" }));
  aiBodyEl.appendChild(aiOptionRow("详细程度", "level", [["brief", "简要"], ["standard", "标准"], ["detail", "详细"]]));
  aiBodyEl.appendChild(aiOptionRow("视角", "view", [["tech", "技术复盘"], ["report", "向上汇报"], ["steps", "操作清单"]]));
  const actions = el("div", { class: "ai-actions" });
  actions.appendChild(el("button", {
    class: "btn btn-primary ai-go", type: "button", text: "生成",
    onclick: function () { runSummarize({ force: true, level: ai.opts.level, view: ai.opts.view }); }
  }));
  actions.appendChild(el("button", {
    class: "btn ai-cancel", type: "button", text: "取消",
    onclick: function () { ai.showOptions = false; renderAiBlock(); }
  }));
  aiBodyEl.appendChild(actions);
}
async function loadAiStatus() {
  try {
    const data = await api("/api/ai/status");
    ai.enabled = !!(data && data.enabled);
    ai.disabled = !!(data && data.ai_disabled);
    ai.used = Number(data && data.budget_used_today) || 0;
    ai.limit = Number(data && data.budget_limit) || 200;
  } catch (err) { ai.enabled = false; }
  renderAiBlock(); renderAskFoot(); updateAiSwitch();
  const aiPill = $("ai-count");
  if (aiPill) { aiPill.textContent = ai.disabled ? "已关闭" : (ai.enabled ? (ai.used + "/" + ai.limit) : "未配置"); }
}
function renderAskFoot() {
  const usage = ai.disabled ? "外发已关闭" : (ai.enabled ? "今日 " + ai.used + "/" + ai.limit : "AI 未配置");
  if (aiMetaEl) { aiMetaEl.textContent = usage; }
  const egr = $("ai-egress");
  if (!egr) { return; }
  const d = ai.askData, parts = [];
  if (d && typeof d.sent_chars === "number") {
    parts.push("发送 " + w1Fmt(d.sent_chars) + " 字给外部模型");
    const r = Number(d.redacted) || 0;
    if (r) { parts.push("脱敏 " + r + " 处"); }
  }
  egr.textContent = parts.join(" · ");
  egr.hidden = !parts.length;
}
function aiPanelOpen() { return !!aiPanelEl && !aiPanelEl.hidden; }
function openAsk() {
  if (!aiPanelEl) { return; }
  if (aiPanelEl.hidden) {
    ai.prev = document.activeElement;
    ai.tocWas = tocEl ? tocEl.hidden : true;
    aiPanelEl.hidden = false;
    document.documentElement.classList.add("ai-open");
    if (tocEl) { tocEl.hidden = true; }
  }
  renderAskFoot();
  renderAskBody();
  if (aiInputEl && !ai.askBusy) { aiInputEl.focus(); }
}
/* v19：新会话 = 丢掉 session_id + 清空对话区（服务端旧会话文件自然过期） */
function newAiSession() {
  aiSessionStore("");
  ai.thread = [];
  ai.askData = null;
  ai.pendingQ = "";
  renderAskFoot();
  renderAskBody();
  if (aiInputEl && !ai.askBusy) { aiInputEl.focus(); }
  flash("已开新会话");
}
function closeAsk() {
  if (!aiPanelOpen()) { return; }
  aiPanelEl.hidden = true;
  document.documentElement.classList.remove("ai-open");
  if (tocEl) { tocEl.hidden = ai.tocWas; }
  syncTocAuto();
  const back = ai.prev && document.contains(ai.prev) ? ai.prev : btnAsk;
  if (back && back.focus) { back.focus(); }
}
/* ---------- W1「案卷·纸」：页边批注的排版 ---------- */
const W1_NO = ["壹", "贰", "叁", "肆", "伍", "陆", "柒", "捌", "玖", "拾"];
const W1_HEAD_RE = /^\s*(?:\d{1,2}\s*[.、)]|第[一二三四五六七八九十]+步)\s*[：:、.]?\s*/;
/* Markdown 标题骨架：`### 1. 标题` / `### 标题`；只有框内有「目的/命令/判断」标签才认作步骤，普通小标题按段落收字 */
const W1_MD_RE = /^\s*(#{1,6})\s+(.+?)\s*#*\s*$/;
const W1_LABEL_RE = /^\s*(?:目的|目标|意图|结果判断|判断|结果|验证|观察|预期|命令|执行命令|运行命令)\s*[：:]/;
function w1StepAhead(lines, i) {
  let n = 0;
  for (let k = i + 1; k < lines.length && n < 3; k++) {
    const t = lines[k].trim();
    if (!t) { continue; }
    if (W1_MD_RE.test(t)) { return false; }
    if (W1_LABEL_RE.test(t)) { return true; }
    n++;
  }
  return false;
}
function w1Fmt(n) {
  const v = String(n == null ? "" : n).replace(/[^0-9]/g, "");
  return v ? v.replace(/\B(?=(\d{3})+(?!\d))/g, ",") : "0";
}
function w1OpenEv(det) {
  if (!det) { return; }
  det.open = true;
  try { det.scrollIntoView({ block: "nearest" }); } catch (err) { /* 忽略 */ }
  det.classList.add("w1-hit");
  setTimeout(function () { det.classList.remove("w1-hit"); }, 900);
}
function w1Sup(no, det) {
  const b = el("button", { class: "w1-sup", type: "button", text: String(no), title: "引用 " + no + " · 展开原文" });
  if (det) { b.addEventListener("click", function (ev) { ev.preventDefault(); w1OpenEv(det); }); }
  else { b.disabled = true; }
  return b;
}
function w1CmdEl(src) {
  const pre = el("pre", { class: "w1-cmd" });
  const body = String(src == null ? "" : src).replace(/\t/g, "  ").replace(/^\n+|\n+$/g, "");
  if (body && !/^\s*[$#]/.test(body)) { pre.appendChild(el("span", { class: "w1-cmd-p", text: "$ " })); }
  pre.appendChild(document.createTextNode(body));
  return pre;
}
/* 行内：`命令` → code，[1] → 朱红上标；全部 textContent，不拼 HTML */
function w1Inline(text, evMap) {
  const frag = document.createDocumentFragment();
  const s = String(text == null ? "" : text);
  const re = /(`[^`\n]+`)|\[(\d{1,2})\]/g;
  let last = 0, m;
  while ((m = re.exec(s)) !== null) {
    if (m.index > last) { frag.appendChild(document.createTextNode(s.slice(last, m.index))); }
    if (m[1]) { frag.appendChild(el("code", { class: "w1-icode", text: m[1].slice(1, -1) })); }
    else { frag.appendChild(w1Sup(Number(m[2]), evMap ? evMap[Number(m[2])] : null)); }
    last = re.lastIndex;
  }
  if (last < s.length) { frag.appendChild(document.createTextNode(s.slice(last))); }
  return frag;
}
/* 单行步骤：CJK 记 1 宽、ASCII 记 0.5 宽（标题上限 24 宽） */
function w1Wide(s) {
  let n = 0;
  for (let i = 0; i < s.length; i++) { n += /[\u2E80-\u9FFF\uFF00-\uFFEF]/.test(s.charAt(i)) ? 1 : 0.5; }
  return n;
}
function w1Clip(s, max) {
  let out = "", n = 0;
  for (let i = 0; i < s.length; i++) {
    const w = /[\u2E80-\u9FFF\uFF00-\uFFEF]/.test(s.charAt(i)) ? 1 : 0.5;
    if (n + w > max) { break; }
    out += s.charAt(i); n += w;
  }
  return out;
}
/* 单行「编号 短标题：正文」→ {title, body}；冒号前过长或没有冒号，退到第一个 。/； 并截到 24 宽 */
function w1StepHead(text) {
  const s = String(text == null ? "" : text).trim();
  if (!s) { return { title: "", body: "" }; }
  const cm = /^([^：:。；\n]+)\s*[：:]/.exec(s);
  if (cm && w1Wide(cm[1].trim()) <= 24) {
    return { title: cm[1].trim(), body: s.slice(cm[0].length).trim() };
  }
  const cut = /[。；]/.exec(s);
  let head = cut ? s.slice(0, cut.index).trim() : s;
  if (!cut && cm) { head = cm[1].trim(); }
  if (w1Wide(head) > 24) { head = w1Clip(head, 24); }
  const body = s.slice(head.length).replace(/^[。；：:\s]+/, "").trim();
  return { title: head, body: body };
}
/* 正文里内嵌的「目的：…判断：…」→ 与多行分支同类的 p/aim/judge 条目 */
function w1BodyItems(text) {
  const s = String(text == null ? "" : text);
  const out = [];
  const re = /(目的|目标|意图|结果判断|判断|验证|预期)\s*[：:]/g;
  let last = 0, m;
  while ((m = re.exec(s)) !== null) {
    const pre = s.slice(last, m.index).trim();
    if (pre) { out.push({ kind: "p", text: pre }); }
    const kind = /^(?:目的|目标|意图)$/.test(m[1]) ? "aim" : "judge";
    const rest = s.slice(re.lastIndex);
    const next = /(目的|目标|意图|结果判断|判断|验证|预期)\s*[：:]/.exec(rest);
    const val = (next ? rest.slice(0, next.index) : rest).trim();
    if (val) { out.push({ kind: kind, text: val.replace(/^[，,、]\s*/, "") }); }
    last = next ? re.lastIndex + next.index : s.length;
    if (!next) { break; }
    re.lastIndex = last;
  }
  const tail = s.slice(last).trim();
  if (tail) { out.push({ kind: "p", text: tail }); }
  return out;
}
/* 命令判定与风险灯：sudo 只是权限前缀，剥掉后先判写操作，再判只读前缀，都不中即未判定 */
const W1_CMD_PRE = /^(?:ls|cat|grep|ss|journalctl|df|du|ps|top|free|systemctl|vmstat|iostat|uptime|dmesg|sudo|awk|sed|head|tail|find)\b/;
const W1_RO_PRE = /^(?:ls|cat|grep|ss|journalctl|df|du|ps|top|free|systemctl|vmstat|iostat|uptime|dmesg|head|tail|find|nvidia-smi)\b/;
const W1_SUDO_RE = /^\s*sudo\b(?:\s+-\S+)*\s*/;
/* 重定向算写，但 2>&1 / >&2 这类 fd 复制先摘掉，别把「复制描述符」当写文件 */
const W1_FDDUP_RE = /[0-9]*>&[0-9-]+/g;
const W1_WRITE_RE = /(?:^|[\s;|&(])(?:rm|tee|chmod|chown|kill|pkill|mkfs|dd|shutdown|reboot)\b|\bsystemctl\s+(?:start|stop|restart|enable|disable|edit|daemon-reload|mask|unmask|set-default|isolate|preset|revert|reload-or-restart|try-restart|kill)\b|\b(?:apt|apt-get|dnf|yum)\b[^\n]*\b(?:install|remove|upgrade)\b|>>?/;
function w1IsShell(s) {
  const t = String(s == null ? "" : s).trim();
  if (!t) { return false; }
  return /\s/.test(t) || W1_CMD_PRE.test(t);
}
function w1BareCmd(line) {
  return String(line == null ? "" : line).trim().replace(W1_SUDO_RE, "").replace(W1_FDDUP_RE, " ");
}
function w1RiskOf(src) {
  const txt = String(src == null ? "" : src).trim();
  if (!txt) { return { cls: "is-unknown", label: "未判定" }; }
  const lines = txt.split("\n").map(w1BareCmd).filter(Boolean);
  if (!lines.length) { return { cls: "is-unknown", label: "未判定" }; }
  const writes = lines.filter(function (x) { return W1_WRITE_RE.test(x); }).length;
  const reads = lines.filter(function (x) { return W1_RO_PRE.test(x) && !W1_WRITE_RE.test(x); }).length;
  if (!writes && reads === lines.length) { return { cls: "is-ro", label: "只读命令" }; }
  if (writes) { return { cls: "is-write", label: "需确认" }; }
  return { cls: "is-unknown", label: "未判定" };
}
function w1RiskChip(src) {
  const r = w1RiskOf(src);
  return el("span", { class: "w1-risk " + r.cls, text: "Bash · " + r.label });
}
/* 解析答案：编号行 → 步骤卡；``` 围栏 → 命令块；目的/判断 → 行内小节 */
function w1ParseAnswer(text) {
  const lines = String(text == null ? "" : text).replace(/\r\n?/g, "\n").split("\n");
  const lead = [], steps = [];
  let cur = null, fence = null;
  function add(kind, val) { (cur ? cur.items : lead).push({ kind: kind, text: val }); }
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].replace(/\s+$/, "");
    if (fence) {
      if (/^\s*```/.test(line)) {
        if (fence.join("\n").trim()) { add("cmd", fence.join("\n")); }
        fence = null;
      } else { fence.push(line); }
      continue;
    }
    if (/^\s*```/.test(line)) { fence = []; continue; }
    const midFence = /^(.+?)```/.exec(line);
    if (midFence) {
      const pre = midFence[1].replace(/[：:]\s*$/, "").trim();
      if (pre && !/[：:]\s*$/.test(midFence[1])) { add("p", pre); }
      fence = [];
      continue;
    }
    if (!line.trim()) { continue; }
    const md = W1_MD_RE.exec(line);
    if (md) {
      const body = md[2].trim();
      if (body && w1StepAhead(lines, i)) {
        const head = w1StepHead(W1_HEAD_RE.test(body) ? body.replace(W1_HEAD_RE, "") : body);
        cur = { title: head.title || "第 " + (steps.length + 1) + " 步", items: [] };
        steps.push(cur);
        w1BodyItems(head.body).forEach(function (it) { add(it.kind, it.text); });
        continue;
      }
      if (body) { add("p", body); }
      continue;
    }
    if (/^\s*(?:命令|执行命令|运行命令|操作命令)\s*[：:]\s*$/.test(line)) { continue; }
    if (W1_HEAD_RE.test(line)) {
      const head = w1StepHead(line.replace(W1_HEAD_RE, ""));
      cur = { title: head.title || "第 " + (steps.length + 1) + " 步", items: [] };
      steps.push(cur);
      w1BodyItems(head.body).forEach(function (it) { add(it.kind, it.text); });
      continue;
    }
    const aim = /^\s*(?:目的|目标|意图)\s*[：:]\s*(.+)$/.exec(line);
    if (aim) { add("aim", aim[1].trim()); continue; }
    const judge = /^\s*(?:结果判断|判断|结果|验证|观察|预期)\s*[：:]\s*(.+)$/.exec(line);
    if (judge) { add("judge", judge[1].trim()); continue; }
    const only = /^\s*`([^`]+)`\s*$/.exec(line);
    if (only) { add("cmd", only[1]); continue; }
    const bullet = /^\s*[-*·•]\s+(.+)$/.exec(line);
    if (bullet) { add("li", bullet[1].trim()); continue; }
    add("p", line.trim());
  }
  if (fence && fence.join("\n").trim()) { add("cmd", fence.join("\n")); }
  /* 单行步骤的命令块：正文里恰好一个像 shell 的行内 code → 步末追加可复制的 pre.w1-cmd；
     行内 code 保留（上下文可读），二者文本相同是刻意的；最终命令清单同时给风险灯用 */
  steps.forEach(function (st) {
    const codes = [], cmds = [];
    st.items.forEach(function (it) {
      if (it.kind === "cmd") { cmds.push(it.text); return; }
      if (it.kind !== "p" && it.kind !== "li") { return; }
      const re = /`([^`\n]+)`/g;
      let m;
      while ((m = re.exec(it.text)) !== null) { codes.push(m[1]); }
    });
    const shell = codes.filter(function (c) { return w1IsShell(c); });
    st.cmds = cmds.slice();
    if (!cmds.length && shell.length === 1) {
      st.items.push({ kind: "cmd", text: shell[0] });
      st.cmds.push(shell[0]);
    }
    shell.forEach(function (c) { if (st.cmds.indexOf(c) < 0) { st.cmds.push(c); } });
  });
  return { lead: lead, steps: steps };
}
function w1LeadEl(item, evMap) {
  if (item.kind === "cmd") { return w1CmdEl(item.text); }
  const p = el("p", { class: item.kind === "li" ? "w1-lead w1-li" : "w1-lead" });
  p.appendChild(w1Inline(item.text, evMap));
  return p;
}
function w1StepEl(step, idx, evMap) {
  const wrap = el("div", { class: "w1-step" });
  wrap.appendChild(el("span", { class: "w1-dot" }));
  const h = el("div", { class: "w1-step-h" });
  h.appendChild(el("span", { class: "w1-step-no", text: W1_NO[idx] || String(idx + 1) }));
  const t = el("h3", { class: "w1-step-t" });
  t.appendChild(w1Inline(step.title, evMap));
  h.appendChild(t);
  if (step.cmds && step.cmds.length) { h.appendChild(w1RiskChip(step.cmds.join("\n"))); }
  wrap.appendChild(h);
  let judge = null;
  step.items.forEach(function (it) {
    if (it.kind === "judge") {
      if (!judge) {
        judge = el("details", { class: "w1-judge" });
        judge.appendChild(el("summary", { class: "w1-judge-sum", text: "结果判断" }));
        wrap.appendChild(judge);
      }
      const jp = el("p", { class: "w1-judge-p" });
      jp.appendChild(w1Inline(it.text, evMap));
      judge.appendChild(jp);
      return;
    }
    judge = null;
    if (it.kind === "cmd") { wrap.appendChild(w1CmdEl(it.text)); return; }
    if (it.kind === "aim") {
      const ap = el("p", { class: "w1-aim" });
      ap.appendChild(el("b", { class: "w1-aim-k", text: "目的" }));
      ap.appendChild(w1Inline(it.text, evMap));
      wrap.appendChild(ap);
      return;
    }
    const p = el("p", { class: it.kind === "li" ? "w1-p w1-li" : "w1-p" });
    p.appendChild(w1Inline(it.text, evMap));
    wrap.appendChild(p);
  });
  return wrap;
}
/* 证据：summary 折叠开关，标题本身是跳转按钮 */
function w1EvEl(pass, no) {
  const det = el("details", { class: "w1-ev" });
  det.setAttribute("data-no", String(no));
  const sum = el("summary", { class: "w1-ev-sum" });
  sum.appendChild(el("span", { class: "w1-ev-no", text: (no < 10 ? "0" : "") + no }));
  sum.appendChild(el("span", { class: "w1-ev-t", text: "《" + (pass.title || pass.id || "未命名") + "》" }));
  const chars = String(pass.text || "").replace(/\s/g, "").length;
  sum.appendChild(el("span", { class: "w1-ev-m", text: "段 " + no + " · " + w1Fmt(chars) + " 字" }));
  sum.appendChild(el("span", { class: "w1-ev-c", text: "▾", "aria-hidden": "true" }));
  det.appendChild(sum);
  const body = el("div", { class: "w1-ev-b" });
  body.appendChild(el("p", { class: "w1-ev-x", text: String(pass.text || "").trim() || "（这一段没有正文）" }));
  if (pass.id) { body.appendChild(aiVersionedCite(pass, "w1-ev-go")); }
  det.appendChild(body);
  return det;
}
/* 答案里的 `命令` 要按代码渲染，否则满屏反引号 */
function aiRichText(text) {
  const frag = document.createDocumentFragment();
  String(text || "").split(/(`[^`\n]+`)/).forEach(function (part) {
    if (!part) { return; }
    if (part.length > 2 && part.charAt(0) === "`" && part.charAt(part.length - 1) === "`") {
      frag.appendChild(el("code", { text: part.slice(1, -1) }));
    } else {
      frag.appendChild(document.createTextNode(part));
    }
  });
  return frag;
}
function aiTurnEl(turn) {
  const box = el("div", { class: "ai-turn w1-turn" });
  box.appendChild(el("p", { class: "w1-q", text: turn.q }));
  const a = el("div", { class: "w1-a" });
  box.appendChild(a);
  if (turn.err) {
    a.appendChild(el("p", { class: "w1-lead w1-err", text: turn.err }));
    return box;
  }
  const d = turn.d || {};
  /* v19：轮次回执（第 N 轮 · 参考 K 轮上文） */
  const roundNo = Number(d.turn) || 0, histTurns = Number(d.history_turns) || 0;
  if (roundNo > 0) {
    a.appendChild(el("p", { class: "w1-turn-meta", text: "第 " + roundNo + " 轮" + (histTurns > 0 ? " · 参考 " + histTurns + " 轮上文" : "") }));
  }
  const cites = d.cites || [], ps = d.passages || [];
  const evMap = {}, evs = [];
  /* 段落号优先用后端的 cite.seq，没有就按命中顺序编号 */
  ps.forEach(function (p, i) {
    let seq = 0;
    for (let k = 0; k < cites.length; k++) {
      if (cites[k] && cites[k].id === p.id) { seq = Number(cites[k].seq) || 0; break; }
    }
    const no = seq || (i + 1);
    const det = w1EvEl(p, no);
    evMap[no] = det;
    evs.push(det);
  });
  if (d.refused) {
    a.appendChild(el("p", { class: "w1-lead", text: d.reason || "已拒答" }));
    a.appendChild(el("p", { class: "w1-hint", text: "把问题问得更具体一点，或展开下面的原文自己判断。" }));
  } else {
    if (d.sources && d.sources.length) {
      const names = d.sources.slice(0, 3).map(function (x) { return x.title || x.id; });
      const more = d.sources.length > 3 ? " 等 " + d.sources.length + " 篇" : "";
      a.appendChild(el("p", { class: "w1-src", text: "据 " + names.join(" / ") + more }));
    }
    const parsed = w1ParseAnswer(d.answer || "");
    parsed.lead.forEach(function (it) { a.appendChild(w1LeadEl(it, evMap)); });
    if (parsed.steps.length) {
      const st = el("div", { class: "w1-steps" });
      parsed.steps.forEach(function (s, i) { st.appendChild(w1StepEl(s, i, evMap)); });
      a.appendChild(st);
    }
  }
  const citeRow = aiCiteRowEl(cites);
  if (citeRow) { a.appendChild(citeRow); }
  const badCites = Number(d.invalid_cites) || 0;
  if (badCites > 0) {
    a.appendChild(el("p", { class: "w1-note w1-note-bad", text: "有 " + badCites + " 条引用因来源已变更或不可用被移除" }));
  }
  const missList = Array.isArray(d.missing) ? d.missing.filter(Boolean) : [];
  if (missList.length) {
    a.appendChild(el("p", { class: "w1-note", text: "需要补充：" }));
    const ul = el("ul", { class: "w1-miss" });
    missList.forEach(function (m) { ul.appendChild(el("li", { text: String(m) })); });
    a.appendChild(ul);
  }
  /* 正文里没点到的段落，末尾补一列上标，保证每条证据都能展开 */
  if (evs.length) {
    const shown = {};
    a.querySelectorAll(".w1-sup").forEach(function (b) { shown[b.textContent] = 1; });
    const miss = evs.filter(function (det) { return !shown[det.getAttribute("data-no")]; });
    if (miss.length) {
      const row = el("p", { class: "w1-cites" });
      row.appendChild(el("span", { class: "w1-cites-k", text: "引用" }));
      miss.forEach(function (det) { row.appendChild(w1Sup(Number(det.getAttribute("data-no")), det)); });
      a.appendChild(row);
    }
  }
  const egress = aiEgressLine(d);
  if (egress) { a.appendChild(egress); }
  if (evs.length) {
    const pb = el("div", { class: "w1-evs" });
    pb.appendChild(el("p", { class: "w1-ev-cap", text: "证 · " + evs.length + " 段原文" }));
    evs.forEach(function (det) { pb.appendChild(det); });
    a.appendChild(pb);
  }
  return box;
}
function renderAskBody() {
  if (!aiLogEl) { return; }
  clear(aiLogEl);
  if (!ai.thread.length && !ai.askBusy) {
    const hint = ai.disabled ? "AI 外发已关闭，顶栏「AI 开」可以打开。"
      : (ai.enabled ? "问一句，答案下面会列出命中的笔记原文。" : "AI 未配置：服务器上没有 ai.token。");
    const empty = el("div", { class: "w1-empty" });
    empty.appendChild(el("p", { class: "w1-kicker", text: "页边批注" }));
    empty.appendChild(el("p", { class: "w1-empty-t", text: "据本页提问" }));
    empty.appendChild(el("p", { class: "w1-empty-p", text: "答案只引用你库里的原文：编号写成步骤卡，引用标成朱红上标，每段都能展开核对。" }));
    empty.appendChild(el("p", { class: "w1-hint", text: hint }));
    aiLogEl.appendChild(empty);
    return;
  }
  ai.thread.forEach(function (t) { aiLogEl.appendChild(aiTurnEl(t)); });
  if (ai.askBusy) {
    const box = el("div", { class: "ai-turn w1-turn" });
    box.appendChild(el("p", { class: "w1-q", text: ai.pendingQ || "" }));
    const a = el("div", { class: "w1-a" });
    a.appendChild(el("p", { class: "w1-hint", text: "检索并作答中…" }));
    box.appendChild(a);
    aiLogEl.appendChild(box);
  }
  /* 滚到这一轮的开头，而不是整块底部：否则一屏只剩答案尾巴和原文，问句都看不见 */
  const last = aiLogEl.lastElementChild;
  if (last) {
    const delta = last.getBoundingClientRect().top - aiLogEl.getBoundingClientRect().top;
    aiLogEl.scrollTop = Math.max(0, aiLogEl.scrollTop + delta - 8);
  }
}
function recentAiHistory(thread) {
  return (thread || []).filter(turn => turn.q && !turn.err).slice(-4).map(turn => ({
    q: String(turn.q).slice(0, 500),
    answer: String(turn.d?.answer || "").slice(0, 750)
  }));
}

async function runAsk() {
  if (!aiInputEl) { return; }
  const q = aiInputEl.value.trim();
  if (!q || ai.askBusy) { return; }
  aiInputEl.value = "";
  ai.askBusy = true; ai.pendingQ = q;
  renderAskBody();
  let data = null, errText = "";
  try {
    const askBody = aiAskBody(q);
    if (ai.thread.length || !askBody.session_id) { askBody.history = recentAiHistory(ai.thread); }
    data = await api("/api/ai/ask", { method: "POST", body: askBody });
  } catch (err) {
    errText = aiErrText(err);
  }
  aiRememberSession(data);
  ai.askBusy = false; ai.pendingQ = "";
  ai.askData = data || null;
  ai.thread.push(data ? { q: q, d: data } : { q: q, err: errText });
  renderAskBody(); renderAskFoot();
  if (data) { loadAiStatus(); }
}

/* ---------- ⌘K 搜索浮层（GET /api/search） ---------- */
const SEARCH_LIMIT = 20;
const sq = { items: [], sel: 0, took: 0, degraded: false, seq: 0, prev: null, err: "" };
let sqTimer = null;
function escHtml(s) {
  return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, function (c) {
    return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c];
  });
}
/* 后端 snippet 只允许 <mark>：先整体转义，再把 &lt;mark&gt; 还原，其余标签一律留在文本里 */
function safeSnippet(html) {
  return escHtml(html).replace(/&lt;mark&gt;/g, "<mark>").replace(/&lt;\/mark&gt;/g, "</mark>");
}
function highlightText(text, q) {
  const out = escHtml(text);
  const needle = String(q || "").trim();
  if (!needle) { return out; }
  const re = new RegExp(needle.replace(/[.*+?^$\{}()|[\]\\]/g, "\\$&"), "gi");
  return out.replace(re, function (m) { return "<mark>" + m + "</mark>"; });
}
function openSearch(seed) {
  if (searchPopEl.hidden) { sq.prev = document.activeElement; searchPopEl.hidden = false; searchScrimEl.hidden = false; }
  if (seed !== undefined) { searchInputEl.value = seed; }
  searchInputEl.focus();
  const n = searchInputEl.value.length;
  try { searchInputEl.setSelectionRange(n, n); } catch (err) { /* 忽略 */ }
  scheduleSearch(0);
}
function closeSearch() {
  if (searchPopEl.hidden) { return; }
  searchPopEl.hidden = true; searchScrimEl.hidden = true;
  const back = sq.prev && document.contains(sq.prev) ? sq.prev : btnWidth;
  if (back && back.focus) { back.focus(); }
}
function scheduleSearch(delay) {
  if (sqTimer) { clearTimeout(sqTimer); }
  sqTimer = setTimeout(function () { runSearch(); }, delay === undefined ? 180 : delay);
}
async function runSearch() {
  const q = searchInputEl.value.trim();
  const token = ++sq.seq;
  sq.err = "";
  if (!q) { sq.items = []; sq.sel = 0; sq.took = 0; sq.degraded = false; renderSearch(); return; }
  try {
    const data = await api("/api/search?q=" + encodeURIComponent(q) + "&limit=" + SEARCH_LIMIT);
    if (token !== sq.seq) { return; }
    sq.items = (data && data.results) || [];
    sq.took = Number(data && data.took_ms) || 0;
    sq.degraded = !!(data && data.degraded);
    sq.sel = 0;
  } catch (err) {
    if (token !== sq.seq) { return; }
    sq.items = []; sq.took = 0; sq.degraded = false; sq.err = err.message;
  }
  renderSearch();
}
function setSearchSel(i) {
  if (!sq.items.length) { return; }
  sq.sel = Math.max(0, Math.min(sq.items.length - 1, i));
  Array.prototype.forEach.call(searchListEl.querySelectorAll(".sres"), function (n, k) { n.classList.toggle("on", k === sq.sel); });
  const cur = searchListEl.querySelectorAll(".sres")[sq.sel];
  if (cur && cur.scrollIntoView) { cur.scrollIntoView({ block: "nearest" }); }
}
/* ---------- P0：搜索命中后在正文里定位并高亮 ---------- */
const HIT_RETRY_MAX = 12;
const HIT_RETRY_MS = 250;
/* 每次 selectEntry 换代；轮询看到换代就放弃，免得把 mark 标到下一篇笔记里 */
let hitGen = 0;

function clearHitMarks() {
  if (!bodyEl) { return; }
  const marks = bodyEl.querySelectorAll("mark.hit");
  if (!marks.length) { return; }
  Array.prototype.forEach.call(marks, function (m) {
    const parent = m.parentNode;
    if (!parent) { return; }
    while (m.firstChild) { parent.insertBefore(m.firstChild, m); }
    parent.removeChild(m);
  });
  try { bodyEl.normalize(); } catch (err) { /* 忽略 */ }
}

/* 只包正文里第一处命中（文档顺序），返回新建的 mark；没找到返回 null */
function findAndMarkHit(words) {
  if (!bodyEl || !words.length) { return null; }
  const walker = document.createTreeWalker(bodyEl, NodeFilter.SHOW_TEXT, {
    acceptNode: function (n) {
      const text = n.nodeValue;
      if (!text || !text.trim()) { return NodeFilter.FILTER_REJECT; }
      const p = n.parentNode;
      if (!p) { return NodeFilter.FILTER_REJECT; }
      const tag = (p.nodeName || "").toUpperCase();
      if (tag === "SCRIPT" || tag === "STYLE" || tag === "MARK") { return NodeFilter.FILTER_REJECT; }
      if (p.closest && p.closest("mark.hit")) { return NodeFilter.FILTER_REJECT; }
      return NodeFilter.FILTER_ACCEPT;
    }
  });
  let node = walker.nextNode();
  while (node) {
    const lower = node.nodeValue.toLowerCase();
    let at = -1, len = 0;
    words.forEach(function (w) {
      const idx = lower.indexOf(w);
      if (idx < 0) { return; }
      if (at < 0 || idx < at || (idx === at && w.length > len)) { at = idx; len = w.length; }
    });
    if (at >= 0 && len > 0) {
      const range = document.createRange();
      range.setStart(node, at);
      range.setEnd(node, at + len);
      const mark = document.createElement("mark");
      mark.className = "hit";
      try {
        range.surroundContents(mark);
        return mark;
      } catch (err) { /* 跨节点之类的情况，继续找下一个 */ }
    }
    node = walker.nextNode();
  }
  return null;
}

/* 长文是 paintBody() 分片上屏的，命中可能还没上屏：轮询最多 12 次 × 250ms，超时静默放弃 */
async function locateHitInBody(words, gen) {
  if (!words.length) { return false; }
  for (let i = 0; i < HIT_RETRY_MAX; i++) {
    if (gen !== hitGen) { return false; }
    const mark = findAndMarkHit(words);
    if (mark) {
      try { mark.scrollIntoView({ block: "center" }); } catch (err) { /* 忽略 */ }
      return true;
    }
    await new Promise(function (resolve) { setTimeout(resolve, HIT_RETRY_MS); });
  }
  return false;
}

async function openSearchResult(i) {
  const hit = sq.items[i];
  if (!hit) { return; }
  const q = (searchInputEl && searchInputEl.value || "").trim().toLowerCase();
  const words = q.split(/\s+/).filter(function (w) { return !!w; });
  closeSearch();
  /* selectEntry 自己写 #/entry/<id> 路由 */
  const ok = await selectEntry(hit.id);
  if (!ok) { return; }
  /* 只处理第一次命中，不改正文数据；gen 保证中途切篇就停 */
  const gen = hitGen;
  await locateHitInBody(words, gen);
}
function renderSearch() {
  const q = searchInputEl.value.trim();
  clear(searchListEl);
  searchMetaEl.textContent = sq.took ? Math.round(sq.took) + "ms" : "";
  searchFootEl.textContent = sq.degraded ? "索引不可用，已退化为目录扫描" : "↑↓ 选择 · Enter 打开 · Esc 关闭";
  if (!q) { searchListEl.appendChild(el("p", { class: "sres-msg", text: "输入关键词开始搜索" })); return; }
  if (sq.err) { searchListEl.appendChild(el("p", { class: "sres-msg", text: "搜索失败：" + sq.err })); return; }
  if (!sq.items.length) {
    searchListEl.appendChild(el("div", { class: "sres-msg" }, [
      el("p", { text: "没有匹配「" + q + "」" }),
      el("p", { class: "sres-hint", text: "试试去掉类型筛选，或换个关键词" })
    ]));
    return;
  }
  sq.items.forEach(function (r, i) {
    const row = el("button", { class: "sres" + (i === sq.sel ? " on" : ""), type: "button", dataset: { id: r.id } });
    const top = el("span", { class: "sres-row" });
    const dot = el("span", { class: "dot" });
    dot.style.background = TYPE_COLOR[r.type] || "var(--text-3)";
    top.appendChild(dot);
    const title = el("span", { class: "sres-title" });
    title.innerHTML = highlightText(r.title || r.id, q);
    top.appendChild(title);
    top.appendChild(el("span", { class: "sres-date", text: String(r.date || "").slice(5) }));
    row.appendChild(top);
    const snip = el("span", { class: "sres-snip" });
    snip.innerHTML = safeSnippet(r.snippet || "");
    row.appendChild(snip);
    row.addEventListener("mouseenter", function () { setSearchSel(i); });
    row.addEventListener("click", function () { openSearchResult(i); });
    searchListEl.appendChild(row);
  });
}

/* ---------- 阅读宽度：浮层（滑杆 + 预设 + [ ] 快捷键） ---------- */
let readWidth = 0; /* 0 = 自适应，其余为手动的 px 值（560–1100） */
function readWidthNow() {
  const col = document.querySelector(".col");
  return col ? Math.round(col.getBoundingClientRect().width) : 0;
}
function syncWidthUI() {
  const now = readWidthNow();
  btnWidth.title = (readWidth ? "阅读宽度：手动" : "阅读宽度：自适应") + "（" + now + "px）";
  if (wpopValEl) { wpopValEl.textContent = now + "px"; }
  if (wpopRangeEl) { wpopRangeEl.value = String(readWidth || now); }
  Array.prototype.forEach.call(document.querySelectorAll(".wpop-preset"), function (b) {
    b.classList.toggle("on", b.dataset.w === "auto" ? !readWidth : Number(b.dataset.w) === readWidth);
  });
}
function applyReadWidth(px) {
  readWidth = Math.max(0, Math.min(1100, Math.round(Number(px) || 0)));
  /* 宽档（>=860）需要更多横向空间：交给 syncTocAuto 统一判定 */
  if (typeof syncTocAuto === "function") { syncTocAuto(); }
  const root = document.documentElement, cls = root.classList;
  cls.remove("read-manual", "read-narrow", "read-std", "read-wide");
  if (readWidth) {
    cls.add("read-manual");
    root.style.setProperty("--w-read", readWidth + "px");
    try { localStorage.setItem("kb.readWidth", String(readWidth)); } catch (err) { /* 隐私模式忽略 */ }
  } else {
    root.style.removeProperty("--w-read");
    try { localStorage.removeItem("kb.readWidth"); } catch (err) { /* 隐私模式忽略 */ }
  }
  syncWidthUI();
}
function openWidthPop() {
  if (wpopEl && wpopEl.parentNode !== document.body) { document.body.appendChild(wpopEl); }
  const r = btnWidth.getBoundingClientRect();
  wpopEl.hidden = false;
  const WPW = 260, PAD = 8;
  const wph = wpopEl.offsetHeight || 132;
  let left = r.right + 12;
  if (left + WPW > window.innerWidth - PAD) {
    left = Math.max(PAD, Math.min(r.right - WPW, window.innerWidth - WPW - PAD));
  }
  let top = r.bottom + 8;
  if (top + wph > window.innerHeight - PAD) { top = r.top - wph - 8; }
  top = Math.max(PAD, Math.min(top, window.innerHeight - wph - PAD));
  wpopEl.style.top = Math.round(top) + "px";
  wpopEl.style.left = Math.round(left) + "px";
  syncWidthUI();
  wpopRangeEl.focus();
}
function closeWidthPop(focusBack) {
  if (wpopEl.hidden) { return; }
  wpopEl.hidden = true;
  if (focusBack) { btnWidth.focus(); }
}
function nudgeWidth(delta) {
  applyReadWidth(Math.max(560, Math.min(1100, (readWidth || readWidthNow()) + delta)));
}
function initReadWidth() {
  let saved = 0;
  try { saved = Number(localStorage.getItem("kb.readWidth")) || 0; } catch (err) { saved = 0; }
  applyReadWidth(saved >= 560 && saved <= 1100 ? saved : 0);
  btnWidth.addEventListener("click", function (ev) {
    ev.stopPropagation();
    if (wpopEl.hidden) { openWidthPop(); } else { closeWidthPop(true); }
  });
  wpopRangeEl.addEventListener("input", function () { applyReadWidth(Number(wpopRangeEl.value)); });
  wpopEl.addEventListener("click", function (ev) {
    const preset = ev.target && ev.target.closest ? ev.target.closest(".wpop-preset") : null;
    if (preset) { applyReadWidth(preset.dataset.w === "auto" ? 0 : Number(preset.dataset.w)); }
  });
  document.addEventListener("click", function (ev) {
    if (wpopEl.hidden || wpopEl.contains(ev.target) || btnWidth.contains(ev.target)) { return; }
    closeWidthPop(false);
  });
  window.addEventListener("resize", function () { if (wpopEl.hidden) { syncWidthUI(); } else { openWidthPop(); } });
}
function syncScrim() {
  const open = drawerEl.classList.contains("open") || infoDrawerEl.classList.contains("open") || sideEl.classList.contains("open");
  scrimEl.hidden = !open;
  /* 窄屏遮罩盖住整屏：正文既不可点也不可滚（body.scrim-open 见 style.css 的 ≤899 段）；桌面不加锁 */
  const narrow = !!(window.matchMedia && window.matchMedia("(max-width: 899px)").matches);
  document.body.classList.toggle("scrim-open", open && narrow);
}
function openInfo() {
  infoDrawerEl.classList.add("open"); infoDrawerEl.setAttribute("aria-hidden", "false"); syncScrim();
}
function closeInfo() {
  infoDrawerEl.classList.remove("open"); infoDrawerEl.setAttribute("aria-hidden", "true"); syncScrim();
}
function toggleInfo() { if (infoDrawerEl.classList.contains("open")) { closeInfo(); } else { openInfo(); } }
/* 窄屏头部会折成两行，抽屉得避开它的真实高度，否则树的前几行被压在头部下面 */
function syncHeaderHeight() {
  const bar = document.querySelector(".cmdbar");
  const h = bar ? Math.round(bar.getBoundingClientRect().height) : 0;
  document.documentElement.style.setProperty("--hdr-h", (h > 0 ? h : 0) + "px");
}
/* 桌面端左栏（文件夹 + 列表）可折叠：读一篇长文时把 268px 让给正文 */
const SIDE_KEY = "kb.sideCollapsed";
function setSideCollapsed(collapsed, persist) {
  document.documentElement.classList.toggle("side-collapsed", !!collapsed);
  /* 窄屏上「列表」按钮管的是抽屉，不写这里的折叠文案 */
  if (!drawerMedia()) { syncMenuTitle(!collapsed); }
  if (persist !== false) {
    try { localStorage.setItem(SIDE_KEY, collapsed ? "1" : "0"); } catch (err) { /* 隐私模式忽略 */ }
  }
  syncTocAuto();
  if (typeof syncWidthUI === "function") { syncWidthUI(); }
}
function initSideCollapsed() {
  let saved = "";
  try { saved = localStorage.getItem(SIDE_KEY) || ""; } catch (err) { saved = ""; }
  /* 桌面折叠的是 256px 主导航，刷新后保持；窄屏仍由列表抽屉自己管 */
  setSideCollapsed(saved === "1", false);
  if (drawerMedia()) { syncMenuTitle(sideEl.classList.contains("open")); }
}
function syncSearchPlaceholder() {
  if (!searchEl) { return; }
  const text = drawerMedia() ? "搜索笔记" : "搜索笔记、标签、内容…";
  if (searchEl.placeholder !== text) { searchEl.placeholder = text; }
}
function shortcut(keys) {
  if (/Mac|iPhone|iPad/.test(navigator.platform || "")) { return "⌘" + keys; }
  return "Ctrl+" + keys.replace("⇧", "Shift+");
}

function initSearchPlaceholder() {
  document.querySelectorAll("#ed-toolbar [title], #body-input").forEach(function (node) {
    ["title", "placeholder"].forEach(function (attr) {
      const text = node.getAttribute(attr);
      if (text && text.includes("⌘")) {
        node.setAttribute(attr, text.replace(/⌘(⇧?[A-Z])/g, function (_, keys) { return shortcut(keys); }));
      }
    });
  });
  const badge = document.querySelector(".cmd-k");
  if (badge) { badge.textContent = shortcut("K"); }
  btnSave.textContent = shortcut("S") + " 保存";
  syncSearchPlaceholder();
  window.addEventListener("resize", syncSearchPlaceholder);
}
function syncMenuTitle(listVisible) {
  if (!btnMenu) { return; }
  btnMenu.title = drawerMedia()
    ? (listVisible ? "隐藏笔记列表" : "显示笔记列表")
    : (listVisible ? "折叠左栏" : "展开左栏");
  btnMenu.setAttribute("aria-expanded", listVisible ? "true" : "false");
}
function openListDrawer() { syncHeaderHeight(); sideEl.classList.add("open"); syncScrim(); syncMenuTitle(true); }
function closeListDrawer() { sideEl.classList.remove("open"); syncScrim(); syncMenuTitle(false); }
/* 手机上 #list 是一块独立滑入面板（CSS ≤768 段）：抽屉选文件夹 → 抽屉收起、面板滑入；
   点条目 / 顶部「返回」→ 面板收起。桌面没有这一步，open 只是无样式意义的 class。 */
function listPanelMedia() {
  return !!(window.matchMedia && window.matchMedia("(max-width: 768px)").matches);
}
/* CSS ≤900 把左栏改成滑入抽屉（static/style.css 的 @media 段）：这条线以内「列表」按钮管抽屉 */
function drawerMedia() {
  return !!(window.matchMedia && window.matchMedia("(max-width: 900px)").matches);
}
function openListPanel() {
  if (!listEl) { return; }
  listEl.classList.add("open");
  listEl.scrollTop = 0;
  syncListCloseLabel();
  if (listCloseEl) { listCloseEl.hidden = false; }
}
function closeListPanel() {
  if (!listEl) { return; }
  listEl.classList.remove("open");
  if (listCloseEl) { listCloseEl.hidden = true; }
}
/* 关闭条兼当「当前位置 · 条数」标签：路径过长时中间省略，别把箭头和条数挤掉 */
function midEllipsis(text, max) {
  const s = String(text || "");
  if (s.length <= max) { return s; }
  const head = Math.ceil((max - 1) / 2);
  return s.slice(0, head) + "…" + s.slice(s.length - (max - 1 - head));
}
/* count 语义：number = 用这个条数；null = 清掉条数（加载失败，别写「 · 0」）；
   省略 = 沿用上次渲染的条数（打开面板时不把 loadList 已经写好的条数覆盖掉） */
let listLabelCount;
/* boot() 末尾要 showHome() 收尾；慢链路下这一步会晚到 8 秒，别把用户刚滑开的列表面板又收走 */
let bootSettled = false;
function syncListCloseLabel(count) {
  if (!listCloseLabelEl) { return; }
  if (count === null) { listLabelCount = undefined; }
  else if (typeof count === "number") { listLabelCount = count; }
  const name = pinnedOnly ? "收藏" : (state.folderPath === null ? "全部笔记" : (state.folderPath === "" ? "未分类" : state.folderPath));
  const short = midEllipsis(name, 18);
  const tail = typeof listLabelCount === "number" ? " · " + listLabelCount : "";
  listCloseLabelEl.textContent = short + tail;
  if (listCloseEl) {
    listCloseEl.setAttribute("aria-label", "返回：" + short + tail);
    listCloseEl.title = name;
  }
}
function closeOverlays() { closeInfo(); closeListDrawer(); closeDrawer(); }
function openDrawer() {
  drawerEl.classList.add("open"); drawerEl.setAttribute("aria-hidden", "false"); syncScrim();
  if (location.hash.indexOf("#/import") !== 0) {
    /* 导入抽屉是覆盖层：#/import 只替换当前历史项，关闭后回到原视图 */
    importReturnHash = location.hash || "#/home";
    try { history.replaceState(null, "", "#/import"); } catch (err) { /* 忽略 */ }
    noteRoute("#/import");
  }
  setTimeout(function () { (paneWechat.hidden ? pasteEl : wxHtmlEl).focus(); }, 80);
}
function closeDrawer() {
  drawerEl.classList.remove("open"); drawerEl.setAttribute("aria-hidden", "true"); syncScrim();
  if (location.hash.indexOf("#/import") === 0) {
    const back = importReturnHash || "#/home";
    importReturnHash = "";
    try { history.replaceState(null, "", back); } catch (err) { /* 忽略 */ }
    noteRoute(back);
  }
}
function setParseErr(text) { parseErrEl.textContent = text || ""; parseErrEl.hidden = !text; }
function setImpMsg(text) { impMsgEl.textContent = text || ""; }
function firstCmdSeq(session) {
  const cmd = ((session && session.events) || []).filter(function (e) { return e.kind === "cmd"; })[0];
  return cmd ? cmd.seq : null;
}
async function doParse() {
  const text = pasteEl.value.trim();
  if (!text) { setParseErr("请先粘贴转录内容（Ctrl+Enter 也可解析）。"); return; }
  setParseErr(""); parseBtn.disabled = true; parseBtn.textContent = "解析中…";
  try {
    const data = await api("/api/parse", { method: "POST", body: { text: text } });
    if (!data || !data.session) { throw new ApiError("后端返回缺少 session 字段", 502, data); }
    state.drawer.data = { session: data.session, review: data.review || {} };
    state.drawer.sel = firstCmdSeq(data.session);
    renderParse();
  } catch (err) {
    state.drawer.data = null; parseOutEl.hidden = true;
    setParseErr(err.status === 501 ? "解析器未就绪（后端 501 parser not ready）：parse/ 包没有导出 parse_transcript / build_review。" : "解析失败：" + err.message);
  } finally { parseBtn.disabled = false; parseBtn.textContent = "解析"; }
}
function reviewBlock(title, nodes, host) {
  const box = el("div", { class: "rv-block" }, [el("h3", { text: title })]);
  if (!nodes.length) { box.appendChild(el("p", { class: "hint", text: "（空）" })); }
  else { const list = el("ul"); nodes.forEach(function (n) { list.appendChild(n); }); box.appendChild(list); }
  host.appendChild(box);
}
function seqRow(seq, parts) {
  const li = el("li");
  if (seq !== null && seq !== undefined) {
    li.appendChild(el("button", { class: "seqbtn", type: "button", text: String(seq), title: "在命令流里定位", onclick: function () { selectCmd(seq); } }));
  }
  (parts || []).forEach(function (part) {
    if (part === null || part === undefined || part === false) { return; }
    li.appendChild(typeof part === "string" || typeof part === "number" ? document.createTextNode(String(part)) : part);
  });
  return li;
}
function selectCmd(seq) {
  if (seq === null || seq === undefined) { return; }
  state.drawer.sel = seq;
  Array.prototype.forEach.call(cmdsEl.querySelectorAll(".cmd-item"), function (n) { n.classList.toggle("sel", n.dataset.seq === String(seq)); });
  renderOut();
}
function renderOut() {
  clear(outPaneEl);
  const data = state.drawer.data;
  if (!data) { return; }
  const events = (data.session && data.session.events) || [];
  const cmd = events.filter(function (e) { return e.kind === "cmd" && e.seq === state.drawer.sel; })[0];
  if (!cmd) { outPaneEl.appendChild(el("p", { class: "hint", text: "点左边一条命令，这里显示它的输出。" })); return; }
  outPaneEl.appendChild(el("div", { class: "out-cmd", text: (cmd.host ? cmd.host + ": " : "") + (cmd.text || "") }));
  const outs = events.filter(function (e) { return e.kind === "out" && e.ref === cmd.seq; });
  if (!outs.length) { outPaneEl.appendChild(el("p", { class: "hint", text: "（这条命令没有捕获到输出）" })); return; }
  outs.forEach(function (out) {
    outPaneEl.appendChild(el("div", { class: "out-head", text: "输出" + (out.lines !== null && out.lines !== undefined ? " · " + out.lines + " 行" : "") }));
    outPaneEl.appendChild(el("pre", { class: "out-box", text: out.text === null || out.text === undefined ? "" : String(out.text) }));
  });
}
function renderParse() {
  const data = state.drawer.data;
  if (!data) { return; }
  parseOutEl.hidden = false;
  const session = data.session || {};
  const review = data.review || {};
  const events = Array.isArray(session.events) ? session.events : [];
  const cmds = events.filter(function (e) { return e.kind === "cmd"; });

  clear(cmdsEl);
  if (!cmds.length) { cmdsEl.appendChild(el("p", { class: "hint", text: "没有识别到命令（检查转录里的提示符格式）。" })); }
  cmds.forEach(function (cmd) {
    const item = el("button", { class: "cmd-item", type: "button", dataset: { seq: String(cmd.seq) }, title: (cmd.host ? cmd.host + ": " : "") + (cmd.text || "") },
      [el("span", { class: "seq", text: String(cmd.seq) }), el("span", { text: cmd.text || "" })]);
    item.addEventListener("click", function () { selectCmd(cmd.seq); });
    cmdsEl.appendChild(item);
  });

  clear(reviewEl);
  const stats = review.stats || {};
  reviewEl.appendChild(el("p", { class: "hint", text: "命令 " + (stats.cmds || cmds.length) + " · 输出 " + (stats.outputs || 0) + " · 主机 " + (stats.hosts || 0) + " · 缺口 " + (stats.gaps || 0) + "（规则版草稿，保存前自己核对）" }));
  reviewBlock("时间线", (review.timeline || []).map(function (t) { return seqRow(t.seq, [t.host ? el("span", { class: "muted", text: t.host + "：" }) : null, t.text || ""]); }), reviewEl);
  reviewBlock("证据链", (review.evidence || []).map(function (ev) { return seqRow(ev.seq, [el("code", { class: "exc", text: ev.excerpt || "" }), ev.why ? el("span", { class: "muted", text: " —— " + ev.why }) : null]); }), reviewEl);
  reviewBlock("变更点", (review.changes || []).map(function (ch) { return seqRow(ch.seq, [el("span", { class: "mono", text: ch.cmd || "" })]); }), reviewEl);
  reviewBlock("未解", (review.unknowns || []).map(function (u) { return el("li", { class: "plain", text: String(u) }); }), reviewEl);

  impTitleEl.value = review.title || impTitleEl.value;
  setImpMsg("");
  if (state.drawer.sel === null || state.drawer.sel === undefined) { state.drawer.sel = firstCmdSeq(session); }
  selectCmd(state.drawer.sel);
}
async function doImport() {
  const data = state.drawer.data;
  if (!data) { setImpMsg("先解析转录，再保存。"); return; }
  const draftMd = (state.drawer && state.drawer.draftMarkdown) || (draftData && draftData.markdown) || "";
  if (draftMd) {
    impSaveBtn.disabled = true; setImpMsg("");
    try {
      const res = await api("/api/entry", { method: "POST", body: { type: "incident", title: impTitleEl.value.trim() || draftData.title || "未命名事故", body: draftMd } });
      if (!res || !res.id) { throw new ApiError("后端没有返回 id", 502, res); }
      draftData = null; if (draftOutEl) { draftOutEl.hidden = true; }
      state.drawer = { data: null, sel: null };
      pasteEl.value = ""; parseOutEl.hidden = true;
      closeDrawer();
      await loadList(); await selectEntry(res.id);
      flash("已按 AI 草稿存为事故笔记");
    } catch (err) { setImpMsg("保存失败：" + err.message); }
    finally { impSaveBtn.disabled = false; }
    return;
  }
  const body = { session: data.session };
  const title = impTitleEl.value.trim(), impact = impImpactEl.value.trim();
  if (title) { body.title = title; }
  if (impact) { body.impact = impact; }
  impSaveBtn.disabled = true; setImpMsg("");
  try {
    /* U-17：落盘前查重，同标题先问一次（取消则一条都不写） */
    const guessTitle = title || (data && data.title) || "未命名 incident";
    const existing = await existingTitles();
    if (normTitle(guessTitle) && existing.has(normTitle(guessTitle))) {
      const go = await confirmDuplicates([guessTitle]);
      if (!go) { setImpMsg("已取消：库里已有同标题笔记，未生成新副本。"); return; }
    }
    const res = await api("/api/import", { method: "POST", body: body });
    if (!res || !res.id) { throw new ApiError("后端没有返回 id", 502, res); }
    state.drawer = { data: null, sel: null };
    pasteEl.value = ""; parseOutEl.hidden = true;
    closeDrawer();
    await loadList(); await selectEntry(res.id);
    flash("已存为事故笔记");
  } catch (err) { setImpMsg("保存失败：" + err.message); }
  finally { impSaveBtn.disabled = false; }
}

/* ---------- 抽屉页签 / 公众号文章（v4） ---------- */

let wxMode = "paste", wxHtml = null, wxData = null, wxFrom = "";

/* 信封里 <div id="kb_source"> 是书签塞的原文链接；后端 extractor 目前还不认这个选择器，
   所以在前端兜底取出来，save 时优先用后端给的值、没有再退到这里。 */
function sourceFromHtml(html) {
  const m = /id=["']kb_source["'][^>]*>([^<]*)</i.exec(String(html || ""));
  return m ? m[1].trim() : "";
}
function setDrawerTab(name) {
  const tab = (name === "wechat" || name === "batch" || name === "html" || name === "files") ? name : "transcript";
  const map = [["transcript", tabTranscript, paneTranscript], ["wechat", tabWechat, paneWechat],
               ["batch", tabBatch, paneBatch], ["html", tabHtml, paneHtml], ["files", tabFiles, paneFiles]];
  map.forEach(function (row) {
    if (row[1]) { row[1].classList.toggle("on", tab === row[0]); }
    if (row[2]) { row[2].hidden = tab !== row[0]; }
  });
  const focusMap = { "wechat": wxHtmlEl, "batch": $("batch-urls"), "html": $("html-file"), "files": $("file-input") };
  const target = focusMap[tab] || pasteEl;
  if (target && target.focus) { target.focus(); }
}

function setWxMode(mode, keepPaste) {
  wxMode = mode === "url" ? "url" : "paste";
  wxPasteBoxEl.hidden = !keepPaste && wxMode !== "paste";
  wxUrlBoxEl.hidden = wxMode !== "url";
  Array.prototype.forEach.call(wxModeEl.querySelectorAll(".seg"), function (n) { n.classList.toggle("on", n.dataset.mode === wxMode); });
  (wxMode === "url" ? wxUrlEl : wxHtmlEl).focus();
}
function isBareUrl(text) {
  const s = String(text || "").trim();
  return s.length > 0 && s.length <= 2048 && !/\s/.test(s) && /^https?:\/\/\S+$/i.test(s);
}

/* 粘贴框里其实是一个链接：切到「文章链接」、填进去、直接抓一次，并在 textarea 下面留一句说明 */
async function divertToUrl(url) {
  const link = String(url || "").trim();
  if (!link) { return; }
  wxUrlEl.value = link; setWxMode("url", true);
  wxNoteEl.hidden = false;
  wxNoteEl.textContent = "检测到你粘贴的是链接，已尝试抓取；微信会拦截服务器请求，成功率很低——失败请按下面的三步复制正文。";
  await parseWechat();
}
function setWxErr(text) { wxErrEl.textContent = text || ""; wxErrEl.hidden = !text; }
function showWxHint(text) { wxHintTextEl.textContent = text || ""; wxHintEl.hidden = !text; }
function setWxBusy(busy) {
  wxParseBtn.disabled = busy; wxTryBtn.disabled = busy;
  wxParseBtn.textContent = busy ? "解析中…" : "解析";
  wxTryBtn.textContent = busy ? "解析中…" : "尝试解析";
  wxSaveBtn.disabled = busy || !wxData;
}

/* 富文本粘贴：优先取剪贴板 text/html，退化到默认的 text/plain 插入 */
function onWxPaste(ev) {
  const cd = ev.clipboardData || window.clipboardData;
  const html = cd && cd.getData ? cd.getData("text/html") : "";
  wxHtml = html && html.trim() ? html : null;
  wxParseHintEl.textContent = wxHtml
    ? "已捕获富文本 HTML（" + wxHtml.length + " 字符），解析时优先用它"
    : "粘贴后点解析；富文本会优先用剪贴板 HTML";
}
function renderWx(data) {
  wxTitleEl.value = data.title || "";
  const chars = String(data.markdown || "").replace(/\s/g, "").length;
  const meta = [data.author || "公众号未知", data.published_at || "发布时间未知", chars + " 字"];
  meta.push("图片 " + (Number(data.images_total) || 0) + " 张（本地化 " + (Number(data.images_localized) || 0) + " 张）");
  wxMetaEl.textContent = meta.join(" · ");
  const warns = Array.isArray(data.warnings) ? data.warnings : [];
  clear(wxWarnEl); wxWarnEl.hidden = !warns.length;
  warns.forEach(function (w) { wxWarnEl.appendChild(el("div", { text: "· " + String(w) })); });
  wxMdEl.innerHTML = renderMd(data.markdown || "");
  wireImages(wxMdEl);
  wxPreviewEl.hidden = false;
  wxSaveHintEl.textContent = "确认标题后保存";
}
function resetWechat() {
  wxData = null; wxHtml = null; wxFrom = "";
  wxHtmlEl.value = ""; wxUrlEl.value = ""; wxTitleEl.value = ""; wxNoteEl.hidden = true;
  wxPreviewEl.hidden = true; wxWarnEl.hidden = true; wxMdEl.innerHTML = "";
  wxSaveBtn.disabled = true; wxSaveHintEl.textContent = "先解析";
  setWxErr(""); showWxHint("");
}
async function parseWechat() {
  const pasted = String(wxHtml || wxHtmlEl.value || "").trim();
  if (wxMode === "paste" && isBareUrl(pasted)) { return divertToUrl(pasted); }
  const body = wxMode === "url" ? { url: wxUrlEl.value.trim() } : { html: pasted };
  wxFrom = wxMode === "paste" ? sourceFromHtml(pasted) : "";
  if (wxMode === "url" && !body.url) { setWxErr("先填文章链接。"); return; }
  if (wxMode === "paste" && !body.html) { setWxErr("先粘贴文章正文（或整页 HTML）。"); return; }
  setWxErr(""); showWxHint(""); wxPreviewEl.hidden = true;
  wxData = null;
  setWxBusy(true);
  try {
    wxData = (await api("/api/wechat/preview", { method: "POST", body: body })) || {};
    renderWx(wxData);
  } catch (err) {
    const hint = err.payload && err.payload.hint;
    if (err.status === 422 && hint) { showWxHint(hint); setWxErr(err.payload.error || "解析失败"); }
    else { setWxErr("解析失败：" + err.message); }
  }
  setWxBusy(false);
}
async function saveWechat() {
  if (!wxData) { wxSaveHintEl.textContent = "先解析"; return; }
  const title = wxTitleEl.value.trim();
  if (!title) { setWxErr("标题不能为空。"); wxTitleEl.focus(); return; }
  setWxBusy(true);
  try {
    const res = await api("/api/wechat/save", {
      method: "POST",
      body: {
        title: title,
        author: wxData.author || "",
        published_at: wxData.published_at || "",
        source: wxData.source || wxFrom || "",
        markdown: wxData.markdown || ""
      }
    });
    if (!res || !res.id) { throw new ApiError("后端没有返回 id", 502, res); }
    const newId = res.id; closeDrawer(); resetWechat();
    await loadList();
    await selectEntry(newId);
    flash("已存为文档");
  } catch (err) {
    setWxErr("保存失败：" + err.message);
  }
  setWxBusy(false);
}

/* ---------- 书签：一键入库（主）+ 复制正文（备） ---------- */
/* 信封两个书签共用：extractor 认的四个选择器 + kb_source，结构与上一版一致。 */
const BM_ENVELOPE = "var t=(document.querySelector('#activity-name')||{}).textContent||document.title||'';" +
  "var n=(document.querySelector('#js_name')||{}).textContent||'';" +
  "var m=/var\\s+ct\\s*=\\s*\"(\\d+)\"/.exec(document.documentElement.innerHTML);" +
  "var c=(document.querySelector('#js_content')||{}).outerHTML||'';" +
  "var h='<h1 id=\"activity-name\">'+t+'</h1><div id=\"js_name\">'+n+'</div><div id=\"kb_source\">'+location.href+'</div><script>var ct = \"'+(m?m[1]:'')+'\";</'+'script>'+c;";

function bmCopyCode() {
  return "(function(){" + BM_ENVELOPE +
    "navigator.clipboard.writeText(h).then(function(){alert('已复制 '+t+' 的正文，回到 ops-kb 粘贴即可')},function(){alert('复制失败：请手动全选正文复制')})" +
    "})()";
}
function bmIngestCode(info) {
  return "(function(){" + BM_ENVELOPE +
    "fetch(" + JSON.stringify(info.base + "/api/wechat/ingest") + ",{method:'POST',headers:{'content-type':'application/json','x-kb-token':" + JSON.stringify(info.token) + "},body:JSON.stringify({url:location.href,html:h})})" +
    ".then(r=>r.json().then(d=>{if(r.ok){alert('已存入 ops-kb：'+(d.title||t))}else{alert('存入失败：'+(d.error||d.detail||'未知错误'))}}))" +
    ".catch(e=>alert('存入失败：'+e.message+'（跨域或端口未放行）'))" +
    "})()";
}

let bmInfo = null;
let bmOff = null;

function renderBookmarklet() {
  if (!bmIngestEl || !bmCopyEl) { return; }
  bmCopyEl.setAttribute("href", "javascript:" + bmCopyCode());
  const ready = !!(bmInfo && bmInfo.token);
  if (ready) { bmIngestEl.setAttribute("href", "javascript:" + bmIngestCode(bmInfo)); }
  else { bmIngestEl.setAttribute("href", "javascript:;"); }
  bmIngestEl.classList.toggle("off", !ready);
  bmIngestEl.setAttribute("draggable", ready ? "true" : "false");
  bmNoteEl.hidden = ready;
  if (!ready) {
    /* U-27：未配置是正常状态，说明写成一句可读的话，不报错 */
    const why = (bmOff && bmOff.reason) ? "：" + bmOff.reason : "（后端未返回 token）";
    const hint = (bmOff && bmOff.hint) ? " " + bmOff.hint : "可先用下面的「复制正文」书签：在公众号文章页点一下复制，再回到这里粘贴。";
    bmNoteEl.textContent = "一键入库未启用" + why + "。" + hint;
  }
}
async function loadBookmarkletInfoData() {
  try { return await api("/api/wechat/bookmarklet-info"); }
  catch (err) { return null; }
}
async function loadBookmarkInfo() {
  const data = await loadBookmarkletInfoData();
  const configured = !(data && data.configured === false);
  const base = data && data.base_url ? String(data.base_url).replace(/\/+$/, "") : "";
  if (configured && data && data.token) {
    bmInfo = { base: base, token: String(data.token) };
    bmOff = null;
  } else {
    bmInfo = null;
    bmOff = { reason: (data && data.reason) || "", hint: (data && data.hint) || "" };
  }
  renderBookmarklet();
}
function initBookmarklet() {
  if (!bmIngestEl) { return; }
  /* 在知识库自己这一页点书签没有意义（本页没有 #js_content）：拦下并提示用法 */
  bmIngestEl.addEventListener("click", function (ev) {
    ev.preventDefault();
    if (bmInfo) { flash("请把它拖到书签栏，在公众号文章页点一下"); return; }
    /* U-27：只给一句说明，不请求接口、不显示红色错误 */
    const why = (bmOff && bmOff.reason) ? "（" + bmOff.reason + "）" : "";
    const hint = (bmOff && bmOff.hint) ? "：" + bmOff.hint : "，可先用下面的「复制正文」书签。";
    flash("一键入库未启用" + why + hint);
  });
  bmCopyEl.addEventListener("click", function (ev) {
    ev.preventDefault();
    flash("请把它拖到书签栏，在公众号文章页点一下");
  });
  renderBookmarklet();
}

/* ---------- 事件绑定 / 启动 ---------- */

/* ---------- 本地 HTML 文件导入（CONTRACT §4.10） ---------- */
const htmlFileEl = $("html-file"), htmlListEl = $("html-list"), htmlErrEl = $("html-err");

function readFileText(file) {
  return new Promise(function (resolve, reject) {
    const reader = new FileReader();
    reader.onload = function () { resolve(String(reader.result || "")); };
    reader.onerror = function () { reject(new Error("读取文件失败")); };
    reader.readAsText(file, "utf-8");
  });
}

/* ---------- U-17：导入前查重（标题归一化后比对库里已有条目） ---------- */
function normTitle(s) {
  return String(s || "").replace(/\s+/g, " ").trim().toLowerCase();
}
async function existingTitles() {
  const map = new Map();
  try {
    const data = await api("/api/entries?limit=500");
    /* 列表接口的字段名是 entries；items 只是兼容旧后端 */
    ((data && (data.entries || data.items)) || []).forEach(function (it) {
      const key = normTitle(it && it.title);
      if (key) { map.set(key, it); }
    });
  } catch (err) { /* 查重读不到列表时不阻断导入 */ }
  return map;
}
/* 一次导入里的重名条目去重后交给调用方，只弹一个框 */
function duplicateTitles(existing, titles) {
  const seen = new Set(), dups = [];
  (titles || []).forEach(function (t) {
    const raw = String(t || "").trim();
    const key = normTitle(raw);
    if (!key || seen.has(key) || !existing.has(key)) { return; }
    seen.add(key); dups.push(raw);
  });
  return dups;
}
async function confirmDuplicates(dups) {
  if (!dups || !dups.length) { return true; }
  const lines = ["库里已有 " + dups.length + " 个同标题条目："];
  dups.slice(0, 8).forEach(function (t) { lines.push("· " + t); });
  if (dups.length > 8) { lines.push("… 等共 " + dups.length + " 个"); }
  lines.push("仍然导入会生成新的副本，原笔记不受影响。");
  return askConfirm({ title: "已有同标题笔记", lines: lines, ok: "仍然导入（生成新副本）", danger: false });
}
/* 从 markdown 文本猜服务端会用的标题：front-matter title → 首个 h1 → 文件名 */
function guessMdTitle(text) {
  const s = String(text || "").slice(0, 65536);
  const fm = /^---\r?\n([\s\S]*?)\r?\n---/.exec(s);
  if (fm) {
    const m = /^title:\s*(.+)$/m.exec(fm[1]);
    if (m) {
      let t = m[1].trim();
      if ((t.charAt(0) === '"' && t.slice(-1) === '"') || (t.charAt(0) === "'" && t.slice(-1) === "'")) { t = t.slice(1, -1); }
      if (t.trim()) { return t.trim(); }
    }
  }
  const lines = s.split(/\r?\n/);
  for (let i = 0; i < lines.length; i += 1) {
    const h = /^#\s+(.+)$/.exec(lines[i]);
    if (h) { return h[1].trim(); }
  }
  return "";
}
function htmlRow(name, text, id) {
  const row = el("div", { class: "batch-row " + (id ? "ok" : "error") });
  row.appendChild(el("span", { class: "batch-url", text: name }));
  row.appendChild(el("span", { class: "batch-state", text: id ? "已导入" : text }));
  if (id) {
    row.appendChild(el("button", {
      class: "chip-opt", type: "button", text: "打开",
      onclick: function () { if (typeof closeDrawer === "function") { closeDrawer(); } selectEntry(id); }
    }));
  }
  return row;
}

async function importHtmlFiles(files) {
  if (!files || !files.length || !htmlListEl) { return; }
  if (htmlErrEl) { htmlErrEl.hidden = true; }
  clear(htmlListEl);
  const pending = [];
  for (let i = 0; i < files.length; i++) {
    const file = files[i];
    try {
      const text = await readFileText(file);
      /* 先 dry 一次拿服务端标题，不落盘；dry 失败就退回文件名 */
      let title = String(file.name || "").replace(/\.[^.]+$/, "").trim();
      try {
        const dry = await api("/api/import/html", { method: "POST", body: { filename: file.name, html: text, save: false } });
        if (dry && dry.title) { title = dry.title; }
      } catch (err) { /* 忽略：查重按文件名 */ }
      pending.push({ file: file, text: text, title: title });
    } catch (err) {
      htmlListEl.appendChild(htmlRow(file.name, (err && err.message) || String(err), ""));
    }
  }
  /* 重名的文件合并成一次询问；取消只跳过重名的那些 */
  const existing = await existingTitles();
  const dups = duplicateTitles(existing, pending.map(function (p) { return p.title; }));
  const skipDup = dups.length ? !(await confirmDuplicates(dups)) : false;
  for (let i = 0; i < pending.length; i++) {
    const p = pending[i];
    if (skipDup && existing.has(normTitle(p.title))) {
      htmlListEl.appendChild(htmlRow(p.file.name, "已跳过：库里已有《" + p.title + "》", ""));
      continue;
    }
    try {
      const res = await api("/api/import/html", { method: "POST", body: { filename: p.file.name, html: p.text } });
      htmlListEl.appendChild(htmlRow(p.file.name, "", res && res.id));
    } catch (err) {
      htmlListEl.appendChild(htmlRow(p.file.name, (err && err.message) || String(err), ""));
    }
  }
  await loadEntries();
}

/* ---------- 本地文件导入：.md/.txt/.html/.pdf/.docx，单文件 70MB ---------- */
const fileInputEl = $("file-input"), fileDropEl = $("file-drop");
const fileListEl = $("file-list"), fileErrEl = $("file-err");
const FILE_MAX_BYTES = 70 * 1024 * 1024;
const FILE_MAX_LABEL = Math.round(FILE_MAX_BYTES / 1048576) + "MB";
const FILE_EXTS = [".md", ".markdown", ".txt", ".text", ".html", ".htm", ".pdf", ".docx"];

function fileExt(name) {
  const m = /\.([a-z0-9]+)$/i.exec(String(name || "").trim());
  return m ? "." + m[1].toLowerCase() : "";
}

function setFileErr(text) {
  if (!fileErrEl) { return; }
  fileErrEl.textContent = text || "";
  fileErrEl.hidden = !text;
}

function fileRow(name) {
  const row = el("div", { class: "batch-row" });
  row.appendChild(el("span", { class: "batch-url", text: name, title: name }));
  row.appendChild(el("span", { class: "batch-state", text: "上传中…" }));
  if (fileListEl) { fileListEl.appendChild(row); }
  return row;
}

/* 行内状态：kind 取 ok / error；成功时补一个「打开」 */
function fileRowState(row, kind, text, id) {
  if (!row) { return; }
  row.className = "batch-row" + (kind ? " " + kind : "");
  const stateEl = row.querySelector(".batch-state");
  if (stateEl) { stateEl.textContent = text; }
  const old = row.querySelector(".chip-opt");
  if (old) { old.remove(); }
  if (id) {
    row.appendChild(el("button", {
      class: "chip-opt", type: "button", text: "打开",
      onclick: function () { closeDrawer(); selectEntry(id); }
    }));
  }
}

async function uploadOneFile(file) {
  const row = fileRow(file.name);
  const ext = fileExt(file.name);
  if (FILE_EXTS.indexOf(ext) < 0) { fileRowState(row, "error", "不支持的类型"); return false; }
  if (file.size > FILE_MAX_BYTES) { fileRowState(row, "error", "文件过大（上限 " + FILE_MAX_LABEL + "）"); return false; }
  try {
    const res = await fetch("/api/import/file?name=" + encodeURIComponent(file.name), {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream" },
      body: file
    });
    const ctype = res.headers.get("content-type") || "";
    let data = null;
    if (ctype.indexOf("application/json") >= 0) {
      try { data = await res.json(); } catch (err) { data = null; }
    }
    if (!res.ok) {
      throw new Error((data && (data.error || data.detail)) || ("HTTP " + res.status));
    }
    const chars = (data && typeof data.chars === "number") ? data.chars : 0;
    const kind = (data && data.kind) || ext.replace(".", "");
    fileRowState(row, "ok", "已导入 · " + chars + " 字 · " + kind, data && data.id);
    return true;
  } catch (err) {
    fileRowState(row, "error", (err && err.message) || String(err));
    return false;
  }
}

/* U-17：上传前先按服务端会用的标题查重；md/txt 猜 front-matter/h1，html 用 dry 接口，其余按文件名 */
async function preflightImportFiles(list) {
  const existing = await existingTitles();
  const out = [];
  for (let i = 0; i < list.length; i++) {
    const file = list[i];
    const ext = fileExt(file.name);
    let title = String(file.name || "").replace(/\.[^.]+$/, "").trim();
    if ([".md", ".markdown", ".txt", ".text", ".html", ".htm"].indexOf(ext) >= 0) {
      try {
        const text = await readFileText(file);
        if (ext === ".html" || ext === ".htm") {
          const dry = await api("/api/import/html", { method: "POST", body: { filename: file.name, html: text, save: false } });
          if (dry && dry.title) { title = dry.title; }
        } else {
          title = guessMdTitle(text) || title;
        }
      } catch (err) { /* 读不出正文就退回文件名查重 */ }
    }
    out.push({ file: file, title: title, dup: !!normTitle(title) && existing.has(normTitle(title)) });
  }
  return out;
}
/* 逐条串行上传（不并发）；全部结束后只刷新一次列表 */
async function importFiles(files) {
  const list = Array.prototype.slice.call(files || []);
  if (!fileListEl) { return; }
  if (!list.length) { setFileErr("没有可导入的文件，请重新选择或拖入。"); return; }
  setFileErr("");
  clear(fileListEl);
  const pre = await preflightImportFiles(list);
  const dupTitles = pre.filter(function (p) { return p.dup; }).map(function (p) { return p.title; });
  const skipDup = dupTitles.length ? !(await confirmDuplicates(dupTitles)) : false;
  for (let i = 0; i < pre.length; i++) {
    const p = pre[i];
    if (skipDup && p.dup) {
      const row = fileRow(p.file.name);
      fileRowState(row, "", "已跳过：库里已有《" + p.title + "》");
      continue;
    }
    await uploadOneFile(p.file);
  }
  await loadEntries();
}

/* ---------- 批量链接导入（CONTRACT §4.9） ---------- */
const batchUrlsEl = $("batch-urls"), btnBatchEl = $("btn-batch"), batchListEl = $("batch-list"), batchErrEl = $("batch-err");
let batchTimer = null;

function batchStatusText(it) {
  if (it.status === "ok") { return "已导入"; }
  if (it.status === "skipped") { return "已存在，跳过"; }
  if (it.status === "error") { return "失败：" + (it.error || ""); }
  if (it.status === "running") { return "抓取中…"; }
  return "排队中";
}

function renderBatch(job) {
  if (!batchListEl) { return; }
  clear(batchListEl);
  if (!job) { return; }
  const stateText = job.state === "finished" ? " · 已完成"
    : (job.state === "interrupted" ? " · 已中断" : " · 进行中");
  const head = el("p", { class: "hint", text:
    "进度 " + (job.done || 0) + "/" + (job.total || 0) +
    "（成功 " + (job.ok || 0) + "，失败 " + (job.failed || 0) + "）" + stateText });
  if (job.state === "interrupted") {
    head.appendChild(el("button", {
      class: "chip-opt", type: "button", text: "继续剩余链接",
      onclick: function () { resumeBatch(job.id); }
    }));
    if (job.reason) { head.appendChild(el("span", { class: "batch-state", text: " " + job.reason })); }
  }
  batchListEl.appendChild(head);
  (job.items || []).forEach(function (it) {
    const row = el("div", { class: "batch-row " + (it.status || "") });
    row.appendChild(el("span", { class: "batch-url", text: it.url }));
    row.appendChild(el("span", { class: "batch-state", text: batchStatusText(it) }));
    if (it.entry_id) {
      row.appendChild(el("button", {
        class: "chip-opt", type: "button", text: "打开",
        onclick: function () { if (typeof closeDrawer === "function") { closeDrawer(); } selectEntry(it.entry_id); }
      }));
    }
    batchListEl.appendChild(row);
  });
}

async function resumeBatch(jobId) {
  try {
    await api("/api/batch/" + encodeURIComponent(jobId) + "/resume", { method: "POST", body: {} });
    pollBatch(jobId);
  } catch (err) {
    if (batchErrEl) { batchErrEl.hidden = false; batchErrEl.textContent = "继续失败：" + (err.message || err); }
  }
}

async function pollBatch(jobId) {
  try {
    const job = await api("/api/batch/" + encodeURIComponent(jobId));
    renderBatch(job);
    if (job && (job.state === "finished" || job.state === "interrupted")) {
      if (batchTimer) { clearTimeout(batchTimer); batchTimer = null; }
      await loadEntries();
      return;
    }
    batchTimer = setTimeout(function () { pollBatch(jobId); }, 1500);
  } catch (err) {
    if (batchErrEl) { batchErrEl.hidden = false; batchErrEl.textContent = "查询进度失败：" + (err.message || err); }
  }
}

async function startBatch() {
  if (!batchUrlsEl || !btnBatchEl) { return; }
  const text = batchUrlsEl.value || "";
  if (!text.trim()) { return; }
  if (batchErrEl) { batchErrEl.hidden = true; }
  btnBatchEl.disabled = true;
  try {
    const res = await api("/api/batch", { method: "POST", body: { text: text } });
    batchUrlsEl.value = "";
    pollBatch(res.job_id);
  } catch (err) {
    if (batchErrEl) { batchErrEl.hidden = false; batchErrEl.textContent = err.message || String(err); }
  }
  btnBatchEl.disabled = false;
}

/* ---------- 重新排版（CONTRACT §4.8） ---------- */
const reformatScrimEl = $("reformat-scrim");
const reformatBodyEl = $("reformat-body");
const reformatOkEl = $("reformat-ok");
const reformatCancelEl = $("reformat-cancel");
const btnReformat = $("btn-reformat");

function closeReformat() { if (reformatScrimEl) { reformatScrimEl.hidden = true; } }

async function startReformat() {
  const cur = state.current;
  if (!cur || !reformatScrimEl) { return; }
  try {
    const dry = await api("/api/reformat/" + encodeURIComponent(cur.id), { method: "POST", body: { dry_run: true } });
    if (!dry || !dry.changed) { flash("这条笔记已经没有可补的结构了"); return; }
    const s = dry.stats || {};
    if (reformatBodyEl) {
      reformatBodyEl.textContent = "将补上 " + (s.headings || 0) + " 个标题、" + (s.tables || 0)
        + " 张表格、" + (s.bullets || 0) + " 个列表项，并修正 " + (s.blank_before_heading || 0)
        + " 处标题空行。只加结构标记，不改写任何文字。";
    }
    reformatScrimEl.hidden = false;
    if (reformatOkEl) { reformatOkEl.focus(); }
  } catch (err) {
    flash("重新排版失败：" + (err.message || err), true);
  }
}

async function applyReformat() {
  const cur = state.current;
  closeReformat();
  if (!cur) { return; }
  try {
    const res = await api("/api/reformat/" + encodeURIComponent(cur.id), { method: "POST", body: {} });
    const s = (res && res.stats) || {};
    flash("已重新排版（标题 +" + (s.headings || 0) + " / 表格 +" + (s.tables || 0) + "）");
    await loadEntries();
    await selectEntry(cur.id);
  } catch (err) {
    flash("应用失败：" + (err.message || err), true);
  }
}

/* ---------- S35：格式工具栏（选区/取消）、分屏预览、粘贴增强 ---------- */
const ED_MODE_KEY = "kb.edmode";
let edMode = "live";
let edPreviewTimer = null;
let edSyncLock = false;

function edArea() { return bodyInputEl; }

function edSelectedLines() {
  const area = edArea();
  const start = area.selectionStart || 0;
  const end = area.selectionEnd || 0;
  const lineStart = area.value.lastIndexOf(NL, Math.max(0, start - 1)) + 1;
  let lineEnd = area.value.indexOf(NL, end);
  if (lineEnd < 0) { lineEnd = area.value.length; }
  return { start: lineStart, end: lineEnd, selStart: start, selEnd: end, text: area.value.slice(lineStart, lineEnd) };
}

function edToggleInline(mark, placeholder) {
  const area = edArea();
  const s = area.selectionStart || 0;
  const e = area.selectionEnd || 0;
  const v = area.value;
  const n = mark.length;
  if (s !== e && v.slice(s, s + n) === mark && v.slice(e - n, e) === mark) {
    const inner = v.slice(s + n, e - n);
    mdReplaceSelection(inner, inner.length);
    return;
  }
  if (s === e) {
    const inside = v.slice(Math.max(0, s - n), s) === mark && v.slice(s, s + n) === mark;
    if (inside) {
      area.setRangeText("", s - n, s + n, "end");
      area.selectionStart = area.selectionEnd = s - n;
      area.dispatchEvent(new Event("input", { bubbles: true }));
      area.focus();
      return;
    }
    mdWrap(mark, mark, placeholder || (mark === "**" ? "粗体" : (mark === "*" ? "斜体" : "代码")));
    return;
  }
  mdWrap(mark, mark, "");
}

function matchPrefix(line, prefixes) {
  for (let i = 0; i < prefixes.length; i += 1) {
    if (line.indexOf(prefixes[i]) === 0) { return prefixes[i]; }
  }
  return "";
}

function edTogglePrefix(prefixes) {
  const info = edSelectedLines();
  const lines = info.text.split(NL);
  const allHave = lines.every(function (l) { return !!matchPrefix(l, prefixes); });
  const next = lines.map(function (l) {
    const hit = matchPrefix(l, prefixes);
    if (allHave) { return l.slice(hit.length); }
    return hit ? l : (prefixes[0] + l);
  }).join(NL);
  const area = edArea();
  area.setRangeText(next, info.start, info.end, "end");
  area.selectionStart = info.start;
  area.selectionEnd = info.start + next.length;
  area.dispatchEvent(new Event("input", { bubbles: true }));
  area.focus();
}

function edHeading(level) {
  const info = edSelectedLines();
  const want = new Array(level + 1).join("#") + " ";
  const hasHeading = /^#{1,6} /;
  const next = info.text.split(NL).map(function (l) {
    if (l.indexOf(want) === 0) { return l.slice(want.length); }
    return want + l.replace(hasHeading, "");
  }).join(NL);
  const area = edArea();
  area.setRangeText(next, info.start, info.end, "end");
  area.selectionStart = info.start;
  area.selectionEnd = info.start + next.length;
  area.dispatchEvent(new Event("input", { bubbles: true }));
  area.focus();
}

function edCodeBlock(lang) {
  const area = edArea();
  const fence = String.fromCharCode(96, 96, 96);
  const s = area.selectionStart || 0;
  const e = area.selectionEnd || 0;
  const picked = area.value.slice(s, e);
  const head = fence + (lang || "bash") + NL;
  const text = head + (picked ? picked + NL : NL) + fence;
  mdReplaceSelection(text, head.length);
}

function edTable() {
  const rows = [
    "| 列1 | 列2 | 列3 |",
    "| --- | --- | --- |",
    "|  |  |  |",
    "|  |  |  |"
  ].join(NL);
  const area = edArea();
  const start = area.selectionStart || 0;
  const before = area.value.slice(0, start);
  let pad = "";
  if (before && !before.endsWith(NL + NL)) { pad = before.endsWith(NL) ? NL : NL + NL; }
  mdReplaceSelection(pad + rows + NL, pad.length + rows.length + NL.length);
}

function edSetMode(mode) {
  const aliases = { edit: "source" };
  mode = aliases[mode] || mode;
  edMode = ["live", "source", "split", "preview"].indexOf(mode) >= 0 ? mode : "live";

  const host = $("ed-split");
  if (host) { host.setAttribute("data-mode", edMode); }
  if (bodyInputEl.editor && bodyInputEl.editor.setMode) { bodyInputEl.editor.setMode(edMode); }
  Array.prototype.forEach.call(document.querySelectorAll("#ed-modes .ed-mode"), function (b) {
    b.classList.toggle("on", b.getAttribute("data-mode") === edMode);
  });
  try { localStorage.setItem(ED_MODE_KEY, edMode); } catch (err) { /* 忽略 */ }
  if (edMode === "split" || edMode === "preview") { edRenderPreview(); }
  else { const preview = $("ed-preview"); if (preview) { preview.innerHTML = ""; } }
  autoGrowBody();
}

function edRenderPreview() {
  const host = $("ed-preview");
  if (!host || !bodyInputEl) { return; }
  if (edMode !== "split" && edMode !== "preview") { host.innerHTML = ""; return; }
  const md = bodyInputEl.value || "";
  host.innerHTML = (window.KBMD && window.KBMD.render) ? window.KBMD.render(md) : "";
}

function edSchedulePreview() {
  if (edMode !== "split" && edMode !== "preview") { return; }
  if (edPreviewTimer) { clearTimeout(edPreviewTimer); }
  edPreviewTimer = setTimeout(edRenderPreview, 250);
}

function edSyncScroll(from) {
  if (edSyncLock) { return; }
  const host = $("ed-preview");
  if (!host || edMode !== "split") { return; }
  const area = bodyInputEl;
  const maxA = area.scrollHeight - area.clientHeight;
  const maxP = host.scrollHeight - host.clientHeight;
  if (maxA <= 0 || maxP <= 0) { return; }
  edSyncLock = true;
  if (from === "preview") { area.scrollTop = (host.scrollTop / maxP) * maxA; }
  else { host.scrollTop = (area.scrollTop / maxA) * maxP; }
  setTimeout(function () { edSyncLock = false; }, 40);
}

/* 粘贴增强：HTML → Markdown 的精简前端版（标题/列表/表格/代码块） */
function lookLikeMarkdown(text) {
  const t = String(text || "");
  return /(^|\n)\s*\x60\x60\x60/.test(t) || /\|\s*:?-{3,}/.test(t) || /(^|\n)\s*#{1,6}\s/.test(t);
}

function htmlToMd(html) {
  let src = String(html || "");
  if (!src.trim()) { return ""; }
  src = src.replace(/<\s*(script|style)[\s\S]*?<\s*\/\s*\1\s*>/gi, "");
  src = src.replace(/<\s*br\s*\/?>/gi, "\n");
  src = src.replace(/<\s*pre[^>]*>([\s\S]*?)<\s*\/\s*pre\s*>/gi, function (m, inner) {
    const text = inner.replace(/<\s*[^>]+>/g, "").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&").replace(/&quot;/g, '"').replace(/&#39;/g, "'");
    const fence = String.fromCharCode(96, 96, 96);
    return "\n" + fence + NL + text.replace(/^\n+|\n+$/g, "") + NL + fence + "\n";
  });
  src = src.replace(/<\s*h([1-6])[^>]*>([\s\S]*?)<\s*\/\s*h\1\s*>/gi, function (m, lvl, inner) {
    return "\n" + new Array(Number(lvl) + 1).join("#") + " " + inner.replace(/<\s*[^>]+>/g, "").trim() + "\n";
  });
  src = src.replace(/<\s*li[^>]*>([\s\S]*?)<\s*\/\s*li\s*>/gi, function (m, inner) {
    return "\n- " + inner.replace(/<\s*[^>]+>/g, "").trim();
  });
  src = src.replace(/<\s*table[\s\S]*?<\s*\/\s*table\s*>/gi, function (tbl) {
    const rows = [];
    const trRe = /<\s*tr[^>]*>([\s\S]*?)<\s*\/\s*tr\s*>/gi;
    let tr;
    while ((tr = trRe.exec(tbl))) {
      const cells = [];
      const cellRe = /<\s*(td|th)[^>]*>([\s\S]*?)<\s*\/\s*\1\s*>/gi;
      let c;
      while ((c = cellRe.exec(tr[1]))) { cells.push(c[2].replace(/<\s*[^>]+>/g, "").replace(/\|/g, "\\|").trim()); }
      if (cells.length) { rows.push("| " + cells.join(" | ") + " |"); }
    }
    if (!rows.length) { return ""; }
    const cols = rows[0].split("|").length - 2;
    const sep = "| " + Array.apply(null, Array(Math.max(1, cols))).map(function () { return "---"; }).join(" | ") + " |";
    return NL + NL + rows[0] + NL + sep + NL + rows.slice(1).join(NL) + NL;
  });
  src = src.replace(/<\s*\/\s*(p|div|li|tr|h[1-6])\s*>/gi, "\n");
  src = src.replace(/<\s*[^>]+>/g, "");
  src = src.replace(/&nbsp;/g, " ").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, "&");
  src = src.replace(/\n{3,}/g, "\n\n").replace(/[ \t]+\n/g, "\n");
  return src.trim();
}

/* ---------- 编辑工具栏 ---------- */
const NL = String.fromCharCode(10);

/* 工具栏和草稿共用同一套 Markdown 原文操作。 */
function makeBodyInputAdapter(raw) {
  const listeners = [];
  const input = {
    editor: null,
    get view() { return input.editor?.view; },
    get value() { return input.view ? input.view.state.doc.toString() : raw.value; },
    set value(text) {
      if (input.editor) { input.editor.reset(String(text ?? "")); }
      else { raw.value = text ?? ""; }
    },
    get selectionStart() { return input.view?.state.selection.main.from ?? raw.selectionStart; },
    set selectionStart(pos) { input.setSelectionRange(pos, Math.max(pos, input.selectionEnd)); },
    get selectionEnd() { return input.view?.state.selection.main.to ?? raw.selectionEnd; },
    set selectionEnd(pos) { input.setSelectionRange(Math.min(pos, input.selectionStart), pos); },
    setSelectionRange(from, to) {
      if (input.editor) { input.editor.select(from, to); }
      else { raw.setSelectionRange(from, to); }
    },
    setRangeText(text, from, to, mode) {
      if (!input.view) { raw.setRangeText(text, from, to, mode); return; }
      const insert = text.replace(/\r\n?/g, "\n");
      input.view.dispatch({
        changes: { from, to, insert },
        selection: { anchor: from + insert.length },
        scrollIntoView: true
      });
    },
    focus() { (input.view || raw).focus(); },
    get scrollTop() { return (input.view?.scrollDOM || raw).scrollTop; },
    set scrollTop(top) { (input.view?.scrollDOM || raw).scrollTop = top; },
    get scrollHeight() { return (input.view?.scrollDOM || raw).scrollHeight; },
    get clientHeight() { return (input.view?.scrollDOM || raw).clientHeight; },
    get style() { return raw.style; },
    dispatchEvent(ev) {
      // CodeMirror 的文档事务已触发 onChange，避免工具栏重复通知。
      if (!input.view) { raw.dispatchEvent(ev); }
    },
    addEventListener(type, listener, options) {
      listeners.push({ type, listener, options });
      raw.addEventListener(type, listener, options);
    },
    attach(editor) {
      const focused = document.activeElement === raw;
      const { selectionStart, selectionEnd, scrollTop } = raw;
      input.editor = editor;
      raw.hidden = true;
      listeners.forEach(function ({ type, listener, options }) {
        if (type === "input") { return; }
        const target = type === "scroll" ? editor.view.scrollDOM : editor.view.dom;
        target.addEventListener(type, listener, options);
      });
      editor.select(selectionStart, selectionEnd);
      input.scrollTop = scrollTop;
      if (focused) { input.focus(); }
    },
    notifyInput() {
      raw.dispatchEvent(new Event("input", { bubbles: true }));
    },
    get usesTextarea() { return !input.editor; }
  };
  return input;
}

/* S41 · 撤销/重做：textarea 的 .value 赋值会清空浏览器原生 undo 栈，这里自己维护 */
const ED_UNDO = { stack: [], redo: [], limit: 80, last: 0 };

function edUndoPush(force) {
  if (!bodyInputEl.usesTextarea) { return; }
  const now = Date.now();
  if (!force && now - ED_UNDO.last < 400) { return; }
  ED_UNDO.last = now;
  const v = bodyInputEl.value;
  if (ED_UNDO.stack.length && ED_UNDO.stack[ED_UNDO.stack.length - 1] === v) { return; }
  ED_UNDO.stack.push(v);
  if (ED_UNDO.stack.length > ED_UNDO.limit) { ED_UNDO.stack.shift(); }
  ED_UNDO.redo.length = 0;
}

function edUndo() {
  if (bodyInputEl.editor) { bodyInputEl.editor.undo(); bodyInputEl.focus(); return; }
  if (!ED_UNDO.stack.length) { flash("没有可撤销的操作"); return; }
  const cur = bodyInputEl.value;
  const prev = ED_UNDO.stack.pop();
  ED_UNDO.redo.push(cur);
  bodyInputEl.value = prev;
  bodyInputEl.dispatchEvent(new Event("input", { bubbles: true }));
  flash("已撤销");
}

function edRedo() {
  if (bodyInputEl.editor) { bodyInputEl.editor.redo(); bodyInputEl.focus(); return; }
  if (!ED_UNDO.redo.length) { flash("没有可重做的操作"); return; }
  ED_UNDO.stack.push(bodyInputEl.value);
  bodyInputEl.value = ED_UNDO.redo.pop();
  bodyInputEl.dispatchEvent(new Event("input", { bubbles: true }));
  flash("已重做");
}

/* S41 · 记录撤销点：输入前先存一份，Cmd+Z / Cmd+Shift+Z 走这里的栈 */
document.addEventListener("beforeinput", function (ev) {
  if (bodyInputEl.usesTextarea && ev.target === $("body-input")) { edUndoPush(false); }
}, true);
document.addEventListener("keydown", function (ev) {
  if (!bodyInputEl.usesTextarea || document.activeElement !== $("body-input")) { return; }
  if (!(ev.metaKey || ev.ctrlKey)) { return; }
  var k = String(ev.key || "").toLowerCase();
  if (k === "z" && !ev.shiftKey) { ev.preventDefault(); edUndo(); return; }
  if ((k === "z" && ev.shiftKey) || k === "y") { ev.preventDefault(); edRedo(); }
}, true);

let editorModule;
async function mountEditorCM() {
  if (bodyInputEl.editor) { return; }
  const host = $("cm-host");
  if (!host) { return; }
  let editor;
  try {
    editorModule ||= import("./vendor/markdown-editor.js");
    const { createMarkdownEditor } = await editorModule;
    if (state.mode !== "edit" || bodyInputEl.editor) { return; }
    host.hidden = false;
    editor = createMarkdownEditor(host, bodyInputEl.value, bodyInputEl.notifyInput);
    bodyInputEl.attach(editor);
    editor.setMode(edMode);
    editEl.dataset.engine = "codemirror";
  } catch (err) {
    editor?.view.destroy();
    host.hidden = true;
    console.warn("[editor] CodeMirror 加载失败，使用基础编辑器", err);
  }
}

function mdReplaceSelection(text, caret) {
  const area = bodyInputEl;
  if (!area) { return; }
  const start = area.selectionStart || 0;
  const end = area.selectionEnd || 0;
  area.setRangeText(text, start, end, "end");
  if (typeof caret === "number") { area.selectionStart = area.selectionEnd = start + caret; }
  area.dispatchEvent(new Event("input", { bubbles: true }));
  area.focus();
}

function mdWrap(before, after, placeholder) {
  const area = bodyInputEl;
  const start = area.selectionStart || 0;
  const end = area.selectionEnd || 0;
  const picked = area.value.slice(start, end) || placeholder || "";
  mdReplaceSelection(before + picked + after, before.length + picked.length);
}

function mdLinePrefix(prefix) {
  const area = bodyInputEl;
  const start = area.selectionStart || 0;
  const end = area.selectionEnd || 0;
  const lineStart = area.value.lastIndexOf(NL, Math.max(0, start - 1)) + 1;
  const block = area.value.slice(lineStart, end) || "";
  const next = block.split(NL).map(function (line) { return prefix + line; }).join(NL);
  mdReplaceSelection(next, next.length);
}

function mdInsertBlock(text) {
  const area = bodyInputEl;
  const start = area.selectionStart || 0;
  const before = area.value.slice(0, start);
  let pad = "";
  if (before && !before.endsWith(NL + NL)) { pad = before.endsWith(NL) ? NL : NL + NL; }
  mdReplaceSelection(pad + text + NL, 0);
}

async function uploadImage(file) {
  const res = await fetch("/api/upload", {
    method: "POST",
    headers: { "Content-Type": file.type || "application/octet-stream" },
    body: file
  });
  let data = {};
  try { data = await res.json(); } catch (err) { data = {}; }
  if (res.status === 401) { location.replace("/login"); throw new Error("未登录"); }
  if (!res.ok) { throw new Error(data.error || ("上传失败 HTTP " + res.status)); }
  return data.path;
}

function applyMdAction(action) {
  if (!bodyInputEl) { return; }
  if (action === "bold") { edToggleInline("**"); return; }
  if (action === "italic") { edToggleInline("*"); return; }
  if (action === "highlight") { edToggleInline("==", "高亮文字"); return; }
  if (action === "icode") { edToggleInline(String.fromCharCode(96)); return; }
  if (action === "h1") { edHeading(1); return; }
  if (action === "h2") { edHeading(2); return; }
  if (action === "h3") { edHeading(3); return; }
  if (action === "quote") { edTogglePrefix(["> "]); return; }
  if (action === "ul") { edTogglePrefix(["- ", "* ", "+ "]); return; }
  if (action === "ol") { edTogglePrefix(["1. "]); return; }
  if (action === "codeblock" || action === "code") {
    const picker = $("ed-code-lang");
    edCodeBlock(action === "code" ? "text" : (picker ? picker.value : "bash"));
    return;
  }
  if (action === "table") { edTable(); return; }
  if (action === "link") { mdWrap("[", "](https://)", "链接文字"); return; }
  if (action === "hr") { mdInsertBlock("---"); return; }
  if (action === "image") {
    const picker = $("ed-image");
    if (picker) { picker.click(); }
  }
}

const LAST_ENTRY_KEY = "kb.last";

const RECENT_ENTRIES_KEY = "kb.recentEntries";

function recentEntries() {
  try {
    const rows = JSON.parse(localStorage.getItem(RECENT_ENTRIES_KEY) || "[]");
    return Array.isArray(rows) ? rows.filter(row => row && typeof row.id === "string").slice(0, 50) : [];
  } catch (_) { return []; }
}

function rememberLastEntry(id, title) {
  if (!id) { return; }
  try {
    localStorage.setItem(LAST_ENTRY_KEY, id);
    const rows = [{ id, title: title || id, at: Date.now() }, ...recentEntries().filter(row => row.id !== id)];
    localStorage.setItem(RECENT_ENTRIES_KEY, JSON.stringify(rows.slice(0, 50)));
  } catch (_) { /* 隐私模式继续正常阅读 */ }
}

function openRecentEntries() {
  const rows = recentEntries();
  const list = el("div", { class: "recent-entries" });
  rows.forEach(function (row) {
    list.appendChild(el("button", {
      class: "home-item", type: "button", onclick: function () { closeModal(); goEntry(row.id); }
    }, [
      el("span", { class: "home-item-t", text: row.title || row.id }),
      el("time", { class: "home-item-m", text: wbkFmtTime(row.at) })
    ]));
  });
  openModal("最近浏览", rows.length ? [list] : [el("p", { text: "本设备暂无阅读记录。" })], [
    el("button", { class: "btn-mini", type: "button", text: "关闭", onclick: closeModal })
  ]);
}

function lastEntryId() {
  try { return localStorage.getItem(LAST_ENTRY_KEY) || ""; } catch (err) { return ""; }
}

/* ---------- 阅读背景 ---------- */
const BACKDROPS = [
  ["paper", "#f8f7f5", "米白"],
  ["plain", "#ffffff", "素白"],
  ["warm", "#faf5e9", "暖黄"],
  ["sage", "#f1f4f0", "灰绿"],
  ["sky", "#f2f6fb", "淡蓝"],
  ["night", "#17171a", "夜间"]
];
const BG_KEY = "kb.bg";
const btnBg = $("btn-bg"), bgPopEl = $("bgpop"), bgSwatchesEl = $("bg-swatches");

function applyBackdrop(name) {
  const found = BACKDROPS.some(function (row) { return row[0] === name; }) ? name : "paper";
  document.documentElement.setAttribute("data-bg", found);
  try { localStorage.setItem(BG_KEY, found); } catch (err) { /* 忽略 */ }
  if (bgSwatchesEl) {
    Array.prototype.forEach.call(bgSwatchesEl.children, function (node) {
      node.classList.toggle("on", node.getAttribute("data-bg") === found);
    });
  }
  if (btnBg) { btnBg.title = "背景：" + ((BACKDROPS.filter(function (r) { return r[0] === found; })[0] || [])[2] || ""); }
}

function buildBackdrops() {
  if (!bgSwatchesEl) { return; }
  clear(bgSwatchesEl);
  BACKDROPS.forEach(function (row) {
    const node = el("button", { class: "bg-swatch", type: "button", "data-bg": row[0],
      style: "background:" + row[1], text: row[2] });
    node.addEventListener("click", function () { applyBackdrop(row[0]); });
    bgSwatchesEl.appendChild(node);
  });
}

function initBackdrop() {
  /* 浮层必须挂在 body 上：顶栏有 z-index，浮层放在里面会被大纲栏盖住 */
  if (bgPopEl && bgPopEl.parentNode !== document.body) { document.body.appendChild(bgPopEl); }
  let saved = "plain";
  try { saved = localStorage.getItem(BG_KEY) || "plain"; } catch (err) { saved = "plain"; }
  applyBackdrop(saved);
  buildBackdrops();
  if (btnBg && bgPopEl) {
    btnBg.addEventListener("click", function (ev) {
      ev.stopPropagation();
      const r = btnBg.getBoundingClientRect();
      bgPopEl.hidden = !bgPopEl.hidden;
      bgPopEl.style.top = Math.round(r.bottom + 8) + "px";
      bgPopEl.style.left = Math.round(Math.max(8, Math.min(r.left, window.innerWidth - 250))) + "px";
    });
    document.addEventListener("click", function (ev) {
      if (bgPopEl.hidden) { return; }
      if (bgPopEl.contains(ev.target) || ev.target === btnBg) { return; }
      bgPopEl.hidden = true;
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && !bgPopEl.hidden) { bgPopEl.hidden = true; }
    });
  }
}

/* ---------- 阅读位置记忆（同一篇下次打开回到上次位置） ---------- */
const PROGRESS_KEY = "kb.progress";
let progressMap = {};
let resumePillEl = null;
let resumePillTimer = null;

function loadProgress() {
  try {
    progressMap = JSON.parse(localStorage.getItem(PROGRESS_KEY) || "{}") || {};
  } catch (err) { progressMap = {}; }
}
function saveProgress() {
  try { localStorage.setItem(PROGRESS_KEY, JSON.stringify(progressMap)); } catch (err) { /* 忽略 */ }
}
function scrollRatio() {
  const max = midEl.scrollHeight - midEl.clientHeight;
  if (max <= 0) { return 0; }
  return Math.min(1, Math.max(0, midEl.scrollTop / max));
}
function rememberScroll() {
  const cur = state.current;
  if (!cur || state.mode !== "read") { return; }
  const max = midEl.scrollHeight - midEl.clientHeight;
  const nearBottom = max > 0 && midEl.scrollTop >= max - 48;
  const ratio = scrollRatio();
  if (nearBottom || ratio < 0.02) {
    if (progressMap[cur.id]) { delete progressMap[cur.id]; saveProgress(); }
    return;
  }
  progressMap[cur.id] = { ratio: ratio, at: Date.now() };
  saveProgress();
}
function hideResumePill() {
  if (resumePillTimer) { clearTimeout(resumePillTimer); resumePillTimer = null; }
  if (resumePillEl) { resumePillEl.remove(); resumePillEl = null; }
}
function showResumePill(ratio) {
  hideResumePill();
  const pct = Math.round(ratio * 100);
  resumePillEl = el("button", { class: "resume-pill", type: "button",
    text: "已回到上次位置 " + pct + "% · 回到顶部",
    onclick: function () { midEl.scrollTo({ top: 0, behavior: "smooth" }); hideResumePill(); } });
  document.body.appendChild(resumePillEl);
  resumePillTimer = setTimeout(hideResumePill, 6000);
}
let restoreToken = 0;
function restoreScroll(id) {
  const rec = progressMap[id];
  const token = ++restoreToken;
  if (!rec || !rec.ratio) { return; }
  /* 正文插进 DOM 后高度是渐进长出来的（懒渲染/大文档尤其明显）：
     一直重试到高度稳定，再确认一次落点，之后才提示「已回到上次位置」。
     期间只要用户自己滚了，就立刻放弃，绝不把人拽回去。 */
  let tries = 0, lastMax = 0, stable = 0, expected = -1;
  const attempt = function () {
    if (token !== restoreToken) { return; }                     /* 已切到别的笔记 */
    if (expected >= 0 && Math.abs(midEl.scrollTop - expected) > 240) { return; } /* 用户自己动了 */
    let max = 0;
    try { max = midEl.scrollHeight - midEl.clientHeight; } catch (err) { return; }
    if (max > 0) {
      expected = Math.round(rec.ratio * max);
      midEl.scrollTop = expected;
      if (max === lastMax) { stable += 1; } else { stable = 0; lastMax = max; }
      if (stable >= 2) { showResumePill(rec.ratio); return; }
    }
    tries += 1;
    if (tries < 60) { setTimeout(attempt, 60); } else if (max > 0) { showResumePill(rec.ratio); }
  };
  attempt();
}

/* ---------- 粘贴转换（CONTRACT §4.7） ---------- */

function clipboardPayload(ev) {
  var dt = ev.clipboardData;
  if (!dt) { return null; }
  var html = "";
  try { html = dt.getData("text/html") || ""; } catch (e) { html = ""; }
  var text = "";
  try { text = dt.getData("text/plain") || ""; } catch (e) { text = ""; }
  if (!html && !text) { return null; }
  return { html: html, text: text };
}

function looksMarkdown(t) {
  return /(^|\n)\s*#{1,6}\s/.test(t) || /(^|\n)\s*\x60\x60\x60/.test(t) ||
    /(^|\n)\s*-\s/.test(t) || (t.match(/\|/g) || []).length >= 2;
}

function worthConverting(payload) {
  if (!payload) { return false; }
  if (payload.html && payload.html.trim()) { return true; }
  var t = payload.text || "";
  if (!t.trim()) { return false; }
  if (looksMarkdown(t)) { return false; }      /* 已经是 markdown：走原生粘贴 */
  var lines = t.split(/\r?\n/).filter(function (l) { return l.trim(); });
  if (lines.length < 3) { return false; }      /* 单行/两行：没有结构可还原 */
  var numbered = 0, bullets = 0, short = 0, indented = 0;
  lines.forEach(function (l) {
    if (/^\s*(\d+[.、)．]|[一二三四五六七八九十]+、)/.test(l)) { numbered += 1; }
    if (/^\s*[-*+•·]\s/.test(l)) { bullets += 1; }
    if (/^(\s{2,}|\t)/.test(l)) { indented += 1; }
    if (l.trim().length <= 30 && !/[。，；！？]/.test(l)) { short += 1; }
  });
  return numbered >= 2 || bullets >= 2 || indented >= 2 || (short >= 2 && lines.length >= 3);
}

function pasteSummary(stats, warnings) {
  if (!stats) { return "已按 Markdown 排版"; }
  var bits = [];
  if (stats.headings) { bits.push(stats.headings + " 个标题"); }
  if (stats.lists) { bits.push(stats.lists + " 个列表"); }
  if (!bits.length && warnings && warnings.length) { return warnings[0]; }
  return bits.length ? "已按 Markdown 排版（" + bits.join(" / ") + "）" : "已按 Markdown 排版";
}

function firstLineAsTitle(markdown) {
  var lines = String(markdown || "").split(/\r?\n/);
  for (var i = 0; i < lines.length; i++) {
    var t = lines[i].replace(/^#{1,6}\s+/, "").trim();
    if (t) { return t.slice(0, 60); }
  }
  return "粘贴笔记";
}

async function convertPaste(payload) {
  return api("/api/ingest/text", {
    method: "POST",
    body: { text: payload.text || "", html: payload.html || "" }
  });
}

function insertAtCaret(area, text) {
  var start = area.selectionStart || 0;
  var end = area.selectionEnd || 0;
  area.setRangeText(text, start, end, "end");
  area.dispatchEvent(new Event("input", { bubbles: true }));
}

function autoGrowQuick() {
  quickEl.style.height = "auto";
  quickEl.style.height = Math.min(84, Math.max(36, quickEl.scrollHeight)) + "px";
}

/* 速记框：第一行是标题，所以把转换结果里的首个标题行去掉再插入 */
function onQuickPaste(ev) {
  var payload = clipboardPayload(ev);
  if (!worthConverting(payload)) { return; }
  ev.preventDefault();
  convertPaste(payload).then(function (res) {
    var md = (res && res.markdown) || "";
    if (!md.trim()) { throw new Error("empty"); }
    var body = md.replace(/^\s*#{1,6}\s+[^\n]*(\r?\n)+/, "");
    insertAtCaret(quickEl, body.trim() ? body : md);
    autoGrowQuick();
    flash(pasteSummary(res.stats, res.warnings), false, 2000);
  }).catch(function () {
    if (payload.text) { insertAtCaret(quickEl, payload.text); autoGrowQuick(); }
    flash("转换失败，按原样粘贴", true, 2000);
  });
}

function onEditorPaste(ev) {
  const area = bodyInputEl;
  const entry = state.current;
  var dt = ev.clipboardData;
  var files = dt && dt.files ? Array.prototype.slice.call(dt.files) : [];
  var img = files.filter(function (f) { return /^image\//.test(f.type || ""); })[0];
  if (img) {
    ev.preventDefault();
    uploadImage(img).then(function (path) {
      if (state.current !== entry || state.mode !== "edit") { return; }
      if (!path) { throw new Error("上传没有返回 path"); }
      insertAtCaret(area, "![](" + path + ")");
      flash("图片已插入");
    }).catch(function (err) { flash("图片上传失败：" + err.message, true); });
    return;
  }
  var payload = clipboardPayload(ev);
  if (!payload || (!payload.html && !payload.text)) { return; }
  if (lookLikeMarkdown(payload.text)) { return; }
  if (!payload.html || !payload.html.trim()) { return; }
  var md = "";
  try { md = htmlToMd(payload.html); } catch (err) { md = ""; }
  if (!md.trim()) { return; }
  ev.preventDefault();
  insertAtCaret(area, md);
  flash("已按 Markdown 粘贴");
}

function bindEvents() {
  const btnHome = $("btn-home");
  if (btnHome) { btnHome.addEventListener("click", function () { showHome(); }); }
  const brandEl = document.querySelector(".brand-name");
  if (brandEl) {
    brandEl.style.cursor = "pointer";
    brandEl.addEventListener("click", function () { showHome(); });
  }
  loadProgress();
  let scrollTimer = null;
  midEl.addEventListener("scroll", function () {
    if (scrollTimer) { return; }
    scrollTimer = setTimeout(function () { scrollTimer = null; rememberScroll(); }, 200);
  });
  window.addEventListener("beforeunload", function (ev) {
    rememberScroll();
    /* P0：刷新/关标签页也不许静默丢内容——草稿先落盘，再让浏览器拦一下 */
    writeDraftNow();
    if (hasUnsaved()) { ev.preventDefault(); ev.returnValue = ""; return ""; }
  });
  /* pagehide 兜底：手机上切后台/直接关标签页不一定走 beforeunload */
  window.addEventListener("pagehide", function () { writeDraftNow(); });
  newBtn.addEventListener("click", function (ev) {
    ev.stopPropagation();
    /* 左键也走类型菜单（右键/长按同一个），不再静默落成 scratch */
    if (tplMenuEl.hidden) { openTplMenu(); } else { closeTplMenu(); }
  });
  /* 模板菜单：右键或长按「新建」*/
  newBtn.addEventListener("contextmenu", function (ev) {
    ev.preventDefault();
    if (tplMenuEl.hidden) { openTplMenu(); } else { closeTplMenu(); }
  });
  document.addEventListener("click", function (ev) {
    if (tplMenuEl.hidden) { return; }
    const uiMoreEl = document.getElementById("ui-more");
    if (tplMenuEl.contains(ev.target) || newBtn.contains(ev.target) || (uiMoreEl && uiMoreEl.contains(ev.target))) { return; }
    closeTplMenu();
  });
  btnToc.addEventListener("click", toggleToc);
  if (railHomeEl) { railHomeEl.addEventListener("click", function () { goHash("#/home"); }); }
  if (railAllEl) {
    railAllEl.addEventListener("click", function () {
      uiChip = "all";
      state.filter.status = [];
      if (state.compFilter) { state.compFilter = null; renderCompChip(); }
      if (pinnedOnly) { pinnedOnly = false; if (railFavEl) { railFavEl.classList.remove("on"); } }
      uiSyncChips();
      uiSyncTypeNav();
      selectFolder(null);
    });
  }
  const todoPillEl = $("todo-pill"), healthPillEl = $("health-pill"), aiPillEl = $("ai-pill");
  if (todoPillEl) { todoPillEl.addEventListener("click", function () { todoData = null; goHash("#/todos"); }); }
  if (healthPillEl) { healthPillEl.addEventListener("click", function () { refreshPills(); }); }
  if (aiPillEl) { aiPillEl.addEventListener("click", function () { openAsk(); }); }
  if (aiPillEl && aiPillEl.parentNode) {
    let aiSwitchEl = $("ai-switch");
    if (!aiSwitchEl) {
      aiSwitchEl = el("button", {
        class: "pill", id: "ai-switch", type: "button", text: "AI 开",
        title: "AI 外发总开关（读 /var/lib/kb/ai.disabled）",
      });
      aiPillEl.parentNode.insertBefore(aiSwitchEl, aiPillEl.nextSibling);
    }
    aiSwitchEl.addEventListener("click", function (ev) { ev.stopPropagation(); toggleAi(); });
    updateAiSwitch();
  }
  if (railFavEl) { railFavEl.addEventListener("click", togglePinnedOnly); }
  if (btnPinEl) { btnPinEl.addEventListener("click", togglePin); }
  const graphBtnEl = $("btn-graph");
  if (graphBtnEl) { graphBtnEl.addEventListener("click", openEntryGraph); }
  if (btnAiDraftEl) { btnAiDraftEl.addEventListener("click", runAiDraft); }
  if (railTodosEl) { railTodosEl.addEventListener("click", function () { todoData = null; goHash("#/todos"); }); }
  $("ui-nav-tags").addEventListener("click", openTagManager);
  $("ui-nav-recent").addEventListener("click", openRecentEntries);
  const activityNavEl = $("ui-nav-activity");
  if (activityNavEl) { activityNavEl.addEventListener("click", openActivityLog); }
  if (railAuditEl) { railAuditEl.addEventListener("click", function () { auditData = null; goHash("#/audit"); }); }
  if (railHelpEl) {
    railHelpEl.addEventListener("click", function () { flash(shortcut("K") + " 搜索 · E 编辑 · " + shortcut("S") + " 保存 · Esc 退出 · [ ] 调宽", false, 3000); });
  }
  if (railSettingsEl) {
    railSettingsEl.addEventListener("click", openSettings);
  }
  const settingsMaskEl = document.getElementById("settings-mask");
  if (settingsMaskEl) { settingsMaskEl.addEventListener("click", closeSettings); }
  const settingsCloseEl = document.getElementById("settings-close");
  if (settingsCloseEl) { settingsCloseEl.addEventListener("click", closeSettings); }
  document.addEventListener("keydown", function (ev) {
    if (!settingsModalVisible()) { return; }
    if (ev.key === "Escape") { ev.preventDefault(); closeSettings(); return; }
    if (ev.key === "Tab") { settingsTrapFocus(ev); }
  });
  window.addEventListener("resize", syncTocAuto);
  btnExportMd.addEventListener("click", function () { exportOne("md"); });
  btnExportHtml.addEventListener("click", function () { exportOne("html"); });
  btnExportZip.addEventListener("click", exportAll);
  let tocFrame = 0;
  if (midEl) {
    /* 每帧最多算一次：syncTocActive 要对全部标题做 getBoundingClientRect，滚动时逐事件调用会强制反复布局 */
    midEl.addEventListener("scroll", function () {
      lastUserScroll = Date.now();
      if (tocEl.hidden || tocFrame) { return; }
      tocFrame = requestAnimationFrame(function () { tocFrame = 0; syncTocActive(); });
    }, { passive: true });
  }
  quickEl.addEventListener("input", autoGrowQuick);
  quickEl.addEventListener("keydown", function (ev) {
    if (ev.key !== "Enter" || ev.shiftKey || ev.isComposing) { return; }
    ev.preventDefault(); createScratch(quickEl.value);
  });
  /* 左栏搜索框不再单独过滤：输入即打开同一个搜索浮层 */
  quickEl.addEventListener("paste", function (ev) { onQuickPaste(ev); });
  bodyInputEl.addEventListener("paste", onEditorPaste, true);
  searchEl.addEventListener("input", function () { openSearch(searchEl.value); });
  searchEl.addEventListener("keydown", function (ev) {
    if (ev.key !== "Enter") { return; }
    ev.preventDefault(); openSearch(searchEl.value);
  });
  searchInputEl.addEventListener("input", function () { scheduleSearch(); });
  /* 方向键/Enter 绑在浮层上（焦点在输入框或结果项都生效）；Enter 只接管输入框，避免抢按钮的原生激活 */
  searchPopEl.addEventListener("keydown", function (ev) {
    if (ev.key === "ArrowDown") { ev.preventDefault(); setSearchSel(sq.sel + 1); return; }
    if (ev.key === "ArrowUp") { ev.preventDefault(); setSearchSel(sq.sel - 1); return; }
    if (ev.key === "Enter" && ev.target === searchInputEl) { ev.preventDefault(); openSearchResult(sq.sel); }
  });
  searchScrimEl.addEventListener("click", closeSearch);
  btnAsk.addEventListener("click", function () { if (aiPanelOpen()) { closeAsk(); } else { openAsk(); } });
  if (aiCloseEl) { aiCloseEl.addEventListener("click", closeAsk); }
  const aiNewBtnEl = $("ai-new");
  if (aiNewBtnEl) { aiNewBtnEl.addEventListener("click", newAiSession); }
  if (aiFormEl) { aiFormEl.addEventListener("submit", function (ev) { ev.preventDefault(); runAsk(); }); }
  /* W1：Enter 发送、Shift+Enter 换行；快捷提问 chip 直接发问 */
  if (aiInputEl) {
    aiInputEl.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); runAsk(); }
    });
  }
  document.querySelectorAll(".ai-q-chip").forEach(function (b) {
    b.addEventListener("click", function () {
      if (!aiInputEl || ai.askBusy) { return; }
      aiInputEl.value = b.getAttribute("data-q") || b.textContent || "";
      runAsk();
    });
  });

  btnEdit.addEventListener("click", function () { setMode("edit"); });
  $("doc-edit").addEventListener("click", function () { btnEdit.click(); });
  $("top-settings").addEventListener("click", openSettings);
  btnCancel.addEventListener("click", async function () {
    if (await guardDirty("esc")) { setMode("read"); }
  });
  btnSave.addEventListener("click", saveEntry);
  titleInputEl.addEventListener("input", function () { state.dirty = true; updateEditHint(); scheduleDraft(); });
  titleInputEl.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); bodyInputEl.focus(); } });
  bodyInputEl.addEventListener("input", function () { state.dirty = true; updateEditHint(); autoGrowBody(); scheduleDraft(); edSchedulePreview(); });
  bodyInputEl.addEventListener("scroll", function () { edSyncScroll("edit"); }, { passive: true });
  const edPreviewHost = $("ed-preview");
  if (edPreviewHost) { edPreviewHost.addEventListener("scroll", function () { edSyncScroll("preview"); }, { passive: true }); }
  const edModesEl = $("ed-modes");
  if (edModesEl) {
    edModesEl.addEventListener("click", function (ev) {
      const b = ev.target && ev.target.closest ? ev.target.closest(".ed-mode") : null;
      if (b) { edSetMode(b.getAttribute("data-mode")); }
    });
  }
  if (edFolderBtn) { edFolderBtn.addEventListener("click", openMoveDialog); }
  window.addEventListener("resize", function () { if (state.mode === "edit") { autoGrowBody(); } });

  const edToolbar = $("ed-toolbar");
  if (edToolbar) {
    edToolbar.addEventListener("click", function (ev) {
      const btn = ev.target && ev.target.closest ? ev.target.closest("[data-md]") : null;
      if (!btn) { return; }
      ev.preventDefault();
      const act = btn.getAttribute("data-md");
      if (act === "undo") { edUndo(); return; }
      if (act === "redo") { edRedo(); return; }
      edUndoPush(true);
      applyMdAction(act);
    });
  }
  const edImage = $("ed-image");
  if (edImage) {
    edImage.addEventListener("change", async function () {
      const file = edImage.files && edImage.files[0];
      if (!file) { return; }
      const entry = state.current;
      try {
        const path = await uploadImage(file);
        if (state.current !== entry || state.mode !== "edit") { return; }
        const imageMarkdown = "![](" + path + ")";
        // 追加换行并把光标放到下一行，图片在编辑区中立即折叠为内嵌预览。
        mdReplaceSelection(imageMarkdown + NL, imageMarkdown.length + NL.length);
        flash("图片已插入");
      } catch (err) {
        flash("图片上传失败：" + (err.message || err), true);
      } finally { edImage.value = ""; }
    });
  }
  if (bodyInputEl) {
    bodyInputEl.addEventListener("keydown", function (ev) {
      if (ev.isComposing || ev.defaultPrevented) { return; }
      if (ev.key === "Tab" && bodyInputEl.usesTextarea) {
        ev.preventDefault();
        const a = bodyInputEl;
        a.setRangeText("  ", a.selectionStart || 0, a.selectionEnd || 0, "end");
        a.dispatchEvent(new Event("input", { bubbles: true }));
        return;
      }
      if (!(ev.metaKey || ev.ctrlKey)) { return; }
      const key = (ev.key || "").toLowerCase();
      if (ev.shiftKey && key === "h") { ev.preventDefault(); ev.stopPropagation(); applyMdAction("highlight"); return; }
      if (ev.shiftKey && key === "c") { ev.preventDefault(); ev.stopPropagation(); applyMdAction("codeblock"); return; }
      if (key === "b") { ev.preventDefault(); ev.stopPropagation(); applyMdAction("bold"); }
      else if (key === "i") { ev.preventDefault(); ev.stopPropagation(); applyMdAction("italic"); }
      else if (key === "k") { ev.preventDefault(); ev.stopPropagation(); applyMdAction("link"); }
    }, true);
  }
  btnDelete.addEventListener("click", openConfirm);
  if (btnBatchEl) { btnBatchEl.addEventListener("click", startBatch); }
  if (htmlFileEl) { htmlFileEl.addEventListener("change", function () { importHtmlFiles(htmlFileEl.files); }); }
  if (tabHtml) { tabHtml.addEventListener("click", function () { setDrawerTab("html"); }); }
  if (fileInputEl) {
    fileInputEl.addEventListener("change", function () {
      const picked = Array.prototype.slice.call(fileInputEl.files || []);
      fileInputEl.value = "";
      importFiles(picked);
    });
  }
  if (fileDropEl) {
    ["dragenter", "dragover"].forEach(function (evName) {
      fileDropEl.addEventListener(evName, function (ev) {
        ev.preventDefault(); ev.stopPropagation();
        fileDropEl.classList.add("on");
      });
    });
    ["dragleave", "drop"].forEach(function (evName) {
      fileDropEl.addEventListener(evName, function (ev) {
        ev.preventDefault(); ev.stopPropagation();
        fileDropEl.classList.remove("on");
      });
    });
    fileDropEl.addEventListener("drop", function (ev) {
      importFiles((ev.dataTransfer && ev.dataTransfer.files) || []);
    });
    fileDropEl.addEventListener("click", function () { if (fileInputEl) { fileInputEl.click(); } });
  }
  if (tabFiles) { tabFiles.addEventListener("click", function () { setDrawerTab("files"); }); }
  if (btnReformat) { btnReformat.addEventListener("click", startReformat); }
  if (reformatOkEl) { reformatOkEl.addEventListener("click", applyReformat); }
  if (reformatCancelEl) { reformatCancelEl.addEventListener("click", closeReformat); }
  if (reformatScrimEl) { reformatScrimEl.addEventListener("click", function (ev) { if (ev.target === reformatScrimEl) { closeReformat(); } }); }
  confirmCancelEl.addEventListener("click", function () { closeConfirm(); });
  confirmOkEl.addEventListener("click", function () {
    const fn = confirmAction;
    /* askConfirm 的 Promise 先以 true 收口，再关层，避免 closeConfirm 补一个 false */
    const done = confirmResolve;
    confirmResolve = null;
    if (done) { done(true); }
    if (fn) { confirmAction = null; closeConfirm(false); fn(); }
    else { deleteEntry(); }
  });
  confirmScrimEl.addEventListener("click", function (ev) { if (ev.target === confirmScrimEl) { closeConfirm(); } });
  /* P0 未保存守卫层：点遮罩 = 取消（零副作用） */
  guardSaveEl.addEventListener("click", function () { resolveGuard("save"); });
  guardDiscardEl.addEventListener("click", function () { resolveGuard("discard"); });
  guardCancelEl.addEventListener("click", function () { resolveGuard("cancel"); });
  guardScrimEl.addEventListener("click", function (ev) { if (ev.target === guardScrimEl) { resolveGuard("cancel"); } });
  /* v19 FE-1：草稿拦截 / 双栏差异 / 保存冲突 —— 遮罩点击一律「取消」，都不动草稿 */
  draftPromptRestoreEl.addEventListener("click", draftPromptRestore);
  draftPromptDiffEl.addEventListener("click", draftPromptDiff);
  draftPromptDiscardEl.addEventListener("click", draftPromptDiscard);
  draftScrimEl.addEventListener("click", function (ev) { if (ev.target === draftScrimEl) { closeDraftPrompt(); } });
  draftDiffApplyEl.addEventListener("click", draftDiffApply);
  draftDiffCloseEl.addEventListener("click", function () { closeDraftDiff(); });
  if (draftDiffXEl) { draftDiffXEl.addEventListener("click", function () { closeDraftDiff(); }); }
  draftDiffScrimEl.addEventListener("click", function (ev) { if (ev.target === draftDiffScrimEl) { closeDraftDiff(); } });
  conflictOverwriteEl.addEventListener("click", conflictOverwrite);
  conflictCopyEl.addEventListener("click", conflictCopy);
  conflictDiffEl.addEventListener("click", conflictDiff);
  conflictScrimEl.addEventListener("click", function (ev) { if (ev.target === conflictScrimEl) { closeConflict(); } });

  draftRestoreEl.addEventListener("click", restoreDraft);
  draftDiscardEl.addEventListener("click", discardDraft);
  btnTrash.addEventListener("click", openTrash);
  modalCloseEl.addEventListener("click", closeModal);
  modalScrimEl.addEventListener("click", closeModal);
  bindCodeCopy(bodyEl);
  bindCodeCopy(wxMdEl);
  btnImport.addEventListener("click", openDrawer);
  btnInfo.addEventListener("click", toggleInfo);
  const btnSum = $("btn-summarize");
  if (btnSum) { btnSum.addEventListener("click", function () {
    if (infoDrawerEl && !infoDrawerEl.classList.contains("open")) { toggleInfo(); }
    if (typeof runSummarize === "function") { runSummarize(); }
  }); }
  infoCloseEl.addEventListener("click", closeInfo);
  if (listCloseEl) { listCloseEl.addEventListener("click", closeListPanel); }
  /* 「笔记」按钮：面板开着就先收起面板，再按原逻辑开/关抽屉 */
  btnMenu.addEventListener("click", function () {
    /* 窄屏：抽屉；桌面：折叠/展开左栏 */
    if (!drawerMedia()) {
      setSideCollapsed(!document.documentElement.classList.contains("side-collapsed"));
      return;
    }
    if (listEl.classList.contains("open")) { closeListPanel(); }
    if (sideEl.classList.contains("open")) { closeListDrawer(); } else { openListDrawer(); }
  });
  readEl.addEventListener("dblclick", function (ev) {
    if (ev.target && ev.target.closest && ev.target.closest("a")) { return; }
    var host = ev.target && ev.target.closest ? ev.target.closest("#body > *") : null;
    state.editAnchorIndex = blockIndexOf(host);
    state.pendingCaret = caretForElement(host);
    setMode("edit");
  });
  drawerCloseEl.addEventListener("click", closeDrawer);
  scrimEl.addEventListener("click", closeOverlays);
  parseBtn.addEventListener("click", doParse);
  impSaveBtn.addEventListener("click", doImport);

  tabTranscript.addEventListener("click", function () { setDrawerTab("transcript"); });
  tabWechat.addEventListener("click", function () { setDrawerTab("wechat"); });
  if (tabBatch) { tabBatch.addEventListener("click", function () { setDrawerTab("batch"); }); }
  wxModeEl.addEventListener("click", function (ev) {
    const seg = ev.target && ev.target.closest ? ev.target.closest(".seg") : null;
    if (seg) { setWxMode(seg.dataset.mode); }
  });
  wxHtmlEl.addEventListener("paste", function (ev) {
    onWxPaste(ev);
    /* 等默认文本落进 textarea 再判断：整段只有 URL 就自动改走「文章链接」 */ setTimeout(function () { if (isBareUrl(wxHtmlEl.value)) { divertToUrl(wxHtmlEl.value); } }, 0);
  });
  wxHtmlEl.addEventListener("input", function () { wxHtml = null; wxParseHintEl.textContent = "粘贴后点解析；富文本会优先用剪贴板 HTML"; });
  wxParseBtn.addEventListener("click", parseWechat);
  wxTryBtn.addEventListener("click", parseWechat);
  wxSaveBtn.addEventListener("click", saveWechat);
  wxUrlEl.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); parseWechat(); } });
  pasteEl.addEventListener("keydown", function (ev) { if ((ev.ctrlKey || ev.metaKey) && ev.key === "Enter") { ev.preventDefault(); doParse(); } });

  document.addEventListener("keydown", function (ev) {
    if (ev.defaultPrevented || ev.isComposing) { return; }
    if (ev.key === "Escape") {
      if (closeTocSheet()) { return; }
      if (!draftDiffScrimEl.hidden) { closeDraftDiff(); return; }
      if (!draftScrimEl.hidden) { closeDraftPrompt(); return; }
      if (!conflictScrimEl.hidden) { closeConflict(); return; }
      if (!guardScrimEl.hidden) { resolveGuard("cancel"); return; }
      if (!tplMenuEl.hidden) { closeTplMenu(); return; }
      if (!modalEl.hidden) { closeModal(); return; }
      if (wbkIsOpen()) {
        if (wbEl.classList.contains("is-ctx") || wbEl.classList.contains("is-hist")) { wbkCloseDrawers(); } else { wbkClose(); }
        return;
      }
      if (aiPanelOpen()) { closeAsk(); return; }
      if (!searchPopEl.hidden) { closeSearch(); return; }
      if (!wpopEl.hidden) { closeWidthPop(true); return; }
      if (!confirmScrimEl.hidden) { closeConfirm(); return; }
      if (listEl.classList.contains("open")) { closeListPanel(); return; }
      if (infoDrawerEl.classList.contains("open") || sideEl.classList.contains("open") || drawerEl.classList.contains("open")) { closeOverlays(); return; }
      if (state.mode === "edit") {
        /* P0：Esc 退出编辑前先问一句，不许静默丢掉输入 */
        guardDirty("esc").then(function (ok) { if (ok) { setMode("read"); } });
      }
      return;
    }
    const meta = ev.metaKey || ev.ctrlKey;
    const typing = ev.target?.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(ev.target?.tagName || "");
    if (meta && (ev.key === "s" || ev.key === "S")) { ev.preventDefault(); if (state.mode === "edit") { saveEntry(); } return; }
    if (meta && (ev.key === "k" || ev.key === "K")) { ev.preventDefault(); openSearch(); return; }
    if (meta && (ev.key === "j" || ev.key === "J")) { ev.preventDefault(); if (aiPanelOpen()) { closeAsk(); } else { openAsk(); } return; }
    if (ev.altKey && ev.key === "1") { ev.preventDefault(); toggleInfo(); return; }
    if (!meta && !ev.altKey && !typing && (ev.key === "]" || ev.key === "[")) {
      ev.preventDefault(); nudgeWidth(ev.key === "]" ? 40 : -40); return;
    }
    if (!meta && !ev.altKey && !typing && (ev.key === "e" || ev.key === "E")) {
      /* setMode("edit") 会聚焦标题输入框；不拦默认动作的话这一下按键会落进刚聚焦的 input */
      ev.preventDefault(); setMode("edit");
    }
  });

  document.addEventListener("keydown", function (ev) {
    if (!(ev.ctrlKey || ev.metaKey) || ev.key !== "Enter") { return; }
    if (drawerEl.classList.contains("open") || state.mode !== "edit") { return; }
    ev.preventDefault(); saveEntry();
  });

  /* 地址栏、后退键、代码里的 hash 写入，全走同一个入口 */
  window.addEventListener("hashchange", function () { applyView(); });
  window.addEventListener("popstate", function () { applyView(); });
}
/* =====================================================================
   路由层（P1）：URL 是视图的唯一真相来源
   #/home · #/list[?type=..&folder=..] · #/components[/<名>] · #/audit
   #/todos · #/entry/<id> · #/edit · #/import
   ===================================================================== */
var routeKey = "";
var lastGoodHash = "";
var viewToken = 0;
var importReturnHash = "";
var lastListUrl = "";

/* 漏斗筛选的 URL 编码（U-09）：多值用逗号分隔，单值原样，空值不写键。
   例：#/list?type=command&folder=K8s&risk=low%2Chigh&env=prod&system=K8s&status=open */
const FILTER_KEYS = ["risk", "env", "system", "status"];
function emptyFilter() { return { tag: "", risk: [], env: [], system: "", status: [] }; }
function cloneFilter(src) {
  const f = src || {};
  return {
    tag: f.tag || "",
    risk: (f.risk || []).slice(),
    env: (f.env || []).slice(),
    system: f.system || "",
    status: (f.status || []).slice()
  };
}
function splitFilterList(raw) {
  const out = [];
  String(raw || "").split(",").forEach(function (part) {
    const v = part.trim();
    if (v && out.indexOf(v) < 0) { out.push(v); }
  });
  return out;
}
function filterKey(f) {
  const x = f || emptyFilter();
  return JSON.stringify([x.risk, x.env, x.system, x.status, x.tag]);
}
function hasRouteFilter(f) {
  const x = f || emptyFilter();
  return !!(x.risk.length || x.env.length || x.system || x.tag || x.status.length);
}
/* 把 "#/list?type=command&folder=K8s" 解析成 {view,type,folder,filter,name,id,key} */
function parseRoute(raw) {
  const hash = String(raw || "");
  const route = { view: "home", type: "all", folder: null, filter: emptyFilter(), name: "", id: "", key: "home" };
  const cut = hash.indexOf("?");
  const pathPart = cut < 0 ? hash : hash.slice(0, cut);
  const query = cut < 0 ? "" : hash.slice(cut + 1);
  const params = {};
  query.split("&").forEach(function (pair) {
    if (!pair) { return; }
    const eq = pair.indexOf("=");
    const k = eq < 0 ? pair : pair.slice(0, eq);
    const v = eq < 0 ? "" : pair.slice(eq + 1);
    try { params[decodeURIComponent(k)] = decodeURIComponent(v.replace(/\+/g, " ")); }
    catch (err) { params[k] = v; }
  });
  const segs = pathPart.replace(/^#\/?/, "").split("/").filter(function (s) { return s !== ""; });
  const head = segs[0] || "";
  let rest = segs.slice(1).join("/");
  if (head === "list") {
    route.view = "list";
    route.type = params.type ? String(params.type) : "all";
    route.folder = Object.prototype.hasOwnProperty.call(params, "folder") ? normFolder(params.folder) : null;
    route.filter = {
      tag: params.tag || "",
      risk: splitFilterList(params.risk),
      env: splitFilterList(params.env),
      system: params.system ? String(params.system) : "",
      status: splitFilterList(params.status)
    };
    route.pinned = params.pinned === "1";
    route.component = (params.component || "").trim() || null;
    const rawPage = Number(params.page);
    route.page = Number.isSafeInteger(rawPage) && rawPage > 1 ? rawPage : 1;
    route.key = "list|" + route.type + "|" + (route.folder === null ? "\u0000" : route.folder) + "|" + filterKey(route.filter) + "|p" + route.page + "|" + route.pinned + "|" + encodeURIComponent(route.component || "");
    return route;
  }
  if (head === "components") {
    if (rest) {
      let name = rest;
      try { name = decodeURIComponent(rest); } catch (err) { name = rest; }
      route.view = "comp-page";
      route.name = name;
      route.key = "comp|" + name;
      return route;
    }
    route.view = "components";
    route.key = "components";
    return route;
  }
  if (head === "audit") {
    route.view = "audit";
    route.auditKind = Object.hasOwn(AUDIT_SECTIONS, params.kind) ? params.kind : "untagged";
    const page = Number(params.page);
    route.page = route.auditKind === "pending_review" && Number.isSafeInteger(page) && page > 1 ? page : 1;
    route.key = "audit|" + route.auditKind + "|" + route.page;
    return route;
  }
  if (head === "todos") { route.view = "todos"; route.key = "todos"; return route; }
  if (head === "entry") {
    route.view = "entry";
    try { route.id = decodeURIComponent(rest); } catch (err) { route.id = rest; }
    route.key = "entry|" + route.id;
    return route;
  }
  if (head === "edit") { route.view = "edit"; route.key = "edit"; return route; }
  if (head === "import") { route.view = "import"; route.key = "import"; return route; }
  return route;
}
function currentRoute() { return parseRoute(location.hash); }
/* 代码自己已经把视图改好了：让随后的 hashchange 变成 no-op（幂等，防死循环） */
function noteRoute(hash) {
  const next = String(hash || "");
  routeKey = parseRoute(next).key;
  lastGoodHash = next;
}
function listHash(type, folder, filter, page, pinned, component) {
  const f = cloneFilter(filter);
  const qs = [];
  if (type && type !== "all") { qs.push("type=" + encodeURIComponent(type)); }
  if (folder !== null && folder !== undefined) { qs.push("folder=" + encodeURIComponent(folder)); }
  if (f.risk.length) { qs.push("risk=" + encodeURIComponent(f.risk.join(","))); }
  if (f.env.length) { qs.push("env=" + encodeURIComponent(f.env.join(","))); }
  if (f.tag) { qs.push("tag=" + encodeURIComponent(f.tag)); }
  if (f.system) { qs.push("system=" + encodeURIComponent(f.system)); }
  if (f.status.length) { qs.push("status=" + encodeURIComponent(f.status.join(","))); }
  if (pinned) { qs.push("pinned=1"); }
  if (component) { qs.push("component=" + encodeURIComponent(component)); }
  /* 第 1 页不写 page，保持 #/list?type=... 这类旧链接不变 */
  const p = Number(page) || 1;
  if (p > 1) { qs.push("page=" + p); }
  return "#/list" + (qs.length ? "?" + qs.join("&") : "");
}
function goHash(hash) {
  const next = String(hash || "#/home");
  if (location.hash === next) { applyView({ force: true }); return; }
  try { location.hash = next; } catch (err) { /* 忽略 */ }
}
function goList(opts) {
  const o = opts || {};
  const type = o.type === undefined ? uiChip : o.type;
  const folder = o.folder === undefined ? state.folderPath : o.folder;
  const filter = o.filter === undefined ? state.filter : o.filter;
  const page = o.page === undefined ? 1 : (Number(o.page) || 1);
  const pinned = o.pinned === undefined ? pinnedOnly : o.pinned;
  const component = o.component === undefined ? state.compFilter : o.component;
  const next = listHash(type, folder, filter, page, pinned, component);
  if (location.hash === next) { applyView({ force: true }); return; }
  try { location.hash = next; } catch (err) { /* 忽略 */ }
}
function setEntryHash(id) {
  const h = "#/entry/" + encodeURIComponent(id);
  if (location.hash === h) { noteRoute(h); return; }
  noteRoute(h);
  try { location.hash = h; } catch (err) { /* 忽略 */ }
}

/* 列表视图：中栏只留「阅读 / 还没有选中笔记」两种状态，别把首页残影留着 */
function showListView() {
  hideAllPanes();
  if (compViewEl) { compViewEl.hidden = true; }
  if (compPageEl) { compPageEl.hidden = true; }
  viewMode = "list";
  const colEl = document.querySelector(".col");
  if (colEl) { colEl.classList.remove("wide"); }
  if (state.current) {
    readEl.hidden = false;
    syncTocAuto();
    renderToc();
  } else {
    readEl.hidden = true;
    renderEmpty();
    if (tocEl) { tocEl.hidden = true; }
  }
  renderList();
  renderPanel();
}

/* 侧栏/顶栏的选中态：每个主视图都显式写一遍，互斥才不会漏 */
function markNav(node, on) {
  if (!node) { return; }
  node.classList.toggle("on", !!on);
  node.classList.toggle("active", !!on);
  if (on) { node.setAttribute("aria-current", "page"); } else { node.removeAttribute("aria-current"); }
}
function syncRouteChrome(route) {
  const view = route ? route.view : "home";
  const isList = view === "list";
  markNav(railHomeEl, view === "home");
  markNav(railTodosEl, view === "todos");
  markNav(railAuditEl, view === "audit");
  markNav(railAllEl, isList && !pinnedOnly && (!uiChip || uiChip === "all"));
  markNav($("ui-nav-components"), view === "components" || view === "comp-page");
  markNav(railFavEl, isList && pinnedOnly);
  if (sideEl) { sideEl.classList.toggle("comp-mode", view === "components" || view === "comp-page"); }
  uiSyncChips();
  Array.prototype.forEach.call(document.querySelectorAll("[data-kb-type]"), function (b) {
    markNav(b, isList && b.getAttribute("data-kb-type") === uiChip);
  });
  syncMnav(route);
}

/* U-07 · 底栏七键的选中态：只给「代表当前页面」的那一键写 class + aria-current。
   ⌂首页→home；☰笔记→列表/条目/编辑/组件/导入；★收藏→收藏视图（pinnedOnly）；
   ☑待办→#/todos；#/audit 归「笔记」（离它最近的主视图）。
   🎨背景 / ⓘ工具 / ≡大纲 是动作与覆盖层，永不选中。 */
function mnavKeyFor(route) {
  const view = route ? route.view : "home";
  if (view === "home") { return "home"; }
  if (view === "todos") { return "todos"; }
  if (view === "list" && pinnedOnly) { return "fav"; }
  if (view === "list" || view === "entry" || view === "edit" || view === "audit" ||
      view === "components" || view === "comp-page" || view === "import") { return "notes"; }
  return "";
}
function syncMnav(route) {
  const mnav = $("mnav");
  if (!mnav) { return; }
  const key = mnavKeyFor(route);
  const btns = {
    home: mnav.querySelector('button[data-rail="btn-rail-home"]'),
    notes: mnav.querySelector('button[data-rail="btn-menu"]:not([data-then])'),
    fav: mnav.querySelector('button[data-then="btn-rail-fav"]'),
    todos: mnav.querySelector('button[data-rail="btn-rail-todos"]')
  };
  Object.keys(btns).forEach(function (k) { markNav(btns[k], k === key); });
}

async function componentByName(name) {
  const want = String(name || "");
  const pick = function () {
    const items = (componentsData && componentsData.items) || [];
    return items.filter(function (it) { return it.name === want; })[0] || null;
  };
  const cached = componentsData ? pick() : null;
  if (cached) { return cached; }
  try {
    const data = await api("/api/components");
    componentsData = {
      items: Array.isArray(data && data.items) ? data.items : [],
      scanned: Number(data && data.scanned) || 0,
      degraded: !!(data && data.degraded)
    };
  } catch (err) { return null; }
  return pick();
}
/* #/components/<名>：组件目录留在左栏，中栏换成这个组件的汇总页 */
async function showComponentRoute(name) {
  const token = viewToken;
  if (sideEl) { sideEl.classList.add("comp-mode"); }
  if (compViewEl) { compViewEl.hidden = false; }
  if (listTitleEl) { listTitleEl.textContent = "组件目录"; listTitleEl.title = "组件目录"; }
  const item = await componentByName(name);
  if (token !== viewToken) { return; }
  if (item) { renderComponents(); }
  if (!item || !item.docId) {
    viewMode = "comp-page";
    hideAllPanes();
    if (compPageEl) {
      compPageEl.hidden = false;
      clear(compPageEl);
      compPageEl.appendChild(el("p", { class: "cp-loading", text: "组件「" + name + "」没有可汇总的笔记。" }));
    }
    if (tocEl) { tocEl.hidden = true; }
    return;
  }
  await showComponentPage(item.docId, name);
}

/* 唯一的视图入口：hash → 视图。key 相同且非 force 时一个 DOM 都不写 */
async function applyView(opts) {
  const force = !!(opts && opts.force);
  const route = currentRoute();
  if (!force && route.key === routeKey) { return; }
  const token = ++viewToken;
  const prevHash = (routeKey && lastGoodHash) || "";
  routeKey = route.key;
  /* P1：编辑态下真实 hash 变化（侧栏、地址栏、后退）先去守卫；force 是代码内重绘，不算导航。
     先登记 routeKey：同一跳转的 popstate/hashchange 两个事件里，后到的那个必须直接早退，不能抢 token 回滚 */
  if (!force && route.view !== "import" && state.mode === "edit" && hasUnsaved()) {
    const sameEntry = !!state.current && route.view === "entry" && route.id === state.current.id;
    if (!sameEntry && route.view !== "edit") {
      const ok = await guardDirty("route");
      if (token !== viewToken) { return; }
      if (!ok) {
        /* 取消：hash 退回原地址，视图一个 DOM 都不动（照抄 entry 分支的回滚写法） */
        const back = prevHash || "#/home";
        try { history.replaceState(null, "", back); } catch (err) { /* 忽略 */ }
        noteRoute(back);
        return;
      }
      if (state.mode === "edit") { setMode("read"); }
    }
  }
  /* 从 #/import 离开：只收抽屉，不回写 hash（回写会把这次导航抵消掉） */
  if (route.view !== "import" && drawerEl && drawerEl.classList.contains("open")) {
    drawerEl.classList.remove("open");
    drawerEl.setAttribute("aria-hidden", "true");
    syncScrim();
  }
  /* 窄屏：列表/信息抽屉还盖着就换视图，用户会以为没跳转 —— 非列表视图一律先收 */
  if (route.view !== "list") { closeListDrawer(); closeListPanel(); }
  if (route.view === "list") {
    uiChip = route.type || "all";
    state.filter = cloneFilter(route.filter);
    state.folderPath = route.folder;
    state.page = route.page;
    pinnedOnly = route.pinned;
    state.compFilter = route.component;
    renderCompChip();
    if (route.folder && parseRoute(prevHash).folder !== route.folder) {
      expandFolderAncestors(route.folder);
    }
    renderFolders();
    exitComponentsView();
    showListView();
    if (entriesUrl() !== lastListUrl) { await loadList(); }
    else { renderList(); renderPanel(); }
  } else if (route.view === "home") {
    showHome();
  } else if (route.view === "components") {
    await showComponents();
  } else if (route.view === "comp-page") {
    await showComponentRoute(route.name);
  } else if (route.view === "audit") {
    if (route.auditKind === "pending_review") { auditData = null; }
    auditKind = route.auditKind;
    await showAudit();
  } else if (route.view === "todos") {
    await showTodos();
  } else if (route.view === "entry") {
    const ok = await selectEntry(route.id);
    if (token !== viewToken) { return; }
    if (ok === false) {
      /* 编辑器守卫被取消：hash 退回原来那条，不留半截状态 */
      const back = prevHash || "#/home";
      try { history.replaceState(null, "", back); } catch (err) { /* 忽略 */ }
      noteRoute(back);
      return;
    }
  } else if (route.view === "edit") {
    if (!state.current) { showHome(); }
    setMode("edit");
  } else if (route.view === "import") {
    if (!drawerEl.classList.contains("open")) { openDrawer(); }
  }
  if (token !== viewToken) { return; }
  syncRouteChrome(route);
  lastGoodHash = location.hash || "#/home";
}

/* ---------- 窄屏大纲：底部导航第 7 键打开覆盖层（≤899 才有意义） ---------- */
let tocSheetAuto = null;
function ensureTocSheetClose() {
  if (!tocEl || tocEl.querySelector(".toc-sheet-x")) { return; }
  const btn = el("button", { class: "toc-sheet-x", type: "button", text: "✕", title: "关闭大纲（Esc）" });
  btn.addEventListener("click", function () { closeTocSheet(); });
  tocEl.insertBefore(btn, tocEl.firstChild);
}
function openTocSheet() {
  if (!tocEl) { return; }
  if (!state.current) { flash("先打开一篇笔记，才有大纲", true); }
  if (tocSheetAuto === null) { tocSheetAuto = tocManual; }
  tocManual = true;
  closeListDrawer();
  closeListPanel();
  tocEl.classList.add("toc-sheet");
  tocEl.hidden = false;
  ensureTocSheetClose();
  uiTab("outline");
  renderToc();
  syncTocActive();
  tocEl.scrollTop = 0;
}
function closeTocSheet() {
  if (!tocEl || !tocEl.classList.contains("toc-sheet")) { return false; }
  tocEl.classList.remove("toc-sheet");
  if (window.matchMedia && window.matchMedia("(max-width: 899px)").matches) { tocEl.hidden = true; }
  if (tocSheetAuto !== null) { tocManual = tocSheetAuto; tocSheetAuto = null; }
  return true;
}

/* ---------- 底部导航（#mnav）：data-rail / data-then / data-cycle / data-toc ---------- */
function mnavNarrow() { return !!(window.matchMedia && window.matchMedia("(max-width: 899px)").matches); }
function cycleBackdrop() {
  const nodes = Array.prototype.slice.call(document.querySelectorAll("#bg-swatches [data-bg]"));
  const cur = document.documentElement.getAttribute("data-bg") || "paper";
  if (nodes.length) {
    const idx = nodes.map(function (n) { return n.getAttribute("data-bg"); }).indexOf(cur);
    const target = nodes[(idx + 1) % nodes.length];
    const next = target.getAttribute("data-bg");
    target.click();
    return next;
  }
  const fallback = BACKDROPS.map(function (r) { return r[0]; });
  const next = fallback[(Math.max(0, fallback.indexOf(cur)) + 1) % fallback.length];
  applyBackdrop(next);
  return next;
}
function mnavFav() {
  goList({ type: "all", folder: null, filter: emptyFilter(), pinned: true, component: null });
  if (mnavNarrow()) { openListDrawer(); }
}
function fireMnav(rail, then) {
  const narrow = mnavNarrow();
  if (rail === "btn-rail-home") { goHash("#/home"); }
  else if (rail === "btn-menu") {
    /* 纯「笔记」键：从收藏视图回来时先把 pinnedOnly 摘掉，再清漏斗条件 */
    if (!then && pinnedOnly) { pinnedOnly = false; if (railFavEl) { railFavEl.classList.remove("on"); } }
    state.filter = emptyFilter();
    goList({ type: "all", folder: null, filter: state.filter });
    syncMnav(currentRoute());
    if (narrow) { openListDrawer(); }
    else { const m = $("btn-menu"); if (m) { m.click(); } }
  } else if (rail === "btn-rail-todos") { goHash("#/todos"); }
  else if (rail === "btn-rail-fav") { mnavFav(); }
  else if (rail === "btn-info") {
    if (narrow) { openInfo(); } else { const i = $("btn-info"); if (i) { i.click(); } }
  } else if (rail) {
    const node = document.getElementById(rail);
    if (node) { node.click(); }
  }
  if (then === "btn-rail-fav") { mnavFav(); }
  else if (then) {
    const node2 = document.getElementById(then);
    if (node2) { window.setTimeout(function () { node2.click(); }, 120); }
  }
}
function bindMnav() {
  const mnav = $("mnav");
  if (!mnav) { return; }
  mnav.addEventListener("click", function (ev) {
    const btn = ev.target && ev.target.closest ? ev.target.closest("button") : null;
    if (!btn || !mnav.contains(btn)) { return; }
    document.body.classList.remove("ui-nav-open");
    if (btn.getAttribute("data-toc")) { ev.preventDefault(); openTocSheet(); return; }
    if (btn.getAttribute("data-cycle") === "bg") { ev.preventDefault(); cycleBackdrop(); return; }
    const rail = btn.getAttribute("data-rail") || "";
    const then = btn.getAttribute("data-then") || "";
    if (!rail && !then) { return; }
    ev.preventDefault();
    fireMnav(rail, then);
  });
}

async function boot() {
  renderFolders(); syncHeaderHeight(); bindEvents(); bindComponents(); initBackdrop(); initBookmarklet(); loadBookmarkInfo(); initReadWidth(); initSideCollapsed(); initSearchPlaceholder(); loadAiStatus(); syncTocAuto(); refreshPills();
  try {
    const savedMode = localStorage.getItem(ED_MODE_KEY);
    if (savedMode) { edMode = savedMode === "edit" ? "source" : savedMode; }
  } catch (err) { /* 忽略 */ }
  if (["live", "source", "split", "preview"].indexOf(edMode) < 0) { edMode = "live"; }
  Array.prototype.forEach.call(document.querySelectorAll("#ed-modes .ed-mode"), function (b) {
    b.classList.toggle("on", b.getAttribute("data-mode") === edMode);
  });
  const splitHost = $("ed-split"); if (splitHost) { splitHost.setAttribute("data-mode", edMode); }
  /* URL 是真相来源：路由里的类型/文件夹先灌进 state，首屏只拉一次数据 */
  const bootRoute = currentRoute();
  if (bootRoute.view === "list") {
    uiChip = bootRoute.type || "all";
    state.folderPath = bootRoute.folder;
    if (bootRoute.folder) { expandFolderAncestors(bootRoute.folder); }
    state.filter = cloneFilter(bootRoute.filter);
    state.page = bootRoute.page;
    pinnedOnly = bootRoute.pinned;
    state.compFilter = bootRoute.component;
  }
  /* 先拿文件夹再拉列表：退化时文件夹接口会改写筛选条件，顺序反了会拉两次 */
  await loadFolders(); await loadList(); await refreshHealth();
  setInterval(refreshHealth, 30000);
  window.addEventListener("resize", syncHeaderHeight);
  /* 跨 900px 断点时重算遮罩与滚动锁 */
  window.addEventListener("resize", syncScrim);
  syncHeaderHeight();

  /* 落地规则：
     - 没有 hash（或 #/home）→ 首页；
     - hash 指向某篇、且**不是**上次阅读的那篇 → 视为显式深链接，直接打开；
     - hash 恰好等于上次阅读的那篇 → 是应用自己写回的残留，落首页（避免"一进来就盯着某篇"）。 */
  /* 刷新/深链接：统一由路由落位（#/entry/x 打开那篇，#/list?type=… 保持筛选） */
  await applyView({ force: true });
  bootSettled = true;
}

boot();
const FENCE = String.fromCharCode(96).repeat(3);

/* =====================================================================
   redesign-v1 · 界面层（纯前端渲染，数据全部走现有 API）
   侧栏导航 / 列表 chips / 右栏两页签 / 通用 toast
   ===================================================================== */
let uiToastTimer = null;

/* 四条内置 svg 路径复用给七种知识类型（只换配色，不新增图片资源） */
const CARD_PATHS = {
  doc: [
    "M7.2 3.6h6.1L17.4 7.8V20a.9.9 0 0 1-.9.9H7.2a.9.9 0 0 1-.9-.9V4.5a.9.9 0 0 1 .9-.9z",
    "M13.2 3.8v4.2h4.2",
    "M9.2 12.4h5.6",
    "M9.2 15.8h5.6"
  ],
  code: [
    "M9.4 8.2L5.6 12l3.8 3.8",
    "M14.6 8.2L18.4 12l-3.8 3.8",
    "M13.1 5.8l-2.2 12.4"
  ],
  image: [
    "M4.7 5.2h14.6v13.6H4.7z",
    "M4.7 15.4l3.9-3.9 3 3 2.6-2.6 5.1 5.1",
    "M15.1 8.1a1.25 1.25 0 1 0 0 2.5 1.25 1.25 0 1 0 0-2.5"
  ],
  mind: [
    "M12 5.4a1.6 1.6 0 1 1 0 .01",
    "M12 9v3.4",
    "M12 12.4H6.6v3.4",
    "M12 12.4h5.4v3.4"
  ]
};
const CARD_TYPE = {
  doc: { ico: "ico-blue", paths: CARD_PATHS.doc },
  guide: { ico: "ico-blue", paths: CARD_PATHS.doc },
  incident: { ico: "ico-pink", paths: CARD_PATHS.doc },
  problem: { ico: "ico-orange", paths: CARD_PATHS.doc },
  change: { ico: "ico-purple", paths: CARD_PATHS.doc },
  runbook: { ico: "ico-green", paths: CARD_PATHS.doc },
  command: { ico: "ico-cyan", paths: CARD_PATHS.code },
  system: { ico: "ico-purple", paths: CARD_PATHS.mind },
  code: { ico: "ico-purple", paths: CARD_PATHS.code },
  image: { ico: "ico-cyan", paths: CARD_PATHS.image },
  mind: { ico: "ico-orange", paths: CARD_PATHS.mind }
};
const CARD_KIND_SET = { incident: 1, problem: 1, change: 1, runbook: 1, command: 1, system: 1, guide: 1 };
const SVG_NS = "http://www.w3.org/2000/svg";
function iconSvg(kind) {
  const conf = CARD_TYPE[kind] || CARD_TYPE.doc;
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  (conf.paths || []).forEach(function (d) {
    const p = document.createElementNS(SVG_NS, "path");
    p.setAttribute("d", d);
    svg.appendChild(p);
  });
  return svg;
}

/* 标签淡彩：名字哈希 → 6 档稳定色（列表/正文/右栏一致） */
function tagTone(name) {
  const s = String(name || "");
  let h = 0;
  for (let i = 0; i < s.length; i++) { h = (h * 31 + s.charCodeAt(i)) % 9973; }
  return "tt-" + (h % 6);
}

/* 类型判定纯前端：正文（列表里是 excerpt）含图片语法 → 图片；含代码围栏 → 代码；否则文档 */
function bodyTypeOf(text) {
  const s = String(text || "");
  if (/!\[[^\]]*\]\([^)]*\)/.test(s) || /<img[\s>]/i.test(s)) { return "image"; }
  if (s.indexOf(FENCE) >= 0) { return "code"; }
  return "doc";
}
/* 卡片形态由知识类型决定（chips / 导航 / 图标共用一个判据）；未知或空 type 回落文档 */
function cardTypeOf(entry) {
  const type = String((entry && entry.type) || "").trim();
  return Object.prototype.hasOwnProperty.call(CARD_KIND_SET, type) ? type : "doc";
}
function statusBadgeOf(entry) {
  const raw = String((entry && entry.status) || "").trim();
  if (!raw) { return null; }
  const text = statusLabel(entry && entry.type, raw);
  if (!text) { return null; }
  return { text: text, tone: STATUS_TONES[raw] || "s-muted" };
}
/* 到期天数：按本地日历日相减，null = 字段缺失或格式不认识 */
function expiresDays(dateStr) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(dateStr || "").trim());
  if (!m) { return null; }
  const target = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((target.getTime() - today.getTime()) / 86400000);
}
function isReadonlyEntry(entry) {
  const v = entry && entry.readonly;
  return v === true || v === "true" || v === 1;
}
/* 徽标优先级：状态 > 风险/等级 > 有效期 > 只读；最多 3 个，低优先级丢弃 */
function cardBadges(entry) {
  const out = [];
  const st = statusBadgeOf(entry);
  if (st) { out.push({ text: st.text, tone: st.tone, title: "状态：" + st.text }); }
  const risk = String((entry && entry.risk) || "").trim().toLowerCase();
  if (risk === "high") { out.push({ text: "高风险", tone: "s-risk", title: "风险：高" }); }
  else if (risk === "medium") { out.push({ text: "中风险", tone: "s-warn", title: "风险：中" }); }
  const sev = String((entry && entry.severity) || "").trim();
  if (sev) {
    const tone = sev === "P1" ? "s-risk" : (sev === "P2" ? "s-warn" : "s-muted");
    out.push({ text: sev, tone: tone, title: "等级：" + sev });
  }
  const days = expiresDays(entry && entry.expires);
  if (days !== null) {
    if (days < 0) { out.push({ text: "已过期", tone: "s-risk", title: "过期 " + (-days) + " 天" }); }
    else if (days <= 30) { out.push({ text: "将过期", tone: "s-warn", title: "还有 " + days + " 天到期" }); }
  }
  if (isReadonlyEntry(entry)) { out.push({ text: "只读", tone: "s-muted", title: "只读" }); }
  return out.slice(0, 3);
}

/* 取正文第一个真正的段落：跳过空行/标题/围栏代码/列表/引用/表格/图片/「数字+点」，去行内 markdown */
function descFromBody(raw) {
  const lines = String(raw || "").replace(/\r\n?/g, "\n").split("\n");
  let fence = false;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    if (!line) { continue; }
    if (line.indexOf("```") === 0 || line.indexOf("~~~") === 0) { fence = !fence; continue; }
    if (fence) { continue; }
    if (/^#{1,6}(\s|$)/.test(line)) { continue; }
    if (/^>/.test(line)) { continue; }
    if (/^[-*+|!]/.test(line)) { continue; }
    if (/^\d+[.、)．]/.test(line)) { continue; }
    if (/^([-*_=])\s*(\1\s*){2,}$/.test(line)) { continue; }
    const s = line
      .replace(/!\[[^\]]*\]\([^)]*\)/g, " ")
      .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/<[^>]+>/g, " ")
      .replace(/\*\*|__|~~|`/g, "")
      .replace(/\s+/g, " ")
      .trim();
    if (!s) { continue; }
    return s.slice(0, 120);
  }
  return "";
}

/* 列表卡片摘要 / 类型：先给首屏可用值，再并发拉正文回填（最多 2 行真正的正文段落） */
const descCache = {};
const descQueue = [];
const descSeen = {};
let descActive = 0;

function cardDescOf(entry) {
  const id = entry && entry.id;
  if (id && descCache[id]) { return descCache[id].desc; }
  return descFromBody((entry && entry.excerpt) || "");
}

function paintCardBody(id, body) {
  const desc = descFromBody(body);
  const kind = bodyTypeOf(body);
  descCache[id] = { desc: desc, kind: kind };
  if (!listEl) { return; }
  Array.prototype.forEach.call(listEl.querySelectorAll(".item.card"), function (n) {
    if (n.dataset.id !== id) { return; }
    const d = n.querySelector(".c-desc");
    if (!d) { return; }
    clear(d);
    if (kind === "code" || kind === "image") {
      d.appendChild(el("span", { class: "c-desc-flag", text: kind === "code" ? "含代码" : "含图" }));
    }
    d.appendChild(document.createTextNode(desc));
  });
}

function queueCardDescs(entries) {
  (entries || []).forEach(function (e) {
    if (!e || !e.id || descSeen[e.id]) { return; }
    descSeen[e.id] = 1;
    descQueue.push(e.id);
  });
  pumpDesc();
}

function pumpDesc() {
  while (descActive < 3 && descQueue.length) {
    const id = descQueue.shift();
    descActive++;
    api("/api/entry/" + encodeURIComponent(id)).then(function (data) {
      paintCardBody(id, (data && (data.body || "")) || "");
    }).catch(function () {
      descCache[id] = { desc: "", kind: "doc" };
    }).then(function () {
      descActive--;
      pumpDesc();
    });
  }
}

function relTime(mtime, date) {
  let sec = Number(mtime) || 0;
  if (sec > 1e12) { sec = sec / 1000; }
  if (!sec) { return String(date || "").slice(5) || "—"; }
  const diff = Date.now() / 1000 - sec;
  if (diff < 0) { return "刚刚"; }
  if (diff < 60) { return "刚刚"; }
  if (diff < 3600) { return Math.floor(diff / 60) + " 分钟前"; }
  if (diff < 86400) { return Math.floor(diff / 3600) + " 小时前"; }
  if (diff < 86400 * 7) { return Math.floor(diff / 86400) + " 天前"; }
  const d = new Date(sec * 1000);
  return (d.getMonth() + 1) + "月" + d.getDate() + "日";
}

function uiToast(title, desc) {
  const box = document.getElementById("ui-toast");
  const tEl = document.getElementById("ui-toast-title");
  const dEl = document.getElementById("ui-toast-desc");
  if (!box) { flash(title + (desc ? "：" + desc : "")); return; }
  if (tEl) { tEl.textContent = title; }
  if (dEl) { dEl.textContent = desc || ""; }
  box.hidden = false;
  void box.offsetWidth;
  box.classList.add("show");
  if (uiToastTimer) { clearTimeout(uiToastTimer); }
  uiToastTimer = setTimeout(function () {
    box.classList.remove("show");
    box.hidden = true;
  }, 2600);
}

/* 所有未实现入口统一文案：「暂未开放」 */
function uiSoon(desc) {
  uiToast("暂未开放", desc || "这个入口还在做，先用现有功能顶一下。");
}

function uiSyncCounts() {
  const all = document.getElementById("ui-count-all");
  if (all) { all.textContent = String(state.folderTotal ?? (state.listPaged ? state.listTotal : (state.entries || []).length)); }
  const fav = document.getElementById("ui-count-fav");
  if (fav) { fav.textContent = String(state.folderPinned ?? "…"); }
}

function noteTagLink(tag, className) {
  return el("a", {
    class: className + " " + tagTone(tag) + " note-tag-link",
    href: listHash("all", null, { tag }),
    text: "#" + tag,
    title: "按标签筛选：" + tag,
    onclick: function (ev) {
      if (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) { return; }
      ev.preventDefault();
      goList({ type: "all", folder: null, filter: { tag }, pinned: false, component: null });
      if (listPanelMedia()) { closeListDrawer(); openListPanel(); }
      else if (mnavNarrow()) { openListDrawer(); }
    }
  });
}

function uiRenderDoc() {
  const cur = state.current;
  const meta = (cur && cur.meta) || {};
  const tagsEl = document.getElementById("ui-doc-tags");
  if (tagsEl) {
    clear(tagsEl);
    if (cur) {
      (meta.tags || []).map(String).filter(Boolean).forEach(function (t) {
        tagsEl.appendChild(noteTagLink(t, "tag"));
      });
    }
  }
  uiRenderInfo();
}

function uiSetInfoRow(rowId, valId, value) {
  const row = document.getElementById(rowId);
  const cell = document.getElementById(valId);
  if (!row || !cell) { return; }
  clear(cell);
  if (value === null || value === undefined || value === "" || (Array.isArray(value) && !value.length)) {
    row.hidden = true;
    return;
  }
  row.hidden = false;
  if (Array.isArray(value)) {
    value.forEach(function (part) { cell.appendChild(part); });
  } else {
    cell.textContent = String(value);
    cell.title = String(value);
  }
}
async function openComponentByName(name) {
  const target = String(name || "").trim();
  if (!target) { return; }
  if (!componentsData || !componentsData.items) {
    try {
      const data = await api("/api/components");
      componentsData = Object.assign({ scanned: 0, degraded: false }, componentsData || {}, {
        items: Array.isArray(data && data.items) ? data.items : []
      });
    } catch (err) {
      componentsData = Object.assign({ scanned: 0, degraded: false }, componentsData || {}, { items: [] });
    }
  }
  const hit = (componentsData.items || []).filter(function (it) {
    return String(it.name).toLowerCase() === target.toLowerCase();
  })[0];
  if (hit && hit.docId) { showComponentPage(hit.docId, hit.name); return; }
  filterByComponent(target);
  uiToast("这个组件还没有组件笔记", target + "：已按 systems 过滤列表");
}

function uiRenderInfo() {
  const cur = state.current;
  const meta = (cur && cur.meta) || {};
  const kbEl = document.getElementById("ui-kb");
  if (kbEl) {
    const folder = cur ? (noteFolder(cur) || "未分类") : "未选择笔记";
    kbEl.textContent = folder;
    kbEl.title = folder;
  }
  const tagsEl = document.getElementById("ui-tags");
  if (tagsEl) {
    clear(tagsEl);
    const tags = (meta.tags || []).map(String);
    tags.forEach(function (t) { tagsEl.appendChild(noteTagLink(t, "pill")); });
    if (!tags.length) { tagsEl.appendChild(el("span", { class: "empty-row", text: "暂无标签" })); }
    const add = el("span", { class: "pill-add", id: "ui-tag-add", role: "button", tabindex: "0", text: "＋ 添加标签" });
    add.addEventListener("click", function () {
      openInfo();
      pPropsEl?.querySelector(".chip-input")?.focus();
    });
    tagsEl.appendChild(add);
  }
  const relEl = document.getElementById("ui-rel");
  if (relEl) {
    clear(relEl);
    const links = state.uiLinks || { back: [], out: [] };
    const back = links.back || [];
    let n = 0;
    back.forEach(function (b) {
      n++;
      const row = el("button", { class: "rel-item", type: "button", title: b.title || b.id }, [
        el("span", { class: "rel-ico", text: "↩" }),
        el("span", { class: "ell", text: b.title || b.id })
      ]);
      row.addEventListener("click", function () { goEntry(b.id); });
      relEl.appendChild(row);
    });
    (meta.related || []).map(String).forEach(function (id) {
      if (back.some(function (b) { return b.id === id; })) { return; }
      n++;
      const hit = (state.entries || []).filter(function (e) { return e.id === id; })[0];
      const row = el("button", { class: "rel-item", type: "button", title: (hit && hit.title) || id }, [
        el("span", { class: "rel-ico", text: "↗" }),
        el("span", { class: "ell", text: (hit && hit.title) || id })
      ]);
      if (hit) { row.addEventListener("click", function () { selectEntry(id); }); }
      relEl.appendChild(row);
    });
    if (!n) { relEl.appendChild(el("span", { class: "empty-row", text: "暂无相关笔记" })); }
  }
  const cur2 = state.current;
  const systems = cur2 ? ((meta.systems || (function () {
    const hit = (state.entries || []).filter(function (e) { return e.id === cur2.id; })[0];
    return hit ? hit.systems : null;
  })() || []).map(String).filter(Boolean)) : [];
  const sysNodes = systems.map(function (name) {
    const b = el("button", { class: "info-link", type: "button", title: "查看组件 " + name, text: name });
    b.addEventListener("click", function () { openComponentByName(name); });
    return b;
  });
  uiSetInfoRow("row-systems", "ui-systems", sysNodes);
  const risk = String(currentMetaValue(cur2, "risk") || "").trim().toLowerCase();
  uiSetInfoRow("row-risk", "ui-risk", risk ? (RISK_LABELS[risk] ? RISK_LABELS[risk] + "风险" : risk) : "");
  const env = String(currentMetaValue(cur2, "env") || "").trim().toLowerCase();
  uiSetInfoRow("row-env", "ui-env", env ? (ENV_LABELS[env] || env) : "");
  const expires = String(currentMetaValue(cur2, "expires") || "").trim();
  const expDays = expiresDays(expires);
  let expText = "";
  if (expires) {
    if (expDays === null) { expText = expires; }
    else if (expDays < 0) { expText = expires + " · 已过期"; }
    else if (expDays <= 30) { expText = expires + " · 还有 " + expDays + " 天"; }
    else { expText = expires; }
  }
  uiSetInfoRow("row-expires", "ui-expires", expText);
  const vAt = String(currentMetaValue(cur2, "verify_at") || "").trim();
  let vText = "";
  if (vAt) {
    vText = vAt;
    const vEnv = String(currentMetaValue(cur2, "verify_env") || "").trim();
    const vVer = String(currentMetaValue(cur2, "verify_version") || "").trim();
    if (vEnv) { vText += " · " + vEnv; }
    if (vVer) { vText += " · " + vVer; }
  }
  uiSetInfoRow("row-verify", "ui-verify", vText);
  try { renderChain(); } catch (e) { /* 关联卡失败不影响信息行 */ }
  syncStatusUi();
}

function uiCopyLink() {
  const cur = state.current;
  if (!cur) { uiSoon("先选一篇笔记。"); return; }
  const url = location.origin + "/?note=" + encodeURIComponent(cur.id);
  const done = function () { uiToast("链接已复制", url.replace(location.origin, "")); };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(url).then(done, function () { flash("复制失败，链接：" + url, true); });
  } else {
    flash("复制失败，链接：" + url, true);
  }
}

function uiOpenMore() {
  const more = document.getElementById("ui-more");
  if (!tplMenuEl || !more) { return; }
  clear(tplMenuEl);
  tplMenuEl.appendChild(tplMenuBtn("编辑", function () { closeTplMenu(); setMode("edit"); }));
  tplMenuEl.appendChild(tplMenuBtn("复制链接", function () { closeTplMenu(); uiCopyLink(); }));
  tplMenuEl.appendChild(tplMenuBtn("导出 Markdown", function () { closeTplMenu(); const b = document.getElementById("btn-export-md"); if (b) { b.click(); } }));
  tplMenuEl.appendChild(tplMenuBtn("文档属性", function () { closeTplMenu(); if (typeof openInfo === "function") { openInfo(); } }));
  tplMenuEl.appendChild(tplMenuBtn("删除", function () { closeTplMenu(); const b = document.getElementById("btn-delete"); if (b) { b.click(); } }));
  const r = more.getBoundingClientRect();
  tplMenuEl.style.position = "fixed";
  tplMenuEl.style.top = Math.round(r.bottom + 6) + "px";
  tplMenuEl.style.left = Math.round(Math.max(8, Math.min(r.right - 180, window.innerWidth - 210))) + "px";
  tplMenuEl.hidden = false;
}

function uiTab(which) {
  const isInfo = which === "info";
  const po = document.getElementById("ui-pane-outline");
  const pi = document.getElementById("ui-pane-info");
  const tabO = document.getElementById("ui-tab-outline");
  const tabI = document.getElementById("ui-tab-info");
  if (po) { po.classList.toggle("hidden", isInfo); }
  if (pi) { pi.classList.toggle("hidden", !isInfo); }
  if (tabO) { tabO.classList.toggle("active", !isInfo); tabO.setAttribute("aria-selected", isInfo ? "false" : "true"); }
  if (tabI) { tabI.classList.toggle("active", isInfo); tabI.setAttribute("aria-selected", isInfo ? "true" : "false"); }
  if (isInfo) { uiRenderInfo(); }
  else { renderToc(); syncTocActive(); }
}

/* 「全部笔记」视图里的类型 chips / 侧栏类型入口共用的选中态 */
function uiSyncChips() {
  const chips = document.getElementById("ui-chips");
  if (!chips) { return; }
  Array.prototype.forEach.call(chips.querySelectorAll("[data-ui-chip]"), function (b) {
    const on = b.getAttribute("data-ui-chip") === (uiChip || "all");
    b.classList.toggle("active", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
  });
}
function uiSyncTypeNav() {
  Array.prototype.forEach.call(document.querySelectorAll("[data-kb-type]"), function (b) {
    b.classList.toggle("active", b.getAttribute("data-kb-type") === uiChip);
  });
  const allBtn = document.getElementById("btn-rail-all");
  if (allBtn) { allBtn.classList.toggle("active", !uiChip || uiChip === "all"); }
}
function uiSelectType(type) {
  uiChip = type || "all";
  state.filter.status = [];
  if (state.compFilter) { state.compFilter = null; renderCompChip(); }
  uiSyncChips();
  uiSyncTypeNav();
  /* chips 只换类型：文件夹与漏斗条件都保留（U-09 三者可叠加） */
  goList({ type: uiChip, folder: state.folderPath, filter: state.filter });
  if (mnavNarrow()) { closeListDrawer(); }
}

function uiBind() {
  const chips = document.getElementById("ui-chips");
  if (chips) {
    chips.addEventListener("click", function (ev) {
      const btn = ev.target && ev.target.closest ? ev.target.closest("[data-ui-chip]") : null;
      if (!btn) { return; }
      uiSelectType(btn.getAttribute("data-ui-chip") || "all");
    });
  }
  Array.prototype.forEach.call(document.querySelectorAll("[data-kb-type]"), function (b) {
    b.addEventListener("click", function () { uiSelectType(b.getAttribute("data-kb-type")); });
  });
  const filterBtn = document.getElementById("ui-filter");
  if (filterBtn) { filterBtn.addEventListener("click", openFilterModal); }
  const filterMask = document.getElementById("filter-mask");
  if (filterMask) { filterMask.addEventListener("click", closeFilterModal); }
  const filterClose = document.getElementById("filter-close");
  if (filterClose) { filterClose.addEventListener("click", closeFilterModal); }
  const filterReset = document.getElementById("filter-reset");
  if (filterReset) { filterReset.addEventListener("click", function () { filterDraft = filterDraftFromState(); filterDraft.type = ""; filterDraft.tag = ""; filterDraft.risk = []; filterDraft.env = []; filterDraft.system = ""; filterDraft.status = []; renderFilterGroups(); }); }
  const filterApply = document.getElementById("filter-apply");
  if (filterApply) { filterApply.addEventListener("click", applyFilterModal); }
  document.addEventListener("keydown", function (ev) {
    if (!filterModalVisible()) { return; }
    if (ev.key === "Escape") { ev.preventDefault(); closeFilterModal(); return; }
    if (ev.key === "Tab") { filterTrapFocus(ev); }
  });

  const promo = document.getElementById("ui-promo");
  if (promo) { promo.addEventListener("click", function () { if (typeof openAsk === "function") { openAsk(); } }); }

  const vis = document.getElementById("ui-vis");
  if (vis) { vis.addEventListener("click", function () { uiSoon("可见范围属于团队版，这个实例只有自己可见。"); }); }

  const tabO = document.getElementById("ui-tab-outline");
  const tabI = document.getElementById("ui-tab-info");
  if (tabO) { tabO.addEventListener("click", function () { uiTab("outline"); }); }
  if (tabI) { tabI.addEventListener("click", function () { uiTab("info"); }); }

  const statusSel = document.getElementById("ui-status");
  if (statusSel) {
    statusSel.addEventListener("change", function () { setEntryStatus(String(statusSel.value || "")); });
  }

  /* v19 FE-2：复核弹层 / 关联面板的按钮与键盘边界 */
  const chainAdd = document.getElementById("chain-add");
  if (chainAdd) {
    chainAdd.addEventListener("click", function (ev) {
      ev.stopPropagation();
      if (chainPanelVisible()) { closeChainPanel(); } else { openChainPanel(); }
    });
  }
  const chainAddX = document.getElementById("chain-add-x");
  if (chainAddX) {
    chainAddX.addEventListener("click", function () {
      closeChainPanel();
      const back = document.getElementById("chain-add");
      if (back) { back.focus(); }
    });
  }
  const chainType = document.getElementById("chain-type");
  if (chainType) { chainType.addEventListener("change", renderChainResults); }
  const chainQ = document.getElementById("chain-q");
  if (chainQ) { chainQ.addEventListener("input", renderChainResults); }

  const verifyScrim = document.getElementById("verify-scrim");
  if (verifyScrim) {
    verifyScrim.addEventListener("click", function (ev) {
      if (ev.target === verifyScrim) { closeVerifyModal(); }
    });
  }
  const verifyCancel = document.getElementById("verify-cancel");
  if (verifyCancel) { verifyCancel.addEventListener("click", function () { closeVerifyModal(); }); }
  const verifySubmit = document.getElementById("verify-submit");
  if (verifySubmit) { verifySubmit.addEventListener("click", submitVerify); }

  document.addEventListener("keydown", function (ev) {
    if (verifyModalVisible()) {
      if (ev.key === "Escape") { ev.preventDefault(); closeVerifyModal(); return; }
      trapFocusIn(ev, verifyScrim);
      return;
    }
    if (chainPanelVisible() && ev.key === "Escape") {
      ev.preventDefault();
      closeChainPanel();
      const back = document.getElementById("chain-add");
      if (back) { back.focus(); }
    }
  });

  const acts = document.getElementById("ui-acts");
  if (acts) {
    acts.addEventListener("click", function (ev) {
      const btn = ev.target && ev.target.closest ? ev.target.closest("[data-act]") : null;
      if (!btn) { return; }
      const act = btn.getAttribute("data-act");
      if (act === "edit") { setMode("edit"); }
      else if (act === "copy") { uiCopyLink(); }
      else if (act === "export") { const b = document.getElementById("btn-export-md"); if (b) { b.click(); } }
      else if (act === "delete") { const b = document.getElementById("btn-delete"); if (b) { b.click(); } }
    });
  }
  const more = document.getElementById("ui-more");
  if (more) { more.addEventListener("click", function (ev) { ev.stopPropagation(); uiOpenMore(); }); }

  const sbOpen = document.getElementById("ui-nav-open");
  if (sbOpen) {
    sbOpen.addEventListener("click", function (ev) {
      ev.stopPropagation();
      document.body.classList.toggle("ui-nav-open");
    });
  }
  const sb = document.getElementById("ui-sidebar");
  if (sb) {
    sb.addEventListener("click", function (ev) {
      if (ev.target && ev.target.closest && ev.target.closest(".nav-item, .kb-tree, .util-item")) {
        if (window.innerWidth <= 899) { document.body.classList.remove("ui-nav-open"); }
      }
    });
  }

  bindMnav();

  window.addEventListener("resize", function () {
    if (window.innerWidth > 899) { document.body.classList.remove("ui-nav-open"); }
    try { uiSyncCounts(); } catch (e) {}
  });
  uiSyncCounts();
  uiRenderInfo();
}

uiBind();



/* ==========================================================================
   W1 · 工作台（三栏展开态）—— 覆盖层、本机会话、四模式、右栏真实字段
   ========================================================================== */
const WB_KEY = "kb.ai.sessions";
const WB_MAX = 20;
const WB_MODES = { qa: "知识问答", diagnose: "故障诊断", command: "命令助手", runbook: "方案生成" };
const wbEl = $("wb");
const wbTopEl = wbEl ? wbEl.querySelector(".wb-top") : null;
const wbThreadEl = $("wb-thread");
const wbHistEl = $("wb-hist");
const wbHistListEl = $("wb-hist-list");
const wbHistNEl = $("wb-hist-n");
const wbCtxEl = $("wb-ctx");
const wbInputEl = $("wb-input");
const wbFormEl = $("wb-form");
const wbSendEl = $("wb-send");
const wbEgressEl = $("wb-egress");
const wbMetaEl = $("wb-meta");
const wbBackEl = $("wb-back");
const wbNewEl = $("wb-new");
const wbModesEl = $("wb-modes");
const wbCtxBtnEl = $("wb-ctx-btn");
const wbHistBtnEl = $("wb-hist-btn");
const wbScrimEl = $("wb-scrim");
const wbExpandEl = $("ai-expand");
const wbk = {
  mode: "qa",
  busy: false,
  pendingQ: "",
  pendingSession: "",
  midTop: 0,
  logTop: 0,
  store: { v: 1, active: "", list: [] }
};

function wbkWipe(node) {
  if (!node) { return; }
  while (node.firstChild) { node.removeChild(node.firstChild); }
}
function wbkIsOpen() { return !!wbEl && !wbEl.hidden; }
function wbkId() { return "s" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6); }
function wbkPad(n) { return (n < 10 ? "0" : "") + n; }
function wbkFmtTime(ms) {
  const d = new Date(Number(ms) || Date.now());
  const now = new Date();
  const sameDay = d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
  return sameDay ? wbkPad(d.getHours()) + ":" + wbkPad(d.getMinutes()) : wbkPad(d.getMonth() + 1) + "-" + wbkPad(d.getDate());
}
function wbkGroupLabel(ms) {
  const t0 = new Date();
  t0.setHours(0, 0, 0, 0);
  const t = Number(ms) || 0;
  if (t >= t0.getTime()) { return "今天"; }
  if (t >= t0.getTime() - 6 * 86400000) { return "最近 7 天"; }
  return "更早";
}
function wbkLoad() {
  try {
    const raw = localStorage.getItem(WB_KEY);
    if (!raw) { return; }
    const data = JSON.parse(raw);
    if (!data || !Array.isArray(data.list)) { return; }
    const list = [];
    data.list.slice(0, WB_MAX).forEach(function (it) {
      if (!it || !it.id) { return; }
      list.push({
        id: String(it.id),
        title: String(it.title || "新对话"),
        mode: WB_MODES[it.mode] ? it.mode : "qa",
        at: Number(it.at) || Date.now(),
        serverSid: typeof it.serverSid === "string" ? it.serverSid : "",
        thread: Array.isArray(it.thread) ? it.thread.slice(-60) : []
      });
    });
    wbk.store = { v: 1, active: String(data.active || ""), list: list };
  } catch (err) { wbk.store = { v: 1, active: "", list: [] }; }
}
function wbkSave() {
  let guard = 0;
  while (guard < 4) {
    try {
      localStorage.setItem(WB_KEY, JSON.stringify(wbk.store));
      return true;
    } catch (err) {
      if (wbk.store.list.length <= 1) { return false; }
      wbk.store.list.pop();
      guard += 1;
    }
  }
  return false;
}
function wbkNewSession() {
  const s = { id: wbkId(), title: "新对话", mode: wbk.mode, at: Date.now(), serverSid: "", thread: [] };
  wbk.store.list.unshift(s);
  if (wbk.store.list.length > WB_MAX) { wbk.store.list.length = WB_MAX; }
  wbk.store.active = s.id;
  wbkSave();
  return s;
}
function wbkActive() {
  const list = wbk.store.list;
  for (let i = 0; i < list.length; i++) {
    if (list[i].id === wbk.store.active) { return list[i]; }
  }
  return wbkNewSession();
}
function wbkLastAnswer(s) {
  const th = (s && s.thread) || [];
  for (let i = th.length - 1; i >= 0; i--) {
    if (th[i] && th[i].d) { return th[i].d; }
  }
  return null;
}
function wbkSeqOf(d, id) {
  const cites = (d && d.cites) || [];
  for (let i = 0; i < cites.length; i++) {
    if (cites[i] && cites[i].id === id) { return Number(cites[i].seq) || 0; }
  }
  return 0;
}

function wbkRenderHist() {
  if (!wbHistListEl) { return; }
  const s = wbkActive();
  wbkWipe(wbHistListEl);
  if (wbHistNEl) { wbHistNEl.textContent = wbk.store.list.length + "/" + WB_MAX; }
  let group = "";
  wbk.store.list.forEach(function (it) {
    const g = wbkGroupLabel(it.at);
    if (g !== group) {
      group = g;
      wbHistListEl.appendChild(el("div", { class: "wb-hgroup", text: g }));
    }
    const b = el("button", { class: "wb-hitem" + (it.id === s.id ? " is-on" : ""), type: "button" });
    b.appendChild(el("span", { class: "t", text: it.title || "新对话" }));
    const meta = wbkFmtTime(it.at) + " · " + (WB_MODES[it.mode] || WB_MODES.qa) + " · " + ((it.thread || []).length) + " 条";
    b.appendChild(el("span", { class: "m", text: meta }));
    b.addEventListener("click", function () {
      wbk.store.active = it.id;
      wbkSave();
      wbkCloseDrawers();
      wbkSetMode(it.mode, false);
      wbkRender();
    });
    wbHistListEl.appendChild(b);
  });
}

function wbkRenderThread() {
  if (!wbThreadEl) { return; }
  const s = wbkActive();
  const th = s.thread || [];
  wbkWipe(wbThreadEl);
  const head = el("div", { class: "wb-thread-h" });
  head.appendChild(el("p", { class: "wb-thread-k", text: (WB_MODES[wbk.mode] || WB_MODES.qa) + " · 本机会话" }));
  head.appendChild(el("h1", { class: "wb-thread-t", text: s.title && s.title !== "新对话" ? s.title : "据本页提问" }));
  head.appendChild(el("p", { class: "wb-thread-m", text: th.length ? th.length + " 条对话 · 最近 " + wbkFmtTime(s.at) : "还没有提问" }));
  wbThreadEl.appendChild(head);

  const pending = wbk.busy && wbk.pendingSession === s.id;
  if (!th.length && !pending) {
    const empty = el("div", { class: "w1-empty" });
    empty.appendChild(el("p", { class: "w1-kicker", text: "工作台" }));
    empty.appendChild(el("p", { class: "w1-empty-t", text: "问一句，答案按步骤展开" }));
    empty.appendChild(el("p", { class: "w1-empty-p", text: "编号会渲染成步骤卡，反引号里的命令渲染成命令块，引用标成上标；右栏只列后端真正返回的字数、脱敏与原文。" }));
    let hint = "AI 未配置：服务器上没有 ai.token。";
    if (ai && ai.enabled) { hint = "当前模式：" + (WB_MODES[wbk.mode] || WB_MODES.qa); }
    else if (ai && ai.disabled) { hint = "AI 外发已关闭，顶栏的「AI 开」可以打开。"; }
    empty.appendChild(el("p", { class: "w1-hint", text: hint }));
    wbThreadEl.appendChild(empty);
  }

  th.forEach(function (t) {
    const turn = aiTurnEl({ q: t.q, d: t.d, err: t.err });
    if (t.savedId) {
      turn.appendChild(el("button", { class: "btn-mini", type: "button", text: "打开已存草稿",
        onclick: function () { wbkClose(true); goEntry(t.savedId); } }));
    } else if (t.d?.answer && !t.d.refused) {
      turn.appendChild(el("button", { class: "btn-mini", type: "button", text: "保存为草稿笔记",
        onclick: async function (ev) {
          const button = ev.currentTarget;
          button.disabled = true;
          try {
            const cited = new Set((t.d.cites || []).map(c => c.id));
            const passages = (t.d.passages || []).filter(p => cited.has(p.id));
            const refs = passages.map(p => {
              const revision = p.revision ? " · 版本 " + p.revision : "";
              return "[[" + p.id + "]]" + revision + "\n\n"
                + String(p.text || "").split("\n").map(line => "> " + line).join("\n");
            });
            const draft = await api("/api/entry", {
              method: "POST", body: {
                type: t.mode === "runbook" ? "runbook" : "guide",
                title: "AI 草稿 · " + t.q.replace(/\s+/g, " ").slice(0, 60),
                body: "## 问题\n\n" + t.q + "\n\n## 待核验的回答\n\n" + t.d.answer
                  + "\n\n## 引用快照\n\n" + refs.join("\n\n"),
                meta: { status: "draft", related: Array.from(cited) }
              }
            });
            if (!draft.id) { throw new Error("未返回笔记编号"); }
            t.savedId = draft.id;
            wbkSave();
            wbkRenderThread();
            loadList();
            loadFolders();
          } catch (err) {
            flash("草稿保存失败：" + err.message, true);
            button.disabled = false;
          }
        } }));
    }
    wbThreadEl.appendChild(turn);
  });

  if (pending) {
    const box = el("div", { class: "ai-turn w1-turn" });
    box.appendChild(el("p", { class: "w1-q", text: wbk.pendingQ }));
    const a = el("div", { class: "w1-a" });
    a.appendChild(el("p", { class: "w1-hint", text: "检索并作答中…" }));
    box.appendChild(a);
    wbThreadEl.appendChild(box);
  }
  wbThreadEl.scrollTop = wbThreadEl.scrollHeight;
}

function wbkRenderCtx() {
  if (!wbCtxEl) { return; }
  const s = wbkActive();
  const d = wbkLastAnswer(s);
  wbkWipe(wbCtxEl);
  wbCtxEl.appendChild(el("p", { class: "wb-ctx-k", text: "知识上下文" }));
  wbCtxEl.appendChild(el("p", { class: "wb-ctx-h2", text: "本次发送" }));
  const row = function (k, v) {
    const r = el("div", { class: "wb-ctx-row" });
    r.appendChild(el("span", { text: k }));
    r.appendChild(el("b", { text: v }));
    return r;
  };
  if (d) {
    wbCtxEl.appendChild(row("发送", w1Fmt(Number(d.sent_chars) || 0) + " 字"));
    wbCtxEl.appendChild(row("脱敏", (Number(d.redacted) || 0) + " 处"));
  } else {
    wbCtxEl.appendChild(el("p", { class: "wb-ctx-empty", text: "还没有提问。提问后这里显示后端真正返回的发送字数、脱敏处数与命中的原文。" }));
  }
  let quota = "—";
  if (ai && ai.enabled) { quota = (typeof ai.used === "number" ? ai.used : "—") + "/" + (typeof ai.limit === "number" ? ai.limit : "—"); }
  else if (ai && ai.disabled) { quota = "外发已关闭"; }
  else { quota = "未配置"; }
  wbCtxEl.appendChild(row("今日额度", quota));
  if (d && d.mode && WB_MODES[d.mode]) { wbCtxEl.appendChild(row("模式回显", WB_MODES[d.mode])); }

  if (!d) { return; }
  const ps = d.passages || [];
  const srcs = d.sources || [];
  wbCtxEl.appendChild(el("p", { class: "wb-ctx-h2", text: "命中的原文 · " + ps.length + " 段" }));
  if (!ps.length) { wbCtxEl.appendChild(el("p", { class: "wb-ctx-empty", text: "后端这次没有返回原文段落。" })); }
  ps.forEach(function (p, i) {
    if (!p.id) { return; }
    const no = wbkSeqOf(d, p.id) || (i + 1);
    const chars = String(p.text || "").replace(/\s/g, "").length;
    wbCtxEl.appendChild(aiVersionedCite(p, "wb-ctx-src", "段 " + no + " · " + w1Fmt(chars) + " 字"));
  });
  if (srcs.length) {
    wbCtxEl.appendChild(el("p", { class: "wb-ctx-h2", text: "来源 · " + srcs.length + " 篇" }));
    srcs.forEach(function (x) {
      wbCtxEl.appendChild(el("p", { class: "wb-ctx-p", text: String(x.title || x.id) }));
    });
  }
}

function wbkRenderFoot(d) {
  if (!wbEgressEl || !wbMetaEl) { return; }
  if (d) {
    wbEgressEl.textContent = "发送 " + w1Fmt(Number(d.sent_chars) || 0) + " 字给外部模型 · 脱敏 " + (Number(d.redacted) || 0) + " 处";
  } else {
    wbEgressEl.textContent = "";
  }
  let tail = "AI 未配置";
  if (ai && ai.enabled) { tail = "今日 " + (typeof ai.used === "number" ? ai.used : "—") + "/" + (typeof ai.limit === "number" ? ai.limit : "—"); }
  else if (ai && ai.disabled) { tail = "AI 外发已关闭"; }
  wbMetaEl.textContent = tail;
}

function wbkRender() {
  wbkRenderHist();
  wbkRenderThread();
  wbkRenderCtx();
  wbkRenderFoot(wbkLastAnswer(wbkActive()));
}

function wbkSetMode(mode, persist) {
  if (!WB_MODES[mode]) { return; }
  wbk.mode = mode;
  const s = wbkActive();
  if (persist !== false) { s.mode = mode; wbkSave(); }
  if (wbModesEl) {
    const btns = wbModesEl.querySelectorAll(".wb-mode");
    for (let i = 0; i < btns.length; i++) {
      const on = btns[i].getAttribute("data-mode") === mode;
      btns[i].classList.toggle("is-on", on);
      btns[i].setAttribute("aria-selected", on ? "true" : "false");
    }
  }
  const keep = wbThreadEl ? wbThreadEl.scrollTop : 0;
  wbkRenderThread();
  if (wbThreadEl) { wbThreadEl.scrollTop = keep; }
  wbkRenderCtx();
}

async function wbkSend() {
  if (!wbEl || wbk.busy) { return; }
  const q = String(wbInputEl ? wbInputEl.value : "").trim();
  if (!q) { return; }
  const mode = wbk.mode;
  const s = wbkActive();
  if (!Array.isArray(s.thread)) { s.thread = []; }
  const observationInput = $("wb-observation");
  const observation = observationInput?.value.trim() || "";
  if (wbInputEl) { wbInputEl.value = ""; }
  wbk.busy = true;
  wbk.pendingSession = s.id;
  wbk.pendingQ = q;
  wbkRenderThread();
  let data = null;
  let errText = "";
  try {
    const askBody = aiAskBody(q, mode, s.serverSid || "");
    askBody.history = recentAiHistory(s.thread);
    if (observation) { askBody.observation = observation; }
    data = await api("/api/ai/ask", { method: "POST", body: askBody });
  } catch (err) {
    errText = aiErrText(err);
  }
  if (data?.session_id) { s.serverSid = data.session_id; }
  if (data && observationInput?.value.trim() === observation) { observationInput.value = ""; }
  wbk.busy = false;
  wbk.pendingSession = "";
  wbk.pendingQ = "";
  s.thread.push(data ? { q: q, d: data, mode: mode, at: Date.now() } : { q: q, err: errText, mode: mode, at: Date.now() });
  s.thread = s.thread.slice(-60);
  if (!s.title || s.title === "新对话") {
    s.title = q.length > 24 ? q.slice(0, 24) + "…" : q;
  }
  s.mode = mode;
  s.at = Date.now();
  wbkSave();
  wbkRender();
  if (typeof loadAiStatus === "function") { loadAiStatus(); }
}

function wbkToggleHist(on) {
  if (!wbEl) { return; }
  const open = on === undefined ? !wbEl.classList.contains("is-hist") : !!on;
  wbEl.classList.toggle("is-hist", open);
  if (open) { wbEl.classList.remove("is-ctx"); }
  if (wbHistBtnEl) { wbHistBtnEl.setAttribute("aria-expanded", open ? "true" : "false"); }
  if (wbCtxBtnEl && !wbEl.classList.contains("is-ctx")) { wbCtxBtnEl.setAttribute("aria-expanded", "false"); }
  if (wbScrimEl) { wbScrimEl.hidden = !(open || wbEl.classList.contains("is-ctx")); }
}
function wbkToggleCtx(on) {
  if (!wbEl) { return; }
  const open = on === undefined ? !wbEl.classList.contains("is-ctx") : !!on;
  wbEl.classList.toggle("is-ctx", open);
  if (open) { wbEl.classList.remove("is-hist"); }
  if (wbCtxBtnEl) { wbCtxBtnEl.setAttribute("aria-expanded", open ? "true" : "false"); }
  if (wbHistBtnEl && !wbEl.classList.contains("is-hist")) { wbHistBtnEl.setAttribute("aria-expanded", "false"); }
  if (wbScrimEl) { wbScrimEl.hidden = !(open || wbEl.classList.contains("is-hist")); }
}
function wbkCloseDrawers() {
  if (!wbEl) { return; }
  wbEl.classList.remove("is-ctx", "is-hist");
  if (wbCtxBtnEl) { wbCtxBtnEl.setAttribute("aria-expanded", "false"); }
  if (wbHistBtnEl) { wbHistBtnEl.setAttribute("aria-expanded", "false"); }
  if (wbScrimEl) { wbScrimEl.hidden = true; }
}

function wbkOpen() {
  if (!wbEl) { return; }
  wbk.midTop = midEl ? midEl.scrollTop : 0;
  wbk.logTop = aiLogEl ? aiLogEl.scrollTop : 0;
  if (!wbk.busy) { wbkLoad(); }
  const firstWorkbenchSession = !wbk.store.list.length;
  const s = wbkActive();
  if (firstWorkbenchSession && Array.isArray(ai.thread) && ai.thread.length) {
    s.thread = ai.thread.map(function (t) { return { q: t.q, d: t.d, err: t.err, at: Date.now() }; });
    if (!s.title || s.title === "新对话") { s.title = String(s.thread[0].q || "").slice(0, 24) || "新对话"; }
    wbkSave();
  }
  wbEl.hidden = false;
  document.documentElement.classList.add("wb-open");
  wbkCloseDrawers();
  wbkSetMode(WB_MODES[s.mode] ? s.mode : "qa", false);
  wbkRender();
  if (wbInputEl) { wbInputEl.focus(); }
}
function wbkClose(keepScroll) {
  if (!wbEl || wbEl.hidden) { return; }
  wbEl.hidden = true;
  document.documentElement.classList.remove("wb-open");
  wbkCloseDrawers();
  if (!keepScroll) {
    if (midEl) { midEl.scrollTop = wbk.midTop; }
    if (aiLogEl) { aiLogEl.scrollTop = wbk.logTop; }
  }
  if (wbInputEl) { wbInputEl.blur(); }
  const back = $("btn-ask");
  if (back && typeof back.focus === "function") { back.focus(); }
}

function wbkBind() {
  if (!wbEl) { return; }
  if (wbExpandEl) { wbExpandEl.addEventListener("click", function () { wbkOpen(); }); }
  if (wbBackEl) { wbBackEl.addEventListener("click", function () { wbkClose(); }); }
  if (wbNewEl) {
    wbNewEl.addEventListener("click", function () {
      wbk.store.active = "";
      wbkNewSession();
      wbkCloseDrawers();
      wbkRender();
      if (wbInputEl) { wbInputEl.focus(); }
    });
  }
  if (wbModesEl) {
    wbModesEl.addEventListener("click", function (ev) {
      const b = ev.target && ev.target.closest ? ev.target.closest(".wb-mode") : null;
      if (!b) { return; }
      wbkSetMode(b.getAttribute("data-mode"));
    });
  }
  if (wbFormEl) {
    wbFormEl.addEventListener("submit", function (ev) { ev.preventDefault(); wbkSend(); });
  }
  if (wbInputEl) {
    wbInputEl.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); wbkSend(); }
    });
  }
  if (wbHistBtnEl) { wbHistBtnEl.addEventListener("click", function () { wbkToggleHist(); }); }
  if (wbCtxBtnEl) { wbCtxBtnEl.addEventListener("click", function () { wbkToggleCtx(); }); }
  if (wbScrimEl) { wbScrimEl.addEventListener("click", function () { wbkCloseDrawers(); }); }
  if (wbThreadEl) {
    wbThreadEl.addEventListener("click", function (ev) {
      const t = ev.target;
      if (!t || !t.closest) { return; }
      if (t.closest(".w1-ev-t, .w1-ev-go, .w1-sup")) { wbkClose(true); }
    }, true);
  }
  wbkLoad();
}

wbkBind();


/* OnDeck — Shared Core, Auth, Chrome, Modals, Workspace Picker & Push Flow */
(() => {
  "use strict";

  const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const DAY_LETTERS = ["M", "T", "W", "T", "F", "S", "S"];
  const PAGE_TITLES = {
    dashboard: "Dashboard",
    screens: "Screens",
    media: "Media",
    playlists: "Playlists",
    layouts: "Layouts",
    schedules: "Schedules",
    alerts: "Emergency Alerts",
    activity: "Audit Log",
  };

  const state = {
    user: null,
    authEnabled: true,
    view: "dashboard",
    globalGroup: "",
    // Screens
    screenViewMode: "list",
    screenSearch: "",
    screenStatusFilter: "",
    screenTagFilter: "",
    screenPerPage: 100,
    screenPage: 1,
    screenSortKey: "name",
    screenSortDir: "asc",
    screenSelected: new Set(),
    screenColumns: { id: true, content: true, uptime: true, resolution: true, mode: true, tags: false },
    selectedScreenId: null,
    screenTab: "basic",
    screenDraft: null,
    screenDirty: false,
    screenDeviceInfo: null,
    screenDeviceInfoFor: null,
    screenDeviceInfoLoading: false,
    screenScreenshotUrl: null,
    screenScreenshotAt: null,
    screenScreenshotLoading: false,
    screenScreenshotError: null,
    screenPreviewMode: "sim",
    screenConsoleText: "",
    screenWifiScan: null,
    screenWifiScanning: false,
    // Media
    mediaType: "",
    mediaSearch: "",
    mediaExpiredOnly: false,
    mediaSort: "name",
    mediaViewMode: "list",
    mediaSelected: new Set(),
    editingMediaId: null,
    mediaDraft: null,
    mediaTab: "basic",
    // Playlists
    playlistSearch: "",
    playlistViewMode: "list",
    playlistSelected: new Set(),
    editingPlaylistId: null,
    playlistDraft: null,
    playlistFolderView: false,
    pickerSearch: "",
    pickerType: "",
    // Layouts
    layoutSearch: "",
    layoutFilter: "all",
    layoutViewMode: "grid",
    layoutSelected: new Set(),
    editingShowId: null,
    showDraft: null,
    showUndo: [],
    showRedo: [],
    showZoom: 1,
    showSnap: true,
    showLayersOpen: true,
    selectedRegionIdx: 0,
    // Schedules
    scheduleScreenId: null,
    schedSearch: "",
    schedViewMode: "week", // month | week | day
    schedAnchorDate: new Date(),
    // Alerts
    alertsTab: "types",
    alertsSearch: "",
    // Audit Log
    auditTab: "log",
    auditSearch: "",
    auditFrom: "",
    auditTo: "",
    auditPerPage: 25,
    auditPage: 1,
    auditSortKey: "id",
    auditSortDir: "desc",
    // Data
    provisionDefaults: null,
    health: null,
    screens: [],
    groups: [],
    playlists: [],
    shows: [],
    media: [],
    schedules: [],
    alerts: [],
    activities: [],
  };

  // Theme
  function applyTheme(pref) {
    const mode = pref || localStorage.getItem("ondeck_theme") || "light";
    localStorage.setItem("ondeck_theme", mode);
    if (mode === "system") {
      const dark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
      document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
    } else {
      document.documentElement.setAttribute("data-theme", mode);
    }
  }
  applyTheme();

  // Utilities
  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, c => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  function safeHttpUrl(raw) {
    const s = String(raw ?? "").trim();
    if (!s) return "";
    try {
      const u = new URL(s, window.location.origin);
      if (u.protocol === "http:" || u.protocol === "https:") {
        if (/^https?:\/\//i.test(s) || (s.startsWith("/") && !s.startsWith("//"))) return u.href;
      }
    } catch {}
    return "";
  }

  const _ALLOWED_HTML_TAGS = new Set([
    "B","STRONG","I","EM","U","S","STRIKE","DEL","BR","P","DIV","SPAN","FONT",
    "UL","OL","LI","H1","H2","H3","H4","H5","H6","TABLE","THEAD","TBODY","TFOOT",
    "TR","TD","TH","SUB","SUP","HR","A",
  ]);
  const _DROP_HTML_TAGS = new Set([
    "SCRIPT","STYLE","IFRAME","SVG","MATH","OBJECT","EMBED","TEMPLATE","FORM",
    "INPUT","BUTTON","TEXTAREA","SELECT","OPTION","META","LINK","BASE","NOSCRIPT",
    "TITLE","HEAD","APPLET","FRAME","FRAMESET","AUDIO","VIDEO","SOURCE","TRACK","CANVAS","PORTAL",
  ]);
  const _ALLOWED_CSS_PROPS = new Set([
    "font-family","font-size","font-weight","font-style","text-decoration","color",
    "background-color","line-height","letter-spacing","text-align","direction",
    "text-shadow","border","border-top","border-right","border-bottom","border-left",
    "border-color","border-style","border-width","border-radius","padding","padding-top",
    "padding-right","padding-bottom","padding-left","margin","margin-top","margin-right",
    "margin-bottom","margin-left","opacity","pointer-events","height","width","min-height",
    "max-width","vertical-align","white-space","word-break","overflow-wrap",
  ]);
  const _UNSAFE_CSS_RE = /(url\s*\(|expression\s*\(|@import|javascript:|vbscript:|data:|behavior\s*:|-moz-binding|[{}\\])/i;

  function sanitizeCssDecl(raw) {
    if (!raw || typeof raw !== "string" || raw.includes("{") || raw.includes("}")) return "";
    const out = [];
    for (const pair of raw.split(";")) {
      const idx = pair.indexOf(":");
      if (idx < 0) continue;
      const k = pair.slice(0, idx).trim().toLowerCase();
      const v = pair.slice(idx + 1).replace(/[\x00-\x1f\x7f]/g, "").trim();
      if (!k || !v || !_ALLOWED_CSS_PROPS.has(k) || _UNSAFE_CSS_RE.test(v)) continue;
      if (v.includes('"') && k !== "font-family") continue;
      out.push(`${k}: ${v}`);
    }
    return out.length ? out.join("; ") + ";" : "";
  }

  function sanitizeHtml(raw) {
    if (!raw || typeof raw !== "string") return "";
    const doc = new DOMParser().parseFromString(`<body>${raw}</body>`, "text/html");
    const walk = (node) => {
      for (const child of Array.from(node.childNodes)) {
        if (child.nodeType === 1) {
          const tag = child.tagName.toUpperCase();
          if (_DROP_HTML_TAGS.has(tag)) {
            child.remove();
            continue;
          }
          if (!_ALLOWED_HTML_TAGS.has(tag)) {
            const frag = doc.createDocumentFragment();
            walk(child);
            while (child.firstChild) frag.appendChild(child.firstChild);
            child.replaceWith(frag);
            continue;
          }
          for (const attr of Array.from(child.attributes)) {
            const k = attr.name.toLowerCase();
            if (k.startsWith("on")) { child.removeAttribute(attr.name); continue; }
            if (k === "style") {
              const sc = sanitizeCssDecl(attr.value);
              if (sc) child.setAttribute("style", sc); else child.removeAttribute("style");
              continue;
            }
            if (tag === "A" && k === "href") {
              const u = safeHttpUrl(attr.value);
              if (u) child.setAttribute("href", u); else child.removeAttribute("href");
              continue;
            }
            if (tag === "A" && (k === "target" || k === "rel")) {
              if (k === "target" && attr.value === "_blank") child.setAttribute("rel", "noopener noreferrer");
              else if (k === "target" && attr.value !== "_self") child.removeAttribute("target");
              continue;
            }
            if (tag === "FONT" && ["color","face","size"].includes(k)) {
              if (_UNSAFE_CSS_RE.test(attr.value)) child.removeAttribute(attr.name);
              continue;
            }
            if ((tag === "TD" || tag === "TH") && ["colspan","rowspan","align","valign"].includes(k)) {
              if ((k === "colspan" || k === "rowspan") && !/^\d+$/.test(attr.value)) child.removeAttribute(attr.name);
              continue;
            }
            if (tag === "TABLE" && ["border","cellpadding","cellspacing","align"].includes(k)) continue;
            if (["dir","lang","title"].includes(k)) continue;
            child.removeAttribute(attr.name);
          }
          walk(child);
        } else if (child.nodeType === 8) {
          child.remove();
        }
      }
    };
    walk(doc.body);
    return doc.body.innerHTML;
  }

  function stripHtmlToText(raw) {
    if (!raw || typeof raw !== "string") return "";
    const doc = new DOMParser().parseFromString(`<body>${raw}</body>`, "text/html");
    return (doc.body.textContent || "").trim();
  }

  function fmtBytes(b) {
    if (!b) return "—";
    if (b >= 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(1)} MB`;
    return `${(b / 1024).toFixed(0)} KB`;
  }

  function fmtDur(sec) {
    if (sec === null || sec === undefined || sec <= 0) return "";
    const s = Math.round(sec);
    const m = Math.floor(s / 60);
    const rem = s % 60;
    return `${m}:${String(rem).padStart(2, "0")}`;
  }

  function fmtHMS(sec) {
    const s = Math.max(0, Math.round(sec || 0));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const rem = s % 60;
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
  }

  function fmtUptime(sec) {
    if (sec === null || sec === undefined || sec < 0) return "—";
    const s = Math.floor(sec);
    const d = Math.floor(s / 86400);
    const h = Math.floor((s % 86400) / 3600);
    const m = Math.floor((s % 3600) / 60);
    if (d > 0) return `${d}d ${String(h).padStart(2, "0")}h ${String(m).padStart(2, "0")}m`;
    if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m`;
    return `${m}m`;
  }

  function fmtYodeckDate(iso) {
    if (!iso) return "—";
    try {
      const d = new Date(iso);
      const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
      const day = d.getDate();
      const suf = (day % 10 === 1 && day !== 11) ? "st" : (day % 10 === 2 && day !== 12) ? "nd" : (day % 10 === 3 && day !== 13) ? "rd" : "th";
      const hh = String(d.getHours()).padStart(2, "0");
      const mm = String(d.getMinutes()).padStart(2, "0");
      return `${months[d.getMonth()]} ${day}${suf}, ${d.getFullYear()} - ${hh}:${mm}`;
    } catch { return String(iso); }
  }

  function shortDate(iso) { return iso ? String(iso).slice(0, 10) : ""; }

  function isMediaExpired(m) {
    if (!m || !m.valid_before) return false;
    const t = Date.parse(m.valid_before);
    return Number.isFinite(t) && t < Date.now();
  }

  function isMIS() { return Boolean(state.user && state.user.role === "mis"); }

  const CONTENT_KIND_LABELS = {
    layout: "Layout",
    playlist: "Playlist",
    image: "Image",
    video: "Video",
    url: "Web Page",
  };

  function contentMeta(id) {
    if (!id) return null;
    const sh = (state.shows || []).find(s => s.id === id);
    if (sh) return { id: sh.id, name: sh.name, kind: "layout", kindLabel: "Layout" };
    const pl = (state.playlists || []).find(p => p.id === id);
    if (pl) return { id: pl.id, name: pl.name, kind: "playlist", kindLabel: "Playlist" };
    const m = (state.media || []).find(x => x.id === id);
    if (m) {
      const k = String(m.type || m.media_type || "").toLowerCase();
      const kind = ["image", "video", "url"].includes(k) ? k : "image";
      return { id: m.id, name: m.name, kind, kindLabel: CONTENT_KIND_LABELS[kind] || "Media" };
    }
    return null;
  }

  function contentSelectOptionsHtml(selectedId, opts = {}) {
    const allowEmpty = Boolean(opts.allowEmpty);
    const emptyLabel = opts.emptyLabel || "(None / Idle)";
    const filterType = opts.filterType || "all";
    const byName = (a, b) => String(a.name || "").localeCompare(String(b.name || ""));
    const optHtml = (id, name) => `<option value="${esc(id)}" ${selectedId === id ? "selected" : ""}>${esc(name)}</option>`;
    const mType = (m) => String(m.type || m.media_type || "").toLowerCase();
    const groups = [
      ["layout", "Layouts", (state.shows || []).slice().sort(byName)],
      ["playlist", "Playlists", (state.playlists || []).slice().sort(byName)],
      ["image", "Images", (state.media || []).filter(m => mType(m) === "image").sort(byName)],
      ["video", "Videos", (state.media || []).filter(m => mType(m) === "video").sort(byName)],
      ["url", "Web Pages", (state.media || []).filter(m => mType(m) === "url").sort(byName)],
    ];
    let html = allowEmpty ? `<option value="" ${!selectedId ? "selected" : ""}>${esc(emptyLabel)}</option>` : "";
    if (filterType !== "all") {
      const g = groups.find(([k]) => k === filterType);
      const list = g ? g[2] : [];
      html += list.map(item => optHtml(item.id, item.name)).join("");
      return html;
    }
    for (const [, label, list] of groups) {
      if (!list.length) continue;
      html += `<optgroup label="${esc(label)}">${list.map(item => optHtml(item.id, item.name)).join("")}</optgroup>`;
    }
    return html;
  }

  function groupById(id) { return state.groups.find(g => Number(g.id) === Number(id)) || null; }
  function groupByKey(key) { return state.groups.find(g => g.key === key) || null; }
  function screensInActiveGroup() {
    if (!state.globalGroup) return state.screens;
    return state.screens.filter(s => (s.groups || []).includes(state.globalGroup));
  }

  function downloadBlob(filename, content, mime = "text/csv;charset=utf-8") {
    const blob = content instanceof Blob ? content : new Blob([content], { type: mime });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  }

  function toast(msg, kind = "info") {
    const stack = document.getElementById("toast-stack");
    const el = document.createElement("div");
    el.className = `toast ${kind === "ok" ? "toast-ok" : kind === "err" ? "toast-err" : ""}`;
    el.textContent = msg;
    stack.appendChild(el);
    setTimeout(() => el.remove(), 3600);
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, opts);
    if (res.status === 401) {
      window.location.href = "/login";
      const err = new Error("Authentication required");
      err.status = 401;
      throw err;
    }
    const raw = await res.text();
    let parsed = null;
    if (raw) {
      try { parsed = JSON.parse(raw); } catch {}
    }
    if (!res.ok) {
      let detail = "";
      if (parsed && typeof parsed === "object") {
        detail = typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail || parsed);
      } else {
        detail = raw.trim();
      }
      const err = new Error(detail || `HTTP ${res.status}`);
      err.status = res.status;
      throw err;
    }
    return parsed !== null ? parsed : {};
  }

  let _modalOnClose = null;

  function openModal({ title, bodyHtml, footerHtml = "", size = "", onMount = null, onClose = null }) {
    if (typeof _modalOnClose === "function") {
      const prev = _modalOnClose;
      _modalOnClose = null;
      try { prev(); } catch {}
    }
    _modalOnClose = typeof onClose === "function" ? onClose : null;
    const bd = document.getElementById("modal-backdrop");
    const dlg = document.getElementById("modal-dialog");
    const ft = document.getElementById("modal-footer");
    document.getElementById("modal-title").textContent = title;
    document.getElementById("modal-body").innerHTML = bodyHtml;
    if (footerHtml) {
      ft.innerHTML = footerHtml;
      ft.classList.remove("hidden");
    } else {
      ft.innerHTML = "";
      ft.classList.add("hidden");
    }
    dlg.classList.toggle("modal-wide", size === "wide");
    dlg.classList.toggle("modal-sm", size === "sm");
    bd.classList.remove("hidden");
    if (onMount) onMount(document.getElementById("modal-body"), ft);
  }

  function closeModal() {
    const bd = document.getElementById("modal-backdrop");
    if (bd.classList.contains("hidden") && !_modalOnClose) return;
    bd.classList.add("hidden");
    document.getElementById("modal-body").innerHTML = "";
    const ft = document.getElementById("modal-footer");
    ft.innerHTML = "";
    ft.classList.add("hidden");
    if (typeof _modalOnClose === "function") {
      const cb = _modalOnClose;
      _modalOnClose = null;
      try { cb(); } catch {}
    }
  }

  function confirmModal({ title = "Confirm Action", message = "", confirmLabel = "Confirm", danger = false, warning = "" }) {
    return new Promise((resolve) => {
      let settled = false;
      const done = (val) => {
        if (settled) return;
        settled = true;
        resolve(val);
      };
      openModal({
        title,
        size: "sm",
        bodyHtml: `
          <p style="margin:0;line-height:1.5;color:var(--text-heading);">${esc(message).replace(/\n/g, "<br/>")}</p>
          ${warning ? `<div style="margin-top:12px;padding:10px 12px;border-radius:6px;background:var(--red-soft);border:1px solid #fecaca;color:#b91c1c;font-size:12.5px;">${esc(warning)}</div>` : ""}
        `,
        footerHtml: `
          <button type="button" class="btn btn-gray" id="cm-cancel">Cancel</button>
          <button type="button" class="btn ${danger ? "btn-danger-solid" : "btn-primary"}" id="cm-ok">${esc(confirmLabel)}</button>
        `,
        onMount: (_b, ft) => {
          ft.querySelector("#cm-cancel").addEventListener("click", () => { done(false); closeModal(); });
          ft.querySelector("#cm-ok").addEventListener("click", () => { done(true); closeModal(); });
        },
        onClose: () => done(false),
      });
    });
  }

  function closeAllActionMenus() {
    document.querySelectorAll(".action-menu-dropdown").forEach(m => m.classList.add("hidden"));
    document.getElementById("ws-dropdown").classList.add("hidden");
    document.getElementById("user-dropdown").classList.add("hidden");
    document.getElementById("btn-user-menu").setAttribute("aria-expanded", "false");
  }

  function clearScreenScreenshot() {
    if (state.screenScreenshotUrl) {
      try { URL.revokeObjectURL(state.screenScreenshotUrl); } catch {}
    }
    state.screenScreenshotUrl = null;
    state.screenScreenshotAt = null;
    state.screenScreenshotError = null;
    state.screenScreenshotLoading = false;
  }

  function searchIconSvg() {
    return `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>`;
  }

  let _alertBannerKey = "";

  // Global Active Emergency Alert Banner + 1s Countdown Ticker
  function renderGlobalAlertBanner(tickOnly = false) {
    const bar = document.getElementById("global-alert-banner");
    const active = state.alerts.filter(a => a.active);
    if (!active.length) {
      bar.classList.add("hidden");
      bar.innerHTML = "";
      _alertBannerKey = "";
      return;
    }
    const a = active[0];
    const remSec = a.end_time ? Math.max(0, Math.floor((Date.parse(a.end_time) - Date.now()) / 1000)) : 0;
    const key = `${a.id}:${a.name}:${active.length}:${a.end_time || ""}:${a.active_group_id || ""}:${isMIS()}`;
    if (tickOnly && key === _alertBannerKey) {
      const codeEl = bar.querySelector("#gab-countdown");
      if (codeEl) { codeEl.textContent = fmtHMS(remSec); return; }
    }
    _alertBannerKey = key;
    bar.classList.remove("hidden");
    const grp = a.active_group_id !== null && a.active_group_id !== undefined ? groupById(a.active_group_id) : (a.target_group_id ? groupById(a.target_group_id) : null);
    const targetTxt = grp ? `${grp.name} (${grp.screen_ids.length} screens)` : `${(a.target_screen_ids || []).length} screen(s)`;
    bar.innerHTML = `
      <div class="global-alert-banner-left">
        <span>&#9888; ACTIVE ALERT: ${esc(a.name)}</span>
        <span style="opacity:0.9;font-weight:400;">&middot; ${esc(targetTxt)}${a.end_time ? ` &middot; Expires in <code id="gab-countdown">${fmtHMS(remSec)}</code>` : ""}${active.length > 1 ? ` &middot; (+${active.length - 1} more)` : ""}</span>
      </div>
      <div style="display:flex;gap:8px;">
        ${isMIS() ? `<button type="button" class="btn-stop-alert" id="gab-view">Manage</button><button type="button" class="btn-stop-alert" id="gab-stop">Stop Broadcast</button>` : ""}
      </div>
    `;
    const vb = bar.querySelector("#gab-view");
    if (vb) vb.addEventListener("click", () => navigate("alerts"));
    const sb = bar.querySelector("#gab-stop");
    if (sb) sb.addEventListener("click", () => stopAllAlerts());
  }

  async function stopAllAlerts() {
    const ok = await confirmModal({
      title: "Stop All Active Emergency Alerts?",
      message: "All screens currently showing an emergency broadcast will return to their normal schedule.",
      confirmLabel: "Stop All Broadcasts",
      danger: true,
    });
    if (!ok) return;
    try {
      await api("/api/alerts/clear", { method: "POST" });
      toast("All emergency broadcasts stopped", "ok");
      await loadAll();
    } catch (err) { toast(`Failed to stop alerts: ${err.message}`, "err"); }
  }

  let _loadGen = 0;

  async function loadAll() {
    const myGen = ++_loadGen;
    const [health, screens, groups, playlists, shows, media, schedules, alerts, activities] = await Promise.all([
      api("/api/health"),
      api("/api/screens"),
      api("/api/groups"),
      api("/api/playlists"),
      api("/api/shows"),
      api("/api/media"),
      api("/api/schedules"),
      api("/api/alerts"),
      api("/api/activities?limit=200"),
    ]);
    if (myGen !== _loadGen) return;
    Object.assign(state, { health, screens, groups, playlists, shows, media, schedules, alerts, activities });
    if (isMIS() && !state.provisionDefaults) {
      api("/api/provision/defaults").then(d => { state.provisionDefaults = d; }).catch(() => {});
    }
    updateChrome();
    renderActiveView();
  }

  function renderWorkspaceDropdown(filter = "") {
    const listEl = document.getElementById("ws-list");
    const q = filter.trim().toLowerCase();
    const groups = state.groups.filter(g => !q || g.name.toLowerCase().includes(q) || g.key.toLowerCase().includes(q));
    listEl.innerHTML = `
      <button type="button" class="ws-option ${!state.globalGroup ? "active" : ""}" data-ws-key="">
        <span>All Workspaces</span>
        <span class="muted">${state.screens.length}</span>
      </button>
      ${groups.map(g => `
        <button type="button" class="ws-option ${state.globalGroup === g.key ? "active" : ""}" data-ws-key="${esc(g.key)}">
          <span>${esc(g.name)}</span>
          <span class="muted">${g.screen_ids.length}</span>
        </button>`).join("") || `<div class="muted" style="padding:10px;">No matching workspaces</div>`}
    `;
    listEl.querySelectorAll("[data-ws-key]").forEach(btn => {
      btn.addEventListener("click", () => {
        state.globalGroup = btn.dataset.wsKey;
        document.getElementById("ws-dropdown").classList.add("hidden");
        updateChrome();
        renderActiveView();
      });
    });
  }

  function updateChrome() {
    const c = (state.health && state.health.counts) || {};
    document.getElementById("server-tz").textContent = (state.health && state.health.timezone) || "America/Los_Angeles";
    const brandSub = document.getElementById("brand-sub");
    if (brandSub && state.health && state.health.org_name) {
      brandSub.textContent = state.health.org_name;
    }

    const alertBadge = document.getElementById("nav-alerts-badge");
    const activeAlerts = c.alerts_active || 0;
    alertBadge.textContent = activeAlerts;
    alertBadge.classList.toggle("hidden", activeAlerts === 0);

    // 2-state Yodeck Push button (hidden inside Screen Details where "Save & Push to this Screen" lives)
    const pending = c.pending_changes || 0;
    const pushBtn = document.getElementById("btn-push-screens");
    const pushLabel = document.getElementById("btn-push-label");
    pushBtn.classList.toggle("hidden", state.view === "screens" && Boolean(state.selectedScreenId));
    pushBtn.classList.toggle("has-pending", pending > 0);
    pushLabel.textContent = pending > 0 ? `Push to Screens? (${pending})` : "Changes pushed";

    // Workspace trigger label
    const grp = state.globalGroup ? groupByKey(state.globalGroup) : null;
    document.getElementById("ws-trigger-label").textContent = grp ? `${grp.name}` : "All Workspaces";
    renderGlobalAlertBanner();
  }

  function applyUserChrome() {
    const u = state.user;
    if (!u) return;
    const mis = isMIS();
    document.querySelectorAll('[data-mis-only="true"]').forEach(el => el.classList.toggle("hidden", !mis));
    const roleLabel = state.authEnabled
      ? (mis ? "MIS (Full Admin)" : "Marketing (Content & Schedules)")
      : "Local Admin (Auth disabled)";
    document.getElementById("user-menu-fullname").textContent = u.display_name || u.username;
    document.getElementById("user-menu-meta").textContent = `${u.username} · ${roleLabel}`;
    const logoutBtn = document.getElementById("btn-logout");
    if (logoutBtn) logoutBtn.classList.toggle("hidden", !state.authEnabled);
  }

  async function initAuth() {
    const res = await fetch("/api/auth/me", { cache: "no-store" });
    if (res.status === 401) { window.location.href = "/login"; return false; }
    if (!res.ok) throw new Error(`Auth check failed (HTTP ${res.status})`);
    const data = await res.json();
    state.authEnabled = data.auth_enabled !== false;
    state.user = data.user || null;
    applyUserChrome();
    return Boolean(state.user);
  }

  function navigate(view, opts = {}) {
    if (view === "alerts" && !isMIS()) view = "dashboard";
    state.view = view;
    if (opts.screenStatusFilter !== undefined) state.screenStatusFilter = opts.screenStatusFilter;
    if (opts.globalGroup !== undefined) state.globalGroup = opts.globalGroup;
    if (opts.mediaType !== undefined) state.mediaType = opts.mediaType;
    if (opts.alertsTab !== undefined) state.alertsTab = opts.alertsTab;

    if (opts.selectedScreenId !== undefined) {
      if (state.selectedScreenId !== opts.selectedScreenId) {
        state.screenTab = opts.screenTab || "basic";
        state.screenDraft = null;
        state.screenDirty = false;
        state.screenDeviceInfo = null;
        state.screenDeviceInfoFor = null;
        state.screenDeviceInfoLoading = false;
        state.screenConsoleText = "";
        state.screenWifiScan = null;
        clearScreenScreenshot();
      } else if (opts.screenTab) {
        state.screenTab = opts.screenTab;
      }
      state.screenPreviewMode = opts.screenPreviewMode || "sim";
      state.selectedScreenId = opts.selectedScreenId;
    } else if (view === "screens" && !opts.keepDetail) {
      state.selectedScreenId = null;
      state.screenDraft = null;
      clearScreenScreenshot();
    }

    if (opts.editingMediaId !== undefined) {
      state.editingMediaId = opts.editingMediaId;
      state.mediaDraft = null;
      state.mediaTab = opts.mediaTab || "basic";
    } else if (view === "media" && !opts.keepDetail) {
      state.editingMediaId = null;
      state.mediaDraft = null;
    }

    if (opts.editingPlaylistId !== undefined) {
      state.editingPlaylistId = opts.editingPlaylistId;
      state.playlistDraft = null;
    } else if (view === "playlists" && !opts.keepDetail) {
      state.editingPlaylistId = null;
      state.playlistDraft = null;
    }

    if (opts.editingShowId !== undefined) {
      state.editingShowId = opts.editingShowId;
      state.showDraft = null;
      state.showUndo = [];
      state.showRedo = [];
    } else if (view === "layouts" && !opts.keepDetail) {
      state.editingShowId = null;
      state.showDraft = null;
    }

    if (opts.scheduleScreenId !== undefined) {
      state.scheduleScreenId = opts.scheduleScreenId;
    } else if (view === "schedules" && opts.resetSchedule) {
      state.scheduleScreenId = null;
    }

    document.getElementById("page-title").textContent = PAGE_TITLES[view] || view;
    document.querySelectorAll(".nav-item").forEach(btn => {
      btn.classList.toggle("active", btn.dataset.nav === view);
    });
    const mediaGroup = document.getElementById("nav-media-group");
    if (view === "media") mediaGroup.classList.add("open");
    document.querySelectorAll(".nav-sub-item").forEach(btn => {
      btn.classList.toggle("active", view === "media" && btn.dataset.mediaType === state.mediaType);
    });
    document.querySelectorAll(".view").forEach(sec => sec.classList.remove("active"));
    const target = document.getElementById(`view-${view}`);
    if (target) target.classList.add("active");
    updateChrome();
    renderActiveView();
  }

  function renderActiveView() {
    const V = window.OnDeck.views;
    if (!V) return;
    switch (state.view) {
      case "dashboard": V.renderDashboard && V.renderDashboard(); break;
      case "screens": V.renderScreens && V.renderScreens(); break;
      case "media": V.renderMedia && V.renderMedia(); break;
      case "playlists": V.renderPlaylists && V.renderPlaylists(); break;
      case "layouts": V.renderLayouts && V.renderLayouts(); break;
      case "schedules": V.renderSchedules && V.renderSchedules(); break;
      case "alerts": V.renderAlerts && V.renderAlerts(); break;
      case "activity": V.renderAuditLog && V.renderAuditLog(); break;
    }
  }

  function openPreviewModal(screenId, defaultAt = "") {
    const sc = state.screens.find(s => s.id === screenId || String(s.yodeck_screen_id) === String(screenId));
    const title = sc ? `Live Preview — ${sc.name}` : `Live Preview — ${screenId}`;
    let activeAlert = null;
    let alertUrl = "";
    if (sc && Array.isArray(state.alerts)) {
      activeAlert = state.alerts.find(a => {
        if (!a || !a.active) return false;
        if (a.target_type === "all") return true;
        if (a.target_type === "group") {
          const gid = String(a.active_group_id || a.target_group_id || "");
          return gid && (sc.groups || []).map(String).includes(gid);
        }
        if (a.target_type === "screens") {
          const ids = (a.target_screen_ids || []).map(String);
          return ids.includes(String(sc.id)) || (sc.yodeck_screen_id && ids.includes(String(sc.yodeck_screen_id)));
        }
        return false;
      }) || null;
      if (activeAlert) {
        const ov = activeAlert.screen_url_overrides || {};
        alertUrl = ov[sc.id] || (sc.yodeck_screen_id ? ov[String(sc.yodeck_screen_id)] : "") || activeAlert.default_url || "";
      }
    }
    const urlFor = (atVal) => {
      const q = new URLSearchParams({ preview: "1" });
      if (atVal) q.set("at", atVal);
      return `/player/${encodeURIComponent(screenId)}?${q.toString()}`;
    };
    const tzName = (state.health && state.health.timezone) || "Local Time";
    const isPortrait = Boolean(sc && (sc.orientation === "portrait" || sc.rotation === "left" || sc.rotation === "right"));
    const safeAlertUrl = safeHttpUrl(alertUrl);
    const alertBannerHtml = safeAlertUrl
      ? `<div style="margin-bottom:10px;padding:8px 12px;border-radius:6px;background:rgba(242,111,38,0.12);border:1px solid rgba(242,111,38,0.35);font-size:12.5px;display:flex;align-items:center;justify-content:space-between;gap:12px;">
          <span>Live Pis open <strong>${esc(activeAlert.name || "alert URL")}</strong> top-level in Chromium (some external web apps block rendering inside cross-origin iframes).</span>
          <a class="btn btn-sm btn-primary" href="${esc(safeAlertUrl)}" target="_blank" rel="noopener noreferrer" style="white-space:nowrap;">Open Live Alert &#8599;</a>
        </div>`
      : "";
    openModal({
      title,
      size: "wide",
      bodyHtml: `
        <div class="toolbar" style="margin-bottom:10px;">
          <div class="toolbar-left">
            <label class="muted">Simulate Time (${esc(tzName)}):</label>
            <input type="datetime-local" id="prev-dt-input" class="input" />
            <button class="btn btn-sm btn-primary" id="prev-apply-btn">Apply</button>
            <button class="btn btn-sm" id="prev-now-btn">Now</button>
          </div>
          <div class="toolbar-right">
            <a class="btn btn-sm" id="prev-open-tab" href="${esc(urlFor(defaultAt))}" target="_blank" rel="noopener noreferrer">Open Fullscreen &#8599;</a>
          </div>
        </div>
        ${alertBannerHtml}
        <div class="preview-iframe-wrap ${isPortrait ? "portrait" : ""}"><iframe id="prev-iframe" src="${esc(urlFor(defaultAt))}"></iframe></div>
      `,
      onMount: (body) => {
        const dtInp = body.querySelector("#prev-dt-input");
        if (defaultAt) dtInp.value = defaultAt.slice(0, 16);
        const apply = (val) => {
          const u = urlFor(val);
          body.querySelector("#prev-iframe").src = u;
          body.querySelector("#prev-open-tab").href = u;
        };
        body.querySelector("#prev-apply-btn").addEventListener("click", () => {
          apply(dtInp.value ? `${dtInp.value}:00` : "");
        });
        body.querySelector("#prev-now-btn").addEventListener("click", () => {
          dtInp.value = "";
          apply("");
        });
      },
    });
  }

  async function openPushConfirmModal() {
    const pending = (state.health && state.health.counts && state.health.counts.pending_changes) || 0;
    const ok = await confirmModal({
      title: pending > 0 ? "Push changes to all screens?" : "Force push to all screens?",
      message: pending > 0
        ? `There are ${pending} pending change(s). All connected OnDeck screens will refresh immediately.`
        : "All changes are already pushed. Send a manual refresh signal to all connected OnDeck screens anyway?",
      confirmLabel: "Push Now",
    });
    if (!ok) return;
    try {
      const res = await api("/api/push", { method: "POST" });
      toast(`Changes pushed to screens (${res.ws_notified} live WebSocket${res.ws_notified === 1 ? "" : "s"})`, "ok");
      await loadAll();
    } catch (err) {
      toast(`Push failed: ${err.message}`, "err");
    }
  }

  function openProfileModal() {
    const u = state.user || {};
    const curTheme = localStorage.getItem("ondeck_theme") || "light";
    openModal({
      title: "My Profile",
      size: "sm",
      bodyHtml: `
        <div class="yd-form-row"><div class="yd-form-label">Display Name</div><div><strong>${esc(u.display_name || u.username)}</strong></div></div>
        <div class="yd-form-row"><div class="yd-form-label">Username</div><div><code>${esc(u.username || "")}</code></div></div>
        <div class="yd-form-row"><div class="yd-form-label">Role</div><div><span class="pill ${isMIS() ? "pill-orange" : "pill-blue"}">${state.authEnabled ? (isMIS() ? "MIS — Full Admin" : "Marketing — Content & Schedules") : "Local Admin"}</span></div></div>
        ${state.authEnabled ? `<div class="yd-form-row"><div class="yd-form-label">AD Groups</div><div>${(u.groups || []).map(g => `<span class="tag-chip">${esc(g)}</span>`).join(" ") || "—"}</div></div>` : ""}
        <div class="yd-form-row">
          <div class="yd-form-label">Appearance</div>
          <div class="segmented" id="prof-theme-seg">
            <button type="button" data-theme-val="light" class="${curTheme === "light" ? "active" : ""}">Light</button>
            <button type="button" data-theme-val="dark" class="${curTheme === "dark" ? "active" : ""}">Dark</button>
            <button type="button" data-theme-val="system" class="${curTheme === "system" ? "active" : ""}">System</button>
          </div>
        </div>
      `,
      footerHtml: `<button type="button" class="btn btn-primary" id="prof-close">Done</button>`,
      onMount: (body, ft) => {
        body.querySelectorAll("[data-theme-val]").forEach(b => b.addEventListener("click", () => {
          applyTheme(b.dataset.themeVal);
          body.querySelectorAll("[data-theme-val]").forEach(x => x.classList.toggle("active", x === b));
        }));
        ft.querySelector("#prof-close").addEventListener("click", closeModal);
      },
    });
  }

  // Export shared namespace
  window.OnDeck = {
    DAY_NAMES,
    DAY_LETTERS,
    state,
    views: {},
    esc,
    safeHttpUrl,
    sanitizeHtml,
    sanitizeCssDecl,
    stripHtmlToText,
    fmtBytes,
    fmtDur,
    fmtHMS,
    fmtUptime,
    fmtYodeckDate,
    shortDate,
    isMediaExpired,
    isMIS,
    contentMeta,
    contentSelectOptionsHtml,
    groupById,
    groupByKey,
    screensInActiveGroup,
    downloadBlob,
    toast,
    api,
    openModal,
    closeModal,
    confirmModal,
    closeAllActionMenus,
    clearScreenScreenshot,
    searchIconSvg,
    loadAll,
    updateChrome,
    navigate,
    renderActiveView,
    openPreviewModal,
    openPushConfirmModal,
    openProfileModal,
    stopAllAlerts,
  };

  // Global Chrome Event Wiring
  document.getElementById("modal-close").addEventListener("click", closeModal);
  document.getElementById("modal-backdrop").addEventListener("click", (e) => { if (e.target.id === "modal-backdrop") closeModal(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { closeModal(); closeAllActionMenus(); }
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".action-menu-wrap") && !e.target.closest("#ws-picker-wrap") && !e.target.closest("#user-menu-wrap")) {
      closeAllActionMenus();
    }
  });

  document.getElementById("nav-media-toggle").addEventListener("click", () => {
    const grp = document.getElementById("nav-media-group");
    grp.classList.toggle("open");
    if (state.view !== "media") navigate("media", { mediaType: "" });
  });
  document.querySelectorAll("[data-nav]").forEach(btn => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.nav;
      const opts = {};
      if (btn.dataset.mediaType !== undefined) opts.mediaType = btn.dataset.mediaType;
      if (target === "schedules") opts.resetSchedule = true;
      navigate(target, opts);
    });
  });

  // Workspace dropdown
  document.getElementById("ws-trigger-btn").addEventListener("click", (e) => {
    e.stopPropagation();
    const dd = document.getElementById("ws-dropdown");
    const willOpen = dd.classList.contains("hidden");
    closeAllActionMenus();
    if (willOpen) {
      renderWorkspaceDropdown("");
      dd.classList.remove("hidden");
      const inp = document.getElementById("ws-search-input");
      inp.value = "";
      inp.focus();
    }
  });
  document.getElementById("ws-search-input").addEventListener("input", (e) => renderWorkspaceDropdown(e.target.value));
  document.getElementById("ws-manage-btn").addEventListener("click", () => {
    document.getElementById("ws-dropdown").classList.add("hidden");
    navigate("alerts", { alertsTab: "groups" });
  });

  // Profile menu
  document.getElementById("btn-user-menu").addEventListener("click", (e) => {
    e.stopPropagation();
    const dd = document.getElementById("user-dropdown");
    const willOpen = dd.classList.contains("hidden");
    closeAllActionMenus();
    if (willOpen) {
      dd.classList.remove("hidden");
      document.getElementById("btn-user-menu").setAttribute("aria-expanded", "true");
    }
  });
  document.getElementById("menu-profile-btn").addEventListener("click", () => { closeAllActionMenus(); openProfileModal(); });
  document.getElementById("menu-audit-btn").addEventListener("click", () => { closeAllActionMenus(); navigate("activity"); });
  document.getElementById("menu-switch-btn").addEventListener("click", () => {
    closeAllActionMenus();
    if (window.OnDeck.openPlayerControlModal) window.OnDeck.openPlayerControlModal();
  });
  document.getElementById("menu-provision-btn").addEventListener("click", () => {
    closeAllActionMenus();
    if (window.OnDeck.openProvisionModal) window.OnDeck.openProvisionModal();
  });
  document.getElementById("btn-logout").addEventListener("click", async () => {
    try { await fetch("/api/auth/logout", { method: "POST" }); } finally { window.location.href = "/login"; }
  });
  document.getElementById("btn-quick-upload").addEventListener("click", () => {
    if (window.OnDeck.openAddMediaModal) window.OnDeck.openAddMediaModal("upload");
  });
  document.getElementById("btn-push-screens").addEventListener("click", openPushConfirmModal);

  // Live 1s countdown ticker for active emergency alert banner
  setInterval(() => {
    if (state.alerts.some(a => a.active)) {
      renderGlobalAlertBanner(true);
    }
  }, 1000);

  // 30s background refresh (paused while editing, typing, or browsing menus)
  setInterval(() => {
    const ae = document.activeElement;
    const isTyping = ae && (ae.tagName === "INPUT" || ae.tagName === "TEXTAREA" || ae.tagName === "SELECT" || ae.isContentEditable);
    const hasOpenMenu = Boolean(document.querySelector(".action-menu-dropdown:not(.hidden), #ws-dropdown:not(.hidden), #user-dropdown:not(.hidden)"));
    if (
      state.user &&
      !state.selectedScreenId &&
      !state.editingMediaId &&
      !state.editingPlaylistId &&
      !state.editingShowId &&
      !state.scheduleScreenId &&
      !isTyping &&
      !hasOpenMenu &&
      document.getElementById("modal-backdrop").classList.contains("hidden")
    ) {
      loadAll().catch(() => {});
    }
  }, 30000);

  initAuth()
    .then(ok => ok && loadAll())
    .catch(err => {
      toast(`Failed to load dashboard: ${err.message}`, "err");
      document.getElementById("server-dot").className = "status-dot dot-red";
    });
})();

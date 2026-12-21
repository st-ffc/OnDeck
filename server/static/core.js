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
    if (!res.ok) {
      let detail = "";
      try {
        const j = await res.json();
        detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail || j);
      } catch {
        detail = await res.text();
      }
      const err = new Error(detail || `HTTP ${res.status}`);
      err.status = res.status;
      throw err;
    }
    return res.json();
  }

  function openModal({ title, bodyHtml, footerHtml = "", size = "", onMount = null }) {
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
    document.getElementById("modal-backdrop").classList.add("hidden");
    document.getElementById("modal-body").innerHTML = "";
  }

  function confirmModal({ title = "Confirm Action", message = "", confirmLabel = "Confirm", danger = false, warning = "" }) {
    return new Promise((resolve) => {
      let settled = false;
      const done = (val) => {
        if (settled) return;
        settled = true;
        closeModal();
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
          ft.querySelector("#cm-cancel").addEventListener("click", () => done(false));
          ft.querySelector("#cm-ok").addEventListener("click", () => done(true));
        },
      });
      const closeBtn = document.getElementById("modal-close");
      const onX = () => { closeBtn.removeEventListener("click", onX); done(false); };
      closeBtn.addEventListener("click", onX);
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

  // Global Active Emergency Alert Banner + 1s Countdown Ticker
  function renderGlobalAlertBanner() {
    const bar = document.getElementById("global-alert-banner");
    const active = state.alerts.filter(a => a.active);
    if (!active.length) {
      bar.classList.add("hidden");
      bar.innerHTML = "";
      return;
    }
    bar.classList.remove("hidden");
    const a = active[0];
    const grp = a.active_group_id ? groupById(a.active_group_id) : (a.target_group_id ? groupById(a.target_group_id) : null);
    const targetTxt = grp ? `${grp.name} (${grp.screen_ids.length} screens)` : `${(a.target_screen_ids || []).length} screen(s)`;
    const remSec = a.end_time ? Math.max(0, Math.floor((Date.parse(a.end_time) - Date.now()) / 1000)) : 0;
    bar.innerHTML = `
      <div class="global-alert-banner-left">
        <span>&#9888; ACTIVE ALERT: ${esc(a.name)}</span>
        <span style="opacity:0.9;font-weight:400;">&middot; ${esc(targetTxt)}${a.end_time ? ` &middot; Expires in <code>${fmtHMS(remSec)}</code>` : ""}${active.length > 1 ? ` &middot; (+${active.length - 1} more)` : ""}</span>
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

  async function loadAll() {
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
    const roleLabel = mis ? "MIS (Full Admin)" : "Marketing (Content & Schedules)";
    document.getElementById("user-menu-fullname").textContent = u.display_name || u.username;
    document.getElementById("user-menu-meta").textContent = `${u.username} · ${roleLabel}`;
  }

  async function initAuth() {
    const res = await fetch("/api/auth/me", { cache: "no-store" });
    if (res.status === 401) { window.location.href = "/login"; return false; }
    if (!res.ok) throw new Error(`Auth check failed (HTTP ${res.status})`);
    const data = await res.json();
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
    const alertBannerHtml = alertUrl
      ? `<div style="margin-bottom:10px;padding:8px 12px;border-radius:6px;background:rgba(242,111,38,0.12);border:1px solid rgba(242,111,38,0.35);font-size:12.5px;display:flex;align-items:center;justify-content:space-between;gap:12px;">
          <span>Live Pis open <strong>${esc(activeAlert.name || "alert URL")}</strong> top-level in Chromium (some external web apps block rendering inside cross-origin iframes).</span>
          <a class="btn btn-sm btn-primary" href="${esc(alertUrl)}" target="_blank" rel="noopener" style="white-space:nowrap;">Open Live Alert &#8599;</a>
        </div>`
      : "";
    openModal({
      title,
      size: "wide",
      bodyHtml: `
        <div class="toolbar" style="margin-bottom:10px;">
          <div class="toolbar-left">
            <label class="muted">Simulate Time (PST):</label>
            <input type="datetime-local" id="prev-dt-input" class="input" />
            <button class="btn btn-sm btn-primary" id="prev-apply-btn">Apply</button>
            <button class="btn btn-sm" id="prev-now-btn">Now</button>
          </div>
          <div class="toolbar-right">
            <a class="btn btn-sm" id="prev-open-tab" href="${esc(urlFor(defaultAt))}" target="_blank">Open Fullscreen &#8599;</a>
          </div>
        </div>
        ${alertBannerHtml}
        <div class="preview-iframe-wrap"><iframe id="prev-iframe" src="${esc(urlFor(defaultAt))}"></iframe></div>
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
          apply(dtInp.value ? `${dtInp.value}:00-08:00` : "");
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
        <div class="yd-form-row"><div class="yd-form-label">Role</div><div><span class="pill ${isMIS() ? "pill-orange" : "pill-blue"}">${isMIS() ? "MIS — Full Admin" : "Marketing — Content & Schedules"}</span></div></div>
        <div class="yd-form-row"><div class="yd-form-label">AD Groups</div><div>${(u.groups || []).map(g => `<span class="tag-chip">${esc(g)}</span>`).join(" ") || "—"}</div></div>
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
    fmtBytes,
    fmtDur,
    fmtHMS,
    fmtUptime,
    fmtYodeckDate,
    shortDate,
    isMediaExpired,
    isMIS,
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
      renderGlobalAlertBanner();
    }
  }, 1000);

  // 30s background refresh (paused while editing)
  setInterval(() => {
    if (
      state.user &&
      !state.selectedScreenId &&
      !state.editingMediaId &&
      !state.editingPlaylistId &&
      !state.editingShowId &&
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

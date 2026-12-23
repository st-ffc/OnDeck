/* OnDeck — Yodeck-Faithful Dashboard & Audit Log Views */
(() => {
  "use strict";
  const O = window.OnDeck;
  const { state, esc, fmtYodeckDate, fmtHMS, isMIS, navigate, toast, loadAll, downloadBlob } = O;

  function renderDashboard() {
    const el = document.getElementById("view-dashboard");
    const c = (state.health && state.health.counts) || {};
    const scopedScreens = O.screensInActiveGroup();
    const activeGroupObj = state.globalGroup ? O.groupByKey(state.globalGroup) : null;
    const onlineCnt = scopedScreens.filter(s => s.status === "online").length;
    const offlineCnt = scopedScreens.length - onlineCnt;
    const ondeckCnt = scopedScreens.filter(s => ["ondeck", "selfhosted"].includes(s.player_mode)).length;
    const yodeckCnt = scopedScreens.length - ondeckCnt;
    const activeAlerts = state.alerts.filter(a => a.active);
    const activeTakeovers = Array.isArray(state.takeovers) ? state.takeovers : [];
    const weakWifiCnt = scopedScreens.filter(s => (s.telemetry || {}).wifi_rssi_dbm != null && s.telemetry.wifi_rssi_dbm < -75).length;
    const hotCnt = scopedScreens.filter(s => (s.telemetry || {}).cpu_temp_c != null && s.telemetry.cpu_temp_c >= 75).length;
    const hdmiOffCnt = scopedScreens.filter(s => s.status === "online" && (s.telemetry || {}).hdmi_connected === false).length;
    const healthWarnCnt = weakWifiCnt + hotCnt + hdmiOffCnt;
    const recent = state.activities.slice(0, 12);

    const alertTrayHtml = activeAlerts.length
      ? activeAlerts.slice(0, 2).map(a => {
          const rem = a.end_time ? fmtHMS((Date.parse(a.end_time) - Date.now()) / 1000) : "";
          return `
            <div class="alert-status-row alert-active">
              <span>ACTIVE: ${esc(a.name)}${rem ? ` · ${rem}` : ""}</span>
              ${isMIS() ? `<button class="btn btn-sm btn-danger" data-dash-stop-alert="${a.id}">Stop</button>` : `<span class="pill pill-red">Live</span>`}
            </div>`;
        }).join("")
      : `
        <div class="alert-status-row">
          <span>There are no active Alerts.</span>
          ${isMIS() ? `<button class="btn btn-sm" id="dash-new-broadcast">New Broadcast</button>` : ``}
        </div>
        <div class="alert-status-row" style="margin-bottom:0;">
          <span>${state.alerts.length} Emergency Alert${state.alerts.length === 1 ? "" : "s"} configured.</span>
          <span class="pill pill-green">v2</span>
        </div>`;

    const actHtml = recent.length
      ? recent.map(a => `
          <div class="activity-item">
            <div class="activity-ts">${esc(fmtYodeckDate(a.created_at))}</div>
            <div><strong>${esc(a.actor)}</strong> ${esc(a.action)} <span class="activity-entity">${esc(a.entity_name)}</span>${a.details ? ` <span class="muted">(${esc(a.details)})</span>` : ""}</div>
          </div>`).join("")
      : `<div class="muted">No recent activities yet.</div>`;

    const pinCoords = [
      { x: "23%", y: "31%", cls: "" },
      { x: "45%", y: "24%", cls: "" },
      { x: "72%", y: "26%", cls: "pin-orange" },
      { x: "51%", y: "44%", cls: "" },
      { x: "20%", y: "55%", cls: "pin-orange" },
      { x: "78%", y: "52%", cls: "pin-orange" },
      { x: "37%", y: "66%", cls: "" },
      { x: "57%", y: "72%", cls: "" },
      { x: "82%", y: "78%", cls: "" },
    ];
    const activeGroups = state.groups.filter(g => (g.screen_ids || []).length > 0).slice(0, pinCoords.length);
    const pinHtml = activeGroups.length
      ? activeGroups.map((g, i) => {
          const cnt = g.screen_ids.length;
          const slot = pinCoords[i];
          const dimmed = activeGroupObj && activeGroupObj.key !== g.key ? "opacity:0.45;" : "";
          return `
            <button class="map-pin ${slot.cls}" style="left:${slot.x};top:${slot.y};${dimmed}" data-pin-group="${esc(g.key)}" title="View ${esc(g.name)} (${cnt} screens)">
              ${cnt}<span class="map-pin-label">${esc(g.name)}</span>
            </button>`;
        }).join("")
      : `<div style="position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#64748b;font-size:12px;pointer-events:none;">No screen groups with assigned displays yet</div>`;

    el.innerHTML = `
      ${activeGroupObj ? `<div class="filter-pills" style="margin-bottom:14px;"><span class="pill pill-orange">Filtered: ${esc(activeGroupObj.name)} (${scopedScreens.length} screens)</span><button class="filter-pill" id="dash-clear-ws">Clear filter &times;</button></div>` : ""}
      ${(activeTakeovers.length || (isMIS() && healthWarnCnt)) ? `
        <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
          ${activeTakeovers.length ? `<span class="pill pill-amber" style="font-size:12px;padding:5px 10px;">${activeTakeovers.length} active Screen Takeover${activeTakeovers.length === 1 ? "" : "s"}</span>` : ""}
          ${(isMIS() && healthWarnCnt) ? `<button type="button" class="pill pill-red" id="dash-go-health" style="border:0;cursor:pointer;font-size:12px;padding:5px 10px;">${healthWarnCnt} Fleet Health Warning${healthWarnCnt === 1 ? "" : "s"} &rarr;</button>` : ""}
        </div>` : ""}

      <div class="dash-bento">
        <div class="dash-top-col1">
          <div class="dash-greeting">
            <h2>Hi, ${esc((state.user && state.user.display_name) || "OnDeck User")}</h2>
            <p>A fresh Dashboard greets you today!</p>
          </div>
          <div class="card" style="flex:1;">
            <h3 class="card-title">Platform &amp; Fleet</h3>
            <div class="muted" style="margin-bottom:2px;">You are currently running:</div>
            <div style="font-size:14px;font-weight:700;margin-bottom:10px;">Self-Hosted OnDeck</div>
            <div class="muted" style="margin-bottom:2px;">Configured inventory:</div>
            <div style="font-size:14px;font-weight:700;">${state.screens.length} Screens &middot; ${c.media_binary ?? 0} Local Media</div>
            <button class="card-link" id="dash-go-media">Manage Media Library</button>
          </div>
        </div>

        <div class="card">
          <h3 class="card-title">Screen Status${activeGroupObj ? ` <span class="pill pill-gray">${esc(activeGroupObj.name)}</span>` : ""}</h3>
          <div class="metric-row" data-go-scr="online"><span class="metric-label">Online</span><span class="metric-val">${onlineCnt}</span></div>
          <div class="metric-row" data-go-scr="offline"><span class="metric-label">Offline / Standby</span><span class="metric-val">${offlineCnt}</span></div>
          <div class="metric-row" data-go-scr="ondeck"><span class="metric-label">OnDeck Mode</span><span class="metric-val">${ondeckCnt}</span></div>
          <div class="metric-row" data-go-scr="yodeck"><span class="metric-label">Yodeck Legacy</span><span class="metric-val">${yodeckCnt}</span></div>
          <button class="card-link" data-go-scr="">Manage Screens</button>
        </div>

        <div class="card" style="padding-bottom:16px;">
          <h3 class="card-title"><span>Screen Locations</span><span class="muted">Click any pin to filter</span></h3>
          <div class="map-canvas">
            <svg class="map-grid-svg" viewBox="0 0 800 360" preserveAspectRatio="none">
              <defs><pattern id="mapGrid" width="40" height="40" patternUnits="userSpaceOnUse"><path d="M 40 0 L 0 0 0 40" fill="none" stroke="#dbe2ea" stroke-width="1"/></pattern></defs>
              <rect width="800" height="360" fill="url(#mapGrid)"/>
              <path d="M 0 165 L 800 165" stroke="#fff" stroke-width="14"/>
              <path d="M 380 0 L 380 360" stroke="#fff" stroke-width="10"/>
              <path d="M 590 0 L 650 360" stroke="#fff" stroke-width="8"/>
              <rect x="105" y="62" width="420" height="230" rx="16" fill="rgba(255,255,255,0.45)" stroke="#cbd5e1" stroke-width="2"/>
              <text x="122" y="84" fill="#64748b" font-size="10.5" font-weight="600" font-family="sans-serif">ZONE A &amp; PRIMARY DISPLAYS</text>
              <rect x="565" y="65" width="175" height="175" rx="14" fill="rgba(255,255,255,0.38)" stroke="#cbd5e1" stroke-width="1.5"/>
              <text x="580" y="86" fill="#64748b" font-size="10" font-weight="600" font-family="sans-serif">ZONE B &amp; EVENTS</text>
              <rect x="565" y="262" width="175" height="72" rx="12" fill="rgba(255,255,255,0.35)" stroke="#cbd5e1" stroke-width="1.5"/>
              <text x="580" y="282" fill="#64748b" font-size="10" font-weight="600" font-family="sans-serif">REMOTE SITES</text>
            </svg>
            ${pinHtml}
            <div class="map-ctrl top"><button type="button" id="map-reset-btn" title="Show all zones">&#9974;</button></div>
            <div class="map-ctrl bottom"><button type="button" title="Zoom in" id="map-view-all">+</button><button type="button" title="View screens" id="map-view-list">&minus;</button></div>
          </div>
        </div>
      </div>

      <div class="dash-bottom-row">
        <div class="card">
          <h3 class="card-title">Recent Activities</h3>
          <div class="activity-feed">${actHtml}</div>
          <button class="card-link" id="dash-go-audit">View Audit Log</button>
        </div>

        <div class="card">
          <h3 class="card-title">Quick Actions &amp; Player Setup</h3>
          <div class="action-group-label">CONTENT &amp; PREVIEWS</div>
          <button class="action-row" id="dash-upload-btn"><span><strong>Upload Media Asset</strong> or add a live Web Page</span><span class="action-chevron">&rsaquo;</span></button>
          <button class="action-row" id="dash-preview-layout-btn"><span><strong>Preview Active Layouts</strong> &amp; Displays</span><span class="action-chevron">&rsaquo;</span></button>
          ${isMIS() ? `
            <div class="action-group-label">I HAVE / NEED A PLAYER</div>
            <button class="action-row" id="dash-provision-btn"><span><strong>Add Screen</strong> &amp; download SD card provisioner</span><span class="action-chevron">&rsaquo;</span></button>
            <button class="action-row" id="dash-switch-btn"><span><strong>Switch Pi Mode</strong> (Yodeck &harr; OnDeck)</span><span class="action-chevron">&rsaquo;</span></button>
          ` : ``}
        </div>

        <div class="dash-bottom-pair">
          <div class="card">
            <h3 class="card-title">Emergency Alerts</h3>
            ${alertTrayHtml}
          </div>
          <div class="card">
            <h3 class="card-title">System Health</h3>
            <div class="health-row"><span>Playlists / Layouts</span><strong>${c.playlists ?? 0} / ${c.shows ?? 0}</strong></div>
            <div class="health-row"><span>Schedule Rules</span><strong>${c.schedule_rules ?? 0}</strong></div>
            <div class="health-row"><span>Active WebSockets</span><strong>${c.ws_connected ?? 0}</strong></div>
            <div class="health-row"><span>Pending Changes</span><strong style="color:${(c.pending_changes || 0) > 0 ? "var(--orange)" : "var(--green)"}">${c.pending_changes ?? 0}</strong></div>
          </div>
        </div>
      </div>
    `;

    const clrWs = el.querySelector("#dash-clear-ws");
    if (clrWs) clrWs.addEventListener("click", () => { state.globalGroup = ""; O.updateChrome(); renderDashboard(); });
    const goHealth = el.querySelector("#dash-go-health");
    if (goHealth) goHealth.addEventListener("click", () => navigate("settings", { settingsTab: "health" }));
    el.querySelector("#dash-go-media").addEventListener("click", () => navigate("media", { mediaType: "" }));
    el.querySelector("#dash-go-audit").addEventListener("click", () => navigate("activity"));
    el.querySelectorAll("[data-go-scr]").forEach(b => b.addEventListener("click", () => navigate("screens", { screenStatusFilter: b.dataset.goScr })));
    el.querySelectorAll("[data-pin-group]").forEach(b => b.addEventListener("click", () => navigate("screens", { globalGroup: b.dataset.pinGroup, screenStatusFilter: "" })));
    el.querySelector("#map-reset-btn").addEventListener("click", () => { state.globalGroup = ""; O.updateChrome(); renderDashboard(); });
    el.querySelector("#map-view-all").addEventListener("click", () => navigate("screens"));
    el.querySelector("#map-view-list").addEventListener("click", () => navigate("screens"));
    el.querySelector("#dash-upload-btn").addEventListener("click", () => O.openAddMediaModal && O.openAddMediaModal("upload"));
    el.querySelector("#dash-preview-layout-btn").addEventListener("click", () => {
      if (state.shows.length) {
        navigate("layouts", { editingShowId: state.shows[0].id });
      } else if (state.screens.length) {
        O.openPreviewModal(state.screens[0].id);
      } else {
        navigate("layouts");
      }
    });
    const provBtn = el.querySelector("#dash-provision-btn");
    if (provBtn) provBtn.addEventListener("click", () => O.openProvisionModal && O.openProvisionModal());
    const swBtn = el.querySelector("#dash-switch-btn");
    if (swBtn) swBtn.addEventListener("click", () => O.openPlayerControlModal && O.openPlayerControlModal());
    const nb = el.querySelector("#dash-new-broadcast");
    if (nb) nb.addEventListener("click", () => O.openBroadcastWizard ? O.openBroadcastWizard() : navigate("alerts"));
    el.querySelectorAll("[data-dash-stop-alert]").forEach(b => b.addEventListener("click", async () => {
      try {
        await O.api(`/api/alerts/${b.dataset.dashStopAlert}/stop`, { method: "POST" });
        toast("Emergency alert stopped", "ok");
        await loadAll();
      } catch (err) { toast(`Stop failed: ${err.message}`, "err"); }
    }));
  }

  function renderAuditLog() {
    const el = document.getElementById("view-activity");
    const q = state.auditSearch.trim().toLowerCase();
    const parseLocalDateStart = (ymd) => {
      const [y, m, d] = ymd.split("-").map(Number);
      return new Date(y, m - 1, d, 0, 0, 0, 0).getTime();
    };
    const fromMs = state.auditFrom ? parseLocalDateStart(state.auditFrom) : null;
    const toMs = state.auditTo ? parseLocalDateStart(state.auditTo) + 86399999 : null;

    let rows = state.activities.filter(a => {
      const ts = a.created_at ? Date.parse(a.created_at) : 0;
      if (fromMs && ts < fromMs) return false;
      if (toMs && ts > toMs) return false;
      if (!q) return true;
      return [a.actor, a.action, a.entity_type, a.entity_name, a.details].join(" ").toLowerCase().includes(q);
    });

    const dir = state.auditSortDir === "asc" ? 1 : -1;
    const sk = state.auditSortKey;
    rows = rows.slice().sort((a, b) => {
      const av = String(a[sk] ?? "").toLowerCase();
      const bv = String(b[sk] ?? "").toLowerCase();
      if (sk === "id") return (Number(a.id) - Number(b.id)) * dir;
      return av.localeCompare(bv) * dir;
    });

    const totalPages = Math.max(1, Math.ceil(rows.length / state.auditPerPage));
    if (state.auditPage > totalPages) state.auditPage = totalPages;
    const pageRows = rows.slice((state.auditPage - 1) * state.auditPerPage, state.auditPage * state.auditPerPage);
    const arrow = (k) => state.auditSortKey === k ? (state.auditSortDir === "asc" ? " ▲" : " ▼") : " ↕";

    let bodyHtml = "";
    if (state.auditTab === "files") {
      bodyHtml = `
        <div class="yd-table-wrap">
          <table class="yd-table">
            <thead><tr><th>Report</th><th>Entries</th><th>Format</th><th style="text-align:right;">Download</th></tr></thead>
            <tbody>
              <tr>
                <td><strong>OnDeck Audit Log (Filtered View)</strong><div class="muted">Includes current search/date filter</div></td>
                <td>${rows.length} entries</td>
                <td><span class="pill pill-gray">CSV</span></td>
                <td style="text-align:right;"><button class="btn btn-sm btn-primary" id="aud-dl-csv">Download CSV</button></td>
              </tr>
              <tr>
                <td><strong>OnDeck Audit Log (Full JSON Archive)</strong><div class="muted">Complete exported activity history</div></td>
                <td>${state.activities.length} entries</td>
                <td><span class="pill pill-gray">JSON</span></td>
                <td style="text-align:right;"><button class="btn btn-sm" id="aud-dl-json">Download JSON</button></td>
              </tr>
            </tbody>
          </table>
        </div>`;
    } else {
      bodyHtml = `
        <div class="list-meta-bar">
          <div>
            <div class="list-meta-title">All Items</div>
            <div class="list-meta-sub">${rows.length} items &nbsp;|&nbsp; Per page:
              <select class="select" id="aud-per-page" style="padding:2px 6px;font-size:12px;">
                ${[10, 25, 50, 100].map(n => `<option value="${n}" ${state.auditPerPage === n ? "selected" : ""}>${n}</option>`).join("")}
              </select>
            </div>
          </div>
          <div class="toolbar-right">
            <label class="muted">From</label><input type="date" class="input" id="aud-from" value="${esc(state.auditFrom)}" style="padding:5px 8px;" />
            <label class="muted">To</label><input type="date" class="input" id="aud-to" value="${esc(state.auditTo)}" style="padding:5px 8px;" />
            <div class="search-wrap"><input type="search" class="input" id="aud-search" placeholder="Search" value="${esc(state.auditSearch)}" style="width:190px;" />${O.searchIconSvg()}</div>
            <button type="button" class="btn btn-icon" id="aud-refresh" title="Refresh">&#8635;</button>
          </div>
        </div>
        <div class="yd-table-wrap">
          <table class="yd-table">
            <thead>
              <tr>
                <th class="sortable" data-asort="id">Time${arrow("id")}</th>
                <th class="sortable" data-asort="actor">User${arrow("actor")}</th>
                <th class="sortable" data-asort="entity_type">Section${arrow("entity_type")}</th>
                <th class="sortable" data-asort="entity_name">Name${arrow("entity_name")}</th>
                <th class="sortable" data-asort="action">Action${arrow("action")}</th>
                <th>Details</th>
              </tr>
            </thead>
            <tbody>
              ${pageRows.length ? pageRows.map(a => `
                <tr>
                  <td class="muted">${esc(fmtYodeckDate(a.created_at))}</td>
                  <td><strong>${esc(a.actor)}</strong></td>
                  <td><span class="pill pill-gray">${esc(a.entity_type)}</span></td>
                  <td><span class="activity-entity">${esc(a.entity_name)}</span></td>
                  <td>${esc(a.action)}</td>
                  <td class="muted">${esc(a.details || "—")}</td>
                </tr>`).join("") : `<tr><td colspan="6" class="muted" style="text-align:center;padding:24px;">No audit events match your filters.</td></tr>`}
            </tbody>
          </table>
        </div>
        <div class="bottom-action-bar">
          <span class="muted">Page ${state.auditPage} of ${totalPages}</span>
          <div style="display:flex;gap:6px;">
            <button class="btn btn-sm" id="aud-prev" ${state.auditPage <= 1 ? "disabled" : ""}>&lt; Prev</button>
            <button class="btn btn-sm" id="aud-next" ${state.auditPage >= totalPages ? "disabled" : ""}>Next &gt;</button>
          </div>
        </div>`;
    }

    el.innerHTML = `
      <div class="underline-tabs">
        <button type="button" class="underline-tab ${state.auditTab === "log" ? "active" : ""}" data-atab="log">Audit Log</button>
        <button type="button" class="underline-tab ${state.auditTab === "files" ? "active" : ""}" data-atab="files">Log Files</button>
      </div>
      ${bodyHtml}
    `;

    el.querySelectorAll("[data-atab]").forEach(b => b.addEventListener("click", () => { state.auditTab = b.dataset.atab; renderAuditLog(); }));
    if (state.auditTab === "files") {
      el.querySelector("#aud-dl-csv").addEventListener("click", () => {
        const hdr = "id,created_at,actor,section,name,action,details\n";
        const qcsv = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
        const csv = hdr + rows.map(r => [r.id, r.created_at, r.actor, r.entity_type, r.entity_name, r.action, r.details].map(qcsv).join(",")).join("\n");
        downloadBlob("ondeck-audit-log.csv", csv, "text/csv;charset=utf-8");
      });
      el.querySelector("#aud-dl-json").addEventListener("click", () => {
        downloadBlob("ondeck-audit-log.json", JSON.stringify(state.activities, null, 2), "application/json");
      });
    } else {
      el.querySelector("#aud-per-page").addEventListener("change", (e) => { state.auditPerPage = Number(e.target.value); state.auditPage = 1; renderAuditLog(); });
      el.querySelector("#aud-from").addEventListener("change", (e) => { state.auditFrom = e.target.value; state.auditPage = 1; renderAuditLog(); });
      el.querySelector("#aud-to").addEventListener("change", (e) => { state.auditTo = e.target.value; state.auditPage = 1; renderAuditLog(); });
      el.querySelector("#aud-search").addEventListener("input", (e) => {
        const pos = e.target.selectionStart;
        state.auditSearch = e.target.value; state.auditPage = 1; renderAuditLog();
        const inp = el.querySelector("#aud-search"); inp.focus();
        if (pos !== null) inp.setSelectionRange(pos, pos);
      });
      el.querySelector("#aud-refresh").addEventListener("click", () => loadAll());
      el.querySelectorAll("[data-asort]").forEach(th => th.addEventListener("click", () => {
        const k = th.dataset.asort;
        if (state.auditSortKey === k) state.auditSortDir = state.auditSortDir === "asc" ? "desc" : "asc";
        else { state.auditSortKey = k; state.auditSortDir = k === "id" ? "desc" : "asc"; }
        renderAuditLog();
      }));
      el.querySelector("#aud-prev").addEventListener("click", () => { if (state.auditPage > 1) { state.auditPage--; renderAuditLog(); } });
      el.querySelector("#aud-next").addEventListener("click", () => { if (state.auditPage < totalPages) { state.auditPage++; renderAuditLog(); } });
    }
  }

  O.views.renderDashboard = renderDashboard;
  O.views.renderAuditLog = renderAuditLog;
})();

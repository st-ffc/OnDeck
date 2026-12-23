/* OnDeck — Yodeck-Faithful Screens List/Grid, Screen Details, Bulk Actions & Provisioner */
(() => {
  "use strict";
  const O = window.OnDeck;
  const { state, esc, fmtUptime, fmtYodeckDate, isMIS, navigate, toast, api, openModal, closeModal, confirmModal, closeAllActionMenus, loadAll, downloadBlob } = O;

  const ORIENT_OPTIONS = [
    ["normal", "Normal (Landscape 0°)", "landscape"],
    ["right", "Clockwise (Portrait 90°)", "portrait"],
    ["inverted", "Upside Down (Landscape 180°)", "landscape"],
    ["left", "Counter-Clockwise (Portrait 270°)", "portrait"],
  ];

  const STD_RESOLUTIONS = [
    ["auto-4k", "Auto (up to 4K)"],
    ["auto-1080p", "Auto (up to 1080p)"],
    ["3840x2160", "3840x2160 (4K UHD)"],
    ["1920x1080", "1920x1080 (Full HD 1080p)"],
    ["1280x720", "1280x720 (HD 720p)"],
    ["1080x1920", "1080x1920 (Portrait 1080p)"],
    ["2160x3840", "2160x3840 (Portrait 4K)"],
    ["720x1280", "720x1280 (Portrait 720p)"],
  ];

  function allTags() {
    const s = new Set();
    state.screens.forEach(sc => (sc.tags || []).forEach(t => s.add(t)));
    return Array.from(s).sort((a, b) => a.localeCompare(b));
  }

  function filteredScreens() {
    const activeGroup = state.globalGroup;
    const q = state.screenSearch.trim().toLowerCase();
    let list = state.screens.filter(s => {
      if (activeGroup && !(s.groups || []).includes(activeGroup)) return false;
      if (state.screenStatusFilter === "online" && s.status !== "online") return false;
      if (state.screenStatusFilter === "offline" && s.status === "online") return false;
      if ((state.screenStatusFilter === "ondeck" || state.screenStatusFilter === "selfhosted") && !["ondeck", "selfhosted"].includes(s.player_mode)) return false;
      if (state.screenStatusFilter === "yodeck" && ["ondeck", "selfhosted"].includes(s.player_mode)) return false;
      if (state.screenStatusFilter === "weak_wifi" && !((s.telemetry || {}).wifi_rssi_dbm != null && s.telemetry.wifi_rssi_dbm < -75)) return false;
      if (state.screenStatusFilter === "hot_disk" && !(((s.telemetry || {}).cpu_temp_c >= 75) || ((s.telemetry || {}).disk_used_pct >= 85))) return false;
      if (state.screenStatusFilter === "hdmi_off" && !((s.telemetry || {}).hdmi_connected === false && s.status === "online")) return false;
      if (state.screenTagFilter && !(s.tags || []).includes(state.screenTagFilter)) return false;
      if (!q) return true;
      return [s.name, s.ip, s.id, (s.groups || []).join(" "), (s.tags || []).join(" "), s.active_show_name].join(" ").toLowerCase().includes(q);
    });
    const dir = state.screenSortDir === "asc" ? 1 : -1;
    const sk = state.screenSortKey;
    list = list.slice().sort((a, b) => {
      if (sk === "status") return (a.status || "").localeCompare(b.status || "") * dir;
      if (sk === "id") return String(a.id).localeCompare(String(b.id)) * dir;
      if (sk === "resolution") return String(a.resolution || "").localeCompare(String(b.resolution || "")) * dir;
      return String(a.name || "").localeCompare(String(b.name || "")) * dir;
    });
    return list;
  }

  async function pushSingleScreen(sc) {
    try {
      const res = await api(`/api/screens/${encodeURIComponent(sc.id)}/push`, { method: "POST" });
      toast(`Pushed to ${sc.name} (${res.ws_notified} live WebSocket${res.ws_notified === 1 ? "" : "s"})`, "ok");
      await loadAll();
    } catch (err) { toast(`Push failed: ${err.message}`, "err"); }
  }

  async function deleteScreenWithConfirm(sc) {
    if (!isMIS() || !sc) return;
    const ok = await confirmModal({
      title: `Delete "${sc.name}"?`,
      message: `This removes "${sc.name}" (${sc.ip || sc.id}) along with its schedule rules and group/alert references from OnDeck.`,
      warning: "This does not wipe or power off the physical Raspberry Pi.",
      confirmLabel: "Delete Device",
      danger: true,
    });
    if (!ok) return;
    try {
      await api(`/api/screens/${encodeURIComponent(sc.id)}`, { method: "DELETE" });
      state.screenSelected.delete(sc.id);
      toast(`Deleted device "${sc.name}"`, "ok");
      if (state.selectedScreenId === sc.id) {
        state.selectedScreenId = null;
        state.screenDraft = null;
        O.clearScreenScreenshot();
      }
      await loadAll();
    } catch (err) { toast(`Delete failed: ${err.message}`, "err"); }
  }

  async function runScreenDeviceAction(sc, label, bodyObj, { confirmOpts = null, refreshInfo = false } = {}) {
    if (!isMIS() || !sc) return null;
    if (!sc.ip) { toast("No IP address detected for this device.", "err"); return null; }
    if (confirmOpts) {
      const ok = await confirmModal(confirmOpts);
      if (!ok) return null;
    }
    state.screenConsoleText = `${label} on ${sc.name} (${sc.ip})…`;
    if (state.selectedScreenId === sc.id && state.view === "screens") renderScreenDetail(document.getElementById("view-screens"));
    try {
      const res = await api(`/api/screens/${encodeURIComponent(sc.id)}/device-action`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(bodyObj),
      });
      state.screenConsoleText = res.output || `${label} succeeded.`;
      toast(`${label}: ${sc.name}`, "ok");
      if (refreshInfo && state.selectedScreenId === sc.id) fetchScreenDeviceInfo(sc);
      return res;
    } catch (err) {
      state.screenConsoleText = `Error: ${err.message}`;
      toast(`${label} failed: ${err.message}`, "err");
      return null;
    } finally {
      if (state.selectedScreenId === sc.id && state.view === "screens") renderScreenDetail(document.getElementById("view-screens"));
    }
  }

  async function fetchScreenDeviceInfo(sc) {
    if (!isMIS() || !sc || !sc.ip) return;
    state.screenDeviceInfoLoading = true;
    state.screenDeviceInfoFor = sc.id;
    try {
      const res = await api(`/api/screens/${encodeURIComponent(sc.id)}/device-info`);
      if (state.selectedScreenId !== sc.id) return;
      state.screenDeviceInfo = res;
      if (res.ok && res.mode && ["ondeck", "yodeck"].includes(res.mode)) {
        const local = state.screens.find(x => x.id === sc.id);
        if (local) local.player_mode = res.mode;
      }
    } catch (err) {
      if (state.selectedScreenId !== sc.id) return;
      state.screenDeviceInfo = { ok: false, auth: "error", output: err.message, info: {}, services: {}, mgmt: {} };
    } finally {
      if (state.selectedScreenId === sc.id) {
        state.screenDeviceInfoLoading = false;
        if (state.view === "screens" && (state.screenTab === "status" || state.screenTab === "advanced" || state.screenTab === "network" || state.screenTab === "display")) {
          const ae = document.activeElement;
          const isTyping = ae && (ae.tagName === "INPUT" || ae.tagName === "TEXTAREA" || ae.tagName === "SELECT");
          if (!isTyping) renderScreenDetail(document.getElementById("view-screens"));
        }
      }
    }
  }

  async function captureScreenScreenshot(sc) {
    if (!isMIS() || !sc) return;
    if (!sc.ip) {
      state.screenScreenshotError = "No IP address detected for this device.";
      state.screenPreviewMode = "live";
      if (state.selectedScreenId === sc.id && state.view === "screens") renderScreenDetail(document.getElementById("view-screens"));
      return;
    }
    state.screenPreviewMode = "live";
    state.screenScreenshotLoading = true;
    state.screenScreenshotError = null;
    if (state.selectedScreenId === sc.id && state.view === "screens") renderScreenDetail(document.getElementById("view-screens"));
    try {
      const res = await fetch(`/api/screens/${encodeURIComponent(sc.id)}/screenshot`, { cache: "no-store" });
      if (res.status === 401) { window.location.href = "/login"; return; }
      if (!res.ok) {
        const rawErr = await res.text();
        let msg = `HTTP ${res.status}`;
        try { const j = JSON.parse(rawErr); msg = j.detail || msg; } catch { if (rawErr.trim()) msg = rawErr.trim(); }
        throw new Error(msg);
      }
      const blob = await res.blob();
      if (state.selectedScreenId !== sc.id) return;
      if (state.screenScreenshotUrl) { try { URL.revokeObjectURL(state.screenScreenshotUrl); } catch {} }
      state.screenScreenshotUrl = URL.createObjectURL(blob);
      state.screenScreenshotAt = new Date().toLocaleTimeString();
      state.screenScreenshotError = null;
    } catch (err) {
      if (state.selectedScreenId !== sc.id) return;
      state.screenScreenshotError = err.message;
    } finally {
      if (state.selectedScreenId === sc.id) {
        state.screenScreenshotLoading = false;
        if (state.view === "screens") renderScreenDetail(document.getElementById("view-screens"));
      }
    }
  }

  function wireMenuToggles(container) {
    container.querySelectorAll("[data-menu-toggle]").forEach(btn => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const dd = btn.closest(".action-menu-wrap").querySelector(".action-menu-dropdown");
        const willOpen = dd.classList.contains("hidden");
        closeAllActionMenus();
        if (willOpen) {
          dd.classList.remove("hidden");
          const rect = btn.getBoundingClientRect();
          if (btn.dataset.menuDir !== "up") {
            dd.classList.toggle("open-up", window.innerHeight - rect.bottom < 260);
          }
        }
      });
    });
  }

  function openMoveGroupModal(screenIds) {
    const ids = Array.isArray(screenIds) ? screenIds : [screenIds];
    openModal({
      title: `Move ${ids.length} Screen(s) to Group`,
      size: "sm",
      bodyHtml: `
        <p class="muted" style="margin-top:0;">Choose which Screen Groups these devices belong to.</p>
        <div class="day-checks" style="flex-direction:column;align-items:flex-start;">
          ${state.groups.map(g => `<label class="day-check" style="width:100%;"><input type="checkbox" class="mg-cb" value="${esc(g.key)}" /> ${esc(g.name)} (${g.screen_ids.length})</label>`).join("")}
        </div>
      `,
      footerHtml: `<button class="btn btn-gray" id="mg-cancel">Cancel</button><button class="btn btn-primary" id="mg-save">Apply Groups</button>`,
      onMount: (body, ft) => {
        ft.querySelector("#mg-cancel").addEventListener("click", closeModal);
        ft.querySelector("#mg-save").addEventListener("click", async () => {
          const picked = Array.from(body.querySelectorAll(".mg-cb:checked")).map(c => c.value);
          try {
            for (const sid of ids) {
              await api(`/api/screens/${encodeURIComponent(sid)}`, {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ groups: picked }),
              });
            }
            closeModal();
            toast(`Updated groups for ${ids.length} screen(s)`, "ok");
            await loadAll();
          } catch (err) { toast(`Failed: ${err.message}`, "err"); }
        });
      },
    });
  }

  function openBulkEditScreensModal(ids) {
    openModal({
      title: `Bulk Changes to ${ids.length} Screen(s)`,
      size: "",
      bodyHtml: `
        <p class="muted" style="margin-top:0;">Enable <strong>Set Value</strong> for each setting you want to apply to all selected screens.</p>
        <div class="yd-form-row">
          <div class="yd-form-label"><label class="toggle-switch"><input type="checkbox" id="be-en-show" /><span class="toggle-track"></span><span>Content</span></label></div>
          <select class="select" id="be-show" disabled>${O.contentSelectOptionsHtml("", { allowEmpty: true, includeSchedules: true })}</select>
        </div>
        <div class="yd-form-row">
          <div class="yd-form-label"><label class="toggle-switch"><input type="checkbox" id="be-en-rot" /><span class="toggle-track"></span><span>Orientation</span></label></div>
          <select class="select" id="be-rot" disabled>${ORIENT_OPTIONS.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select>
        </div>
        <div class="yd-form-row">
          <div class="yd-form-label"><label class="toggle-switch"><input type="checkbox" id="be-en-snd" /><span class="toggle-track"></span><span>Sound</span></label></div>
          <select class="select" id="be-snd" disabled>
            <option value="muted">Muted (Sound OFF)</option>
            <option value="auto">Auto</option>
            <option value="hdmi">HDMI</option>
            <option value="analog">Analog</option>
          </select>
        </div>
        <div class="yd-form-row align-top">
          <div class="yd-form-label"><label class="toggle-switch"><input type="checkbox" id="be-en-grp" /><span class="toggle-track"></span><span>Groups</span></label></div>
          <div class="day-checks" id="be-grp-wrap" style="opacity:0.45;">
            ${state.groups.map(g => `<label class="day-check"><input type="checkbox" class="be-grp" value="${esc(g.key)}" disabled /> ${esc(g.name)}</label>`).join("")}
          </div>
        </div>
      `,
      footerHtml: `<button class="btn btn-gray" id="be-cancel">Cancel</button><button class="btn btn-primary" id="be-save">Apply to ${ids.length} Screen(s)</button>`,
      onMount: (body, ft) => {
        const link = (cbId, targetId) => body.querySelector(cbId).addEventListener("change", (e) => {
          body.querySelector(targetId).disabled = !e.target.checked;
        });
        link("#be-en-show", "#be-show");
        link("#be-en-rot", "#be-rot");
        link("#be-en-snd", "#be-snd");
        body.querySelector("#be-en-grp").addEventListener("change", (e) => {
          body.querySelector("#be-grp-wrap").style.opacity = e.target.checked ? "1" : "0.45";
          body.querySelectorAll(".be-grp").forEach(c => { c.disabled = !e.target.checked; });
        });
        ft.querySelector("#be-cancel").addEventListener("click", closeModal);
        ft.querySelector("#be-save").addEventListener("click", async () => {
          const payload = {};
          if (body.querySelector("#be-en-show").checked) payload.default_show_id = body.querySelector("#be-show").value;
          if (body.querySelector("#be-en-rot").checked) {
            const rot = body.querySelector("#be-rot").value;
            payload.rotation = rot;
            payload.orientation = (rot === "left" || rot === "right") ? "portrait" : "landscape";
          }
          if (body.querySelector("#be-en-snd").checked) {
            const so = body.querySelector("#be-snd").value;
            payload.sound_output = so;
            payload.muted = so === "muted";
            if (so === "muted") payload.volume = 0;
          }
          if (body.querySelector("#be-en-grp").checked) {
            payload.groups = Array.from(body.querySelectorAll(".be-grp:checked")).map(c => c.value);
          }
          if (!Object.keys(payload).length) { toast("Toggle at least one field to update.", "err"); return; }
          try {
            for (const sid of ids) {
              await api(`/api/screens/${encodeURIComponent(sid)}`, {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
              });
            }
            closeModal();
            toast(`Updated ${ids.length} screen(s)`, "ok");
            await loadAll();
          } catch (err) { toast(`Bulk edit failed: ${err.message}`, "err"); }
        });
      },
    });
  }

  function rowMenuItems(sc) {
    return `
      <button type="button" class="action-menu-item" data-row-act="edit" data-sid="${esc(sc.id)}">Edit</button>
      <button type="button" class="action-menu-item" data-row-act="preview" data-sid="${esc(sc.id)}">Live Preview</button>
      <button type="button" class="action-menu-item" data-row-act="push" data-sid="${esc(sc.id)}">Push to Screen</button>
      ${isMIS() ? `
        <button type="button" class="action-menu-item" data-row-act="move" data-sid="${esc(sc.id)}">Move to Group</button>
        <button type="button" class="action-menu-item" data-row-act="switch" data-sid="${esc(sc.id)}" ${sc.ip ? "" : "disabled"}>Switch Mode</button>
        <div class="action-menu-divider"></div>
        <button type="button" class="action-menu-item danger" data-row-act="delete" data-sid="${esc(sc.id)}">Delete</button>
      ` : ``}
    `;
  }

  function renderScreens() {
    const el = document.getElementById("view-screens");
    if (state.selectedScreenId) {
      renderScreenDetail(el);
      return;
    }

    const list = filteredScreens();
    const visibleIds = new Set(list.map(s => s.id));
    for (const id of Array.from(state.screenSelected)) {
      if (!visibleIds.has(id)) state.screenSelected.delete(id);
    }
    const totalPages = Math.max(1, Math.ceil(list.length / state.screenPerPage));
    if (state.screenPage > totalPages) state.screenPage = totalPages;
    const pageList = list.slice((state.screenPage - 1) * state.screenPerPage, state.screenPage * state.screenPerPage);
    const selCount = state.screenSelected.size;
    const allChecked = pageList.length > 0 && pageList.every(s => state.screenSelected.has(s.id));
    const tags = allTags();
    const cols = state.screenColumns;
    const arrow = (k) => state.screenSortKey === k ? (state.screenSortDir === "asc" ? " ▲" : " ▼") : " ↕";

    let contentHtml = "";
    if (state.screenViewMode === "list") {
      contentHtml = `
        <div class="yd-table-wrap">
          <table class="yd-table">
            <thead>
              <tr>
                <th style="width:36px;"><input type="checkbox" class="yd-check" id="scr-check-all" ${allChecked ? "checked" : ""} /></th>
                <th class="sortable" data-ssort="name">Name${arrow("name")}</th>
                <th class="sortable" data-ssort="status">Player Status${arrow("status")}</th>
                ${cols.id ? `<th class="sortable" data-ssort="id">ID${arrow("id")}</th>` : ""}
                ${cols.content ? `<th>Screen Content</th>` : ""}
                ${cols.uptime ? `<th>Uptime</th>` : ""}
                ${cols.resolution ? `<th class="sortable" data-ssort="resolution">Resolution${arrow("resolution")}</th>` : ""}
                ${cols.mode ? `<th>Mode</th>` : ""}
                <th>Health</th>
                ${cols.tags ? `<th>Tags</th>` : ""}
                <th style="width:52px;text-align:right;">Actions</th>
              </tr>
            </thead>
            <tbody>
              ${pageList.length ? pageList.map(s => {
                const isSel = state.screenSelected.has(s.id);
                const isOnline = s.status === "online";
                const dotCls = isOnline ? "dot-green" : (s.online_at_export ? "dot-amber" : "dot-red");
                const stLabel = isOnline ? "Online" : (s.online_at_export ? "Standby" : "Offline");
                const syncHtml = isOnline ? `<span class="sync-icon sync-ok" title="Up to date">&#10003;</span>` : `<span class="sync-icon sync-warn" title="Offline / standby">!</span>`;
                return `
                  <tr class="${isSel ? "row-selected" : ""}">
                    <td><input type="checkbox" class="yd-check scr-row-cb" data-sid="${esc(s.id)}" ${isSel ? "checked" : ""} /></td>
                    <td>
                      <button type="button" class="name-link" data-open-screen="${esc(s.id)}">${esc(s.name)}</button>
                      ${s.ip ? `<div class="muted">${esc(s.ip)}</div>` : `<div class="muted">No DHCP lease yet</div>`}
                    </td>
                    <td><span class="status-pill"><span class="status-dot ${dotCls}"></span>${stLabel}</span>${syncHtml}</td>
                    ${cols.id ? `<td class="muted"><code>${esc(s.yodeck_screen_id || s.id)}</code></td>` : ""}
                    ${cols.content ? `<td>${s.active_show_name ? `<button type="button" class="orange-link" data-open-content="${esc(s.id)}">${esc(s.active_show_name)}</button>` : `<span class="muted">No Content Assigned</span>`}</td>` : ""}
                    ${cols.uptime ? `<td class="muted">${esc(fmtUptime(s.uptime))}</td>` : ""}
                    ${cols.resolution ? `<td>${esc(s.resolution || "1920x1080")}</td>` : ""}
                    ${cols.mode ? `<td><span class="pill ${["ondeck", "selfhosted"].includes(s.player_mode) ? "pill-blue" : "pill-gray"}">${esc(s.player_mode)}</span></td>` : ""}
                    <td>${(O.healthChipsFor && O.healthChipsFor(s)) || `<span class="muted">—</span>`}</td>
                    ${cols.tags ? `<td>${(s.tags || []).map(t => `<span class="tag-chip">${esc(t)}</span>`).join(" ") || `<span class="muted">—</span>`}</td>` : ""}
                    <td style="text-align:right;">
                      <div class="action-menu-wrap">
                        <button type="button" class="btn-icon-dots" data-menu-toggle title="Actions">&#8942;</button>
                        <div class="action-menu-dropdown hidden">${rowMenuItems(s)}</div>
                      </div>
                    </td>
                  </tr>`;
              }).join("") : `<tr><td colspan="10" class="muted" style="text-align:center;padding:28px;">No screens match your current filters.</td></tr>`}
            </tbody>
          </table>
        </div>`;
    } else {
      contentHtml = `<div class="monitor-grid">` + pageList.map(s => {
        const isSel = state.screenSelected.has(s.id);
        const dotCls = s.status === "online" ? "dot-green" : (s.online_at_export ? "dot-amber" : "dot-red");
        const isPort = s.orientation === "portrait" || s.rotation === "left" || s.rotation === "right";
        let previewInner = `<div class="monitor-url-badge">${esc(s.active_show_name || "No content assigned")}</div>`;
        if (s.preview_thumb_url) previewInner = `<img src="${esc(s.preview_thumb_url)}" loading="lazy" alt="${esc(s.name)}" />`;
        else if (s.active_url) previewInner = `<div class="monitor-url-badge">Live Web URL<br/><code>${esc(s.active_url.replace(/^https?:\/\//, "").slice(0, 32))}</code></div>`;
        const alertOverlay = s.active_mode === "alert" ? `<div class="monitor-alert-overlay">EMERGENCY ALERT<br/>${esc(s.active_show_name)}</div>` : "";
        return `
          <div class="monitor-card ${isSel ? "row-selected" : ""}">
            <div class="monitor-bezel" data-open-screen="${esc(s.id)}">
              <label class="monitor-card-check" onclick="event.stopPropagation();"><input type="checkbox" class="yd-check scr-row-cb" data-sid="${esc(s.id)}" ${isSel ? "checked" : ""} /></label>
              <div class="monitor-screen ${isPort ? "portrait" : ""}">${previewInner}${alertOverlay}</div>
              <span class="monitor-orient-tag">${esc(s.resolution)}</span>
            </div>
            <div class="monitor-body">
              <div class="monitor-title-row">
                <div style="display:flex;align-items:center;gap:6px;min-width:0;">
                  <span class="status-dot ${dotCls}"></span>
                  <button type="button" class="name-link" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" data-open-screen="${esc(s.id)}">${esc(s.name)}</button>
                </div>
                <div class="action-menu-wrap">
                  <button type="button" class="btn-icon-dots" data-menu-toggle title="Actions">&#8942;</button>
                  <div class="action-menu-dropdown hidden">${rowMenuItems(s)}</div>
                </div>
              </div>
              <div class="muted">${esc(s.ip || "No DHCP lease")} &middot; ${esc(s.active_show_name || "Idle")}</div>
              <div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:auto;">
                <span class="pill ${["ondeck", "selfhosted"].includes(s.player_mode) ? "pill-blue" : "pill-gray"}">${esc(s.player_mode)}</span>
                ${s.schedule_rule_count ? `<span class="pill pill-orange">${s.schedule_rule_count} rules</span>` : ""}
              </div>
            </div>
          </div>`;
      }).join("") + `</div>`;
    }

    el.innerHTML = `
      <div class="toolbar">
        <div class="toolbar-left">
          <div class="search-wrap"><input type="search" class="input" id="scr-search" placeholder="Search" value="${esc(state.screenSearch)}" style="width:250px;" />${O.searchIconSvg()}</div>
          <select class="select" id="scr-tag-filter">
            <option value="">All Tags</option>
            ${tags.map(t => `<option value="${esc(t)}" ${state.screenTagFilter === t ? "selected" : ""}>${esc(t)}</option>`).join("")}
          </select>
        </div>
      </div>

      <div class="list-meta-bar">
        <div>
          <div class="list-meta-title">All Items${state.globalGroup ? ` <span class="pill pill-gray" style="margin-left:6px;">${esc((O.groupByKey(state.globalGroup) || {}).name || state.globalGroup)}</span>` : ""}</div>
          <div class="list-meta-sub">${list.length} items &nbsp;|&nbsp; Per page:
            <select class="select" id="scr-per-page" style="padding:2px 6px;font-size:12px;">
              ${[25, 50, 100].map(n => `<option value="${n}" ${state.screenPerPage === n ? "selected" : ""}>${n}</option>`).join("")}
            </select>
          </div>
        </div>
        <div class="toolbar-right">
          <select class="select" id="scr-status">
            <option value="">Player status</option>
            <option value="online" ${state.screenStatusFilter === "online" ? "selected" : ""}>Online</option>
            <option value="offline" ${state.screenStatusFilter === "offline" ? "selected" : ""}>Offline / Standby</option>
            <option value="ondeck" ${state.screenStatusFilter === "ondeck" ? "selected" : ""}>OnDeck Mode</option>
            <option value="yodeck" ${state.screenStatusFilter === "yodeck" ? "selected" : ""}>Yodeck Legacy</option>
            <option value="weak_wifi" ${state.screenStatusFilter === "weak_wifi" ? "selected" : ""}>Weak Wi-Fi (&lt;-75 dBm)</option>
            <option value="hot_disk" ${state.screenStatusFilter === "hot_disk" ? "selected" : ""}>Hot / Low Disk</option>
            <option value="hdmi_off" ${state.screenStatusFilter === "hdmi_off" ? "selected" : ""}>HDMI Disconnected</option>
          </select>
          <button type="button" class="btn" id="scr-export-btn">Export</button>
          <div class="action-menu-wrap">
            <button type="button" class="btn" data-menu-toggle>Columns</button>
            <div class="action-menu-dropdown hidden" style="padding:8px 12px;min-width:170px;">
              ${Object.entries({ id: "ID", content: "Screen Content", uptime: "Uptime", resolution: "Resolution", mode: "Mode", tags: "Tags" }).map(([k, lbl]) => `
                <label style="display:flex;align-items:center;gap:8px;padding:4px 0;font-size:12.5px;cursor:pointer;">
                  <input type="checkbox" class="yd-check scr-col-cb" data-col="${k}" ${cols[k] ? "checked" : ""} /> ${lbl}
                </label>`).join("")}
            </div>
          </div>
          <div class="segmented">
            <button type="button" id="scr-mode-list" class="${state.screenViewMode === "list" ? "active" : ""}" title="List View">&#9776;</button>
            <button type="button" id="scr-mode-grid" class="${state.screenViewMode === "grid" ? "active" : ""}" title="Grid View">&#9638;</button>
          </div>
          <button type="button" class="btn btn-icon" id="scr-refresh-btn" title="Refresh">&#8635;</button>
        </div>
      </div>

      ${contentHtml}

      <div class="bottom-action-bar">
        <div class="bottom-action-left">
          ${isMIS() ? `<button type="button" class="btn btn-primary" id="scr-add-btn">Add Screen</button><button type="button" class="btn" id="scr-reg-btn">Register by IP</button>` : ``}
          <div class="action-menu-wrap">
            <button type="button" class="btn" id="scr-bulk-btn" data-menu-toggle data-menu-dir="up" ${selCount === 0 ? "disabled" : ""}>Actions${selCount ? ` (${selCount})` : ""}</button>
            <div class="action-menu-dropdown align-left open-up hidden">
              ${isMIS() ? `
                <button type="button" class="action-menu-item" data-bulk-act="push">Push to Selected</button>
                <button type="button" class="action-menu-item" data-bulk-act="reload_player">Reload Player</button>
                <button type="button" class="action-menu-item" data-bulk-act="display_on">Turn screen On</button>
                <button type="button" class="action-menu-item" data-bulk-act="display_off">Turn screen Off</button>
                <button type="button" class="action-menu-item" data-bulk-act="reboot">Reboot Player</button>
                <button type="button" class="action-menu-item" data-bulk-act="shutdown">Shutdown</button>
                <button type="button" class="action-menu-item" data-bulk-act="clear_cache">Clear Cache</button>
                <div class="action-menu-divider"></div>
                <button type="button" class="action-menu-item" data-bulk-act="switch_ondeck">Switch Mode &rarr; OnDeck</button>
                <button type="button" class="action-menu-item" data-bulk-act="switch_yodeck">Switch Mode &rarr; Yodeck</button>
                <button type="button" class="action-menu-item" data-bulk-act="watchdog_on">Watchdog Auto-Reboot: ON</button>
                <button type="button" class="action-menu-item" data-bulk-act="watchdog_off">Watchdog Auto-Reboot: OFF</button>
                <div class="action-menu-divider"></div>
                <button type="button" class="action-menu-item" data-bulk-act="edit">Edit Selected...</button>
                <button type="button" class="action-menu-item" data-bulk-act="move">Move to Group...</button>
                <div class="action-menu-divider"></div>
                <button type="button" class="action-menu-item danger" data-bulk-act="delete">Delete</button>
              ` : `
                <button type="button" class="action-menu-item" data-bulk-act="push">Push to Selected</button>
              `}
            </div>
          </div>
        </div>
        <div style="display:flex;align-items:center;gap:6px;">
          <button type="button" class="btn btn-sm" id="scr-prev" ${state.screenPage <= 1 ? "disabled" : ""}>&lt; Prev</button>
          <span class="muted">Page ${state.screenPage} / ${totalPages}</span>
          <button type="button" class="btn btn-sm" id="scr-next" ${state.screenPage >= totalPages ? "disabled" : ""}>Next &gt;</button>
        </div>
      </div>
    `;

    wireMenuToggles(el);
    el.querySelector("#scr-search").addEventListener("input", (e) => {
      const pos = e.target.selectionStart;
      state.screenSearch = e.target.value; state.screenPage = 1; renderScreens();
      const inp = el.querySelector("#scr-search"); inp.focus();
      if (pos !== null) inp.setSelectionRange(pos, pos);
    });
    el.querySelector("#scr-tag-filter").addEventListener("change", (e) => { state.screenTagFilter = e.target.value; state.screenPage = 1; renderScreens(); });
    el.querySelector("#scr-per-page").addEventListener("change", (e) => { state.screenPerPage = Number(e.target.value); state.screenPage = 1; renderScreens(); });
    el.querySelector("#scr-status").addEventListener("change", (e) => { state.screenStatusFilter = e.target.value; state.screenPage = 1; renderScreens(); });
    el.querySelector("#scr-mode-list").addEventListener("click", () => { state.screenViewMode = "list"; renderScreens(); });
    el.querySelector("#scr-mode-grid").addEventListener("click", () => { state.screenViewMode = "grid"; renderScreens(); });
    el.querySelector("#scr-refresh-btn").addEventListener("click", () => loadAll());
    el.querySelector("#scr-prev").addEventListener("click", () => { if (state.screenPage > 1) { state.screenPage--; renderScreens(); } });
    el.querySelector("#scr-next").addEventListener("click", () => { if (state.screenPage < totalPages) { state.screenPage++; renderScreens(); } });
    el.querySelector("#scr-export-btn").addEventListener("click", () => {
      const qcsv = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
      const csv = "id,name,ip,status,player_mode,resolution,orientation,active_content,groups,tags\n" +
        list.map(s => [s.id, s.name, s.ip || "", s.status, s.player_mode, s.resolution, s.orientation, s.active_show_name || "", (s.groups || []).join(";"), (s.tags || []).join(";")].map(qcsv).join(",")).join("\n");
      downloadBlob("ondeck-screens.csv", csv);
    });
    el.querySelectorAll(".scr-col-cb").forEach(cb => cb.addEventListener("change", () => {
      state.screenColumns[cb.dataset.col] = cb.checked;
      renderScreens();
    }));
    el.querySelectorAll("[data-ssort]").forEach(th => th.addEventListener("click", () => {
      const k = th.dataset.ssort;
      if (state.screenSortKey === k) state.screenSortDir = state.screenSortDir === "asc" ? "desc" : "asc";
      else { state.screenSortKey = k; state.screenSortDir = "asc"; }
      renderScreens();
    }));
    const addBtn = el.querySelector("#scr-add-btn");
    if (addBtn) addBtn.addEventListener("click", () => openProvisionModal());
    const regBtn = el.querySelector("#scr-reg-btn");
    if (regBtn) regBtn.addEventListener("click", () => openRegisterScreenModal());

    const masterCb = el.querySelector("#scr-check-all");
    if (masterCb) masterCb.addEventListener("change", () => {
      pageList.forEach(s => { if (masterCb.checked) state.screenSelected.add(s.id); else state.screenSelected.delete(s.id); });
      renderScreens();
    });
    el.querySelectorAll(".scr-row-cb").forEach(cb => cb.addEventListener("change", () => {
      if (cb.checked) state.screenSelected.add(cb.dataset.sid); else state.screenSelected.delete(cb.dataset.sid);
      renderScreens();
    }));
    el.querySelectorAll("[data-open-screen]").forEach(b => b.addEventListener("click", () => navigate("screens", { selectedScreenId: b.dataset.openScreen })));
    el.querySelectorAll("[data-open-content]").forEach(b => b.addEventListener("click", () => {
      const sc = state.screens.find(x => x.id === b.dataset.openContent);
      if (sc && sc.default_show_id) navigate("layouts", { editingShowId: sc.default_show_id });
      else if (sc) navigate("schedules", { scheduleScreenId: sc.id });
    }));

    el.querySelectorAll("[data-row-act]").forEach(item => item.addEventListener("click", async (e) => {
      e.stopPropagation();
      const sc = state.screens.find(x => x.id === item.dataset.sid);
      closeAllActionMenus();
      if (!sc) return;
      switch (item.dataset.rowAct) {
        case "edit": navigate("screens", { selectedScreenId: sc.id }); break;
        case "preview": O.openPreviewModal(sc.id); break;
        case "push": await pushSingleScreen(sc); break;
        case "move": openMoveGroupModal([sc.id]); break;
        case "switch": openPlayerControlModal(sc.id); break;
        case "delete": await deleteScreenWithConfirm(sc); break;
      }
    }));

    el.querySelectorAll("[data-bulk-act]").forEach(item => item.addEventListener("click", async (e) => {
      e.stopPropagation();
      const act = item.dataset.bulkAct;
      const ids = Array.from(state.screenSelected);
      closeAllActionMenus();
      if (!ids.length) return;
      if (act === "edit") return openBulkEditScreensModal(ids);
      if (act === "move") return openMoveGroupModal(ids);
      if (act === "push") {
        let pushed = 0;
        for (const sid of ids) {
          const sc = state.screens.find(x => x.id === sid);
          if (!sc) continue;
          try { await api(`/api/screens/${encodeURIComponent(sc.id)}/push`, { method: "POST" }); pushed++; }
          catch (err) { toast(`${sc.name}: ${err.message}`, "err"); }
        }
        toast(`Pushed to ${pushed} screen(s)`, "ok");
        await loadAll();
        return;
      }
      if (act === "delete") {
        const ok = await confirmModal({
          title: `Delete ${ids.length} selected screen(s)?`,
          message: "All selected screens, their schedule rules, and group/alert references will be removed from OnDeck.",
          confirmLabel: `Delete ${ids.length} Screen(s)`,
          danger: true,
        });
        if (!ok) return;
        try {
          for (const sid of ids) { await api(`/api/screens/${encodeURIComponent(sid)}`, { method: "DELETE" }); state.screenSelected.delete(sid); }
          toast(`Deleted ${ids.length} screen(s)`, "ok");
          await loadAll();
        } catch (err) { toast(`Delete failed: ${err.message}`, "err"); }
        return;
      }
      if (["switch_ondeck", "switch_yodeck", "watchdog_on", "watchdog_off", "reload_player", "display_on", "display_off", "reboot"].includes(act) && isMIS()) {
        const labelMap = {
          switch_ondeck: "Switch to OnDeck", switch_yodeck: "Switch to Yodeck",
          watchdog_on: "Enable Watchdog Auto-Reboot", watchdog_off: "Disable Watchdog Auto-Reboot",
          reload_player: "Reload Player", display_on: "Turn screen On", display_off: "Turn screen Off", reboot: "Reboot",
        };
        const ok = await confirmModal({ title: `${labelMap[act]} on ${ids.length} screen(s)?`, message: `Run this bulk action across the ${ids.length} selected screen(s).`, confirmLabel: "Run Bulk Action" });
        if (!ok) return;
        const payload = {
          screen_ids: ids,
          action: act.startsWith("watchdog_") ? "set_watchdog" : act,
        };
        if (act === "watchdog_on") payload.watchdog_allow_reboot = true;
        if (act === "watchdog_off") payload.watchdog_allow_reboot = false;
        try {
          const res = await api("/api/screens/bulk-action", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
          const fails = (res.results || []).filter(r => !r.ok);
          toast(`${labelMap[act]}: ${res.succeeded}/${res.total} succeeded${fails.length ? ` (${fails.length} failed)` : ""}`, fails.length ? "err" : "ok");
          if (fails.length) {
            openModal({
              title: `Bulk Action Results (${res.succeeded}/${res.total})`,
              bodyHtml: `<table class="yd-table"><thead><tr><th>Screen</th><th>Status</th><th>Detail</th></tr></thead><tbody>${res.results.map(r => `<tr><td>${esc(r.name)}</td><td><span class="pill ${r.ok ? "pill-green" : "pill-red"}">${r.ok ? "OK" : "FAIL"}</span></td><td class="muted">${esc(r.detail || "")}</td></tr>`).join("")}</tbody></table>`,
              footerHtml: `<button type="button" class="btn btn-primary" id="ba-close">Close</button>`,
              onMount: (_b, f) => f.querySelector("#ba-close").addEventListener("click", closeModal),
            });
          }
          await loadAll();
        } catch (err) { toast(`Bulk action failed: ${err.message}`, "err"); }
        return;
      }
      const warn = act === "shutdown" ? "Physical power-cycle is required to turn Raspberry Pis back on after shutdown." : "";
      const ok = await confirmModal({ title: `Run "${act}" on ${ids.length} screen(s)?`, message: `This command will be sent to all selected players with an active IP address.`, warning: warn, confirmLabel: "Run Command", danger: act === "shutdown" });
      if (!ok) return;
      let ran = 0;
      for (const sid of ids) {
        const sc = state.screens.find(x => x.id === sid);
        if (sc && sc.ip) {
          try { await api(`/api/screens/${encodeURIComponent(sid)}/device-action`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ command: act }) }); ran++; }
          catch (err) { toast(`${sc.name}: ${err.message}`, "err"); }
        }
      }
      toast(`Sent "${act}" to ${ran} screen(s)`, "ok");
    }));
  }

  function renderScreenDetail(el) {
    const sc = state.screens.find(s => s.id === state.selectedScreenId);
    if (!sc) { state.selectedScreenId = null; renderScreens(); return; }
    const mis = isMIS();
    if (!mis && !["basic", "working_hours"].includes(state.screenTab)) state.screenTab = "basic";

    if (!state.screenDraft || state.screenDraft.id !== sc.id) {
      const nc = sc.network_config || {};
      const os = sc.overscan || {};
      state.screenDraft = {
        id: sc.id,
        name: sc.name || "",
        description: sc.description || "",
        tags: (sc.tags || []).slice(),
        groups: (sc.groups || []).slice(),
        default_show_id: sc.default_show_id || "",
        orientation: sc.orientation || "landscape",
        rotation: sc.rotation || "normal",
        resolution: sc.resolution || "1920x1080",
        sound_output: sc.sound_output || "muted",
        volume: sc.muted !== false ? 0 : (sc.volume ?? 0),
        muted: sc.muted !== false,
        overscan_enabled: Boolean(os.enabled),
        overscan_top: Number(os.top || 0),
        overscan_bottom: Number(os.bottom || 0),
        overscan_left: Number(os.left || 0),
        overscan_right: Number(os.right || 0),
        player_mode: sc.player_mode || "yodeck",
        ethernet_dhcp: nc.ethernet_dhcp !== false,
        wifi_enabled: Boolean(nc.wifi_enabled),
        wifi_ssid: nc.wifi_ssid || ((state.provisionDefaults && state.provisionDefaults.default_ssid) || ""),
        wifi_mode: nc.wifi_mode || "wpa",
        wifi_psk: "",
        use_default_wifi_psk: Boolean(state.provisionDefaults && state.provisionDefaults.has_default_wifi_psk) && (!nc.wifi_ssid || nc.wifi_ssid === (state.provisionDefaults && state.provisionDefaults.default_ssid)),
        wifi_hidden: Boolean(nc.wifi_hidden),
        wifi_5ghz: nc.wifi_5ghz !== false,
        ntp_servers: nc.ntp_servers || "",
        working_hours: JSON.parse(JSON.stringify(sc.working_hours || { enabled: false, windows: [] })),
        watchdog_allow_reboot: Boolean(sc.watchdog_allow_reboot),
        _wifiTouched: false,
        _rotTouched: false,
      };
    }
    const draft = state.screenDraft;

    if (mis && sc.ip && state.screenDeviceInfoFor !== sc.id && !state.screenDeviceInfoLoading) {
      fetchScreenDeviceInfo(sc);
    }
    const dInfo = state.screenDeviceInfo && state.screenDeviceInfoFor === sc.id ? state.screenDeviceInfo : null;
    const hw = (dInfo && dInfo.ok && dInfo.info) ? dInfo.info : null;
    if (hw && !draft._wifiTouched) {
      if (typeof hw.wifi_enabled === "boolean") draft.wifi_enabled = hw.wifi_enabled;
      if (hw.wifi_ssid) draft.wifi_ssid = hw.wifi_ssid;
    }
    if (hw && !draft._rotTouched && ["normal", "left", "right", "inverted"].includes(hw.display_rotation)) {
      draft.rotation = hw.display_rotation;
      draft.orientation = (hw.display_rotation === "left" || hw.display_rotation === "right") ? "portrait" : "landscape";
      sc.rotation = draft.rotation;
      sc.orientation = draft.orientation;
    }

    const hasIp = Boolean(sc.ip);
    const isOnline = sc.status === "online";
    const dotCls = isOnline ? "dot-green" : (sc.online_at_export ? "dot-amber" : "dot-red");
    const statusLabel = isOnline ? "Online" : (sc.online_at_export ? "Standby" : "Offline");
    const provDef = state.provisionDefaults || { default_ssid: "", has_default_wifi_psk: false };
    const defaultSsid = provDef.default_ssid || "";
    if (!state.screenDraft) {
      /* no-op guard */
    }
    const svcPill = (val) => {
      const low = String(val || "").toLowerCase();
      if (low.startsWith("active")) return `<span class="pill pill-green">${esc(val)}</span>`;
      if (low.includes("not-installed")) return `<span class="pill pill-gray">not installed</span>`;
      if (low.includes("masked") || low.startsWith("inactive") || low.startsWith("dead")) return `<span class="pill pill-amber">${esc(val)}</span>`;
      return `<span class="pill pill-gray">${esc(val || "unknown")}</span>`;
    };

    // Left Card Preview
    let previewHtml = `<iframe src="/player/${encodeURIComponent(sc.id)}?preview=1"></iframe>`;
    if (state.screenPreviewMode === "live" && mis) {
      if (state.screenScreenshotLoading) previewHtml = `<div class="detail-spinner">Capturing live screenshot from ${esc(sc.ip || sc.name)}…</div>`;
      else if (state.screenScreenshotUrl) previewHtml = `<img src="${esc(state.screenScreenshotUrl)}" alt="Live screenshot" />`;
      else if (state.screenScreenshotError) previewHtml = `<div class="detail-spinner" style="color:#fca5a5;">${esc(state.screenScreenshotError)}</div>`;
      else previewHtml = `<div class="detail-spinner">Click Capture to grab live screen output.</div>`;
    }

    // Build Resolution strict dropdown options (including EDID support markers)
    const xrandrModes = (hw && Array.isArray(hw.xrandr_modes)) ? hw.xrandr_modes : [];
    const resValues = new Set(STD_RESOLUTIONS.map(x => x[0]));
    const extraModes = xrandrModes.filter(m => !resValues.has(m));
    const curRes = draft.resolution || "1920x1080";
    if (!resValues.has(curRes) && !extraModes.includes(curRes)) extraModes.unshift(curRes);
    const resOptionsHtml = STD_RESOLUTIONS.map(([v, lbl]) => {
      const edid = xrandrModes.includes(v) ? " ✓" : "";
      return `<option value="${esc(v)}" ${curRes === v ? "selected" : ""}>${esc(lbl)}${edid}</option>`;
    }).join("") + (extraModes.length ? `<optgroup label="Additional Modes">${extraModes.map(m => `<option value="${esc(m)}" ${curRes === m ? "selected" : ""}>${esc(m)}${xrandrModes.includes(m) ? " ✓" : ""}</option>`).join("")}</optgroup>` : "");

    const tabs = [["basic", "ⓘ Basic"], ["working_hours", "🕒 Working Hours"]];
    if (mis) tabs.push(["network", "📶 Network"], ["display", "🔊 Sound/Display"], ["status", "○ Status"], ["advanced", "🔧 Advanced"]);

    let tabPanelHtml = "";
    if (state.screenTab === "basic") {
      tabPanelHtml = `
        <div class="yd-form-row align-top">
          <div class="yd-form-label">Tags</div>
          <div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
              ${(draft.tags || []).map((t, idx) => `<span class="tag-chip">${esc(t)}${mis ? ` <button type="button" data-rm-tag="${idx}">&times;</button>` : ""}</span>`).join("") || `<span class="muted">No tags</span>`}
            </div>
            ${mis ? `<div style="display:flex;gap:6px;max-width:260px;"><input class="input" id="sd-tag-inp" placeholder="Add tag & press Enter" style="flex:1;" /><button type="button" class="btn btn-sm" id="sd-tag-add">Add</button></div>` : ""}
          </div>
        </div>
        ${mis ? `
          <div class="yd-form-row align-top">
            <div class="yd-form-label">Screen Groups</div>
            <div class="day-checks">
              ${state.groups.map(g => `<label class="day-check"><input type="checkbox" class="sd-grp" value="${esc(g.key)}" ${(draft.groups || []).includes(g.key) ? "checked" : ""} /> ${esc(g.name)}</label>`).join("")}
            </div>
          </div>
          <div class="yd-form-row">
            <div class="yd-form-label">Screen Orientation</div>
            <select class="select" id="sd-rot" style="max-width:280px;">
              ${ORIENT_OPTIONS.map(([v, l]) => `<option value="${v}" ${draft.rotation === v ? "selected" : ""}>${l}</option>`).join("")}
            </select>
          </div>
        ` : `<div class="muted" style="margin-bottom:12px;">Hardware, network, orientation, sound, and group settings are managed by MIS.</div>`}
        <div class="yd-form-row">
          <div class="yd-form-label">Timezone</div>
          <input class="input" value="${esc((state.health && state.health.timezone) || "Local Time")}" disabled style="max-width:280px;" />
        </div>
        <div class="yd-form-row">
          <div class="yd-form-label">Schedules</div>
          <div style="display:flex;align-items:center;gap:12px;">
            <span class="muted">${sc.schedule_rule_count || 0} rule(s) assigned</span>
            <button type="button" class="btn btn-sm" id="sd-open-sched">Open Schedule Calendar &rarr;</button>
          </div>
        </div>
      `;
    } else if (state.screenTab === "working_hours") {
      const wh = draft.working_hours || { enabled: false, windows: [] };
      const wins = Array.isArray(wh.windows) ? wh.windows : [];
      tabPanelHtml = `
        <div class="yd-section-title">Scheduled Display Power (Working Hours)</div>
        <div class="muted" style="margin-bottom:12px;">Automatically turn this TV's HDMI output ON and OFF on a schedule. Emergency alerts always wake the display back ON. ${sc.working_hours_source && sc.working_hours_source.startsWith("group:") ? `Currently inheriting from <strong>${esc(sc.working_hours_source.slice(6))}</strong>.` : ""}</div>
        <div class="yd-form-row">
          <div class="yd-form-label">Enable Schedule</div>
          <label class="toggle-switch"><input type="checkbox" id="sd-wh-en" ${wh.enabled ? "checked" : ""} /><span class="toggle-track"></span><span class="muted">${wh.enabled ? "Display follows schedule below" : "Always ON (24/7)"}</span></label>
        </div>
        ${wh.enabled ? `
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin:10px 0 12px;">
            <button type="button" class="btn btn-sm" id="sd-wh-preset-daily">Preset: Daily 7am–11pm</button>
            <button type="button" class="btn btn-sm" id="sd-wh-preset-wkday">Preset: Weekdays 8am–6pm</button>
            <button type="button" class="btn btn-sm" id="sd-wh-add">+ Add Window</button>
          </div>
          ${wins.length ? wins.map((w, i) => `
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:10px;border:1px solid var(--border);border-radius:6px;background:var(--surface-soft);margin-bottom:8px;">
              <div class="day-btn-group">
                ${["M", "T", "W", "T", "F", "S", "S"].map((ltr, di) => `<button type="button" class="day-btn ${(w.days || []).includes(di) ? "active" : ""}" data-wh-day="${i}:${di}">${ltr}</button>`).join("")}
              </div>
              <input type="time" class="input sd-wh-st" data-i="${i}" value="${esc(w.start || "07:00")}" />
              <span class="muted">to</span>
              <input type="time" class="input sd-wh-en" data-i="${i}" value="${esc(w.end || "23:00")}" />
              <button type="button" class="btn btn-sm btn-danger" style="margin-left:auto;" data-wh-rm="${i}">&times;</button>
            </div>`).join("") : `<div class="muted">No windows added — click a preset or "+ Add Window".</div>`}
        ` : ""}
      `;
    } else if (state.screenTab === "network") {
      // DEDICATED NETWORK TAB — DHCP ONLY, NO MANUAL EDITABLE IP INPUT!
      const ethBadge = hw && hw.eth_state === "UP" ? `<span class="pill pill-green">Connected (DHCP)</span>` : `<span class="pill pill-gray">${esc((hw && hw.eth_state) || "Unknown")}</span>`;
      const wifiBadge = hw && hw.wifi_state === "UP" ? `<span class="pill pill-green">Connected${hw.wifi_ssid ? `: ${esc(hw.wifi_ssid)}` : ""}</span>` : `<span class="pill pill-gray">${hw && hw.wifi_enabled ? "Enabled / Disconnected" : "Disabled"}</span>`;
      tabPanelHtml = `
        <div class="yd-section-title">Basic Networking — Automatic DHCP</div>

        <div class="fleet-status-card">
          <div class="fleet-status-head">
            <strong>Ethernet (Wired LAN — <code>eth0</code>)</strong>
            ${ethBadge}
          </div>
          <div class="yd-form-row" style="margin:10px 0 6px;">
            <div class="yd-form-label">IP Assignment</div>
            <div><span class="pill pill-blue">Automatic (DHCP)</span></div>
          </div>
          <div class="yd-form-row" style="margin-bottom:0;">
            <div class="yd-form-label">Active Lease / MAC</div>
            <div class="muted"><code>${esc((hw && hw.eth_ip) || (sc.ip && !(hw && hw.wifi_ip === sc.ip) ? sc.ip : "—"))}</code> &nbsp; MAC: <code>${esc((hw && hw.eth_mac) || "—")}</code></div>
          </div>
        </div>

        <div class="yd-form-row">
          <div class="yd-form-label">Enable WiFi</div>
          <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;">
            <label class="toggle-switch"><input type="checkbox" id="sd-wifi-en" ${draft.wifi_enabled ? "checked" : ""} /><span class="toggle-track"></span></label>
            ${wifiBadge}
            <button type="button" class="btn-link-orange" id="sd-wifi-scan" ${hasIp ? "" : "disabled"}>${state.screenWifiScanning ? "Scanning…" : "Scan for available WiFi"}</button>
          </div>
        </div>

        ${state.screenWifiScan ? `
          <div class="yd-form-row align-top">
            <div class="yd-form-label">Nearby Networks</div>
            <div class="wifi-scan-list">
              ${state.screenWifiScan.length ? state.screenWifiScan.map(n => `
                <div class="wifi-scan-row" data-pick-ssid="${esc(n.ssid)}">
                  <strong>${esc(n.ssid)}</strong>
                  <span class="muted">${esc(n.band || "")} &middot; ${esc(n.security)} &middot; ${n.signal}%</span>
                </div>`).join("") : `<div class="muted" style="padding:10px;">No Wi-Fi networks found.</div>`}
            </div>
          </div>` : ""}

        <div id="sd-wifi-fields" class="${draft.wifi_enabled ? "" : "hidden"}">
          <div class="yd-form-row">
            <div class="yd-form-label">WiFi Network Name (SSID)</div>
            <input class="input" id="sd-wifi-ssid" value="${esc(draft.wifi_ssid)}" placeholder="e.g. SignageWiFi" style="max-width:340px;" />
          </div>
          <div class="yd-form-row">
            <div class="yd-form-label">WiFi Mode</div>
            <select class="select" id="sd-wifi-mode" style="max-width:220px;">
              <option value="wpa" ${draft.wifi_mode === "wpa" ? "selected" : ""}>WPA / WPA2 (Personal)</option>
              <option value="open" ${draft.wifi_mode === "open" ? "selected" : ""}>-- None -- (Open)</option>
              <option value="wep" ${draft.wifi_mode === "wep" ? "selected" : ""}>WEP</option>
              <option value="eap" ${draft.wifi_mode === "eap" ? "selected" : ""}>EAP (Enterprise)</option>
            </select>
          </div>
          ${draft.wifi_mode !== "open" ? `
            <div class="yd-form-row align-top">
              <div class="yd-form-label">WiFi Key</div>
              <div>
                ${provDef.has_default_wifi_psk ? `<label class="day-check" style="margin-bottom:6px;"><input type="checkbox" id="sd-wifi-def-psk" ${draft.use_default_wifi_psk ? "checked" : ""} /> Use stored ${defaultSsid ? esc(defaultSsid) : "default"} PSK</label>` : ""}
                <input type="password" class="input ${provDef.has_default_wifi_psk && draft.use_default_wifi_psk ? "hidden" : ""}" id="sd-wifi-psk" value="${esc(draft.wifi_psk)}" placeholder="Leave blank to keep existing key" style="max-width:340px;width:100%;" />
              </div>
            </div>` : ""}
          <div class="yd-form-row">
            <div class="yd-form-label">WiFi network is hidden</div>
            <label class="toggle-switch"><input type="checkbox" id="sd-wifi-hidden" ${draft.wifi_hidden ? "checked" : ""} /><span class="toggle-track"></span></label>
          </div>
          <div class="yd-form-row">
            <div class="yd-form-label">Prefer 5 GHz Band</div>
            <label class="toggle-switch"><input type="checkbox" id="sd-wifi-5g" ${draft.wifi_5ghz ? "checked" : ""} /><span class="toggle-track"></span></label>
          </div>
          <div class="yd-form-row">
            <div class="yd-form-label">WiFi IP Assignment</div>
            <div class="muted"><span class="pill pill-blue">Automatic (DHCP)</span> &nbsp; ${hw && hw.wifi_ip ? `Lease: <code>${esc(hw.wifi_ip)}</code>` : ""} ${hw && hw.wifi_signal ? `(${esc(hw.wifi_signal)})` : ""}</div>
          </div>
        </div>

        <div class="yd-section-title" style="margin-top:20px;">Advanced Networking</div>
        <div class="yd-form-row">
          <div class="yd-form-label">NTP Servers</div>
          <input class="input" id="sd-ntp" value="${esc(draft.ntp_servers)}" placeholder="Optional comma-separated (blank = DHCP/OS default)" style="max-width:380px;" />
        </div>
        <div class="yd-form-row">
          <div class="yd-form-label"></div>
          <div style="display:flex;gap:8px;align-items:center;">
            <button type="button" class="btn btn-primary" id="sd-apply-net" ${hasIp ? "" : "disabled"}>Apply Network Settings to Pi</button>
            <span class="muted">All Ethernet &amp; Wi-Fi devices use DHCP.</span>
          </div>
        </div>
      `;
    } else if (state.screenTab === "display") {
      const dpBadge = hw && hw.display_power === 1 ? `<span class="pill pill-green">HDMI Power: ON</span>` : (hw && hw.display_power === 0 ? `<span class="pill pill-amber">HDMI Power: OFF</span>` : `<span class="pill pill-gray">HDMI Power: unknown</span>`);
      const isMuted = draft.sound_output === "muted" || draft.muted;
      tabPanelHtml = `
        <div class="yd-section-title">Display Settings</div>
        <div class="yd-form-row">
          <div class="yd-form-label">Resolution</div>
          <select class="select" id="sd-res" style="max-width:320px;">${resOptionsHtml}</select>
        </div>
        <div class="yd-form-row">
          <div class="yd-form-label">Screen Orientation</div>
          <div>
            <select class="select" id="sd-rot2" style="max-width:320px;">
              ${ORIENT_OPTIONS.map(([v, l]) => `<option value="${v}" ${draft.rotation === v ? "selected" : ""}>${l}</option>`).join("")}
            </select>
            ${hw && ["normal", "left", "right", "inverted"].includes(hw.display_rotation) ? `<div class="muted" style="margin-top:4px;font-size:12px;">Live on Pi: ${esc((ORIENT_OPTIONS.find(([v]) => v === hw.display_rotation) || [null, hw.display_rotation])[1])}</div>` : ""}
          </div>
        </div>
        <div class="yd-form-row align-top">
          <div class="yd-form-label">Overscan</div>
          <div>
            <label class="toggle-switch"><input type="checkbox" id="sd-os-en" ${draft.overscan_enabled ? "checked" : ""} /><span class="toggle-track"></span><span class="muted">Adjust pixel margins if edges are cropped</span></label>
            ${draft.overscan_enabled ? `
              <div style="display:grid;grid-template-columns:repeat(4,80px);gap:8px;margin-top:10px;">
                <div class="form-field"><label>Top</label><input type="number" class="input" id="sd-os-t" value="${draft.overscan_top}" /></div>
                <div class="form-field"><label>Bottom</label><input type="number" class="input" id="sd-os-b" value="${draft.overscan_bottom}" /></div>
                <div class="form-field"><label>Left</label><input type="number" class="input" id="sd-os-l" value="${draft.overscan_left}" /></div>
                <div class="form-field"><label>Right</label><input type="number" class="input" id="sd-os-r" value="${draft.overscan_right}" /></div>
              </div>` : ""}
          </div>
        </div>
        <div class="yd-form-row">
          <div class="yd-form-label">Monitor Power (HDMI / CEC)</div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            ${dpBadge}
            <button type="button" class="btn btn-sm" id="sd-disp-on" ${hasIp ? "" : "disabled"}>Turn screen On</button>
            <button type="button" class="btn btn-sm" id="sd-disp-off" ${hasIp ? "" : "disabled"}>Turn screen Off</button>
          </div>
        </div>

        <div class="yd-section-title" style="margin-top:20px;">Sound Settings <span class="pill ${isMuted ? "pill-gray" : "pill-green"}" style="margin-left:8px;">${isMuted ? "SOUND OFF (Default)" : `SOUND ON (${draft.volume}%)`}</span></div>
        <div class="yd-form-row">
          <div class="yd-form-label">Sound Output</div>
          <select class="select" id="sd-sound-out" style="max-width:320px;">
            <option value="muted" ${draft.sound_output === "muted" ? "selected" : ""}>Muted (Sound Off — Default)</option>
            <option value="auto" ${draft.sound_output === "auto" ? "selected" : ""}>Auto (HDMI / Analog)</option>
            <option value="hdmi" ${draft.sound_output === "hdmi" ? "selected" : ""}>HDMI</option>
            <option value="analog" ${draft.sound_output === "analog" ? "selected" : ""}>Analog (3.5mm Jack)</option>
          </select>
        </div>
        <div class="yd-form-row">
          <div class="yd-form-label">Volume</div>
          <div style="display:flex;align-items:center;gap:12px;max-width:320px;">
            <input type="range" id="sd-vol-range" min="0" max="100" value="${isMuted ? 0 : draft.volume}" ${isMuted ? "disabled" : ""} style="flex:1;" />
            <strong id="sd-vol-label" style="width:42px;text-align:right;">${isMuted ? "0%" : `${draft.volume}%`}</strong>
          </div>
        </div>
        <div class="yd-form-row">
          <div class="yd-form-label"></div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" class="btn btn-primary" id="sd-apply-disp" ${hasIp ? "" : "disabled"}>Apply Display to Pi</button>
            <button type="button" class="btn" id="sd-apply-vol" ${hasIp ? "" : "disabled"}>Apply Sound to Pi</button>
          </div>
        </div>
      `;
    } else if (state.screenTab === "status") {
      tabPanelHtml = `
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
          <strong style="font-size:13px;">Live Device Diagnostics</strong>
          <button type="button" class="btn btn-sm" id="sd-stat-refresh" ${hasIp ? "" : "disabled"}>${state.screenDeviceInfoLoading ? "Refreshing…" : "Refresh"}</button>
        </div>
        ${hw ? `
          <div class="telemetry-grid" style="margin-bottom:14px;">
            <div class="telemetry-chip"><div class="telemetry-chip-label">CPU Temp</div><div class="telemetry-chip-val">${hw.cpu_temp_c != null ? `${hw.cpu_temp_c} °C` : "—"}</div></div>
            <div class="telemetry-chip"><div class="telemetry-chip-label">Memory</div><div class="telemetry-chip-val">${hw.mem_total_mb ? `${hw.mem_used_mb} / ${hw.mem_total_mb} MB` : "—"}</div></div>
            <div class="telemetry-chip"><div class="telemetry-chip-label">Storage (${esc(hw.disk_mount || "/")})</div><div class="telemetry-chip-val">${hw.disk_total_gb ? `${hw.disk_used_gb} / ${hw.disk_total_gb} GB (${hw.disk_pct}%)` : "—"}</div></div>
            <div class="telemetry-chip"><div class="telemetry-chip-label">HDMI / Resolution</div><div class="telemetry-chip-val">${hw.hdmi_connected ? `${esc(hw.display_output)} · ${esc(hw.display_mode)}` : "Disconnected"}</div></div>
          </div>
          <table class="kv-table">
            <tr><td>Screen ID</td><td><code>${esc(sc.id)}</code></td></tr>
            <tr><td>Hostname</td><td><code>${esc(hw.hostname || "—")}</code></td></tr>
            <tr><td>Hardware Version</td><td>${esc(hw.model || "—")}</td></tr>
            <tr><td>Software / OS</td><td>${esc(hw.os || "—")} ${hw.kernel ? `<span class="muted">(${esc(hw.kernel)})</span>` : ""}</td></tr>
            <tr><td>Agent Version</td><td><code>${esc(sc.agent_version || "—")}</code></td></tr>
            <tr><td>Uptime / Load</td><td>${esc(fmtUptime(hw.uptime_sec))} &nbsp; <span class="muted">load ${esc(hw.load_avg || "—")}</span></td></tr>
            <tr><td>Power Supply</td><td>${hw.throttled === "throttled=0x0" ? `<span class="pill pill-green">OK (0x0)</span>` : `<code>${esc(hw.throttled || "—")}</code>`}</td></tr>
            <tr><td>Ethernet (eth0)</td><td>${esc(hw.eth_state || "—")} &middot; <code>${esc(hw.eth_ip || "—")}</code> &middot; <code>${esc(hw.eth_mac || "—")}</code></td></tr>
            <tr><td>Wireless (wlan0)</td><td>${esc(hw.wifi_state || "—")} ${hw.wifi_ssid ? `(${esc(hw.wifi_ssid)} ${esc(hw.wifi_signal || "")})` : ""} &middot; <code>${esc(hw.wifi_ip || "—")}</code></td></tr>
            <tr><td>Audio</td><td>${hw.audio_muted ? `<span class="pill pill-gray">Muted (Sound Off)</span>` : `<span class="pill pill-green">${esc(hw.audio_volume_pct)}%</span>`}</td></tr>
            <tr><td>Management Services</td><td>${dInfo && dInfo.mgmt ? Object.entries(dInfo.mgmt).map(([k, v]) => `<span class="pill ${String(v).startsWith("active") ? "pill-green" : "pill-red"}" style="margin-right:4px;">${esc(k)}: ${esc(v)}</span>`).join("") : "—"}</td></tr>
          </table>
          <div style="margin-top:12px;">
            <button type="button" class="btn btn-sm" id="sd-stat-clear" ${hasIp ? "" : "disabled"}>Clear Cache &amp; Resync</button>
          </div>
        ` : `<div class="muted">${hasIp ? (state.screenDeviceInfoLoading ? "Fetching live device status…" : esc((dInfo && dInfo.output) || "Unable to reach device.")) : "No DHCP IP lease reported yet."}</div>`}
      `;
    } else if (state.screenTab === "advanced") {
      const liveMode = dInfo && dInfo.ok ? dInfo.mode : "unknown";
      const installed = dInfo && dInfo.ok ? Boolean(dInfo.installed) : false;
      const svcNames = ["digital-signage.service", "yodeckwdg.service", "cb_daemon.service", "ondeck-agent.service"];
      const cfgJson = hw && hw.agent_config && Object.keys(hw.agent_config).length ? JSON.stringify(hw.agent_config, null, 2) : "(not installed)";
      tabPanelHtml = `
        <div class="yd-section-title">Player Mode Control (Yodeck &harr; OnDeck)</div>
        <div class="fleet-status-card">
          ${dInfo && dInfo.ok ? `
            <div class="fleet-status-head">
              <div style="display:flex;gap:8px;align-items:center;">
                <span class="pill ${liveMode === "ondeck" ? "pill-blue" : "pill-orange"}">LIVE: ${esc(liveMode.toUpperCase())}</span>
                <span class="pill ${installed ? "pill-green" : "pill-gray"}">${installed ? "Agent Installed" : "Not Installed"}</span>
              </div>
              <span class="muted">via <code>${esc(dInfo.auth)}</code></span>
            </div>
            <div class="fleet-service-grid">${svcNames.map(n => `<div class="fleet-svc-item"><span class="fleet-svc-name">${esc(n)}</span>${svcPill((dInfo.services || {})[n] || "unknown")}</div>`).join("")}</div>
          ` : `<div class="muted">${hasIp ? "Refresh to check live services." : "No IP address."}</div>`}
        </div>
        <div class="fleet-actions" style="margin-bottom:16px;">
          <button type="button" class="btn btn-sm" id="sd-pm-refresh" ${hasIp ? "" : "disabled"}>Refresh</button>
          <button type="button" class="btn btn-sm" id="sd-pm-install" ${hasIp ? "" : "disabled"}>${installed ? "Reinstall / Update Agent" : "Install Agent Side-by-Side"}</button>
          <button type="button" class="btn btn-sm btn-primary" id="sd-pm-ondeck" ${hasIp && installed && liveMode !== "ondeck" ? "" : "disabled"}>Switch to OnDeck</button>
          <button type="button" class="btn btn-sm" id="sd-pm-yodeck" ${hasIp && installed && liveMode !== "yodeck" ? "" : "disabled"}>Roll Back to Yodeck</button>
        </div>

        <div class="yd-section-title">Remote Maintenance &amp; Security</div>
        <div class="maint-grid">
          <button type="button" class="btn" id="sd-adv-reload" ${hasIp ? "" : "disabled"}>Reload Player</button>
          <button type="button" class="btn" id="sd-adv-cache" ${hasIp ? "" : "disabled"}>Clear Local Cache</button>
          <button type="button" class="btn" id="sd-adv-reboot" ${hasIp ? "" : "disabled"}>Reboot Player</button>
          <button type="button" class="btn" id="sd-adv-trust-hk" ${hasIp ? "" : "disabled"}>Trust / Re-pin SSH Key</button>
          <button type="button" class="btn btn-danger" id="sd-adv-shutdown" ${hasIp ? "" : "disabled"}>Shutdown Player</button>
        </div>
        <div class="yd-form-row" style="margin-top:12px;">
          <div class="yd-form-label">Wi-Fi Watchdog Auto-Reboot</div>
          <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
            <label class="toggle-switch"><input type="checkbox" id="sd-wd-rb" ${draft.watchdog_allow_reboot ? "checked" : ""} /><span class="toggle-track"></span><span class="muted">${draft.watchdog_allow_reboot ? "ON (reboots after ~30m offline)" : "OFF (driver reload only)"}</span></label>
            <button type="button" class="btn btn-sm" id="sd-wd-apply" ${hasIp ? "" : "disabled"}>Apply to Pi</button>
          </div>
        </div>
        <div class="form-field"><label>Output Console</label><pre class="fleet-console">${esc(state.screenConsoleText || "Ready.")}</pre></div>
        <div class="form-field"><label>Agent Config (<code>/etc/ondeck-agent/config.json</code>)</label><pre class="fleet-console" style="max-height:145px;">${esc(cfgJson)}</pre></div>

        <div class="danger-zone-card">
          <div>
            <strong style="color:var(--red);">Danger Zone — Delete Device</strong>
            <div class="muted" style="color:#7f1d1d;">Removes this screen, its schedules, and group/alert memberships from OnDeck.</div>
          </div>
          <button type="button" class="btn btn-danger-solid" id="sd-delete-btn">Delete Device</button>
        </div>
      `;
    }

    const isPortrait = draft.orientation === "portrait" || draft.rotation === "left" || draft.rotation === "right";
    el.innerHTML = `
      <div class="detail-header">
        <div>
          <button type="button" class="detail-back" id="sd-back">&larr; All Screens</button>
          <h2 class="detail-title">Screen Details</h2>
        </div>
        <div style="display:flex;gap:8px;">
          <button type="button" class="btn btn-gray" id="sd-cancel-btn">Cancel</button>
          <button type="button" class="btn btn-primary" id="sd-save-btn">Save</button>
        </div>
      </div>

      <div class="detail-grid-yodeck">
        <!-- Single Left Card (matches Yodeck!) -->
        <div class="detail-left-card">
          <div class="detail-preview-box ${isPortrait ? "portrait" : ""}">${previewHtml}</div>
          ${mis ? `
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
              <div class="segmented">
                <button type="button" id="sd-prev-sim" class="${state.screenPreviewMode === "sim" ? "active" : ""}">Simulated</button>
                <button type="button" id="sd-prev-live" class="${state.screenPreviewMode === "live" ? "active" : ""}">Live</button>
              </div>
              <button type="button" class="btn btn-sm" id="sd-capture-btn" ${hasIp ? "" : "disabled"}>${state.screenScreenshotLoading ? "Capturing…" : "Capture"}</button>
            </div>` : ""}
          <div class="detail-status-strip"><span class="status-dot ${dotCls}"></span><span>${statusLabel}</span></div>
          ${mis ? `<button type="button" class="btn btn-soft" id="sd-troubleshoot-btn" style="width:100%;">&#128295; Troubleshoot Screen</button>` : ""}
          <div class="detail-chevron-rows">
            <div>&rsaquo; Last screenshot: <strong>${state.screenScreenshotAt ? esc(state.screenScreenshotAt) : "—"}</strong></div>
            <div>&rsaquo; Last seen online: <strong>${sc.last_seen ? esc(fmtYodeckDate(sc.last_seen)) : "—"}</strong></div>
            <div>&rsaquo; Content status: <strong>${isOnline ? "Updated" : "Offline"}</strong></div>
            <div>&rsaquo; Active IP (DHCP): <strong>${esc(sc.ip || "Pending")}</strong></div>
            <div>&rsaquo; Groups: <strong>${esc((sc.groups || []).join(", ") || "None")}</strong></div>
          </div>
          <a class="btn" href="/player/${encodeURIComponent(sc.id)}?preview=1" target="_blank" style="width:100%;">Open Fullscreen Preview &#8599;</a>
          ${sc.active_takeover ? `
            <div style="background:#fef3c7;border:1px solid #f59e0b;border-radius:6px;padding:8px 10px;font-size:12px;color:#92400e;">
              <strong>Takeover Active:</strong> ${esc(sc.active_takeover.title || "Override")}
              <div style="font-size:11px;margin-top:2px;">Ends ${esc(fmtYodeckDate(sc.active_takeover.expires_at))}</div>
              <button type="button" class="btn btn-sm btn-danger" id="sd-end-takeover" style="margin-top:6px;width:100%;">End Takeover Early</button>
            </div>` : ""}
          <div style="display:flex;gap:6px;">
            <button type="button" class="btn" id="sd-takeover-btn" style="flex:1;">Takeover Screen</button>
            <button type="button" class="btn" id="sd-sim-btn" title="Simulate what plays at a date/time">Simulate</button>
          </div>
          <div class="detail-split-actions">
            <button type="button" class="btn btn-primary" id="sd-save-push-btn">&#9992; Save &amp; Push to this Screen</button>
            <div class="action-menu-wrap">
              <button type="button" class="btn" id="sd-actions-btn" data-menu-toggle ${mis && !hasIp ? "disabled title='Offline / no IP'" : ""}>Actions &#9662;</button>
              <div class="action-menu-dropdown hidden">
                ${mis ? `
                  <button type="button" class="action-menu-item" data-sd-act="display_on" ${hasIp ? "" : "disabled"}>Turn screen On</button>
                  <button type="button" class="action-menu-item" data-sd-act="display_off" ${hasIp ? "" : "disabled"}>Turn screen Off</button>
                  <button type="button" class="action-menu-item" data-sd-act="reboot" ${hasIp ? "" : "disabled"}>Reboot Player</button>
                  <button type="button" class="action-menu-item" data-sd-act="shutdown" ${hasIp ? "" : "disabled"}>Shutdown</button>
                  <div class="action-menu-divider"></div>
                  <button type="button" class="action-menu-item" data-sd-act="reload" ${hasIp ? "" : "disabled"}>Reload Player</button>
                  <button type="button" class="action-menu-item" data-sd-act="clear_cache" ${hasIp ? "" : "disabled"}>Clear Cache</button>
                  <button type="button" class="action-menu-item danger" data-sd-act="delete">Delete Device</button>
                ` : `<button type="button" class="action-menu-item" data-sd-act="push">Push to Screen</button>`}
              </div>
            </div>
          </div>
        </div>

        <!-- Right Pane: Persistent Top Form ABOVE Top-Accented Tabs -->
        <div>
          <div class="detail-top-form">
            <div class="form-field">
              <label>Name*</label>
              ${mis ? `<input class="input" id="sd-name" value="${esc(draft.name)}" />` : `<div style="font-size:16px;font-weight:600;">${esc(sc.name)}</div>`}
            </div>
            ${mis ? `
              <div style="display:flex;gap:8px;margin-bottom:12px;flex-wrap:wrap;">
                <button type="button" class="btn btn-sm" id="sd-reprov-btn">Re-Provision SD Card (.zip)</button>
                <button type="button" class="btn btn-sm" id="sd-switch-modal-btn" ${hasIp ? "" : "disabled"}>Switch Pi Mode</button>
              </div>
              <div class="form-field">
                <label>Description</label>
                <textarea class="textarea" id="sd-desc" style="min-height:58px;" placeholder="Optional location or display notes">${esc(draft.description)}</textarea>
              </div>` : ""}
            <div class="form-field" style="margin-bottom:0;">
              <label>Screen Content (Default)</label>
              <div style="display:flex;gap:8px;align-items:center;">
                <div id="sd-show-picker" style="flex:1;min-width:0;"></div>
                <button type="button" class="btn btn-sm" id="sd-preview-btn">Preview</button>
              </div>
            </div>
          </div>

          <div class="yd-tabs">
            ${tabs.map(([k, l]) => `<button type="button" class="yd-tab ${state.screenTab === k ? "active" : ""}" data-sd-tab="${k}">${l}</button>`).join("")}
          </div>
          <div class="yd-tab-panel">${tabPanelHtml}</div>
        </div>
      </div>
    `;

    const saveScreen = async (andPush = false) => {
      const payload = mis ? {
        name: (draft.name || "").trim() || sc.name,
        description: draft.description,
        tags: draft.tags,
        groups: draft.groups,
        default_show_id: draft.default_show_id,
        rotation: draft.rotation,
        orientation: (draft.rotation === "left" || draft.rotation === "right") ? "portrait" : "landscape",
        resolution: draft.resolution,
        sound_output: draft.sound_output,
        muted: draft.sound_output === "muted" || draft.muted,
        volume: (draft.sound_output === "muted" || draft.muted) ? 0 : draft.volume,
        overscan: {
          enabled: draft.overscan_enabled,
          top: draft.overscan_top, bottom: draft.overscan_bottom,
          left: draft.overscan_left, right: draft.overscan_right,
        },
        working_hours: draft.working_hours,
      } : { default_show_id: draft.default_show_id, working_hours: draft.working_hours };
      try {
        await api(`/api/screens/${encodeURIComponent(sc.id)}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
        if (andPush) await api(`/api/screens/${encodeURIComponent(sc.id)}/push`, { method: "POST" });
        toast(andPush ? `Saved & pushed "${payload.name || sc.name}"` : `Saved "${payload.name || sc.name}"`, "ok");
        state.screenDraft = null;
        state.screenDirty = false;
        await loadAll();
      } catch (err) { toast(`Save failed: ${err.message}`, "err"); }
    };

    const leaveDetail = async () => {
      if (state.screenDirty) {
        const ok = await confirmModal({ title: "Discard unsaved changes?", message: "You have unsaved changes on this screen.", confirmLabel: "Discard", danger: true });
        if (!ok) return;
      }
      state.screenDirty = false;
      navigate("screens");
    };

    el.querySelector("#sd-back").addEventListener("click", leaveDetail);
    el.querySelector("#sd-cancel-btn").addEventListener("click", leaveDetail);
    el.querySelector("#sd-save-btn").addEventListener("click", () => saveScreen(false));
    el.querySelector("#sd-save-push-btn").addEventListener("click", () => saveScreen(true));
    el.querySelectorAll("[data-sd-tab]").forEach(b => b.addEventListener("click", () => { state.screenTab = b.dataset.sdTab; O.syncUrlHash && O.syncUrlHash(true); renderScreenDetail(el); }));
    wireMenuToggles(el);

    const markDirty = () => { state.screenDirty = true; };
    const nameEl = el.querySelector("#sd-name"); if (nameEl) nameEl.addEventListener("input", () => { draft.name = nameEl.value; markDirty(); });
    const descEl = el.querySelector("#sd-desc"); if (descEl) descEl.addEventListener("input", () => { draft.description = descEl.value; markDirty(); });
    O.mountContentPicker(el.querySelector("#sd-show-picker"), {
      value: draft.default_show_id || "",
      allowEmpty: true,
      emptyLabel: "(None / Idle)",
      includeSchedules: true,
      placeholder: "Search schedules, layouts, playlists, media...",
      onChange: (val) => { draft.default_show_id = val; markDirty(); },
    });
    el.querySelector("#sd-preview-btn").addEventListener("click", () => O.openPreviewModal(sc.id));
    const rpBtn = el.querySelector("#sd-reprov-btn"); if (rpBtn) rpBtn.addEventListener("click", () => openProvisionModal(sc.id));
    const smBtn = el.querySelector("#sd-switch-modal-btn"); if (smBtn) smBtn.addEventListener("click", () => openPlayerControlModal(sc.id));
    const tbBtn = el.querySelector("#sd-troubleshoot-btn"); if (tbBtn) tbBtn.addEventListener("click", () => { state.screenTab = "status"; O.syncUrlHash && O.syncUrlHash(true); renderScreenDetail(el); if (hasIp) fetchScreenDeviceInfo(sc); });
    const tkBtn = el.querySelector("#sd-takeover-btn"); if (tkBtn) tkBtn.addEventListener("click", () => openTakeoverModal(sc));
    const tkEndBtn = el.querySelector("#sd-end-takeover"); if (tkEndBtn && sc.active_takeover) tkEndBtn.addEventListener("click", async () => {
      try { await api(`/api/takeovers/${encodeURIComponent(sc.active_takeover.id)}`, { method: "DELETE" }); toast("Takeover ended", "ok"); await loadAll(); }
      catch (err) { toast(err.message, "err"); }
    });
    const simBtn = el.querySelector("#sd-sim-btn"); if (simBtn) simBtn.addEventListener("click", () => { navigate("schedules", { scheduleScreenId: sc.id }); });
    const psBtn = el.querySelector("#sd-prev-sim"); if (psBtn) psBtn.addEventListener("click", () => { state.screenPreviewMode = "sim"; renderScreenDetail(el); });
    const plBtn = el.querySelector("#sd-prev-live"); if (plBtn) plBtn.addEventListener("click", () => { state.screenPreviewMode = "live"; O.teardownMediaIn && O.teardownMediaIn(el); if (!state.screenScreenshotUrl && !state.screenScreenshotLoading) captureScreenScreenshot(sc); else renderScreenDetail(el); });
    const capBtn = el.querySelector("#sd-capture-btn"); if (capBtn) capBtn.addEventListener("click", () => captureScreenScreenshot(sc));

    el.querySelectorAll("[data-sd-act]").forEach(item => item.addEventListener("click", async () => {
      const a = item.dataset.sdAct;
      closeAllActionMenus();
      if (a === "push") return pushSingleScreen(sc);
      if (a === "delete") return deleteScreenWithConfirm(sc);
      if (a === "reload") return runScreenDeviceAction(sc, "Reload player", { command: "reload_player" }, { refreshInfo: true });
      if (a === "clear_cache") return runScreenDeviceAction(sc, "Clear cache", { command: "clear_cache" }, { confirmOpts: { title: "Clear Cache?", message: `Clear cached media on ${sc.name} and restart agent?`, confirmLabel: "Clear Cache" }, refreshInfo: true });
      if (a === "display_on") return runScreenDeviceAction(sc, "Turn screen On", { command: "display_on" }, { refreshInfo: true });
      if (a === "display_off") return runScreenDeviceAction(sc, "Turn screen Off", { command: "display_off" }, { refreshInfo: true });
      if (a === "reboot") return runScreenDeviceAction(sc, "Reboot player", { command: "reboot" }, { confirmOpts: { title: `Reboot ${sc.name}?`, message: "The player will restart, briefly go offline, and reload automatically.", confirmLabel: "Reboot Player" } });
      if (a === "shutdown") return runScreenDeviceAction(sc, "Shutdown player", { command: "shutdown" }, { confirmOpts: { title: `Shutdown ${sc.name}?`, message: "Are you sure you want to shut down this player?", warning: "Someone must physically unplug and replug power to turn it back on.", confirmLabel: "Shutdown", danger: true } });
    }));

    // Basic tab
    const addTag = () => {
      const inp = el.querySelector("#sd-tag-inp");
      const v = (inp ? inp.value : "").trim();
      if (v && !draft.tags.includes(v)) { draft.tags.push(v); markDirty(); renderScreenDetail(el); }
    };
    const tagAdd = el.querySelector("#sd-tag-add"); if (tagAdd) tagAdd.addEventListener("click", addTag);
    const tagInp = el.querySelector("#sd-tag-inp"); if (tagInp) tagInp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addTag(); } });
    el.querySelectorAll("[data-rm-tag]").forEach(b => b.addEventListener("click", () => { draft.tags.splice(Number(b.dataset.rmTag), 1); markDirty(); renderScreenDetail(el); }));
    el.querySelectorAll(".sd-grp").forEach(cb => cb.addEventListener("change", () => { draft.groups = Array.from(el.querySelectorAll(".sd-grp:checked")).map(x => x.value); markDirty(); }));
    const syncPreviewOrientation = () => {
      const box = el.querySelector(".detail-preview-box");
      if (box) box.classList.toggle("portrait", draft.orientation === "portrait" || draft.rotation === "left" || draft.rotation === "right");
    };
    const rot1 = el.querySelector("#sd-rot"); if (rot1) rot1.addEventListener("change", (e) => { draft.rotation = e.target.value; draft.orientation = (draft.rotation === "left" || draft.rotation === "right") ? "portrait" : "landscape"; draft._rotTouched = true; syncPreviewOrientation(); markDirty(); });
    const osBtn = el.querySelector("#sd-open-sched");
    if (osBtn) osBtn.addEventListener("click", () => {
      const isNamed = (state.namedSchedules || []).some(ns => ns.id === draft.default_show_id);
      if (isNamed) navigate("schedules", { scheduleNamedId: draft.default_show_id });
      else navigate("schedules", { scheduleScreenId: sc.id });
    });

    // Working Hours tab
    const whEn = el.querySelector("#sd-wh-en");
    if (whEn) whEn.addEventListener("change", () => {
      draft.working_hours = draft.working_hours || { enabled: false, windows: [] };
      draft.working_hours.enabled = whEn.checked;
      draft.working_hours.override_group = !whEn.checked;
      markDirty(); renderScreenDetail(el);
    });
    const whDaily = el.querySelector("#sd-wh-preset-daily");
    if (whDaily) whDaily.addEventListener("click", () => { draft.working_hours.windows = [{ days: [0,1,2,3,4,5,6], start: "07:00", end: "23:00" }]; markDirty(); renderScreenDetail(el); });
    const whWk = el.querySelector("#sd-wh-preset-wkday");
    if (whWk) whWk.addEventListener("click", () => { draft.working_hours.windows = [{ days: [0,1,2,3,4], start: "08:00", end: "18:00" }]; markDirty(); renderScreenDetail(el); });
    const whAdd = el.querySelector("#sd-wh-add");
    if (whAdd) whAdd.addEventListener("click", () => { draft.working_hours.windows = draft.working_hours.windows || []; draft.working_hours.windows.push({ days: [0,1,2,3,4,5,6], start: "07:00", end: "23:00" }); markDirty(); renderScreenDetail(el); });
    el.querySelectorAll("[data-wh-rm]").forEach(b => b.addEventListener("click", () => { draft.working_hours.windows.splice(Number(b.dataset.whRm), 1); markDirty(); renderScreenDetail(el); }));
    el.querySelectorAll("[data-wh-day]").forEach(b => b.addEventListener("click", () => {
      const [wi, di] = b.dataset.whDay.split(":").map(Number);
      const w = draft.working_hours.windows[wi]; if (!w) return;
      const s = new Set(w.days || []); if (s.has(di)) s.delete(di); else s.add(di);
      w.days = Array.from(s).sort(); markDirty(); renderScreenDetail(el);
    }));
    el.querySelectorAll(".sd-wh-st").forEach(inp => inp.addEventListener("change", () => { draft.working_hours.windows[Number(inp.dataset.i)].start = inp.value; markDirty(); }));
    el.querySelectorAll(".sd-wh-en").forEach(inp => inp.addEventListener("change", () => { draft.working_hours.windows[Number(inp.dataset.i)].end = inp.value; markDirty(); }));

    // Network tab (DHCP-only!)
    const wEn = el.querySelector("#sd-wifi-en");
    if (wEn) wEn.addEventListener("change", () => { draft.wifi_enabled = wEn.checked; draft._wifiTouched = true; renderScreenDetail(el); });
    const wScan = el.querySelector("#sd-wifi-scan");
    if (wScan) wScan.addEventListener("click", async () => {
      state.screenWifiScanning = true; renderScreenDetail(el);
      try {
        const res = await api(`/api/screens/${encodeURIComponent(sc.id)}/wifi-scan`);
        state.screenWifiScan = res.networks || [];
      } catch (err) { toast(`Wi-Fi scan failed: ${err.message}`, "err"); }
      finally { state.screenWifiScanning = false; renderScreenDetail(el); }
    });
    el.querySelectorAll("[data-pick-ssid]").forEach(row => row.addEventListener("click", () => {
      draft.wifi_enabled = true; draft.wifi_ssid = row.dataset.pickSsid; draft._wifiTouched = true;
      draft.use_default_wifi_psk = Boolean(provDef.has_default_wifi_psk && defaultSsid && draft.wifi_ssid === defaultSsid);
      renderScreenDetail(el);
    }));
    const wSsid = el.querySelector("#sd-wifi-ssid"); if (wSsid) wSsid.addEventListener("input", () => { draft.wifi_ssid = wSsid.value; draft._wifiTouched = true; });
    const wMode = el.querySelector("#sd-wifi-mode"); if (wMode) wMode.addEventListener("change", () => { draft.wifi_mode = wMode.value; renderScreenDetail(el); });
    const wDef = el.querySelector("#sd-wifi-def-psk"); if (wDef) wDef.addEventListener("change", () => { draft.use_default_wifi_psk = wDef.checked; renderScreenDetail(el); });
    const wPsk = el.querySelector("#sd-wifi-psk"); if (wPsk) wPsk.addEventListener("input", () => { draft.wifi_psk = wPsk.value; });
    const wHid = el.querySelector("#sd-wifi-hidden"); if (wHid) wHid.addEventListener("change", () => { draft.wifi_hidden = wHid.checked; });
    const w5g = el.querySelector("#sd-wifi-5g"); if (w5g) w5g.addEventListener("change", () => { draft.wifi_5ghz = w5g.checked; });
    const ntpEl = el.querySelector("#sd-ntp"); if (ntpEl) ntpEl.addEventListener("input", () => { draft.ntp_servers = ntpEl.value; });
    const applyNet = el.querySelector("#sd-apply-net");
    if (applyNet) applyNet.addEventListener("click", () => runScreenDeviceAction(sc, "Apply network settings", {
      command: "set_network",
      ethernet_dhcp: true,
      wifi_enabled: draft.wifi_enabled,
      wifi_ssid: draft.wifi_ssid.trim(),
      wifi_mode: draft.wifi_mode,
      use_default_wifi_psk: draft.use_default_wifi_psk,
      wifi_psk: draft.use_default_wifi_psk ? null : (draft.wifi_psk || null),
      wifi_hidden: draft.wifi_hidden,
      wifi_5ghz: draft.wifi_5ghz,
      ntp_servers: draft.ntp_servers.trim() || null,
    }, {
      confirmOpts: { title: "Apply Network Settings?", message: draft.wifi_enabled ? `Configure Wi-Fi "${draft.wifi_ssid}" (DHCP) and Ethernet DHCP on ${sc.name}?` : `Disable Wi-Fi (requires active Ethernet DHCP lease) on ${sc.name}?`, confirmLabel: "Apply to Pi" },
      refreshInfo: true,
    }));

    // Display & Sound tab
    const resSel = el.querySelector("#sd-res"); if (resSel) resSel.addEventListener("change", (e) => { draft.resolution = e.target.value; markDirty(); });
    const rot2 = el.querySelector("#sd-rot2"); if (rot2) rot2.addEventListener("change", (e) => { draft.rotation = e.target.value; draft.orientation = (draft.rotation === "left" || draft.rotation === "right") ? "portrait" : "landscape"; draft._rotTouched = true; syncPreviewOrientation(); markDirty(); });
    const osEn = el.querySelector("#sd-os-en"); if (osEn) osEn.addEventListener("change", () => { draft.overscan_enabled = osEn.checked; markDirty(); renderScreenDetail(el); });
    [["#sd-os-t", "overscan_top"], ["#sd-os-b", "overscan_bottom"], ["#sd-os-l", "overscan_left"], ["#sd-os-r", "overscan_right"]].forEach(([sel, key]) => {
      const inp = el.querySelector(sel); if (inp) inp.addEventListener("change", () => { draft[key] = parseInt(inp.value, 10) || 0; markDirty(); });
    });
    const soSel = el.querySelector("#sd-sound-out");
    if (soSel) soSel.addEventListener("change", () => {
      draft.sound_output = soSel.value;
      draft.muted = soSel.value === "muted";
      if (draft.muted) draft.volume = 0;
      else if (draft.volume === 0) draft.volume = 50;
      markDirty();
      renderScreenDetail(el);
    });
    const vr = el.querySelector("#sd-vol-range");
    if (vr) vr.addEventListener("input", () => {
      draft.volume = Number(vr.value);
      const lbl = el.querySelector("#sd-vol-label"); if (lbl) lbl.textContent = `${draft.volume}%`;
      markDirty();
    });
    const dOn = el.querySelector("#sd-disp-on"); if (dOn) dOn.addEventListener("click", () => runScreenDeviceAction(sc, "Turn screen On", { command: "display_on" }, { refreshInfo: true }));
    const dOff = el.querySelector("#sd-disp-off"); if (dOff) dOff.addEventListener("click", () => runScreenDeviceAction(sc, "Turn screen Off", { command: "display_off" }, { refreshInfo: true }));
    const aDisp = el.querySelector("#sd-apply-disp"); if (aDisp) aDisp.addEventListener("click", () => runScreenDeviceAction(sc, "Apply display", {
      command: "set_display",
      rotation: draft.rotation,
      resolution: /^\d{3,4}x\d{3,4}$/.test(draft.resolution) ? draft.resolution : null,
    }, { refreshInfo: true }));
    const aVol = el.querySelector("#sd-apply-vol"); if (aVol) aVol.addEventListener("click", () => runScreenDeviceAction(sc, "Apply sound", {
      command: "set_volume",
      sound_output: draft.sound_output,
      muted: draft.sound_output === "muted" || draft.muted,
      volume: (draft.sound_output === "muted" || draft.muted) ? 0 : draft.volume,
    }, { refreshInfo: true }));

    // Status tab
    const sr = el.querySelector("#sd-stat-refresh"); if (sr) sr.addEventListener("click", () => fetchScreenDeviceInfo(sc));
    const scClr = el.querySelector("#sd-stat-clear"); if (scClr) scClr.addEventListener("click", () => runScreenDeviceAction(sc, "Clear cache", { command: "clear_cache" }, { confirmOpts: { title: "Clear Cache?", message: `Clear cached media on ${sc.name} and restart agent?`, confirmLabel: "Clear Cache" }, refreshInfo: true }));

    // Advanced tab
    const pmRef = el.querySelector("#sd-pm-refresh"); if (pmRef) pmRef.addEventListener("click", () => fetchScreenDeviceInfo(sc));
    const runPm = async (label, path, bodyObj) => {
      state.screenConsoleText = `${label} on ${sc.name} (${sc.ip})…`; renderScreenDetail(el);
      try {
        const res = await api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(bodyObj) });
        state.screenConsoleText = res.output || "Done.";
        toast(`${label} succeeded`, "ok");
        await loadAll();
        fetchScreenDeviceInfo(sc);
      } catch (err) { state.screenConsoleText = `Error: ${err.message}`; toast(`${label} failed: ${err.message}`, "err"); renderScreenDetail(el); }
    };
    const pmIns = el.querySelector("#sd-pm-install"); if (pmIns) pmIns.addEventListener("click", async () => { if (await confirmModal({ title: "Install / Update OnDeck Agent?", message: `Runs non-destructively side-by-side on ${sc.name} (${sc.ip}).`, confirmLabel: "Install / Update" })) runPm("Install agent", `/api/screens/${encodeURIComponent(sc.id)}/install-agent`, { activate: false }); });
    const pmOn = el.querySelector("#sd-pm-ondeck"); if (pmOn) pmOn.addEventListener("click", async () => { if (await confirmModal({ title: "Switch to OnDeck?", message: `Switch ${sc.name} (${sc.ip}) from Yodeck to OnDeck? You can roll back anytime.`, confirmLabel: "Switch to OnDeck" })) runPm("Switch to OnDeck", `/api/screens/${encodeURIComponent(sc.id)}/switch-mode`, { mode: "ondeck" }); });
    const pmOff = el.querySelector("#sd-pm-yodeck"); if (pmOff) pmOff.addEventListener("click", async () => { if (await confirmModal({ title: "Roll Back to Yodeck?", message: `Switch ${sc.name} (${sc.ip}) back to Yodeck legacy mode?`, confirmLabel: "Roll Back" })) runPm("Roll back to Yodeck", `/api/screens/${encodeURIComponent(sc.id)}/switch-mode`, { mode: "yodeck" }); });
    const advRel = el.querySelector("#sd-adv-reload"); if (advRel) advRel.addEventListener("click", () => runScreenDeviceAction(sc, "Reload player", { command: "reload_player" }, { refreshInfo: true }));
    const advCch = el.querySelector("#sd-adv-cache"); if (advCch) advCch.addEventListener("click", () => runScreenDeviceAction(sc, "Clear cache", { command: "clear_cache" }, { confirmOpts: { title: "Clear Cache?", message: `Clear cached media on ${sc.name}?`, confirmLabel: "Clear Cache" }, refreshInfo: true }));
    const advReb = el.querySelector("#sd-adv-reboot"); if (advReb) advReb.addEventListener("click", () => runScreenDeviceAction(sc, "Reboot player", { command: "reboot" }, { confirmOpts: { title: `Reboot ${sc.name}?`, message: "The player will restart and reload automatically.", confirmLabel: "Reboot" } }));
    const advHk = el.querySelector("#sd-adv-trust-hk"); if (advHk) advHk.addEventListener("click", async () => {
      if (!(await confirmModal({ title: `Trust / Re-pin SSH host key for ${sc.name}?`, message: `Fetches the current SSH host key for ${sc.ip} and pins it into known_hosts. Only do this for a freshly imaged or replaced Pi.`, confirmLabel: "Pin Host Key" }))) return;
      runPm("Trust host key", `/api/screens/${encodeURIComponent(sc.id)}/trust-host-key`, {});
    });
    const wdCb = el.querySelector("#sd-wd-rb"); if (wdCb) wdCb.addEventListener("change", () => { draft.watchdog_allow_reboot = wdCb.checked; });
    const wdApply = el.querySelector("#sd-wd-apply"); if (wdApply) wdApply.addEventListener("click", () => runScreenDeviceAction(sc, "Update watchdog config", { command: "set_watchdog", watchdog_allow_reboot: draft.watchdog_allow_reboot, watchdog_reboot_after_fails: 15 }, { refreshInfo: false }));
    const advSht = el.querySelector("#sd-adv-shutdown"); if (advSht) advSht.addEventListener("click", () => runScreenDeviceAction(sc, "Shutdown player", { command: "shutdown" }, { confirmOpts: { title: `Shutdown ${sc.name}?`, message: "Shut down this player?", warning: "Someone must physically power-cycle it to bring it back online.", confirmLabel: "Shutdown", danger: true } }));
    const delBtn = el.querySelector("#sd-delete-btn"); if (delBtn) delBtn.addEventListener("click", () => deleteScreenWithConfirm(sc));
  }

  function openTakeoverModal(sc) {
    let ctype = "message";
    let cid = "";
    const draw = () => {
      openModal({
        title: `Takeover Screen — ${sc.name}`,
        bodyHtml: `
          <div class="muted" style="margin-bottom:12px;">Temporarily override scheduled content without triggering an emergency alert. Automatically reverts when time expires.</div>
          <div class="form-grid" style="grid-template-columns:1fr 1fr;margin-bottom:12px;">
            <div class="form-field"><label>Duration</label>
              <select class="select" id="tk-dur">
                <option value="15">15 minutes</option>
                <option value="30" selected>30 minutes</option>
                <option value="60">1 hour</option>
                <option value="120">2 hours</option>
                <option value="240">4 hours</option>
                <option value="480">8 hours</option>
              </select>
            </div>
            <div class="form-field"><label>Override With</label>
              <select class="select" id="tk-type">
                <option value="message" ${ctype === "message" ? "selected" : ""}>Quick Announcement Message</option>
                <option value="content" ${ctype === "content" ? "selected" : ""}>Layout / Playlist / Media</option>
                <option value="url" ${ctype === "url" ? "selected" : ""}>Web Page URL</option>
              </select>
            </div>
          </div>
          ${ctype === "message" ? `
            <div class="form-field"><label>Headline</label><input class="input" id="tk-title" placeholder="e.g. Private Event in Progress" /></div>
            <div class="form-field"><label>Body Message</label><textarea class="textarea" id="tk-body" placeholder="Optional details displayed below the headline..."></textarea></div>
            <div class="form-grid" style="grid-template-columns:1fr 1fr;">
              <div class="form-field"><label>Background</label><input type="color" class="input" id="tk-bg" value="#0f172a" style="height:36px;padding:2px;" /></div>
              <div class="form-field"><label>Text Color</label><input type="color" class="input" id="tk-fg" value="#ffffff" style="height:36px;padding:2px;" /></div>
            </div>
          ` : ctype === "url" ? `
            <div class="form-field"><label>Web Page URL</label><input class="input" id="tk-url" placeholder="https://..." /></div>
          ` : `
            <div class="form-field"><label>Content</label><div id="tk-picker"></div></div>
          `}
        `,
        footerHtml: `<button type="button" class="btn btn-gray" id="tk-cancel">Cancel</button><button type="button" class="btn btn-primary" id="tk-start">Start Takeover</button>`,
        onMount: (body, ft) => {
          body.querySelector("#tk-type").addEventListener("change", (e) => { ctype = e.target.value; draw(); });
          if (ctype === "content") {
            O.mountContentPicker(body.querySelector("#tk-picker"), {
              value: cid, allowEmpty: false, includeSchedules: false,
              placeholder: "Search layouts, playlists, media...",
              onChange: (v) => { cid = v; },
            });
          }
          ft.querySelector("#tk-cancel").addEventListener("click", closeModal);
          ft.querySelector("#tk-start").addEventListener("click", async () => {
            const payload = {
              target_type: "screen",
              target_id: sc.id,
              duration_minutes: parseInt(body.querySelector("#tk-dur").value, 10) || 30,
              content_type: ctype === "content" ? "show" : ctype,
            };
            if (ctype === "message") {
              payload.message_title = body.querySelector("#tk-title").value.trim();
              payload.message_body = body.querySelector("#tk-body").value.trim();
              payload.message_bg = body.querySelector("#tk-bg").value;
              payload.message_fg = body.querySelector("#tk-fg").value;
            } else if (ctype === "url") {
              payload.url = body.querySelector("#tk-url").value.trim();
            } else {
              if (!cid) return toast("Select a content item.", "err");
              payload.content_id = cid;
            }
            try {
              await api("/api/takeovers", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
              closeModal(); toast(`Takeover started on ${sc.name}`, "ok"); await loadAll();
            } catch (err) { toast(`Takeover failed: ${err.message}`, "err"); }
          });
        },
      });
    };
    draw();
  }

  // Player Mode Control Quick Modal (accessible from Profile menu & Dashboard)
  function openPlayerControlModal(screenIdOrIp = "") {
    if (!isMIS()) return;
    const withIp = state.screens.filter(s => Boolean(s.ip)).sort((a, b) => a.name.localeCompare(b.name));
    if (!withIp.length) { toast("No screens with IP addresses found.", "err"); return; }
    const targetRef = String(screenIdOrIp || "").trim();
    let selected = withIp.find(s => s.id === targetRef || s.ip === targetRef || String(s.yodeck_screen_id) === targetRef) || withIp[0];
    let busy = false, lastStatus = null;
    openModal({
      title: "Player Mode Control (Yodeck ↔ OnDeck)",
      size: "wide",
      bodyHtml: `
        <p class="muted" style="margin-top:0;">Switches players non-destructively via the configured SSH jump host. SSH, SNMP, and Wi-Fi stay online in both modes.</p>
        <div class="fleet-picker-row">
          <div class="form-field" style="flex:1;margin-bottom:0;"><label>Target Player</label>
            <select class="select" id="fc-screen-sel" style="width:100%;">${withIp.map(s => `<option value="${esc(s.id)}" ${s.id === selected.id ? "selected" : ""}>${esc(s.name)} — ${esc(s.ip)}</option>`).join("")}</select>
          </div>
          <button class="btn" id="fc-refresh-btn">Refresh</button>
        </div>
        <div class="fleet-status-card" id="fc-status-card"><div class="muted">Checking live status…</div></div>
        <div class="fleet-actions" style="margin-bottom:12px;">
          <button class="btn" id="fc-install-btn" disabled>Install Agent Side-by-Side</button>
          <button class="btn btn-primary" id="fc-ondeck-btn" disabled>Switch to OnDeck</button>
          <button class="btn" id="fc-yodeck-btn" disabled>Roll Back to Yodeck</button>
        </div>
        <pre class="fleet-console" id="fc-console">Waiting…</pre>
      `,
      footerHtml: `<button class="btn btn-gray" id="fc-close-btn">Close</button>`,
      onMount: (body, ft) => {
        const sel = body.querySelector("#fc-screen-sel"), rf = body.querySelector("#fc-refresh-btn"), card = body.querySelector("#fc-status-card");
        const bIns = body.querySelector("#fc-install-btn"), bOn = body.querySelector("#fc-ondeck-btn"), bOff = body.querySelector("#fc-yodeck-btn"), con = body.querySelector("#fc-console");
        const sync = () => {
          rf.disabled = busy; sel.disabled = busy;
          const ok = !busy && lastStatus && lastStatus.ok;
          bIns.disabled = busy || !lastStatus;
          bOn.disabled = !ok || !lastStatus.installed || lastStatus.mode === "ondeck";
          bOff.disabled = !ok || !lastStatus.installed || lastStatus.mode === "yodeck";
        };
        const draw = (st) => {
          if (!st) { card.innerHTML = `<div class="muted">Checking…</div>`; return; }
          if (!st.ok) { card.innerHTML = `<span class="pill pill-red">UNREACHABLE</span> <span class="muted">${esc(selected.ip)}</span>`; return; }
          card.innerHTML = `<div class="fleet-status-head"><span class="pill ${st.mode === "ondeck" ? "pill-blue" : "pill-orange"}">MODE: ${esc((st.mode || "").toUpperCase())}</span><span class="pill ${st.installed ? "pill-green" : "pill-gray"}">${st.installed ? "Agent Installed" : "Not Installed"}</span><span class="muted">via <code>${esc(st.auth)}</code></span></div>`;
        };
        const check = async () => {
          busy = true; lastStatus = null; draw(null); sync();
          try { const st = await api(`/api/screens/${encodeURIComponent(selected.id)}/player-status`); lastStatus = st; draw(st); con.textContent = st.output || "OK"; }
          catch (err) { lastStatus = { ok: false }; draw(lastStatus); con.textContent = err.message; }
          finally { busy = false; sync(); }
        };
        const act = async (label, path, bodyObj) => {
          busy = true; con.textContent = `${label}…`; sync();
          try { const res = await api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(bodyObj) }); lastStatus = res; draw(res); con.textContent = res.output || "Done"; toast(`${label} succeeded`, "ok"); await loadAll(); }
          catch (err) { con.textContent = err.message; toast(err.message, "err"); }
          finally { busy = false; sync(); }
        };
        sel.addEventListener("change", () => { selected = withIp.find(s => s.id === sel.value) || selected; check(); });
        rf.addEventListener("click", check);
        bIns.addEventListener("click", () => act("Install agent", `/api/screens/${encodeURIComponent(selected.id)}/install-agent`, { activate: false }));
        bOn.addEventListener("click", () => act("Switch to OnDeck", `/api/screens/${encodeURIComponent(selected.id)}/switch-mode`, { mode: "ondeck" }));
        bOff.addEventListener("click", () => act("Roll back to Yodeck", `/api/screens/${encodeURIComponent(selected.id)}/switch-mode`, { mode: "yodeck" }));
        ft.querySelector("#fc-close-btn").addEventListener("click", closeModal);
        check();
      },
    });
  }

  // Windows SD Card Provisioning Bundle Wizard
  async function openProvisionModal(existingScreenId = "") {
    if (!isMIS()) return;
    let defaults = state.provisionDefaults || { server_url: window.location.origin, default_ssid: "", has_default_wifi_psk: false, default_admin_user: "ondeck", jump_host: "" };
    try { defaults = await api("/api/provision/defaults"); state.provisionDefaults = defaults; } catch {}
    const defSsid = defaults.default_ssid || "";
    const sortedScreens = state.screens.slice().sort((a, b) => a.name.localeCompare(b.name));
    const slugify = (s) => {
      let r = String(s || "").toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-+|-+$/g, "").replace(/-{2,}/g, "-");
      if (!r) return "ondeck-player";
      return (r.startsWith("ondeck-") ? r : `ondeck-${r}`).slice(0, 32).replace(/-+$/, "") || "ondeck-player";
    };
    openModal({
      title: "Add Screen — Windows SD Card Provisioner",
      size: "wide",
      bodyHtml: `
        <p class="muted" style="margin-top:0;">Generates a zero-touch Windows 10/11 SD card flasher ZIP (Pi 4B/5, DHCP, Sound OFF by default, admin SSH key + SNMP, tear-free Wayland kiosk, auto-updating OnDeck agent).</p>
        <div class="segmented" style="margin-bottom:14px;">
          <button type="button" id="pv-mode-new" class="${existingScreenId ? "" : "active"}">Create New Screen</button>
          <button type="button" id="pv-mode-exist" class="${existingScreenId ? "active" : ""}">Re-Provision Existing</button>
        </div>
        <div id="pv-new-wrap" class="${existingScreenId ? "hidden" : ""}">
          <div class="form-grid">
            <div class="form-field"><label>Screen Name*</label><input class="input" id="pv-name" placeholder="e.g. Lobby East 1" /></div>
            <div class="form-field"><label>Default Content</label>
              <select class="select" id="pv-show">${O.contentSelectOptionsHtml("", { allowEmpty: true })}</select>
            </div>
          </div>
          <div class="form-field"><label>Screen Groups</label><div class="day-checks">${state.groups.map(g => `<label class="day-check"><input type="checkbox" class="pv-grp" value="${esc(g.key)}" /> ${esc(g.name)}</label>`).join("")}</div></div>
        </div>
        <div id="pv-exist-wrap" class="${existingScreenId ? "" : "hidden"}">
          <div class="form-field"><label>Select Screen</label>
            <select class="select" id="pv-screen-sel" style="width:100%;">${sortedScreens.map(s => `<option value="${esc(s.id)}" ${s.id === existingScreenId ? "selected" : ""}>${esc(s.name)}${s.ip ? ` — ${esc(s.ip)}` : ""}</option>`).join("")}</select>
          </div>
        </div>
        <div class="form-grid">
          <div class="form-field"><label>Hostname</label><input class="input" id="pv-host" placeholder="ondeck-lobby-east-1" /></div>
          <div class="form-field"><label>Orientation</label>
            <select class="select" id="pv-rot">${ORIENT_OPTIONS.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select>
          </div>
        </div>
        <div class="form-grid">
          <div class="form-field"><label>Network Mode (DHCP)</label>
            <select class="select" id="pv-net"><option value="ethernet">Ethernet (DHCP — Recommended)</option><option value="wifi">Wi-Fi (DHCP — 5 GHz Preferred)</option></select>
          </div>
          <div class="form-field"><label>Resolution</label>
            <select class="select" id="pv-res">${STD_RESOLUTIONS.filter(x => x[0].includes("x")).map(([v, l]) => `<option value="${v}" ${v === "1920x1080" ? "selected" : ""}>${l}</option>`).join("")}</select>
          </div>
        </div>
        <div id="pv-wifi-wrap" class="hidden fleet-status-card">
          <div class="form-grid">
            <div class="form-field" style="margin-bottom:0;"><label>Wi-Fi SSID</label><input class="input" id="pv-ssid" value="${esc(defSsid)}" placeholder="e.g. SignageWiFi" /></div>
            <div class="form-field" style="margin-bottom:0;"><label>Wi-Fi Password (PSK)</label>
              ${defaults.has_default_wifi_psk ? `<label class="day-check" style="margin-bottom:6px;"><input type="checkbox" id="pv-def-psk" checked /> Use stored ${defSsid ? esc(defSsid) : "default"} PSK</label>` : ""}
              <input type="password" class="input ${defaults.has_default_wifi_psk ? "hidden" : ""}" id="pv-psk" placeholder="Enter Wi-Fi PSK" />
            </div>
          </div>
        </div>
        <details><summary class="muted" style="cursor:pointer;">Advanced (Fallback Local Account, SNMP Location)</summary>
          <div class="form-grid" style="margin-top:10px;">
            <div class="form-field"><label>Local Admin User</label><input class="input" id="pv-user" value="${esc(defaults.default_admin_user || "ondeck")}" /></div>
            <div class="form-field"><label>Fallback Password (optional)</label><input type="password" class="input" id="pv-pw" placeholder="Leave blank for SSH key only" /></div>
          </div>
          <div class="form-field"><label>SNMP sysLocation (optional)</label><input class="input" id="pv-loc" placeholder="Defaults to screen name" /></div>
        </details>
      `,
      footerHtml: `<button class="btn btn-gray" id="pv-cancel">Cancel</button><button class="btn btn-primary" id="pv-download">Generate &amp; Download (.zip)</button>`,
      onMount: (body, ft) => {
        let createNew = !existingScreenId, hostEdited = false;
        const bNew = body.querySelector("#pv-mode-new"), bEx = body.querySelector("#pv-mode-exist"), nW = body.querySelector("#pv-new-wrap"), eW = body.querySelector("#pv-exist-wrap");
        const nameInp = body.querySelector("#pv-name"), scrSel = body.querySelector("#pv-screen-sel"), hostInp = body.querySelector("#pv-host");
        const rotSel = body.querySelector("#pv-rot"), resSel = body.querySelector("#pv-res"), netSel = body.querySelector("#pv-net"), wW = body.querySelector("#pv-wifi-wrap");
        const defPsk = body.querySelector("#pv-def-psk"), pskInp = body.querySelector("#pv-psk"), dlBtn = ft.querySelector("#pv-download");
        const syncHost = () => {
          if (hostEdited) return;
          if (createNew) hostInp.value = nameInp.value.trim() ? slugify(nameInp.value.trim()) : "";
          else { const sc = state.screens.find(s => s.id === scrSel.value); if (sc) hostInp.value = slugify(sc.name); }
        };
        bNew.addEventListener("click", () => { createNew = true; bNew.classList.add("active"); bEx.classList.remove("active"); nW.classList.remove("hidden"); eW.classList.add("hidden"); syncHost(); });
        bEx.addEventListener("click", () => { createNew = false; bEx.classList.add("active"); bNew.classList.remove("active"); eW.classList.remove("hidden"); nW.classList.add("hidden"); syncHost(); });
        nameInp.addEventListener("input", syncHost); scrSel.addEventListener("change", syncHost);
        hostInp.addEventListener("input", () => { hostEdited = Boolean(hostInp.value.trim()); });
        rotSel.addEventListener("change", () => {
          const isP = rotSel.value === "left" || rotSel.value === "right";
          if (isP && resSel.value === "1920x1080") resSel.value = "1080x1920";
          else if (!isP && resSel.value === "1080x1920") resSel.value = "1920x1080";
        });
        netSel.addEventListener("change", () => wW.classList.toggle("hidden", netSel.value !== "wifi"));
        if (defPsk) defPsk.addEventListener("change", () => pskInp.classList.toggle("hidden", defPsk.checked));
        if (!createNew) syncHost();
        ft.querySelector("#pv-cancel").addEventListener("click", closeModal);
        dlBtn.addEventListener("click", async () => {
          const rot = rotSel.value;
          const payload = {
            create_screen: createNew,
            screen_id: createNew ? null : scrSel.value,
            name: createNew ? nameInp.value.trim() : "",
            default_show_id: createNew ? (body.querySelector("#pv-show").value || null) : null,
            groups: createNew ? Array.from(body.querySelectorAll(".pv-grp:checked")).map(cb => cb.value) : [],
            hostname: hostInp.value.trim() || null,
            orientation: (rot === "left" || rot === "right") ? "portrait" : "landscape",
            rotation: rot,
            resolution: resSel.value,
            network_mode: netSel.value,
            wifi_ssid: body.querySelector("#pv-ssid").value.trim() || defSsid,
            use_default_wifi_psk: defPsk ? defPsk.checked : false,
            wifi_psk: pskInp.value || null,
            admin_user: body.querySelector("#pv-user").value.trim() || "ondeck",
            admin_password: body.querySelector("#pv-pw").value || null,
            snmp_location: body.querySelector("#pv-loc").value.trim() || null,
          };
          if (createNew && !payload.name) { toast("Enter a Screen Name first.", "err"); return; }
          dlBtn.disabled = true; dlBtn.textContent = "Generating…";
          try {
            const res = await fetch("/api/provision/bundle", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
            if (!res.ok) {
              const rawErr = await res.text();
              let m = `HTTP ${res.status}`;
              try { m = JSON.parse(rawErr).detail || m; } catch { if (rawErr.trim()) m = rawErr.trim(); }
              throw new Error(m);
            }
            const blob = await res.blob();
            const m = (res.headers.get("content-disposition") || "").match(/filename="?([^"]+)"?/i);
            const fname = m ? m[1] : "OnDeck-Provision.zip";
            downloadBlob(fname, blob, "application/zip");
            closeModal();
            toast(`Downloaded ${fname}`, "ok");
            await loadAll();
          } catch (err) { toast(`Provision failed: ${err.message}`, "err"); }
          finally { dlBtn.disabled = false; dlBtn.textContent = "Generate & Download (.zip)"; }
        });
      },
    });
  }

  function openRegisterScreenModal() {
    if (!isMIS()) return;
    openModal({
      title: "Register Existing Screen by IP",
      size: "sm",
      bodyHtml: `
        <div class="form-field"><label>Screen Name*</label><input class="input" id="rs-name" placeholder="e.g. North Bar TV" /></div>
        <div class="form-field"><label>IP Address (optional)</label><input class="input" id="rs-ip" placeholder="e.g. 192.0.2.50" /></div>
        <div class="form-field"><label>Orientation</label><select class="select" id="rs-orient"><option value="landscape">Landscape (1920x1080)</option><option value="portrait">Portrait (1080x1920)</option></select></div>
        <div class="form-field"><label>Default Content</label><select class="select" id="rs-show">${O.contentSelectOptionsHtml("", { allowEmpty: true })}</select></div>
      `,
      footerHtml: `<button class="btn btn-gray" id="rs-cancel">Cancel</button><button class="btn btn-primary" id="rs-ok">Register Screen</button>`,
      onMount: (body, ft) => {
        ft.querySelector("#rs-cancel").addEventListener("click", closeModal);
        ft.querySelector("#rs-ok").addEventListener("click", async () => {
          const name = body.querySelector("#rs-name").value.trim();
          if (!name) return toast("Screen name is required.", "err");
          const orient = body.querySelector("#rs-orient").value;
          try {
            const sc = await api("/api/screens", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                name,
                ip: body.querySelector("#rs-ip").value.trim() || null,
                orientation: orient,
                resolution: orient === "portrait" ? "1080x1920" : "1920x1080",
                default_show_id: body.querySelector("#rs-show").value || null,
              }),
            });
            closeModal(); toast(`Registered "${sc.name}"`, "ok"); await loadAll();
            navigate("screens", { selectedScreenId: sc.id });
          } catch (err) { toast(err.message, "err"); }
        });
      },
    });
  }

  O.views.renderScreens = renderScreens;
  O.openPlayerControlModal = openPlayerControlModal;
  O.openProvisionModal = openProvisionModal;
  O.openRegisterScreenModal = openRegisterScreenModal;
  O.wireMenuToggles = wireMenuToggles;
})();

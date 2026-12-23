/* OnDeck — Yodeck-Faithful Schedules (Overview + 24h Calendar + Events Sidebar) & Emergency Alerts Wizard */
(() => {
  "use strict";
  const O = window.OnDeck;
  const { state, esc, fmtHMS, isMIS, navigate, toast, api, openModal, closeModal, confirmModal, closeAllActionMenus, loadAll } = O;
  function tzLabel() { return (state.health && state.health.timezone) || "Local"; }
  const DAY_NAMES = O.DAY_NAMES || ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const DAY_LETTERS = O.DAY_LETTERS || ["M", "T", "W", "T", "F", "S", "S"];
  const PALETTE = ["#f26f26", "#2563eb", "#0d9488", "#7c3aed", "#db2777", "#ca8a04", "#059669", "#4f46e5"];

  function colorForRule(r) {
    const str = String(r.show_id || r.name || "");
    let h = 0;
    for (let i = 0; i < str.length; i++) h = ((h << 5) - h + str.charCodeAt(i)) | 0;
    return PALETTE[Math.abs(h) % PALETTE.length];
  }
  function mondayOf(d) {
    const x = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    const day = (x.getDay() + 6) % 7;
    x.setDate(x.getDate() - day);
    return x;
  }
  function fmtDateShort(d) {
    return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
  }
  function isoDate(d) {
    const pad = n => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  }
  function isSameDay(a, b) {
    return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
  }

  // -------------------------------------------------------------------------
  // SCHEDULES — Overview List & 2-Column Editor
  // -------------------------------------------------------------------------
  function openNamedScheduleModal(existing = null) {
    const isEdit = Boolean(existing);
    let fillerId = existing ? (existing.filler_show_id || "") : "";
    openModal({
      title: isEdit ? `Edit Schedule — ${existing.name}` : "New Named Schedule",
      bodyHtml: `
        <div class="form-field"><label>Schedule Name*</label><input class="input" id="ns-name" value="${esc(existing ? existing.name : "")}" placeholder="e.g. Lower Elevator" /></div>
        <div class="form-field"><label>Filler (Default) Content</label><div id="ns-filler-picker"></div></div>
      `,
      footerHtml: `<button type="button" class="btn btn-gray" id="ns-cancel">Cancel</button><button type="button" class="btn btn-primary" id="ns-save">${isEdit ? "Save" : "Create Schedule"}</button>`,
      onMount: (body, ft) => {
        O.mountContentPicker(body.querySelector("#ns-filler-picker"), {
          value: fillerId, allowEmpty: true, emptyLabel: "(None / Idle)", includeSchedules: false,
          placeholder: "Search layouts, playlists, media...",
          onChange: (v) => { fillerId = v; },
        });
        ft.querySelector("#ns-cancel").addEventListener("click", closeModal);
        ft.querySelector("#ns-save").addEventListener("click", async () => {
          const name = body.querySelector("#ns-name").value.trim();
          if (!name) return toast("Schedule name is required.", "err");
          try {
            if (isEdit) {
              await api(`/api/named-schedules/${encodeURIComponent(existing.id)}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, filler_show_id: fillerId || null }) });
              closeModal(); toast(`Updated "${name}"`, "ok"); await loadAll();
            } else {
              const created = await api("/api/named-schedules", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, filler_show_id: fillerId || null }) });
              closeModal(); toast(`Created "${name}"`, "ok"); await loadAll();
              navigate("schedules", { scheduleNamedId: created.id });
            }
          } catch (err) { toast(err.message, "err"); }
        });
      },
    });
  }

  function renderSchedules() {
    const el = document.getElementById("view-schedules");
    if (state.scheduleNamedId || state.scheduleScreenId) { renderScheduleEditor(el); return; }

    const q = state.schedSearch.trim().toLowerCase();
    const namedList = (state.namedSchedules || [])
      .filter(ns => !q || ns.name.toLowerCase().includes(q) || (ns.filler_show_name || "").toLowerCase().includes(q));
    const scoped = O.screensInActiveGroup()
      .filter(s => !q || s.name.toLowerCase().includes(q) || (s.active_show_name || "").toLowerCase().includes(q))
      .slice()
      .sort((a, b) => (b.schedule_rule_count || 0) - (a.schedule_rule_count || 0) || a.name.localeCompare(b.name));

    el.innerHTML = `
      <div class="toolbar">
        <div class="toolbar-left">
          <div class="search-wrap"><input type="search" class="input" id="sch-ov-search" placeholder="Search schedules / screens..." value="${esc(state.schedSearch)}" style="width:260px;" />${O.searchIconSvg()}</div>
        </div>
        <div class="toolbar-right">
          <button type="button" class="btn btn-primary" id="sch-new-named-btn">+ Add Schedule</button>
          <button type="button" class="btn btn-icon" id="sch-ov-refresh" title="Refresh">&#8635;</button>
        </div>
      </div>

      <div class="list-meta-bar">
        <div><div class="list-meta-title">Reusable Schedules</div><div class="list-meta-sub">${namedList.length} schedule(s) — assignable under Screen Content</div></div>
      </div>
      <div class="yd-table-wrap" style="margin-bottom:22px;">
        <table class="yd-table">
          <thead><tr><th>Name</th><th>Events</th><th>Filler Content</th><th>Assigned Screens</th><th style="width:52px;text-align:right;">Actions</th></tr></thead>
          <tbody>
            ${namedList.length ? namedList.map(ns => `
              <tr>
                <td><button type="button" class="name-link" data-open-named="${esc(ns.id)}">${esc(ns.name)}</button><div class="muted"><code>${esc(ns.id)}</code></div></td>
                <td>${ns.rule_count ? `<span class="pill pill-orange">${ns.rule_count} rule(s)</span>` : `<span class="muted">0 rules</span>`}</td>
                <td>${ns.filler_show_name ? esc(ns.filler_show_name) : `<span class="muted">None (Idle)</span>`}</td>
                <td>${ns.screen_count ? `<span class="pill pill-blue">${ns.screen_count} screen(s)</span>` : `<span class="muted">Unassigned</span>`}</td>
                <td style="text-align:right;"><div class="action-menu-wrap"><button type="button" class="btn-icon-dots" data-menu-toggle>&#8942;</button><div class="action-menu-dropdown hidden">
                  <button type="button" class="action-menu-item" data-nsact="edit" data-nsid="${esc(ns.id)}">Edit Calendar</button>
                  <button type="button" class="action-menu-item" data-nsact="meta" data-nsid="${esc(ns.id)}">Rename / Filler</button>
                  <div class="action-menu-divider"></div>
                  <button type="button" class="action-menu-item danger" data-nsact="delete" data-nsid="${esc(ns.id)}">Delete</button>
                </div></div></td>
              </tr>`).join("") : `<tr><td colspan="5" class="muted" style="text-align:center;padding:18px;">No reusable schedules yet. Click <strong>+ Add Schedule</strong> to create one.</td></tr>`}
          </tbody>
        </table>
      </div>

      <div class="list-meta-bar">
        <div><div class="list-meta-title">Per-Screen Schedules</div><div class="list-meta-sub">${scoped.length} screen(s)</div></div>
      </div>
      <div class="yd-table-wrap">
        <table class="yd-table">
          <thead><tr><th>Screen</th><th>Rules</th><th>Screen Content (Default)</th><th>Active Now</th><th style="width:52px;text-align:right;">Actions</th></tr></thead>
          <tbody>
            ${scoped.map(s => `
              <tr>
                <td><button type="button" class="name-link" data-open-sched="${esc(s.id)}">${esc(s.name)}</button><div class="muted">${(s.groups || []).map(esc).join(", ") || "All"}</div></td>
                <td>${s.schedule_rule_count ? `<span class="pill pill-orange">${s.schedule_rule_count} rule(s)</span>` : `<span class="muted">0 rules</span>`}</td>
                <td>${s.default_show_name ? `${s.default_content_type === "schedule" ? `<span class="pill pill-blue" style="margin-right:4px;">Schedule</span>` : ""}${esc(s.default_show_name)}` : `<span class="muted">None (Idle)</span>`}</td>
                <td>${s.active_show_name ? `<span class="orange-link">${esc(s.active_show_name)}</span>` : `<span class="muted">Idle</span>`}</td>
                <td style="text-align:right;"><div class="action-menu-wrap"><button type="button" class="btn-icon-dots" data-menu-toggle>&#8942;</button><div class="action-menu-dropdown hidden">
                  <button type="button" class="action-menu-item" data-sact="edit" data-sid="${esc(s.id)}">Edit Calendar</button>
                  <button type="button" class="action-menu-item" data-sact="preview" data-sid="${esc(s.id)}">Preview at Time</button>
                </div></div></td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>
    `;

    O.wireMenuToggles && O.wireMenuToggles(el);
    el.querySelector("#sch-ov-search").addEventListener("input", (e) => {
      const pos = e.target.selectionStart;
      state.schedSearch = e.target.value; renderSchedules();
      const n = el.querySelector("#sch-ov-search"); n.focus();
      if (pos !== null) n.setSelectionRange(pos, pos);
    });
    el.querySelector("#sch-ov-refresh").addEventListener("click", () => loadAll());
    el.querySelector("#sch-new-named-btn").addEventListener("click", () => openNamedScheduleModal(null));
    el.querySelectorAll("[data-open-named]").forEach(b => b.addEventListener("click", () => navigate("schedules", { scheduleNamedId: b.dataset.openNamed })));
    el.querySelectorAll("[data-nsact]").forEach(b => b.addEventListener("click", async () => {
      closeAllActionMenus();
      const ns = (state.namedSchedules || []).find(x => x.id === b.dataset.nsid);
      if (!ns) return;
      if (b.dataset.nsact === "edit") navigate("schedules", { scheduleNamedId: ns.id });
      else if (b.dataset.nsact === "meta") openNamedScheduleModal(ns);
      else if (b.dataset.nsact === "delete") {
        if (!(await confirmModal({ title: `Delete "${ns.name}"?`, message: `This removes ${ns.rule_count || 0} rule(s) and clears Screen Content on ${ns.screen_count || 0} assigned screen(s).`, confirmLabel: "Delete Schedule", danger: true }))) return;
        try { await api(`/api/named-schedules/${encodeURIComponent(ns.id)}`, { method: "DELETE" }); toast(`Deleted "${ns.name}"`, "ok"); await loadAll(); }
        catch (err) { toast(err.message, "err"); }
      }
    }));
    el.querySelectorAll("[data-open-sched]").forEach(b => b.addEventListener("click", () => navigate("schedules", { scheduleScreenId: b.dataset.openSched })));
    el.querySelectorAll("[data-sact]").forEach(b => b.addEventListener("click", () => {
      closeAllActionMenus();
      if (b.dataset.sact === "edit") navigate("schedules", { scheduleScreenId: b.dataset.sid });
      else O.openPreviewModal(b.dataset.sid);
    }));
  }

  function renderScheduleEditor(el) {
    const isNamed = Boolean(state.scheduleNamedId);
    const ns = isNamed ? (state.namedSchedules || []).find(s => s.id === state.scheduleNamedId) : null;
    const sc = !isNamed ? state.screens.find(s => s.id === state.scheduleScreenId) : null;
    if (isNamed && !ns) { state.scheduleNamedId = null; renderSchedules(); return; }
    if (!isNamed && !sc) { state.scheduleScreenId = null; renderSchedules(); return; }
    const sid = isNamed ? ns.id : sc.id;
    const titleName = isNamed ? ns.name : sc.name;
    const fillerId = isNamed ? ns.filler_show_id : sc.default_show_id;
    const fillerName = isNamed ? ns.filler_show_name : sc.default_show_name;
    const rules = state.schedules
      .filter(r => isNamed ? r.schedule_id === ns.id : (r.screen_id === sc.id && !r.schedule_id))
      .slice()
      .sort((a, b) => (b.priority || 0) - (a.priority || 0) || a.id - b.id);
    const anchor = state.schedAnchorDate || new Date();
    const today = new Date();
    const mon = mondayOf(anchor);
    const pxPerHr = 40;

    function eventsForDate(dateObj) {
      const dayIdx = (dateObj.getDay() + 6) % 7;
      const prevDayIdx = (dayIdx + 6) % 7;
      const dIso = isoDate(dateObj);
      const prevDate = new Date(dateObj);
      prevDate.setDate(dateObj.getDate() - 1);
      const prevIso = isoDate(prevDate);
      const out = [];
      rules.forEach(r => {
        if (r.rule_type === "weekly") {
          const days = r.days_of_week || [];
          const skipSet = new Set(r.skip_dates || []);
          const [sh, sm] = (r.start_time || "08:00").split(":").map(Number);
          const [eh, em] = (r.end_time || "12:00").split(":").map(Number);
          const sHr = sh + sm / 60;
          const eHr = eh + em / 60;
          if (sHr <= eHr) {
            if (days.includes(dayIdx) && !skipSet.has(dIso)) {
              out.push({ r, sHr, eHr, label: `${r.start_time}–${r.end_time}`, occDate: dIso });
            }
          } else {
            // Overnight window: split across midnight
            if (days.includes(dayIdx) && !skipSet.has(dIso)) {
              out.push({ r, sHr, eHr: 24, label: `${r.start_time}–24:00 (cont.)`, occDate: dIso });
            }
            if (days.includes(prevDayIdx) && !skipSet.has(prevIso)) {
              out.push({ r, sHr: 0, eHr, label: `00:00–${r.end_time} (prev.)`, occDate: prevIso });
            }
          }
        } else if (r.rule_type === "once" && r.start_at && r.end_at) {
          const sDate = r.start_at.slice(0, 10), eDate = r.end_at.slice(0, 10);
          if (dIso >= sDate && dIso <= eDate) {
            const st = dIso === sDate ? r.start_at.slice(11, 16) : "00:00";
            const en = dIso === eDate ? r.end_at.slice(11, 16) : "23:59";
            const [sh, sm] = st.split(":").map(Number);
            const [eh, em] = en.split(":").map(Number);
            out.push({ r, sHr: sh + sm / 60, eHr: eh + em / 60, label: `ONCE ${st}–${en}`, occDate: dIso });
          }
        }
      });
      return out;
    }

    let calTitle = "";
    let calHtml = "";
    if (state.schedViewMode === "month") {
      calTitle = anchor.toLocaleDateString("en-US", { month: "long", year: "numeric" });
      const first = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
      const start = mondayOf(first);
      const cells = [];
      for (let i = 0; i < 42; i++) {
        const d = new Date(start); d.setDate(start.getDate() + i);
        const evs = eventsForDate(d);
        cells.push(`
          <div class="month-cell ${d.getMonth() !== anchor.getMonth() ? "other-month" : ""} ${isSameDay(d, today) ? "is-today" : ""}" data-slot-date="${isoDate(d)}" data-slot-day="${(d.getDay() + 6) % 7}">
            <div style="font-size:11.5px;font-weight:600;color:var(--muted);">${d.getDate()}</div>
            ${evs.slice(0, 3).map(e => `<div class="month-ev-pill" style="background:${colorForRule(e.r)};opacity:${e.r.enabled ? 1 : 0.45};" data-edit-rule="${e.r.id}" data-occ-date="${esc(e.occDate || "")}">${esc(e.r.name)}</div>`).join("")}
            ${evs.length > 3 ? `<div class="muted" style="font-size:10px;">+${evs.length - 3} more</div>` : ""}
          </div>`);
      }
      calHtml = `<div class="calendar-header" style="grid-template-columns:repeat(7,1fr);">${DAY_NAMES.map(d => `<div>${d}</div>`).join("")}</div><div class="month-grid">${cells.join("")}</div>`;
    } else {
      const days = state.schedViewMode === "day" ? [anchor] : Array.from({ length: 7 }, (_, i) => { const d = new Date(mon); d.setDate(mon.getDate() + i); return d; });
      calTitle = state.schedViewMode === "day" ? anchor.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", year: "numeric" }) : `${fmtDateShort(days[0])} – ${fmtDateShort(days[6])}, ${days[6].getFullYear()}`;
      const hourLabels = Array.from({ length: 24 }, (_, h) => `<div class="cal-hour-label">${h === 0 ? "12 AM" : h === 12 ? "12 PM" : h > 12 ? `${h - 12} PM` : `${h} AM`}</div>`).join("");
      const nowHr = today.getHours() + today.getMinutes() / 60;
      const dayCols = days.map(d => {
        const evs = eventsForDate(d).sort((a, b) => a.sHr - b.sHr);
        const lanes = evs.map((e, idx) => {
          const overlaps = evs.filter(x => x.sHr < e.eHr && x.eHr > e.sHr);
          const pos = Math.max(0, overlaps.indexOf(e));
          const wPct = 100 / Math.max(1, overlaps.length);
          const top = Math.max(0, e.sHr * pxPerHr);
          const h = Math.max(22, (e.eHr - e.sHr) * pxPerHr);
          return `<div class="cal-event ${e.r.rule_type === "once" ? "is-once" : ""} ${e.r.enabled ? "" : "is-disabled"}" style="top:${top}px;height:${h}px;left:calc(${pos * wPct}% + 2px);width:calc(${wPct}% - 4px);background:${colorForRule(e.r)};" data-edit-rule="${e.r.id}" data-occ-date="${esc(e.occDate || "")}"><div style="font-weight:700;">${e.r.rule_type === "once" ? "★ " : ""}${esc(e.r.name)}</div><div style="font-size:9.5px;opacity:0.9;">${esc(e.label)}</div></div>`;
        }).join("");
        const nowLine = isSameDay(d, today) ? `<div class="cal-now-line" style="top:${nowHr * pxPerHr}px;"></div>` : "";
        return `<div class="cal-day-col ${isSameDay(d, today) ? "is-today" : ""}" data-slot-date="${isoDate(d)}" data-slot-day="${(d.getDay() + 6) % 7}">${nowLine}${lanes}</div>`;
      }).join("");
      calHtml = `
        <div class="calendar-header ${state.schedViewMode === "day" ? "day-mode" : ""}">
          <div>${esc(tzLabel().split("/").pop().replace(/_/g, " "))}</div>
          ${days.map(d => `<div class="${isSameDay(d, today) ? "is-today" : ""}">${DAY_NAMES[(d.getDay() + 6) % 7]} ${d.getDate()}</div>`).join("")}
        </div>
        <div class="calendar-scroll" id="cal-scroll-area">
          <div class="calendar-body ${state.schedViewMode === "day" ? "day-mode" : ""}">
            <div class="cal-hours">${hourLabels}</div>
            ${dayCols}
          </div>
        </div>`;
    }

    el.innerHTML = `
      <div class="detail-header">
        <div>
          <button type="button" class="detail-back" id="sch-back">&larr; All Schedules</button>
          <h2 class="detail-title">${esc(titleName)}${isNamed ? ` <span class="pill pill-blue" style="vertical-align:middle;font-size:11px;margin-left:6px;">Reusable Schedule</span>` : ""}</h2>
          ${isNamed ? `<div class="muted" style="font-size:12px;margin-top:2px;">Assigned to ${ns.screen_count || 0} screen(s)${ns.assigned_screen_names && ns.assigned_screen_names.length ? `: ${ns.assigned_screen_names.map(esc).join(", ")}` : ""}</div>` : ""}
        </div>
        <div style="display:flex;gap:8px;">
          ${isNamed ? `<button type="button" class="btn" id="sch-edit-meta-btn">Rename / Settings</button>` : `<button type="button" class="btn" id="sch-preview-btn">Preview at Time</button><button type="button" class="btn btn-primary" id="sch-push-btn">Push to Screen</button>`}
        </div>
      </div>

      <div class="card" style="padding:10px 14px;margin-bottom:12px;display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
        <strong style="font-size:12.5px;">What's Playing When?</strong>
        <input type="date" class="input" id="sch-sim-date" value="${esc(isoDate(anchor))}" style="max-width:155px;padding:4px 8px;" />
        <input type="time" class="input" id="sch-sim-time" value="12:30" style="max-width:115px;padding:4px 8px;" />
        <button type="button" class="btn btn-sm btn-primary" id="sch-sim-run">Simulate</button>
        <div id="sch-sim-out" style="flex:1;min-width:220px;font-size:12px;"></div>
      </div>

      <div class="sched-layout">
        <div>
          <div class="toolbar" style="margin-bottom:10px;">
            <div class="toolbar-left">
              <button type="button" class="btn btn-dark btn-sm" id="sch-add-btn" title="Add Event">+ Add Event</button>
              <button type="button" class="btn btn-sm" id="sch-today">Today</button>
              <button type="button" class="btn btn-sm" id="sch-prev">&lt;</button>
              <button type="button" class="btn btn-sm" id="sch-next">&gt;</button>
              <strong style="margin-left:6px;font-size:14.5px;">${esc(calTitle)}</strong>
            </div>
            <div class="segmented">
              ${["month", "week", "day"].map(m => `<button type="button" data-sv="${m}" class="${state.schedViewMode === m ? "active" : ""}">${m[0].toUpperCase() + m.slice(1)}</button>`).join("")}
            </div>
          </div>
          <div class="calendar-wrap">${calHtml}</div>
        </div>

        <div class="card" style="padding:14px;">
          <h3 class="card-title" style="margin-bottom:8px;"><span>Events List (${rules.length})</span></h3>
          <div class="muted" style="margin-bottom:10px;font-size:11.5px;">Drag to reorder priority during overlaps (top wins).</div>
          <div id="sch-ev-list" style="max-height:420px;overflow-y:auto;">
            ${rules.length ? rules.map((r, i) => `
              <div class="events-sidebar-item" draggable="true" data-pri-idx="${i}" data-rid="${r.id}">
                <span style="width:10px;height:10px;border-radius:50%;background:${colorForRule(r)};flex-shrink:0;"></span>
                <div style="flex:1;min-width:0;cursor:pointer;" data-edit-rule="${r.id}">
                  <div style="font-weight:600;font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;opacity:${r.enabled ? 1 : 0.5};">${esc(r.name)}</div>
                  <div class="muted" style="font-size:10.5px;">${r.rule_type === "once" ? `Once ${(r.start_at || "").slice(0, 10)}` : `${r.start_time}–${r.end_time}`} &middot; p${r.priority}${r.skip_dates && r.skip_dates.length ? ` &middot; ${r.skip_dates.length} skipped` : ""}</div>
                  ${(() => { const cm = O.contentMeta(r.show_id); const lbl = cm ? `${cm.kindLabel} · ${cm.name}` : (r.show_name || r.show_id); return `<div class="muted" style="font-size:10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;opacity:0.85;">${esc(lbl)}</div>`; })()}
                </div>
                <input type="checkbox" class="yd-check" title="Enabled" data-toggle-rule="${r.id}" ${r.enabled ? "checked" : ""} />
              </div>`).join("") : `<div class="muted">No events scheduled yet.</div>`}
          </div>

          <div class="filler-card">
            <div style="font-size:10.5px;text-transform:uppercase;letter-spacing:0.4px;opacity:0.9;">Filler (Default) Content</div>
            <div style="font-weight:700;font-size:13.5px;margin:4px 0 8px;">${esc(fillerName || "None (Idle)")}</div>
            <div id="sch-filler-picker"></div>
          </div>
        </div>
      </div>
    `;

    const scArea = el.querySelector("#cal-scroll-area");
    if (scArea) scArea.scrollTop = 6 * pxPerHr;

    el.querySelector("#sch-back").addEventListener("click", () => navigate("schedules", { resetSchedule: true }));
    const simRun = el.querySelector("#sch-sim-run");
    if (simRun) simRun.addEventListener("click", async () => {
      const sd = el.querySelector("#sch-sim-date").value;
      const st = el.querySelector("#sch-sim-time").value || "12:00";
      const outEl = el.querySelector("#sch-sim-out");
      if (!sd) return;
      outEl.innerHTML = `<span class="muted">Simulating...</span>`;
      try {
        const tType = isNamed ? "schedule" : "screen";
        const tId = isNamed ? ns.id : sid;
        const res = await api(`/api/schedules/simulate?target_type=${encodeURIComponent(tType)}&target_id=${encodeURIComponent(tId)}&at=${encodeURIComponent(`${sd}T${st}:00`)}`);
        const winName = res.preempted_by
          ? `<span class="pill pill-red">${esc(res.preempted_by)}</span>`
          : (res.winning_content ? `<span class="pill pill-green">${esc(res.winning_content.name)}${res.winning_content.is_filler ? " (Filler)" : ""}</span>` : `<span class="pill pill-gray">Idle / Nothing</span>`);
        const pwrBadge = (res.display_should_be_on === false) ? ` <span class="pill pill-amber">HDMI Scheduled OFF</span>` : "";
        outEl.innerHTML = `At <strong>${esc(sd)} ${esc(st)}</strong>: ${winName}${pwrBadge} ${res.active_rule ? `<span class="muted">via "${esc(res.active_rule.name)}"</span>` : ""} <button type="button" class="orange-link" id="sch-sim-details" style="margin-left:6px;">Details</button>`;
        const detBtn = outEl.querySelector("#sch-sim-details");
        if (detBtn) detBtn.addEventListener("click", () => {
          openModal({
            title: `Schedule Simulation — ${res.target_name} (${sd} ${st})`,
            size: "lg",
            bodyHtml: `<div style="margin-bottom:10px;">Result: ${winName}${pwrBadge}</div><table class="yd-table"><thead><tr><th>Rule</th><th>Scope</th><th>Priority</th><th>Content</th><th>Status</th><th>Reason</th></tr></thead><tbody>${(res.evaluated_rules || []).map(x => `<tr><td><strong>${esc(x.name)}</strong></td><td class="muted">${esc(x.scope)}</td><td>p${x.priority}</td><td>${esc(x.content_name)}</td><td><span class="pill ${x.won ? "pill-green" : (x.matched ? "pill-amber" : "pill-gray")}">${x.won ? "WON" : (x.matched ? "Matched" : "No")}</span></td><td class="muted">${esc(x.reason)}</td></tr>`).join("") || `<tr><td colspan="6" class="muted">No rules configured.</td></tr>`}</tbody></table>`,
            footerHtml: `<button type="button" class="btn btn-primary" id="sim-close">Close</button>`,
            onMount: (_b, f) => f.querySelector("#sim-close").addEventListener("click", closeModal),
          });
        });
      } catch (err) { outEl.innerHTML = `<span style="color:var(--red);">${esc(err.message)}</span>`; }
    });
    const emBtn = el.querySelector("#sch-edit-meta-btn");
    if (emBtn && ns) emBtn.addEventListener("click", () => openNamedScheduleModal(ns));
    const pvBtn = el.querySelector("#sch-preview-btn");
    if (pvBtn) pvBtn.addEventListener("click", () => O.openPreviewModal(sid));
    const psBtn = el.querySelector("#sch-push-btn");
    if (psBtn) psBtn.addEventListener("click", async () => {
      try {
        await api(`/api/screens/${encodeURIComponent(sid)}/push`, { method: "POST" });
        toast(`Pushed schedule to ${titleName}`, "ok"); await loadAll();
      } catch (err) { toast(err.message, "err"); }
    });
    el.querySelector("#sch-add-btn").addEventListener("click", () => openScheduleRuleModal(null, sid, {}, isNamed ? ns.id : null));
    el.querySelector("#sch-today").addEventListener("click", () => { state.schedAnchorDate = new Date(); renderScheduleEditor(el); });
    el.querySelector("#sch-prev").addEventListener("click", () => {
      const d = new Date(anchor);
      if (state.schedViewMode === "month") d.setMonth(d.getMonth() - 1);
      else d.setDate(d.getDate() - (state.schedViewMode === "day" ? 1 : 7));
      state.schedAnchorDate = d; renderScheduleEditor(el);
    });
    el.querySelector("#sch-next").addEventListener("click", () => {
      const d = new Date(anchor);
      if (state.schedViewMode === "month") d.setMonth(d.getMonth() + 1);
      else d.setDate(d.getDate() + (state.schedViewMode === "day" ? 1 : 7));
      state.schedAnchorDate = d; renderScheduleEditor(el);
    });
    el.querySelectorAll("[data-sv]").forEach(b => b.addEventListener("click", () => { state.schedViewMode = b.dataset.sv; renderScheduleEditor(el); }));
    O.mountContentPicker(el.querySelector("#sch-filler-picker"), {
      value: fillerId || "",
      allowEmpty: true,
      emptyLabel: "(None / Idle)",
      includeSchedules: !isNamed,
      placeholder: "Search filler content...",
      onChange: async (newVal) => {
        try {
          if (isNamed) {
            await api(`/api/named-schedules/${encodeURIComponent(ns.id)}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ filler_show_id: newVal || null }) });
          } else {
            await api(`/api/screens/${encodeURIComponent(sid)}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ default_show_id: newVal || null }) });
          }
          toast("Updated Filler Content", "ok"); await loadAll();
        } catch (err) { toast(err.message, "err"); }
      },
    });
    el.querySelectorAll("[data-edit-rule]").forEach(b => b.addEventListener("click", (e) => {
      e.stopPropagation();
      const rule = state.schedules.find(r => r.id === Number(b.dataset.editRule));
      if (rule) openScheduleRuleModal(rule, sid, { occurrenceDate: b.dataset.occDate || "" }, isNamed ? ns.id : null);
    }));
    el.querySelectorAll("[data-toggle-rule]").forEach(cb => cb.addEventListener("change", async (e) => {
      e.stopPropagation();
      const r = state.schedules.find(x => x.id === Number(cb.dataset.toggleRule)); if (!r) return;
      try {
        await api(`/api/schedules/${r.id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...r, enabled: cb.checked }) });
        await loadAll();
      } catch (err) { toast(err.message, "err"); cb.checked = !cb.checked; }
    }));
    // Click empty slot to create event
    el.querySelectorAll("[data-slot-date]").forEach(col => col.addEventListener("click", (e) => {
      if (e.target.closest("[data-edit-rule]")) return;
      const dStr = col.dataset.slotDate, dayIdx = Number(col.dataset.slotDay);
      let st = "09:00", en = "12:00";
      if (col.classList.contains("cal-day-col")) {
        const rect = col.getBoundingClientRect();
        const hr = Math.max(0, Math.min(22, Math.floor((e.clientY - rect.top) / pxPerHr)));
        st = `${String(hr).padStart(2, "0")}:00`;
        en = `${String(hr + 2).padStart(2, "0")}:00`;
      }
      openScheduleRuleModal(null, sid, { days_of_week: [dayIdx], start_time: st, end_time: en, start_at: `${dStr}T${st}:00`, end_at: `${dStr}T${en}:00` }, isNamed ? ns.id : null);
    }));
    // Drag-to-reorder priority in Events List
    let dragIdx = null;
    el.querySelectorAll("[data-pri-idx]").forEach(row => {
      row.addEventListener("dragstart", () => { dragIdx = Number(row.dataset.priIdx); });
      row.addEventListener("dragover", (e) => e.preventDefault());
      row.addEventListener("drop", async (e) => {
        e.preventDefault();
        const toIdx = Number(row.dataset.priIdx);
        if (dragIdx === null || dragIdx === toIdx) return;
        const [moved] = rules.splice(dragIdx, 1); rules.splice(toIdx, 0, moved);
        dragIdx = null;
        try {
          for (let i = 0; i < rules.length; i++) {
            const pri = (rules.length - i) * 10;
            if (rules[i].priority !== pri) {
              await api(`/api/schedules/${rules[i].id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...rules[i], priority: pri }) });
            }
          }
          toast("Updated event priority order", "ok"); await loadAll();
        } catch (err) { toast(`Priority update failed: ${err.message}`, "err"); }
      });
    });
  }

  function openScheduleRuleModal(rule, defaultScreenId, prefill = {}, scheduleId = null) {
    if (!state.shows.length && !state.playlists.length && !state.media.length) {
      toast("Upload media or create a layout/playlist first before adding a schedule event.", "err");
      return;
    }
    const isEdit = Boolean(rule);
    const occDate = (prefill && prefill.occurrenceDate) || "";
    let overrideMode = false;
    const todayStr = isoDate(new Date());
    const firstContentId = (state.shows[0] && state.shows[0].id) || (state.playlists[0] && state.playlists[0].id) || (state.media[0] && state.media[0].id) || "";
    const r = rule ? JSON.parse(JSON.stringify(rule)) : {
      screen_id: defaultScreenId,
      schedule_id: scheduleId || null,
      name: "", rule_type: "weekly",
      days_of_week: prefill.days_of_week || [0, 1, 2, 3, 4],
      start_time: prefill.start_time || "11:00", end_time: prefill.end_time || "15:00",
      start_at: prefill.start_at || `${todayStr}T09:00:00`,
      end_at: prefill.end_at || `${todayStr}T17:00:00`,
      skip_dates: [],
      show_id: firstContentId, priority: 20, enabled: true,
    };
    r.skip_dates = Array.isArray(r.skip_dates) ? r.skip_dates.slice() : [];

    const draw = () => {
      openModal({
        title: overrideMode ? `Override ${occDate} Only — ${r.name}` : (isEdit ? `Edit Event — ${r.name}` : "New Schedule Event"),
        bodyHtml: `
          ${(isEdit && r.rule_type === "weekly" && occDate && !overrideMode) ? `
            <div style="background:#fff7ed;border:1px solid #fdba74;border-radius:6px;padding:8px 10px;margin-bottom:10px;display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:12px;">
              <span>Editing recurring occurrence on <strong>${esc(occDate)}</strong></span>
              <button type="button" class="btn btn-sm btn-primary" id="sr-override-one-btn">Edit Only ${esc(occDate)}</button>
            </div>` : ""}
          ${overrideMode ? `<div style="background:#eff6ff;border:1px solid #93c5fd;border-radius:6px;padding:8px 10px;margin-bottom:10px;font-size:12px;">Saving will skip <strong>${esc(occDate)}</strong> on the recurring series and create a one-time override for just this date.</div>` : ""}
          <div class="yd-section-title">Settings</div>
          <div class="form-field"><label>Event Name*</label><input class="input" id="sr-name" value="${esc(r.name)}" placeholder="e.g. Friday Lunch" /></div>
          <div class="form-field"><label>Content*</label><div id="sr-content-picker"></div></div>
          <div class="yd-section-title" style="margin-top:8px;">Repeat Options</div>
          <div class="form-grid">
            <div class="form-field"><label>Repeat</label>
              <select class="select" id="sr-preset">
                <option value="once" ${r.rule_type === "once" ? "selected" : ""}>Does not repeat (One-off)</option>
                <option value="daily">Every day (Mon–Sun)</option>
                <option value="weekdays">Every weekday (Mon–Fri)</option>
                <option value="weekends">Weekends (Sat–Sun)</option>
                <option value="custom" ${r.rule_type === "weekly" ? "selected" : ""}>Weekly / Custom days</option>
              </select>
            </div>
            <div class="form-field"><label>Priority</label><input type="number" class="input" id="sr-pri" value="${r.priority || 20}" /></div>
          </div>
          ${r.rule_type === "weekly" ? `
            <div class="form-field"><label>Days</label><div class="day-btn-group">${DAY_LETTERS.map((ltr, i) => `<button type="button" class="day-btn ${(r.days_of_week || []).includes(i) ? "active" : ""}" data-sr-day="${i}">${ltr}</button>`).join("")}</div></div>
            <div class="form-grid">
              <div class="form-field"><label>Start Time</label><input type="time" class="input" id="sr-st" value="${esc(r.start_time || "11:00")}" /></div>
              <div class="form-field"><label>End Time</label><input type="time" class="input" id="sr-en" value="${esc(r.end_time || "15:00")}" /></div>
            </div>
            <div class="form-field" style="margin-top:8px;">
              <label>Skipped Dates (Exceptions)</label>
              <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:6px;">
                ${(r.skip_dates || []).length ? r.skip_dates.map(d => `<span class="pill pill-gray" style="display:inline-flex;align-items:center;gap:4px;">${esc(d)}<button type="button" data-rm-skip="${esc(d)}" style="border:none;background:none;cursor:pointer;padding:0 2px;font-weight:700;color:inherit;" title="Restore ${esc(d)}">&times;</button></span>`).join("") : `<span class="muted" style="font-size:11.5px;">No skipped dates.</span>`}
              </div>
              <div style="display:flex;gap:6px;align-items:center;">
                <input type="date" class="input" id="sr-add-skip-date" value="${esc(occDate || todayStr)}" style="max-width:170px;" />
                <button type="button" class="btn btn-sm" id="sr-add-skip-btn">+ Skip Date</button>
              </div>
            </div>
          ` : `
            <div class="form-grid">
              <div class="form-field"><label>Start Date</label><input type="date" class="input" id="sr-sd" value="${esc((r.start_at || todayStr).slice(0, 10))}" /></div>
              <div class="form-field"><label>Start Time</label><input type="time" class="input" id="sr-st" value="${esc((r.start_at || "09:00").slice(11, 16) || "09:00")}" /></div>
              <div class="form-field"><label>End Date</label><input type="date" class="input" id="sr-ed" value="${esc((r.end_at || todayStr).slice(0, 10))}" /></div>
              <div class="form-field"><label>End Time</label><input type="time" class="input" id="sr-en" value="${esc((r.end_at || "17:00").slice(11, 16) || "17:00")}" /></div>
            </div>
          `}
          <div class="muted" style="font-size:11.5px;">Runs on the screens' local time zone (${esc(tzLabel())}).</div>
        `,
        footerHtml: `
          ${isEdit ? `<button type="button" class="btn-link-danger" id="sr-del" style="margin-right:auto;">Delete Event</button>` : ""}
          <button type="button" class="btn btn-gray" id="sr-cancel">Cancel</button>
          <button type="button" class="btn btn-primary" id="sr-save">Save</button>
        `,
        onMount: (body, ft) => {
          body.querySelector("#sr-name").addEventListener("input", (e) => { r.name = e.target.value; });
          const ovBtn = body.querySelector("#sr-override-one-btn");
          if (ovBtn) ovBtn.addEventListener("click", () => {
            overrideMode = true;
            const st = r.start_time || "09:00";
            const en = r.end_time || "17:00";
            let endDate = occDate;
            if (st > en) {
              const dt = new Date(`${occDate}T12:00:00`);
              dt.setDate(dt.getDate() + 1);
              endDate = isoDate(dt);
            }
            r.rule_type = "once";
            r.start_at = `${occDate}T${st}:00`;
            r.end_at = `${endDate}T${en}:00`;
            r.name = `${r.name} (${occDate})`;
            r.priority = Math.max(Number(r.priority || 20) + 10, 30);
            draw();
          });
          O.mountContentPicker(body.querySelector("#sr-content-picker"), {
            value: r.show_id || "",
            allowEmpty: false,
            includeSchedules: false,
            placeholder: "Type to filter layouts, playlists, media...",
            onChange: (val) => { r.show_id = val; },
          });
          body.querySelector("#sr-pri").addEventListener("change", (e) => { r.priority = parseInt(e.target.value, 10) || 20; });
          const stEl = body.querySelector("#sr-st"), enEl = body.querySelector("#sr-en");
          const sdEl = body.querySelector("#sr-sd"), edEl = body.querySelector("#sr-ed");
          if (r.rule_type === "weekly") {
            if (stEl) stEl.addEventListener("input", () => { r.start_time = stEl.value; });
            if (enEl) enEl.addEventListener("input", () => { r.end_time = enEl.value; });
          } else {
            const syncOnce = () => {
              if (sdEl && stEl) r.start_at = `${sdEl.value}T${stEl.value}:00`;
              if (edEl && enEl) r.end_at = `${edEl.value}T${enEl.value}:00`;
            };
            [sdEl, stEl, edEl, enEl].filter(Boolean).forEach(x => { x.addEventListener("input", syncOnce); x.addEventListener("change", syncOnce); });
          }
          body.querySelector("#sr-preset").addEventListener("change", (e) => {
            const p = e.target.value;
            if (p === "once") r.rule_type = "once";
            else {
              r.rule_type = "weekly";
              if (p === "daily") r.days_of_week = [0, 1, 2, 3, 4, 5, 6];
              else if (p === "weekdays") r.days_of_week = [0, 1, 2, 3, 4];
              else if (p === "weekends") r.days_of_week = [5, 6];
            }
            draw();
          });
          body.querySelectorAll("[data-sr-day]").forEach(b => b.addEventListener("click", () => {
            const i = Number(b.dataset.srDay);
            const s = new Set(r.days_of_week || []);
            if (s.has(i)) s.delete(i); else s.add(i);
            r.days_of_week = Array.from(s).sort();
            draw();
          }));
          body.querySelectorAll("[data-rm-skip]").forEach(b => b.addEventListener("click", () => {
            r.skip_dates = (r.skip_dates || []).filter(x => x !== b.dataset.rmSkip);
            draw();
          }));
          const addSkipBtn = body.querySelector("#sr-add-skip-btn");
          if (addSkipBtn) addSkipBtn.addEventListener("click", () => {
            const val = (body.querySelector("#sr-add-skip-date").value || "").trim();
            if (!val) return;
            const s = new Set(r.skip_dates || []);
            s.add(val);
            r.skip_dates = Array.from(s).sort();
            draw();
          });
          ft.querySelector("#sr-cancel").addEventListener("click", closeModal);
          ft.querySelector("#sr-save").addEventListener("click", async () => {
            const payload = {
              screen_id: r.screen_id,
              schedule_id: r.schedule_id || null,
              name: (body.querySelector("#sr-name").value || "").trim(),
              rule_type: r.rule_type,
              show_id: r.show_id,
              priority: r.priority || 20,
              enabled: r.enabled !== false,
              days_of_week: r.rule_type === "weekly" ? (r.days_of_week || []) : null,
              start_time: r.rule_type === "weekly" ? body.querySelector("#sr-st").value : null,
              end_time: r.rule_type === "weekly" ? body.querySelector("#sr-en").value : null,
              start_at: r.rule_type === "once" ? `${body.querySelector("#sr-sd").value}T${body.querySelector("#sr-st").value}:00` : null,
              end_at: r.rule_type === "once" ? `${body.querySelector("#sr-ed").value}T${body.querySelector("#sr-en").value}:00` : null,
              skip_dates: r.rule_type === "weekly" ? (r.skip_dates || []) : [],
            };
            if (!payload.name) return toast("Event name required.", "err");
            if (!payload.show_id) return toast("Select a content item to schedule.", "err");
            try {
              if (overrideMode && rule && occDate) {
                await api(`/api/schedules/${rule.id}/override-date`, {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({
                    date: occDate,
                    name: payload.name,
                    start_at: payload.start_at,
                    end_at: payload.end_at,
                    show_id: payload.show_id,
                    priority: payload.priority,
                  }),
                });
                closeModal(); toast(`Created single-date override for ${occDate}`, "ok"); await loadAll();
                return;
              }
              if (isEdit) await api(`/api/schedules/${r.id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
              else await api("/api/schedules", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
              closeModal(); toast(`Saved event "${payload.name}"`, "ok"); await loadAll();
            } catch (err) { toast(`Save failed: ${err.message}`, "err"); }
          });
          const db = ft.querySelector("#sr-del");
          if (db) db.addEventListener("click", async () => {
            if (r.rule_type === "weekly" && occDate) {
              openModal({
                title: `Delete "${r.name}"?`,
                size: "sm",
                bodyHtml: `<p style="margin:0;line-height:1.5;">This is a recurring weekly event. Do you want to delete only the <strong>${esc(occDate)}</strong> occurrence, or the entire recurring series?</p>`,
                footerHtml: `
                  <button type="button" class="btn btn-gray" id="sr-del-cancel">Cancel</button>
                  <button type="button" class="btn btn-primary" id="sr-del-one">Delete Only ${esc(occDate)}</button>
                  <button type="button" class="btn btn-danger" id="sr-del-all">Delete Entire Series</button>
                `,
                onMount: (_b, f2) => {
                  f2.querySelector("#sr-del-cancel").addEventListener("click", () => draw());
                  f2.querySelector("#sr-del-one").addEventListener("click", async () => {
                    try {
                      await api(`/api/schedules/${r.id}/skip-date`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ date: occDate }) });
                      closeModal(); toast(`Removed ${occDate} occurrence only`, "ok"); await loadAll();
                    } catch (err) { toast(err.message, "err"); }
                  });
                  f2.querySelector("#sr-del-all").addEventListener("click", async () => {
                    try {
                      await api(`/api/schedules/${r.id}`, { method: "DELETE" });
                      closeModal(); toast("Deleted entire recurring series", "ok"); await loadAll();
                    } catch (err) { toast(err.message, "err"); }
                  });
                },
              });
              return;
            }
            const msg = r.rule_type === "weekly"
              ? `Delete the entire recurring series "${r.name}" on all dates? To delete a single day, click that occurrence on the calendar or add it to Skipped Dates.`
              : "Remove this event from the schedule?";
            if (!(await confirmModal({ title: `Delete "${r.name}"?`, message: msg, confirmLabel: r.rule_type === "weekly" ? "Delete Entire Series" : "Delete", danger: true }))) return;
            try {
              await api(`/api/schedules/${r.id}`, { method: "DELETE" }); closeModal(); toast("Deleted event", "ok"); await loadAll();
            } catch (err) { toast(err.message, "err"); }
          });
        },
      });
    };
    draw();
  }

  // -------------------------------------------------------------------------
  // EMERGENCY ALERTS — 3-Tab Admin + 3-Step Broadcast Wizard
  // -------------------------------------------------------------------------
  const ALERT_TRANS_OPTIONS = [
    ["none", "None (Cut)"],
    ["fade", "Cross Fade"],
    ["dip_to_black", "Dip to Black"],
    ["slide_left", "Slide Left"],
    ["slide_right", "Slide Right"],
    ["slide_up", "Slide Up"],
    ["zoom", "Zoom Fade"],
  ];
  const ALERT_TRANS_DURATIONS = [
    [300, "0.3s"],
    [500, "0.5s"],
    [600, "0.6s"],
    [800, "0.8s"],
    [1000, "1.0s"],
    [1500, "1.5s"],
    [2000, "2.0s"],
  ];
  function fmtTrans(tType, tMs) {
    const lbl = (ALERT_TRANS_OPTIONS.find(([v]) => v === (tType || "fade")) || ["", tType || "fade"])[1];
    if ((tType || "fade") === "none" || !tMs) return "Cut";
    return `${lbl} (${(Number(tMs) / 1000).toFixed(1)}s)`;
  }

  function openAlertTransitionsModal(a) {
    let entT = a.enter_transition_type || "fade";
    let entMs = Number(a.enter_transition_ms ?? 600);
    let extT = a.exit_transition_type || "fade";
    let extMs = Number(a.exit_transition_ms ?? 600);
    openModal({
      title: `Transition Settings — ${a.name}`,
      size: "",
      bodyHtml: `
        <div class="muted" style="margin-bottom:14px;">Configure smooth transitions when this alert takes over a screen and when screens return to their scheduled playlist.</div>
        <div class="form-field">
          <label>Enter Alert Transition (Playlist &rarr; Alert)</label>
          <div style="display:flex;gap:8px;">
            <select class="select" id="at-ent-type" style="flex:1;">
              ${ALERT_TRANS_OPTIONS.map(([v, l]) => `<option value="${v}" ${entT === v ? "selected" : ""}>${l}</option>`).join("")}
            </select>
            <select class="select" id="at-ent-ms" style="width:110px;" ${entT === "none" ? "disabled" : ""}>
              ${ALERT_TRANS_DURATIONS.map(([v, l]) => `<option value="${v}" ${entMs === v ? "selected" : ""}>${l}</option>`).join("")}
            </select>
          </div>
        </div>
        <div class="form-field">
          <label>Return to Playlist Transition (Alert &rarr; Playlist)</label>
          <div style="display:flex;gap:8px;">
            <select class="select" id="at-ext-type" style="flex:1;">
              ${ALERT_TRANS_OPTIONS.map(([v, l]) => `<option value="${v}" ${extT === v ? "selected" : ""}>${l}</option>`).join("")}
            </select>
            <select class="select" id="at-ext-ms" style="width:110px;" ${extT === "none" ? "disabled" : ""}>
              ${ALERT_TRANS_DURATIONS.map(([v, l]) => `<option value="${v}" ${extMs === v ? "selected" : ""}>${l}</option>`).join("")}
            </select>
          </div>
        </div>
      `,
      footerHtml: `<button type="button" class="btn btn-gray" id="at-cancel">Cancel</button><button type="button" class="btn btn-primary" id="at-save">Save Transitions</button>`,
      onMount: (b, ft) => {
        const et = b.querySelector("#at-ent-type"), em = b.querySelector("#at-ent-ms");
        const xt = b.querySelector("#at-ext-type"), xm = b.querySelector("#at-ext-ms");
        et.addEventListener("change", () => { entT = et.value; em.disabled = entT === "none"; });
        em.addEventListener("change", () => { entMs = Number(em.value) || 600; });
        xt.addEventListener("change", () => { extT = xt.value; xm.disabled = extT === "none"; });
        xm.addEventListener("change", () => { extMs = Number(xm.value) || 600; });
        ft.querySelector("#at-cancel").addEventListener("click", closeModal);
        ft.querySelector("#at-save").addEventListener("click", async () => {
          try {
            await api(`/api/alerts/${a.id}`, {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                enter_transition_type: entT,
                enter_transition_ms: entT === "none" ? 0 : entMs,
                exit_transition_type: extT,
                exit_transition_ms: extT === "none" ? 0 : extMs,
              }),
            });
            closeModal();
            toast(`Saved transitions for "${a.name}"`, "ok");
            await loadAll();
          } catch (err) { toast(`Save failed: ${err.message}`, "err"); }
        });
      },
    });
  }

  function openBroadcastWizard(preselectedAlertId = null) {
    if (!isMIS()) return;
    if (!state.alerts.length) {
      toast("No alert types configured yet. Click '+ New Alert' to create one.", "err");
      return;
    }
    let step = preselectedAlertId ? 2 : 1;
    let chosenAlert = state.alerts.find(a => a.id === preselectedAlertId) || state.alerts[0] || null;
    let chosenGroupId = chosenAlert ? chosenAlert.target_group_id : null;
    let dur = chosenAlert ? (chosenAlert.default_duration || 14400) : 14400;
    let entT = chosenAlert ? (chosenAlert.enter_transition_type || "fade") : "fade";
    let entMs = chosenAlert ? Number(chosenAlert.enter_transition_ms ?? 600) : 600;
    let extT = chosenAlert ? (chosenAlert.exit_transition_type || "fade") : "fade";
    let extMs = chosenAlert ? Number(chosenAlert.exit_transition_ms ?? 600) : 600;

    const draw = () => {
      const grp = chosenGroupId ? O.groupById(chosenGroupId) : null;
      const targetTxt = grp ? `${grp.name} (${grp.screen_ids.length} screens)` : `Default (${chosenAlert ? (chosenAlert.target_group_id ? (O.groupById(chosenAlert.target_group_id)?.name || "Group") : `${(chosenAlert.target_screen_ids || []).length} screens`) : "—"})`;
      let body = "";
      if (step === 1) {
        body = `<div class="alert-tile-grid">${state.alerts.map(a => `<div class="alert-tile ${chosenAlert && chosenAlert.id === a.id ? "selected" : ""}" data-wiz-al="${a.id}"><div style="display:flex;justify-content:space-between;"><strong>${esc(a.name)}</strong><span class="pill ${a.active ? "pill-red" : "pill-gray"}">${a.active ? "Active" : `#${a.id}`}</span></div><div class="muted">${esc(a.headline)}</div></div>`).join("")}</div>`;
      } else if (step === 2) {
        body = `
          <div class="form-field"><label>Target Broadcast Group</label>
            <div class="filter-pills">
              <button type="button" class="filter-pill ${chosenGroupId === chosenAlert.target_group_id ? "active" : ""}" data-wiz-grp="${chosenAlert.target_group_id ?? ""}">Default Target</button>
              ${state.groups.map(g => `<button type="button" class="filter-pill ${Number(chosenGroupId) === Number(g.id) ? "active" : ""}" data-wiz-grp="${g.id}">${esc(g.name)} (${g.screen_ids.length})</button>`).join("")}
            </div>
          </div>
          <div class="form-field"><label>Auto-Expire Duration</label>
            <select class="select" id="wiz-dur" style="max-width:220px;">
              ${[[1800, "30 minutes"], [3600, "1 hour"], [7200, "2 hours"], [14400, "4 hours"], [28800, "8 hours"], [86400, "24 hours"]].map(([v, l]) => `<option value="${v}" ${Number(dur) === v ? "selected" : ""}>${l}</option>`).join("")}
            </select>
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
            <div class="form-field"><label>Enter Alert Transition</label>
              <div style="display:flex;gap:6px;">
                <select class="select" id="wiz-ent-t" style="flex:1;">${ALERT_TRANS_OPTIONS.map(([v, l]) => `<option value="${v}" ${entT === v ? "selected" : ""}>${l}</option>`).join("")}</select>
                <select class="select" id="wiz-ent-ms" style="width:92px;" ${entT === "none" ? "disabled" : ""}>${ALERT_TRANS_DURATIONS.map(([v, l]) => `<option value="${v}" ${entMs === v ? "selected" : ""}>${l}</option>`).join("")}</select>
              </div>
            </div>
            <div class="form-field"><label>Return to Playlist Transition</label>
              <div style="display:flex;gap:6px;">
                <select class="select" id="wiz-ext-t" style="flex:1;">${ALERT_TRANS_OPTIONS.map(([v, l]) => `<option value="${v}" ${extT === v ? "selected" : ""}>${l}</option>`).join("")}</select>
                <select class="select" id="wiz-ext-ms" style="width:92px;" ${extT === "none" ? "disabled" : ""}>${ALERT_TRANS_DURATIONS.map(([v, l]) => `<option value="${v}" ${extMs === v ? "selected" : ""}>${l}</option>`).join("")}</select>
              </div>
            </div>
          </div>`;
      } else {
        body = `
          <table class="kv-table">
            <tr><td>Alert Type</td><td><strong>${esc(chosenAlert.name)}</strong> (ID <code>${chosenAlert.id}</code>)</td></tr>
            <tr><td>Headline</td><td>${esc(chosenAlert.headline)}</td></tr>
            <tr><td>Target</td><td><strong>${esc(targetTxt)}</strong></td></tr>
            <tr><td>Target URL</td><td><code>${esc(chosenAlert.default_url)}</code></td></tr>
            <tr><td>Duration</td><td>${Math.round(dur / 60)} minutes</td></tr>
            <tr><td>Enter Transition</td><td>${esc(fmtTrans(entT, entMs))}</td></tr>
            <tr><td>Return Transition</td><td>${esc(fmtTrans(extT, extMs))}</td></tr>
          </table>`;
      }
      openModal({
        title: "Broadcast Emergency Alert",
        bodyHtml: `<div class="wizard-steps"><div class="wizard-step ${step === 1 ? "active" : "done"}">1. Alert Type</div><div class="wizard-step ${step === 2 ? "active" : step > 2 ? "done" : ""}">2. Target &amp; Transitions</div><div class="wizard-step ${step === 3 ? "active" : ""}">3. Review</div></div>${body}`,
        footerHtml: `
          ${step > 1 ? `<button type="button" class="btn btn-gray" id="wiz-back" style="margin-right:auto;">&larr; Back</button>` : ""}
          <button type="button" class="btn btn-gray" id="wiz-cancel">Cancel</button>
          ${step < 3 ? `<button type="button" class="btn btn-primary" id="wiz-next">Next &rarr;</button>` : `<button type="button" class="btn btn-danger-solid" id="wiz-go">Broadcast Now</button>`}
        `,
        onMount: (b, ft) => {
          b.querySelectorAll("[data-wiz-al]").forEach(t => t.addEventListener("click", () => {
            chosenAlert = state.alerts.find(a => a.id === Number(t.dataset.wizAl));
            chosenGroupId = chosenAlert.target_group_id;
            dur = chosenAlert.default_duration || 14400;
            entT = chosenAlert.enter_transition_type || "fade";
            entMs = Number(chosenAlert.enter_transition_ms ?? 600);
            extT = chosenAlert.exit_transition_type || "fade";
            extMs = Number(chosenAlert.exit_transition_ms ?? 600);
            draw();
          }));
          b.querySelectorAll("[data-wiz-grp]").forEach(t => t.addEventListener("click", () => { chosenGroupId = t.dataset.wizGrp ? Number(t.dataset.wizGrp) : null; draw(); }));
          const ds = b.querySelector("#wiz-dur"); if (ds) ds.addEventListener("change", () => { dur = Number(ds.value); });
          const wet = b.querySelector("#wiz-ent-t"), wem = b.querySelector("#wiz-ent-ms");
          if (wet) wet.addEventListener("change", () => { entT = wet.value; if (wem) wem.disabled = entT === "none"; });
          if (wem) wem.addEventListener("change", () => { entMs = Number(wem.value) || 600; });
          const wxt = b.querySelector("#wiz-ext-t"), wxm = b.querySelector("#wiz-ext-ms");
          if (wxt) wxt.addEventListener("change", () => { extT = wxt.value; if (wxm) wxm.disabled = extT === "none"; });
          if (wxm) wxm.addEventListener("change", () => { extMs = Number(wxm.value) || 600; });
          ft.querySelector("#wiz-cancel").addEventListener("click", closeModal);
          const bk = ft.querySelector("#wiz-back"); if (bk) bk.addEventListener("click", () => { step--; draw(); });
          const nx = ft.querySelector("#wiz-next"); if (nx) nx.addEventListener("click", () => { if (!chosenAlert) return; step++; draw(); });
          const go = ft.querySelector("#wiz-go"); if (go) go.addEventListener("click", async () => {
            try {
              await api(`/api/alerts/${chosenAlert.id}/trigger`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  duration: dur,
                  group_id: chosenGroupId,
                  enter_transition_type: entT,
                  enter_transition_ms: entT === "none" ? 0 : entMs,
                  exit_transition_type: extT,
                  exit_transition_ms: extT === "none" ? 0 : extMs,
                }),
              });
              closeModal(); toast(`Broadcast started: ${chosenAlert.name}`, "ok"); await loadAll();
            } catch (err) { toast(`Broadcast failed: ${err.message}`, "err"); }
          });
        },
      });
    };
    draw();
  }

  function openCreateAlertModal() {
    openModal({
      title: "New Emergency Alert Type",
      bodyHtml: `
        <div class="form-field"><label>Alert Name*</label><input class="input" id="ca-name" placeholder="e.g. Severe Weather Alert" /></div>
        <div class="form-field"><label>Headline</label><input class="input" id="ca-head" placeholder="Shown on status banners" /></div>
        <div class="form-field"><label>Target URL (http/https)*</label><input class="input" id="ca-url" placeholder="https://alerts.example.com/banner" /></div>
        <div class="form-grid">
          <div class="form-field"><label>Default Duration (minutes)</label><input type="number" class="input" id="ca-dur" value="240" min="1" max="10080" /></div>
          <div class="form-field"><label>Default Target Group</label>
            <select class="select" id="ca-grp"><option value="">(None / All assigned screens)</option>${state.groups.map(g => `<option value="${esc(g.yodeck_group_id ?? g.id)}">${esc(g.name)}</option>`).join("")}</select>
          </div>
        </div>
      `,
      footerHtml: `<button class="btn btn-gray" id="ca-cancel">Cancel</button><button class="btn btn-primary" id="ca-save">Create Alert</button>`,
      onMount: (body, ft) => {
        ft.querySelector("#ca-cancel").addEventListener("click", closeModal);
        ft.querySelector("#ca-save").addEventListener("click", async () => {
          const name = body.querySelector("#ca-name").value.trim();
          const default_url = body.querySelector("#ca-url").value.trim();
          if (!name || !default_url) return toast("Name and URL are required.", "err");
          const gv = body.querySelector("#ca-grp").value;
          try {
            await api("/api/alerts", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                name,
                headline: body.querySelector("#ca-head").value.trim() || name,
                default_url,
                default_duration: Math.max(10, (parseInt(body.querySelector("#ca-dur").value, 10) || 240) * 60),
                target_group_id: gv ? Number(gv) : null,
              }),
            });
            closeModal(); toast(`Created alert "${name}"`, "ok"); await loadAll();
          } catch (err) { toast(err.message, "err"); }
        });
      },
    });
  }

  function openCreateGroupModal() {
    openModal({
      title: "New Broadcast Group",
      size: "wide",
      bodyHtml: `
        <div class="form-grid">
          <div class="form-field"><label>Group Name*</label><input class="input" id="cg-name" placeholder="e.g. Main Lobby" /></div>
          <div class="form-field"><label>Key (optional)</label><input class="input" id="cg-key" placeholder="auto-generated" /></div>
        </div>
        <div class="form-field"><label>Description</label><input class="input" id="cg-desc" placeholder="Optional description" /></div>
        <div class="form-field"><label>Member Screens</label>
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:6px;max-height:280px;overflow-y:auto;">
            ${state.screens.map(s => `<label class="day-check"><input type="checkbox" class="cg-cb" value="${esc(s.id)}" /> ${esc(s.name)}</label>`).join("") || `<div class="muted">No screens registered yet.</div>`}
          </div>
        </div>
      `,
      footerHtml: `<button class="btn btn-gray" id="cg-cancel">Cancel</button><button class="btn btn-primary" id="cg-save">Create Group</button>`,
      onMount: (body, ft) => {
        ft.querySelector("#cg-cancel").addEventListener("click", closeModal);
        ft.querySelector("#cg-save").addEventListener("click", async () => {
          const name = body.querySelector("#cg-name").value.trim();
          if (!name) return toast("Group name is required.", "err");
          const sids = Array.from(body.querySelectorAll(".cg-cb:checked")).map(c => c.value);
          try {
            await api("/api/groups", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                name,
                key: body.querySelector("#cg-key").value.trim() || null,
                description: body.querySelector("#cg-desc").value.trim(),
                screen_ids: sids,
              }),
            });
            closeModal(); toast(`Created group "${name}"`, "ok"); await loadAll();
          } catch (err) { toast(err.message, "err"); }
        });
      },
    });
  }

  function openEditGroupModal(g) {
    const memberSet = new Set(g.screen_ids || []);
    openModal({
      title: `Edit Broadcast Group — ${g.name}`,
      size: "wide",
      bodyHtml: `
        <div class="form-field"><label>Group Name</label><input class="input" id="eg-name" value="${esc(g.name)}" /></div>
        <div class="form-field"><label>Screens (${memberSet.size} selected)</label>
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:6px;max-height:360px;overflow-y:auto;">
            ${state.screens.map(s => `<label class="day-check"><input type="checkbox" class="eg-cb" value="${esc(s.id)}" ${memberSet.has(s.id) ? "checked" : ""} /> ${esc(s.name)}</label>`).join("")}
          </div>
        </div>
      `,
      footerHtml: `<button class="btn-link-danger" id="eg-del" style="margin-right:auto;">Delete Group</button><button class="btn btn-gray" id="eg-cancel">Cancel</button><button class="btn btn-primary" id="eg-save">Save Group</button>`,
      onMount: (body, ft) => {
        ft.querySelector("#eg-cancel").addEventListener("click", closeModal);
        ft.querySelector("#eg-del").addEventListener("click", async () => {
          if (!(await confirmModal({ title: `Delete group "${g.name}"?`, message: "Screens will remain registered.", confirmLabel: "Delete Group", danger: true }))) return;
          try {
            await api(`/api/groups/${encodeURIComponent(g.key)}`, { method: "DELETE" });
            closeModal(); toast(`Deleted group "${g.name}"`, "ok"); await loadAll();
          } catch (err) { toast(err.message, "err"); }
        });
        ft.querySelector("#eg-save").addEventListener("click", async () => {
          const sids = Array.from(body.querySelectorAll(".eg-cb:checked")).map(c => c.value);
          try {
            await api(`/api/groups/${encodeURIComponent(g.key)}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: body.querySelector("#eg-name").value.trim(), screen_ids: sids }) });
            closeModal(); toast(`Saved group "${g.name}"`, "ok"); await loadAll();
          } catch (err) { toast(err.message, "err"); }
        });
      },
    });
  }

  function renderAlerts() {
    const el = document.getElementById("view-alerts");
    let bodyHtml = "";
    if (state.alertsTab === "types") {
      bodyHtml = `
        <div class="toolbar">
          <div class="toolbar-left"><span class="muted">Instant full-screen takeover alerts with Yodeck API v2 compatibility</span></div>
          <div class="toolbar-right">
            <button type="button" class="btn" id="al-new-btn">+ New Alert</button>
            <button type="button" class="btn btn-primary" id="al-wiz-btn">Broadcast Emergency Alert</button>
            <button type="button" class="btn btn-danger" id="al-clear-all">Stop All Active</button>
          </div>
        </div>
        <div class="yd-table-wrap">
          <table class="yd-table">
            <thead><tr><th>Alert</th><th>Headline</th><th>Target</th><th>Status</th><th style="text-align:right;">Actions</th></tr></thead>
            <tbody>
              ${state.alerts.length ? state.alerts.map(a => {
                const grp = a.target_group_id ? O.groupById(a.target_group_id) : null;
                const tgt = grp ? `${grp.name} (${grp.screen_ids.length} screens)` : `${(a.target_screen_ids || []).length} screen(s)`;
                const rem = a.active && a.end_time ? fmtHMS((Date.parse(a.end_time) - Date.now()) / 1000) : "";
                return `
                  <tr>
                    <td><strong>${esc(a.name)}</strong><div class="muted">ID <code>${a.id}</code></div></td>
                    <td>${esc(a.headline)}<div class="muted" style="word-break:break-all;">${esc(a.default_url)}</div><div class="muted" style="margin-top:3px;font-size:11.5px;">In: <strong>${esc(fmtTrans(a.enter_transition_type, a.enter_transition_ms))}</strong> &middot; Out: <strong>${esc(fmtTrans(a.exit_transition_type, a.exit_transition_ms))}</strong></div></td>
                    <td>${esc(tgt)}</td>
                    <td>${a.active ? `<span class="pill pill-red">ACTIVE${rem ? ` · ${rem}` : ""}</span>` : `<span class="pill pill-gray">Standby</span>`}</td>
                    <td style="text-align:right;white-space:nowrap;">
                      <button type="button" class="btn btn-sm" data-al-trans="${a.id}">Transitions</button>
                      <button type="button" class="btn btn-sm btn-primary" data-trig-wiz="${a.id}">Broadcast...</button>
                      ${a.active ? `<button type="button" class="btn btn-sm btn-danger" data-stop-one="${a.id}">Stop</button>` : ""}
                      <button type="button" class="btn btn-sm btn-danger" data-del-al="${a.id}">Delete</button>
                    </td>
                  </tr>`;
              }).join("") : `<tr><td colspan="5" class="muted" style="text-align:center;padding:28px;">No alert types configured yet. Click <strong>+ New Alert</strong> to add one.</td></tr>`}
            </tbody>
          </table>
        </div>`;
    } else if (state.alertsTab === "groups") {
      bodyHtml = `
        <div class="toolbar">
          <div class="toolbar-left"><span class="muted">Organize screens into broadcast and workspace groups</span></div>
          <div class="toolbar-right"><button type="button" class="btn btn-primary" id="grp-new-btn">+ New Group</button></div>
        </div>
        <div class="yd-table-wrap">
          <table class="yd-table">
            <thead><tr><th>Broadcast Group</th><th>API ID</th><th>Members</th><th style="text-align:right;">Actions</th></tr></thead>
            <tbody>
              ${state.groups.length ? state.groups.map(g => `
                <tr>
                  <td><strong>${esc(g.name)}</strong><div class="muted"><code>${esc(g.key)}</code></div></td>
                  <td><code>${g.id}</code></td>
                  <td><span class="pill pill-gray">${g.screen_ids.length} screen(s)</span></td>
                  <td style="text-align:right;"><button type="button" class="btn btn-sm" data-edit-grp="${esc(g.key)}">Edit Members</button></td>
                </tr>`).join("") : `<tr><td colspan="4" class="muted" style="text-align:center;padding:28px;">No groups yet. Click <strong>+ New Group</strong> to create one.</td></tr>`}
            </tbody>
          </table>
        </div>`;
    } else {
      bodyHtml = `
        <div class="card">
          <h3 class="card-title">Yodeck v2 Drop-In Compatibility Endpoints</h3>
          <div class="muted" style="line-height:2;">
            <div><code>POST /api/v2/emergency-alerts/{id}/broadcast</code> — Trigger any configured Emergency Alert by ID</div>
            <div><code>GET /api/v2/emergency-alerts/broadcasts/</code> — List active broadcasts</div>
            <div><code>DELETE /api/v2/emergency-alerts/broadcasts/</code> — Stop all active broadcasts</div>
            <div><code>GET /api/v2/screens/{screen_id}</code> — Live screen status lookup</div>
            <div><code>POST /api/v2/screens/push</code> — Instant WebSocket push to all players</div>
          </div>
        </div>`;
    }

    el.innerHTML = `
      <div class="underline-tabs">
        <button type="button" class="underline-tab ${state.alertsTab === "types" ? "active" : ""}" data-altab="types">Alert Types</button>
        <button type="button" class="underline-tab ${state.alertsTab === "groups" ? "active" : ""}" data-altab="groups">Broadcast Groups</button>
        <button type="button" class="underline-tab ${state.alertsTab === "api" ? "active" : ""}" data-altab="api">API v2 &amp; Integrations</button>
      </div>
      ${bodyHtml}
    `;
    el.querySelectorAll("[data-altab]").forEach(b => b.addEventListener("click", () => { state.alertsTab = b.dataset.altab; renderAlerts(); }));
    const na = el.querySelector("#al-new-btn"); if (na) na.addEventListener("click", openCreateAlertModal);
    const ng = el.querySelector("#grp-new-btn"); if (ng) ng.addEventListener("click", openCreateGroupModal);
    const wb = el.querySelector("#al-wiz-btn"); if (wb) wb.addEventListener("click", () => openBroadcastWizard(null));
    const ca = el.querySelector("#al-clear-all"); if (ca) ca.addEventListener("click", () => O.stopAllAlerts());
    el.querySelectorAll("[data-al-trans]").forEach(b => b.addEventListener("click", () => {
      const a = state.alerts.find(x => x.id === Number(b.dataset.alTrans)); if (a) openAlertTransitionsModal(a);
    }));
    el.querySelectorAll("[data-trig-wiz]").forEach(b => b.addEventListener("click", () => openBroadcastWizard(Number(b.dataset.trigWiz))));
    el.querySelectorAll("[data-stop-one]").forEach(b => b.addEventListener("click", async () => {
      try {
        await api(`/api/alerts/${b.dataset.stopOne}/stop`, { method: "POST" });
        toast("Stopped alert broadcast", "ok"); await loadAll();
      } catch (err) { toast(err.message, "err"); }
    }));
    el.querySelectorAll("[data-del-al]").forEach(b => b.addEventListener("click", async () => {
      const a = state.alerts.find(x => x.id === Number(b.dataset.delAl)); if (!a) return;
      if (!(await confirmModal({ title: `Delete alert "${a.name}"?`, message: "Removes this alert type permanently.", confirmLabel: "Delete Alert", danger: true }))) return;
      try {
        await api(`/api/alerts/${a.id}`, { method: "DELETE" });
        toast(`Deleted alert "${a.name}"`, "ok"); await loadAll();
      } catch (err) { toast(err.message, "err"); }
    }));
    el.querySelectorAll("[data-edit-grp]").forEach(b => b.addEventListener("click", () => {
      const g = state.groups.find(x => x.key === b.dataset.editGrp); if (g) openEditGroupModal(g);
    }));
  }

  O.views.renderSchedules = renderSchedules;
  O.views.renderAlerts = renderAlerts;
  O.openBroadcastWizard = openBroadcastWizard;
})();

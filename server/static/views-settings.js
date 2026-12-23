/* OnDeck — Settings & Fleet Health View (Fleet Health, Monitoring Alerts, Backups) */
(() => {
  "use strict";
  const O = window.OnDeck;
  const { state, esc, fmtBytes, fmtYodeckDate, isMIS, navigate, toast, api, confirmModal } = O;

  function healthChipsFor(sc) {
    const t = sc.telemetry || {};
    const chips = [];
    if (t.net_type === "wifi" && t.wifi_rssi_dbm != null) {
      const cls = t.wifi_rssi_dbm >= -65 ? "pill-green" : (t.wifi_rssi_dbm >= -75 ? "pill-amber" : "pill-red");
      chips.push(`<span class="pill ${cls}">${esc(t.wifi_band || "Wi-Fi")} ${t.wifi_rssi_dbm} dBm</span>`);
    } else if (t.net_type === "ethernet") {
      chips.push(`<span class="pill pill-gray">Ethernet</span>`);
    }
    if (t.cpu_temp_c != null) {
      const cls = t.cpu_temp_c >= 80 ? "pill-red" : (t.cpu_temp_c >= 72 ? "pill-amber" : "pill-green");
      chips.push(`<span class="pill ${cls}">${t.cpu_temp_c}°C</span>`);
    }
    if (t.disk_used_pct != null) {
      const freePct = Math.max(0, Math.round(100 - t.disk_used_pct));
      const cls = freePct < 10 ? "pill-red" : (freePct < 20 ? "pill-amber" : "pill-gray");
      chips.push(`<span class="pill ${cls}">${freePct}% disk free</span>`);
    }
    if (t.hdmi_connected === false) {
      chips.push(`<span class="pill pill-red">HDMI Off</span>`);
    } else if (t.hdmi_connected === true) {
      chips.push(`<span class="pill pill-green">HDMI OK</span>`);
    }
    return chips.join(" ");
  }

  async function loadMonitorData(el) {
    try {
      state.monitorData = await api("/api/admin/monitor-settings");
      if (state.view === "settings") renderSettings(el);
    } catch (err) { toast(`Could not load monitor settings: ${err.message}`, "err"); }
  }

  async function loadBackupsData(el) {
    try {
      state.backupsData = await api("/api/admin/backups");
      if (state.view === "settings") renderSettings(el);
    } catch (err) { toast(`Could not load backups: ${err.message}`, "err"); }
  }

  function renderFleetHealthTab() {
    const ondeck = state.screens.filter(s => s.player_mode === "ondeck");
    const online = ondeck.filter(s => s.status === "online");
    const latestVer = (state.monitorData && state.monitorData.latest_agent_version) || "";
    const weakWifi = ondeck.filter(s => (s.telemetry || {}).wifi_rssi_dbm != null && s.telemetry.wifi_rssi_dbm < -75);
    const hot = ondeck.filter(s => (s.telemetry || {}).cpu_temp_c != null && s.telemetry.cpu_temp_c >= 75);
    const lowDisk = ondeck.filter(s => (s.telemetry || {}).disk_used_pct != null && s.telemetry.disk_used_pct >= 85);
    const noHdmi = online.filter(s => (s.telemetry || {}).hdmi_connected === false);
    const outdated = latestVer ? ondeck.filter(s => s.agent_version && !String(s.agent_version).startsWith(latestVer)) : [];
    const offline = ondeck.filter(s => s.status !== "online");

    const rows = ondeck.slice().sort((a, b) => {
      const score = (s) => {
        if (s.status !== "online") return 0;
        const t = s.telemetry || {};
        if (t.hdmi_connected === false) return 1;
        if (t.cpu_temp_c >= 75 || t.disk_used_pct >= 85) return 2;
        if (t.wifi_rssi_dbm != null && t.wifi_rssi_dbm < -75) return 3;
        return 4;
      };
      return score(a) - score(b) || a.name.localeCompare(b.name);
    });

    return `
      <div class="telemetry-grid" style="margin-bottom:16px;">
        <div class="telemetry-chip"><div class="telemetry-chip-label">Offline OnDeck</div><div class="telemetry-chip-val" style="color:${offline.length ? "var(--red)" : "var(--green)"};">${offline.length}</div></div>
        <div class="telemetry-chip"><div class="telemetry-chip-label">Weak Wi-Fi (&lt;-75 dBm)</div><div class="telemetry-chip-val" style="color:${weakWifi.length ? "#d97706" : "inherit"};">${weakWifi.length}</div></div>
        <div class="telemetry-chip"><div class="telemetry-chip-label">High Temp (≥75°C)</div><div class="telemetry-chip-val" style="color:${hot.length ? "var(--red)" : "inherit"};">${hot.length}</div></div>
        <div class="telemetry-chip"><div class="telemetry-chip-label">Low Disk (&lt;15% free)</div><div class="telemetry-chip-val" style="color:${lowDisk.length ? "var(--red)" : "inherit"};">${lowDisk.length}</div></div>
        <div class="telemetry-chip"><div class="telemetry-chip-label">HDMI Disconnected</div><div class="telemetry-chip-val" style="color:${noHdmi.length ? "var(--red)" : "inherit"};">${noHdmi.length}</div></div>
        <div class="telemetry-chip"><div class="telemetry-chip-label">Agent Drift${latestVer ? ` (latest ${esc(latestVer)})` : ""}</div><div class="telemetry-chip-val">${outdated.length}</div></div>
      </div>

      <div class="yd-table-wrap">
        <table class="yd-table">
          <thead>
            <tr>
              <th>Screen</th>
              <th>Status</th>
              <th>Agent</th>
              <th>Network / Wi-Fi</th>
              <th>Health Telemetry</th>
              <th>Working Hours</th>
            </tr>
          </thead>
          <tbody>
            ${rows.map(s => {
              const t = s.telemetry || {};
              const drift = latestVer && s.agent_version && !String(s.agent_version).startsWith(latestVer);
              const netLabel = t.net_type === "wifi"
                ? `${esc(t.wifi_ssid || "Wi-Fi")} ${t.wifi_band ? `(${esc(t.wifi_band)})` : ""}`
                : (t.net_type === "ethernet" ? "Ethernet" : "—");
              const whSrc = s.working_hours_source && s.working_hours_source !== "none"
                ? `<span class="pill ${s.display_should_be_on === false ? "pill-amber" : "pill-blue"}">${s.display_should_be_on === false ? "Scheduled Off" : "Scheduled On"}</span>`
                : `<span class="muted">24/7</span>`;
              return `<tr>
                <td><button type="button" class="name-link" data-fh-open="${esc(s.id)}">${esc(s.name)}</button><div class="muted">${esc(s.ip || "—")}</div></td>
                <td><span class="status-pill"><span class="status-dot ${s.status === "online" ? "dot-green" : "dot-red"}"></span>${s.status === "online" ? "Online" : "Offline"}</span></td>
                <td><code>${esc(String(s.agent_version || "—").split(" ")[0])}</code> ${drift ? `<span class="pill pill-amber">Old</span>` : ""}</td>
                <td class="muted">${netLabel}</td>
                <td>${healthChipsFor(s) || `<span class="muted">Awaiting telemetry</span>`}</td>
                <td>${whSrc}</td>
              </tr>`;
            }).join("")}
          </tbody>
        </table>
      </div>
    `;
  }

  function renderMonitorTab() {
    const data = state.monitorData;
    if (!data) return `<div class="muted" style="padding:20px;">Loading monitoring settings...</div>`;
    const s = data.settings || {};
    const prioSet = new Set((s.priority_screen_ids || []).map(String));
    const history = data.history || [];

    return `
      <div class="card" style="margin-bottom:14px;">
        <h3 class="card-title"><span>Proactive Offline &amp; Health Alerts</span>
          <label class="toggle-switch"><input type="checkbox" id="mon-en" ${s.enabled ? "checked" : ""} /><span class="toggle-track"></span><span class="muted">${s.enabled ? "Enabled" : "Disabled"}</span></label>
        </h3>
        <div class="form-grid" style="grid-template-columns:repeat(auto-fit,minmax(190px,1fr));margin-bottom:12px;">
          <div class="form-field"><label>Offline threshold (min)</label><input type="number" class="input" id="mon-off-min" min="1" max="1440" value="${s.offline_threshold_min || 10}" /></div>
          <div class="form-field"><label>Repeat cooldown (min)</label><input type="number" class="input" id="mon-cool-min" min="5" max="1440" value="${s.cooldown_min || 60}" /></div>
          <div class="form-field"><label>High CPU temp alert (°C, 0=off)</label><input type="number" class="input" id="mon-temp" min="0" max="110" value="${s.alert_on_high_temp_c ?? 80}" /></div>
        </div>
        <div style="display:flex;gap:16px;flex-wrap:wrap;margin-bottom:14px;">
          <label class="day-check"><input type="checkbox" id="mon-hdmi" ${s.alert_on_hdmi_disconnect ? "checked" : ""} /> Alert on HDMI disconnect</label>
          <label class="day-check"><input type="checkbox" id="mon-drift" ${s.alert_on_agent_drift ? "checked" : ""} /> Alert on outdated agent version</label>
          <label class="day-check"><input type="checkbox" id="mon-prio-only" ${s.only_priority_screens ? "checked" : ""} /> Only alert for priority screens below</label>
        </div>

        <div class="yd-section-title">Webhook Delivery (Teams / Slack / Generic)</div>
        <div class="form-grid" style="grid-template-columns:1fr 180px;margin-bottom:12px;">
          <div class="form-field"><label>Webhook URL</label><input class="input" id="mon-wh-url" value="${esc(s.webhook_url || "")}" placeholder="https://outlook.office.com/webhook/..." /></div>
          <div class="form-field"><label>Format</label>
            <select class="select" id="mon-wh-fmt">
              <option value="teams" ${s.webhook_format === "teams" ? "selected" : ""}>Microsoft Teams</option>
              <option value="slack" ${s.webhook_format === "slack" ? "selected" : ""}>Slack</option>
              <option value="generic" ${s.webhook_format === "generic" ? "selected" : ""}>Generic JSON</option>
            </select>
          </div>
        </div>

        <div class="yd-section-title">Email (SMTP) Delivery</div>
        <div class="form-grid" style="grid-template-columns:repeat(auto-fit,minmax(190px,1fr));margin-bottom:12px;">
          <div class="form-field"><label>SMTP Host</label><input class="input" id="mon-smtp-host" value="${esc(s.smtp_host || "")}" placeholder="smtp.office365.com" /></div>
          <div class="form-field"><label>Port</label><input type="number" class="input" id="mon-smtp-port" value="${s.smtp_port || 587}" /></div>
          <div class="form-field"><label>From Address</label><input class="input" id="mon-smtp-from" value="${esc(s.smtp_from || "")}" placeholder="ondeck@domain.com" /></div>
          <div class="form-field"><label>To (comma-separated)</label><input class="input" id="mon-smtp-to" value="${esc(s.smtp_to || "")}" placeholder="mis@domain.com" /></div>
          <div class="form-field"><label>SMTP User</label><input class="input" id="mon-smtp-user" value="${esc(s.smtp_user || "")}" /></div>
          <div class="form-field"><label>SMTP Password ${s.has_smtp_password ? `<span class="pill pill-green">Stored</span>` : ""}</label><input type="password" class="input" id="mon-smtp-pw" placeholder="${s.has_smtp_password ? "Leave blank to keep stored" : "Optional"}" /></div>
        </div>
        <label class="day-check" style="margin-bottom:14px;"><input type="checkbox" id="mon-smtp-tls" ${s.smtp_tls !== false ? "checked" : ""} /> Use STARTTLS</label>

        <div class="yd-section-title">Priority Screens (${prioSet.size} selected)</div>
        <div class="day-checks" style="max-height:140px;overflow-y:auto;padding:8px;border:1px solid var(--border);border-radius:6px;margin-bottom:14px;">
          ${state.screens.filter(x => x.player_mode === "ondeck").map(x => `<label class="day-check"><input type="checkbox" class="mon-prio-cb" value="${esc(x.id)}" ${prioSet.has(String(x.id)) ? "checked" : ""} /> ${esc(x.name)}</label>`).join("")}
        </div>

        <div style="display:flex;gap:8px;align-items:center;">
          <button type="button" class="btn btn-primary" id="mon-save-btn">Save Alert Settings</button>
          <button type="button" class="btn" id="mon-test-btn">Send Test Alert</button>
        </div>
      </div>

      <div class="card">
        <h3 class="card-title">Recent Health Alert History</h3>
        ${history.length ? `<table class="yd-table"><thead><tr><th>Time</th><th>Event</th><th>Screen</th><th>Message</th></tr></thead><tbody>
          ${history.slice(0, 25).map(h => `<tr>
            <td class="muted">${esc(fmtYodeckDate(h.ts))}</td>
            <td><span class="pill ${h.event === "PROBLEM" ? "pill-red" : "pill-green"}">${esc(h.event)}</span></td>
            <td>${esc(h.screen_name || "")}</td>
            <td class="muted">${esc(h.message || "")}</td>
          </tr>`).join("")}
        </tbody></table>` : `<div class="muted">No health alert events recorded yet.</div>`}
      </div>
    `;
  }

  function renderBackupsTab() {
    const data = state.backupsData;
    if (!data) return `<div class="muted" style="padding:20px;">Loading backups...</div>`;
    const s = data.settings || {};
    const snaps = data.snapshots || [];

    return `
      <div class="card" style="margin-bottom:14px;">
        <h3 class="card-title"><span>Database &amp; Host Key Backups</span></h3>
        <p class="muted" style="margin:0 0 12px;">Archives include a WAL-safe online snapshot of <code>ondeck.db</code>, pinned SSH <code>ssh_known_hosts</code>, and metadata manifest. Download anytime or pull from an off-cluster K8s CronJob via <code>GET /api/admin/backup</code>.</p>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:16px;">
          <a class="btn btn-primary" href="/api/admin/backup" target="_blank">Download Fresh Backup (.tar.gz)</a>
          <button type="button" class="btn" id="bkp-run-btn">Save Snapshot Now</button>
        </div>
        <div style="display:flex;gap:16px;flex-wrap:wrap;align-items:flex-end;border-top:1px solid var(--border);padding-top:14px;">
          <label class="toggle-switch"><input type="checkbox" id="bkp-auto" ${s.auto_daily ? "checked" : ""} /><span class="toggle-track"></span><span>Auto-backup daily (in-PVC)</span></label>
          <div class="form-field" style="margin:0;width:140px;"><label>Retain count</label><input type="number" class="input" id="bkp-retain" min="1" max="90" value="${s.retain_count || 14}" /></div>
          <button type="button" class="btn btn-sm" id="bkp-save-btn">Save Policy</button>
          <span class="muted">Last run: ${s.last_run ? esc(fmtYodeckDate(s.last_run)) : "Never"}</span>
        </div>
      </div>

      <div class="card">
        <h3 class="card-title">Saved Snapshots (${snaps.length})</h3>
        ${snaps.length ? `<table class="yd-table"><thead><tr><th>Filename</th><th>Created</th><th>Size</th><th style="text-align:right;">Actions</th></tr></thead><tbody>
          ${snaps.map(x => `<tr>
            <td><code>${esc(x.filename)}</code></td>
            <td class="muted">${esc(fmtYodeckDate(x.created_at))}</td>
            <td class="muted">${fmtBytes(x.bytes)}</td>
            <td style="text-align:right;">
              <a class="btn btn-sm" href="/api/admin/backups/${encodeURIComponent(x.filename)}">Download</a>
              <button type="button" class="btn btn-sm btn-danger" data-bkp-del="${esc(x.filename)}">Delete</button>
            </td>
          </tr>`).join("")}
        </tbody></table>` : `<div class="muted">No saved snapshots yet. Click "Save Snapshot Now" to create one.</div>`}
      </div>
    `;
  }

  function renderSettings() {
    const el = document.getElementById("view-settings");
    if (!isMIS()) { el.innerHTML = `<div class="card">MIS access required.</div>`; return; }
    const tab = state.settingsTab || "health";
    if (!state.monitorData && (tab === "alerts" || tab === "health")) loadMonitorData(el);
    if (!state.backupsData && tab === "backups") loadBackupsData(el);

    let bodyHtml = "";
    if (tab === "health") bodyHtml = renderFleetHealthTab();
    else if (tab === "alerts") bodyHtml = renderMonitorTab();
    else bodyHtml = renderBackupsTab();

    el.innerHTML = `
      <div class="underline-tabs" style="margin-bottom:14px;">
        <button type="button" class="underline-tab orange ${tab === "health" ? "active" : ""}" data-stab="health">Fleet Health</button>
        <button type="button" class="underline-tab orange ${tab === "alerts" ? "active" : ""}" data-stab="alerts">Monitoring Alerts</button>
        <button type="button" class="underline-tab orange ${tab === "backups" ? "active" : ""}" data-stab="backups">Backups</button>
      </div>
      ${bodyHtml}
    `;

    el.querySelectorAll("[data-stab]").forEach(b => b.addEventListener("click", () => {
      state.settingsTab = b.dataset.stab;
      O.syncUrlHash && O.syncUrlHash(true);
      renderSettings();
    }));
    el.querySelectorAll("[data-fh-open]").forEach(b => b.addEventListener("click", () => navigate("screens", { selectedScreenId: b.dataset.fhOpen, screenTab: "status" })));

    const monSave = el.querySelector("#mon-save-btn");
    if (monSave) monSave.addEventListener("click", async () => {
      const payload = {
        enabled: el.querySelector("#mon-en").checked,
        offline_threshold_min: parseInt(el.querySelector("#mon-off-min").value, 10) || 10,
        cooldown_min: parseInt(el.querySelector("#mon-cool-min").value, 10) || 60,
        alert_on_high_temp_c: parseInt(el.querySelector("#mon-temp").value, 10) || 0,
        alert_on_hdmi_disconnect: el.querySelector("#mon-hdmi").checked,
        alert_on_agent_drift: el.querySelector("#mon-drift").checked,
        only_priority_screens: el.querySelector("#mon-prio-only").checked,
        priority_screen_ids: Array.from(el.querySelectorAll(".mon-prio-cb:checked")).map(x => x.value),
        webhook_url: el.querySelector("#mon-wh-url").value.trim(),
        webhook_format: el.querySelector("#mon-wh-fmt").value,
        smtp_host: el.querySelector("#mon-smtp-host").value.trim(),
        smtp_port: parseInt(el.querySelector("#mon-smtp-port").value, 10) || 587,
        smtp_tls: el.querySelector("#mon-smtp-tls").checked,
        smtp_user: el.querySelector("#mon-smtp-user").value.trim(),
        smtp_from: el.querySelector("#mon-smtp-from").value.trim(),
        smtp_to: el.querySelector("#mon-smtp-to").value.trim(),
      };
      const pwVal = el.querySelector("#mon-smtp-pw").value;
      if (pwVal) payload.smtp_password = pwVal;
      try {
        await api("/api/admin/monitor-settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
        toast("Saved monitoring alert settings", "ok");
        await loadMonitorData(el);
      } catch (err) { toast(`Save failed: ${err.message}`, "err"); }
    });

    const monTest = el.querySelector("#mon-test-btn");
    if (monTest) monTest.addEventListener("click", async () => {
      try {
        const res = await api("/api/admin/monitor-settings/test", { method: "POST" });
        toast(res.ok ? "Test alert delivered!" : `Test failed: ${JSON.stringify(res.delivery)}`, res.ok ? "ok" : "err");
      } catch (err) { toast(`Test failed: ${err.message}`, "err"); }
    });

    const bkpRun = el.querySelector("#bkp-run-btn");
    if (bkpRun) bkpRun.addEventListener("click", async () => {
      bkpRun.disabled = true;
      try {
        const snap = await api("/api/admin/backups/run", { method: "POST" });
        toast(`Saved snapshot ${snap.filename}`, "ok");
        await loadBackupsData(el);
      } catch (err) { toast(`Backup failed: ${err.message}`, "err"); }
      finally { bkpRun.disabled = false; }
    });

    const bkpSave = el.querySelector("#bkp-save-btn");
    if (bkpSave) bkpSave.addEventListener("click", async () => {
      try {
        await api("/api/admin/backups/settings", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            auto_daily: el.querySelector("#bkp-auto").checked,
            retain_count: parseInt(el.querySelector("#bkp-retain").value, 10) || 14,
          }),
        });
        toast("Saved backup policy", "ok");
        await loadBackupsData(el);
      } catch (err) { toast(`Save failed: ${err.message}`, "err"); }
    });

    el.querySelectorAll("[data-bkp-del]").forEach(b => b.addEventListener("click", async () => {
      const fn = b.dataset.bkpDel;
      if (!(await confirmModal({ title: "Delete backup?", message: `Delete snapshot ${fn}?`, confirmLabel: "Delete", danger: true }))) return;
      try {
        await api(`/api/admin/backups/${encodeURIComponent(fn)}`, { method: "DELETE" });
        toast(`Deleted ${fn}`, "ok");
        await loadBackupsData(el);
      } catch (err) { toast(err.message, "err"); }
    }));
  }

  O.views.renderSettings = renderSettings;
  O.healthChipsFor = healthChipsFor;
})();

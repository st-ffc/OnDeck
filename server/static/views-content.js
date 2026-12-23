/* OnDeck — Yodeck-Faithful Media, Playlists (Filmstrip + Folder), and 4-Zone Layout Editor */
(() => {
  "use strict";
  const O = window.OnDeck;
  const { state, esc, safeHttpUrl, fmtBytes, fmtDur, fmtHMS, shortDate, isMediaExpired, navigate, toast, api, openModal, closeModal, confirmModal, closeAllActionMenus, loadAll } = O;

  const DAY_LETTERS = O.DAY_LETTERS || ["M", "T", "W", "T", "F", "S", "S"];

  function playlistUsageCount(mediaId) {
    return state.playlists.filter(p => (p.items || []).some(it => it.media_id === mediaId)).length;
  }
  function layoutUsageCount(playlistId) {
    return state.shows.filter(sh => (sh.regions || []).some(r => r.playlist_id === playlistId)).length;
  }
  function screenUsageCount(showId) {
    const ids = new Set();
    state.screens.forEach(s => { if (s.default_show_id === showId) ids.add(s.id); });
    state.schedules.forEach(r => { if (r.show_id === showId) ids.add(r.screen_id); });
    return ids.size;
  }
  function playlistTotalDuration(pl) {
    const map = Object.fromEntries(state.media.map(m => [m.id, m]));
    return (pl.items || []).reduce((sum, it) => {
      if (it.duration > 0) return sum + Number(it.duration);
      const m = map[it.media_id];
      if (!m) return sum;
      if (m.type === "video" && m.duration > 0) return sum + Number(m.duration);
      return sum + (m.type === "url" ? 15 : (m.type === "image" ? 10 : 0));
    }, 0);
  }

  const TRANSITION_OPTIONS = [
    ["none", "None (Cut)"],
    ["fade", "Cross Fade"],
    ["dip_to_black", "Dip to Black"],
    ["slide_left", "Slide Left"],
    ["slide_right", "Slide Right"],
    ["slide_up", "Slide Up"],
    ["zoom", "Zoom Fade"],
  ];
  const TRANSITION_DURATIONS = [
    [300, "0.3s"],
    [500, "0.5s"],
    [800, "0.8s"],
    [1000, "1.0s"],
    [1500, "1.5s"],
    [2000, "2.0s"],
  ];
  function defaultItemDuration(m) {
    if (!m) return 10;
    if (m.type === "url") return 15;
    if (m.type === "image") return 10;
    return -1;
  }
  function parseDurationSecs(raw, mediaType) {
    const cleaned = String(raw ?? "").trim().replace(/\s*(secs?|s)$/i, "").trim();
    if (cleaned) {
      const n = parseInt(cleaned, 10);
      if (Number.isFinite(n) && n >= 1) return Math.min(86400, n);
    }
    if (mediaType === "url") return 15;
    if (mediaType === "image") return 10;
    return -1;
  }
  function isoToLocalInput(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso).slice(0, 16);
    const pad = n => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }
  function localInputToIso(val) {
    if (!val) return null;
    return `${val}:00`;
  }

  function openMediaLightbox(m) {
    const su = m.type === "url" ? safeHttpUrl(m.url) : "";
    const inner = m.type === "video"
      ? `<video controls autoplay src="/media/${encodeURIComponent(m.id)}" style="width:100%;max-height:66vh;background:#000;border-radius:6px;"></video>`
      : m.type === "image"
      ? `<img src="/media/${encodeURIComponent(m.id)}" style="width:100%;max-height:66vh;object-fit:contain;background:#0f172a;border-radius:6px;" />`
      : su
      ? `<div style="width:100%;height:62vh;"><iframe src="${esc(su)}" sandbox="allow-scripts allow-same-origin allow-forms" referrerpolicy="no-referrer" style="width:100%;height:100%;border:0;border-radius:6px;background:#fff;"></iframe></div>`
      : `<div class="muted" style="padding:24px;text-align:center;">Invalid URL</div>`;
    openModal({
      title: `Preview — ${m.name}`,
      size: "wide",
      bodyHtml: inner,
      footerHtml: `<button class="btn btn-gray" id="lb-close">Close</button>`,
      onMount: (_b, ft) => ft.querySelector("#lb-close").addEventListener("click", closeModal),
      onClose: () => {
        document.querySelectorAll("#modal-body video").forEach(v => { try { v.pause(); v.removeAttribute("src"); v.load(); } catch {} });
      },
    });
  }

  function openAddToPlaylistModal(mediaIds) {
    openModal({
      title: `Add ${mediaIds.length} Item(s) to Playlist`,
      size: "sm",
      bodyHtml: `<div class="form-field"><label>Select Playlist</label><select class="select" id="atp-sel">${state.playlists.map(p => `<option value="${esc(p.id)}">${esc(p.name)} (${p.items.length} items)</option>`).join("")}</select></div>`,
      footerHtml: `<button class="btn btn-gray" id="atp-cancel">Cancel</button><button class="btn btn-primary" id="atp-ok">Add to Playlist</button>`,
      onMount: (body, ft) => {
        ft.querySelector("#atp-cancel").addEventListener("click", closeModal);
        ft.querySelector("#atp-ok").addEventListener("click", async () => {
          const pl = state.playlists.find(p => p.id === body.querySelector("#atp-sel").value);
          if (!pl) return;
          const items = (pl.items || []).slice();
          mediaIds.forEach(mid => {
            const m = state.media.find(x => x.id === mid);
            if (m) items.push({ order: items.length, media_id: m.id, type: m.type === "video" ? "anyvideo" : m.type, duration: m.type === "image" ? 10 : -1 });
          });
          try {
            await api(`/api/playlists/${encodeURIComponent(pl.id)}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: pl.name, shuffle: pl.shuffle, items }) });
            closeModal(); toast(`Added ${mediaIds.length} item(s) to "${pl.name}"`, "ok"); await loadAll();
          } catch (err) { toast(err.message, "err"); }
        });
      },
    });
  }

  // -------------------------------------------------------------------------
  // MEDIA LIBRARY
  // -------------------------------------------------------------------------
  function renderMedia() {
    const el = document.getElementById("view-media");
    if (state.editingMediaId) { renderMediaDetail(el); return; }

    const q = state.mediaSearch.trim().toLowerCase();
    const selFolder = state.mediaFolder || "__all__";
    let list = state.media.filter(m => {
      if (state.mediaType && m.type !== state.mediaType) return false;
      if (selFolder === "__unfiled__" && (m.folder || "")) return false;
      if (selFolder !== "__all__" && selFolder !== "__unfiled__" && (m.folder || "") !== selFolder) return false;
      if (state.mediaExpiredOnly && !isMediaExpired(m)) return false;
      if (state.mediaUnusedOnly && (m.usage_count ?? playlistUsageCount(m.id)) > 0) return false;
      if (!q) return true;
      return [m.name, m.id, m.url, m.folder, (m.tags || []).join(" ")].join(" ").toLowerCase().includes(q);
    });
    list = list.slice().sort((a, b) => {
      if (state.mediaSort === "size") return (b.bytes || 0) - (a.bytes || 0);
      if (state.mediaSort === "created") return String(b.created_at || "").localeCompare(String(a.created_at || ""));
      if (state.mediaSort === "type") return (a.type || "").localeCompare(b.type || "") || (a.name || "").localeCompare(b.name || "");
      return (a.name || "").localeCompare(b.name || "");
    });

    const addLabel = state.mediaType === "image" ? "Add Image" : state.mediaType === "video" ? "Add Video" : state.mediaType === "url" ? "Add Web Page" : "Add Media";
    const expCount = state.media.filter(isMediaExpired).length;
    const unusedList = state.media.filter(m => (m.usage_count ?? playlistUsageCount(m.id)) === 0);
    const unusedCount = unusedList.length;
    const unusedBytes = unusedList.reduce((acc, m) => acc + (Number(m.bytes) || 0), 0);
    const folderList = Array.isArray(state.mediaFolders) ? state.mediaFolders : [];
    const unfiledCnt = state.media.filter(m => !(m.folder || "")).length;
    const allChecked = list.length > 0 && list.every(m => state.mediaSelected.has(m.id));
    const selCount = state.mediaSelected.size;

    let bodyHtml = "";
    if (state.mediaViewMode === "list") {
      bodyHtml = `
        <div class="yd-table-wrap">
          <table class="yd-table">
            <thead>
              <tr>
                <th style="width:36px;"><input type="checkbox" class="yd-check" id="med-check-all" ${allChecked ? "checked" : ""} /></th>
                <th style="width:74px;">Preview</th>
                <th>Name</th>
                <th>Type</th>
                <th>Duration / Size</th>
                <th>Modified</th>
                <th>Used In</th>
                <th style="width:52px;text-align:right;">Actions</th>
              </tr>
            </thead>
            <tbody>
              ${list.length ? list.map(m => {
                const isSel = state.mediaSelected.has(m.id);
                const exp = isMediaExpired(m);
                const useCnt = playlistUsageCount(m.id);
                return `
                  <tr class="${isSel ? "row-selected" : ""}">
                    <td><input type="checkbox" class="yd-check med-row-cb" data-mid="${esc(m.id)}" ${isSel ? "checked" : ""} /></td>
                    <td>${m.type === "url" ? `<span class="pill pill-blue">URL</span>` : `<img src="/media/${encodeURIComponent(m.id)}/thumb" loading="lazy" style="width:58px;height:34px;object-fit:cover;border-radius:4px;cursor:pointer;" data-prev-mid="${esc(m.id)}" />`}</td>
                    <td>
                      <button type="button" class="name-link ${exp ? "is-expired" : ""}" data-edit-mid="${esc(m.id)}">${esc(m.name)}</button>
                      <div style="display:flex;gap:4px;margin-top:3px;flex-wrap:wrap;">
                        ${exp ? `<span class="pill pill-red">Expired ${esc(shortDate(m.valid_before))}</span>` : (m.valid_before ? `<span class="pill pill-amber">Exp ${esc(shortDate(m.valid_before))}</span>` : "")}
                        ${(m.valid_slots || []).length ? `<span class="pill pill-blue">Daypart</span>` : ""}
                      </div>
                    </td>
                    <td><span class="pill pill-gray">${esc(m.type)}</span></td>
                    <td class="muted">${m.type === "url" ? esc((m.url || "").replace(/^https?:\/\//, "").slice(0, 28)) : `${m.duration ? fmtDur(m.duration) + " · " : ""}${fmtBytes(m.bytes)}`}</td>
                    <td class="muted">${esc(shortDate(m.created_at))}</td>
                    <td><button type="button" class="orange-link" data-usage-mid="${esc(m.id)}">${(m.usage_count ?? useCnt) > 0 ? `${m.usage_count ?? useCnt} ref(s)` : `<span class="muted">Unused</span>`}</button></td>
                    <td style="text-align:right;">
                      <div class="action-menu-wrap">
                        <button type="button" class="btn-icon-dots" data-menu-toggle>&#8942;</button>
                        <div class="action-menu-dropdown hidden">
                          <button type="button" class="action-menu-item" data-mact="edit" data-mid="${esc(m.id)}">Edit</button>
                          <button type="button" class="action-menu-item" data-mact="preview" data-mid="${esc(m.id)}">Preview</button>
                          <button type="button" class="action-menu-item" data-mact="addpl" data-mid="${esc(m.id)}">Add to Playlist</button>
                          <div class="action-menu-divider"></div>
                          <button type="button" class="action-menu-item danger" data-mact="delete" data-mid="${esc(m.id)}">Delete</button>
                        </div>
                      </div>
                    </td>
                  </tr>`;
              }).join("") : `<tr><td colspan="8" class="muted" style="text-align:center;padding:28px;">No media matches your filter.</td></tr>`}
            </tbody>
          </table>
        </div>`;
    } else {
      bodyHtml = `<div class="media-grid">` + list.map(m => {
        const isSel = state.mediaSelected.has(m.id);
        const exp = isMediaExpired(m);
        const thumb = m.type === "url"
          ? `<div class="media-thumb-url"><span>${esc((m.url || "").replace(/^https?:\/\//, "").slice(0, 26))}</span></div>`
          : `<img src="/media/${encodeURIComponent(m.id)}/thumb" loading="lazy" alt="${esc(m.name)}" />`;
        return `
          <div class="media-card ${isSel ? "row-selected" : ""}">
            <div class="media-thumb" data-edit-mid="${esc(m.id)}">
              <label class="monitor-card-check" onclick="event.stopPropagation();"><input type="checkbox" class="yd-check med-row-cb" data-mid="${esc(m.id)}" ${isSel ? "checked" : ""} /></label>
              ${thumb}
              <span class="media-type-badge">${esc(m.type)}</span>
              ${exp ? `<span class="expired-ribbon">Expired</span>` : ""}
              ${m.type === "video" && m.duration ? `<span class="media-dur-badge">${fmtDur(m.duration)}</span>` : ""}
            </div>
            <div class="media-info">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:4px;">
                <button type="button" class="media-name name-link ${exp ? "is-expired" : ""}" style="flex:1;min-width:0;" data-edit-mid="${esc(m.id)}">${esc(m.name)}</button>
                <div class="action-menu-wrap">
                  <button type="button" class="btn-icon-dots" data-menu-toggle>&#8942;</button>
                  <div class="action-menu-dropdown hidden">
                    <button type="button" class="action-menu-item" data-mact="edit" data-mid="${esc(m.id)}">Edit</button>
                    <button type="button" class="action-menu-item" data-mact="preview" data-mid="${esc(m.id)}">Preview</button>
                    <button type="button" class="action-menu-item" data-mact="addpl" data-mid="${esc(m.id)}">Add to Playlist</button>
                    <div class="action-menu-divider"></div>
                    <button type="button" class="action-menu-item danger" data-mact="delete" data-mid="${esc(m.id)}">Delete</button>
                  </div>
                </div>
              </div>
              <div class="muted">${m.type === "url" ? "Web URL" : fmtBytes(m.bytes)} &middot; ${playlistUsageCount(m.id)} pl</div>
            </div>
          </div>`;
      }).join("") + `</div>`;
    }

    el.innerHTML = `
      <div class="toolbar">
        <div class="toolbar-left">
          <div class="search-wrap"><input type="search" class="input" id="med-search" placeholder="Search media..." value="${esc(state.mediaSearch)}" style="width:240px;" />${O.searchIconSvg()}</div>
          <button type="button" class="filter-pill ${state.mediaExpiredOnly ? "active" : ""}" id="med-exp-toggle">Expired (${expCount})</button>
          <button type="button" class="filter-pill ${state.mediaUnusedOnly ? "active" : ""}" id="med-unused-toggle" title="Unused across playlists, layouts, schedules, and screens">Unused (${unusedCount}${unusedBytes ? ` · ${fmtBytes(unusedBytes)}` : ""})</button>
        </div>
        <div class="toolbar-right">
          <select class="select" id="med-sort">
            <option value="name" ${state.mediaSort === "name" ? "selected" : ""}>Sort: Name</option>
            <option value="created" ${state.mediaSort === "created" ? "selected" : ""}>Sort: Modified</option>
            <option value="size" ${state.mediaSort === "size" ? "selected" : ""}>Sort: Size</option>
            <option value="type" ${state.mediaSort === "type" ? "selected" : ""}>Sort: Type</option>
          </select>
          <div class="segmented">
            <button type="button" id="med-mode-list" class="${state.mediaViewMode === "list" ? "active" : ""}">&#9776;</button>
            <button type="button" id="med-mode-grid" class="${state.mediaViewMode === "grid" ? "active" : ""}">&#9638;</button>
          </div>
          <button type="button" class="btn btn-icon" id="med-refresh" title="Refresh">&#8635;</button>
        </div>
      </div>

      <div class="filter-pills">
        ${[["", `All Media (${state.media.length})`], ["image", `Images (${state.media.filter(m => m.type === "image").length})`], ["video", `Videos (${state.media.filter(m => m.type === "video").length})`], ["url", `Web Pages (${state.media.filter(m => m.type === "url").length})`]].map(([t, l]) =>
          `<button type="button" class="filter-pill ${state.mediaType === t ? "active" : ""}" data-mt="${t}">${l}</button>`).join("")}
      </div>

      <div class="filter-pills" style="margin-top:6px;align-items:center;">
        <span class="muted" style="font-size:11.5px;margin-right:4px;">Folders:</span>
        <button type="button" class="filter-pill ${selFolder === "__all__" ? "active" : ""}" data-mfolder="__all__">All</button>
        <button type="button" class="filter-pill ${selFolder === "__unfiled__" ? "active" : ""}" data-mfolder="__unfiled__">Unfiled (${unfiledCnt})</button>
        ${folderList.map(f => `<span style="display:inline-flex;align-items:center;gap:2px;"><button type="button" class="filter-pill ${selFolder === f.name ? "active" : ""}" data-mfolder="${esc(f.name)}">${esc(f.name)} (${f.count || 0})</button>${selFolder === f.name ? `<button type="button" class="btn btn-sm btn-ghost" data-del-folder="${esc(f.name)}" title="Delete folder (keeps media)" style="padding:2px 4px;color:var(--red);">&times;</button>` : ""}</span>`).join("")}
        <button type="button" class="btn btn-sm" id="med-new-folder">+ Folder</button>
      </div>

      ${bodyHtml}

      <div class="bottom-action-bar">
        <div class="bottom-action-left">
          <button type="button" class="btn btn-primary" id="med-add-btn">${addLabel}</button>
          <div class="action-menu-wrap">
            <button type="button" class="btn" data-menu-toggle data-menu-dir="up" ${selCount === 0 ? "disabled" : ""}>Actions${selCount ? ` (${selCount})` : ""}</button>
            <div class="action-menu-dropdown align-left open-up hidden">
              <button type="button" class="action-menu-item" data-mbulk="addpl">Add to Playlist...</button>
              <button type="button" class="action-menu-item" data-mbulk="movefolder">Move to Folder...</button>
              <div class="action-menu-divider"></div>
              <button type="button" class="action-menu-item danger" data-mbulk="delete">Delete Selected</button>
            </div>
          </div>
        </div>
        <span class="muted">${list.length} items (drop files anywhere to upload)</span>
      </div>
    `;

    O.wireMenuToggles && O.wireMenuToggles(el);
    el.querySelector("#med-search").addEventListener("input", (e) => {
      const pos = e.target.selectionStart;
      state.mediaSearch = e.target.value; renderMedia();
      const inp = el.querySelector("#med-search"); inp.focus();
      if (pos !== null) inp.setSelectionRange(pos, pos);
    });
    el.querySelector("#med-exp-toggle").addEventListener("click", () => { state.mediaExpiredOnly = !state.mediaExpiredOnly; renderMedia(); });
    el.querySelector("#med-unused-toggle").addEventListener("click", () => { state.mediaUnusedOnly = !state.mediaUnusedOnly; renderMedia(); });
    el.querySelectorAll("[data-mfolder]").forEach(b => b.addEventListener("click", () => { state.mediaFolder = b.dataset.mfolder; renderMedia(); }));
    const nfBtn = el.querySelector("#med-new-folder");
    if (nfBtn) nfBtn.addEventListener("click", async () => {
      openModal({
        title: "New Media Folder",
        size: "sm",
        bodyHtml: `<div class="form-field"><label>Folder Name</label><input class="input" id="nf-name" placeholder="e.g. Buffet, Holidays, Slot Promos" maxlength="64" /></div>`,
        footerHtml: `<button type="button" class="btn btn-gray" id="nf-cancel">Cancel</button><button type="button" class="btn btn-primary" id="nf-create">Create Folder</button>`,
        onMount: (b, f) => {
          const inp = b.querySelector("#nf-name"); inp.focus();
          f.querySelector("#nf-cancel").addEventListener("click", closeModal);
          f.querySelector("#nf-create").addEventListener("click", async () => {
            const name = inp.value.trim(); if (!name) return;
            try { await api("/api/media-folders", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) }); closeModal(); state.mediaFolder = name; toast(`Created folder "${name}"`, "ok"); await loadAll(); }
            catch (err) { toast(err.message, "err"); }
          });
        },
      });
    });
    el.querySelectorAll("[data-del-folder]").forEach(b => b.addEventListener("click", async () => {
      const fn = b.dataset.delFolder;
      if (!(await confirmModal({ title: `Delete folder "${fn}"?`, message: "Media inside this folder will be moved to Unfiled (nothing is deleted).", confirmLabel: "Delete Folder" }))) return;
      try { await api(`/api/media-folders/${encodeURIComponent(fn)}`, { method: "DELETE" }); state.mediaFolder = "__all__"; toast(`Deleted folder "${fn}"`, "ok"); await loadAll(); }
      catch (err) { toast(err.message, "err"); }
    }));
    el.querySelectorAll("[data-usage-mid]").forEach(b => b.addEventListener("click", async () => {
      const mid = b.dataset.usageMid;
      try {
        const u = await api(`/api/media/${encodeURIComponent(mid)}/usage`);
        const sec = (lbl, arr) => arr && arr.length ? `<div style="margin-bottom:10px;"><strong>${lbl} (${arr.length})</strong><ul style="margin:4px 0 0 18px;">${arr.map(x => `<li>${esc(x.name || x.id)}</li>`).join("")}</ul></div>` : "";
        const html = u.total_refs
          ? sec("Playlists", u.playlists) + sec("Layouts", u.shows) + sec("Schedule Rules", u.schedules) + sec("Screens", u.screens) + sec("Active Takeovers", u.takeovers)
          : `<div class="muted">This media asset is not currently referenced anywhere and is safe to delete.</div>`;
        openModal({
          title: `Where Used — ${u.name}`,
          bodyHtml: html,
          footerHtml: `<button type="button" class="btn btn-primary" id="wu-close">Close</button>`,
          onMount: (_b, f) => f.querySelector("#wu-close").addEventListener("click", closeModal),
        });
      } catch (err) { toast(err.message, "err"); }
    }));
    el.querySelector("#med-sort").addEventListener("change", (e) => { state.mediaSort = e.target.value; renderMedia(); });
    el.querySelector("#med-mode-list").addEventListener("click", () => { state.mediaViewMode = "list"; renderMedia(); });
    el.querySelector("#med-mode-grid").addEventListener("click", () => { state.mediaViewMode = "grid"; renderMedia(); });
    el.querySelector("#med-refresh").addEventListener("click", () => loadAll());
    el.querySelector("#med-add-btn").addEventListener("click", () => openAddMediaModal(state.mediaType === "url" ? "url" : "upload"));
    el.querySelectorAll("[data-mt]").forEach(b => b.addEventListener("click", () => navigate("media", { mediaType: b.dataset.mt })));
    const allCb = el.querySelector("#med-check-all");
    if (allCb) allCb.addEventListener("change", () => { list.forEach(m => allCb.checked ? state.mediaSelected.add(m.id) : state.mediaSelected.delete(m.id)); renderMedia(); });
    el.querySelectorAll(".med-row-cb").forEach(cb => cb.addEventListener("change", () => { cb.checked ? state.mediaSelected.add(cb.dataset.mid) : state.mediaSelected.delete(cb.dataset.mid); renderMedia(); }));
    el.querySelectorAll("[data-edit-mid]").forEach(b => b.addEventListener("click", () => navigate("media", { editingMediaId: b.dataset.editMid })));
    el.querySelectorAll("[data-prev-mid]").forEach(b => b.addEventListener("click", () => { const m = state.media.find(x => x.id === b.dataset.prevMid); if (m) openMediaLightbox(m); }));
    el.querySelectorAll("[data-mact]").forEach(item => item.addEventListener("click", async () => {
      const m = state.media.find(x => x.id === item.dataset.mid); closeAllActionMenus(); if (!m) return;
      if (item.dataset.mact === "edit") navigate("media", { editingMediaId: m.id });
      else if (item.dataset.mact === "preview") openMediaLightbox(m);
      else if (item.dataset.mact === "addpl") openAddToPlaylistModal([m.id]);
      else if (item.dataset.mact === "delete") await deleteMediaItem(m);
    }));
    el.querySelectorAll("[data-mbulk]").forEach(item => item.addEventListener("click", async () => {
      const ids = Array.from(state.mediaSelected); closeAllActionMenus(); if (!ids.length) return;
      if (item.dataset.mbulk === "addpl") return openAddToPlaylistModal(ids);
      if (item.dataset.mbulk === "movefolder") {
        const fopts = (state.mediaFolders || []).map(f => `<option value="${esc(f.name)}">${esc(f.name)}</option>`).join("");
        openModal({
          title: `Move ${ids.length} item(s) to Folder`,
          size: "sm",
          bodyHtml: `<div class="form-field"><label>Folder</label><select class="select" id="mf-sel"><option value="">(Unfiled)</option>${fopts}</select></div>`,
          footerHtml: `<button type="button" class="btn btn-gray" id="mf-cancel">Cancel</button><button type="button" class="btn btn-primary" id="mf-go">Move</button>`,
          onMount: (b, f) => {
            f.querySelector("#mf-cancel").addEventListener("click", closeModal);
            f.querySelector("#mf-go").addEventListener("click", async () => {
              const folder = b.querySelector("#mf-sel").value;
              try { await api("/api/media/bulk-move", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ media_ids: ids, folder }) }); closeModal(); state.mediaSelected.clear(); toast(`Moved ${ids.length} item(s) to ${folder || "Unfiled"}`, "ok"); await loadAll(); }
              catch (err) { toast(err.message, "err"); }
            });
          },
        });
        return;
      }
      const ok = await confirmModal({ title: `Delete ${ids.length} media item(s)?`, message: "Items used in playlists will be removed from those playlists as well.", confirmLabel: `Delete ${ids.length}`, danger: true });
      if (!ok) return;
      try {
        for (const id of ids) { await api(`/api/media/${encodeURIComponent(id)}?force=true`, { method: "DELETE" }); state.mediaSelected.delete(id); }
        toast(`Deleted ${ids.length} media item(s)`, "ok"); await loadAll();
      } catch (err) { toast(`Delete failed: ${err.message}`, "err"); }
    }));
  }

  async function deleteMediaItem(m) {
    const uses = state.playlists.filter(p => (p.items || []).some(it => it.media_id === m.id));
    const ok = await confirmModal({
      title: `Delete "${m.name}"?`,
      message: uses.length ? `This media is used in ${uses.length} playlist(s): ${uses.map(p => p.name).join(", ")}. Delete and remove it from those playlists?` : `Permanently delete "${m.name}" from OnDeck?`,
      confirmLabel: "Delete Media",
      danger: true,
    });
    if (!ok) return;
    try {
      await api(`/api/media/${encodeURIComponent(m.id)}${uses.length ? "?force=true" : ""}`, { method: "DELETE" });
      state.mediaSelected.delete(m.id);
      if (state.editingMediaId === m.id) { state.editingMediaId = null; state.mediaDraft = null; }
      toast(`Deleted "${m.name}"`, "ok"); await loadAll();
    } catch (err) { toast(`Delete failed: ${err.message}`, "err"); }
  }

  function renderMediaDetail(el) {
    const m = state.media.find(x => x.id === state.editingMediaId);
    if (!m) { state.editingMediaId = null; renderMedia(); return; }
    if (!state.mediaDraft || state.mediaDraft.id !== m.id) {
      state.mediaDraft = {
        id: m.id,
        name: m.name || "",
        url: m.url || "",
        folder: m.folder || "",
        tags_text: (m.tags || []).join(", "),
        avail_enabled: Boolean(m.valid_after || m.valid_before || (m.valid_slots && m.valid_slots.length)),
        from_local: isoToLocalInput(m.valid_after),
        to_local: isoToLocalInput(m.valid_before),
        non_expiring: !m.valid_before,
        slots: JSON.parse(JSON.stringify(m.valid_slots || [])),
      };
    }
    const d = state.mediaDraft;
    const refs = state.playlists.filter(p => (p.items || []).some(it => it.media_id === m.id));
    const safeUrl = m.type === "url" ? safeHttpUrl(m.url) : "";
    const previewHtml = m.type === "video"
      ? `<video controls src="/media/${encodeURIComponent(m.id)}" style="width:100%;height:100%;object-fit:contain;"></video>`
      : m.type === "image"
      ? `<img src="/media/${encodeURIComponent(m.id)}" alt="${esc(m.name)}" />`
      : safeUrl
      ? `<iframe src="${esc(safeUrl)}" sandbox="allow-scripts allow-same-origin allow-forms" referrerpolicy="no-referrer" style="background:#fff;"></iframe>`
      : `<div class="muted" style="padding:18px;text-align:center;">Invalid URL</div>`;

    let tabHtml = "";
    if (state.mediaTab === "basic") {
      tabHtml = `
        <div class="yd-form-row"><div class="yd-form-label">Name*</div><input class="input" id="md-name" value="${esc(d.name)}" /></div>
        ${m.type === "url" ? `<div class="yd-form-row"><div class="yd-form-label">Web Page URL*</div><input class="input" id="md-url" value="${esc(d.url)}" /></div>` : ""}
        <div class="yd-form-row"><div class="yd-form-label">Folder</div><input class="input" id="md-folder" list="md-folder-list" value="${esc(d.folder || "")}" placeholder="(Unfiled)" /><datalist id="md-folder-list">${(state.mediaFolders || []).map(f => `<option value="${esc(f.name)}"></option>`).join("")}</datalist></div>
        <div class="yd-form-row"><div class="yd-form-label">Tags</div><input class="input" id="md-tags" value="${esc(d.tags_text || "")}" placeholder="comma-separated, e.g. buffet, holiday" /></div>
        <div class="yd-form-row"><div class="yd-form-label">Media ID</div><div><code>${esc(m.id)}</code></div></div>
        <div class="yd-form-row"><div class="yd-form-label">Type</div><div><span class="pill pill-gray">${esc(m.type)}</span></div></div>
      `;
    } else if (state.mediaTab === "availability") {
      tabHtml = `
        <div class="yd-form-row">
          <div class="yd-form-label">Availability</div>
          <label class="toggle-switch"><input type="checkbox" id="md-avail-en" ${d.avail_enabled ? "checked" : ""} /><span class="toggle-track"></span><span class="muted">${d.avail_enabled ? "Restricted to schedule below" : "Always available"}</span></label>
        </div>
        ${d.avail_enabled ? `
          <div class="yd-form-row"><div class="yd-form-label">From</div><input type="datetime-local" class="input" id="md-from" value="${esc(d.from_local)}" style="max-width:260px;" /></div>
          <div class="yd-form-row">
            <div class="yd-form-label">To</div>
            <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
              <input type="datetime-local" class="input" id="md-to" value="${esc(d.to_local)}" ${d.non_expiring ? "disabled" : ""} style="max-width:260px;" />
              <label class="day-check"><input type="checkbox" id="md-noexp" ${d.non_expiring ? "checked" : ""} /> Non-expiring</label>
            </div>
          </div>
          <div class="yd-section-title" style="margin-top:18px;">Scheduled Availability (${d.slots.length})</div>
          ${d.slots.map((sl, i) => `
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:9px 10px;border:1px solid var(--border);border-radius:6px;background:var(--surface-soft);margin-bottom:8px;">
              <input type="time" class="input md-sl-st" data-i="${i}" value="${esc((sl.start || "06:00:00").slice(0, 5))}" />
              <span class="muted">to</span>
              <input type="time" class="input md-sl-en" data-i="${i}" value="${esc((sl.end || "11:00:00").slice(0, 5))}" />
              <div class="day-btn-group">
                ${DAY_LETTERS.map((ltr, di) => `<button type="button" class="day-btn ${(sl.days_of_week || "1111111")[di] === "1" ? "active" : ""}" data-sl-day="${i}:${di}">${ltr}</button>`).join("")}
              </div>
              <button type="button" class="btn btn-sm btn-danger" style="margin-left:auto;" data-sl-rm="${i}">&times;</button>
            </div>`).join("")}
          <button type="button" class="btn btn-sm" id="md-add-slot">+ Add Row</button>
        ` : ""}
      `;
    } else {
      tabHtml = `
        <div class="danger-zone-card" style="margin-top:0;">
          <div>
            <strong style="color:var(--red);">Delete Media</strong>
            <div class="muted" style="color:#7f1d1d;">${refs.length ? `Referenced by: ${refs.map(p => p.name).join(", ")}` : "Not currently referenced by any playlist."}</div>
          </div>
          <button type="button" class="btn btn-danger-solid" id="md-del-btn">Delete</button>
        </div>
      `;
    }

    el.innerHTML = `
      <div class="detail-header">
        <div>
          <button type="button" class="detail-back" id="md-back">&larr; All Media</button>
          <h2 class="detail-title">${esc(m.name)}</h2>
        </div>
        <div style="display:flex;gap:8px;">
          <button type="button" class="btn" id="md-preview">Preview</button>
          <button type="button" class="btn btn-gray" id="md-cancel">Cancel</button>
          <button type="button" class="btn btn-primary" id="md-save">Save</button>
        </div>
      </div>
      <div class="detail-grid-yodeck">
        <div class="detail-left-card">
          <div class="detail-preview-box">${previewHtml}</div>
          <div class="detail-chevron-rows">
            <div>&rsaquo; Resolution: <strong>${m.width && m.height ? `${m.width}×${m.height}` : "—"}</strong></div>
            <div>&rsaquo; Duration: <strong>${m.duration ? fmtDur(m.duration) : "—"}</strong></div>
            <div>&rsaquo; Size: <strong>${fmtBytes(m.bytes)}</strong></div>
            <div>&rsaquo; Used in: <strong>${refs.length} playlist(s)</strong></div>
          </div>
        </div>
        <div>
          <div class="yd-tabs">
            <button type="button" class="yd-tab ${state.mediaTab === "basic" ? "active" : ""}" data-mtab="basic">Basic</button>
            <button type="button" class="yd-tab ${state.mediaTab === "availability" ? "active" : ""}" data-mtab="availability">Availability</button>
            <button type="button" class="yd-tab ${state.mediaTab === "advanced" ? "active" : ""}" data-mtab="advanced">Advanced</button>
          </div>
          <div class="yd-tab-panel">${tabHtml}</div>
        </div>
      </div>
    `;

    const saveMedia = async () => {
      const payload = {
        name: d.name.trim() || m.name,
        folder: (d.folder || "").trim(),
        tags: String(d.tags_text || "").split(",").map(s => s.trim()).filter(Boolean),
        valid_after: d.avail_enabled ? localInputToIso(d.from_local) : null,
        valid_before: (d.avail_enabled && !d.non_expiring) ? localInputToIso(d.to_local) : null,
        valid_slots: (d.avail_enabled && d.slots.length) ? d.slots : null,
      };
      if (m.type === "url") payload.url = d.url.trim();
      try {
        await api(`/api/media/${encodeURIComponent(m.id)}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
        toast(`Saved "${payload.name}"`, "ok");
        state.mediaDraft = null;
        await loadAll();
      } catch (err) { toast(`Save failed: ${err.message}`, "err"); }
    };

    el.querySelector("#md-back").addEventListener("click", () => navigate("media"));
    el.querySelector("#md-cancel").addEventListener("click", () => navigate("media"));
    el.querySelector("#md-preview").addEventListener("click", () => openMediaLightbox(m));
    el.querySelector("#md-save").addEventListener("click", saveMedia);
    el.querySelectorAll("[data-mtab]").forEach(b => b.addEventListener("click", () => { state.mediaTab = b.dataset.mtab; renderMediaDetail(el); }));
    const nEl = el.querySelector("#md-name"); if (nEl) nEl.addEventListener("input", () => { d.name = nEl.value; });
    const uEl = el.querySelector("#md-url"); if (uEl) uEl.addEventListener("input", () => { d.url = uEl.value; });
    const fEl = el.querySelector("#md-folder"); if (fEl) fEl.addEventListener("input", () => { d.folder = fEl.value; });
    const tEl = el.querySelector("#md-tags"); if (tEl) tEl.addEventListener("input", () => { d.tags_text = tEl.value; });
    const aEn = el.querySelector("#md-avail-en"); if (aEn) aEn.addEventListener("change", () => { d.avail_enabled = aEn.checked; renderMediaDetail(el); });
    const fr = el.querySelector("#md-from"); if (fr) fr.addEventListener("change", () => { d.from_local = fr.value; });
    const to = el.querySelector("#md-to"); if (to) to.addEventListener("change", () => { d.to_local = to.value; });
    const ne = el.querySelector("#md-noexp"); if (ne) ne.addEventListener("change", () => { d.non_expiring = ne.checked; renderMediaDetail(el); });
    const as = el.querySelector("#md-add-slot"); if (as) as.addEventListener("click", () => { d.slots.push({ start: "06:00:00", end: "11:00:00", days_of_week: "1111111" }); renderMediaDetail(el); });
    el.querySelectorAll(".md-sl-st").forEach(i => i.addEventListener("change", () => { d.slots[i.dataset.i].start = i.value + ":00"; }));
    el.querySelectorAll(".md-sl-en").forEach(i => i.addEventListener("change", () => { d.slots[i.dataset.i].end = i.value + ":00"; }));
    el.querySelectorAll("[data-sl-day]").forEach(b => b.addEventListener("click", () => {
      const [idx, di] = b.dataset.slDay.split(":").map(Number);
      const ch = (d.slots[idx].days_of_week || "1111111").split("");
      ch[di] = ch[di] === "1" ? "0" : "1";
      d.slots[idx].days_of_week = ch.join("");
      renderMediaDetail(el);
    }));
    el.querySelectorAll("[data-sl-rm]").forEach(b => b.addEventListener("click", () => { d.slots.splice(Number(b.dataset.slRm), 1); renderMediaDetail(el); }));
    const db = el.querySelector("#md-del-btn"); if (db) db.addEventListener("click", () => deleteMediaItem(m));
  }

  function openAddMediaModal(tab = "upload", onUploaded = null) {
    let activeTab = tab;
    let files = [];
    const render = () => {
      openModal({
        title: "Add Media",
        bodyHtml: `
          <div class="underline-tabs" style="margin-top:-4px;">
            <button type="button" class="underline-tab orange ${activeTab === "upload" ? "active" : ""}" id="am-tab-up">Upload Files</button>
            <button type="button" class="underline-tab orange ${activeTab === "url" ? "active" : ""}" id="am-tab-url">Web Page</button>
          </div>
          ${activeTab === "upload" ? `
            <div class="dropzone" id="am-dropzone">
              <div style="font-size:14.5px;font-weight:600;margin-bottom:4px;">Drag &amp; drop MP4, WebM, JPG, PNG, WebP</div>
              <div class="muted">or click to browse multiple files</div>
              <input type="file" id="am-file-input" multiple accept=".mp4,.webm,.mov,.jpg,.jpeg,.png,.webp,.gif" class="hidden" />
            </div>
            <div id="am-file-list" style="margin-top:10px;"></div>
            <div style="display:flex;gap:12px;flex-wrap:wrap;align-items:center;margin-top:12px;padding-top:10px;border-top:1px solid var(--border);">
              <div class="form-field" style="margin:0;flex:1;min-width:160px;"><label>Folder (optional)</label><input class="input" id="am-folder" list="am-folder-list" value="${esc(state.mediaFolder && !state.mediaFolder.startsWith("__") ? state.mediaFolder : "")}" placeholder="(Unfiled)" /><datalist id="am-folder-list">${(state.mediaFolders || []).map(f => `<option value="${esc(f.name)}"></option>`).join("")}</datalist></div>
              <label class="day-check" style="margin-top:16px;"><input type="checkbox" id="am-opt" checked /> Auto-optimize for signage (cap 1080p &amp; compress)</label>
            </div>
          ` : `
            <div class="form-field"><label>Web Page URL*</label><input class="input" id="am-url-val" placeholder="https://signage.example.com/dashboard" /></div>
            <div class="form-field"><label>Name</label><input class="input" id="am-url-name" placeholder="Auto-filled from URL if left blank" /></div>
          `}
        `,
        footerHtml: `<button type="button" class="btn btn-gray" id="am-cancel">Cancel</button><button type="button" class="btn btn-primary" id="am-submit">${activeTab === "upload" ? "Upload" : "Add Web Page"}</button>`,
        onMount: (body, ft) => {
          body.querySelector("#am-tab-up").addEventListener("click", () => { activeTab = "upload"; render(); });
          body.querySelector("#am-tab-url").addEventListener("click", () => { activeTab = "url"; render(); });
          ft.querySelector("#am-cancel").addEventListener("click", closeModal);
          const drawQueue = () => {
            const fl = body.querySelector("#am-file-list"); if (!fl) return;
            fl.innerHTML = files.map((f, i) => `<div style="display:flex;justify-content:space-between;align-items:center;padding:6px 10px;border:1px solid var(--border);border-radius:5px;margin-bottom:5px;"><span><strong>${esc(f.name)}</strong> <span class="muted">(${fmtBytes(f.size)})</span></span><button type="button" class="btn btn-sm btn-ghost" data-qrm="${i}">&times;</button></div>`).join("");
            fl.querySelectorAll("[data-qrm]").forEach(b => b.addEventListener("click", () => { files.splice(Number(b.dataset.qrm), 1); drawQueue(); }));
          };
          if (activeTab === "upload") {
            const dz = body.querySelector("#am-dropzone"), inp = body.querySelector("#am-file-input");
            dz.addEventListener("click", () => inp.click());
            inp.addEventListener("change", (e) => { files = files.concat(Array.from(e.target.files)); drawQueue(); });
            dz.addEventListener("dragover", (e) => { e.preventDefault(); e.stopPropagation(); dz.classList.add("drag-over"); });
            dz.addEventListener("dragleave", (e) => { e.stopPropagation(); dz.classList.remove("drag-over"); });
            dz.addEventListener("drop", (e) => { e.preventDefault(); e.stopPropagation(); dz.classList.remove("drag-over"); files = files.concat(Array.from(e.dataTransfer.files)); drawQueue(); });
            drawQueue();
          }
          ft.querySelector("#am-submit").addEventListener("click", async () => {
            try {
              const created = [];
              if (activeTab === "upload") {
                if (!files.length) return toast("Select at least one file.", "err");
                const folderVal = (body.querySelector("#am-folder").value || "").trim();
                const optVal = body.querySelector("#am-opt").checked;
                let savedBytes = 0;
                for (const f of files) {
                  const fd = new FormData();
                  fd.append("file", f);
                  fd.append("folder", folderVal);
                  fd.append("optimize", optVal ? "true" : "false");
                  const res = await api("/api/media/upload", { method: "POST", body: fd });
                  if (res.optimized && res.original_bytes > res.bytes) savedBytes += (res.original_bytes - res.bytes);
                  created.push(res);
                }
                toast(`Uploaded ${created.length} file(s)${savedBytes > 0 ? ` — saved ${fmtBytes(savedBytes)} via auto-optimize!` : ""}`, "ok");
              } else {
                const url = body.querySelector("#am-url-val").value.trim();
                let name = body.querySelector("#am-url-name").value.trim();
                if (!url) return toast("URL is required.", "err");
                if (!name) { try { name = new URL(url).hostname; } catch { name = url.slice(0, 40); } }
                created.push(await api("/api/media/url", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, url }) }));
                toast(`Added Web Page "${name}"`, "ok");
              }
              closeModal();
              await loadAll();
              if (onUploaded) onUploaded(created);
            } catch (err) { toast(`Failed: ${err.message}`, "err"); }
          });
        },
      });
    };
    render();
  }

  // -------------------------------------------------------------------------
  // PLAYLISTS (List/Grid + Filmstrip / Folder View Editor + Draft Preview)
  // -------------------------------------------------------------------------
  function openPlaylistPreviewModal(draft) {
    const map = Object.fromEntries(state.media.map(m => [m.id, m]));
    const items = (draft.items || []).map(it => ({ ...it, m: map[it.media_id] })).filter(x => x.m);
    if (!items.length) { toast("Playlist has no items to preview.", "err"); return; }
    const tType = (draft.transition_type || "fade").toLowerCase();
    const tMs = tType === "none" ? 0 : Math.max(120, Number(draft.transition_duration_ms || 500));
    const tLabel = (TRANSITION_OPTIONS.find(([v]) => v === tType) || ["", tType])[1];
    let idx = 0, timer = null, transTimer = null, closed = false, activeLayer = null;
    const stopAll = () => {
      closed = true;
      if (timer) { clearTimeout(timer); timer = null; }
      if (transTimer) { clearTimeout(transTimer); transTimer = null; }
      document.querySelectorAll("#plp-stage video").forEach(v => { try { v.pause(); v.removeAttribute("src"); v.load(); v.remove(); } catch {} });
    };
    openModal({
      title: `Preview Playlist — ${draft.name} (${tLabel}${tMs ? ` · ${(tMs / 1000).toFixed(1)}s` : ""})`,
      size: "wide",
      bodyHtml: `<div style="position:relative;background:#000;border-radius:6px;height:56vh;display:flex;align-items:center;justify-content:center;overflow:hidden;" id="plp-stage"></div><div style="display:flex;justify-content:space-between;align-items:center;margin-top:10px;"><span class="muted" id="plp-meta"></span><div style="display:flex;gap:6px;"><button class="btn btn-sm" id="plp-prev">&larr; Prev</button><button class="btn btn-sm btn-primary" id="plp-next">Next &rarr;</button></div></div>`,
      onClose: stopAll,
      onMount: (body) => {
        const stage = body.querySelector("#plp-stage"), meta = body.querySelector("#plp-meta");
        const makeContent = (it) => {
          const d = document.createElement("div");
          d.style.cssText = "position:absolute;inset:0;display:flex;align-items:center;justify-content:center;background:#000;overflow:hidden;";
          if (it.m.type === "video") d.innerHTML = `<video src="/media/${encodeURIComponent(it.m.id)}" autoplay muted controls style="max-width:100%;max-height:100%;"></video>`;
          else if (it.m.type === "image") d.innerHTML = `<img src="/media/${encodeURIComponent(it.m.id)}" style="max-width:100%;max-height:100%;object-fit:contain;" />`;
          else {
            const su = safeHttpUrl(it.m.url);
            d.innerHTML = su ? `<iframe src="${esc(su)}" sandbox="allow-scripts allow-same-origin allow-forms" referrerpolicy="no-referrer" style="width:100%;height:100%;border:0;background:#fff;"></iframe>` : `<div class="muted">Invalid URL</div>`;
          }
          return d;
        };
        const show = () => {
          if (closed) return;
          if (timer) { clearTimeout(timer); timer = null; }
          if (transTimer) { clearTimeout(transTimer); transTimer = null; }
          const it = items[idx % items.length];
          const durSec = it.duration > 0 ? it.duration : (it.m.type === "url" ? 15 : (it.m.type === "image" ? 10 : 10));
          meta.textContent = `Item ${(idx % items.length) + 1} / ${items.length}: ${it.m.name} (${it.duration > 0 ? it.duration + "s" : (it.m.type === "video" ? "full" : durSec + "s")})`;
          const prev = activeLayer;
          const nextEl = makeContent(it);
          const destroyEl = (node) => {
            if (!node) return;
            node.querySelectorAll("video").forEach(v => { try { v.pause(); v.removeAttribute("src"); v.load(); } catch {} });
            node.remove();
          };
          if (!prev || tType === "none" || tMs <= 0) {
            destroyEl(prev);
            stage.appendChild(nextEl);
            activeLayer = nextEl;
          } else if (tType === "dip_to_black") {
            const half = Math.max(120, Math.round(tMs / 2));
            prev.style.transition = `opacity ${half}ms ease`;
            prev.style.opacity = "0";
            transTimer = setTimeout(() => {
              if (closed) return;
              destroyEl(prev);
              nextEl.style.opacity = "0";
              stage.appendChild(nextEl);
              activeLayer = nextEl;
              requestAnimationFrame(() => {
                nextEl.getBoundingClientRect();
                nextEl.style.transition = `opacity ${half}ms ease`;
                nextEl.style.opacity = "1";
              });
            }, half);
          } else {
            prev.style.zIndex = "1";
            nextEl.style.zIndex = "2";
            if (tType === "fade") nextEl.style.opacity = "0";
            else if (tType === "slide_left") nextEl.style.transform = "translateX(100%)";
            else if (tType === "slide_right") nextEl.style.transform = "translateX(-100%)";
            else if (tType === "slide_up") nextEl.style.transform = "translateY(100%)";
            else if (tType === "zoom") { nextEl.style.opacity = "0"; nextEl.style.transform = "scale(1.08)"; }
            stage.appendChild(nextEl);
            activeLayer = nextEl;
            requestAnimationFrame(() => {
              nextEl.getBoundingClientRect();
              nextEl.style.transition = `opacity ${tMs}ms ease, transform ${tMs}ms ease`;
              nextEl.style.opacity = "1";
              nextEl.style.transform = "translate(0,0) scale(1)";
              if (tType === "slide_left" || tType === "slide_right" || tType === "slide_up") {
                prev.style.transition = `transform ${tMs}ms ease`;
                prev.style.transform = tType === "slide_left" ? "translateX(-100%)" : (tType === "slide_right" ? "translateX(100%)" : "translateY(-100%)");
              }
              transTimer = setTimeout(() => destroyEl(prev), tMs + 40);
            });
          }
          timer = setTimeout(() => { if (!closed) { idx++; show(); } }, Math.max(3, durSec) * 1000);
        };
        body.querySelector("#plp-prev").addEventListener("click", () => { idx = (idx - 1 + items.length) % items.length; show(); });
        body.querySelector("#plp-next").addEventListener("click", () => { idx = (idx + 1) % items.length; show(); });
        show();
      },
    });
  }

  function renderPlaylists() {
    const el = document.getElementById("view-playlists");
    if (state.editingPlaylistId) { renderPlaylistEditor(el); return; }
    const q = state.playlistSearch.trim().toLowerCase();
    const list = state.playlists.filter(p => !q || p.name.toLowerCase().includes(q) || p.id.toLowerCase().includes(q));
    const allChecked = list.length > 0 && list.every(p => state.playlistSelected.has(p.id));
    const selCount = state.playlistSelected.size;

    let bodyHtml = "";
    if (state.playlistViewMode === "list") {
      bodyHtml = `
        <div class="yd-table-wrap">
          <table class="yd-table">
            <thead><tr><th style="width:36px;"><input type="checkbox" class="yd-check" id="pl-all" ${allChecked ? "checked" : ""} /></th><th>Name</th><th>Items</th><th>Duration</th><th>Options</th><th>Used In</th><th style="width:52px;text-align:right;">Actions</th></tr></thead>
            <tbody>
              ${list.length ? list.map(p => {
                const isSel = state.playlistSelected.has(p.id);
                return `
                  <tr class="${isSel ? "row-selected" : ""}">
                    <td><input type="checkbox" class="yd-check pl-cb" data-pid="${esc(p.id)}" ${isSel ? "checked" : ""} /></td>
                    <td><button type="button" class="name-link" data-open-pl="${esc(p.id)}">${esc(p.name)}</button><div class="muted"><code>${esc(p.id)}</code></div></td>
                    <td>${p.items.length}</td>
                    <td><code>${fmtHMS(playlistTotalDuration(p))}</code></td>
                    <td>${p.shuffle ? `<span class="pill pill-orange">Shuffle</span>` : `<span class="pill pill-gray">Sequential</span>`}</td>
                    <td class="muted">${layoutUsageCount(p.id)} layout(s)</td>
                    <td style="text-align:right;"><div class="action-menu-wrap"><button type="button" class="btn-icon-dots" data-menu-toggle>&#8942;</button><div class="action-menu-dropdown hidden">
                      <button type="button" class="action-menu-item" data-pact="edit" data-pid="${esc(p.id)}">Edit</button>
                      <button type="button" class="action-menu-item" data-pact="preview" data-pid="${esc(p.id)}">Preview</button>
                      <button type="button" class="action-menu-item" data-pact="dup" data-pid="${esc(p.id)}">Duplicate</button>
                      <div class="action-menu-divider"></div>
                      <button type="button" class="action-menu-item danger" data-pact="delete" data-pid="${esc(p.id)}">Delete</button>
                    </div></div></td>
                  </tr>`;
              }).join("") : `<tr><td colspan="7" class="muted" style="text-align:center;padding:28px;">No playlists yet. Click <strong>Add Playlist</strong> to create one.</td></tr>`}
            </tbody>
          </table>
        </div>`;
    } else {
      bodyHtml = list.length ? `<div class="playlist-grid">` + list.map(p => {
        const isSel = state.playlistSelected.has(p.id);
        const cells = [0, 1, 2, 3].map(i => {
          const it = (p.items || [])[i];
          if (!it) return `<div class="pl-strip-empty"></div>`;
          return it.thumb_url ? `<img src="${esc(it.thumb_url)}" loading="lazy" alt="" />` : `<div class="pl-strip-empty">${esc((it.type || "url").toUpperCase())}</div>`;
        }).join("");
        return `
          <div class="playlist-card ${isSel ? "row-selected" : ""}">
            <div class="pl-strip" style="position:relative;cursor:pointer;" data-open-pl="${esc(p.id)}">
              <label class="monitor-card-check" onclick="event.stopPropagation();"><input type="checkbox" class="yd-check pl-cb" data-pid="${esc(p.id)}" ${isSel ? "checked" : ""} /></label>
              ${cells}
            </div>
            <div class="pl-card-body">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:4px;margin-bottom:5px;">
                <button type="button" class="name-link" style="font-weight:600;text-align:left;" data-open-pl="${esc(p.id)}">${esc(p.name)}</button>
                <div class="action-menu-wrap"><button type="button" class="btn-icon-dots" data-menu-toggle>&#8942;</button><div class="action-menu-dropdown hidden">
                  <button type="button" class="action-menu-item" data-pact="edit" data-pid="${esc(p.id)}">Edit</button>
                  <button type="button" class="action-menu-item" data-pact="preview" data-pid="${esc(p.id)}">Preview</button>
                  <button type="button" class="action-menu-item" data-pact="dup" data-pid="${esc(p.id)}">Duplicate</button>
                  <div class="action-menu-divider"></div>
                  <button type="button" class="action-menu-item danger" data-pact="delete" data-pid="${esc(p.id)}">Delete</button>
                </div></div>
              </div>
              <div style="display:flex;gap:6px;align-items:center;"><span class="pill pill-gray">${p.items.length} items</span><span class="muted">${fmtHMS(playlistTotalDuration(p))}</span>${p.shuffle ? `<span class="pill pill-orange">Shuffle</span>` : ""}</div>
            </div>
          </div>`;
      }).join("") + `</div>` : `<div class="card muted" style="text-align:center;padding:36px;">No playlists yet. Click <strong>Add Playlist</strong> to create one.</div>`;
    }

    el.innerHTML = `
      <div class="toolbar">
        <div class="toolbar-left"><div class="search-wrap"><input type="search" class="input" id="pl-search" placeholder="Search playlists..." value="${esc(state.playlistSearch)}" style="width:240px;" />${O.searchIconSvg()}</div></div>
        <div class="toolbar-right">
          <div class="segmented"><button type="button" id="pl-v-list" class="${state.playlistViewMode === "list" ? "active" : ""}">&#9776;</button><button type="button" id="pl-v-grid" class="${state.playlistViewMode === "grid" ? "active" : ""}">&#9638;</button></div>
          <button type="button" class="btn btn-icon" id="pl-refresh">&#8635;</button>
        </div>
      </div>
      ${bodyHtml}
      <div class="bottom-action-bar">
        <div class="bottom-action-left">
          <button type="button" class="btn btn-primary" id="pl-new-btn">Add Playlist</button>
          <button type="button" class="btn btn-danger" id="pl-bulk-del" ${selCount === 0 ? "disabled" : ""}>Delete Selected${selCount ? ` (${selCount})` : ""}</button>
        </div>
        <span class="muted">${list.length} playlists</span>
      </div>
    `;

    O.wireMenuToggles && O.wireMenuToggles(el);
    el.querySelector("#pl-search").addEventListener("input", (e) => {
      const pos = e.target.selectionStart;
      state.playlistSearch = e.target.value; renderPlaylists();
      const inp = el.querySelector("#pl-search"); inp.focus();
      if (pos !== null) inp.setSelectionRange(pos, pos);
    });
    el.querySelector("#pl-v-list").addEventListener("click", () => { state.playlistViewMode = "list"; renderPlaylists(); });
    el.querySelector("#pl-v-grid").addEventListener("click", () => { state.playlistViewMode = "grid"; renderPlaylists(); });
    el.querySelector("#pl-refresh").addEventListener("click", () => loadAll());
    el.querySelector("#pl-new-btn").addEventListener("click", () => {
      openModal({
        title: "Add Classic Playlist",
        size: "sm",
        bodyHtml: `<div class="form-field"><label>Playlist Name*</label><input class="input" id="npl-name" placeholder="e.g. Weekend Specials" /></div>`,
        footerHtml: `<button class="btn btn-gray" id="npl-cancel">Cancel</button><button class="btn btn-primary" id="npl-ok">Add Playlist</button>`,
        onMount: (body, ft) => {
          ft.querySelector("#npl-cancel").addEventListener("click", closeModal);
          ft.querySelector("#npl-ok").addEventListener("click", async () => {
            const name = body.querySelector("#npl-name").value.trim(); if (!name) return toast("Name required.", "err");
            try {
              const created = await api("/api/playlists", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, shuffle: false, items: [] }) });
              closeModal(); await loadAll(); navigate("playlists", { editingPlaylistId: created.id });
            } catch (err) { toast(err.message, "err"); }
          });
        },
      });
    });
    const allCb = el.querySelector("#pl-all"); if (allCb) allCb.addEventListener("change", () => { list.forEach(p => allCb.checked ? state.playlistSelected.add(p.id) : state.playlistSelected.delete(p.id)); renderPlaylists(); });
    el.querySelectorAll(".pl-cb").forEach(cb => cb.addEventListener("change", () => { cb.checked ? state.playlistSelected.add(cb.dataset.pid) : state.playlistSelected.delete(cb.dataset.pid); renderPlaylists(); }));
    el.querySelector("#pl-bulk-del").addEventListener("click", async () => {
      const ids = Array.from(state.playlistSelected);
      if (!(await confirmModal({ title: `Delete ${ids.length} playlist(s)?`, message: "Removes selected playlists from layouts too.", confirmLabel: "Delete", danger: true }))) return;
      try {
        for (const id of ids) { await api(`/api/playlists/${encodeURIComponent(id)}?force=true`, { method: "DELETE" }); state.playlistSelected.delete(id); }
        toast(`Deleted ${ids.length} playlist(s)`, "ok"); await loadAll();
      } catch (err) { toast(err.message, "err"); }
    });
    el.querySelectorAll("[data-open-pl]").forEach(c => c.addEventListener("click", () => navigate("playlists", { editingPlaylistId: c.dataset.openPl })));
    el.querySelectorAll("[data-pact]").forEach(item => item.addEventListener("click", async () => {
      const p = state.playlists.find(x => x.id === item.dataset.pid); closeAllActionMenus(); if (!p) return;
      try {
        if (item.dataset.pact === "edit") navigate("playlists", { editingPlaylistId: p.id });
        else if (item.dataset.pact === "preview") openPlaylistPreviewModal(p);
        else if (item.dataset.pact === "dup") {
          await api("/api/playlists", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: `${p.name} (Copy)`, shuffle: p.shuffle, transition_type: p.transition_type || "fade", transition_duration_ms: p.transition_duration_ms ?? 500, items: p.items }) });
          toast("Playlist duplicated", "ok"); await loadAll();
        } else if (item.dataset.pact === "delete") {
          if (!(await confirmModal({ title: `Delete "${p.name}"?`, message: `Used in ${layoutUsageCount(p.id)} layout(s).`, confirmLabel: "Delete", danger: true }))) return;
          await api(`/api/playlists/${encodeURIComponent(p.id)}?force=true`, { method: "DELETE" });
          toast(`Deleted "${p.name}"`, "ok"); await loadAll();
        }
      } catch (err) { toast(err.message, "err"); }
    }));
  }

  function renderPlaylistEditor(el) {
    const mediaMap = Object.fromEntries(state.media.map(m => [m.id, m]));
    if (!state.playlistDraft) {
      const src = state.playlists.find(p => p.id === state.editingPlaylistId);
      if (!src) { state.editingPlaylistId = null; renderPlaylists(); return; }
      state.playlistDraft = JSON.parse(JSON.stringify(src));
      if (state.playlistDraft.items.length > 1) {
        state.playlistDraft.items.forEach(it => {
          const m = mediaMap[it.media_id];
          const mt = (m && m.type) || it.type;
          if (!(it.duration > 0)) {
            if (mt === "url") it.duration = 15;
            else if (mt === "image") it.duration = 10;
          }
        });
      }
    }
    const draft = state.playlistDraft;
    const pq = state.pickerSearch.trim().toLowerCase();
    const pickerList = state.media.filter(m => (!state.pickerType || m.type === state.pickerType) && (!pq || [m.name, m.id].join(" ").toLowerCase().includes(pq)));

    const filmstripHtml = `
      <div class="pl-filmstrip-box">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
          <div style="display:flex;align-items:center;gap:12px;">
            <strong style="color:var(--orange);">Playlist</strong>
            <button type="button" class="btn-link-orange" id="ple-upload-inline">&#8853; Upload Media</button>
            <span class="muted">Total duration <code id="ple-total-dur">${fmtHMS(playlistTotalDuration(draft))}</code></span>
          </div>
          <div style="display:flex;gap:8px;">
            <button type="button" class="btn btn-sm" id="ple-rm-exp">Remove Expired</button>
            <button type="button" class="btn btn-sm btn-danger" id="ple-clear-all">Clear</button>
          </div>
        </div>
        <div class="pl-filmstrip" id="ple-filmstrip">
          ${draft.items.length ? draft.items.map((it, idx) => {
            const m = mediaMap[it.media_id] || {};
            const exp = isMediaExpired(m);
            const durVal = it.duration > 0 ? it.duration : (m.type === "url" ? 15 : (m.type === "image" ? 10 : Math.round(m.duration || 0)));
            const ph = m.type === "video" ? (durVal ? durVal + "s" : "Full") : (m.type === "url" ? "15s" : "10s");
            const dispVal = it.duration > 0 ? `${it.duration}s` : (m.type === "url" ? "15s" : (m.type === "image" ? "10s" : ""));
            return `
              <div class="pl-tile" draggable="true" data-seq-idx="${idx}">
                <div class="pl-tile-thumb">
                  ${m.type === "url" ? "URL" : (m.id ? `<img src="/media/${encodeURIComponent(m.id)}/thumb" />` : "?")}
                  <button type="button" class="pl-tile-rm" data-rm="${idx}">&times;</button>
                  ${exp ? `<span class="expired-ribbon">Expired</span>` : ""}
                </div>
                <div class="pl-tile-title" title="${esc(m.name || it.media_id)}">${esc(m.name || it.media_id)}</div>
                <div class="pl-stepper">
                  <button type="button" data-dstep="${idx}:-1">&minus;</button>
                  <input type="text" inputmode="numeric" class="ple-dur" data-idx="${idx}" value="${esc(dispVal)}" placeholder="${esc(ph)}" />
                  <button type="button" data-dstep="${idx}:1">+</button>
                </div>
                <div style="display:flex;gap:3px;margin-top:4px;font-size:10px;" title="Optional promo start / end date">
                  <input type="date" class="input ple-vf" data-idx="${idx}" value="${esc((it.valid_from || "").slice(0, 10))}" style="padding:1px 2px;font-size:9.5px;width:50%;" title="Visible from date" />
                  <input type="date" class="input ple-vu" data-idx="${idx}" value="${esc((it.valid_until || "").slice(0, 10))}" style="padding:1px 2px;font-size:9.5px;width:50%;" title="Visible until date" />
                </div>
              </div>`;
          }).join("") : `<div class="muted" style="padding:36px;width:100%;text-align:center;">Drag media from the library below or click <strong>+ Insert</strong>.</div>`}
        </div>
      </div>`;

    const mediaDockHtml = `
      <div class="card">
        <div class="toolbar" style="margin-bottom:10px;">
          <div class="filter-pills" style="margin:0;">
            ${[["", "All Media"], ["image", "Images"], ["video", "Videos"], ["url", "Web Pages"]].map(([t, l]) => `<button type="button" class="filter-pill ${state.pickerType === t ? "active" : ""}" data-ptype="${t}">${l}</button>`).join("")}
          </div>
          <div class="search-wrap"><input type="search" class="input" id="ple-pick-search" placeholder="Search library..." value="${esc(state.pickerSearch)}" style="width:210px;" />${O.searchIconSvg()}</div>
        </div>
        <div class="media-grid" style="grid-template-columns:repeat(auto-fill,minmax(160px,1fr));max-height:360px;overflow-y:auto;">
          ${pickerList.map(m => `
            <div class="media-card" draggable="true" data-lib-mid="${esc(m.id)}">
              <div class="media-thumb" style="height:92px;">
                ${m.type === "url" ? `<div class="media-thumb-url">URL</div>` : `<img src="/media/${encodeURIComponent(m.id)}/thumb" loading="lazy" />`}
                ${isMediaExpired(m) ? `<span class="expired-ribbon">Expired</span>` : ""}
              </div>
              <div class="media-info" style="padding:7px 9px;">
                <div class="media-name" style="font-size:11.5px;">${esc(m.name)}</div>
                <button type="button" class="btn btn-sm btn-primary" style="width:100%;margin-top:4px;" data-add-mid="${esc(m.id)}">+ Insert</button>
              </div>
            </div>`).join("")}
        </div>
      </div>`;

    const folderHtml = `
      <div class="pl-folder-grid">
        <div class="card">
          <h3 class="card-title"><span>Media Library</span><input type="search" class="input" id="ple-pick-search" placeholder="Search..." value="${esc(state.pickerSearch)}" style="width:180px;padding:4px 8px;" /></h3>
          <div style="max-height:460px;overflow-y:auto;">
            ${pickerList.map(m => `<div class="pl-row" draggable="true" data-lib-mid="${esc(m.id)}"><div class="pl-row-thumb">${m.type === "url" ? "URL" : `<img src="/media/${encodeURIComponent(m.id)}/thumb" />`}</div><div style="flex:1;min-width:0;"><div style="font-weight:600;font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(m.name)}</div><div class="muted">${esc(m.type)}</div></div><button type="button" class="btn btn-sm btn-primary" data-add-mid="${esc(m.id)}">&rarr;</button></div>`).join("")}
          </div>
        </div>
        <div class="card">
          <h3 class="card-title"><span>Playlist (${draft.items.length}) &middot; <code id="ple-total-dur">${fmtHMS(playlistTotalDuration(draft))}</code></span><button type="button" class="btn-link-orange" id="ple-upload-inline">&#8853; Upload Media</button></h3>
          <div id="ple-filmstrip" style="max-height:460px;overflow-y:auto;">
            ${draft.items.map((it, idx) => {
              const m = mediaMap[it.media_id] || {};
              const ph = m.type === "video" ? "Full" : (m.type === "url" ? "15s" : "10s");
              const dispVal = it.duration > 0 ? `${it.duration}s` : (m.type === "url" ? "15s" : (m.type === "image" ? "10s" : ""));
              return `<div class="pl-row" draggable="true" data-seq-idx="${idx}"><div class="pl-row-thumb">${m.type === "url" ? "URL" : (m.id ? `<img src="/media/${encodeURIComponent(m.id)}/thumb" />` : "?")}</div><div style="flex:1;min-width:0;"><div style="font-weight:600;font-size:12.5px;">${esc(m.name || it.media_id)}</div><div style="display:flex;gap:4px;margin-top:3px;align-items:center;"><span class="muted" style="font-size:10px;">From</span><input type="date" class="input ple-vf" data-idx="${idx}" value="${esc((it.valid_from || "").slice(0, 10))}" style="padding:1px 4px;font-size:10.5px;" /><span class="muted" style="font-size:10px;">Until</span><input type="date" class="input ple-vu" data-idx="${idx}" value="${esc((it.valid_until || "").slice(0, 10))}" style="padding:1px 4px;font-size:10.5px;" /></div></div><input type="text" inputmode="numeric" class="input ple-dur" data-idx="${idx}" value="${esc(dispVal)}" placeholder="${esc(ph)}" style="width:66px;padding:3px 6px;text-align:center;" /><button type="button" class="btn btn-sm btn-danger" data-rm="${idx}">&times;</button></div>`;
            }).join("")}
          </div>
        </div>
      </div>`;

    el.innerHTML = `
      <div class="detail-header">
        <div>
          <button type="button" class="detail-back" id="ple-back">&larr; All Playlists</button>
          <h2 class="detail-title">Playlist Details</h2>
        </div>
        <div style="display:flex;gap:8px;align-items:center;">
          <button type="button" class="btn btn-gray" id="ple-cancel">Cancel</button>
          <button type="button" class="btn" id="ple-preview">Preview</button>
          <button type="button" class="btn btn-primary" id="ple-save">Save</button>
          <button type="button" class="btn btn-dark" id="ple-save-push">Save &amp; Push</button>
        </div>
      </div>

      <div class="card" style="margin-bottom:12px;">
        <div class="yd-form-row" style="margin-bottom:0;">
          <div class="yd-form-label">Name*</div>
          <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;">
            <input class="input" id="ple-name" value="${esc(draft.name)}" style="max-width:360px;flex:1;font-weight:600;" />
            <span class="muted">Used in ${layoutUsageCount(draft.id)} layout(s)</span>
            <label class="toggle-switch" style="margin-left:auto;"><input type="checkbox" id="ple-folder-toggle" ${state.playlistFolderView ? "checked" : ""} /><span class="toggle-track"></span><span class="muted">Folder View</span></label>
          </div>
        </div>
      </div>

      <div class="accordion open">
        <div class="accordion-head" onclick="this.parentElement.classList.toggle('open')"><span>Playback Options</span><span>&#9662;</span></div>
        <div class="accordion-body">
          <div style="display:flex;align-items:center;gap:22px;flex-wrap:wrap;">
            <label class="toggle-switch"><input type="checkbox" id="ple-shuffle" ${draft.shuffle ? "checked" : ""} /><span class="toggle-track"></span><span>Random Playback (Shuffle)</span></label>
            <div style="display:flex;align-items:center;gap:8px;">
              <label class="muted" for="ple-trans-type" style="font-weight:600;white-space:nowrap;">Item Transition</label>
              <select class="select" id="ple-trans-type" style="width:170px;">
                ${TRANSITION_OPTIONS.map(([v, l]) => `<option value="${v}" ${(draft.transition_type || "fade") === v ? "selected" : ""}>${l}</option>`).join("")}
              </select>
            </div>
            <div style="display:flex;align-items:center;gap:8px;">
              <label class="muted" for="ple-trans-ms" style="font-weight:600;white-space:nowrap;">Duration</label>
              <select class="select" id="ple-trans-ms" style="width:110px;" ${(draft.transition_type || "fade") === "none" ? "disabled" : ""}>
                ${TRANSITION_DURATIONS.map(([v, l]) => `<option value="${v}" ${Number(draft.transition_duration_ms ?? 500) === v ? "selected" : ""}>${l}</option>`).join("")}
              </select>
            </div>
          </div>
        </div>
      </div>

      ${state.playlistFolderView ? folderHtml : filmstripHtml + mediaDockHtml}
    `;

    const updateTotalDur = () => {
      const td = el.querySelector("#ple-total-dur");
      if (td) td.textContent = fmtHMS(playlistTotalDuration(draft));
    };
    const savePl = async (andPush = false) => {
      // Flush all live duration inputs BEFORE saving (never depend on blur timing)
      el.querySelectorAll(".ple-dur").forEach(inp => {
        const idx = Number(inp.dataset.idx);
        if (!draft.items[idx]) return;
        const m = mediaMap[draft.items[idx].media_id] || {};
        draft.items[idx].duration = parseDurationSecs(inp.value, m.type || draft.items[idx].type);
      });
      if (draft.items.length > 1) {
        draft.items.forEach(it => {
          const m = mediaMap[it.media_id] || {};
          const mt = m.type || it.type;
          if (!(it.duration > 0)) {
            if (mt === "url") it.duration = 15;
            else if (mt === "image") it.duration = 10;
          }
        });
      }
      try {
        await api(`/api/playlists/${encodeURIComponent(draft.id)}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: draft.name,
            shuffle: draft.shuffle,
            transition_type: draft.transition_type || "fade",
            transition_duration_ms: (draft.transition_type || "fade") === "none" ? 0 : Number(draft.transition_duration_ms ?? 500),
            items: draft.items,
          }),
        });
        if (andPush) await api("/api/push", { method: "POST" });
        toast(andPush ? `Saved & pushed "${draft.name}"` : `Saved playlist "${draft.name}"`, "ok");
        state.playlistDraft = null;
        await loadAll();
      } catch (err) { toast(`Save failed: ${err.message}`, "err"); }
    };
    const pushItem = (mid) => {
      const m = mediaMap[mid]; if (!m) return;
      draft.items.push({ order: draft.items.length, media_id: m.id, type: m.type === "video" ? "anyvideo" : m.type, duration: defaultItemDuration(m) });
      renderPlaylistEditor(el);
    };

    el.querySelector("#ple-back").addEventListener("click", () => navigate("playlists"));
    el.querySelector("#ple-cancel").addEventListener("click", () => navigate("playlists"));
    el.querySelector("#ple-preview").addEventListener("click", () => openPlaylistPreviewModal(draft));
    el.querySelector("#ple-save").addEventListener("click", () => savePl(false));
    el.querySelector("#ple-save-push").addEventListener("click", () => savePl(true));
    el.querySelector("#ple-name").addEventListener("input", (e) => { draft.name = e.target.value; });
    el.querySelector("#ple-shuffle").addEventListener("change", (e) => { draft.shuffle = e.target.checked; });
    el.querySelector("#ple-trans-type").addEventListener("change", (e) => {
      draft.transition_type = e.target.value;
      const msEl = el.querySelector("#ple-trans-ms");
      if (draft.transition_type === "none") {
        msEl.disabled = true;
      } else {
        msEl.disabled = false;
        if (!Number(draft.transition_duration_ms)) { draft.transition_duration_ms = 500; msEl.value = "500"; }
      }
    });
    el.querySelector("#ple-trans-ms").addEventListener("change", (e) => { draft.transition_duration_ms = Number(e.target.value) || 500; });
    el.querySelector("#ple-folder-toggle").addEventListener("change", (e) => { state.playlistFolderView = e.target.checked; renderPlaylistEditor(el); });
    const ps = el.querySelector("#ple-pick-search");
    if (ps) ps.addEventListener("input", (e) => {
      const pos = e.target.selectionStart;
      state.pickerSearch = e.target.value; renderPlaylistEditor(el);
      const n = el.querySelector("#ple-pick-search");
      if (n) { n.focus(); if (pos !== null) n.setSelectionRange(pos, pos); }
    });
    el.querySelectorAll("[data-ptype]").forEach(b => b.addEventListener("click", () => { state.pickerType = b.dataset.ptype; renderPlaylistEditor(el); }));
    el.querySelectorAll("[data-add-mid]").forEach(b => b.addEventListener("click", () => pushItem(b.dataset.addMid)));
    el.querySelectorAll("[data-rm]").forEach(b => b.addEventListener("click", () => { draft.items.splice(Number(b.dataset.rm), 1); renderPlaylistEditor(el); }));
    el.querySelectorAll(".ple-vf").forEach(inp => inp.addEventListener("change", () => {
      const idx = Number(inp.dataset.idx);
      if (!draft.items[idx]) return;
      if (inp.value) draft.items[idx].valid_from = inp.value; else delete draft.items[idx].valid_from;
    }));
    el.querySelectorAll(".ple-vu").forEach(inp => inp.addEventListener("change", () => {
      const idx = Number(inp.dataset.idx);
      if (!draft.items[idx]) return;
      if (inp.value) draft.items[idx].valid_until = inp.value; else delete draft.items[idx].valid_until;
    }));
    el.querySelectorAll(".ple-dur").forEach(inp => {
      const idx = Number(inp.dataset.idx);
      const getMt = () => {
        const it = draft.items[idx];
        const m = it ? (mediaMap[it.media_id] || {}) : {};
        return m.type || (it ? it.type : "image");
      };
      inp.addEventListener("input", () => {
        if (!draft.items[idx]) return;
        const mt = getMt();
        const cleaned = String(inp.value ?? "").trim().replace(/\s*(secs?|s)$/i, "").trim();
        if (cleaned) {
          const n = parseInt(cleaned, 10);
          if (Number.isFinite(n) && n >= 1) draft.items[idx].duration = Math.min(86400, n);
        } else if (mt === "video") {
          draft.items[idx].duration = -1;
        }
        updateTotalDur();
      });
      const commit = () => {
        if (!draft.items[idx]) return;
        const mt = getMt();
        const dur = parseDurationSecs(inp.value, mt);
        draft.items[idx].duration = dur;
        inp.value = dur > 0 ? `${dur}s` : "";
        updateTotalDur();
      };
      inp.addEventListener("change", commit);
      inp.addEventListener("blur", commit);
    });
    el.querySelectorAll("[data-dstep]").forEach(b => b.addEventListener("click", () => {
      const [idx, delta] = b.dataset.dstep.split(":").map(Number);
      if (!draft.items[idx]) return;
      const m = mediaMap[draft.items[idx].media_id] || {};
      const fallback = m.type === "url" ? 15 : 10;
      const cur = draft.items[idx].duration > 0 ? draft.items[idx].duration : fallback;
      const nextDur = Math.max(1, cur + delta);
      draft.items[idx].duration = nextDur;
      const sib = el.querySelector(`.ple-dur[data-idx="${idx}"]`);
      if (sib) sib.value = `${nextDur}s`;
      updateTotalDur();
    }));
    const upInline = el.querySelector("#ple-upload-inline");
    if (upInline) upInline.addEventListener("click", () => openAddMediaModal("upload", (created) => {
      created.forEach(m => draft.items.push({ order: draft.items.length, media_id: m.id, type: m.type === "video" ? "anyvideo" : m.type, duration: defaultItemDuration(m) }));
      renderPlaylistEditor(el);
    }));
    const rmExp = el.querySelector("#ple-rm-exp");
    if (rmExp) rmExp.addEventListener("click", () => { draft.items = draft.items.filter(it => !isMediaExpired(mediaMap[it.media_id])); renderPlaylistEditor(el); });
    const clrAll = el.querySelector("#ple-clear-all");
    if (clrAll) clrAll.addEventListener("click", async () => { if (await confirmModal({ title: "Clear Playlist?", message: "Remove all items from this playlist?", confirmLabel: "Clear", danger: true })) { draft.items = []; renderPlaylistEditor(el); } });

    // Drag from library OR reorder within sequence
    let dragSeq = null, dragLib = null;
    el.querySelectorAll("[data-lib-mid]").forEach(card => card.addEventListener("dragstart", () => { dragLib = card.dataset.libMid; dragSeq = null; }));
    el.querySelectorAll("[data-seq-idx]").forEach(row => {
      row.addEventListener("dragstart", () => { dragSeq = Number(row.dataset.seqIdx); dragLib = null; row.classList.add("dragging"); });
      row.addEventListener("dragend", () => row.classList.remove("dragging"));
      row.addEventListener("dragover", (e) => e.preventDefault());
      row.addEventListener("drop", (e) => {
        e.preventDefault(); e.stopPropagation();
        const toIdx = Number(row.dataset.seqIdx);
        if (dragLib) {
          const m = mediaMap[dragLib]; if (!m) return;
          draft.items.splice(toIdx, 0, { order: toIdx, media_id: m.id, type: m.type === "video" ? "anyvideo" : m.type, duration: defaultItemDuration(m) });
        } else if (dragSeq !== null && dragSeq !== toIdx) {
          const [moved] = draft.items.splice(dragSeq, 1);
          draft.items.splice(toIdx, 0, moved);
        }
        dragLib = null; dragSeq = null; renderPlaylistEditor(el);
      });
    });
    const strip = el.querySelector("#ple-filmstrip");
    if (strip) {
      strip.addEventListener("dragover", (e) => { e.preventDefault(); strip.classList.add("drag-over"); });
      strip.addEventListener("dragleave", () => strip.classList.remove("drag-over"));
      strip.addEventListener("drop", (e) => { e.preventDefault(); strip.classList.remove("drag-over"); if (dragLib) { pushItem(dragLib); dragLib = null; } });
    }
  }

  // -------------------------------------------------------------------------
  // LAYOUTS (Scaled Live Previews + Discover Templates + 4-Zone Editor)
  // -------------------------------------------------------------------------
  function renderMiniCanvas(sh, maxW = 180, maxH = 92) {
    const cw = sh.canvas_width || 1920, ch = sh.canvas_height || 1080;
    const sc = Math.min(maxW / cw, maxH / ch);
    const w = Math.max(16, Math.round(cw * sc)), h = Math.max(12, Math.round(ch * sc));
    const plMap = Object.fromEntries(state.playlists.map(p => [p.id, p]));
    const bgCanvas = (sh.background_color && sh.background_color !== "transparent") ? sh.background_color : "#000000";
    const sorted = (sh.regions || []).slice().sort((a, b) => (a.zindex || 0) - (b.zindex || 0));
    const regs = sorted.map(r => {
      const rx = Math.round(r.left || 0), ry = Math.round(r.top || 0);
      const rw = Math.max(2, Math.round(r.width || cw)), rh = Math.max(2, Math.round(r.height || ch));
      const op = (r.opacity !== undefined && r.opacity !== null && Number.isFinite(Number(r.opacity)))
        ? `opacity:${Math.max(0, Math.min(1, Number(r.opacity)))};` : "";
      const zi = `z-index:${Math.round(r.zindex || 1)};`;
      if (r.kind === "playlist") {
        const pl = plMap[r.playlist_id] || null;
        const th = pl && pl.items && pl.items.find(it => it.thumb_url);
        if (th) {
          const fit = r.fit === "fit" ? "contain" : "cover";
          return `<img src="${esc(th.thumb_url)}" style="position:absolute;left:${rx}px;top:${ry}px;width:${rw}px;height:${rh}px;${zi}${op}object-fit:${fit};display:block;" />`;
        }
        return `<div style="position:absolute;left:${rx}px;top:${ry}px;width:${rw}px;height:${rh}px;${zi}${op}background:rgba(37,99,235,0.45);border:2px solid rgba(255,255,255,0.35);box-sizing:border-box;"></div>`;
      }
      if (r.kind === "url") {
        return `<div style="position:absolute;left:${rx}px;top:${ry}px;width:${rw}px;height:${rh}px;${zi}${op}background:rgba(14,165,233,0.45);border:2px solid rgba(255,255,255,0.4);box-sizing:border-box;"></div>`;
      }
      if (r.kind === "html") {
        const cleanCss = O.sanitizeCssDecl(r.css || "");
        if (r.shape) {
          return `<div style="position:absolute;left:${rx}px;top:${ry}px;width:${rw}px;height:${rh}px;${zi}${op}box-sizing:border-box;${cleanCss}"></div>`;
        }
        const fontFam = (r.fonts && r.fonts[0]) ? String(r.fonts[0]).replace(/["'\\]/g, "") : "Georgia";
        const safeBody = O.sanitizeHtml(r.html || "");
        return `<div style="position:absolute;left:${rx}px;top:${ry}px;width:${rw}px;min-height:${rh}px;${zi}${op}box-sizing:border-box;overflow:hidden;font-family:'${esc(fontFam)}',Georgia,sans-serif;${cleanCss}">${safeBody}</div>`;
      }
      return "";
    }).join("");
    return `<div style="position:relative;width:${w}px;height:${h}px;background:${esc(bgCanvas)};overflow:hidden;border-radius:4px;box-shadow:inset 0 0 0 1px rgba(255,255,255,0.08);"><div style="position:absolute;left:0;top:0;width:${cw}px;height:${ch}px;transform:scale(${sc});transform-origin:0 0;pointer-events:none;background:${esc(bgCanvas)};">${regs}</div></div>`;
  }

  function openUseTemplateModal(tpl) {
    const orientLbl = (tpl.canvas_height || 1080) > (tpl.canvas_width || 1920) ? "Portrait (9:16)" : "Landscape (16:9)";
    openModal({
      title: `Template — ${tpl.name}`,
      size: "wide",
      bodyHtml: `
        <div style="display:flex;flex-direction:column;gap:14px;">
          <div class="tpl-modal-stage">${renderMiniCanvas(tpl, 520, 310)}</div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <span class="pill pill-orange">${esc(tpl.category)}</span>
            <span class="pill pill-gray">${tpl.canvas_width}×${tpl.canvas_height} • ${orientLbl}</span>
            <span class="pill pill-gray">${(tpl.regions || []).length} editable layer(s)</span>
          </div>
          <div class="muted" style="font-size:13px;">${esc(tpl.description || "")}</div>
          <div class="form-field">
            <label>New Layout Name*</label>
            <input class="input" id="ut-name" value="${esc(tpl.name)}" placeholder="Enter a name for your copy..." />
          </div>
        </div>
      `,
      footerHtml: `<button class="btn btn-gray" id="ut-cancel">Cancel</button><button class="btn btn-primary" id="ut-ok">Use Template &amp; Edit</button>`,
      onMount: (body, ft) => {
        const inp = body.querySelector("#ut-name");
        setTimeout(() => { inp.focus(); inp.select(); }, 20);
        ft.querySelector("#ut-cancel").addEventListener("click", closeModal);
        ft.querySelector("#ut-ok").addEventListener("click", async () => {
          const name = inp.value.trim();
          if (!name) return toast("Layout name is required.", "err");
          try {
            const created = await api("/api/shows", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                name,
                canvas_width: tpl.canvas_width,
                canvas_height: tpl.canvas_height,
                background_color: tpl.background_color || "#000000",
                regions: tpl.regions || [],
              }),
            });
            closeModal();
            state.layoutTab = "mine";
            state.selectedRegionIdx = 0;
            await loadAll();
            toast(`Created "${name}" from template`, "ok");
            navigate("layouts", { editingShowId: created.id });
          } catch (err) {
            toast(err.message, "err");
          }
        });
      },
    });
  }

  function openAddLayoutModal() {
    openModal({
      title: "Select Screen Type — New Layout",
      size: "",
      bodyHtml: `
        <div class="form-field"><label>Layout Name*</label><input class="input" id="nl-name" placeholder="e.g. Lobby Split Screen" /></div>
        <div class="alert-tile-grid" style="grid-template-columns:repeat(2,1fr);">
          ${[["1920x1080", "16:9 Landscape (1080p)"], ["3840x2160", "16:9 Landscape (4K)"], ["1080x1920", "9:16 Portrait (1080p)"], ["2160x3840", "9:16 Portrait (4K)"]].map(([sz, lbl], i) =>
            `<div class="alert-tile ${i === 0 ? "selected" : ""}" data-lsz="${sz}"><strong>${lbl}</strong><span class="muted">${sz}</span></div>`).join("")}
        </div>
      `,
      footerHtml: `<button class="btn btn-gray" id="nl-cancel">Cancel</button><button class="btn btn-primary" id="nl-ok">Create Layout</button>`,
      onMount: (body, ft) => {
        let sz = "1920x1080";
        body.querySelectorAll("[data-lsz]").forEach(t => t.addEventListener("click", () => {
          sz = t.dataset.lsz;
          body.querySelectorAll("[data-lsz]").forEach(x => x.classList.toggle("selected", x === t));
        }));
        ft.querySelector("#nl-cancel").addEventListener("click", closeModal);
        ft.querySelector("#nl-ok").addEventListener("click", async () => {
          const name = body.querySelector("#nl-name").value.trim(); if (!name) return toast("Name required.", "err");
          const [cw, ch] = sz.split("x").map(Number);
          const created = await api("/api/shows", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, canvas_width: cw, canvas_height: ch, regions: [] }) });
          closeModal(); state.layoutTab = "mine"; await loadAll(); navigate("layouts", { editingShowId: created.id });
        });
      },
    });
  }

  function renderLayouts() {
    const el = document.getElementById("view-layouts");
    if (state.editingShowId) { O.views.renderLayoutEditor && O.views.renderLayoutEditor(el); return; }

    const subTabsHtml = `
      <div class="layout-subtabs">
        <button type="button" class="layout-subtab ${state.layoutTab === "mine" ? "active" : ""}" id="lay-tab-mine">My Layouts (${state.shows.length})</button>
        <button type="button" class="layout-subtab ${state.layoutTab === "templates" ? "active" : ""}" id="lay-tab-tpl">Discover Templates (${state.layoutTemplates.length})</button>
      </div>`;

    if (state.layoutTab === "templates") {
      const q = (state.templateSearch || "").trim().toLowerCase();
      const cats = ["All", ...(state.layoutTemplateCategories || [])];
      const filtered = (state.layoutTemplates || []).filter(t => {
        if (state.templateCategory && state.templateCategory !== "All" && t.category !== state.templateCategory) return false;
        if (state.templateOrientation !== "all" && t.orientation !== state.templateOrientation) return false;
        if (!q) return true;
        const hay = `${t.name} ${t.category} ${t.description || ""} ${(t.tags || []).join(" ")}`.toLowerCase();
        return hay.includes(q);
      });

      el.innerHTML = `
        ${subTabsHtml}
        <div class="tpl-hero">
          <h2>What will you display today?</h2>
          <p class="muted">Pick an original, royalty-free template and customize text, colors, shapes, and playlists in the Layout Editor.</p>
          <div class="tpl-search-wrap">
            <input type="search" class="input tpl-search-input" id="tpl-search" placeholder="Search templates (e.g. menu, giveaway, holiday, banquet)..." value="${esc(state.templateSearch)}" />
            ${O.searchIconSvg()}
          </div>
        </div>
        <div class="tpl-filter-bar">
          <div class="tpl-cat-pills">
            ${cats.map(c => `<button type="button" class="tpl-pill ${state.templateCategory === c ? "active" : ""}" data-tpl-cat="${esc(c)}">${esc(c)}</button>`).join("")}
          </div>
          <div class="tpl-filter-right">
            <select class="select" id="tpl-orient" style="width:185px;">
              <option value="all" ${state.templateOrientation === "all" ? "selected" : ""}>All orientations</option>
              <option value="landscape" ${state.templateOrientation === "landscape" ? "selected" : ""}>Landscape (16:9)</option>
              <option value="portrait" ${state.templateOrientation === "portrait" ? "selected" : ""}>Portrait (9:16)</option>
            </select>
            <button type="button" class="btn btn-primary" id="tpl-blank-btn">Create Blank Layout</button>
          </div>
        </div>
        ${!filtered.length
          ? `<div class="card muted" style="text-align:center;padding:42px;">No templates match your search. Try clearing filters or click <strong>Create Blank Layout</strong>.</div>`
          : `<div class="tpl-grid">${filtered.map(t => `
              <div class="tpl-card" data-tpl-preview="${esc(t.id)}">
                <div class="tpl-preview-stage">${renderMiniCanvas(t, 290, 174)}</div>
                <div class="tpl-card-body">
                  <div class="tpl-card-title">${esc(t.name)}</div>
                  <div class="tpl-card-desc muted">${esc(t.description || "")}</div>
                  <div class="tpl-card-meta">
                    <span class="pill pill-orange">${esc(t.category)}</span>
                    <span class="pill pill-gray">${t.orientation === "portrait" ? "Portrait 9:16" : "Landscape 16:9"}</span>
                  </div>
                  <div class="tpl-card-actions">
                    <button type="button" class="btn btn-sm" data-tpl-preview-btn="${esc(t.id)}">Preview</button>
                    <button type="button" class="btn btn-sm btn-primary" data-tpl-use="${esc(t.id)}">Use Template</button>
                  </div>
                </div>
              </div>`).join("")}</div>`}
      `;

      el.querySelector("#lay-tab-mine").addEventListener("click", () => { state.layoutTab = "mine"; renderLayouts(); });
      el.querySelector("#lay-tab-tpl").addEventListener("click", () => { state.layoutTab = "templates"; renderLayouts(); });
      el.querySelector("#tpl-search").addEventListener("input", (e) => {
        const pos = e.target.selectionStart;
        state.templateSearch = e.target.value;
        renderLayouts();
        const inp = el.querySelector("#tpl-search");
        if (inp) { inp.focus(); if (pos !== null) inp.setSelectionRange(pos, pos); }
      });
      el.querySelectorAll("[data-tpl-cat]").forEach(b => b.addEventListener("click", () => {
        state.templateCategory = b.dataset.tplCat; renderLayouts();
      }));
      el.querySelector("#tpl-orient").addEventListener("change", (e) => {
        state.templateOrientation = e.target.value; renderLayouts();
      });
      el.querySelector("#tpl-blank-btn").addEventListener("click", openAddLayoutModal);
      el.querySelectorAll("[data-tpl-use]").forEach(b => b.addEventListener("click", (e) => {
        e.stopPropagation();
        const tpl = state.layoutTemplates.find(x => x.id === b.dataset.tplUse);
        if (tpl) openUseTemplateModal(tpl);
      }));
      el.querySelectorAll("[data-tpl-preview-btn], [data-tpl-preview]").forEach(b => b.addEventListener("click", (e) => {
        if (e.target.closest("[data-tpl-use]")) return;
        const id = b.dataset.tplPreviewBtn || b.dataset.tplPreview;
        const tpl = state.layoutTemplates.find(x => x.id === id);
        if (tpl) openUseTemplateModal(tpl);
      }));
      return;
    }

    const q = state.layoutSearch.trim().toLowerCase();
    const list = state.shows.filter(sh => {
      if (state.layoutFilter === "multi" && (sh.regions || []).length <= 1 && !(sh.canvas_width && sh.canvas_height)) return false;
      return !q || sh.name.toLowerCase().includes(q) || sh.id.toLowerCase().includes(q);
    });

    const menu = (sh) => `
      <div class="action-menu-wrap"><button type="button" class="btn-icon-dots" data-menu-toggle>&#8942;</button><div class="action-menu-dropdown hidden">
        <button type="button" class="action-menu-item" data-lact="edit" data-shid="${esc(sh.id)}">Edit</button>
        <button type="button" class="action-menu-item" data-lact="dup" data-shid="${esc(sh.id)}">Duplicate</button>
        <div class="action-menu-divider"></div>
        <button type="button" class="action-menu-item danger" data-lact="delete" data-shid="${esc(sh.id)}">Delete</button>
      </div></div>`;

    const bodyHtml = !list.length
      ? `<div class="card muted" style="text-align:center;padding:36px;">No layouts yet. Click <strong>Add Layout</strong> or browse <strong>Discover Templates</strong>.</div>`
      : state.layoutViewMode === "grid"
      ? `<div class="playlist-grid">` + list.map(sh => `
          <div class="playlist-card">
            <div class="layout-mini-thumb" style="cursor:pointer;height:142px;" data-open-show="${esc(sh.id)}">${renderMiniCanvas(sh, 240, 126)}</div>
            <div class="pl-card-body">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <button type="button" class="name-link" data-open-show="${esc(sh.id)}">${esc(sh.name)}</button>
                ${menu(sh)}
              </div>
              <div style="display:flex;gap:5px;margin-top:6px;flex-wrap:wrap;">
                <span class="pill pill-orange">${sh.canvas_width && sh.canvas_height ? `${sh.canvas_width}×${sh.canvas_height}` : "Fullscreen"}</span>
                <span class="pill pill-gray">${(sh.regions || []).length} zone(s)</span>
                <span class="muted">${screenUsageCount(sh.id)} screen(s)</span>
              </div>
            </div>
          </div>`).join("") + `</div>`
      : `<div class="yd-table-wrap"><table class="yd-table"><thead><tr><th style="width:104px;">Preview</th><th>Name</th><th>Resolution</th><th>Zones</th><th>Used By</th><th style="width:52px;text-align:right;">Actions</th></tr></thead><tbody>${list.map(sh => `
          <tr>
            <td><div style="cursor:pointer;" data-open-show="${esc(sh.id)}">${renderMiniCanvas(sh, 90, 48)}</div></td>
            <td><button type="button" class="name-link" data-open-show="${esc(sh.id)}">${esc(sh.name)}</button><div class="muted"><code>${esc(sh.id)}</code></div></td>
            <td>${sh.canvas_width && sh.canvas_height ? `${sh.canvas_width}×${sh.canvas_height}` : "Fullscreen"}</td>
            <td>${(sh.regions || []).length}</td>
            <td class="muted">${screenUsageCount(sh.id)} screen(s)</td>
            <td style="text-align:right;">${menu(sh)}</td>
          </tr>`).join("")}</tbody></table></div>`;

    el.innerHTML = `
      ${subTabsHtml}
      <div class="toolbar">
        <div class="toolbar-left">
          <div class="search-wrap"><input type="search" class="input" id="lay-search" placeholder="Search layouts..." value="${esc(state.layoutSearch)}" style="width:230px;" />${O.searchIconSvg()}</div>
          <div class="segmented">
            <button type="button" id="lay-f-all" class="${state.layoutFilter === "all" ? "active" : ""}">All (${state.shows.length})</button>
            <button type="button" id="lay-f-multi" class="${state.layoutFilter === "multi" ? "active" : ""}">Multi-Region / 4K</button>
          </div>
        </div>
        <div class="toolbar-right">
          <div class="segmented"><button type="button" id="lay-v-grid" class="${state.layoutViewMode === "grid" ? "active" : ""}">&#9638;</button><button type="button" id="lay-v-list" class="${state.layoutViewMode === "list" ? "active" : ""}">&#9776;</button></div>
        </div>
      </div>
      ${bodyHtml}
      <div class="bottom-action-bar"><button type="button" class="btn btn-primary" id="lay-new-btn">Add Layout</button><button type="button" class="btn" id="lay-browse-tpl-btn">Browse Templates</button><span class="muted">${list.length} layouts</span></div>
    `;

    el.querySelector("#lay-tab-mine").addEventListener("click", () => { state.layoutTab = "mine"; renderLayouts(); });
    el.querySelector("#lay-tab-tpl").addEventListener("click", () => { state.layoutTab = "templates"; renderLayouts(); });
    el.querySelector("#lay-browse-tpl-btn").addEventListener("click", () => { state.layoutTab = "templates"; renderLayouts(); });
    O.wireMenuToggles && O.wireMenuToggles(el);
    el.querySelector("#lay-search").addEventListener("input", (e) => {
      const pos = e.target.selectionStart;
      state.layoutSearch = e.target.value; renderLayouts();
      const inp = el.querySelector("#lay-search"); inp.focus();
      if (pos !== null) inp.setSelectionRange(pos, pos);
    });
    el.querySelector("#lay-f-all").addEventListener("click", () => { state.layoutFilter = "all"; renderLayouts(); });
    el.querySelector("#lay-f-multi").addEventListener("click", () => { state.layoutFilter = "multi"; renderLayouts(); });
    el.querySelector("#lay-v-grid").addEventListener("click", () => { state.layoutViewMode = "grid"; renderLayouts(); });
    el.querySelector("#lay-v-list").addEventListener("click", () => { state.layoutViewMode = "list"; renderLayouts(); });
    el.querySelector("#lay-new-btn").addEventListener("click", openAddLayoutModal);
    el.querySelectorAll("[data-open-show]").forEach(b => b.addEventListener("click", () => { state.selectedRegionIdx = 0; navigate("layouts", { editingShowId: b.dataset.openShow }); }));
    el.querySelectorAll("[data-lact]").forEach(item => item.addEventListener("click", async () => {
      const sh = state.shows.find(x => x.id === item.dataset.shid); closeAllActionMenus(); if (!sh) return;
      try {
        if (item.dataset.lact === "edit") { state.selectedRegionIdx = 0; navigate("layouts", { editingShowId: sh.id }); }
        else if (item.dataset.lact === "dup") {
          await api("/api/shows", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: `${sh.name} (Copy)`, canvas_width: sh.canvas_width, canvas_height: sh.canvas_height, background_color: sh.background_color || "#000000", regions: sh.regions }) });
          toast("Layout duplicated", "ok"); await loadAll();
        } else if (item.dataset.lact === "delete") {
          if (!(await confirmModal({ title: `Delete "${sh.name}"?`, message: `Assigned to ${screenUsageCount(sh.id)} screen(s). Deleting clears those assignments and schedule rules referencing this layout.`, confirmLabel: "Delete Layout", danger: true }))) return;
          await api(`/api/shows/${encodeURIComponent(sh.id)}`, { method: "DELETE" });
          toast(`Deleted "${sh.name}"`, "ok"); await loadAll();
        }
      } catch (err) { toast(err.message, "err"); }
    }));
  }

  // Page-level drag-and-drop upload while on Media view (ignored when modal is open)
  let dragDepth = 0;
  let overlayEl = null;
  document.addEventListener("dragenter", (e) => {
    const modal = document.getElementById("modal-backdrop");
    if (state.view !== "media" || state.editingMediaId || (modal && !modal.classList.contains("hidden")) || !e.dataTransfer || !Array.from(e.dataTransfer.types).includes("Files")) return;
    dragDepth++;
    if (!overlayEl) { overlayEl = document.createElement("div"); overlayEl.className = "page-drop-overlay"; overlayEl.textContent = "Drop files to upload to OnDeck Media"; document.body.appendChild(overlayEl); }
  });
  document.addEventListener("dragleave", () => { if (dragDepth > 0) dragDepth--; if (dragDepth === 0 && overlayEl) { overlayEl.remove(); overlayEl = null; } });
  document.addEventListener("dragover", (e) => { if (state.view === "media" && overlayEl) e.preventDefault(); });
  document.addEventListener("drop", async (e) => {
    if (state.view !== "media" || !overlayEl) return;
    e.preventDefault(); dragDepth = 0; overlayEl.remove(); overlayEl = null;
    const dropped = Array.from(e.dataTransfer.files || []);
    if (!dropped.length) return;
    try {
      for (const f of dropped) { const fd = new FormData(); fd.append("file", f); await api("/api/media/upload", { method: "POST", body: fd }); }
      toast(`Uploaded ${dropped.length} file(s)`, "ok"); await loadAll();
    } catch (err) { toast(`Upload failed: ${err.message}`, "err"); }
  });

  O.views.renderMedia = renderMedia;
  O.views.renderPlaylists = renderPlaylists;
  O.views.renderLayouts = renderLayouts;
  O.openAddMediaModal = openAddMediaModal;
})();

(() => {
  const O = window.OnDeck;
  const { state, esc, safeHttpUrl, sanitizeHtml, sanitizeCssDecl, toast, api, openModal, confirmModal, loadAll, navigate } = O;

  const FONTS = [
    "Georgia", "Arial", "Helvetica", "Verdana", "Times New Roman",
    "Trebuchet MS", "Impact", "Courier New", "Montserrat", "Oswald",
    "Roboto", "Playfair Display", "Cinzel",
  ];

  // 70-swatch Yodeck-inspired palette (7 rows x 10 columns)
  const SWATCHES = [
    "transparent", "#000000", "#333333", "#555555", "#888888", "#bbbbbb", "#dddddd", "#f3f4f6", "#ffffff", "#ff9900",
    "#ff0000", "#f26f26", "#ffff00", "#00cc44", "#00cccc", "#0066ff", "#6600cc", "#cc00cc", "#ff6699", "#996633",
    "#ffcccc", "#ffe0cc", "#ffffcc", "#ccffcc", "#ccffff", "#cce0ff", "#e0ccff", "#ffccff", "#ffd9e6", "#e6d5c3",
    "#ff9999", "#ffc299", "#ffff99", "#99e699", "#99e6e6", "#99c2ff", "#c299ff", "#ff99ff", "#ffb3cc", "#d2b48c",
    "#e06666", "#f6a26d", "#f5d76e", "#66b266", "#5bc0be", "#5b9bd5", "#8e7cc3", "#c27ba0", "#e06c9f", "#b8860b",
    "#b30000", "#df5e17", "#cc9900", "#008000", "#008080", "#0047ab", "#4b0082", "#800080", "#99004d", "#663300",
    "#660000", "#803300", "#665500", "#004400", "#004444", "#002266", "#29004d", "#440044", "#4d0026", "#3b2000",
  ];

  // Crisp inline SVG icon helpers (zero raw Unicode UI glyphs)
  const ICO = {
    alignLeft: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M2 3.5h12M2 7h8M2 10.5h10M2 14h6"/></svg>`,
    alignCenter: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M2 3.5h12M4 7h8M3 10.5h10M5 14h6"/></svg>`,
    alignRight: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M2 3.5h12M6 7h8M4 10.5h10M8 14h6"/></svg>`,
    shadow: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"><path d="M4 12V4h5.5a2 2 0 0 1 0 4H4M4 8h6a2 2 0 0 1 0 4H4" opacity="0.35" transform="translate(1.8 1.6)"/><path d="M3.5 11.5v-8H8a2 2 0 0 1 0 4H3.5M3.5 7.5h5a2 2 0 0 1 0 4H3.5" opacity="0"/></svg>`,
    textShadow: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M5 12.5h8" opacity="0.35"/><path d="M4.5 12L8 3l3.5 9M5.8 9h4.4" stroke-linejoin="round"/><path d="M6.2 13L9.5 4.2" opacity="0.3"/></svg>`,
    boxFill: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="2.5" y="2.5" width="11" height="11" rx="2"/><rect x="5" y="5" width="6" height="6" rx="1" fill="currentColor" stroke="none" opacity="0.6"/></svg>`,
    lock: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="7" width="10" height="7" rx="1.5"/><path d="M5 7V5a3 3 0 0 1 6 0v2"/></svg>`,
    unlock: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="7" width="10" height="7" rx="1.5"/><path d="M5 7V5a3 3 0 0 1 5.6-1.4"/></svg>`,
    dup: `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.9"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`,
    trash: `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/></svg>`,
    editText: `<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M11.5 2.5l2 2L5.5 12.5H3.5v-2z"/><path d="M9.5 4.5l2 2"/></svg>`,
    bulletList: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="3" cy="4" r="1" fill="currentColor" stroke="none"/><circle cx="3" cy="8" r="1" fill="currentColor" stroke="none"/><circle cx="3" cy="12" r="1" fill="currentColor" stroke="none"/><path d="M6 4h8M6 8h8M6 12h8"/></svg>`,
    numList: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M2.2 3.2L3 2.5v3M2 8.2c0-.7 1.6-.9 1.6 0 0 .5-1.6 1.5-1.6 1.8h1.8M2.1 12.2h1.2c.6 0 .6 1.1-.2 1.1.8 0 .8 1.2-.2 1.2H2"/><path d="M6.2 4h7.8M6.2 8h7.8M6.2 12h7.8"/></svg>`,
    alLeft: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M2.5 2v12"/><rect x="5" y="4.5" width="8.5" height="3" rx="0.8" fill="currentColor" stroke="none"/><rect x="5" y="9" width="5.5" height="3" rx="0.8" fill="currentColor" stroke="none" opacity="0.65"/></svg>`,
    alCenter: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M8 2v12" opacity="0.5"/><rect x="3" y="4.5" width="10" height="3" rx="0.8" fill="currentColor" stroke="none"/><rect x="4.8" y="9" width="6.4" height="3" rx="0.8" fill="currentColor" stroke="none" opacity="0.65"/></svg>`,
    alRight: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M13.5 2v12"/><rect x="2.5" y="4.5" width="8.5" height="3" rx="0.8" fill="currentColor" stroke="none"/><rect x="5.5" y="9" width="5.5" height="3" rx="0.8" fill="currentColor" stroke="none" opacity="0.65"/></svg>`,
    alTop: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M2 2.5h12"/><rect x="4.5" y="5" width="3" height="8.5" rx="0.8" fill="currentColor" stroke="none"/><rect x="9" y="5" width="3" height="5.5" rx="0.8" fill="currentColor" stroke="none" opacity="0.65"/></svg>`,
    alMiddle: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M2 8h12" opacity="0.5"/><rect x="4.5" y="3" width="3" height="10" rx="0.8" fill="currentColor" stroke="none"/><rect x="9" y="4.8" width="3" height="6.4" rx="0.8" fill="currentColor" stroke="none" opacity="0.65"/></svg>`,
    alBottom: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M2 13.5h12"/><rect x="4.5" y="2.5" width="3" height="8.5" rx="0.8" fill="currentColor" stroke="none"/><rect x="9" y="5.5" width="3" height="5.5" rx="0.8" fill="currentColor" stroke="none" opacity="0.65"/></svg>`,
    chevUp: `<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 10 8 6 12 10"/></svg>`,
    chevDown: `<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 6 8 10 12 6"/></svg>`,
    typeText: `<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M3 4V3h10v1M8 3v10M5.5 13h5"/></svg>`,
    typePlaylist: `<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M2.5 4h8M2.5 8h8M2.5 12h5"/><polygon points="11,9.5 14,11.5 11,13.5" fill="currentColor" stroke="none"/></svg>`,
    typeWeb: `<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="8" cy="8" r="5.5"/><path d="M2.5 8h11M8 2.5a8 8 0 0 1 0 11M8 2.5a8 8 0 0 0 0 11"/></svg>`,
    typeShape: `<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="2.5" y="5.5" width="7" height="7" rx="1"/><circle cx="10.5" cy="5.5" r="3"/></svg>`,
    shapeRect: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="2" y="3.5" width="12" height="9"/></svg>`,
    shapeRounded: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="2" y="3.5" width="12" height="9" rx="3"/></svg>`,
    shapeCircle: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="8" cy="8" r="5.5"/></svg>`,
    shapeLine: `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M2 8h12"/></svg>`,
  };

  // Local editor UI state (persists across re-renders)
  let activePop = null;            // 'bg' | 'fg' | 'rbg' | 'pos' | 'border' | 'rail-media' | 'rail-pl' | 'rail-web' | 'rail-txt' | 'rail-shape'
  let editingInline = false;       // true when double-clicked into canvas contenteditable
  let inspectorTab = "props";      // 'props' | 'layers'
  let rootEl = null;
  let lastRegionClickIdx = -1;
  let lastRegionClickTs = 0;
  let savedSelectionRange = null;
  let savedSelectionHostId = null;
  let initialDraftJson = "";
  let pendingTempMedia = [];       // [{ tempId, media }] created only on Save
  let resizeTimer = null;
  let textSnapDone = false;

  // -------------------------------------------------------------------------
  // CSS, Color & HTML Helpers
  // -------------------------------------------------------------------------
  function parseInlineCss(cssStr) {
    const out = {};
    if (!cssStr || typeof cssStr !== "string" || cssStr.includes("{")) return out;
    cssStr.split(";").forEach(pair => {
      const idx = pair.indexOf(":");
      if (idx === -1) return;
      const k = pair.slice(0, idx).trim().toLowerCase();
      const v = pair.slice(idx + 1).trim();
      if (k && v) out[k] = v;
    });
    return out;
  }

  function serializeInlineCss(obj) {
    const keys = Object.keys(obj).filter(k => obj[k] !== undefined && obj[k] !== null && String(obj[k]).trim() !== "");
    if (!keys.length) return "";
    return sanitizeCssDecl(keys.map(k => `${k}: ${String(obj[k]).trim()}`).join("; "));
  }

  function parsePx(val, fallback) {
    const n = parseFloat(String(val || ""));
    return Number.isFinite(n) ? n : fallback;
  }

  function parseRgb(color) {
    if (!color) return null;
    const c = String(color).trim().toLowerCase();
    if (c === "transparent") return null;
    if (/^#[0-9a-f]{6}$/i.test(c)) {
      return [parseInt(c.slice(1, 3), 16), parseInt(c.slice(3, 5), 16), parseInt(c.slice(5, 7), 16)];
    }
    if (/^#[0-9a-f]{3}$/i.test(c)) {
      return [parseInt(c[1] + c[1], 16), parseInt(c[2] + c[2], 16), parseInt(c[3] + c[3], 16)];
    }
    const m = c.match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/);
    if (m) return [Number(m[1]), Number(m[2]), Number(m[3])];
    if (c === "white") return [255, 255, 255];
    if (c === "black") return [0, 0, 0];
    return null;
  }

  function rgbToHex(color, fallback = "#ffffff") {
    const rgb = parseRgb(color);
    if (!rgb) return fallback;
    const h = (n) => Math.max(0, Math.min(255, Math.round(n))).toString(16).padStart(2, "0");
    return `#${h(rgb[0])}${h(rgb[1])}${h(rgb[2])}`;
  }

  function colorLuminance(colorStr) {
    const rgb = parseRgb(colorStr);
    if (!rgb) return 1;
    return (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) / 255;
  }

  function sanitizeRichHtml(raw) {
    return sanitizeHtml(String(raw || ""));
  }

  function unwrapLegacyTableHtml(html) {
    const s = String(html || "").trim();
    if (!/<table/i.test(s)) return sanitizeRichHtml(s);
    const doc = new DOMParser().parseFromString(`<body>${sanitizeRichHtml(s)}</body>`, "text/html");
    const tables = doc.body.querySelectorAll("table");
    if (tables.length === 1) {
      const cells = tables[0].querySelectorAll("td, th");
      if (cells.length >= 1) {
        const parts = Array.from(cells)
          .map(c => sanitizeRichHtml(c.innerHTML).replace(/\s*\n\s*/g, " ").trim())
          .filter(Boolean);
        return parts.join("<br>");
      }
    }
    return sanitizeRichHtml(doc.body.innerHTML).replace(/\s*\n\s*/g, " ");
  }

  function stripHtmlToText(html) {
    return O.stripHtmlToText(html).replace(/\s+/g, " ").trim();
  }

  function isShapeRegion(r) {
    return r && r.kind === "html" && Boolean(r.shape);
  }

  function layerTypeIcon(r) {
    if (!r) return ICO.typeText;
    if (r.kind === "playlist") return ICO.typePlaylist;
    if (r.kind === "url") return ICO.typeWeb;
    if (isShapeRegion(r)) return ICO.typeShape;
    return ICO.typeText;
  }

  function regionDisplayName(r, idx, plMap) {
    if (!r) return `Layer #${idx + 1}`;
    if (r.kind === "playlist") return (plMap[r.playlist_id] && plMap[r.playlist_id].name) || "Playlist";
    if (r.kind === "widget") {
      const names = { clock: "Live Clock", countdown: "Countdown", qrcode: "QR Code", ticker: "Ticker", weather: "Weather" };
      return names[r.widget_type] || "Widget";
    }
    if (r.kind === "url") {
      try { return new URL(r.url).hostname; } catch { return r.url || "Web Page"; }
    }
    if (r.shape) {
      const names = { rect: "Rectangle", rounded: "Rounded Card", circle: "Circle", line: "Divider Line" };
      return names[r.shape] || "Shape";
    }
    const txt = stripHtmlToText(r.html);
    if (!txt) return `Text #${idx + 1}`;
    return txt.length > 26 ? txt.slice(0, 25) + "…" : txt;
  }

  function getRegionCssObj(r) {
    const css = parseInlineCss(r.css || "");
    const font = (css["font-family"] || (r.fonts && r.fonts[0]) || "Georgia").replace(/["']/g, "").split(",")[0].trim();
    const isHdr = (r.height || 0) <= 160;
    if (!css["font-family"]) css["font-family"] = font;
    if (!css["font-size"]) css["font-size"] = `${isHdr ? 72 : 44}px`;
    if (!css["font-weight"]) css["font-weight"] = isHdr ? "700" : "400";
    if (!css["color"]) css["color"] = "#ffffff";
    if (!css["text-align"]) css["text-align"] = "center";
    if (!css["line-height"]) css["line-height"] = "120%";
    return css;
  }

  function setRegionCssProp(r, key, val) {
    const css = parseInlineCss(r.css || "");
    if (val === null || val === undefined || String(val).trim() === "") {
      delete css[key];
    } else {
      css[key] = String(val).trim();
    }
    r.css = serializeInlineCss(css);
    if (key === "font-family") {
      r.fonts = [String(val).replace(/["']/g, "").split(",")[0].trim()];
    }
    if (key === "background-color") {
      r.transparent = String(val).trim().toLowerCase() === "transparent";
    }
  }

  // Pixel-exact 1:1 native canvas rendering scaled cleanly via CSS transform
  function applyNativeCss(targetEl, r, scale) {
    const css = getRegionCssObj(r);
    const natW = Math.max(20, Math.round(r.width || 400));
    const natH = Math.max(8, Math.round(r.height || 120));
    const isShape = isShapeRegion(r);

    targetEl.style.width = `${natW}px`;
    targetEl.style.minHeight = `${natH}px`;
    targetEl.style.height = isShape ? `${natH}px` : "auto";
    targetEl.style.transform = `scale(${scale})`;
    targetEl.style.transformOrigin = "0 0";
    targetEl.style.fontFamily = `"${(css["font-family"] || "Georgia").replace(/["']/g, "")}", Georgia, serif`;
    targetEl.style.fontSize = css["font-size"] || "44px";
    targetEl.style.fontWeight = css["font-weight"] || "400";
    targetEl.style.fontStyle = css["font-style"] || "normal";
    targetEl.style.textDecoration = css["text-decoration"] || "none";
    targetEl.style.color = css["color"] || "#ffffff";
    const bgVal = (css["background-color"] || "transparent").trim().toLowerCase();
    targetEl.style.backgroundColor = (r.transparent || bgVal === "transparent") ? "transparent" : (css["background-color"] || "transparent");
    targetEl.style.lineHeight = css["line-height"] || "120%";
    targetEl.style.letterSpacing = css["letter-spacing"] || "0px";
    targetEl.style.textAlign = css["text-align"] || "center";
    targetEl.style.direction = css["direction"] || "ltr";
    targetEl.style.textShadow = css["text-shadow"] || "none";
    targetEl.style.borderRadius = css["border-radius"] || "0px";
    targetEl.style.padding = css["padding"] || "0px";
    targetEl.style.border = (css["border"] && css["border"] !== "none") ? css["border"] : "none";
  }

  function swatchPopoverHtml(popId, curColor, allowTransparent, alignRight = false) {
    const hex = rgbToHex(curColor, "#ffffff");
    const hiddenCls = activePop === popId ? "" : " hidden";
    return `
      <div class="ctx-popover${alignRight ? " right" : ""}${hiddenCls}" data-pop="${popId}">
        <div class="swatch-grid">
          ${SWATCHES.filter(s => allowTransparent || s !== "transparent").map(sw => `
            <button type="button" class="swatch-btn ${sw === "transparent" ? "is-transparent" : ""}" data-swatch="${popId}:${sw}" title="${sw}" style="${sw !== "transparent" ? `background:${sw};` : ""}${sw.toLowerCase() === String(curColor || "").toLowerCase() ? "outline:2px solid var(--orange);outline-offset:1px;" : ""}"></button>
          `).join("")}
        </div>
        <div style="display:flex;align-items:center;gap:6px;">
          <input type="color" data-picker="${popId}" value="${esc(hex)}" style="width:30px;height:26px;padding:0;border:1px solid var(--border);border-radius:4px;cursor:pointer;" />
          <input type="text" class="input" data-hex="${popId}" value="${esc(curColor || (allowTransparent ? "transparent" : "#000000"))}" style="flex:1;padding:3px 7px;font-size:11.5px;font-family:monospace;" />
          ${allowTransparent ? `<button type="button" class="btn btn-sm" data-swatch="${popId}:transparent" style="padding:3px 6px;font-size:10.5px;">Clear</button>` : ""}
        </div>
      </div>`;
  }

  // Selection tracking helpers (preserve partial text selection across popovers/toolbars)
  function captureEditorSelection() {
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0 || sel.isCollapsed) {
      savedSelectionRange = null;
      savedSelectionHostId = null;
      return false;
    }
    const range = sel.getRangeAt(0);
    const node = range.commonAncestorContainer;
    const elNode = node.nodeType === 1 ? node : node.parentElement;
    if (!elNode || !elNode.closest) return false;
    const host = elNode.closest("#le-inline-editor, #le-rte");
    if (!host) return false;
    savedSelectionRange = range.cloneRange();
    savedSelectionHostId = host.id;
    return true;
  }

  function restoreSavedSelection(scopeEl) {
    const sel = window.getSelection();
    if (sel && sel.rangeCount > 0 && !sel.isCollapsed) {
      const node = sel.anchorNode;
      const elNode = node && (node.nodeType === 1 ? node : node.parentElement);
      const host = elNode && elNode.closest && elNode.closest("#le-inline-editor, #le-rte");
      if (host) return host;
    }
    if (!savedSelectionRange || !savedSelectionHostId || !scopeEl) return null;
    const host = scopeEl.querySelector(`#${savedSelectionHostId}`);
    if (!host) return null;
    try {
      host.focus();
      const s = window.getSelection();
      s.removeAllRanges();
      s.addRange(savedSelectionRange);
      return host;
    } catch {
      return null;
    }
  }

  // In-place popover visibility updater (no DOM teardown -> selection & focus survive)
  function syncPopoversDom(scopeEl) {
    if (!scopeEl) return;
    scopeEl.querySelectorAll("[data-pop]").forEach(p => {
      p.classList.toggle("hidden", p.dataset.pop !== activePop);
    });
    const map = {
      bg: "#le-bg-btn",
      fg: "#le-fg-btn",
      rbg: "#le-rbg-btn",
      border: "#le-border-btn",
      pos: "#le-pos-btn",
    };
    Object.entries(map).forEach(([k, sel]) => {
      const btn = scopeEl.querySelector(sel);
      if (!btn) return;
      if (k === "bg") btn.classList.toggle("btn-primary", activePop === "bg");
      else btn.classList.toggle("active", activePop === k);
    });
    scopeEl.querySelectorAll("[data-rail]").forEach(b => {
      b.classList.toggle("active", b.dataset.rail === activePop);
    });
  }

  function togglePop(popId) {
    activePop = (activePop === popId) ? null : popId;
    syncPopoversDom(rootEl);
  }

  // Single module-level selection tracker
  document.addEventListener("selectionchange", () => {
    if (state.view !== "layouts" || !state.editingShowId || !rootEl) return;
    captureEditorSelection();
  });

  // Single module-level outside-click popover closer
  document.addEventListener("mousedown", (e) => {
    if (!rootEl || state.view !== "layouts" || !state.editingShowId || !activePop) return;
    if (e.target && e.target.closest && (e.target.closest(".ctx-pop-wrap") || e.target.closest(".layout-tool-rail"))) return;
    activePop = null;
    syncPopoversDom(rootEl);
  });

  function openDraftPreviewModal(draft, plMap) {
    const cw = draft.canvas_width || 1920, ch = draft.canvas_height || 1080;
    const sc = Math.min(820 / cw, 560 / ch);
    const fw = Math.round(cw * sc), fh = Math.round(ch * sc);
    const bg = draft.background_color || "#000000";
    const items = (draft.regions || []).slice().sort((a, b) => (a.zindex || 0) - (b.zindex || 0)).map(r => {
      const rx = (r.left || 0) * sc, ry = (r.top || 0) * sc;
      const rw = (r.width || cw) * sc, rh = (r.height || ch) * sc;
      const op = r.opacity !== undefined && r.opacity !== null ? Math.max(0, Math.min(1, Number(r.opacity))) : 1;
      let inner = "";
      if (r.kind === "playlist") {
        const pl = plMap[r.playlist_id];
        const th = pl && pl.items.find(it => it.thumb_url);
        inner = th ? `<img src="${esc(th.thumb_url)}" style="width:100%;height:100%;object-fit:${r.fit === "crop" ? "cover" : (r.fit === "stretch" ? "fill" : "contain")};display:block;" />` : `<div style="color:#94a3b8;font-size:12px;padding:8px;">${esc(pl ? pl.name : "")}</div>`;
      } else if (r.kind === "url") {
        const su = safeHttpUrl(r.url || "");
        inner = su ? `<iframe src="${esc(su)}" sandbox="allow-scripts allow-same-origin allow-forms" referrerpolicy="no-referrer" style="width:100%;height:100%;border:0;background:#fff;"></iframe>` : `<div style="color:#f87171;font-size:12px;padding:8px;">Invalid URL</div>`;
      } else if (r.kind === "widget") {
        const rIdx = (draft.regions || []).indexOf(r);
        inner = `<div class="prev-widget" data-pwidx="${rIdx}" style="width:${r.width || 400}px;height:${r.height || 160}px;transform:scale(${sc});transform-origin:top left;"></div>`;
      } else if (r.kind === "html") {
        const tmp = document.createElement("div");
        tmp.className = "canvas-region-html";
        applyNativeCss(tmp, r, sc);
        tmp.innerHTML = sanitizeRichHtml(r.html || "");
        inner = tmp.outerHTML;
      }
      return `<div style="position:absolute;left:${rx}px;top:${ry}px;width:${rw}px;height:${rh}px;z-index:${r.zindex || 0};opacity:${op};overflow:hidden;">${inner}</div>`;
    }).join("");
    const cleanups = [];
    openModal({
      title: `Preview Layout — ${draft.name} (${cw}×${ch})`,
      size: "wide",
      bodyHtml: `<div style="display:flex;align-items:center;justify-content:center;background:#0f172a;padding:18px;border-radius:8px;overflow:auto;"><div style="position:relative;width:${fw}px;height:${fh}px;background:${esc(bg)};box-shadow:0 12px 32px rgba(0,0,0,0.6);overflow:hidden;">${items}</div></div>`,
      onMount: (body) => {
        if (window.OnDeckWidgets && typeof window.OnDeckWidgets.renderWidget === "function") {
          body.querySelectorAll(".prev-widget").forEach(node => {
            const r = (draft.regions || [])[Number(node.dataset.pwidx)];
            if (r) {
              const fn = window.OnDeckWidgets.renderWidget(node, r, { isLocalKiosk: false });
              if (typeof fn === "function") cleanups.push(fn);
            }
          });
        }
      },
      onClose: () => { cleanups.forEach(fn => { try { fn(); } catch {} }); },
    });
  }

  // -------------------------------------------------------------------------
  // Main Layout Editor Renderer
  // -------------------------------------------------------------------------
  function renderLayoutEditor(el) {
    rootEl = el;
    if (!state.showDraft) {
      const src = state.shows.find(s => s.id === state.editingShowId);
      if (!src) { state.editingShowId = null; O.views.renderLayouts && O.views.renderLayouts(); return; }
      state.showDraft = JSON.parse(JSON.stringify(src));
      if (!state.showDraft.background_color) state.showDraft.background_color = "#000000";
      initialDraftJson = JSON.stringify(state.showDraft);
      pendingTempMedia = [];
      textSnapDone = false;
      activePop = null;
      editingInline = false;
      inspectorTab = "props";
      savedSelectionRange = null;
      savedSelectionHostId = null;
    }
    const draft = state.showDraft;
    const regs = draft.regions || (draft.regions = []);
    const cw = draft.canvas_width || 1920, ch = draft.canvas_height || 1080;
    const availH = Math.max(580, Math.min(800, (window.innerHeight || 900) - 245));
    const availW = Math.max(520, Math.min(920, (window.innerWidth || 1440) - 680));
    const baseScale = Math.min(availW / cw, availH / ch);
    const scale = baseScale * (state.showZoom || 1);
    const fw = Math.round(cw * scale), fh = Math.round(ch * scale);
    if (state.selectedRegionIdx >= regs.length) state.selectedRegionIdx = Math.max(0, regs.length - 1);
    const selReg = regs[state.selectedRegionIdx] || null;
    const plMap = Object.fromEntries(state.playlists.map(p => [p.id, p]));
    const snapshot = () => {
      state.showUndo.push(JSON.stringify(draft));
      if (state.showUndo.length > 30) state.showUndo.shift();
      state.showRedo = [];
    };

    const regionsHtml = regs.map((r, idx) => {
      const rx = (r.left || 0) * scale, ry = (r.top || 0) * scale;
      const rw = (r.width || cw) * scale, rh = (r.height || ch) * scale;
      const op = r.opacity !== undefined && r.opacity !== null ? Math.max(0, Math.min(1, Number(r.opacity))) : 1;
      const isSel = idx === state.selectedRegionIdx;
      const isEdit = isSel && editingInline && r.kind === "html" && !isShapeRegion(r);
      const dispName = regionDisplayName(r, idx, plMap);
      let inner = "";
      if (r.kind === "playlist") {
        const pl = plMap[r.playlist_id];
        const th = pl && pl.items.find(it => it.thumb_url);
        const objFit = r.fit === "crop" ? "cover" : (r.fit === "stretch" ? "fill" : "contain");
        inner = th ? `<img src="${esc(th.thumb_url)}" style="width:100%;height:100%;object-fit:${objFit};pointer-events:none;display:block;" />` : `<div style="color:#cbd5e1;font-size:11px;padding:8px;">${esc(pl ? pl.name : r.playlist_id)}</div>`;
      } else if (r.kind === "url") {
        inner = `<div style="width:100%;height:100%;background:#0f172a;color:#93c5fd;font-size:11px;padding:8px;display:flex;align-items:center;justify-content:center;text-align:center;">Web: ${esc(dispName)}</div>`;
      } else if (r.kind === "widget") {
        inner = `<div class="canvas-region-widget" data-widx="${idx}" style="width:${r.width || 400}px;height:${r.height || 160}px;transform:scale(${scale});transform-origin:top left;pointer-events:none;"></div>`;
      } else if (r.kind === "html") {
        const tmp = document.createElement("div");
        tmp.className = "canvas-region-html";
        applyNativeCss(tmp, r, scale);
        if (isEdit) {
          inner = `<div class="canvas-region-html" id="le-inline-editor" contenteditable="true" style="${esc(tmp.style.cssText)}">${unwrapLegacyTableHtml(r.html || "")}</div>`;
        } else {
          inner = `<div class="canvas-region-html" style="${esc(tmp.style.cssText)}pointer-events:none;">${sanitizeRichHtml(r.html || "")}</div>`;
        }
      }
      const handles = (isSel && !r.locked && !isEdit)
        ? ["nw", "n", "ne", "e", "se", "s", "sw", "w"].map(d => `<div class="rh rh-${d}" data-resize="${idx}:${d}"></div>`).join("")
        : "";
      return `
        <div class="canvas-region ${isSel ? "selected" : ""} ${isEdit ? "editing" : ""} ${r.locked ? "locked" : ""}" data-ridx="${idx}" style="left:${rx}px;top:${ry}px;width:${rw}px;height:${rh}px;z-index:${r.zindex || 0};">
          <span class="canvas-region-label">${r.locked ? "Locked · " : ""}${esc(dispName)}</span>
          <div class="canvas-region-content" style="opacity:${op};">${inner}</div>
          ${handles}
        </div>`;
    }).join("");

    // Contextual Toolbar (Yodeck-parity)
    let ctxHtml = `<span class="muted" style="font-size:12px;">Click a layer or add Media, Playlist, Web, Text, or Shape from the left rail.</span>`;
    if (selReg) {
      const css = selReg.kind === "html" ? getRegionCssObj(selReg) : {};
      const curFont = (css["font-family"] || "Georgia").replace(/["']/g, "").split(",")[0].trim();
      const curSize = Math.round(parsePx(css["font-size"], (selReg.height || 0) <= 160 ? 72 : 44));
      const curColor = css["color"] || "#ffffff";
      const curBg = selReg.transparent ? "transparent" : (css["background-color"] || "transparent");
      const isBold = css["font-weight"] === "700" || css["font-weight"] === "bold";
      const isItalic = css["font-style"] === "italic";
      const isUnder = (css["text-decoration"] || "").includes("underline");
      const curAlign = css["text-align"] || "center";
      const curLh = css["line-height"] || "120%";
      const curLs = Math.round(parsePx(css["letter-spacing"], 0));
      const curDir = css["direction"] || "ltr";
      const hasShadow = Boolean(css["text-shadow"] && css["text-shadow"] !== "none");
      const curOp = selReg.opacity !== undefined && selReg.opacity !== null ? Math.round(Number(selReg.opacity) * 100) : 100;

      const commonTail = `
        <div class="ctx-sep"></div>
        <button type="button" class="ctx-btn" id="le-dup" title="Duplicate (Ctrl+D)">${ICO.dup}</button>
        <div class="ctx-pop-wrap">
          <button type="button" class="ctx-btn ${activePop === "pos" ? "active" : ""}" id="le-pos-btn">Position</button>
          <div class="ctx-popover right${activePop === "pos" ? "" : " hidden"}" data-pop="pos" style="min-width:225px;">
            <div style="font-size:11px;font-weight:700;color:var(--muted);margin-bottom:5px;">LAYER ORDER</div>
            <div class="pop-grid-3" style="grid-template-columns:1fr 1fr;margin-bottom:8px;">
              <button type="button" class="pop-mini-btn" data-zact="front">To Front</button>
              <button type="button" class="pop-mini-btn" data-zact="back">To Back</button>
              <button type="button" class="pop-mini-btn" data-zact="fwd">Forward</button>
              <button type="button" class="pop-mini-btn" data-zact="bwd">Backward</button>
            </div>
            <div style="font-size:11px;font-weight:700;color:var(--muted);margin-bottom:5px;">ALIGN TO CANVAS</div>
            <div class="pop-grid-3" style="margin-bottom:6px;">
              <button type="button" class="pop-mini-btn" data-al="left">Left</button>
              <button type="button" class="pop-mini-btn" data-al="center">Center</button>
              <button type="button" class="pop-mini-btn" data-al="right">Right</button>
              <button type="button" class="pop-mini-btn" data-al="top">Top</button>
              <button type="button" class="pop-mini-btn" data-al="middle">Middle</button>
              <button type="button" class="pop-mini-btn" data-al="bottom">Bottom</button>
            </div>
            <button type="button" class="pop-mini-btn" data-al="fill" style="width:100%;">Fill Entire Canvas</button>
          </div>
        </div>
        <button type="button" class="ctx-btn ${selReg.locked ? "active" : ""}" id="le-lock" title="${selReg.locked ? "Unlock" : "Lock"} Layer">
          ${selReg.locked ? ICO.lock : ICO.unlock}
        </button>
        <button type="button" class="ctx-btn danger" id="le-del-reg" title="Delete Layer" ${selReg.locked ? "disabled" : ""}>${ICO.trash}</button>`;

      if (selReg.kind === "html" && !isShapeRegion(selReg)) {
        const fontOpts = FONTS.includes(curFont) ? FONTS : [curFont, ...FONTS];
        ctxHtml = `
          <button type="button" class="ctx-btn ${editingInline ? "active" : ""}" id="le-edit-text-btn" title="Toggle inline text editing" ${selReg.locked ? "disabled" : ""}>
            ${ICO.editText}<span>${editingInline ? "Done" : "Edit Text"}</span>
          </button>
          <div class="ctx-sep"></div>
          <select class="ctx-select" id="le-font" title="Font Family">
            ${fontOpts.map(f => `<option value="${esc(f)}" ${f.toLowerCase() === curFont.toLowerCase() ? "selected" : ""}>${esc(f)}</option>`).join("")}
          </select>
          <div class="ctx-size-stepper" title="Font Size (native canvas px)">
            <button type="button" id="le-fs-dec">&minus;</button>
            <input type="text" id="le-fs" value="${curSize}" />
            <button type="button" id="le-fs-inc">+</button>
          </div>
          <div class="ctx-sep"></div>
          <div class="ctx-pop-wrap">
            <button type="button" class="ctx-btn ctx-color-btn ${activePop === "fg" ? "active" : ""}" id="le-fg-btn" title="Text Color">
              <span style="font-weight:700;font-size:13px;">A</span>
              <span class="ctx-color-bar" id="le-fg-bar" style="background:${esc(curColor)};"></span>
            </button>
            ${swatchPopoverHtml("fg", curColor, false)}
          </div>
          <div class="ctx-pop-wrap">
            <button type="button" class="ctx-btn ctx-color-btn ${activePop === "rbg" ? "active" : ""}" id="le-rbg-btn" title="Box Background Color">
              ${ICO.boxFill}
              <span class="ctx-color-bar" id="le-rbg-bar" style="background:${curBg === "transparent" ? "linear-gradient(45deg,#cbd5e1 50%,#fff 50%)" : esc(curBg)};"></span>
            </button>
            ${swatchPopoverHtml("rbg", curBg, true)}
          </div>
          <div class="ctx-sep"></div>
          <button type="button" class="ctx-btn ${isBold ? "active" : ""}" data-fmt="bold" title="Bold (Ctrl+B)"><strong>B</strong></button>
          <button type="button" class="ctx-btn ${isItalic ? "active" : ""}" data-fmt="italic" title="Italic (Ctrl+I)"><em>I</em></button>
          <button type="button" class="ctx-btn ${isUnder ? "active" : ""}" data-fmt="underline" title="Underline (Ctrl+U)"><u>U</u></button>
          <div class="ctx-sep"></div>
          <button type="button" class="ctx-btn ${curAlign === "left" ? "active" : ""}" data-talign="left" title="Align Left">${ICO.alignLeft}</button>
          <button type="button" class="ctx-btn ${curAlign === "center" ? "active" : ""}" data-talign="center" title="Align Center">${ICO.alignCenter}</button>
          <button type="button" class="ctx-btn ${curAlign === "right" ? "active" : ""}" data-talign="right" title="Align Right">${ICO.alignRight}</button>
          <div class="ctx-sep"></div>
          <select class="ctx-select" id="le-lh" title="Line Height" style="width:68px;">
            ${["100%", "110%", "120%", "130%", "140%", "150%", "160%", "180%"].map(v => `<option value="${v}" ${curLh === v ? "selected" : ""}>${v}</option>`).join("")}
          </select>
          <select class="ctx-select" id="le-ls" title="Letter Spacing" style="width:62px;">
            ${[-2, -1, 0, 1, 2, 4, 6, 8].map(v => `<option value="${v}px" ${curLs === v ? "selected" : ""}>${v}px</option>`).join("")}
          </select>
          <button type="button" class="ctx-btn ${curDir === "rtl" ? "active" : ""}" id="le-dir" title="Text Direction (LTR/RTL)" style="font-size:11px;font-weight:700;">${curDir === "rtl" ? "RTL" : "LTR"}</button>
          <button type="button" class="ctx-btn ${hasShadow ? "active" : ""}" id="le-shadow" title="Text Shadow">${ICO.textShadow}</button>
          ${commonTail}`;
      } else if (isShapeRegion(selReg)) {
        const curBorder = (css["border"] || "0px solid #ffffff").match(/#[0-9a-f]{3,6}|rgb\([^)]+\)/i)?.[0] || "#ffffff";
        const curBw = Math.round(parsePx(css["border"], 0));
        const curBr = Math.round(parsePx(css["border-radius"], 0));
        ctxHtml = `
          <span class="pill pill-orange">${esc(regionDisplayName(selReg, state.selectedRegionIdx, plMap))}</span>
          <div class="ctx-pop-wrap">
            <button type="button" class="ctx-btn ctx-color-btn ${activePop === "rbg" ? "active" : ""}" id="le-rbg-btn" title="Fill Color">
              <span style="font-size:11px;">Fill</span>
              <span class="ctx-color-bar" id="le-rbg-bar" style="background:${curBg === "transparent" ? "#fff" : esc(curBg)};"></span>
            </button>
            ${swatchPopoverHtml("rbg", curBg, true)}
          </div>
          <div class="ctx-pop-wrap">
            <button type="button" class="ctx-btn ctx-color-btn ${activePop === "border" ? "active" : ""}" id="le-border-btn" title="Border Color">
              <span style="font-size:11px;">Stroke</span>
              <span class="ctx-color-bar" id="le-border-bar" style="background:${esc(curBorder)};"></span>
            </button>
            ${swatchPopoverHtml("border", curBorder, false)}
          </div>
          <label class="muted" style="font-size:11px;display:flex;align-items:center;gap:4px;">W<input type="number" id="le-bw" value="${curBw}" min="0" max="40" class="ctx-select" style="width:52px;padding:0 5px;" /></label>
          <label class="muted" style="font-size:11px;display:flex;align-items:center;gap:4px;">R<input type="number" id="le-br" value="${curBr}" min="0" max="500" class="ctx-select" style="width:56px;padding:0 5px;" /></label>
          <label class="muted" style="font-size:11px;display:flex;align-items:center;gap:4px;">Op<input type="range" id="le-op" min="0" max="100" value="${curOp}" style="width:68px;" /></label>
          ${commonTail}`;
      } else {
        ctxHtml = `
          <span class="pill pill-orange">${esc(selReg.kind === "playlist" ? "Playlist" : "Web Page")}</span>
          <select class="ctx-select" id="le-ctx-fit" title="Fitting Options">
            <option value="fit" ${selReg.fit === "fit" ? "selected" : ""}>Fit</option>
            <option value="crop" ${selReg.fit === "crop" ? "selected" : ""}>Fill / Crop</option>
            <option value="stretch" ${selReg.fit === "stretch" ? "selected" : ""}>Stretch</option>
          </select>
          <label class="ctx-btn" style="font-size:11.5px;"><input type="checkbox" id="le-ctx-trans" ${selReg.transparent ? "checked" : ""} /> Transparent</label>
          ${selReg.kind === "playlist" ? `<label class="ctx-btn" style="font-size:11.5px;"><input type="checkbox" id="le-ctx-mute" ${selReg.mute !== false ? "checked" : ""} /> Mute</label>` : ""}
          <label class="muted" style="font-size:11px;display:flex;align-items:center;gap:4px;">Opacity<input type="range" id="le-op" min="0" max="100" value="${curOp}" style="width:72px;" /><span>${curOp}%</span></label>
          ${commonTail}`;
      }
    }

    // All 5 Left Rail Flyout Popovers (always rendered, toggled via .hidden in-place)
    const mList = state.media.filter(m => m.type === "image" || m.type === "video").slice(0, 60);
    const urls = state.media.filter(m => m.type === "url");
    const railPopsHtml = `
      <div class="ctx-popover rail-pop${activePop === "rail-media" ? "" : " hidden"}" data-pop="rail-media">
        <div style="font-weight:700;font-size:12px;margin-bottom:8px;">Insert Media</div>
        ${mList.map(m => `<button type="button" class="pop-item" data-ins-media="${esc(m.id)}"><img src="/media/${encodeURIComponent(m.id)}/thumb" style="width:36px;height:22px;object-fit:cover;border-radius:3px;" /><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(m.name)}</span></button>`).join("") || `<div class="muted">No images or videos yet.</div>`}
      </div>
      <div class="ctx-popover rail-pop${activePop === "rail-pl" ? "" : " hidden"}" data-pop="rail-pl">
        <div style="font-weight:700;font-size:12px;margin-bottom:8px;">Insert Playlist</div>
        ${state.playlists.map(p => `<button type="button" class="pop-item" data-ins-pl="${esc(p.id)}">${ICO.typePlaylist}<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(p.name)}</span></button>`).join("") || `<div class="muted">No playlists yet.</div>`}
      </div>
      <div class="ctx-popover rail-pop${activePop === "rail-web" ? "" : " hidden"}" data-pop="rail-web">
        <div style="font-weight:700;font-size:12px;margin-bottom:8px;">Insert Web Page</div>
        <div style="display:flex;gap:4px;margin-bottom:8px;">
          <input class="input" id="le-new-url-inp" placeholder="https://..." style="flex:1;padding:4px 7px;font-size:12px;" />
          <button type="button" class="btn btn-sm btn-primary" id="le-new-url-add">Add</button>
        </div>
        ${urls.map(m => `<button type="button" class="pop-item" data-ins-url="${esc(m.url)}">${ICO.typeWeb}<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(m.name)}</span></button>`).join("")}
      </div>
      <div class="ctx-popover rail-pop${activePop === "rail-txt" ? "" : " hidden"}" data-pop="rail-txt">
        <div style="font-weight:700;font-size:12px;margin-bottom:8px;">Add Text Box</div>
        <button type="button" class="pop-item" data-ins-txt="heading"><strong style="font-size:16px;">Add Heading</strong></button>
        <button type="button" class="pop-item" data-ins-txt="sub"><strong style="font-size:13.5px;">Add Subheading</strong></button>
        <button type="button" class="pop-item" data-ins-txt="body"><span style="font-size:12px;">Add Body Text</span></button>
      </div>
      <div class="ctx-popover rail-pop${activePop === "rail-shape" ? "" : " hidden"}" data-pop="rail-shape">
        <div style="font-weight:700;font-size:12px;margin-bottom:8px;">Add Shape</div>
        <button type="button" class="pop-item" data-ins-shape="rect">${ICO.shapeRect}<span>Rectangle</span></button>
        <button type="button" class="pop-item" data-ins-shape="rounded">${ICO.shapeRounded}<span>Rounded Card</span></button>
        <button type="button" class="pop-item" data-ins-shape="circle">${ICO.shapeCircle}<span>Circle</span></button>
        <button type="button" class="pop-item" data-ins-shape="line">${ICO.shapeLine}<span>Divider Line</span></button>
      </div>
      <div class="ctx-popover rail-pop${activePop === "rail-widget" ? "" : " hidden"}" data-pop="rail-widget">
        <div style="font-weight:700;font-size:12px;margin-bottom:8px;">Dynamic Widgets</div>
        <button type="button" class="pop-item" data-ins-widget="clock"><span>🕒 Live Clock</span></button>
        <button type="button" class="pop-item" data-ins-widget="countdown"><span>⏳ Countdown Timer</span></button>
        <button type="button" class="pop-item" data-ins-widget="qrcode"><span>◼ QR Code</span></button>
        <button type="button" class="pop-item" data-ins-widget="ticker"><span>↔ Scrolling Ticker</span></button>
        <button type="button" class="pop-item" data-ins-widget="weather"><span>⛅ Local Weather</span></button>
      </div>`;

    const sortedLayers = regs.map((r, idx) => ({ r, idx })).sort((a, b) => (b.r.zindex || 0) - (a.r.zindex || 0));
    const selIsText = selReg && selReg.kind === "html" && !isShapeRegion(selReg);
    const selCss = selIsText ? getRegionCssObj(selReg) : (selReg && selReg.kind === "html" ? parseInlineCss(selReg.css || "") : {});
    const rtePreviewHtml = selIsText ? unwrapLegacyTableHtml(selReg.html || "") : "";
    const hasExcelTable = selIsText && /<table/i.test(selReg.html || "");

    // Adaptive high-contrast RTE background
    let rteBg = "#141821";
    if (selIsText) {
      const boxBg = (!selReg.transparent && selCss["background-color"] && selCss["background-color"].toLowerCase() !== "transparent")
        ? selCss["background-color"]
        : "";
      if (boxBg) rteBg = boxBg;
      else if (colorLuminance(selCss["color"] || "#ffffff") < 0.35) rteBg = "#f8fafc";
      else rteBg = "#141821";
    }

    const selOp = selReg && selReg.opacity !== undefined && selReg.opacity !== null ? Math.round(Number(selReg.opacity) * 100) : 100;
    const selPad = Math.round(parsePx(selCss["padding"], 0));
    const selRad = Math.round(parsePx(selCss["border-radius"], 0));
    const selColorHex = rgbToHex(selCss["color"] || "#ffffff", "#ffffff");

    // Tabbed Right Inspector: Properties | Layers
    const propsTabHtml = selReg ? `
      <div class="form-field" style="margin-bottom:10px;">
        <label style="font-size:11px;font-weight:700;color:var(--muted);text-transform:uppercase;letter-spacing:0.3px;">Active Layer</label>
        <select class="select" id="le-layer-jump">
          ${sortedLayers.map(({ r, idx }) => `<option value="${idx}" ${idx === state.selectedRegionIdx ? "selected" : ""}>z${r.zindex || 0} · ${esc(regionDisplayName(r, idx, plMap))}</option>`).join("")}
        </select>
      </div>
      ${selIsText ? `
        <div class="yd-section-title" style="margin-top:0;">Text Editor</div>
        <div class="yd-rte-wrap" style="background:${esc(rteBg)};margin-bottom:12px;">
          <div class="yd-rte-bar">
            <button type="button" class="ctx-btn" data-rte-cmd="bold" title="Bold"><strong>B</strong></button>
            <button type="button" class="ctx-btn" data-rte-cmd="italic" title="Italic"><em>I</em></button>
            <button type="button" class="ctx-btn" data-rte-cmd="underline" title="Underline"><u>U</u></button>
            <button type="button" class="ctx-btn" data-rte-cmd="strikeThrough" title="Strikethrough"><s>S</s></button>
            <label class="yd-rte-color-btn" title="Text Color (supports highlighted words)">
              <span style="font-weight:700;font-size:11.5px;">A</span>
              <span class="ctx-color-bar" id="le-rte-color-bar" style="width:14px;height:3px;background:${esc(selCss["color"] || "#ffffff")};"></span>
              <input type="color" id="le-rte-color" value="${esc(selColorHex)}" />
            </label>
            <div class="ctx-sep" style="height:16px;margin:0 2px;"></div>
            <button type="button" class="ctx-btn" data-rte-cmd="insertUnorderedList" title="Bullet List">${ICO.bulletList}</button>
            <button type="button" class="ctx-btn" data-rte-cmd="insertOrderedList" title="Numbered List">${ICO.numList}</button>
            <button type="button" class="ctx-btn" data-rte-cmd="removeFormat" title="Clear inline formatting" style="font-size:10.5px;">Clear</button>
            ${hasExcelTable ? `<button type="button" class="ctx-btn" id="le-clean-excel" title="Convert imported Excel table to clean editable text" style="margin-left:auto;color:var(--orange);font-size:10.5px;font-weight:600;">Clean Table</button>` : ""}
          </div>
          <div class="yd-rte" id="le-rte" contenteditable="true" style="background:${esc(rteBg)};font-family:${esc(selCss["font-family"] || "Georgia")},serif;color:${esc(selCss["color"] || "#ffffff")};text-align:${esc(selCss["text-align"] || "center")};font-weight:${esc(selCss["font-weight"] || "400")};">${rtePreviewHtml}</div>
        </div>` : ""}
      ${selReg.kind === "playlist" ? `<div class="form-field"><label>Playlist</label><select class="select" id="le-pl">${state.playlists.map(p => `<option value="${esc(p.id)}" ${selReg.playlist_id === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>` : ""}
      ${selReg.kind === "url" ? `<div class="form-field"><label>Web URL</label><input class="input" id="le-url" value="${esc(selReg.url || "")}" /></div>` : ""}
      ${selReg.kind === "widget" ? (() => {
        const wt = selReg.widget_type || "clock";
        const wc = selReg.widget_config || {};
        if (wt === "clock") return `
          <div class="yd-section-title" style="margin-top:4px;">Clock Settings</div>
          <div class="form-field"><label>Label (optional)</label><input class="input le-wc" data-k="label" value="${esc(wc.label || "")}" /></div>
          <div class="form-grid" style="margin-bottom:8px;">
            <div class="form-field" style="margin:0;"><label>Format</label><select class="select le-wc" data-k="format"><option value="12h" ${wc.format !== "24h" ? "selected" : ""}>12-hour</option><option value="24h" ${wc.format === "24h" ? "selected" : ""}>24-hour</option></select></div>
            <div class="form-field" style="margin:0;"><label>Font Size</label><input type="number" class="input le-wc" data-k="font_size" value="${wc.font_size || 64}" /></div>
          </div>
          <div style="display:flex;gap:12px;margin-bottom:8px;"><label class="day-check"><input type="checkbox" class="le-wc-cb" data-k="show_seconds" ${wc.show_seconds ? "checked" : ""} /> Seconds</label><label class="day-check"><input type="checkbox" class="le-wc-cb" data-k="show_date" ${wc.show_date !== false ? "checked" : ""} /> Date</label></div>
          <div class="form-grid" style="margin-bottom:8px;">
            <div class="form-field" style="margin:0;"><label>Text</label><input type="color" class="input le-wc" data-k="color" value="${esc(rgbToHex(wc.color || "#ffffff", "#ffffff"))}" style="height:34px;padding:2px;" /></div>
            <div class="form-field" style="margin:0;"><label>Background</label><input class="input le-wc" data-k="bg_color" value="${esc(wc.bg_color || "rgba(0,0,0,0.55)")}" /></div>
          </div>`;
        if (wt === "countdown") return `
          <div class="yd-section-title" style="margin-top:4px;">Countdown Settings</div>
          <div class="form-field"><label>Title</label><input class="input le-wc" data-k="title" value="${esc(wc.title || "Countdown")}" /></div>
          <div class="form-field"><label>Target Date/Time (ISO)</label><input type="datetime-local" class="input le-wc" data-k="target_iso" value="${esc(String(wc.target_iso || "").slice(0, 16))}" /></div>
          <div class="form-field"><label>Text When Reached</label><input class="input le-wc" data-k="expired_text" value="${esc(wc.expired_text || "Event Started!")}" /></div>
          <div class="form-grid" style="margin-bottom:8px;">
            <div class="form-field" style="margin:0;"><label>Accent</label><input type="color" class="input le-wc" data-k="accent_color" value="${esc(rgbToHex(wc.accent_color || "#f97316", "#f97316"))}" style="height:34px;padding:2px;" /></div>
            <div class="form-field" style="margin:0;"><label>Font Size</label><input type="number" class="input le-wc" data-k="font_size" value="${wc.font_size || 56}" /></div>
          </div>`;
        if (wt === "qrcode") return `
          <div class="yd-section-title" style="margin-top:4px;">QR Code Settings</div>
          <div class="form-field"><label>URL / Text Value</label><input class="input le-wc" data-k="value" value="${esc(wc.value || "https://featherfallscasino.com")}" /></div>
          <div class="form-field"><label>Caption (optional)</label><input class="input le-wc" data-k="label" value="${esc(wc.label || "")}" /></div>
          <div class="form-grid" style="margin-bottom:8px;">
            <div class="form-field" style="margin:0;"><label>Foreground</label><input type="color" class="input le-wc" data-k="fg_color" value="${esc(rgbToHex(wc.fg_color || "#0f172a", "#0f172a"))}" style="height:34px;padding:2px;" /></div>
            <div class="form-field" style="margin:0;"><label>Background</label><input type="color" class="input le-wc" data-k="bg_color" value="${esc(rgbToHex(wc.bg_color || "#ffffff", "#ffffff"))}" style="height:34px;padding:2px;" /></div>
          </div>`;
        if (wt === "ticker") return `
          <div class="yd-section-title" style="margin-top:4px;">Ticker Settings</div>
          <div class="form-field"><label>Scrolling Text</label><textarea class="textarea le-wc" data-k="text" style="min-height:60px;">${esc(wc.text || "")}</textarea></div>
          <div class="form-grid" style="margin-bottom:8px;">
            <div class="form-field" style="margin:0;"><label>Speed (px/s)</label><input type="number" class="input le-wc" data-k="speed_px_sec" value="${wc.speed_px_sec || 90}" /></div>
            <div class="form-field" style="margin:0;"><label>Font Size</label><input type="number" class="input le-wc" data-k="font_size" value="${wc.font_size || 36}" /></div>
          </div>
          <div class="form-grid" style="margin-bottom:8px;">
            <div class="form-field" style="margin:0;"><label>Text</label><input type="color" class="input le-wc" data-k="color" value="${esc(rgbToHex(wc.color || "#ffffff", "#ffffff"))}" style="height:34px;padding:2px;" /></div>
            <div class="form-field" style="margin:0;"><label>Background</label><input class="input le-wc" data-k="bg_color" value="${esc(wc.bg_color || "rgba(15,23,42,0.9)")}" /></div>
          </div>`;
        if (wt === "weather") return `
          <div class="yd-section-title" style="margin-top:4px;">Weather Settings</div>
          <div class="form-field"><label>Location Label</label><input class="input le-wc" data-k="location" value="${esc(wc.location || "Oroville, CA")}" /></div>
          <div class="form-grid" style="margin-bottom:8px;">
            <div class="form-field" style="margin:0;"><label>Latitude</label><input type="number" step="0.0001" class="input le-wc" data-k="lat" value="${wc.lat ?? 39.4860}" /></div>
            <div class="form-field" style="margin:0;"><label>Longitude</label><input type="number" step="0.0001" class="input le-wc" data-k="lon" value="${wc.lon ?? -121.5220}" /></div>
          </div>
          <div class="form-grid" style="margin-bottom:8px;">
            <div class="form-field" style="margin:0;"><label>Units</label><select class="select le-wc" data-k="units"><option value="fahrenheit" ${wc.units !== "celsius" ? "selected" : ""}>°F</option><option value="celsius" ${wc.units === "celsius" ? "selected" : ""}>°C</option></select></div>
            <label class="day-check" style="margin-top:18px;"><input type="checkbox" class="le-wc-cb" data-k="show_forecast" ${wc.show_forecast !== false ? "checked" : ""} /> 3-day forecast</label>
          </div>`;
        return "";
      })() : ""}
      <div class="yd-section-title" style="margin-top:4px;">Position &amp; Size</div>
      <div class="form-grid" style="margin-bottom:8px;">
        <div class="form-field" style="margin:0;"><label>X</label><input type="number" class="input" id="le-left" value="${selReg.left || 0}" /></div>
        <div class="form-field" style="margin:0;"><label>Y</label><input type="number" class="input" id="le-top" value="${selReg.top || 0}" /></div>
        <div class="form-field" style="margin:0;"><label>W</label><input type="number" class="input" id="le-w" value="${selReg.width || 0}" /></div>
        <div class="form-field" style="margin:0;"><label>H</label><input type="number" class="input" id="le-h" value="${selReg.height || 0}" /></div>
      </div>
      <div class="align-icon-row" style="margin-bottom:12px;">
        <button type="button" class="pop-mini-btn" data-al="left" title="Align Left">${ICO.alLeft}</button>
        <button type="button" class="pop-mini-btn" data-al="center" title="Center Horizontally">${ICO.alCenter}</button>
        <button type="button" class="pop-mini-btn" data-al="right" title="Align Right">${ICO.alRight}</button>
        <button type="button" class="pop-mini-btn" data-al="top" title="Align Top">${ICO.alTop}</button>
        <button type="button" class="pop-mini-btn" data-al="middle" title="Center Vertically">${ICO.alMiddle}</button>
        <button type="button" class="pop-mini-btn" data-al="bottom" title="Align Bottom">${ICO.alBottom}</button>
      </div>
      <div class="yd-section-title" style="margin-top:4px;">Appearance</div>
      <div class="form-field" style="margin-bottom:8px;">
        <label style="display:flex;justify-content:space-between;"><span>Opacity</span><span id="le-insp-op-val">${selOp}%</span></label>
        <input type="range" id="le-insp-op" min="0" max="100" value="${selOp}" style="width:100%;" />
      </div>
      ${selReg.kind === "html" ? `
        <div class="form-grid" style="margin-bottom:10px;">
          <div class="form-field" style="margin:0;"><label>Padding (px)</label><input type="number" class="input" id="le-pad" min="0" max="200" value="${selPad}" /></div>
          <div class="form-field" style="margin:0;"><label>Radius (px)</label><input type="number" class="input" id="le-rad" min="0" max="500" value="${selRad}" /></div>
        </div>` : ""}
      ${selIsText ? `
        <details class="yd-html-adv">
          <summary>Advanced: Raw HTML</summary>
          <textarea class="textarea" id="le-html">${esc(selReg.html || "")}</textarea>
        </details>` : ""}
    ` : `<div class="muted">Select a layer to edit its properties.</div>`;

    const layersTabHtml = `
      <div style="max-height:560px;overflow-y:auto;">
        ${sortedLayers.map(({ r, idx }) => `
          <div class="layer-item ${idx === state.selectedRegionIdx ? "selected" : ""}" data-pick-r="${idx}">
            <span class="layer-type-ico">${layerTypeIcon(r)}</span>
            <span class="layer-item-name" title="${esc(regionDisplayName(r, idx, plMap))}">${esc(regionDisplayName(r, idx, plMap))}</span>
            <span class="pill pill-gray" style="padding:1px 5px;font-size:10px;flex-shrink:0;">z${r.zindex || 0}</span>
            <button type="button" class="layer-mini-act" data-llock="${idx}" title="${r.locked ? "Unlock" : "Lock"} Layer">${r.locked ? ICO.lock : ICO.unlock}</button>
            <button type="button" class="layer-mini-act" data-lz="${idx}:1" title="Move Forward">${ICO.chevUp}</button>
            <button type="button" class="layer-mini-act" data-lz="${idx}:-1" title="Move Backward">${ICO.chevDown}</button>
            <button type="button" class="layer-mini-act danger" data-ldel="${idx}" title="Delete Layer" ${r.locked ? "disabled" : ""}>${ICO.trash}</button>
          </div>`).join("") || `<div class="muted">No layers</div>`}
      </div>`;

    el.innerHTML = `
      <div class="layout-editor-topbar">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <button type="button" class="btn btn-sm" id="le-back" title="Back to Layouts">&larr;</button>
          <input class="input" id="le-name" value="${esc(draft.name)}" style="font-weight:600;width:190px;padding:5px 9px;" />
          <select class="select" id="le-ratio" style="padding:5px 8px;">
            ${(() => {
              const presets = [["1920x1080", "16:9 (1080p)"], ["3840x2160", "16:9 (4K)"], ["1080x1920", "9:16 (1080p)"], ["2160x3840", "9:16 (4K)"], ["1920x1200", "16:10 Kiosk"]];
              const curSz = `${cw}x${ch}`;
              if (!presets.some(([sz]) => sz === curSz)) presets.push([curSz, `Custom (${cw}×${ch})`]);
              return presets.map(([sz, l]) => `<option value="${sz}" ${curSz === sz ? "selected" : ""}>${l}</option>`).join("");
            })()}
          </select>
          <button type="button" class="btn btn-sm" id="le-undo" ${state.showUndo.length ? "" : "disabled"} title="Undo (Ctrl+Z)">&#8630;</button>
          <button type="button" class="btn btn-sm" id="le-redo" ${state.showRedo.length ? "" : "disabled"} title="Redo (Ctrl+Y)">&#8631;</button>
          <button type="button" class="btn btn-sm" id="le-zoom-out" title="Zoom Out">&minus;</button>
          <span class="muted" style="font-size:12px;min-width:36px;text-align:center;">${Math.round((state.showZoom || 1) * 100)}%</span>
          <button type="button" class="btn btn-sm" id="le-zoom-in" title="Zoom In">+</button>
          <button type="button" class="btn btn-sm" id="le-zoom-fit" title="Fit to View">Fit</button>
          <div class="ctx-pop-wrap">
            <button type="button" class="btn btn-sm ${activePop === "bg" ? "btn-primary" : ""}" id="le-bg-btn" style="display:inline-flex;align-items:center;gap:6px;">
              <span id="le-bg-swatch" style="width:14px;height:14px;border-radius:3px;border:1px solid rgba(0,0,0,0.2);background:${esc(draft.background_color || "#000000")};display:inline-block;"></span>
              BG Color
            </button>
            ${swatchPopoverHtml("bg", draft.background_color || "#000000", false)}
          </div>
        </div>
        <div style="display:flex;gap:6px;align-items:center;">
          <label class="day-check" style="padding:4px 8px;font-size:12px;"><input type="checkbox" id="le-snap" ${state.showSnap ? "checked" : ""} /> Grid</label>
          <button type="button" class="btn btn-sm" id="le-preview">Preview</button>
          <button type="button" class="btn btn-sm btn-gray" id="le-cancel">Cancel</button>
          <button type="button" class="btn btn-sm btn-primary" id="le-save">Save</button>
          <button type="button" class="btn btn-sm btn-dark" id="le-save-push">Save &amp; Push</button>
        </div>
      </div>

      <div class="layout-editor-shell">
        <div class="layout-tool-rail">
          <button type="button" class="tool-rail-btn ${activePop === "rail-media" ? "active" : ""}" data-rail="rail-media">
            <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M21 15l-5-5-11 10"/></svg>
            <span>Media</span>
          </button>
          <button type="button" class="tool-rail-btn ${activePop === "rail-pl" ? "active" : ""}" data-rail="rail-pl">
            <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 6h12M4 12h12M4 18h8"/><polygon points="17 14 21 17 17 20" fill="currentColor"/></svg>
            <span>Playlists</span>
          </button>
          <button type="button" class="tool-rail-btn ${activePop === "rail-web" ? "active" : ""}" data-rail="rail-web">
            <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/></svg>
            <span>Web</span>
          </button>
          <button type="button" class="tool-rail-btn ${activePop === "rail-txt" ? "active" : ""}" data-rail="rail-txt">
            <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M5 7V5h14v2M12 5v14M9 19h6"/></svg>
            <span>Text</span>
          </button>
          <button type="button" class="tool-rail-btn ${activePop === "rail-shape" ? "active" : ""}" data-rail="rail-shape">
            <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="10" width="9" height="9" rx="1"/><circle cx="16" cy="8" r="4"/></svg>
            <span>Shapes</span>
          </button>
          <button type="button" class="tool-rail-btn ${activePop === "rail-widget" ? "active" : ""}" data-rail="rail-widget">
            <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="3" width="8" height="8" rx="1.5"/><rect x="13" y="3" width="8" height="8" rx="1.5"/><rect x="3" y="13" width="8" height="8" rx="1.5"/><circle cx="17" cy="17" r="4"/></svg>
            <span>Widgets</span>
          </button>
          ${railPopsHtml}
        </div>

        <div class="canvas-stage-wrap">
          <div class="canvas-ctx-bar" id="le-ctx-bar">${ctxHtml}</div>
          <div class="canvas-stage" id="le-stage">
            <div class="canvas-frame ${state.showSnap ? "show-grid" : ""}" id="le-canvas" style="width:${fw}px;height:${fh}px;background:${esc(draft.background_color || "#000000")};">${regionsHtml}</div>
          </div>
          <div class="muted" style="font-size:11px;text-align:center;">Double-click any text box (or click Edit Text) to edit inline &middot; Highlight words for partial Bold/Italic/Color &middot; Drag handles to resize</div>
        </div>

        <div class="card layout-props-card">
          <div class="inspector-tabs">
            <button type="button" class="inspector-tab ${inspectorTab === "props" ? "active" : ""}" data-itab="props">Properties</button>
            <button type="button" class="inspector-tab ${inspectorTab === "layers" ? "active" : ""}" data-itab="layers">Layers (${regs.length})</button>
          </div>
          ${inspectorTab === "layers" ? layersTabHtml : propsTabHtml}
        </div>
      </div>
    `;

    // Sync canvas text & raw HTML textarea live without full re-render
    const syncTextFromHtml = (newHtml, skipSource) => {
      if (!selReg) return;
      const safe = sanitizeRichHtml(newHtml);
      selReg.html = safe;
      if (skipSource !== "canvas") {
        const box = el.querySelector(`[data-ridx="${state.selectedRegionIdx}"] .canvas-region-html`);
        if (box) box.innerHTML = safe;
      }
      if (skipSource !== "rte") {
        const rte = el.querySelector("#le-rte");
        if (rte) rte.innerHTML = unwrapLegacyTableHtml(safe);
      }
      if (skipSource !== "raw") {
        const raw = el.querySelector("#le-html");
        if (raw) raw.value = safe;
      }
      const disp = (selReg.locked ? "Locked · " : "") + regionDisplayName(selReg, state.selectedRegionIdx, plMap);
      const lbl = el.querySelector(`[data-ridx="${state.selectedRegionIdx}"] .canvas-region-label`);
      if (lbl) lbl.textContent = disp;
      const lyr = el.querySelector(`.layer-item[data-pick-r="${state.selectedRegionIdx}"] .layer-item-name`);
      if (lyr) lyr.textContent = regionDisplayName(selReg, state.selectedRegionIdx, plMap);
      const jumpOpt = el.querySelector(`#le-layer-jump option[value="${state.selectedRegionIdx}"]`);
      if (jumpOpt) jumpOpt.textContent = `z${selReg.zindex || 0} · ${regionDisplayName(selReg, state.selectedRegionIdx, plMap)}`;
    };

    const applySwatch = (popId, color) => {
      snapshot();
      if (popId === "bg") {
        draft.background_color = color;
        const cv = el.querySelector("#le-canvas");
        if (cv) cv.style.background = color;
        const sw = el.querySelector("#le-bg-swatch");
        if (sw) sw.style.background = color;
        activePop = null;
        syncPopoversDom(el);
        return;
      }
      if (popId === "fg" && selReg) {
        const host = restoreSavedSelection(el);
        if (host) {
          document.execCommand("foreColor", false, color);
          syncTextFromHtml(sanitizeRichHtml(host.innerHTML), host.id === "le-inline-editor" ? "canvas" : "rte");
          const bar = el.querySelector("#le-fg-bar");
          if (bar) bar.style.background = color;
          const rBar = el.querySelector("#le-rte-color-bar");
          if (rBar) rBar.style.background = color;
          activePop = null;
          syncPopoversDom(el);
          return;
        }
        setRegionCssProp(selReg, "color", color);
      } else if (popId === "rbg" && selReg) {
        setRegionCssProp(selReg, "background-color", color);
      } else if (popId === "border" && selReg) {
        const cur = parseInlineCss(selReg.css || "")["border"] || "2px solid #ffffff";
        const bw = Math.max(1, Math.round(parsePx(cur, 2)));
        setRegionCssProp(selReg, "border", `${bw}px solid ${color}`);
      }
      activePop = null;
      renderLayoutEditor(el);
    };

    const alignRegion = (al) => {
      if (!selReg || selReg.locked) return;
      snapshot();
      const rw = selReg.width || 0, rh = selReg.height || 0;
      if (al === "left") selReg.left = 0;
      else if (al === "center") selReg.left = Math.max(0, Math.round((cw - rw) / 2));
      else if (al === "right") selReg.left = Math.max(0, cw - rw);
      else if (al === "top") selReg.top = 0;
      else if (al === "middle") selReg.top = Math.max(0, Math.round((ch - rh) / 2));
      else if (al === "bottom") selReg.top = Math.max(0, ch - rh);
      else if (al === "fill") { selReg.left = 0; selReg.top = 0; selReg.width = cw; selReg.height = ch; }
      activePop = null;
      renderLayoutEditor(el);
    };

    const saveShow = async (andPush = false) => {
      try {
        // Lazily create single-media playlists only when saving (avoids orphans on Cancel)
        for (const r of draft.regions || []) {
          if (r.kind === "playlist" && String(r.playlist_id || "").startsWith("__temp_media__")) {
            const pend = pendingTempMedia.find(p => p.tempId === r.playlist_id);
            if (pend) {
              const m = pend.media;
              const pl = await api("/api/playlists", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ name: m.name, shuffle: false, items: [{ media_id: m.id, type: m.type === "video" ? "anyvideo" : m.type, duration: m.type === "image" ? 10 : -1 }] }),
              });
              r.playlist_id = pl.id;
            }
          }
        }
        await api(`/api/shows/${encodeURIComponent(draft.id)}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: draft.name,
            canvas_width: draft.canvas_width,
            canvas_height: draft.canvas_height,
            background_color: draft.background_color || "#000000",
            regions: draft.regions,
          }),
        });
        if (andPush) await api("/api/push", { method: "POST" });
        toast(andPush ? `Saved & pushed "${draft.name}"` : `Saved layout "${draft.name}"`, "ok");
        pendingTempMedia = [];
        state.showDraft = null;
        initialDraftJson = "";
        editingInline = false;
        activePop = null;
        await loadAll();
      } catch (err) { toast(`Save failed: ${err.message}`, "err"); }
    };

    const leaveEditor = async () => {
      const isDirty = initialDraftJson && JSON.stringify(draft) !== initialDraftJson;
      if (isDirty) {
        const ok = await confirmModal({
          title: "Discard Unsaved Changes?",
          message: `You have unsaved changes to "${draft.name}". Leave without saving?`,
          confirmLabel: "Discard Changes",
          danger: true,
        });
        if (!ok) return;
      }
      pendingTempMedia = [];
      state.showDraft = null;
      initialDraftJson = "";
      editingInline = false;
      activePop = null;
      navigate("layouts");
    };

    // Capture selection & prevent focus steal on toolbar/popover buttons
    el.querySelectorAll("#le-ctx-bar [data-fmt], .yd-rte-bar [data-rte-cmd], #le-fg-btn, #le-rbg-btn, #le-border-btn, #le-bg-btn, [data-swatch]").forEach(b => {
      b.addEventListener("mousedown", (e) => {
        captureEditorSelection();
        e.preventDefault();
      });
    });

    // Inspector tab switching
    el.querySelectorAll("[data-itab]").forEach(b => b.addEventListener("click", () => {
      inspectorTab = b.dataset.itab;
      renderLayoutEditor(el);
    }));

    // Top bar wiring
    el.querySelector("#le-back").addEventListener("click", leaveEditor);
    el.querySelector("#le-cancel").addEventListener("click", leaveEditor);
    el.querySelector("#le-preview").addEventListener("click", () => openDraftPreviewModal(draft, plMap));
    el.querySelector("#le-save").addEventListener("click", () => saveShow(false));
    el.querySelector("#le-save-push").addEventListener("click", () => saveShow(true));
    el.querySelector("#le-name").addEventListener("input", (e) => { draft.name = e.target.value; });
    el.querySelector("#le-ratio").addEventListener("change", (e) => { snapshot(); const [nw, nh] = e.target.value.split("x").map(Number); draft.canvas_width = nw; draft.canvas_height = nh; renderLayoutEditor(el); });
    el.querySelector("#le-snap").addEventListener("change", (e) => { state.showSnap = e.target.checked; renderLayoutEditor(el); });
    el.querySelector("#le-zoom-in").addEventListener("click", () => { state.showZoom = Math.min(2, Number(((state.showZoom || 1) + 0.15).toFixed(2))); renderLayoutEditor(el); });
    el.querySelector("#le-zoom-out").addEventListener("click", () => { state.showZoom = Math.max(0.4, Number(((state.showZoom || 1) - 0.15).toFixed(2))); renderLayoutEditor(el); });
    el.querySelector("#le-zoom-fit").addEventListener("click", () => { state.showZoom = 1; renderLayoutEditor(el); });
    el.querySelector("#le-undo").addEventListener("click", () => { if (!state.showUndo.length) return; state.showRedo.push(JSON.stringify(draft)); state.showDraft = JSON.parse(state.showUndo.pop()); editingInline = false; renderLayoutEditor(el); });
    el.querySelector("#le-redo").addEventListener("click", () => { if (!state.showRedo.length) return; state.showUndo.push(JSON.stringify(draft)); state.showDraft = JSON.parse(state.showRedo.pop()); editingInline = false; renderLayoutEditor(el); });
    el.querySelector("#le-bg-btn").addEventListener("click", (e) => { e.stopPropagation(); togglePop("bg"); });

    // Left rail popovers (in-place toggle) & inserters
    el.querySelectorAll("[data-rail]").forEach(b => b.addEventListener("click", (e) => {
      e.stopPropagation();
      togglePop(b.dataset.rail);
    }));
    el.querySelectorAll("[data-ins-media]").forEach(b => b.addEventListener("click", () => {
      const m = state.media.find(x => x.id === b.dataset.insMedia); if (!m) return;
      const tempId = `__temp_media__${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
      pendingTempMedia.push({ tempId, media: m });
      snapshot();
      regs.push({ kind: "playlist", playlist_id: tempId, left: 0, top: 0, width: Math.round(cw * 0.6), height: Math.round(ch * 0.6), zindex: regs.length + 1, fit: "fit", mute: true, opacity: 1 });
      state.selectedRegionIdx = regs.length - 1; activePop = null; renderLayoutEditor(el);
      toast(`Inserted "${m.name}" (playlist created on Save)`, "info");
    }));
    el.querySelectorAll("[data-ins-pl]").forEach(b => b.addEventListener("click", () => {
      snapshot();
      regs.push({ kind: "playlist", playlist_id: b.dataset.insPl, left: 40, top: 40, width: Math.round(cw * 0.6), height: Math.round(ch * 0.6), zindex: regs.length + 1, fit: "fit", mute: true, opacity: 1 });
      state.selectedRegionIdx = regs.length - 1; activePop = null; renderLayoutEditor(el);
    }));
    el.querySelectorAll("[data-ins-url]").forEach(b => b.addEventListener("click", () => {
      const su = safeHttpUrl(b.dataset.insUrl);
      if (!su) { toast("Only http:// or https:// URLs are allowed", "err"); return; }
      snapshot();
      regs.push({ kind: "url", url: su, left: 60, top: 60, width: Math.round(cw * 0.5), height: Math.round(ch * 0.4), zindex: regs.length + 1, fit: "fit", opacity: 1 });
      state.selectedRegionIdx = regs.length - 1; activePop = null; renderLayoutEditor(el);
    }));
    const addUrlBtn = el.querySelector("#le-new-url-add");
    if (addUrlBtn) addUrlBtn.addEventListener("click", () => {
      const su = safeHttpUrl(el.querySelector("#le-new-url-inp").value.trim());
      if (!su) { toast("Enter a valid http:// or https:// URL", "err"); return; }
      snapshot();
      regs.push({ kind: "url", url: su, left: 60, top: 60, width: Math.round(cw * 0.5), height: Math.round(ch * 0.4), zindex: regs.length + 1, fit: "fit", opacity: 1 });
      state.selectedRegionIdx = regs.length - 1; activePop = null; renderLayoutEditor(el);
    });
    el.querySelectorAll("[data-ins-txt]").forEach(b => b.addEventListener("click", () => {
      snapshot();
      const preset = b.dataset.insTxt;
      const isH = preset === "heading", isS = preset === "sub";
      const fs = isH ? Math.round(cw * 0.055) : (isS ? Math.round(cw * 0.038) : Math.round(cw * 0.028));
      regs.push({
        kind: "html",
        left: Math.round(cw * 0.1), top: Math.round(ch * 0.15),
        width: Math.round(cw * 0.8), height: isH ? Math.round(fs * 1.8) : Math.round(fs * 3.2),
        zindex: regs.length + 5, transparent: true, fit: "fit", opacity: 1,
        fonts: ["Georgia"],
        css: serializeInlineCss({
          "font-family": "Georgia",
          "font-size": `${fs}px`,
          "font-weight": isH ? "700" : (isS ? "600" : "400"),
          "color": isH ? "#ff9900" : "#ffffff",
          "background-color": "transparent",
          "line-height": "120%",
          "text-align": "center",
        }),
        html: isH ? "Heading Text" : (isS ? "Subheading Text" : "Double-click to edit body text."),
      });
      state.selectedRegionIdx = regs.length - 1; activePop = null; editingInline = false; renderLayoutEditor(el);
    }));
    el.querySelectorAll("[data-ins-shape]").forEach(b => b.addEventListener("click", () => {
      snapshot();
      const sh = b.dataset.insShape;
      const w = sh === "line" ? Math.round(cw * 0.6) : Math.round(cw * 0.25);
      const h = sh === "line" ? 8 : (sh === "circle" ? w : Math.round(ch * 0.18));
      regs.push({
        kind: "html", shape: sh,
        left: Math.round((cw - w) / 2), top: Math.round((ch - h) / 2),
        width: w, height: h, zindex: regs.length + 2, transparent: false, opacity: 1,
        css: serializeInlineCss({
          "background-color": "#f26f26",
          "border-radius": sh === "circle" ? "9999px" : (sh === "rounded" ? "24px" : "0px"),
          "border": "0px solid #ffffff",
        }),
        html: "",
      });
      state.selectedRegionIdx = regs.length - 1; activePop = null; renderLayoutEditor(el);
    }));

    // Mount live widget previews inside the editor canvas
    if (window.OnDeckWidgets && typeof window.OnDeckWidgets.renderWidget === "function") {
      el.querySelectorAll(".canvas-region-widget").forEach(node => {
        const idx = Number(node.dataset.widx);
        const r = regs[idx];
        if (r && r.kind === "widget") {
          window.OnDeckWidgets.renderWidget(node, r, { isLocalKiosk: false });
        }
      });
    }

    el.querySelectorAll("[data-ins-widget]").forEach(b => b.addEventListener("click", () => {
      snapshot();
      const wt = b.dataset.insWidget;
      const presets = {
        clock: { w: 420, h: 170, cfg: { format: "12h", show_seconds: false, show_date: true, timezone: (state.health && state.health.timezone) || "America/Los_Angeles", font_size: 64, color: "#ffffff", bg_color: "rgba(0,0,0,0.6)", border_radius: 14, label: "" } },
        countdown: { w: 620, h: 240, cfg: { title: "Upcoming Event", target_iso: new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 16), expired_text: "Happening Now!", show_seconds: true, color: "#ffffff", accent_color: "#f97316", bg_color: "rgba(15,23,42,0.88)", border_radius: 16, font_size: 56 } },
        qrcode: { w: 260, h: 300, cfg: { value: "https://featherfallscasino.com", label: "Scan Me", fg_color: "#0f172a", bg_color: "#ffffff", border_radius: 14 } },
        ticker: { w: cw, h: 86, cfg: { text: "Welcome to Feather Falls Casino & Lodge — Good Luck!", speed_px_sec: 90, font_size: 36, font_weight: "600", color: "#ffffff", bg_color: "rgba(15,23,42,0.92)", separator: "  •  " } },
        weather: { w: 440, h: 300, cfg: { location: "Oroville, CA", lat: 39.4860, lon: -121.5220, units: "fahrenheit", show_forecast: true, color: "#ffffff", accent_color: "#38bdf8", bg_color: "rgba(15,23,42,0.88)", border_radius: 16 } },
      };
      const pr = presets[wt] || presets.clock;
      regs.push({
        kind: "widget",
        widget_type: wt,
        left: wt === "ticker" ? 0 : Math.round((cw - pr.w) / 2),
        top: wt === "ticker" ? ch - pr.h : Math.round((ch - pr.h) / 2),
        width: pr.w, height: pr.h, zindex: regs.length + 6,
        transparent: false, opacity: 1,
        widget_config: pr.cfg,
      });
      state.selectedRegionIdx = regs.length - 1; activePop = null; renderLayoutEditor(el);
    }));

    // Widget property inspector bindings
    el.querySelectorAll(".le-wc").forEach(inp => inp.addEventListener("change", () => {
      if (!selReg || selReg.kind !== "widget") return;
      selReg.widget_config = selReg.widget_config || {};
      const k = inp.dataset.k;
      const v = inp.type === "number" ? Number(inp.value) : inp.value;
      selReg.widget_config[k] = v;
      renderLayoutEditor(el);
    }));
    el.querySelectorAll(".le-wc-cb").forEach(cb => cb.addEventListener("change", () => {
      if (!selReg || selReg.kind !== "widget") return;
      selReg.widget_config = selReg.widget_config || {};
      selReg.widget_config[cb.dataset.k] = cb.checked;
      renderLayoutEditor(el);
    }));

    // Color swatch popovers
    el.querySelectorAll("[data-swatch]").forEach(b => b.addEventListener("click", () => {
      const idx = b.dataset.swatch.indexOf(":");
      applySwatch(b.dataset.swatch.slice(0, idx), b.dataset.swatch.slice(idx + 1));
    }));
    el.querySelectorAll("[data-picker]").forEach(inp => inp.addEventListener("change", () => applySwatch(inp.dataset.picker, inp.value)));
    el.querySelectorAll("[data-hex]").forEach(inp => inp.addEventListener("change", () => applySwatch(inp.dataset.hex, inp.value.trim())));

    // Layer jump selector (Properties tab)
    const jumpEl = el.querySelector("#le-layer-jump");
    if (jumpEl) jumpEl.addEventListener("change", () => {
      state.selectedRegionIdx = Number(jumpEl.value);
      editingInline = false;
      activePop = null;
      savedSelectionRange = null;
      renderLayoutEditor(el);
    });

    // Layer list actions (Layers tab)
    el.querySelectorAll("[data-pick-r]").forEach(b => b.addEventListener("click", (e) => {
      if (e.target.closest("[data-lz], [data-llock], [data-ldel]")) return;
      state.selectedRegionIdx = Number(b.dataset.pickR); editingInline = false; activePop = null; savedSelectionRange = null; renderLayoutEditor(el);
    }));
    el.querySelectorAll("[data-llock]").forEach(b => b.addEventListener("click", (e) => {
      e.stopPropagation();
      const idx = Number(b.dataset.llock);
      if (!regs[idx]) return;
      regs[idx].locked = !regs[idx].locked;
      if (regs[idx].locked && idx === state.selectedRegionIdx) editingInline = false;
      renderLayoutEditor(el);
    }));
    el.querySelectorAll("[data-lz]").forEach(b => b.addEventListener("click", (e) => {
      e.stopPropagation();
      const [idx, delta] = b.dataset.lz.split(":").map(Number);
      if (!regs[idx]) return;
      snapshot();
      regs[idx].zindex = Math.max(0, (regs[idx].zindex || 0) + delta);
      renderLayoutEditor(el);
    }));
    el.querySelectorAll("[data-ldel]").forEach(b => b.addEventListener("click", (e) => {
      e.stopPropagation();
      const idx = Number(b.dataset.ldel);
      if (!regs[idx] || regs[idx].locked) return;
      snapshot();
      regs.splice(idx, 1);
      state.selectedRegionIdx = Math.max(0, Math.min(state.selectedRegionIdx, regs.length - 1));
      editingInline = false;
      renderLayoutEditor(el);
    }));

    // Align buttons (both popover & right panel)
    el.querySelectorAll("[data-al]").forEach(b => b.addEventListener("click", () => alignRegion(b.dataset.al)));

    // Contextual Toolbar & Properties wiring
    if (selReg) {
      const editTextBtn = el.querySelector("#le-edit-text-btn");
      if (editTextBtn) editTextBtn.addEventListener("click", () => {
        if (selReg.locked) return;
        editingInline = !editingInline;
        activePop = null;
        renderLayoutEditor(el);
      });
      const posBtn = el.querySelector("#le-pos-btn");
      if (posBtn) posBtn.addEventListener("click", (e) => { e.stopPropagation(); togglePop("pos"); });
      el.querySelectorAll("[data-zact]").forEach(b => b.addEventListener("click", () => {
        snapshot();
        const zs = regs.map(x => x.zindex || 0);
        const a = b.dataset.zact;
        if (a === "front") selReg.zindex = Math.max(0, ...zs) + 1;
        else if (a === "back") selReg.zindex = Math.max(0, Math.min(...zs) - 1);
        else if (a === "fwd") selReg.zindex = (selReg.zindex || 0) + 1;
        else if (a === "bwd") selReg.zindex = Math.max(0, (selReg.zindex || 0) - 1);
        activePop = null; renderLayoutEditor(el);
      }));
      const fgBtn = el.querySelector("#le-fg-btn"); if (fgBtn) fgBtn.addEventListener("click", (e) => { e.stopPropagation(); togglePop("fg"); });
      const rbgBtn = el.querySelector("#le-rbg-btn"); if (rbgBtn) rbgBtn.addEventListener("click", (e) => { e.stopPropagation(); togglePop("rbg"); });
      const bdBtn = el.querySelector("#le-border-btn"); if (bdBtn) bdBtn.addEventListener("click", (e) => { e.stopPropagation(); togglePop("border"); });

      const fontEl = el.querySelector("#le-font");
      if (fontEl) fontEl.addEventListener("change", () => { snapshot(); setRegionCssProp(selReg, "font-family", fontEl.value); renderLayoutEditor(el); });
      const fsEl = el.querySelector("#le-fs");
      if (fsEl) fsEl.addEventListener("change", () => { const n = Math.max(8, Math.min(400, parseInt(fsEl.value, 10) || 44)); snapshot(); setRegionCssProp(selReg, "font-size", `${n}px`); renderLayoutEditor(el); });
      const fsDec = el.querySelector("#le-fs-dec");
      if (fsDec) fsDec.addEventListener("click", () => { const n = Math.max(8, Math.round(parsePx(getRegionCssObj(selReg)["font-size"], 44)) - 4); snapshot(); setRegionCssProp(selReg, "font-size", `${n}px`); renderLayoutEditor(el); });
      const fsInc = el.querySelector("#le-fs-inc");
      if (fsInc) fsInc.addEventListener("click", () => { const n = Math.min(400, Math.round(parsePx(getRegionCssObj(selReg)["font-size"], 44)) + 4); snapshot(); setRegionCssProp(selReg, "font-size", `${n}px`); renderLayoutEditor(el); });

      el.querySelectorAll("[data-fmt]").forEach(b => b.addEventListener("click", () => {
        const cmd = b.dataset.fmt;
        snapshot();
        const host = restoreSavedSelection(el);
        if (host) {
          document.execCommand(cmd, false, null);
          syncTextFromHtml(sanitizeRichHtml(host.innerHTML), host.id === "le-inline-editor" ? "canvas" : "rte");
          return;
        }
        const css = getRegionCssObj(selReg);
        if (cmd === "bold") setRegionCssProp(selReg, "font-weight", (css["font-weight"] === "700" || css["font-weight"] === "bold") ? "400" : "700");
        if (cmd === "italic") setRegionCssProp(selReg, "font-style", css["font-style"] === "italic" ? "normal" : "italic");
        if (cmd === "underline") setRegionCssProp(selReg, "text-decoration", (css["text-decoration"] || "").includes("underline") ? "none" : "underline");
        renderLayoutEditor(el);
      }));

      el.querySelectorAll("[data-talign]").forEach(b => b.addEventListener("click", () => { snapshot(); setRegionCssProp(selReg, "text-align", b.dataset.talign); renderLayoutEditor(el); }));
      const lhEl = el.querySelector("#le-lh"); if (lhEl) lhEl.addEventListener("change", () => { snapshot(); setRegionCssProp(selReg, "line-height", lhEl.value); renderLayoutEditor(el); });
      const lsEl = el.querySelector("#le-ls"); if (lsEl) lsEl.addEventListener("change", () => { snapshot(); setRegionCssProp(selReg, "letter-spacing", lsEl.value); renderLayoutEditor(el); });
      const dirEl = el.querySelector("#le-dir"); if (dirEl) dirEl.addEventListener("click", () => { snapshot(); setRegionCssProp(selReg, "direction", getRegionCssObj(selReg)["direction"] === "rtl" ? "ltr" : "rtl"); renderLayoutEditor(el); });
      const shEl = el.querySelector("#le-shadow"); if (shEl) shEl.addEventListener("click", () => { snapshot(); const cur = getRegionCssObj(selReg)["text-shadow"]; setRegionCssProp(selReg, "text-shadow", (cur && cur !== "none") ? "none" : "0 2px 10px rgba(0,0,0,0.75)"); renderLayoutEditor(el); });
      const bwEl = el.querySelector("#le-bw"); if (bwEl) bwEl.addEventListener("change", () => { snapshot(); const col = (getRegionCssObj(selReg)["border"] || "").match(/#[0-9a-f]{3,6}|rgb\([^)]+\)/i)?.[0] || "#ffffff"; setRegionCssProp(selReg, "border", `${Math.max(0, Number(bwEl.value) || 0)}px solid ${col}`); renderLayoutEditor(el); });
      const brEl = el.querySelector("#le-br"); if (brEl) brEl.addEventListener("change", () => { snapshot(); setRegionCssProp(selReg, "border-radius", `${Math.max(0, Number(brEl.value) || 0)}px`); renderLayoutEditor(el); });
      const opEl = el.querySelector("#le-op");
      if (opEl) {
        opEl.addEventListener("pointerdown", () => snapshot());
        opEl.addEventListener("input", () => { selReg.opacity = Number(opEl.value) / 100; const node = el.querySelector(`[data-ridx="${state.selectedRegionIdx}"] .canvas-region-content`); if (node) node.style.opacity = String(selReg.opacity); });
      }
      const inspOpEl = el.querySelector("#le-insp-op");
      if (inspOpEl) {
        inspOpEl.addEventListener("pointerdown", () => snapshot());
        inspOpEl.addEventListener("input", () => {
          selReg.opacity = Number(inspOpEl.value) / 100;
          const node = el.querySelector(`[data-ridx="${state.selectedRegionIdx}"] .canvas-region-content`);
          if (node) node.style.opacity = String(selReg.opacity);
          const lbl = el.querySelector("#le-insp-op-val");
          if (lbl) lbl.textContent = `${inspOpEl.value}%`;
        });
      }
      const padEl = el.querySelector("#le-pad");
      if (padEl) padEl.addEventListener("change", () => { snapshot(); setRegionCssProp(selReg, "padding", `${Math.max(0, Number(padEl.value) || 0)}px`); renderLayoutEditor(el); });
      const radEl = el.querySelector("#le-rad");
      if (radEl) radEl.addEventListener("change", () => { snapshot(); setRegionCssProp(selReg, "border-radius", `${Math.max(0, Number(radEl.value) || 0)}px`); renderLayoutEditor(el); });

      const cf = el.querySelector("#le-ctx-fit"); if (cf) cf.addEventListener("change", (e) => { snapshot(); selReg.fit = e.target.value; renderLayoutEditor(el); });
      const ct = el.querySelector("#le-ctx-trans"); if (ct) ct.addEventListener("change", (e) => { snapshot(); selReg.transparent = e.target.checked; renderLayoutEditor(el); });
      const cm = el.querySelector("#le-ctx-mute"); if (cm) cm.addEventListener("change", (e) => { snapshot(); selReg.mute = e.target.checked; });
      el.querySelector("#le-lock").addEventListener("click", () => { snapshot(); selReg.locked = !selReg.locked; if (selReg.locked) editingInline = false; renderLayoutEditor(el); });
      el.querySelector("#le-dup").addEventListener("click", () => { snapshot(); const c = JSON.parse(JSON.stringify(selReg)); c.locked = false; c.left = (c.left || 0) + 40; c.top = (c.top || 0) + 40; c.zindex = (c.zindex || 0) + 1; regs.push(c); state.selectedRegionIdx = regs.length - 1; renderLayoutEditor(el); });
      el.querySelector("#le-del-reg").addEventListener("click", () => { if (selReg.locked) return; snapshot(); regs.splice(state.selectedRegionIdx, 1); state.selectedRegionIdx = 0; editingInline = false; renderLayoutEditor(el); });
      [["#le-left", "left"], ["#le-top", "top"], ["#le-w", "width"], ["#le-h", "height"]].forEach(([id, k]) => {
        const inp = el.querySelector(id);
        if (inp) inp.addEventListener("change", (e) => { snapshot(); selReg[k] = Math.max(0, parseInt(e.target.value, 10) || 0); renderLayoutEditor(el); });
      });
      const plEl = el.querySelector("#le-pl"); if (plEl) plEl.addEventListener("change", (e) => { snapshot(); selReg.playlist_id = e.target.value; renderLayoutEditor(el); });
      const urlEl = el.querySelector("#le-url"); if (urlEl) urlEl.addEventListener("change", (e) => { snapshot(); selReg.url = e.target.value; });

      // Right-panel WYSIWYG Rich Text Editor wiring
      const rte = el.querySelector("#le-rte");
      if (rte) {
        rte.addEventListener("focus", () => { textSnapDone = false; });
        rte.addEventListener("input", () => {
          if (!textSnapDone) { snapshot(); textSnapDone = true; }
          syncTextFromHtml(sanitizeRichHtml(rte.innerHTML), "rte");
        });
        rte.addEventListener("paste", (e) => {
          e.preventDefault();
          snapshot();
          const html = e.clipboardData.getData("text/html");
          const txt = e.clipboardData.getData("text/plain");
          document.execCommand("insertHTML", false, html ? sanitizeRichHtml(html) : esc(txt).replace(/\n/g, "<br>"));
        });
      }
      el.querySelectorAll("[data-rte-cmd]").forEach(b => b.addEventListener("click", () => {
        if (!rte) return;
        snapshot();
        const host = restoreSavedSelection(el) || rte;
        host.focus();
        document.execCommand(b.dataset.rteCmd, false, null);
        syncTextFromHtml(sanitizeRichHtml(host.innerHTML), host.id === "le-inline-editor" ? "canvas" : "rte");
      }));
      const rteColor = el.querySelector("#le-rte-color");
      if (rteColor) {
        rteColor.addEventListener("mousedown", () => captureEditorSelection());
        const applyRteColor = () => {
          const color = rteColor.value;
          const host = restoreSavedSelection(el);
          if (host) {
            document.execCommand("foreColor", false, color);
            syncTextFromHtml(sanitizeRichHtml(host.innerHTML), host.id === "le-inline-editor" ? "canvas" : "rte");
          } else {
            setRegionCssProp(selReg, "color", color);
            const canvasBox = el.querySelector(`[data-ridx="${state.selectedRegionIdx}"] .canvas-region-html`);
            if (canvasBox) canvasBox.style.color = color;
            if (rte) {
              rte.style.color = color;
              if (selReg.transparent) {
                const bg = colorLuminance(color) < 0.35 ? "#f8fafc" : "#141821";
                rte.style.background = bg;
                const wrap = rte.closest(".yd-rte-wrap");
                if (wrap) wrap.style.background = bg;
              }
            }
          }
          const bar = el.querySelector("#le-rte-color-bar");
          if (bar) bar.style.background = color;
          const fgBar = el.querySelector("#le-fg-bar");
          if (fgBar) fgBar.style.background = color;
        };
        rteColor.addEventListener("input", applyRteColor);
        rteColor.addEventListener("change", () => { snapshot(); applyRteColor(); });
      }
      const cleanExcel = el.querySelector("#le-clean-excel");
      if (cleanExcel) cleanExcel.addEventListener("click", () => {
        snapshot();
        syncTextFromHtml(unwrapLegacyTableHtml(selReg.html || ""), null);
        renderLayoutEditor(el);
        toast("Converted table markup to clean editable text", "ok");
      });
      const rawHtml = el.querySelector("#le-html");
      if (rawHtml) rawHtml.addEventListener("input", (e) => syncTextFromHtml(e.target.value, "raw"));

      // Inline on-canvas WYSIWYG editor
      const inl = el.querySelector("#le-inline-editor");
      if (inl) {
        inl.focus();
        inl.addEventListener("focus", () => { textSnapDone = false; });
        inl.addEventListener("input", () => {
          if (!textSnapDone) { snapshot(); textSnapDone = true; }
          syncTextFromHtml(sanitizeRichHtml(inl.innerHTML), "canvas");
        });
        inl.addEventListener("paste", (e) => {
          e.preventDefault();
          snapshot();
          const html = e.clipboardData.getData("text/html");
          const txt = e.clipboardData.getData("text/plain");
          document.execCommand("insertHTML", false, html ? sanitizeRichHtml(html) : esc(txt).replace(/\n/g, "<br>"));
        });
      }
    }

    // Close inline editor / popover when clicking stage background
    el.querySelector("#le-stage").addEventListener("mousedown", (e) => {
      if (e.target.id === "le-stage" || e.target.id === "le-canvas") {
        if (editingInline) { editingInline = false; activePop = null; renderLayoutEditor(el); }
        else if (activePop) { activePop = null; syncPopoversDom(el); }
      }
    });

    // Canvas Select / Reliable Double-Click Inline Edit / Drag
    el.querySelectorAll("[data-ridx]").forEach(node => {
      node.addEventListener("dblclick", (e) => {
        const idx = Number(node.dataset.ridx);
        const r = regs[idx];
        if (!r || r.kind !== "html" || isShapeRegion(r) || r.locked) return;
        e.stopPropagation();
        state.selectedRegionIdx = idx;
        editingInline = true;
        activePop = null;
        renderLayoutEditor(el);
      });
      node.addEventListener("mousedown", (e) => {
        if (e.target.dataset.resize !== undefined) return;
        const idx = Number(node.dataset.ridx);
        const r = regs[idx];
        if (editingInline && idx === state.selectedRegionIdx) return;

        // Manual double-click detection so even unselected text boxes open inline on first dblclick
        const now = Date.now();
        if (r && !r.locked && r.kind === "html" && !isShapeRegion(r) && idx === lastRegionClickIdx && (now - lastRegionClickTs) < 420) {
          e.stopPropagation();
          state.selectedRegionIdx = idx;
          editingInline = true;
          activePop = null;
          lastRegionClickIdx = -1;
          renderLayoutEditor(el);
          return;
        }
        lastRegionClickIdx = idx;
        lastRegionClickTs = now;

        const wasSelected = (idx === state.selectedRegionIdx);
        if (!wasSelected) {
          state.selectedRegionIdx = idx;
          editingInline = false;
          activePop = null;
          savedSelectionRange = null;
        }
        if (r.locked) { if (!wasSelected) renderLayoutEditor(el); return; }
        const sx = e.clientX, sy = e.clientY, ox = r.left || 0, oy = r.top || 0;
        let moved = false;
        const snap = (v) => state.showSnap ? Math.round(v / 20) * 20 : Math.round(v);
        const onMove = (ev) => {
          if (!moved && (Math.abs(ev.clientX - sx) > 2 || Math.abs(ev.clientY - sy) > 2)) { moved = true; snapshot(); }
          if (!moved) return;
          r.left = Math.max(0, snap(ox + (ev.clientX - sx) / scale));
          r.top = Math.max(0, snap(oy + (ev.clientY - sy) / scale));
          node.style.left = `${r.left * scale}px`;
          node.style.top = `${r.top * scale}px`;
        };
        const onUp = () => {
          window.removeEventListener("mousemove", onMove);
          window.removeEventListener("mouseup", onUp);
          // Only re-render when dragged or selection changed so dblclick works cleanly
          if (moved || !wasSelected) renderLayoutEditor(el);
        };
        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onUp);
      });
    });

    // 8-point Resize Handles (updates inner native text box live for real-time reflow)
    el.querySelectorAll("[data-resize]").forEach(h => {
      h.addEventListener("mousedown", (e) => {
        e.stopPropagation();
        const [idxStr, dir] = h.dataset.resize.split(":");
        const idx = Number(idxStr), r = regs[idx];
        if (!r || r.locked) return;
        snapshot();
        const sx = e.clientX, sy = e.clientY;
        const ox = r.left || 0, oy = r.top || 0, ow = r.width || cw, oh = r.height || ch;
        const snap = (v) => state.showSnap ? Math.round(v / 20) * 20 : Math.round(v);
        const isSh = isShapeRegion(r);
        const onMove = (ev) => {
          const dx = (ev.clientX - sx) / scale;
          const dy = (ev.clientY - sy) / scale;
          if (dir.includes("e")) r.width = Math.max(40, snap(ow + dx));
          if (dir.includes("s")) r.height = Math.max(20, snap(oh + dy));
          if (dir.includes("w")) {
            const nl = Math.max(0, Math.min(ox + ow - 40, snap(ox + dx)));
            r.width = ox + ow - nl;
            r.left = nl;
          }
          if (dir.includes("n")) {
            const nt = Math.max(0, Math.min(oy + oh - 20, snap(oy + dy)));
            r.height = oy + oh - nt;
            r.top = nt;
          }
          const node = el.querySelector(`[data-ridx="${idx}"]`);
          if (node) {
            node.style.left = `${r.left * scale}px`;
            node.style.top = `${r.top * scale}px`;
            node.style.width = `${r.width * scale}px`;
            node.style.height = `${r.height * scale}px`;
            const htmlInner = node.querySelector(".canvas-region-html");
            if (htmlInner) {
              htmlInner.style.width = `${r.width}px`;
              htmlInner.style.minHeight = `${r.height}px`;
              if (isSh) htmlInner.style.height = `${r.height}px`;
            }
          }
        };
        const onUp = () => {
          window.removeEventListener("mousemove", onMove);
          window.removeEventListener("mouseup", onUp);
          renderLayoutEditor(el);
        };
        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onUp);
      });
    });
  }

  // Debounced resize rescale
  window.addEventListener("resize", () => {
    if (state.view !== "layouts" || !state.editingShowId || !state.showDraft || !rootEl) return;
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => renderLayoutEditor(rootEl), 120);
  });

  // Global keyboard shortcuts (active only inside Layout Editor, guarded against modals & editable hosts)
  document.addEventListener("keydown", (e) => {
    if (state.view !== "layouts" || !state.editingShowId || !state.showDraft || !rootEl) return;
    const modal = document.getElementById("modal-backdrop");
    if (modal && !modal.classList.contains("hidden")) return;
    if (e.key === "Escape") {
      if (editingInline) { editingInline = false; activePop = null; renderLayoutEditor(rootEl); }
      else if (activePop) { activePop = null; syncPopoversDom(rootEl); }
      return;
    }
    const tag = (e.target && e.target.tagName) || "";
    const inEditable = Boolean(
      e.target && (
        tag === "INPUT" ||
        tag === "TEXTAREA" ||
        tag === "SELECT" ||
        e.target.isContentEditable ||
        (e.target.closest && e.target.closest("[contenteditable='true']"))
      )
    );
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === "z" && !inEditable) {
      e.preventDefault();
      const btn = rootEl.querySelector(e.shiftKey ? "#le-redo" : "#le-undo");
      if (btn && !btn.disabled) btn.click();
    } else if (mod && e.key.toLowerCase() === "y" && !inEditable) {
      e.preventDefault();
      const btn = rootEl.querySelector("#le-redo");
      if (btn && !btn.disabled) btn.click();
    } else if (mod && e.key.toLowerCase() === "d" && !inEditable) {
      e.preventDefault();
      const btn = rootEl.querySelector("#le-dup");
      if (btn) btn.click();
    } else if ((e.key === "Delete" || e.key === "Backspace") && !inEditable) {
      const btn = rootEl.querySelector("#le-del-reg");
      if (btn && !btn.disabled) { e.preventDefault(); btn.click(); }
    } else if (!inEditable && ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) {
      const r = (state.showDraft.regions || [])[state.selectedRegionIdx];
      if (!r || r.locked) return;
      e.preventDefault();
      state.showUndo.push(JSON.stringify(state.showDraft));
      if (state.showUndo.length > 30) state.showUndo.shift();
      state.showRedo = [];
      const step = e.shiftKey ? 10 : 1;
      if (e.key === "ArrowLeft") r.left = Math.max(0, (r.left || 0) - step);
      if (e.key === "ArrowRight") r.left = (r.left || 0) + step;
      if (e.key === "ArrowUp") r.top = Math.max(0, (r.top || 0) - step);
      if (e.key === "ArrowDown") r.top = (r.top || 0) + step;
      renderLayoutEditor(rootEl);
    }
  });

  O.views.renderLayoutEditor = renderLayoutEditor;
})();

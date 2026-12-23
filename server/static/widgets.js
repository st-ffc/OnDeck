/* OnDeck Shared Dynamic Widgets Renderer (Clock, Countdown, QR Code, Ticker, Weather)
 * Zero external dependencies — works identically on Pi kiosks, previews, and layout editor.
 */
(function () {
  "use strict";

  function escHtml(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeColor(raw, fallback) {
    const s = String(raw || "").trim();
    if (/^(?:transparent|#[0-9a-fA-F]{3,8}|rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}(?:\s*,\s*(?:0|1|0?\.\d+))?\s*\))$/i.test(s)) {
      return s;
    }
    return fallback;
  }

  // ---------------------------------------------------------------------------
  // Pure-JS QR Code Generator (Byte mode, ECC Level L, Versions 1..10)
  // ---------------------------------------------------------------------------
  const QR_GF_EXP = new Uint8Array(512);
  const QR_GF_LOG = new Uint8Array(256);
  (function initGF() {
    let x = 1;
    for (let i = 0; i < 255; i++) {
      QR_GF_EXP[i] = x;
      QR_GF_LOG[x] = i;
      x <<= 1;
      if (x & 0x100) x ^= 0x11d;
    }
    for (let i = 255; i < 512; i++) QR_GF_EXP[i] = QR_GF_EXP[i - 255];
  })();

  function gfMul(a, b) {
    if (a === 0 || b === 0) return 0;
    return QR_GF_EXP[QR_GF_LOG[a] + QR_GF_LOG[b]];
  }

  function rsGenPoly(degree) {
    let poly = [1];
    for (let i = 0; i < degree; i++) {
      const next = new Array(poly.length + 1).fill(0);
      const factor = QR_GF_EXP[i];
      for (let j = 0; j < poly.length; j++) {
        next[j] ^= poly[j];
        next[j + 1] ^= gfMul(poly[j], factor);
      }
      poly = next;
    }
    return poly;
  }

  function rsCompute(data, ecCount) {
    const gen = rsGenPoly(ecCount);
    const res = new Uint8Array(ecCount);
    for (let i = 0; i < data.length; i++) {
      const coef = data[i] ^ res[0];
      for (let j = 0; j < ecCount - 1; j++) res[j] = res[j + 1];
      res[ecCount - 1] = 0;
      if (coef !== 0) {
        for (let j = 0; j < ecCount; j++) {
          res[j] ^= gfMul(gen[j + 1], coef);
        }
      }
    }
    return res;
  }

  // [version, dataCodewords, ecPerBlock, blocksG1, dataPerG1, blocksG2, dataPerG2, alignmentCenters]
  const QR_SPEC_L = [
    null,
    [1,  19,  7, 1, 19, 0,  0, []],
    [2,  34, 10, 1, 34, 0,  0, [6, 18]],
    [3,  55, 15, 1, 55, 0,  0, [6, 22]],
    [4,  80, 20, 1, 80, 0,  0, [6, 26]],
    [5, 108, 26, 1, 108, 0, 0, [6, 30]],
    [6, 136, 18, 2, 68, 0,  0, [6, 34]],
    [7, 156, 20, 2, 78, 0,  0, [6, 22, 38]],
    [8, 194, 24, 2, 97, 0,  0, [6, 24, 42]],
    [9, 232, 30, 2, 116, 0, 0, [6, 26, 46]],
    [10, 274, 18, 2, 68, 2, 69, [6, 28, 50]],
  ];

  // BCH(15,5) format info strings for ECC Level L (01) and mask 0..7 (masked with 101010000010010)
  const QR_FORMAT_L = [
    0x77c4, 0x72f3, 0x7daa, 0x789d, 0x662f, 0x6318, 0x6c41, 0x6976,
  ];
  // BCH(18,6) version info for versions 7..10
  const QR_VERSION_INFO = {
    7: 0x07c94, 8: 0x085bc, 9: 0x09a99, 10: 0x0a4d3,
  };

  function utf8Bytes(str) {
    if (typeof TextEncoder !== "undefined") {
      return Array.from(new TextEncoder().encode(str));
    }
    const out = [];
    for (let i = 0; i < str.length; i++) {
      let c = str.charCodeAt(i);
      if (c < 0x80) out.push(c);
      else if (c < 0x800) out.push(0xc0 | (c >> 6), 0x80 | (c & 0x3f));
      else out.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 0x3f), 0x80 | (c & 0x3f));
    }
    return out;
  }

  function encodeQrMatrix(text) {
    const bytes = utf8Bytes(String(text || "https://featherfallscasino.com")).slice(0, 270);
    let spec = null;
    for (let v = 1; v < QR_SPEC_L.length; v++) {
      const lenBits = v <= 9 ? 8 : 16;
      const capBits = QR_SPEC_L[v][1] * 8;
      if (4 + lenBits + bytes.length * 8 <= capBits) {
        spec = QR_SPEC_L[v];
        break;
      }
    }
    if (!spec) spec = QR_SPEC_L[10];
    const [ver, totalData, ecPerBlk, b1, d1, b2, d2, aligns] = spec;
    const lenBits = ver <= 9 ? 8 : 16;
    const maxBytes = Math.floor((totalData * 8 - 4 - lenBits) / 8);
    const dataBytes = bytes.slice(0, maxBytes);

    // Build bitstream
    const bits = [];
    const pushBits = (val, n) => {
      for (let i = n - 1; i >= 0; i--) bits.push((val >> i) & 1);
    };
    pushBits(0b0100, 4); // byte mode
    pushBits(dataBytes.length, lenBits);
    for (const b of dataBytes) pushBits(b, 8);
    const rem = totalData * 8 - bits.length;
    pushBits(0, Math.min(4, rem));
    while (bits.length % 8 !== 0) bits.push(0);

    const codewords = [];
    for (let i = 0; i < bits.length; i += 8) {
      let byte = 0;
      for (let j = 0; j < 8; j++) byte = (byte << 1) | bits[i + j];
      codewords.push(byte);
    }
    const pads = [0xec, 0x11];
    let pIdx = 0;
    while (codewords.length < totalData) codewords.push(pads[pIdx++ & 1]);

    // Split into RS blocks and interleave
    const dataBlocks = [];
    const ecBlocks = [];
    let offset = 0;
    for (let i = 0; i < b1; i++) {
      const blk = codewords.slice(offset, offset + d1);
      offset += d1;
      dataBlocks.push(blk);
      ecBlocks.push(Array.from(rsCompute(blk, ecPerBlk)));
    }
    for (let i = 0; i < b2; i++) {
      const blk = codewords.slice(offset, offset + d2);
      offset += d2;
      dataBlocks.push(blk);
      ecBlocks.push(Array.from(rsCompute(blk, ecPerBlk)));
    }
    const stream = [];
    const maxD = Math.max(d1, d2);
    for (let i = 0; i < maxD; i++) {
      for (const blk of dataBlocks) if (i < blk.length) stream.push(blk[i]);
    }
    for (let i = 0; i < ecPerBlk; i++) {
      for (const blk of ecBlocks) stream.push(blk[i]);
    }
    const finalBits = [];
    for (const byte of stream) {
      for (let i = 7; i >= 0; i--) finalBits.push((byte >> i) & 1);
    }

    const size = ver * 4 + 17;
    const base = Array.from({ length: size }, () => new Int8Array(size).fill(-1));
    const isFunc = Array.from({ length: size }, () => new Uint8Array(size));

    function setMod(r, c, val, func) {
      if (r < 0 || c < 0 || r >= size || c >= size) return;
      base[r][c] = val ? 1 : 0;
      if (func) isFunc[r][c] = 1;
    }

    function placeFinder(r0, c0) {
      for (let dr = -1; dr <= 7; dr++) {
        for (let dc = -1; dc <= 7; dc++) {
          const r = r0 + dr, c = c0 + dc;
          if (r < 0 || c < 0 || r >= size || c >= size) continue;
          const inside = dr >= 0 && dr <= 6 && dc >= 0 && dc <= 6;
          const dark = inside && (dr === 0 || dr === 6 || dc === 0 || dc === 6 || (dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4));
          setMod(r, c, dark ? 1 : 0, true);
        }
      }
    }

    placeFinder(0, 0);
    placeFinder(0, size - 7);
    placeFinder(size - 7, 0);

    // Alignment patterns
    for (let i = 0; i < aligns.length; i++) {
      for (let j = 0; j < aligns.length; j++) {
        if ((i === 0 && j === 0) || (i === 0 && j === aligns.length - 1) || (i === aligns.length - 1 && j === 0)) continue;
        const ar = aligns[i], ac = aligns[j];
        for (let dr = -2; dr <= 2; dr++) {
          for (let dc = -2; dc <= 2; dc++) {
            const dark = Math.max(Math.abs(dr), Math.abs(dc)) !== 1;
            setMod(ar + dr, ac + dc, dark ? 1 : 0, true);
          }
        }
      }
    }

    // Timing patterns
    for (let i = 8; i < size - 8; i++) {
      if (!isFunc[6][i]) setMod(6, i, (i % 2 === 0) ? 1 : 0, true);
      if (!isFunc[i][6]) setMod(i, 6, (i % 2 === 0) ? 1 : 0, true);
    }

    // Dark module & reserve format area
    setMod(size - 8, 8, 1, true);
    for (let i = 0; i < 9; i++) {
      if (!isFunc[8][i]) setMod(8, i, 0, true);
      if (!isFunc[i][8]) setMod(i, 8, 0, true);
    }
    for (let i = 0; i < 8; i++) {
      setMod(8, size - 1 - i, 0, true);
      setMod(size - 1 - i, 8, 0, true);
    }
    if (ver >= 7 && QR_VERSION_INFO[ver] != null) {
      const vi = QR_VERSION_INFO[ver];
      for (let i = 0; i < 18; i++) {
        const bit = (vi >> i) & 1;
        const a = Math.floor(i / 3), b = (i % 3) + size - 11;
        setMod(a, b, bit, true);
        setMod(b, a, bit, true);
      }
    }

    // Zig-zag data placement
    let bitIdx = 0;
    let upward = true;
    for (let col = size - 1; col >= 1; col -= 2) {
      if (col === 6) col--;
      for (let step = 0; step < size; step++) {
        const r = upward ? (size - 1 - step) : step;
        for (let dc = 0; dc < 2; dc++) {
          const c = col - dc;
          if (!isFunc[r][c]) {
            base[r][c] = bitIdx < finalBits.length ? finalBits[bitIdx++] : 0;
          }
        }
      }
      upward = !upward;
    }

    // Choose best mask (lowest penalty)
    function maskBit(m, r, c) {
      switch (m) {
        case 0: return (r + c) % 2 === 0;
        case 1: return r % 2 === 0;
        case 2: return c % 3 === 0;
        case 3: return (r + c) % 3 === 0;
        case 4: return (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0;
        case 5: return ((r * c) % 2) + ((r * c) % 3) === 0;
        case 6: return (((r * c) % 2) + ((r * c) % 3)) % 2 === 0;
        case 7: return (((r + c) % 2) + ((r * c) % 3)) % 2 === 0;
        default: return false;
      }
    }

    let bestMat = null;
    let bestScore = Infinity;
    for (let m = 0; m < 8; m++) {
      const mat = base.map((row, r) => row.map((v, c) => (isFunc[r][c] ? v : (maskBit(m, r, c) ? (v ^ 1) : v))));
      const fmt = QR_FORMAT_L[m];
      for (let i = 0; i < 6; i++) mat[8][i] = (fmt >> (14 - i)) & 1;
      mat[8][7] = (fmt >> 8) & 1;
      mat[8][8] = (fmt >> 7) & 1;
      mat[7][8] = (fmt >> 6) & 1;
      for (let i = 0; i < 6; i++) mat[5 - i][8] = (fmt >> (5 - i)) & 1;
      for (let i = 0; i < 8; i++) mat[8][size - 1 - i] = (fmt >> i) & 1;
      for (let i = 0; i < 7; i++) mat[size - 7 + i][8] = (fmt >> (14 - i)) & 1;

      let score = 0;
      for (let r = 0; r < size; r++) {
        let run = 1;
        for (let c = 1; c < size; c++) {
          if (mat[r][c] === mat[r][c - 1]) { run++; if (run === 5) score += 3; else if (run > 5) score += 1; }
          else run = 1;
        }
      }
      for (let c = 0; c < size; c++) {
        let run = 1;
        for (let r = 1; r < size; r++) {
          if (mat[r][c] === mat[r - 1][c]) { run++; if (run === 5) score += 3; else if (run > 5) score += 1; }
          else run = 1;
        }
      }
      if (score < bestScore) { bestScore = score; bestMat = mat; }
    }
    return bestMat;
  }

  function buildQrSvg(value, fgColor, bgColor) {
    const mat = encodeQrMatrix(value);
    const n = mat.length;
    const quiet = 3;
    const view = n + quiet * 2;
    const fg = safeColor(fgColor, "#0f172a");
    const bg = safeColor(bgColor, "#ffffff");
    const paths = [];
    for (let r = 0; r < n; r++) {
      for (let c = 0; c < n; c++) {
        if (mat[r][c]) paths.push(`M${c + quiet},${r + quiet}h1v1h-1z`);
      }
    }
    return `<svg viewBox="0 0 ${view} ${view}" xmlns="http://www.w3.org/2000/svg" shape-rendering="crispEdges" style="width:100%;height:100%;display:block;background:${escHtml(bg)};border-radius:8px;"><rect width="${view}" height="${view}" fill="${escHtml(bg)}"/><path d="${paths.join("")}" fill="${escHtml(fg)}"/></svg>`;
  }

  // ---------------------------------------------------------------------------
  // Weather Icons (inline crisp SVG)
  // ---------------------------------------------------------------------------
  function weatherIconSvg(icon, accent) {
    const c = safeColor(accent, "#38bdf8");
    if (icon === "sun") {
      return `<svg viewBox="0 0 64 64" style="width:100%;height:100%;"><circle cx="32" cy="32" r="14" fill="#fbbf24"/><g stroke="#fbbf24" stroke-width="4" stroke-linecap="round"><line x1="32" y1="6" x2="32" y2="12"/><line x1="32" y1="52" x2="32" y2="58"/><line x1="6" y1="32" x2="12" y2="32"/><line x1="52" y1="32" x2="58" y2="32"/><line x1="13" y1="13" x2="18" y2="18"/><line x1="46" y1="46" x2="51" y2="51"/><line x1="51" y1="13" x2="46" y2="18"/><line x1="18" y1="46" x2="13" y2="51"/></g></svg>`;
    }
    if (icon === "partly-cloudy") {
      return `<svg viewBox="0 0 64 64" style="width:100%;height:100%;"><circle cx="24" cy="24" r="10" fill="#fbbf24"/><path d="M22 48h26a10 10 0 0 0 1-19.9A13 13 0 0 0 24 26a9 9 0 0 0-2 17.8z" fill="#e2e8f0"/></svg>`;
    }
    if (icon === "rain") {
      return `<svg viewBox="0 0 64 64" style="width:100%;height:100%;"><path d="M16 36h32a10 10 0 0 0 1-19.9A13 13 0 0 0 24 14a9 9 0 0 0-8 22z" fill="#cbd5e1"/><g stroke="${escHtml(c)}" stroke-width="4" stroke-linecap="round"><line x1="22" y1="44" x2="18" y2="54"/><line x1="34" y1="44" x2="30" y2="54"/><line x1="46" y1="44" x2="42" y2="54"/></g></svg>`;
    }
    if (icon === "snow") {
      return `<svg viewBox="0 0 64 64" style="width:100%;height:100%;"><path d="M16 36h32a10 10 0 0 0 1-19.9A13 13 0 0 0 24 14a9 9 0 0 0-8 22z" fill="#e2e8f0"/><g fill="#fff"><circle cx="22" cy="48" r="3"/><circle cx="34" cy="52" r="3"/><circle cx="44" cy="46" r="3"/></g></svg>`;
    }
    if (icon === "storm") {
      return `<svg viewBox="0 0 64 64" style="width:100%;height:100%;"><path d="M16 36h32a10 10 0 0 0 1-19.9A13 13 0 0 0 24 14a9 9 0 0 0-8 22z" fill="#94a3b8"/><polygon points="34,36 22,50 31,50 28,60 42,44 33,44" fill="#fbbf24"/></svg>`;
    }
    if (icon === "fog") {
      return `<svg viewBox="0 0 64 64" style="width:100%;height:100%;"><g stroke="#cbd5e1" stroke-width="5" stroke-linecap="round"><line x1="12" y1="22" x2="52" y2="22"/><line x1="8" y1="34" x2="48" y2="34"/><line x1="16" y1="46" x2="56" y2="46"/></g></svg>`;
    }
    return `<svg viewBox="0 0 64 64" style="width:100%;height:100%;"><path d="M16 44h32a10 10 0 0 0 1-19.9A13 13 0 0 0 24 22a9 9 0 0 0-8 22z" fill="#cbd5e1"/></svg>`;
  }

  // ---------------------------------------------------------------------------
  // Widget Renderers — each returns a cleanup function
  // ---------------------------------------------------------------------------
  function renderClock(el, cfg) {
    const is24 = cfg.format === "24h";
    const showSec = Boolean(cfg.show_seconds);
    const showDate = cfg.show_date !== false;
    const tz = cfg.timezone || "America/Los_Angeles";
    const fs = Number(cfg.font_size) || 64;
    const fg = safeColor(cfg.color, "#ffffff");
    const bg = safeColor(cfg.bg_color, "rgba(0,0,0,0.55)");
    const br = Number(cfg.border_radius) || 12;
    const label = String(cfg.label || "").trim();

    el.innerHTML = `<div style="width:100%;height:100%;box-sizing:border-box;display:flex;flex-direction:column;align-items:center;justify-content:center;background:${escHtml(bg)};color:${escHtml(fg)};border-radius:${br}px;padding:12px 18px;font-family:system-ui,-apple-system,Segoe UI,sans-serif;text-align:center;line-height:1.1;">
      ${label ? `<div style="font-size:${Math.max(12, Math.round(fs * 0.28))}px;opacity:0.8;letter-spacing:0.06em;text-transform:uppercase;margin-bottom:6px;">${escHtml(label)}</div>` : ""}
      <div class="odw-time" style="font-size:${fs}px;font-weight:700;font-variant-numeric:tabular-nums;">--:--</div>
      ${showDate ? `<div class="odw-date" style="font-size:${Math.max(12, Math.round(fs * 0.32))}px;opacity:0.85;margin-top:6px;"></div>` : ""}
    </div>`;

    const timeEl = el.querySelector(".odw-time");
    const dateEl = el.querySelector(".odw-date");
    let timer = null;
    const update = () => {
      if (!el.isConnected) { if (timer) clearInterval(timer); return; }
      const now = new Date();
      try {
        timeEl.textContent = new Intl.DateTimeFormat("en-US", {
          timeZone: tz,
          hour12: !is24,
          hour: is24 ? "2-digit" : "numeric",
          minute: "2-digit",
          second: showSec ? "2-digit" : undefined,
        }).format(now);
        if (dateEl) {
          dateEl.textContent = new Intl.DateTimeFormat("en-US", {
            timeZone: tz,
            weekday: "short",
            month: "short",
            day: "numeric",
          }).format(now);
        }
      } catch {
        timeEl.textContent = now.toLocaleTimeString();
        if (dateEl) dateEl.textContent = now.toLocaleDateString();
      }
    };
    update();
    timer = setInterval(update, 1000);
    return () => clearInterval(timer);
  }

  function renderCountdown(el, cfg) {
    const title = String(cfg.title || "Countdown").trim();
    const targetIso = String(cfg.target_iso || "").trim();
    const expiredText = String(cfg.expired_text || "Event Started!").trim();
    const showSec = cfg.show_seconds !== false;
    const fg = safeColor(cfg.color, "#ffffff");
    const accent = safeColor(cfg.accent_color, "#f97316");
    const bg = safeColor(cfg.bg_color, "rgba(15,23,42,0.88)");
    const br = Number(cfg.border_radius) || 16;
    const fs = Number(cfg.font_size) || 56;
    const subFs = Math.max(11, Math.round(fs * 0.25));

    el.innerHTML = `<div style="width:100%;height:100%;box-sizing:border-box;display:flex;flex-direction:column;align-items:center;justify-content:center;background:${escHtml(bg)};color:${escHtml(fg)};border-radius:${br}px;padding:16px 20px;font-family:system-ui,-apple-system,Segoe UI,sans-serif;text-align:center;">
      ${title ? `<div style="font-size:${Math.max(14, Math.round(fs * 0.36))}px;font-weight:700;letter-spacing:0.04em;margin-bottom:14px;color:${escHtml(accent)};text-transform:uppercase;">${escHtml(title)}</div>` : ""}
      <div class="odw-cd-body" style="display:flex;gap:${Math.max(8, Math.round(fs * 0.22))}px;align-items:center;justify-content:center;font-variant-numeric:tabular-nums;"></div>
    </div>`;

    const bodyEl = el.querySelector(".odw-cd-body");
    const targetMs = targetIso ? Date.parse(targetIso) : NaN;
    let timer = null;
    const tile = (val, lbl) => `<div style="background:rgba(255,255,255,0.08);border:1px solid rgba(255,255,255,0.12);border-radius:10px;padding:${Math.max(6, Math.round(fs * 0.16))}px ${Math.max(10, Math.round(fs * 0.26))}px;min-width:${Math.round(fs * 1.25)}px;">
      <div style="font-size:${fs}px;font-weight:800;line-height:1;">${String(val).padStart(2, "0")}</div>
      <div style="font-size:${subFs}px;opacity:0.75;text-transform:uppercase;letter-spacing:0.08em;margin-top:4px;">${lbl}</div>
    </div>`;

    const update = () => {
      if (!el.isConnected) { if (timer) clearInterval(timer); return; }
      if (!Number.isFinite(targetMs)) {
        bodyEl.innerHTML = `<div style="font-size:${Math.max(16, Math.round(fs * 0.45))}px;opacity:0.75;">Set target date/time</div>`;
        return;
      }
      const diff = targetMs - Date.now();
      if (diff <= 0) {
        bodyEl.innerHTML = `<div style="font-size:${Math.max(20, Math.round(fs * 0.65))}px;font-weight:800;color:${escHtml(accent)};">${escHtml(expiredText)}</div>`;
        return;
      }
      const totalSec = Math.floor(diff / 1000);
      const d = Math.floor(totalSec / 86400);
      const h = Math.floor((totalSec % 86400) / 3600);
      const m = Math.floor((totalSec % 3600) / 60);
      const s = totalSec % 60;
      bodyEl.innerHTML = tile(d, "Days") + tile(h, "Hrs") + tile(m, "Min") + (showSec ? tile(s, "Sec") : "");
    };
    update();
    timer = setInterval(update, 1000);
    return () => clearInterval(timer);
  }

  function renderQr(el, cfg) {
    const val = String(cfg.value || "https://featherfallscasino.com").trim();
    const label = String(cfg.label || "").trim();
    const fg = safeColor(cfg.fg_color, "#0f172a");
    const bg = safeColor(cfg.bg_color, "#ffffff");
    const br = Number(cfg.border_radius) || 14;
    let svg = "";
    try {
      svg = buildQrSvg(val, fg, bg);
    } catch {
      svg = `<div style="color:${escHtml(fg)};font-size:12px;">QR error</div>`;
    }
    el.innerHTML = `<div style="width:100%;height:100%;box-sizing:border-box;display:flex;flex-direction:column;align-items:center;justify-content:center;background:${escHtml(bg)};border-radius:${br}px;padding:12px;gap:8px;font-family:system-ui,-apple-system,Segoe UI,sans-serif;">
      <div style="flex:1;min-height:0;width:100%;display:flex;align-items:center;justify-content:center;aspect-ratio:1/1;">${svg}</div>
      ${label ? `<div style="color:${escHtml(fg)};font-size:16px;font-weight:700;text-align:center;line-height:1.15;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escHtml(label)}</div>` : ""}
    </div>`;
    return () => {};
  }

  function renderTicker(el, cfg) {
    const text = String(cfg.text || "Welcome!").trim();
    const sep = String(cfg.separator != null ? cfg.separator : "  •  ");
    const speed = Math.max(10, Math.min(400, Number(cfg.speed_px_sec) || 90));
    const fs = Number(cfg.font_size) || 36;
    const fw = cfg.font_weight === "700" ? "700" : "600";
    const fg = safeColor(cfg.color, "#ffffff");
    const bg = safeColor(cfg.bg_color, "rgba(15,23,42,0.9)");
    const chunk = escHtml(text) + escHtml(sep);

    el.innerHTML = `<div style="width:100%;height:100%;box-sizing:border-box;overflow:hidden;display:flex;align-items:center;background:${escHtml(bg)};color:${escHtml(fg)};font-family:system-ui,-apple-system,Segoe UI,sans-serif;font-size:${fs}px;font-weight:${fw};white-space:nowrap;">
      <div class="odw-track" style="display:flex;align-items:center;will-change:transform;white-space:nowrap;">
        <span class="odw-seg" style="display:inline-block;padding-right:0.5em;white-space:pre;">${chunk}</span>
        <span class="odw-seg" style="display:inline-block;padding-right:0.5em;white-space:pre;">${chunk}</span>
        <span class="odw-seg" style="display:inline-block;padding-right:0.5em;white-space:pre;">${chunk}</span>
        <span class="odw-seg" style="display:inline-block;padding-right:0.5em;white-space:pre;">${chunk}</span>
      </div>
    </div>`;

    const track = el.querySelector(".odw-track");
    const firstSeg = el.querySelector(".odw-seg");
    let rafId = null;
    let lastTs = null;
    let x = 0;
    const step = (ts) => {
      if (!track || !track.isConnected) return;
      if (lastTs == null) lastTs = ts;
      const dt = Math.min(0.1, (ts - lastTs) / 1000);
      lastTs = ts;
      const segW = firstSeg ? firstSeg.getBoundingClientRect().width : 0;
      if (segW > 4) {
        x -= speed * dt;
        if (-x >= segW) x += segW;
        track.style.transform = `translate3d(${x.toFixed(1)}px, 0, 0)`;
      }
      rafId = requestAnimationFrame(step);
    };
    rafId = requestAnimationFrame(step);
    return () => { if (rafId != null) cancelAnimationFrame(rafId); };
  }

  function renderWeather(el, cfg, opts) {
    const loc = String(cfg.location || "Oroville, CA").trim();
    const lat = Number.isFinite(Number(cfg.lat)) ? Number(cfg.lat) : 39.4860;
    const lon = Number.isFinite(Number(cfg.lon)) ? Number(cfg.lon) : -121.5220;
    const units = cfg.units === "celsius" ? "celsius" : "fahrenheit";
    const showForecast = cfg.show_forecast !== false;
    const fg = safeColor(cfg.color, "#ffffff");
    const accent = safeColor(cfg.accent_color, "#38bdf8");
    const bg = safeColor(cfg.bg_color, "rgba(15,23,42,0.88)");
    const br = Number(cfg.border_radius) || 16;
    const isLocalKiosk = Boolean(opts && opts.isLocalKiosk);
    const endpoint = isLocalKiosk ? "/local/weather" : "/api/widgets/weather";
    const url = `${endpoint}?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}&units=${encodeURIComponent(units)}`;

    el.innerHTML = `<div class="odw-wx" style="width:100%;height:100%;box-sizing:border-box;display:flex;flex-direction:column;justify-content:space-between;background:${escHtml(bg)};color:${escHtml(fg)};border-radius:${br}px;padding:18px 22px;font-family:system-ui,-apple-system,Segoe UI,sans-serif;overflow:hidden;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;">
        <div>
          <div style="font-size:20px;font-weight:700;opacity:0.92;">${escHtml(loc)}</div>
          <div class="odw-wx-cond" style="font-size:15px;opacity:0.78;margin-top:2px;">Loading weather...</div>
        </div>
        <div class="odw-wx-icon" style="width:56px;height:56px;flex:none;"></div>
      </div>
      <div style="display:flex;align-items:baseline;justify-content:space-between;gap:12px;margin:6px 0;">
        <div class="odw-wx-temp" style="font-size:64px;font-weight:800;line-height:1;">--°</div>
        <div class="odw-wx-meta" style="font-size:14px;opacity:0.8;text-align:right;line-height:1.4;"></div>
      </div>
      ${showForecast ? `<div class="odw-wx-days" style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px;border-top:1px solid rgba(255,255,255,0.14);padding-top:10px;text-align:center;"></div>` : ""}
    </div>`;

    let aborted = false;
    let timer = null;
    const draw = (data) => {
      if (aborted || !el.isConnected) return;
      const cur = data.current || {};
      const sym = data.unit_symbol || (units === "celsius" ? "°C" : "°F");
      const tempEl = el.querySelector(".odw-wx-temp");
      const condEl = el.querySelector(".odw-wx-cond");
      const iconEl = el.querySelector(".odw-wx-icon");
      const metaEl = el.querySelector(".odw-wx-meta");
      const daysEl = el.querySelector(".odw-wx-days");
      if (tempEl) tempEl.textContent = cur.temp != null ? `${cur.temp}${sym}` : "--°";
      if (condEl) condEl.textContent = cur.label || "";
      if (iconEl) iconEl.innerHTML = weatherIconSvg(cur.icon, accent);
      if (metaEl) {
        metaEl.innerHTML = `Humidity ${cur.humidity != null ? cur.humidity + "%" : "—"}<br/>Wind ${cur.wind_mph != null ? cur.wind_mph + " mph" : "—"}`;
      }
      if (daysEl && Array.isArray(data.daily)) {
        const slice = data.daily.slice(1, 4);
        daysEl.innerHTML = slice.map((d) => {
          let wd = "";
          try {
            const parts = String(d.date).split("-");
            const dt = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
            wd = dt.toLocaleDateString("en-US", { weekday: "short" });
          } catch { wd = String(d.date || "").slice(5); }
          return `<div style="display:flex;flex-direction:column;align-items:center;gap:3px;">
            <div style="font-size:12px;opacity:0.75;text-transform:uppercase;">${escHtml(wd)}</div>
            <div style="width:28px;height:28px;">${weatherIconSvg(d.icon, accent)}</div>
            <div style="font-size:13px;font-weight:700;">${d.high != null ? d.high + "°" : "—"} <span style="opacity:0.65;font-weight:400;">${d.low != null ? d.low + "°" : ""}</span></div>
          </div>`;
        }).join("");
      }
    };

    const load = () => {
      if (aborted || !el.isConnected) { if (timer) clearInterval(timer); return; }
      fetch(url, { cache: "no-store" })
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
        .then(draw)
        .catch(() => {
          const condEl = el.querySelector(".odw-wx-cond");
          if (condEl && condEl.textContent === "Loading weather...") {
            condEl.textContent = "Weather offline";
          }
        });
    };
    load();
    timer = setInterval(load, 15 * 60 * 1000);
    return () => { aborted = true; clearInterval(timer); };
  }

  function renderWidget(containerEl, region, opts) {
    if (!containerEl || !region) return () => {};
    const wt = String(region.widget_type || "").toLowerCase();
    const cfg = region.widget_config || {};
    if (wt === "clock") return renderClock(containerEl, cfg);
    if (wt === "countdown") return renderCountdown(containerEl, cfg);
    if (wt === "qrcode") return renderQr(containerEl, cfg);
    if (wt === "ticker") return renderTicker(containerEl, cfg);
    if (wt === "weather") return renderWeather(containerEl, cfg, opts);
    containerEl.innerHTML = `<div style="color:#94a3b8;font-family:sans-serif;font-size:14px;">Unknown widget</div>`;
    return () => {};
  }

  window.OnDeckWidgets = {
    renderWidget,
    buildQrSvg,
    weatherIconSvg,
  };
})();

(() => {
  const pathParts = window.location.pathname.split("/").filter(Boolean);
  const params = new URLSearchParams(window.location.search);
  const screenId = params.get("screen_id") || pathParts[pathParts.length - 1] || "default";
  const isLocalKiosk = window.location.hostname === "127.0.0.1" || window.location.hostname === "localhost";
  const localToken = isLocalKiosk ? (params.get("local_token") || "") : "";
  const wsToken = isLocalKiosk ? (params.get("ws_token") || "") : "";
  const rawManifestUrl = params.get("manifest_url") || "";
  const manifestUrl = (isLocalKiosk && rawManifestUrl === "/local/manifest")
    ? "/local/manifest"
    : `/api/player/${encodeURIComponent(screenId)}/manifest`;
  const atParam = params.get("at");
  const isPreview = params.get("preview") === "1" || Boolean(atParam);

  if (isPreview) document.body.classList.add("preview-mode");

  function localPostHeaders() {
    const h = { "Content-Type": "application/json" };
    if (localToken) h["X-OnDeck-Local-Token"] = localToken;
    return h;
  }

  function safeHttpUrl(raw) {
    const s = String(raw || "").trim();
    if (!s) return "";
    try {
      const u = new URL(s, window.location.origin);
      if (u.protocol === "http:" || u.protocol === "https:") {
        if (/^https?:\/\//i.test(s) || (s.startsWith("/") && !s.startsWith("//"))) return u.href;
      }
    } catch {}
    return "";
  }

  const _ALLOWED_TAGS = new Set([
    "B","STRONG","I","EM","U","S","STRIKE","DEL","BR","P","DIV","SPAN","FONT",
    "UL","OL","LI","H1","H2","H3","H4","H5","H6","TABLE","THEAD","TBODY","TFOOT",
    "TR","TD","TH","SUB","SUP","HR","A",
  ]);
  const _DROP_TAGS = new Set([
    "SCRIPT","STYLE","IFRAME","SVG","MATH","OBJECT","EMBED","TEMPLATE","FORM",
    "INPUT","BUTTON","TEXTAREA","SELECT","OPTION","META","LINK","BASE","NOSCRIPT",
    "TITLE","HEAD","APPLET","FRAME","FRAMESET","AUDIO","VIDEO","SOURCE","TRACK","CANVAS","PORTAL",
  ]);
  const _ALLOWED_CSS = new Set([
    "font-family","font-size","font-weight","font-style","text-decoration","color",
    "background-color","line-height","letter-spacing","text-align","direction",
    "text-shadow","border","border-top","border-right","border-bottom","border-left",
    "border-color","border-style","border-width","border-radius","padding","padding-top",
    "padding-right","padding-bottom","padding-left","margin","margin-top","margin-right",
    "margin-bottom","margin-left","opacity","pointer-events","height","width","min-height",
    "max-width","vertical-align","white-space","word-break","overflow-wrap",
  ]);
  const _UNSAFE_CSS_RE = /(url\s*\(|expression\s*\(|@import|javascript:|vbscript:|data:|behavior\s*:|-moz-binding|[{}\\])/i;

  function applyAllowedCss(el, raw) {
    if (!raw || typeof raw !== "string" || raw.includes("{") || raw.includes("}")) return;
    for (const pair of raw.split(";")) {
      const idx = pair.indexOf(":");
      if (idx < 0) continue;
      const k = pair.slice(0, idx).trim().toLowerCase();
      const v = pair.slice(idx + 1).replace(/[\x00-\x1f\x7f]/g, "").trim();
      if (!k || !v || !_ALLOWED_CSS.has(k) || _UNSAFE_CSS_RE.test(v)) continue;
      if (v.includes('"') && k !== "font-family") continue;
      el.style.setProperty(k, v);
    }
  }

  function sanitizeHtml(raw) {
    if (!raw || typeof raw !== "string") return "";
    const doc = new DOMParser().parseFromString(`<body>${raw}</body>`, "text/html");
    const walk = (node) => {
      for (const child of Array.from(node.childNodes)) {
        if (child.nodeType === 1) {
          const tag = child.tagName.toUpperCase();
          if (_DROP_TAGS.has(tag)) { child.remove(); continue; }
          if (!_ALLOWED_TAGS.has(tag)) {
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
              const tmp = doc.createElement("span");
              applyAllowedCss(tmp, attr.value);
              const cleaned = tmp.getAttribute("style") || "";
              if (cleaned) child.setAttribute("style", cleaned); else child.removeAttribute("style");
              continue;
            }
            if (tag === "A" && k === "href") {
              const u = safeHttpUrl(attr.value);
              if (u) child.setAttribute("href", u); else child.removeAttribute("href");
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

  const stage = document.getElementById("stage");
  const canvas = document.getElementById("canvas");
  const hud = document.getElementById("hud");
  const curtain = document.getElementById("transition-curtain");

  // One-shot enter transition reveal when returning from top-level URL / alert
  let pendingEnterMs = 0;
  let enterRevealed = false;
  const bootEnterType = (params.get("enter_transition") || "none").toLowerCase();
  const bootEnterMs = parseInt(params.get("enter_ms") || "0", 10);
  if (bootEnterType !== "none" && bootEnterMs > 0 && curtain) {
    pendingEnterMs = Math.max(120, Math.min(2500, bootEnterMs));
    curtain.style.transition = "none";
    curtain.style.opacity = "1";
    document.documentElement.classList.add("enter-curtain-active");
    setTimeout(() => revealEnterCurtain(), 2000);
  }

  function revealEnterCurtain() {
    if (enterRevealed || !curtain || pendingEnterMs <= 0) return;
    enterRevealed = true;
    const ms = pendingEnterMs;
    pendingEnterMs = 0;
    curtain.style.transition = "none";
    curtain.style.opacity = "1";
    document.documentElement.classList.remove("enter-curtain-active");
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        curtain.style.transition = `opacity ${ms}ms ease`;
        curtain.style.opacity = "0";
      });
    });
  }

  let activeTimers = new Set();
  let activeIntervals = new Set();
  let widgetCleanups = [];
  let manifestGen = 0;
  let hwCaps = { hw_video: null };
  let lastManifestKey = null;
  let currentMode = null;
  let currentShow = null;
  let loadedUiVersion = null;
  let ws = null;
  let wsConnected = false;
  let wsPingTimer = null;
  let wsLastSeenAt = 0;
  let wsRetryMs = 2000;
  let pollTimer = null;
  let refreshInFlight = null;
  let resumeChecked = false;

  function schedTimeout(fn, ms) {
    const id = setTimeout(() => {
      activeTimers.delete(id);
      fn();
    }, ms);
    activeTimers.add(id);
    return id;
  }

  function schedInterval(fn, ms) {
    const id = setInterval(fn, ms);
    activeIntervals.add(id);
    return id;
  }

  function cancelTimeout(id) {
    if (id !== null && id !== undefined) {
      clearTimeout(id);
      activeTimers.delete(id);
    }
  }

  function cancelInterval(id) {
    if (id !== null && id !== undefined) {
      clearInterval(id);
      activeIntervals.delete(id);
    }
  }

  window.addEventListener("resize", () => applyCanvasScaling(currentShow));

  function clearTimers() {
    activeTimers.forEach(t => clearTimeout(t));
    activeTimers.clear();
    activeIntervals.forEach(i => clearInterval(i));
    activeIntervals.clear();
    widgetCleanups.forEach(fn => { try { fn(); } catch {} });
    widgetCleanups = [];
  }

  function releaseVideos(root) {
    if (!root) return;
    const vids = root.querySelectorAll("video");
    vids.forEach((v) => {
      try {
        v.pause();
        v.removeAttribute("src");
        v.srcObject = null;
        v.load();
        v.remove();
      } catch {}
    });
  }

  function normTransition(t) {
    if (!t || typeof t !== "object") return { type: "fade", duration_ms: 500 };
    const type = String(t.type || "fade").toLowerCase();
    const valid = new Set(["none", "fade", "dip_to_black", "slide_left", "slide_right", "slide_up", "zoom"]);
    const effType = valid.has(type) ? type : "fade";
    const ms = Number(t.duration_ms);
    if (effType === "none" || !Number.isFinite(ms) || ms <= 0) return { type: "none", duration_ms: 0 };
    return { type: effType, duration_ms: Math.max(120, Math.min(5000, Math.round(ms))) };
  }

  function runStageExitTransition(transition) {
    const nt = normTransition(transition);
    if (nt.type === "none" || nt.duration_ms <= 0 || !curtain) return Promise.resolve();
    const half = Math.max(120, Math.round(nt.duration_ms / 2));
    return new Promise((resolve) => {
      if (stage && nt.type === "slide_left") {
        stage.style.transition = `transform ${half}ms ease`;
        stage.style.transform = "translateX(-100%)";
      } else if (stage && nt.type === "slide_right") {
        stage.style.transition = `transform ${half}ms ease`;
        stage.style.transform = "translateX(100%)";
      } else if (stage && nt.type === "slide_up") {
        stage.style.transition = `transform ${half}ms ease`;
        stage.style.transform = "translateY(-100%)";
      } else if (stage && nt.type === "zoom") {
        stage.style.transition = `transform ${half}ms ease`;
        stage.style.transform = "scale(1.08)";
      }
      curtain.getBoundingClientRect();
      curtain.style.transition = `opacity ${half}ms ease`;
      curtain.style.opacity = "1";
      setTimeout(resolve, half + 20);
    });
  }

  async function detectHardwareCaps() {
    if (!isLocalKiosk || isPreview) return;
    try {
      const res = await fetch("/local/capabilities", { cache: "no-store" });
      if (res.ok) {
        const data = await res.json();
        hwCaps = data || { hw_video: null };
      }
    } catch {}
  }

  async function stopHwVideo() {
    if (!hwCaps.hw_video) return;
    try {
      await fetch("/local/hwstop", { method: "POST", headers: localPostHeaders(), body: "{}" });
    } catch {}
  }

  function shuffleArray(arr) {
    const copy = arr.slice();
    for (let i = copy.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [copy[i], copy[j]] = [copy[j], copy[i]];
    }
    return copy;
  }

  function fitObject(fitMode) {
    if (fitMode === "crop" || fitMode === "cover") return "cover";
    if (fitMode === "stretch" || fitMode === "fill") return "fill";
    return "contain";
  }

  function isHttpUrl(u) {
    return typeof u === "string" && (u.startsWith("http://") || u.startsWith("https://"));
  }

  function isStandaloneUrlManifest(manifest) {
    if (!manifest || typeof manifest !== "object") return false;
    const regions = manifest.regions || [];
    if (manifest.mode === "alert") {
      if (manifest.alert && isHttpUrl(manifest.alert.url)) return true;
      return regions.length === 1 && regions[0].kind === "url" && isHttpUrl(regions[0].url);
    }
    if (manifest.mode === "show" && regions.length === 1) {
      const r0 = regions[0] || {};
      if (r0.kind === "url" && isHttpUrl(r0.url)) return true;
      if (r0.kind === "playlist") {
        const items = r0.items || [];
        if (items.length === 1 && items[0] && items[0].type === "url" && isHttpUrl(items[0].url)) return true;
      }
    }
    return false;
  }

  function manifestSignature(m) {
    if (m && m.manifest_version) return String(m.manifest_version);
    return JSON.stringify({
      mode: m.mode,
      alert: m.alert ? { id: m.alert.id, url: m.alert.url, ent: m.alert.enter_transition, ext: m.alert.exit_transition } : null,
      takeover: m.takeover ? { id: m.takeover.id, exp: m.takeover.expires_at } : null,
      show: m.show ? { id: m.show.id, cw: m.show.canvas_width, ch: m.show.canvas_height, bg: m.show.background_color } : null,
      regions: (m.regions || []).map(r => ({
        kind: r.kind, url: r.url, pl: r.playlist_id, tr: r.transition || null,
        wt: r.widget_type || null, wc: r.widget_config || null,
        left: r.left, top: r.top, width: r.width, height: r.height, z: r.zindex,
        op: r.opacity, tp: r.transparent, fit: r.fit, sh: r.shuffle, mu: r.mute,
        css: r.css || "", fonts: r.fonts || [], html: r.html || "",
        items: (r.items || []).map(i => `${i.media_id}:${i.duration}:${i.url}:${i.sha256 || ""}`),
      })),
    });
  }

  function applyCanvasScaling(show) {
    if (show && show.canvas_width && show.canvas_height) {
      const cw = show.canvas_width;
      const ch = show.canvas_height;
      canvas.style.flex = "none";
      canvas.style.width = `${cw}px`;
      canvas.style.height = `${ch}px`;
      canvas.style.minWidth = `${cw}px`;
      canvas.style.minHeight = `${ch}px`;
      const scale = Math.min(window.innerWidth / cw, window.innerHeight / ch);
      canvas.style.transform = `scale(${scale})`;
    } else {
      canvas.style.flex = "";
      canvas.style.width = "100%";
      canvas.style.height = "100%";
      canvas.style.minWidth = "";
      canvas.style.minHeight = "";
      canvas.style.transform = "none";
    }
  }

  function playPlaylistRegion(container, region, allowHwVideo, isFullScreenSinglePlaylist) {
    const items = (region.items || []).slice();
    if (!items.length) {
      revealEnterCurtain();
      return;
    }

    const myGen = manifestGen;
    const transition = normTransition(region.transition);
    const objFit = fitObject(region.fit);

    let order = items.map((_, i) => i);
    if (region.shuffle) order = shuffleArray(order);
    let idx = 0;
    let activeLayer = null;
    let itemTimer = null;
    let startupTimer = null;
    let stallInterval = null;
    let transitionTimer = null;
    let fbTimer = null;
    let outgoingLayer = null;

    function clearItemTimer() {
      cancelTimeout(itemTimer); itemTimer = null;
      cancelTimeout(startupTimer); startupTimer = null;
      cancelInterval(stallInterval); stallInterval = null;
      cancelTimeout(transitionTimer); transitionTimer = null;
      cancelTimeout(fbTimer); fbTimer = null;
      if (outgoingLayer) { destroyLayer(outgoingLayer); outgoingLayer = null; }
    }

    function destroyLayer(layer) {
      if (!layer) return;
      releaseVideos(layer);
      try { layer.remove(); } catch {}
    }

    function makeLayer(zIndex) {
      const layer = document.createElement("div");
      layer.className = "slide-layer";
      layer.style.zIndex = String(zIndex);
      return layer;
    }

    function mountWithTransition(buildFn, isVideo, onReady) {
      const prev = activeLayer;
      const tType = transition.type;
      const tMs = transition.duration_ms;

      // First slide or 'none': swap cleanly with zero overlap
      if (!prev || tType === "none" || tMs <= 0) {
        if (prev) destroyLayer(prev);
        const layer = makeLayer(2);
        container.appendChild(layer);
        activeLayer = layer;
        const vidOrImg = buildFn(layer, isVideo ? () => revealEnterCurtain() : null);
        if (!isVideo) {
          if (vidOrImg && vidOrImg.tagName === "IMG") {
            if (vidOrImg.complete) {
              revealEnterCurtain();
            } else {
              vidOrImg.addEventListener("load", () => revealEnterCurtain(), { once: true });
              vidOrImg.addEventListener("error", () => revealEnterCurtain(), { once: true });
              setTimeout(() => revealEnterCurtain(), 500);
            }
          } else {
            revealEnterCurtain();
          }
        }
        if (onReady) onReady(layer, vidOrImg);
        return;
      }

      // Dip to black: finish outgoing BEFORE mounting incoming (max 1 HW decoder ever)
      if (tType === "dip_to_black") {
        const half = Math.max(120, Math.round(tMs / 2));
        outgoingLayer = prev;
        prev.style.transition = `opacity ${half}ms ease`;
        prev.style.opacity = "0";
        transitionTimer = schedTimeout(() => {
          transitionTimer = null;
          if (myGen !== manifestGen) return;
          destroyLayer(prev);
          if (outgoingLayer === prev) outgoingLayer = null;
          const layer = makeLayer(2);
          layer.style.opacity = "0";
          container.appendChild(layer);
          activeLayer = layer;
          const mediaEl = buildFn(layer);
          requestAnimationFrame(() => {
            layer.getBoundingClientRect();
            layer.style.transition = `opacity ${half}ms ease`;
            layer.style.opacity = "1";
          });
          revealEnterCurtain();
          if (onReady) onReady(layer, mediaEl);
        }, half + 20);
        return;
      }

      // Overlapping transition: mount incoming above outgoing, animate once ready, then release outgoing
      outgoingLayer = prev;
      prev.style.zIndex = "1";
      const layer = makeLayer(2);
      if (tType === "fade") {
        layer.style.opacity = "0";
      } else if (tType === "slide_left") {
        layer.style.transform = "translateX(100%)";
      } else if (tType === "slide_right") {
        layer.style.transform = "translateX(-100%)";
      } else if (tType === "slide_up") {
        layer.style.transform = "translateY(100%)";
      } else if (tType === "zoom") {
        layer.style.opacity = "0";
        layer.style.transform = "scale(1.08)";
      }
      container.appendChild(layer);
      activeLayer = layer;

      let animated = false;
      const runEnter = () => {
        if (animated || myGen !== manifestGen) return;
        animated = true;
        cancelTimeout(fbTimer); fbTimer = null;
        layer.getBoundingClientRect();
        layer.style.transition = `opacity ${tMs}ms ease, transform ${tMs}ms ease`;
        if (tType === "fade") {
          layer.style.opacity = "1";
        } else if (tType === "slide_left" || tType === "slide_right" || tType === "slide_up") {
          layer.style.transform = "translate(0,0)";
          prev.style.transition = `transform ${tMs}ms ease`;
          prev.style.transform = tType === "slide_left" ? "translateX(-100%)" : (tType === "slide_right" ? "translateX(100%)" : "translateY(-100%)");
        } else if (tType === "zoom") {
          layer.style.opacity = "1";
          layer.style.transform = "scale(1)";
        }
        revealEnterCurtain();
        transitionTimer = schedTimeout(() => {
          transitionTimer = null;
          if (myGen !== manifestGen) return;
          destroyLayer(prev);
          if (outgoingLayer === prev) outgoingLayer = null;
        }, tMs + 60);
      };

      const mediaEl = buildFn(layer, runEnter);
      if (!isVideo && mediaEl && mediaEl.tagName === "IMG") {
        if (mediaEl.complete) runEnter();
        else {
          mediaEl.addEventListener("load", runEnter, { once: true });
          mediaEl.addEventListener("error", runEnter, { once: true });
        }
      } else if (!isVideo) {
        requestAnimationFrame(runEnter);
      }
      // Safety fallback so a slow load/decode never freezes the outgoing layer on screen
      fbTimer = schedTimeout(runEnter, isVideo ? 1200 : 400);
      if (onReady) onReady(layer, mediaEl);
    }

    function wireVideoPlayback(vid, item, advanceOnce, onFirstPlay) {
      let startedPlaying = false;
      let lastTime = -1;
      let stallChecks = 0;

      const recover = () => {
        if (myGen !== manifestGen) return;
        destroyLayer(activeLayer);
        activeLayer = null;
        if (items.length > 1) {
          advanceOnce();
        } else {
          clearItemTimer();
          showNext();
        }
      };

      vid.addEventListener("ended", () => {
        if (items.length > 1) {
          advanceOnce();
        } else if (item.duration > 0) {
          clearItemTimer();
          showNext();
        }
      });
      vid.addEventListener("error", () => {
        clearItemTimer();
        itemTimer = schedTimeout(recover, 1500);
      });
      vid.addEventListener("playing", () => {
        if (myGen !== manifestGen) return;
        startedPlaying = true;
        if (onFirstPlay) onFirstPlay();
        if (startupTimer) { cancelTimeout(startupTimer); startupTimer = null; }
        if (item.duration > 0 && !itemTimer) {
          itemTimer = schedTimeout(advanceOnce, item.duration * 1000);
        }
        if (!stallInterval) {
          lastTime = vid.currentTime;
          stallChecks = 0;
          stallInterval = schedInterval(() => {
            if (myGen !== manifestGen) { clearItemTimer(); return; }
            if (vid.ended) return;
            const cur = vid.currentTime;
            if (cur === lastTime) {
              stallChecks++;
              if (stallChecks >= 3) recover();
            } else {
              lastTime = cur;
              stallChecks = 0;
            }
          }, 4000);
        }
      });

      startupTimer = schedTimeout(() => {
        if (myGen !== manifestGen) return;
        if (!startedPlaying && vid.currentTime === 0 && vid.readyState < 2) {
          recover();
        }
      }, 8000);

      const p = vid.play();
      if (p && typeof p.catch === "function") {
        p.catch((err) => {
          if (myGen !== manifestGen) return;
          if (err && err.name === "AbortError") return;
          if (err && err.name === "NotAllowedError" && !vid.muted) {
            vid.muted = true;
            vid.play().catch(() => {});
            return;
          }
          if (vid.paused) {
            clearItemTimer();
            itemTimer = schedTimeout(() => {
              if (myGen === manifestGen && vid.paused) recover();
            }, 3000);
          }
        });
      }
    }

    async function showNext() {
      if (myGen !== manifestGen || !items.length) return;
      clearItemTimer();
      const itemIdx = order[idx % order.length];
      const item = items[itemIdx];
      idx = (idx + 1) % order.length;

      let advanced = false;
      const advanceOnce = () => {
        if (advanced || myGen !== manifestGen) return;
        advanced = true;
        clearItemTimer();
        showNext();
      };

      if (item.type === "url") {
        const safeUrl = safeHttpUrl(item.url);
        if (!safeUrl) {
          if (items.length > 1) itemTimer = schedTimeout(advanceOnce, 1000);
          revealEnterCurtain();
          return;
        }
        const durSec = item.duration > 0 ? item.duration : 15;
        if (isLocalKiosk && !isPreview && isFullScreenSinglePlaylist) {
          await stopHwVideo();
          if (myGen !== manifestGen) return;
          await runStageExitTransition(transition);
          if (myGen !== manifestGen) return;
          try {
            const resp = await fetch("/local/play-url", {
              method: "POST",
              headers: localPostHeaders(),
              body: JSON.stringify({
                url: safeUrl,
                duration: durSec,
                transition,
                resume: { sig: lastManifestKey, order, next_idx: idx },
              }),
            });
            if (myGen !== manifestGen) return;
            if (resp.ok) {
              const data = await resp.json();
              if (data && data.status === "ok") return; // agent.py will navigate back when done
            }
          } catch {}
          if (myGen !== manifestGen) return;
          // Fallback: restore stage and advance so playlist never freezes
          if (stage) { stage.style.transition = "none"; stage.style.transform = "none"; }
          if (curtain) { curtain.style.transition = "none"; curtain.style.opacity = "0"; }
          itemTimer = schedTimeout(advanceOnce, 1500);
          return;
        }

        mountWithTransition((layer) => {
          const iframe = document.createElement("iframe");
          iframe.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms");
          iframe.setAttribute("referrerpolicy", "no-referrer");
          iframe.src = safeUrl;
          iframe.allow = "autoplay; fullscreen";
          layer.appendChild(iframe);
          return iframe;
        }, false);
        if (items.length > 1) {
          itemTimer = schedTimeout(advanceOnce, durSec * 1000);
        }
        return;
      }

      if (item.type === "image") {
        const durSec = item.duration > 0 ? item.duration : 10;
        mountWithTransition((layer) => {
          const img = document.createElement("img");
          img.src = item.url;
          img.style.objectFit = objFit;
          img.addEventListener("error", () => {
            if (myGen !== manifestGen) return;
            if (items.length > 1) {
              clearItemTimer();
              itemTimer = schedTimeout(advanceOnce, 1500);
            } else {
              schedTimeout(() => {
                if (myGen === manifestGen) {
                  const sep = String(item.url).includes("?") ? "&" : "?";
                  img.src = `${item.url}${sep}_r=${Date.now()}`;
                }
              }, 10000);
            }
          }, { once: true });
          layer.appendChild(img);
          return img;
        }, false);
        if (items.length > 1) {
          itemTimer = schedTimeout(advanceOnce, durSec * 1000);
        }
        return;
      }

      if (item.type === "video") {
        if (allowHwVideo && item.local_path) {
          if (activeLayer) { destroyLayer(activeLayer); activeLayer = null; }
          revealEnterCurtain();
          try {
            const resp = await fetch("/local/hwplay", {
              method: "POST",
              headers: localPostHeaders(),
              body: JSON.stringify({
                local_path: item.local_path,
                duration: item.duration > 0 ? item.duration : -1,
                fit: region.fit || "fit",
                mute: Boolean(region.mute),
                loop: items.length === 1 && !(item.duration > 0),
              }),
            });
            if (myGen !== manifestGen) return;
            if (resp.ok) {
              const res = await resp.json();
              if (res.status === "stopped") return;
              if (res.status !== "error") {
                if (items.length > 1) advanceOnce();
                else if (item.duration > 0) showNext();
                return;
              }
            }
          } catch {
            if (myGen !== manifestGen) return;
          }
        }
        if (myGen !== manifestGen) return;
        mountWithTransition((layer, runEnter) => {
          const vid = document.createElement("video");
          vid.preload = "auto";
          vid.src = item.url;
          vid.playsInline = true;
          vid.muted = region.mute !== undefined ? Boolean(region.mute) : true;
          vid.style.objectFit = objFit;
          vid.loop = items.length === 1 && !(item.duration > 0);
          layer.appendChild(vid);
          wireVideoPlayback(vid, item, advanceOnce, runEnter);
          return vid;
        }, true);
      }
    }

    async function start() {
      if (isLocalKiosk && !isPreview && isFullScreenSinglePlaylist && !resumeChecked) {
        resumeChecked = true;
        try {
          const rr = await fetch("/local/resume?consume=1", { cache: "no-store" });
          if (rr.ok) {
            const resume = await rr.json();
            if (
              resume &&
              resume.sig === lastManifestKey &&
              Array.isArray(resume.order) &&
              resume.order.length === items.length &&
              resume.order.every(n => Number.isInteger(n) && n >= 0 && n < items.length)
            ) {
              order = resume.order.slice();
              idx = Number.isInteger(resume.next_idx) ? (resume.next_idx % order.length) : 0;
            }
          }
        } catch {}
      }
      if (myGen !== manifestGen) return;
      showNext();
    }

    start();
  }

  async function renderManifest(manifest, sig) {
    const screenName = manifest.screen ? manifest.screen.name : screenId;
    const label = manifest.mode === "alert"
      ? `ALERT: ${manifest.alert?.headline || ""}`
      : manifest.mode === "takeover"
      ? `TAKEOVER: ${manifest.show?.name || manifest.takeover?.title || ""}`
      : (manifest.show ? manifest.show.name : "IDLE");

    if (isLocalKiosk && !isPreview && isStandaloneUrlManifest(manifest)) {
      hud.textContent = `${screenName} · ${label}`;
      try {
        const resp = await fetch("/local/sync", { method: "POST", headers: localPostHeaders(), body: "{}" });
        if (resp.ok && sig) lastManifestKey = sig;
      } catch {}
      return;
    }

    const myGen = ++manifestGen;
    if (sig) lastManifestKey = sig;
    clearTimers();
    await stopHwVideo();
    if (myGen !== manifestGen) return;
    if (stage) { stage.style.transition = "none"; stage.style.transform = "none"; }
    releaseVideos(canvas);
    canvas.innerHTML = "";
    currentMode = manifest.mode;
    currentShow = manifest.show || null;
    canvas.style.backgroundColor = (currentShow && currentShow.background_color) || "#000000";
    applyCanvasScaling(currentShow);
    hud.textContent = `${screenName} · ${label}`;

    if (!manifest.regions || !manifest.regions.length) {
      const empty = document.createElement("div");
      empty.id = "empty";
      empty.textContent = `No scheduled content for ${screenName}`;
      canvas.appendChild(empty);
      revealEnterCurtain();
      return;
    }

    const usePixels = Boolean(manifest.show && manifest.show.canvas_width && manifest.show.canvas_height);
    const regions = manifest.regions.slice().sort((a, b) => (a.zindex || 0) - (b.zindex || 0));
    const playlistRegions = regions.filter(r => r.kind === "playlist");
    const hasHtmlOverlays = regions.some(r => r.kind === "html" || r.kind === "widget");
    const isFullScreenSinglePlaylist = (manifest.mode === "show" && playlistRegions.length === 1 && regions.length === 1 && !hasHtmlOverlays);
    const allowHwVideo = Boolean(hwCaps.hw_video) && playlistRegions.length === 1 && !hasHtmlOverlays && manifest.mode === "show";

    for (const r of regions) {
      const el = document.createElement("div");
      el.className = "region";
      el.style.zIndex = String(r.zindex || 0);
      if (usePixels && r.width > 0 && r.height > 0) {
        el.style.left = `${r.left}px`;
        el.style.top = `${r.top}px`;
        el.style.width = `${r.width}px`;
        el.style.height = `${r.height}px`;
      } else {
        el.style.inset = "0";
      }
      if (r.transparent) el.style.background = "transparent";
      if (r.opacity !== undefined && r.opacity !== null && Number.isFinite(Number(r.opacity))) {
        el.style.opacity = String(Math.max(0, Math.min(1, Number(r.opacity))));
      }

      if (r.kind === "url") {
        const safeUrl = safeHttpUrl(r.url);
        if (safeUrl) {
          const iframe = document.createElement("iframe");
          iframe.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms");
          iframe.setAttribute("referrerpolicy", "no-referrer");
          iframe.src = safeUrl;
          iframe.allow = "autoplay; fullscreen";
          el.appendChild(iframe);
        }
        revealEnterCurtain();
      } else if (r.kind === "html") {
        el.classList.add("html-region");
        const fontFamily = (r.fonts && r.fonts[0]) ? String(r.fonts[0]).replace(/["\\]/g, "") : "Georgia";
        const isHeader = (r.height || 0) <= 160;
        el.style.fontFamily = `"${fontFamily}", Georgia, serif`;
        el.style.fontSize = isHeader ? "72px" : "44px";
        el.style.fontWeight = isHeader ? "700" : "400";
        el.style.textAlign = "center";
        el.style.color = "#fff";
        el.style.textShadow = "0 2px 10px rgba(0,0,0,0.65)";
        const inner = document.createElement("div");
        inner.style.cssText = "width:100%;height:100%;box-sizing:border-box;";
        if (r.css) applyAllowedCss(inner, r.css);
        inner.innerHTML = sanitizeHtml(r.html || "");
        el.appendChild(inner);
      } else if (r.kind === "widget") {
        el.classList.add("widget-region");
        el.style.display = "block";
        if (window.OnDeckWidgets && typeof window.OnDeckWidgets.renderWidget === "function") {
          const cleanup = window.OnDeckWidgets.renderWidget(el, r, { isLocalKiosk });
          if (typeof cleanup === "function") widgetCleanups.push(cleanup);
        }
      } else if (r.kind === "playlist") {
        playPlaylistRegion(el, r, allowHwVideo, isFullScreenSinglePlaylist);
      }
      canvas.appendChild(el);
    }
    if (!playlistRegions.length) revealEnterCurtain();
  }

  function refreshManifest() {
    if (refreshInFlight) return refreshInFlight;
    refreshInFlight = (async () => {
      try {
        const url = atParam ? `${manifestUrl}?at=${encodeURIComponent(atParam)}` : manifestUrl;
        const res = await fetch(url, { cache: "no-store" });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const manifest = await res.json();
        if (!isPreview && manifest.player_ui_version) {
          if (loadedUiVersion === null) {
            loadedUiVersion = manifest.player_ui_version;
          } else if (manifest.player_ui_version !== loadedUiVersion) {
            await stopHwVideo();
            window.location.reload();
            return;
          }
        }
        const key = manifestSignature(manifest);
        if (key !== lastManifestKey) {
          await renderManifest(manifest, key);
        }
        if (pollTimer) clearTimeout(pollTimer);
        if (!wsConnected && !atParam) {
          pollTimer = setTimeout(() => {
            if (isLocalKiosk && !isPreview) {
              fetch("/local/sync", { method: "POST", headers: localPostHeaders(), body: "{}" }).catch(() => {}).finally(() => refreshManifest());
            } else {
              refreshManifest();
            }
          }, 12000);
        } else {
          pollTimer = setTimeout(refreshManifest, (manifest.poll_interval_sec || 30) * 1000);
        }
      } catch (err) {
        hud.textContent = `offline/retry: ${err.message}`;
        if (pollTimer) clearTimeout(pollTimer);
        pollTimer = setTimeout(refreshManifest, 10000);
      } finally {
        refreshInFlight = null;
      }
    })();
    return refreshInFlight;
  }

  function resolveWsUrl() {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const qs = (isPreview && !isLocalKiosk) ? "?preview=1" : "";
    const fallback = `${proto}//${window.location.host}/ws/player/${encodeURIComponent(screenId)}${qs}`;
    if (!isLocalKiosk) return fallback;
    const raw = params.get("ws_url");
    if (!raw) return fallback;
    try {
      const u = new URL(raw);
      if (u.protocol === "ws:" || u.protocol === "wss:") return u.href;
    } catch {}
    return fallback;
  }

  function connectWS() {
    if (atParam) return;
    const wsBase = resolveWsUrl();
    try {
      const subprotocols = (!isPreview && wsToken) ? ["ondeck.v1", "ondeck-token." + wsToken] : undefined;
      ws = subprotocols ? new WebSocket(wsBase, subprotocols) : new WebSocket(wsBase);
      ws.onopen = () => {
        wsConnected = true;
        wsRetryMs = 2000;
        wsLastSeenAt = Date.now();
        if (wsPingTimer) clearInterval(wsPingTimer);
        wsPingTimer = setInterval(() => {
          if (!ws || ws.readyState !== WebSocket.OPEN) {
            clearInterval(wsPingTimer);
            wsPingTimer = null;
            return;
          }
          if (Date.now() - wsLastSeenAt > 45000) {
            try { ws.close(); } catch {}
            return;
          }
          try { ws.send(JSON.stringify({ type: "ping" })); } catch {}
        }, 20000);
        if (isLocalKiosk && !isPreview) {
          fetch("/local/sync", { method: "POST", headers: localPostHeaders(), body: "{}" }).catch(() => {}).finally(() => refreshManifest());
        } else {
          refreshManifest();
        }
      };
      ws.onmessage = (ev) => {
        wsLastSeenAt = Date.now();
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === "refresh" || msg.type === "alert") {
            if (isLocalKiosk && !isPreview) {
              fetch("/local/sync", { method: "POST", headers: localPostHeaders(), body: "{}" }).catch(() => {}).finally(() => refreshManifest());
            } else {
              refreshManifest();
            }
          }
        } catch {}
      };
      ws.onclose = () => {
        wsConnected = false;
        if (wsPingTimer) { clearInterval(wsPingTimer); wsPingTimer = null; }
        const wait = wsRetryMs;
        wsRetryMs = Math.min(15000, wsRetryMs * 2);
        setTimeout(connectWS, wait);
      };
      ws.onerror = () => { try { ws.close(); } catch {} };
    } catch {
      wsConnected = false;
      if (wsPingTimer) { clearInterval(wsPingTimer); wsPingTimer = null; }
      const wait = wsRetryMs;
      wsRetryMs = Math.min(15000, wsRetryMs * 2);
      setTimeout(connectWS, wait);
    }
  }

  detectHardwareCaps().finally(() => {
    refreshManifest();
    connectWS();
  });
})();

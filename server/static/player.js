(() => {
  const pathParts = window.location.pathname.split("/").filter(Boolean);
  const params = new URLSearchParams(window.location.search);
  const screenId = params.get("screen_id") || pathParts[pathParts.length - 1] || "default";
  const manifestUrl = params.get("manifest_url") || `/api/player/${encodeURIComponent(screenId)}/manifest`;
  const atParam = params.get("at");
  const isLocalKiosk = window.location.hostname === "127.0.0.1" || window.location.hostname === "localhost";
  const isPreview = params.get("preview") === "1" || (!isLocalKiosk && pathParts[0] === "player");

  if (isPreview) document.body.classList.add("preview-mode");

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

  let activeTimers = [];
  let activeIntervals = [];
  let manifestGen = 0;
  let hwCaps = { hw_video: null };
  let lastManifestKey = null;
  let currentMode = null;
  let currentShow = null;
  let loadedUiVersion = null;
  let ws = null;
  let pollTimer = null;
  let resumeChecked = false;

  window.addEventListener("resize", () => applyCanvasScaling(currentShow));

  function clearTimers() {
    activeTimers.forEach(t => clearTimeout(t));
    activeTimers = [];
    activeIntervals.forEach(i => clearInterval(i));
    activeIntervals = [];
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
      await fetch("/local/hwstop", { method: "POST" });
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
    return JSON.stringify({
      mode: m.mode,
      alert: m.alert ? { id: m.alert.id, url: m.alert.url } : null,
      show: m.show ? m.show.id : null,
      regions: (m.regions || []).map(r => ({
        kind: r.kind,
        url: r.url,
        pl: r.playlist_id,
        tr: r.transition || null,
        items: (r.items || []).map(i => `${i.media_id}:${i.duration}:${i.url}`),
        html_len: r.html ? r.html.length : 0,
      })),
    });
  }

  function applyCanvasScaling(show) {
    if (show && show.canvas_width && show.canvas_height) {
      const cw = show.canvas_width;
      const ch = show.canvas_height;
      canvas.style.width = `${cw}px`;
      canvas.style.height = `${ch}px`;
      const scale = Math.min(window.innerWidth / cw, window.innerHeight / ch);
      canvas.style.transform = `scale(${scale})`;
    } else {
      canvas.style.width = "100%";
      canvas.style.height = "100%";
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

    function clearItemTimer() {
      if (itemTimer) { clearTimeout(itemTimer); itemTimer = null; }
      if (startupTimer) { clearTimeout(startupTimer); startupTimer = null; }
      if (stallInterval) { clearInterval(stallInterval); stallInterval = null; }
      if (transitionTimer) { clearTimeout(transitionTimer); transitionTimer = null; }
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
        prev.style.transition = `opacity ${half}ms ease`;
        prev.style.opacity = "0";
        transitionTimer = setTimeout(() => {
          transitionTimer = null;
          if (myGen !== manifestGen) return;
          destroyLayer(prev);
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
        activeTimers.push(transitionTimer);
        return;
      }

      // Overlapping transition: mount incoming above outgoing, animate once ready, then release outgoing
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
        transitionTimer = setTimeout(() => {
          transitionTimer = null;
          if (myGen !== manifestGen) return;
          destroyLayer(prev);
        }, tMs + 60);
        activeTimers.push(transitionTimer);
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
      const fbTimer = setTimeout(runEnter, isVideo ? 1200 : 400);
      activeTimers.push(fbTimer);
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
        if (items.length > 1) advanceOnce();
      });
      vid.addEventListener("error", () => {
        clearItemTimer();
        itemTimer = setTimeout(recover, 1500);
        activeTimers.push(itemTimer);
      });
      vid.addEventListener("playing", () => {
        if (myGen !== manifestGen) return;
        startedPlaying = true;
        if (onFirstPlay) onFirstPlay();
        if (startupTimer) { clearTimeout(startupTimer); startupTimer = null; }
        if (item.duration > 0 && items.length > 1 && !itemTimer) {
          itemTimer = setTimeout(advanceOnce, item.duration * 1000);
          activeTimers.push(itemTimer);
        }
        if (!stallInterval) {
          lastTime = vid.currentTime;
          stallChecks = 0;
          stallInterval = setInterval(() => {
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
          activeIntervals.push(stallInterval);
        }
      });

      startupTimer = setTimeout(() => {
        if (myGen !== manifestGen) return;
        if (!startedPlaying && vid.currentTime === 0 && vid.readyState < 2) {
          recover();
        }
      }, 8000);
      activeTimers.push(startupTimer);

      const p = vid.play();
      if (p && typeof p.catch === "function") {
        p.catch((err) => {
          if (myGen !== manifestGen) return;
          if (err && err.name === "AbortError") return;
          if (vid.paused) {
            clearItemTimer();
            itemTimer = setTimeout(() => {
              if (myGen === manifestGen && vid.paused) recover();
            }, 3000);
            activeTimers.push(itemTimer);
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
        const durSec = item.duration > 0 ? item.duration : 15;
        if (isLocalKiosk && !isPreview && isFullScreenSinglePlaylist) {
          await stopHwVideo();
          await runStageExitTransition(transition);
          try {
            const resp = await fetch("/local/play-url", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                url: item.url,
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
          // Fallback: restore stage and advance so playlist never freezes
          if (stage) { stage.style.transition = "none"; stage.style.transform = "none"; }
          if (curtain) { curtain.style.transition = "none"; curtain.style.opacity = "0"; }
          itemTimer = setTimeout(advanceOnce, 1500);
          activeTimers.push(itemTimer);
          return;
        }

        mountWithTransition((layer) => {
          const iframe = document.createElement("iframe");
          iframe.src = item.url;
          iframe.allow = "autoplay; fullscreen";
          layer.appendChild(iframe);
          return iframe;
        }, false);
        if (items.length > 1) {
          itemTimer = setTimeout(advanceOnce, durSec * 1000);
          activeTimers.push(itemTimer);
        }
        return;
      }

      if (item.type === "image") {
        const durSec = item.duration > 0 ? item.duration : 10;
        mountWithTransition((layer) => {
          const img = document.createElement("img");
          img.src = item.url;
          img.style.objectFit = objFit;
          layer.appendChild(img);
          return img;
        }, false);
        if (items.length > 1) {
          itemTimer = setTimeout(advanceOnce, durSec * 1000);
          activeTimers.push(itemTimer);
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
              headers: { "Content-Type": "application/json" },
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
          vid.muted = true; // Autoplay-safe in Chromium kiosk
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

  async function renderManifest(manifest) {
    const screenName = manifest.screen ? manifest.screen.name : screenId;
    const label = manifest.mode === "alert"
      ? `ALERT: ${manifest.alert?.headline || ""}`
      : (manifest.show ? manifest.show.name : "IDLE");

    if (isLocalKiosk && !isPreview && isStandaloneUrlManifest(manifest)) {
      hud.textContent = `${screenName} · ${label}`;
      fetch("/local/sync", { method: "POST" }).catch(() => {});
      return;
    }

    manifestGen++;
    clearTimers();
    await stopHwVideo();
    if (stage) { stage.style.transition = "none"; stage.style.transform = "none"; }
    releaseVideos(canvas);
    canvas.innerHTML = "";
    currentMode = manifest.mode;
    currentShow = manifest.show || null;
    canvas.style.backgroundColor = (currentShow && currentShow.background_color) || "#000000";
    applyCanvasScaling(currentShow);
    hud.textContent = `${screenName} · ${label}`;

    if (!manifest.regions || !manifest.regions.length) {
      canvas.innerHTML = `<div id="empty">No scheduled content for ${screenName}</div>`;
      revealEnterCurtain();
      return;
    }

    const usePixels = Boolean(manifest.show && manifest.show.canvas_width && manifest.show.canvas_height);
    const regions = manifest.regions.slice().sort((a, b) => (a.zindex || 0) - (b.zindex || 0));
    const playlistRegions = regions.filter(r => r.kind === "playlist");
    const hasHtmlOverlays = regions.some(r => r.kind === "html");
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
        const iframe = document.createElement("iframe");
        iframe.src = r.url;
        iframe.allow = "autoplay; fullscreen";
        el.appendChild(iframe);
        revealEnterCurtain();
      } else if (r.kind === "html") {
        el.classList.add("html-region");
        const fontFamily = (r.fonts && r.fonts[0]) ? r.fonts[0] : "Georgia";
        const isHeader = (r.height || 0) <= 160;
        // Fallback defaults on outer wrapper; inline declarations in r.css override cleanly on inner
        el.style.fontFamily = `"${fontFamily}", Georgia, serif`;
        el.style.fontSize = isHeader ? "72px" : "44px";
        el.style.fontWeight = isHeader ? "700" : "400";
        el.style.textAlign = "center";
        el.style.color = "#fff";
        el.style.textShadow = "0 2px 10px rgba(0,0,0,0.65)";
        const inner = document.createElement("div");
        inner.style.cssText = "width:100%;height:100%;box-sizing:border-box;";
        if (r.css) {
          if (r.css.includes("{")) {
            const styleTag = document.createElement("style");
            styleTag.textContent = r.css;
            el.appendChild(styleTag);
          } else {
            inner.style.cssText = `width:100%;height:100%;box-sizing:border-box;${r.css}`;
          }
        }
        inner.innerHTML = r.html || "";
        el.appendChild(inner);
      } else if (r.kind === "playlist") {
        playPlaylistRegion(el, r, allowHwVideo, isFullScreenSinglePlaylist);
      }
      canvas.appendChild(el);
    }
  }

  async function refreshManifest() {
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
        lastManifestKey = key;
        renderManifest(manifest);
      }
      if (pollTimer) clearTimeout(pollTimer);
      pollTimer = setTimeout(refreshManifest, (manifest.poll_interval_sec || 30) * 1000);
    } catch (err) {
      hud.textContent = `offline/retry: ${err.message}`;
      if (pollTimer) clearTimeout(pollTimer);
      pollTimer = setTimeout(refreshManifest, 10000);
    }
  }

  function connectWS() {
    if (atParam) return;
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsBase = params.get("ws_url") || `${proto}//${window.location.host}/ws/player/${encodeURIComponent(screenId)}`;
    try {
      ws = new WebSocket(wsBase);
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === "refresh" || msg.type === "alert") {
            if (isLocalKiosk && !isPreview) {
              fetch("/local/sync", { method: "POST" }).catch(() => {}).finally(() => refreshManifest());
            } else {
              refreshManifest();
            }
          }
        } catch {}
      };
      ws.onclose = () => { setTimeout(connectWS, 5000); };
      ws.onerror = () => { try { ws.close(); } catch {} };
    } catch {
      setTimeout(connectWS, 5000);
    }
  }

  detectHardwareCaps().finally(() => {
    refreshManifest();
    connectWS();
  });
})();

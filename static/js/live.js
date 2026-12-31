/* AeroSense — Live Monitoring: Simulated Drone Feed (Recorded Aerial Loop) + Browser Webcam + Drone Stream URL */
(function () {
  const liveVideo = document.getElementById("liveVideo");
  const liveStreamImg = document.getElementById("liveStreamImg");
  const liveOverlay = document.getElementById("liveOverlay");
  const livePlaceholder = document.getElementById("livePlaceholder");
  if (!liveVideo || !liveOverlay) return;

  const srcAerialTab = document.getElementById("srcAerialTab");
  const srcWebcamTab = document.getElementById("srcWebcamTab");
  const srcStreamTab = document.getElementById("srcStreamTab");
  const aerialSelectBar = document.getElementById("aerialSelectBar");
  const aerialClipSelect = document.getElementById("aerialClipSelect");
  const aerialCustomFile = document.getElementById("aerialCustomFile");
  const streamUrlBar = document.getElementById("streamUrlBar");
  const streamUrlInput = document.getElementById("streamUrlInput");
  const streamConnectBtn = document.getElementById("streamConnectBtn");
  const streamInlineMsg = document.getElementById("streamInlineMsg");
  const liveFeedTitle = document.getElementById("liveFeedTitle");
  const liveSimBadge = document.getElementById("liveSimBadge");
  const simHudChip = document.getElementById("simHudChip");

  const liveStartBtn = document.getElementById("liveStartBtn");
  const livePauseBtn = document.getElementById("livePauseBtn");
  const liveResumeBtn = document.getElementById("liveResumeBtn");
  const liveStopBtn = document.getElementById("liveStopBtn");
  const liveCalibrateBtn = document.getElementById("liveCalibrateBtn");
  const liveBeepToggleBtn = document.getElementById("liveBeepToggleBtn");
  const liveTestBeepBtn = document.getElementById("liveTestBeepBtn");

  const liveStatusDot = document.getElementById("liveStatusDot");
  const liveStatusText = document.getElementById("liveStatusText");
  const livePendingChip = document.getElementById("livePendingChip");
  const livePerfText = document.getElementById("livePerfText");

  const liveCameraSelect = document.getElementById("liveCameraSelect");
  const liveFocalInput = document.getElementById("liveFocalInput");
  const liveResetFocalBtn = document.getElementById("liveResetFocalBtn");
  const liveAlertSlider = document.getElementById("liveAlertSlider");
  const liveAlertInput = document.getElementById("liveAlertInput");
  const liveAlertTag = document.getElementById("liveAlertTag");
  const liveCalibFormula = document.getElementById("liveCalibFormula");
  const liveCalibStatus = document.getElementById("liveCalibStatus");
  const liveErrorBox = document.getElementById("liveErrorBox");

  const liveAlertBanner = document.getElementById("liveAlertBanner");
  const liveAlertTitle = document.getElementById("liveAlertTitle");
  const liveAlertDesc = document.getElementById("liveAlertDesc");

  const liveSumCount = document.getElementById("liveSumCount");
  const liveSumNearest = document.getElementById("liveSumNearest");
  const liveSumFps = document.getElementById("liveSumFps");
  const liveSumAlerts = document.getElementById("liveSumAlerts");
  const liveSumLimitNote = document.getElementById("liveSumLimitNote");
  const liveDistViz = document.getElementById("liveDistViz");
  const liveTableBody = document.getElementById("liveTableBody");
  const liveEmptyState = document.getElementById("liveEmptyState");

  const liveRadarCanvas = document.getElementById("liveRadarCanvas");
  const liveRadarStatus = document.getElementById("liveRadarStatus");
  const liveRadarAngle = document.getElementById("liveRadarAngle");
  const liveRadarDist = document.getElementById("liveRadarDist");

  const captureCanvas = document.createElement("canvas");
  let activeSource = "aerial"; // aerial | webcam | stream
  let customBlobUrl = null;
  let streamObj = null;
  let running = false;
  let paused = false;
  let inFlight = false;
  let loopTimer = null;
  let sessionId = null;
  let lastBeepMs = 0;
  let beepEnabled = window.AeroSenseSettings?.beep_enabled !== false;
  let frameTimestamps = [];
  let latestDets = [];
  let latestSrcW = 640;
  let latestSrcH = 360;
  let radarSweep = 30;
  let radarDir = 1;

  function escapeHtml(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }
  function fmtDist(meters, opts) {
    return window.AeroSenseFormatDist ? window.AeroSenseFormatDist(meters, opts) : `approx. ${Number(meters).toFixed(2)} m`;
  }
  function playBeep(force = false, urgent = false) {
    if (!force && !beepEnabled) return;
    window.AeroSensePlayBeep?.(force, urgent);
  }
  function showError(msg) {
    liveErrorBox.textContent = msg;
    liveErrorBox.classList.remove("hidden");
    if (streamInlineMsg && activeSource === "stream") {
      streamInlineMsg.textContent = msg;
      streamInlineMsg.classList.add("is-error");
      streamInlineMsg.classList.remove("hidden");
    }
  }
  function clearError() {
    liveErrorBox.textContent = "";
    liveErrorBox.classList.add("hidden");
    if (streamInlineMsg) streamInlineMsg.classList.add("hidden");
  }
  function showCalibStatus(msg, isError = false) {
    liveCalibStatus.textContent = msg;
    liveCalibStatus.classList.toggle("is-error", isError);
    liveCalibStatus.classList.remove("hidden");
  }

  function syncAlertLimit(val) {
    const v = Math.max(0.1, Math.min(25.0, Number(val) || 5.0)).toFixed(2);
    liveAlertSlider.value = v;
    liveAlertInput.value = v;
    liveAlertTag.innerHTML = `&le; ${v} m`;
    liveSumLimitNote.innerHTML = `Limit: &le; ${v} m`;
  }
  liveAlertSlider.addEventListener("input", () => syncAlertLimit(liveAlertSlider.value));
  liveAlertInput.addEventListener("change", () => syncAlertLimit(liveAlertInput.value));

  liveResetFocalBtn.addEventListener("click", () => {
    const defF = Number(window.AeroSenseSettings?.focal_length_px) || 800;
    liveFocalInput.value = String(defF);
    liveCalibFormula.textContent = `Default ${defF} px`;
    liveCalibStatus.classList.add("hidden");
  });

  liveBeepToggleBtn.textContent = beepEnabled ? "Beep: On" : "Beep: Off";
  liveBeepToggleBtn.setAttribute("aria-pressed", String(beepEnabled));
  liveBeepToggleBtn.addEventListener("click", () => {
    window.AeroSenseUnlockAudio?.();
    beepEnabled = !beepEnabled;
    liveBeepToggleBtn.textContent = beepEnabled ? "Beep: On" : "Beep: Off";
    liveBeepToggleBtn.setAttribute("aria-pressed", String(beepEnabled));
  });
  liveTestBeepBtn.addEventListener("click", () => playBeep(true, true));

  function makeSessionId() {
    return `live_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
  }

  async function populateCameras() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return;
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      const cams = devices.filter((d) => d.kind === "videoinput");
      const current = liveCameraSelect.value;
      liveCameraSelect.innerHTML = "";
      if (cams.length === 0) {
        liveCameraSelect.innerHTML = '<option value="">No cameras detected</option>';
        return;
      }
      cams.forEach((cam, idx) => {
        const opt = document.createElement("option");
        opt.value = cam.deviceId;
        opt.textContent = cam.label || `Camera ${idx + 1}`;
        liveCameraSelect.appendChild(opt);
      });
      if (current) liveCameraSelect.value = current;
      else {
        const pref = window.AeroSenseSettings?.preferred_camera_id || "";
        if (pref && [...liveCameraSelect.options].some((o) => o.value === pref)) liveCameraSelect.value = pref;
      }
    } catch (_) {}
  }

  /* ---------- Live 180° Tactical Radar ---------- */
  function drawLiveRadar() {
    if (!liveRadarCanvas) return;
    const ctx = liveRadarCanvas.getContext("2d");
    const rect = liveRadarCanvas.getBoundingClientRect();
    const w = Math.max(260, Math.round(rect.width || 440));
    const h = Math.max(190, Math.round(rect.height || 228));
    if (liveRadarCanvas.width !== w || liveRadarCanvas.height !== h) {
      liveRadarCanvas.width = w;
      liveRadarCanvas.height = h;
    }
    const cx = w / 2;
    const cy = h - 18;
    const maxR = Math.min(w * 0.45, h - 34);
    const alertLim = Math.max(0.5, Number(liveAlertInput.value) || 5.0);
    // Auto-scale radar range so high-altitude highway cars (50-200 m) plot cleanly across the arc!
    const validDists = latestDets.filter((d) => d.distance_m != null).map((d) => Number(d.distance_m));
    const farthest = validDists.length ? Math.max(...validDists) : 0;
    const maxD = Math.max(15, alertLim * 3.0, farthest > 0 ? Math.ceil((farthest * 1.15) / 10) * 10 : 15);

    ctx.fillStyle = "#070d16";
    ctx.fillRect(0, 0, w, h);

    const dToR = (m) => Math.max(8, Math.min(maxR, (m / maxD) * maxR));
    [{ m: alertLim, c: "rgba(239,68,68,0.6)" }, { m: alertLim * 2, c: "rgba(245,158,11,0.45)" }, { m: maxD, c: "rgba(16,185,129,0.45)" }].forEach((ring) => {
      const r = dToR(ring.m);
      ctx.beginPath();
      ctx.arc(cx, cy, r, Math.PI, 0, false);
      ctx.strokeStyle = ring.c;
      ctx.lineWidth = 1.2;
      ctx.stroke();
      ctx.font = '600 9px "JetBrains Mono", monospace';
      ctx.fillStyle = "rgba(148,255,180,0.75)";
      ctx.fillText(`${ring.m.toFixed(ring.m < 10 ? 1 : 0)}m`, cx + r - 24, cy - 4);
    });

    ctx.strokeStyle = "rgba(34,197,94,0.22)";
    ctx.lineWidth = 1;
    [30, 60, 90, 120, 150].forEach((deg) => {
      const rad = (deg * Math.PI) / 180;
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(cx + Math.cos(rad) * maxR, cy - Math.sin(rad) * maxR);
      ctx.stroke();
    });

    const sw = (radarSweep * Math.PI) / 180;
    const grad = ctx.createRadialGradient(cx, cy, 4, cx, cy, maxR);
    grad.addColorStop(0, "rgba(34,197,94,0.34)");
    grad.addColorStop(1, "rgba(34,197,94,0.03)");
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.arc(cx, cy, maxR, -sw - 0.2, -sw, false);
    ctx.closePath();
    ctx.fillStyle = grad;
    ctx.fill();

    let nearest = null;
    latestDets.forEach((d) => {
      const cxNorm = ((d.box[0] + d.box[2]) / 2) / Math.max(1, latestSrcW);
      const angDeg = 150 - cxNorm * 120;
      const angRad = (angDeg * Math.PI) / 180;
      const distVal = d.distance_m != null ? Number(d.distance_m) : maxD * 0.9;
      const r = dToR(distVal);
      const bx = cx + Math.cos(angRad) * r;
      const by = cy - Math.sin(angRad) * r;
      const col = d.zone_hex || "#10b981";
      if (d.distance_m != null && (!nearest || distVal < nearest.distance_m)) {
        nearest = { label: d.label, angle: angDeg, distance_m: distVal, is_alert: d.is_alert };
      }
      ctx.beginPath();
      ctx.arc(bx, by, d.is_alert ? 6 : 4.5, 0, Math.PI * 2);
      ctx.fillStyle = col;
      ctx.fill();
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 1;
      ctx.stroke();
    });

    if (nearest) {
      liveRadarStatus.textContent = nearest.is_alert ? `ALERT: ${nearest.label}` : `Target: ${nearest.label}`;
      liveRadarStatus.style.color = nearest.is_alert ? "#f87171" : "#4ade80";
      liveRadarAngle.textContent = `Angle: ${Math.round(nearest.angle)}°`;
      liveRadarDist.textContent = `Dist: ${fmtDist(nearest.distance_m, { prefix: "approx. ", decimals: 1 })}`;
    } else {
      liveRadarStatus.textContent = running ? "Scanning..." : "Standby";
      liveRadarStatus.style.color = "#4ade80";
      liveRadarAngle.textContent = "Angle: —";
      liveRadarDist.textContent = "Distance: —";
    }

    radarSweep += radarDir * 1.25;
    if (radarSweep >= 150) { radarSweep = 150; radarDir = -1; }
    if (radarSweep <= 30) { radarSweep = 30; radarDir = 1; }
    requestAnimationFrame(drawLiveRadar);
  }
  drawLiveRadar();

  /* ---------- Bounding Box Overlay ---------- */
  function clearOverlay() {
    const ctx = liveOverlay.getContext("2d");
    if (ctx) ctx.clearRect(0, 0, liveOverlay.width, liveOverlay.height);
  }

  function drawOverlay(detections, srcW, srcH, mirrorX) {
    const rect = liveOverlay.getBoundingClientRect();
    const cw = Math.max(1, Math.round(rect.width));
    const ch = Math.max(1, Math.round(rect.height));
    if (liveOverlay.width !== cw || liveOverlay.height !== ch) {
      liveOverlay.width = cw;
      liveOverlay.height = ch;
    }
    const ctx = liveOverlay.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, cw, ch);
    if (!srcW || !srcH || !Array.isArray(detections) || !detections.length) return;

    const scale = Math.min(cw / srcW, ch / srcH);
    const drawW = srcW * scale;
    const drawH = srcH * scale;
    const offsetX = (cw - drawW) / 2;
    const offsetY = (ch - drawH) / 2;
    ctx.font = '600 12px "JetBrains Mono", ui-monospace, monospace';
    ctx.textBaseline = "top";

    const sorted = [...detections].sort((a, b) => (b.box[2] - b.box[0]) * (b.box[3] - b.box[1]) - (a.box[2] - a.box[0]) * (a.box[3] - a.box[1]));
    sorted.forEach((det) => {
      const [bx1, by1, bx2, by2] = det.box;
      const x1 = mirrorX ? offsetX + (srcW - bx2) * scale : offsetX + bx1 * scale;
      const x2 = mirrorX ? offsetX + (srcW - bx1) * scale : offsetX + bx2 * scale;
      const y1 = offsetY + by1 * scale;
      const y2 = offsetY + by2 * scale;
      const bw = Math.max(2, x2 - x1);
      const bh = Math.max(2, y2 - y1);

      const color = det.zone_hex || "#94a3b8";
      ctx.strokeStyle = color;
      ctx.lineWidth = det.is_alert ? 3 : 2;
      ctx.strokeRect(x1, y1, bw, bh);

      const txt = `#${det.track_id} ${det.label} ${Math.round(det.confidence * 100)}% | ${det.status_text}`;
      const padX = 7;
      const badgeW = ctx.measureText(txt).width + padX * 2;
      const badgeH = 22;
      const tagX = Math.max(offsetX, Math.min(x1, offsetX + drawW - badgeW));
      let tagY = det.class === "face" && y2 + badgeH + 2 <= offsetY + drawH ? y2 + 2 : y1 - badgeH - 2;
      if (tagY < offsetY) tagY = Math.min(y1 + 2, offsetY + drawH - badgeH);

      ctx.fillStyle = det.is_alert ? color : "#0b1429";
      ctx.fillRect(tagX, tagY, badgeW, badgeH);
      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.strokeRect(tagX, tagY, badgeW, badgeH);
      ctx.fillStyle = "#ffffff";
      ctx.fillText(txt, tagX + padX, tagY + 5);
    });
  }

  function renderDistViz(detections) {
    if (!detections.length) {
      liveDistViz.innerHTML = '<div class="empty-state">No reliable live detections yet.</div>';
      return;
    }
    liveDistViz.innerHTML = "";
    const { veryCloseMaxM, mediumMaxM } = window.AeroSenseZoneLimits ? window.AeroSenseZoneLimits() : { veryCloseMaxM: 5, mediumMaxM: 15 };
    detections.slice(0, 8).forEach((d) => {
      const row = document.createElement("div");
      row.className = "dv-item";
      let pct = 0;
      let color = "#94a3b8";
      let val = d.status_text;
      if (d.distance_m != null) {
        const dist = Number(d.distance_m);
        if (dist <= veryCloseMaxM) pct = (dist / Math.max(0.5, veryCloseMaxM)) * 20;
        else if (dist <= mediumMaxM) pct = 20 + ((dist - veryCloseMaxM) / Math.max(0.5, mediumMaxM - veryCloseMaxM)) * 40;
        else pct = Math.min(98, 60 + ((dist - mediumMaxM) / 10) * 40);
        color = d.zone_hex || "#10b981";
        val = fmtDist(dist);
      }
      const marker = d.distance_m != null ? `<span class="dv-marker" style="left:${pct.toFixed(1)}%; background:${color}; color:${color};"></span>` : "";
      row.innerHTML = `
        <div class="dv-name">${escapeHtml(d.label)} <small>#${escapeHtml(d.track_id)}</small></div>
        <div class="dv-track">${marker}</div>
        <div class="dv-val" style="color:${color};">${escapeHtml(val)}</div>
      `;
      liveDistViz.appendChild(row);
    });
  }

  function renderResults(data, mirrorX) {
    const dets = Array.isArray(data.detections) ? data.detections : [];
    const s = data.summary || {};
    const m = data.meta || {};
    latestDets = dets;
    latestSrcW = data.frame_width || 640;
    latestSrcH = data.frame_height || 360;

    if (data.frame_data_url) {
      liveStreamImg.src = data.frame_data_url;
      liveStreamImg.classList.remove("hidden");
      liveVideo.classList.add("hidden");
    }

    drawOverlay(dets, data.frame_width, data.frame_height, mirrorX);

    const now = performance.now();
    frameTimestamps.push(now);
    frameTimestamps = frameTimestamps.filter((t) => now - t < 5000);
    const fps = frameTimestamps.length > 1 ? ((frameTimestamps.length - 1) / ((now - frameTimestamps[0]) / 1000)).toFixed(1) : "—";
    liveSumFps.textContent = fps;
    livePerfText.textContent = `FPS: ${fps} · Latency: ${m.latency_ms ?? "—"} ms`;

    const pendingLabels = Array.isArray(data.pending_labels) ? data.pending_labels : [];
    if (pendingLabels.length > 0) {
      livePendingChip.textContent = `Detecting: ${pendingLabels.join(", ")}...`;
      livePendingChip.classList.remove("hidden");
    } else {
      livePendingChip.classList.add("hidden");
    }

    liveSumCount.textContent = String(s.confirmed_count ?? 0);
    liveSumNearest.textContent = s.nearest_distance_m != null ? fmtDist(s.nearest_distance_m) : "—";

    const alertCnt = Number(s.alert_count || 0);
    liveSumAlerts.textContent = String(alertCnt);
    liveSumAlerts.classList.toggle("is-alert", alertCnt > 0);
    if (alertCnt > 0) {
      const first = dets.find((d) => d.is_alert);
      const tTitle = first ? `ALARM: ${first.label} #${first.track_id} at ${fmtDist(first.distance_m)}` : `ALARM: ${alertCnt} close object(s)`;
      const tDesc = `Inside <= ${fmtDist(s.alert_limit_m || 5.0, { prefix: "" })} alert threshold.`;
      liveAlertBanner.classList.remove("hidden");
      liveAlertBanner.classList.add("is-live");
      liveAlertTitle.textContent = tTitle;
      liveAlertDesc.textContent = tDesc;
      if (Date.now() - lastBeepMs > 2600) {
        lastBeepMs = Date.now();
        playBeep(false, true);
        window.AeroSenseShowAlarmToast?.(tTitle, tDesc);
      }
    } else {
      liveAlertBanner.classList.remove("is-live");
      liveAlertBanner.classList.add("hidden");
    }

    renderDistViz(dets);

    liveTableBody.innerHTML = "";
    if (!dets.length) {
      liveEmptyState.textContent = running ? "Scanning frame with YOLO11s..." : "Start a feed to see live detections.";
      liveEmptyState.classList.remove("hidden");
      return;
    }
    liveEmptyState.classList.add("hidden");
    dets.forEach((d) => {
      const tr = document.createElement("tr");
      const badgeCls = d.reliable ? d.zone : "unreliable";
      tr.innerHTML = `
        <td><strong>${escapeHtml(d.label)}</strong></td>
        <td class="mono tabular">#${escapeHtml(d.track_id)}</td>
        <td class="mono tabular">${Math.round(Number(d.confidence) * 100)}%</td>
        <td class="mono tabular">${Math.round(Number(d.box_width_px))} px</td>
        <td><span class="zone-badge zone-badge-${escapeHtml(badgeCls)}"><span class="zone-dot zone-dot-${escapeHtml(badgeCls)}"></span>${escapeHtml(d.status_text)}</span></td>
        <td class="mono tabular">${escapeHtml(d.streak)}</td>
      `;
      liveTableBody.appendChild(tr);
    });
  }

  function captureJpeg(maxW = 640) {
    return new Promise((resolve) => {
      if (!liveVideo.videoWidth || !liveVideo.videoHeight) return resolve(null);
      const scale = Math.min(1, maxW / liveVideo.videoWidth);
      captureCanvas.width = Math.max(2, Math.round(liveVideo.videoWidth * scale));
      captureCanvas.height = Math.max(2, Math.round(liveVideo.videoHeight * scale));
      captureCanvas.getContext("2d").drawImage(liveVideo, 0, 0, captureCanvas.width, captureCanvas.height);
      captureCanvas.toBlob((blob) => resolve(blob), "image/jpeg", 0.82);
    });
  }

  async function tick() {
    if (!running || paused || inFlight) return;
    inFlight = true;
    try {
      const focal = Math.max(50, Math.min(10000, Number(liveFocalInput.value) || 800));
      const limit = Math.max(0.1, Math.min(25.0, Number(liveAlertInput.value) || 5.0));

      let resp;
      if (activeSource === "stream") {
        const fd = new FormData();
        fd.append("stream_url", streamUrlInput.value.trim());
        fd.append("session_id", sessionId);
        fd.append("focal_length_px", String(focal));
        fd.append("alert_limit_m", String(limit));
        resp = await fetch("/api/camera/stream/frame", { method: "POST", body: fd });
      } else {
        if (liveVideo.readyState < 2) {
          inFlight = false;
          loopTimer = setTimeout(tick, 140);
          return;
        }
        const blob = await captureJpeg(640);
        if (!blob) {
          inFlight = false;
          loopTimer = setTimeout(tick, 140);
          return;
        }
        const fd = new FormData();
        fd.append("frame", blob, "frame.jpg");
        fd.append("session_id", sessionId);
        fd.append("focal_length_px", String(focal));
        fd.append("alert_limit_m", String(limit));
        const endpoint = activeSource === "aerial" ? "/api/camera/aerial-frame" : "/api/camera/frame";
        resp = await fetch(endpoint, { method: "POST", body: fd });
      }

      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `Monitoring error (${resp.status})`);
      if (running && !paused) {
        clearError();
        renderResults(data, activeSource === "webcam");
      }
    } catch (err) {
      if (running) {
        showError(err.message || "Feed error.");
        if (activeSource === "stream") { stopAll(); return; }
      }
    } finally {
      inFlight = false;
      if (running && !paused) loopTimer = setTimeout(tick, activeSource === "stream" ? 260 : 180);
    }
  }

  async function startAerialLoop() {
    stopAll();
    clearError();
    window.AeroSenseUnlockAudio?.();
    const srcUrl = customBlobUrl || aerialClipSelect?.value || "";
    if (!srcUrl) {
      showError("No aerial sample video found. Load a custom MP4 clip.");
      return;
    }
    try {
      liveVideo.srcObject = null;
      liveVideo.src = srcUrl;
      liveVideo.loop = true;
      liveVideo.muted = true;
      liveVideo.classList.remove("mirrored", "hidden");
      liveStreamImg.classList.add("hidden");
      await liveVideo.play();

      sessionId = makeSessionId();
      running = true;
      paused = false;
      frameTimestamps = [];
      latestDets = [];

      livePlaceholder.classList.add("hidden");
      simHudChip?.classList.remove("hidden");
      liveStatusDot.className = "status-dot live";
      liveStatusText.textContent = "Simulated Live";
      liveStartBtn.disabled = true;
      livePauseBtn.disabled = false;
      livePauseBtn.classList.remove("hidden");
      liveResumeBtn.classList.add("hidden");
      liveStopBtn.disabled = false;
      liveCalibrateBtn.disabled = true;
      tick();
    } catch (err) {
      showError(`Could not play aerial clip: ${err.message || err}`);
    }
  }

  async function startWebcam() {
    stopAll();
    clearError();
    window.AeroSenseUnlockAudio?.();
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showError("Browser camera API is unavailable (requires localhost or HTTPS).");
      return;
    }
    const constraints = {
      audio: false,
      video: liveCameraSelect.value
        ? { deviceId: { exact: liveCameraSelect.value }, width: { ideal: 640 }, height: { ideal: 480 } }
        : { facingMode: "user", width: { ideal: 640 }, height: { ideal: 480 } },
    };
    try {
      liveStatusText.textContent = "Connecting...";
      streamObj = await navigator.mediaDevices.getUserMedia(constraints);
      liveVideo.src = "";
      liveVideo.srcObject = streamObj;
      liveVideo.classList.add("mirrored");
      liveVideo.classList.remove("hidden");
      liveStreamImg.classList.add("hidden");
      await liveVideo.play();
      populateCameras();

      sessionId = makeSessionId();
      running = true;
      paused = false;
      frameTimestamps = [];
      latestDets = [];

      livePlaceholder.classList.add("hidden");
      simHudChip?.classList.add("hidden");
      liveStatusDot.className = "status-dot live";
      liveStatusText.textContent = "Live (Webcam)";
      liveStartBtn.disabled = true;
      livePauseBtn.disabled = false;
      livePauseBtn.classList.remove("hidden");
      liveResumeBtn.classList.add("hidden");
      liveStopBtn.disabled = false;
      liveCalibrateBtn.disabled = false;
      tick();
    } catch (err) {
      liveStatusDot.className = "status-dot";
      liveStatusText.textContent = "Disconnected";
      showError(
        err && err.name === "NotAllowedError"
          ? "Camera permission denied. Allow camera access and retry."
          : err && err.name === "NotFoundError"
          ? "No webcam found on this device."
          : `Could not open camera: ${err.message || err}`
      );
    }
  }

  function startDroneStream() {
    const url = streamUrlInput.value.trim();
    if (!url) { showError("Enter a valid RTSP, RTMP, or HTTP MJPEG stream URL."); return; }
    stopAll();
    clearError();
    window.AeroSenseUnlockAudio?.();
    sessionId = makeSessionId();
    running = true;
    paused = false;
    frameTimestamps = [];
    latestDets = [];
    livePlaceholder.classList.add("hidden");
    simHudChip?.classList.add("hidden");
    liveStatusDot.className = "status-dot live";
    liveStatusText.textContent = "Connecting Stream...";
    if (streamInlineMsg) {
      streamInlineMsg.textContent = "Extracting real video stream from URL (may take 3–6 seconds)...";
      streamInlineMsg.classList.remove("is-error", "hidden");
    }
    liveStartBtn.disabled = true;
    livePauseBtn.disabled = false;
    livePauseBtn.classList.remove("hidden");
    liveResumeBtn.classList.add("hidden");
    liveStopBtn.disabled = false;
    liveCalibrateBtn.disabled = true;
    tick();
  }

  function stopAll() {
    const oldSession = sessionId;
    running = false;
    paused = false;
    sessionId = null;
    latestDets = [];
    if (loopTimer) clearTimeout(loopTimer);
    if (streamObj) {
      streamObj.getTracks().forEach((t) => t.stop());
      streamObj = null;
    }
    liveVideo.pause();
    liveVideo.srcObject = null;
    liveVideo.removeAttribute("src");
    liveStreamImg.removeAttribute("src");
    liveStreamImg.classList.add("hidden");
    liveVideo.classList.remove("hidden");
    clearOverlay();

    livePlaceholder.classList.remove("hidden");
    simHudChip?.classList.add("hidden");
    liveStatusDot.className = "status-dot";
    liveStatusText.textContent = activeSource === "aerial" ? "Ready" : "Disconnected";
    livePendingChip.classList.add("hidden");
    livePerfText.textContent = "FPS: — · Latency: —";
    liveStartBtn.disabled = false;
    livePauseBtn.disabled = true;
    livePauseBtn.classList.remove("hidden");
    liveResumeBtn.classList.add("hidden");
    liveStopBtn.disabled = true;
    liveCalibrateBtn.disabled = true;
    liveAlertBanner.classList.add("hidden");
    liveSumCount.textContent = "0";
    liveSumNearest.textContent = "—";
    liveSumFps.textContent = "—";
    liveSumAlerts.textContent = "0";
    liveSumAlerts.classList.remove("is-alert");
    liveTableBody.innerHTML = "";
    liveEmptyState.classList.remove("hidden");
    if (oldSession) fetch(`/api/camera/session/${encodeURIComponent(oldSession)}`, { method: "DELETE" }).catch(() => {});
  }

  livePauseBtn.addEventListener("click", () => {
    if (!running) return;
    paused = true;
    if (activeSource === "aerial") liveVideo.pause();
    if (loopTimer) clearTimeout(loopTimer);
    liveStatusDot.className = "status-dot paused";
    liveStatusText.textContent = "Paused";
    livePauseBtn.classList.add("hidden");
    liveResumeBtn.classList.remove("hidden");
  });

  liveResumeBtn.addEventListener("click", () => {
    if (!running) return;
    paused = false;
    if (activeSource === "aerial") liveVideo.play().catch(() => {});
    liveStatusDot.className = "status-dot live";
    liveStatusText.textContent = activeSource === "aerial" ? "Simulated Live" : (activeSource === "stream" ? "Live (Stream)" : "Live (Webcam)");
    liveResumeBtn.classList.add("hidden");
    livePauseBtn.classList.remove("hidden");
    tick();
  });

  liveStartBtn.addEventListener("click", () => {
    if (activeSource === "aerial") startAerialLoop();
    else if (activeSource === "webcam") startWebcam();
    else startDroneStream();
  });
  streamConnectBtn.addEventListener("click", startDroneStream);
  liveStopBtn.addEventListener("click", stopAll);

  aerialClipSelect?.addEventListener("change", () => {
    customBlobUrl = null;
    if (running && activeSource === "aerial") startAerialLoop();
  });
  aerialCustomFile?.addEventListener("change", () => {
    const f = aerialCustomFile.files?.[0];
    if (!f) return;
    if (customBlobUrl) URL.revokeObjectURL(customBlobUrl);
    customBlobUrl = URL.createObjectURL(f);
    if (activeSource === "aerial") startAerialLoop();
  });

  liveCalibrateBtn.addEventListener("click", async () => {
    if (!running || activeSource !== "webcam") return;
    liveCalibrateBtn.disabled = true;
    liveCalibrateBtn.textContent = "Calibrating...";
    try {
      const blob = await captureJpeg(640);
      if (!blob) throw new Error("Camera frame not ready.");
      const fd = new FormData();
      fd.append("frame", blob, "cal.jpg");
      const resp = await fetch("/api/camera/calibrate", { method: "POST", body: fd });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || "Calibration failed.");
      liveFocalInput.value = String(Number(data.focal_length_px).toFixed(1));
      liveCalibFormula.textContent = data.formula;
      showCalibStatus(`Calibrated: ${data.focal_length_px} px (face width ${data.face_width_px} px at 0.5 m).`, false);
    } catch (err) {
      showCalibStatus(err.message || "Calibration failed.", true);
    } finally {
      liveCalibrateBtn.disabled = !running;
      liveCalibrateBtn.textContent = "Calibrate (0.5 m)";
    }
  });

  function switchSource(src) {
    stopAll();
    activeSource = src;
    const isAerial = src === "aerial";
    const isStream = src === "stream";
    srcAerialTab?.classList.toggle("active", isAerial);
    srcWebcamTab?.classList.toggle("active", src === "webcam");
    srcStreamTab?.classList.toggle("active", isStream);
    aerialSelectBar?.classList.toggle("hidden", !isAerial);
    streamUrlBar?.classList.toggle("hidden", !isStream);
    liveSimBadge?.classList.toggle("hidden", !isAerial);
    liveVideo.classList.toggle("mirrored", src === "webcam");

    if (isAerial) {
      liveFeedTitle.textContent = "SIMULATED DRONE FEED (Recorded Aerial Loop)";
      liveStartBtn.textContent = "Start Drone Feed";
      liveStopBtn.textContent = "Stop Feed";
      syncAlertLimit(5.0);
    } else if (isStream) {
      liveFeedTitle.textContent = "Live Drone Stream URL (RTSP / HTTP)";
      liveStartBtn.textContent = "Connect Stream";
      liveStopBtn.textContent = "Stop Stream";
      syncAlertLimit(5.0);
    } else {
      liveFeedTitle.textContent = "Live Browser Webcam (Face · Person · Phone)";
      liveStartBtn.textContent = "Start Webcam";
      liveStopBtn.textContent = "Stop Camera";
      syncAlertLimit(0.5);
    }
  }

  srcAerialTab?.addEventListener("click", () => switchSource("aerial"));
  srcWebcamTab?.addEventListener("click", () => switchSource("webcam"));
  srcStreamTab?.addEventListener("click", () => switchSource("stream"));

  window.addEventListener("beforeunload", stopAll);
  populateCameras();
  switchSource("aerial");
})();

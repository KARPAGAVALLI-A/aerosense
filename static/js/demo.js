/* AeroSense — Live Demo client workflow (Upload Video + Open Camera modes) */
(function () {
  const ALLOWED_EXTENSIONS = [".mp4", ".avi", ".mov"];
  const POLL_INTERVAL_MS = 700;
  const CAMERA_FRAME_INTERVAL_MS = 160;
  const DEFAULT_FOCAL_PX = 800;

  /* ---------- Mode Tabs ---------- */
  const tabUpload = document.getElementById("tabUpload");
  const tabCamera = document.getElementById("tabCamera");
  const uploadModePanel = document.getElementById("uploadModePanel");
  const cameraModePanel = document.getElementById("cameraModePanel");
  if (!tabUpload || !tabCamera || !uploadModePanel || !cameraModePanel) return;

  /* ---------- Shared Audio Beep ---------- */
  let beepEnabled = true;
  let audioCtx = null;

  function ensureAudioContext() {
    if (!audioCtx) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (Ctx) audioCtx = new Ctx();
    }
    if (audioCtx && audioCtx.state === "suspended") {
      audioCtx.resume().catch(() => {});
    }
  }

  function playAlertBeep(force = false) {
    if (!force && !beepEnabled) return;
    try {
      ensureAudioContext();
      if (!audioCtx) return;
      const now = audioCtx.currentTime;
      [
        { start: 0.0, freq: 880, dur: 0.12 },
        { start: 0.16, freq: 1175, dur: 0.16 },
      ].forEach(({ start, freq, dur }) => {
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(freq, now + start);
        gain.gain.setValueAtTime(0.0001, now + start);
        gain.gain.exponentialRampToValueAtTime(0.14, now + start + 0.015);
        gain.gain.exponentialRampToValueAtTime(0.0001, now + start + dur);
        osc.connect(gain);
        gain.connect(audioCtx.destination);
        osc.start(now + start);
        osc.stop(now + start + dur + 0.02);
      });
    } catch (_) {
      // Ignore audio policy blocks
    }
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  const beepToggleBtn = document.getElementById("beepToggleBtn");
  const camBeepToggleBtn = document.getElementById("camBeepToggleBtn");
  const testBeepBtn = document.getElementById("testBeepBtn");
  const camTestBeepBtn = document.getElementById("camTestBeepBtn");

  function syncBeepButtons() {
    const label = beepEnabled ? "Beep: On" : "Beep: Off";
    [beepToggleBtn, camBeepToggleBtn].forEach((btn) => {
      if (!btn) return;
      btn.textContent = label;
      btn.setAttribute("aria-pressed", String(beepEnabled));
    });
  }

  [beepToggleBtn, camBeepToggleBtn].forEach((btn) => {
    if (!btn) return;
    btn.addEventListener("click", () => {
      beepEnabled = !beepEnabled;
      syncBeepButtons();
      if (beepEnabled) ensureAudioContext();
    });
  });

  [testBeepBtn, camTestBeepBtn].forEach((btn) => {
    if (!btn) return;
    btn.addEventListener("click", () => playAlertBeep(true));
  });

  function switchMode(mode) {
    const isCamera = mode === "camera";
    tabUpload.classList.toggle("active", !isCamera);
    tabUpload.setAttribute("aria-selected", String(!isCamera));
    tabCamera.classList.toggle("active", isCamera);
    tabCamera.setAttribute("aria-selected", String(isCamera));
    uploadModePanel.classList.toggle("hidden", isCamera);
    cameraModePanel.classList.toggle("hidden", !isCamera);
    if (!isCamera) {
      stopCamera();
    }
  }

  tabUpload.addEventListener("click", () => switchMode("upload"));
  tabCamera.addEventListener("click", () => switchMode("camera"));

  // Allow direct links like /demo?mode=camera
  if (new URLSearchParams(window.location.search).get("mode") === "camera") {
    switchMode("camera");
  }

  /* ======================================================================
   * UPLOAD VIDEO MODE
   * ====================================================================== */
  const form = document.getElementById("analyzeForm");
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("videoFile");
  const selectedFileBadge = document.getElementById("selectedFileBadge");
  const selectedFileName = document.getElementById("selectedFileName");
  const selectedFileSize = document.getElementById("selectedFileSize");
  const focalLengthInput = document.getElementById("focalLength");
  const analyzeBtn = document.getElementById("analyzeBtn");
  const errorBox = document.getElementById("errorBox");

  const progressPanel = document.getElementById("progressPanel");
  const progressJobId = document.getElementById("progressJobId");
  const progressStage = document.getElementById("progressStage");
  const progressPct = document.getElementById("progressPct");
  const progressFill = document.getElementById("progressFill");
  const progressBar = document.getElementById("progressBar");
  const progressDetail = document.getElementById("progressDetail");

  const resultsSection = document.getElementById("resultsSection");
  const alertBanner = document.getElementById("alertBanner");
  const alertBannerTitle = document.getElementById("alertBannerTitle");
  const alertBannerDesc = document.getElementById("alertBannerDesc");

  const summaryTracked = document.getElementById("summaryTracked");
  const summaryTrackedNote = document.getElementById("summaryTrackedNote");
  const summaryNearest = document.getElementById("summaryNearest");
  const summaryNearestNote = document.getElementById("summaryNearestNote");
  const summaryAlerts = document.getElementById("summaryAlerts");
  const summaryAlertsNote = document.getElementById("summaryAlertsNote");

  const outputVideo = document.getElementById("outputVideo");
  const downloadVideoBtn = document.getElementById("downloadVideoBtn");
  const downloadCsvBtn = document.getElementById("downloadCsvBtn");
  const resetDemoBtn = document.getElementById("resetDemoBtn");
  const videoMetaBar = document.getElementById("videoMetaBar");

  const tableBody = document.getElementById("resultsTableBody");
  const emptyState = document.getElementById("resultsEmptyState");
  const filterButtons = Array.from(document.querySelectorAll("[data-zone-filter]"));

  let selectedFile = null;
  let pollTimer = null;
  let currentTracks = [];
  let currentZoneFilter = "all";
  let alertIntervals = [];
  let lastTriggeredIntervalIdx = -1;
  let totalAlertsCount = 0;

  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  function hasAllowedExtension(name) {
    const lower = (name || "").toLowerCase();
    return ALLOWED_EXTENSIONS.some((ext) => lower.endsWith(ext));
  }

  function showError(msg) {
    errorBox.textContent = msg;
    errorBox.classList.remove("hidden");
  }

  function clearError() {
    errorBox.textContent = "";
    errorBox.classList.add("hidden");
  }

  function setSelectedFile(file) {
    clearError();
    if (!file) {
      selectedFile = null;
      selectedFileBadge.classList.add("hidden");
      return;
    }
    if (!hasAllowedExtension(file.name)) {
      selectedFile = null;
      fileInput.value = "";
      selectedFileBadge.classList.add("hidden");
      showError("Unsupported file format. Please choose an .mp4, .avi, or .mov video.");
      return;
    }
    selectedFile = file;
    selectedFileName.textContent = file.name;
    selectedFileSize.textContent = formatBytes(file.size);
    selectedFileBadge.classList.remove("hidden");
  }

  function stopPolling() {
    if (pollTimer !== null) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function updateProgressUI(job) {
    const pct = Math.max(0, Math.min(100, Number(job.progress || 0)));
    progressJobId.textContent = job.job_id ? `JOB ${job.job_id}` : "";
    progressStage.textContent = job.stage || "Processing";
    progressPct.textContent = `${Math.round(pct)}%`;
    progressFill.style.width = `${pct}%`;
    progressBar.setAttribute("aria-valuenow", String(Math.round(pct)));

    let detail = job.message || "";
    if (job.frame_total > 0 && job.frame_current > 0) {
      detail = `${detail} (${job.frame_current}/${job.frame_total} frames)`;
    }
    if (typeof job.elapsed_s === "number") {
      detail = `${detail} · ${job.elapsed_s.toFixed(1)}s elapsed`;
    }
    progressDetail.textContent = detail.trim();
  }

  function renderAlertBannerDefault() {
    alertBanner.classList.remove("is-live");
    if (totalAlertsCount > 0) {
      alertBanner.classList.remove("hidden");
      const noun = totalAlertsCount === 1 ? "object" : "objects";
      alertBannerTitle.textContent = `Proximity Alert: ${totalAlertsCount} Very Close ${noun} detected (0–5 m approx.)`;
      alertBannerDesc.textContent =
        "Play the annotated video below to hear an alert beep when Very Close intervals occur, or click a red row to jump directly.";
    } else {
      alertBanner.classList.add("hidden");
    }
  }

  function renderResultsTable() {
    const filtered = currentTracks.filter((row) => {
      if (currentZoneFilter === "all") return true;
      return row.zone === currentZoneFilter;
    });

    tableBody.innerHTML = "";
    if (filtered.length === 0) {
      emptyState.textContent =
        currentTracks.length === 0
          ? "No confirmed objects met conf > 0.6 across 5 continuous frames."
          : "No confirmed objects match the selected zone filter.";
      emptyState.classList.remove("hidden");
      return;
    }

    emptyState.classList.add("hidden");
    const fragment = document.createDocumentFragment();
    filtered.forEach((row) => {
      const tr = document.createElement("tr");
      tr.className = "clickable-row";
      tr.title = `Jump video to ~${row.nearest_timestamp_s.toFixed(2)} s`;

      const nearestText =
        row.nearest_distance_m !== null && row.nearest_distance_m !== undefined
          ? `approx. ${Number(row.nearest_distance_m).toFixed(2)} m`
          : "Distance not reliable";
      const avgText =
        row.avg_distance_m !== null && row.avg_distance_m !== undefined
          ? `approx. ${Number(row.avg_distance_m).toFixed(2)} m`
          : "—";
      const badgeLabel =
        row.zone === "unreliable" ? row.reliability_note || "Distance not reliable" : row.zone_label;

      tr.innerHTML = `
        <td class="mono tabular">#${escapeHtml(row.track_id)}</td>
        <td>${escapeHtml(row.label)}</td>
        <td class="mono tabular">${escapeHtml(nearestText)}</td>
        <td class="mono tabular">${escapeHtml(avgText)}</td>
        <td>
          <span class="zone-badge zone-badge-${escapeHtml(row.zone)}">
            <span class="zone-dot zone-dot-${escapeHtml(row.zone)}" aria-hidden="true"></span>
            ${escapeHtml(badgeLabel)}
          </span>
        </td>
        <td class="mono tabular">${escapeHtml(row.frames_seen)}</td>
        <td class="mono tabular">${Number(row.first_seen_s).toFixed(1)}s &ndash; ${Number(row.last_seen_s).toFixed(1)}s</td>
        <td class="mono tabular">${(Number(row.peak_confidence) * 100).toFixed(0)}%</td>
      `;
      tr.addEventListener("click", () => {
        if (!outputVideo) return;
        outputVideo.currentTime = Math.max(0, Number(row.nearest_timestamp_s || 0));
        outputVideo.scrollIntoView({ behavior: "smooth", block: "center" });
        outputVideo.play().catch(() => {});
      });
      fragment.appendChild(tr);
    });
    tableBody.appendChild(fragment);
  }

  function renderCompletedResult(job) {
    const res = job.result;
    if (!res) return;

    const summary = res.summary || {};
    const meta = res.metadata || {};
    const downloads = res.downloads || {};

    currentTracks = Array.isArray(res.tracks) ? res.tracks : [];
    alertIntervals = Array.isArray(res.alert_intervals) ? res.alert_intervals : [];
    lastTriggeredIntervalIdx = -1;
    totalAlertsCount = Number(summary.alerts_count || 0);

    summaryTracked.textContent = String(summary.objects_tracked ?? 0);
    const classEntries = Object.entries(res.class_counts || {});
    summaryTrackedNote.textContent =
      classEntries.length > 0
        ? classEntries.map(([cls, cnt]) => `${cls}: ${cnt}`).join(" · ")
        : "No confirmed objects (conf > 0.6, 5 frames)";

    if (summary.nearest_distance_m !== null && summary.nearest_distance_m !== undefined) {
      summaryNearest.textContent = `approx. ${Number(summary.nearest_distance_m).toFixed(2)} m`;
      summaryNearestNote.innerHTML = `<span class="zone-dot zone-dot-${escapeHtml(summary.nearest_zone || "far")}" aria-hidden="true"></span> ${escapeHtml(summary.nearest_zone_label || "")} zone (approx.)`;
    } else {
      summaryNearest.textContent = "—";
      summaryNearestNote.textContent = "No reliable distance estimate";
    }

    summaryAlerts.textContent = String(totalAlertsCount);
    if (totalAlertsCount > 0) {
      summaryAlerts.classList.add("is-alert");
      summaryAlertsNote.textContent = `${summary.alert_frames_count || 0} frames with Very Close detections`;
    } else {
      summaryAlerts.classList.remove("is-alert");
      summaryAlertsNote.textContent = "No reliable Very Close (0–5 m) alerts";
    }

    const videoUrl = downloads.video_url || `/api/jobs/${job.job_id}/video`;
    const csvUrl = downloads.csv_url || `/api/jobs/${job.job_id}/csv`;
    outputVideo.src = videoUrl;
    outputVideo.load();
    downloadVideoBtn.href = `${videoUrl}?download=1`;
    downloadCsvBtn.href = csvUrl;

    const metaItems = [
      `Resolution: ${meta.width}x${meta.height}`,
      `FPS: ${meta.fps}`,
      `Frames: ${meta.frames_processed}`,
      `Focal length: ${meta.focal_length_px}px`,
      `Model: ${meta.model}`,
      `Conf > ${meta.confidence_threshold}`,
      `Confirm: ${meta.min_continuous_frames}f`,
      `Smooth: ${meta.smoothing_window}f`,
      `Encoder: ${meta.encoder}`,
      `Processed in: ${meta.processing_time_s}s`,
    ];
    videoMetaBar.innerHTML = metaItems.map((t) => `<span>${escapeHtml(t)}</span>`).join("");

    currentZoneFilter = "all";
    filterButtons.forEach((btn) => btn.classList.toggle("active", btn.dataset.zoneFilter === "all"));
    renderResultsTable();
    renderAlertBannerDefault();
    resultsSection.classList.remove("hidden");
    resultsSection.scrollIntoView({ behavior: "smooth", block: "start" });

    if (totalAlertsCount > 0) playAlertBeep();
  }

  async function pollJob(jobId) {
    try {
      const resp = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`, { cache: "no-store" });
      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.detail || `Status check failed (${resp.status})`);
      }
      const job = await resp.json();
      updateProgressUI(job);

      if (job.status === "completed") {
        stopPolling();
        analyzeBtn.disabled = false;
        analyzeBtn.textContent = "Run analysis";
        renderCompletedResult(job);
        return;
      }

      if (job.status === "failed") {
        stopPolling();
        analyzeBtn.disabled = false;
        analyzeBtn.textContent = "Run analysis";
        progressPanel.classList.add("hidden");
        showError(job.error || "Video processing failed. Try another video file.");
        return;
      }

      pollTimer = setTimeout(() => pollJob(jobId), POLL_INTERVAL_MS);
    } catch (err) {
      stopPolling();
      analyzeBtn.disabled = false;
      analyzeBtn.textContent = "Run analysis";
      showError(err.message || "Lost connection to the processing server.");
    }
  }

  fileInput.addEventListener("change", () => {
    setSelectedFile((fileInput.files && fileInput.files[0]) || null);
  });

  ["dragenter", "dragover"].forEach((evt) => {
    dropzone.addEventListener(evt, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropzone.classList.add("dragover");
    });
  });

  ["dragleave", "drop"].forEach((evt) => {
    dropzone.addEventListener(evt, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropzone.classList.remove("dragover");
    });
  });

  dropzone.addEventListener("drop", (e) => {
    const files = e.dataTransfer && e.dataTransfer.files;
    if (files && files.length > 0) setSelectedFile(files[0]);
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearError();
    stopPolling();
    ensureAudioContext();

    if (!selectedFile) {
      showError("Select an MP4, AVI, or MOV video file before running analysis.");
      return;
    }

    const focalVal = Number(focalLengthInput.value);
    if (!Number.isFinite(focalVal) || focalVal < 50 || focalVal > 10000) {
      showError("Enter a valid focal length between 50 and 10000 pixels.");
      focalLengthInput.focus();
      return;
    }

    const formData = new FormData();
    formData.append("file", selectedFile);
    formData.append("focal_length_px", String(focalVal));

    analyzeBtn.disabled = true;
    analyzeBtn.textContent = "Uploading...";
    resultsSection.classList.add("hidden");
    progressPanel.classList.remove("hidden");
    updateProgressUI({
      stage: "Uploading video",
      progress: 2,
      message: `Uploading ${selectedFile.name}...`,
    });

    try {
      const resp = await fetch("/api/process", { method: "POST", body: formData });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `Upload failed (${resp.status})`);
      analyzeBtn.textContent = "Processing...";
      updateProgressUI(data);
      pollJob(data.job_id);
    } catch (err) {
      analyzeBtn.disabled = false;
      analyzeBtn.textContent = "Run analysis";
      progressPanel.classList.add("hidden");
      showError(err.message || "Failed to upload video.");
    }
  });

  filterButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      currentZoneFilter = btn.dataset.zoneFilter || "all";
      filterButtons.forEach((b) => b.classList.toggle("active", b === btn));
      renderResultsTable();
    });
  });

  outputVideo.addEventListener("timeupdate", () => {
    if (alertIntervals.length === 0) return;
    const t = outputVideo.currentTime;
    const idx = alertIntervals.findIndex((iv) => t >= iv.start_s && t <= iv.end_s + 0.12);
    if (idx >= 0) {
      const iv = alertIntervals[idx];
      alertBanner.classList.remove("hidden");
      alertBanner.classList.add("is-live");
      const idsText = iv.track_ids.map((id) => `#${id}`).join(", ");
      alertBannerTitle.textContent = `ACTIVE ALERT — Very Close (approx. ${iv.min_distance_m.toFixed(2)} m)`;
      alertBannerDesc.textContent = `Active Track ID(s) in 0–5 m zone: ${idsText} at ${t.toFixed(2)}s`;
      if (idx !== lastTriggeredIntervalIdx && !outputVideo.paused) {
        lastTriggeredIntervalIdx = idx;
        playAlertBeep();
      }
    } else {
      lastTriggeredIntervalIdx = -1;
      renderAlertBannerDefault();
    }
  });

  outputVideo.addEventListener("ended", () => {
    lastTriggeredIntervalIdx = -1;
    renderAlertBannerDefault();
  });

  resetDemoBtn.addEventListener("click", () => {
    stopPolling();
    outputVideo.pause();
    outputVideo.removeAttribute("src");
    outputVideo.load();
    fileInput.value = "";
    setSelectedFile(null);
    resultsSection.classList.add("hidden");
    progressPanel.classList.add("hidden");
    clearError();
    window.scrollTo({ top: 0, behavior: "smooth" });
  });

  /* ======================================================================
   * OPEN CAMERA MODE (in-memory only; zero frames saved)
   * ====================================================================== */
  const camVideo = document.getElementById("cameraVideo");
  const camCanvas = document.getElementById("cameraOverlay");
  const camPlaceholder = document.getElementById("cameraPlaceholder");
  const camStatusDot = document.getElementById("camStatusDot");
  const camStatusText = document.getElementById("camStatusText");
  const camPendingChip = document.getElementById("camPendingChip");
  const camLatencyText = document.getElementById("camLatencyText");

  const camStartBtn = document.getElementById("camStartBtn");
  const camStopBtn = document.getElementById("camStopBtn");
  const camCalibrateBtn = document.getElementById("camCalibrateBtn");
  const camFocalInput = document.getElementById("camFocalLength");
  const camResetFocalBtn = document.getElementById("camResetFocalBtn");
  const camAlertSlider = document.getElementById("camAlertLimitSlider");
  const camAlertInput = document.getElementById("camAlertLimit");
  const camAlertLimitTag = document.getElementById("camAlertLimitTag");

  const camCalibFormula = document.getElementById("camCalibFormula");
  const camCalibStatus = document.getElementById("camCalibStatus");
  const camErrorBox = document.getElementById("camErrorBox");

  const camAlertBanner = document.getElementById("camAlertBanner");
  const camAlertTitle = document.getElementById("camAlertTitle");
  const camAlertDesc = document.getElementById("camAlertDesc");

  const camSummaryCount = document.getElementById("camSummaryCount");
  const camSummaryPending = document.getElementById("camSummaryPending");
  const camSummaryNearest = document.getElementById("camSummaryNearest");
  const camSummaryNearestNote = document.getElementById("camSummaryNearestNote");
  const camSummaryAlerts = document.getElementById("camSummaryAlerts");
  const camSummaryAlertsNote = document.getElementById("camSummaryAlertsNote");

  const camTableBody = document.getElementById("camTableBody");
  const camEmptyState = document.getElementById("camEmptyState");

  const captureCanvas = document.createElement("canvas");
  let camStream = null;
  let camRunning = false;
  let camLoopTimer = null;
  let camInFlight = false;
  let camSessionId = null;
  let lastCamBeepMs = 0;

  function makeSessionId() {
    const rand = Math.random().toString(36).slice(2, 10);
    return `cam_${Date.now().toString(36)}_${rand}`;
  }

  function showCamError(msg) {
    camErrorBox.textContent = msg;
    camErrorBox.classList.remove("hidden");
  }

  function clearCamError() {
    camErrorBox.textContent = "";
    camErrorBox.classList.add("hidden");
  }

  function showCalibStatus(msg, isError = false) {
    camCalibStatus.textContent = msg;
    camCalibStatus.classList.toggle("is-error", isError);
    camCalibStatus.classList.remove("hidden");
  }

  function syncAlertLimit(sourceVal) {
    const v = Math.max(0.1, Math.min(5.0, Number(sourceVal) || 0.5));
    const formatted = v.toFixed(2);
    camAlertSlider.value = formatted;
    camAlertInput.value = formatted;
    camAlertLimitTag.innerHTML = `&le; ${formatted} m`;
    camSummaryAlertsNote.textContent = `Limit: <= ${formatted} m`;
  }

  camAlertSlider.addEventListener("input", () => syncAlertLimit(camAlertSlider.value));
  camAlertInput.addEventListener("change", () => syncAlertLimit(camAlertInput.value));

  camResetFocalBtn.addEventListener("click", () => {
    camFocalInput.value = String(DEFAULT_FOCAL_PX);
    if (focalLengthInput) focalLengthInput.value = String(DEFAULT_FOCAL_PX);
    camCalibFormula.textContent = `Reset to default ${DEFAULT_FOCAL_PX} px`;
    camCalibStatus.classList.add("hidden");
  });

  function clearOverlay() {
    const ctx = camCanvas.getContext("2d");
    if (ctx) ctx.clearRect(0, 0, camCanvas.width, camCanvas.height);
  }

  function drawCameraOverlay(detections, srcW, srcH) {
    const rect = camCanvas.getBoundingClientRect();
    const cw = Math.max(1, Math.round(rect.width));
    const ch = Math.max(1, Math.round(rect.height));
    if (camCanvas.width !== cw || camCanvas.height !== ch) {
      camCanvas.width = cw;
      camCanvas.height = ch;
    }

    const ctx = camCanvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, cw, ch);

    if (!srcW || !srcH || !Array.isArray(detections) || detections.length === 0) return;

    // Match object-fit: contain geometry for pixel-accurate alignment
    const scale = Math.min(cw / srcW, ch / srcH);
    const drawW = srcW * scale;
    const drawH = srcH * scale;
    const offsetX = (cw - drawW) / 2;
    const offsetY = (ch - drawH) / 2;

    ctx.font = '600 12px "JetBrains Mono", ui-monospace, monospace';
    ctx.textBaseline = "top";

    // Draw larger boxes first so Face/Phone labels remain crisp and readable on top
    const sortedDets = [...detections].sort((a, b) => {
      const areaA = (a.box[2] - a.box[0]) * (a.box[3] - a.box[1]);
      const areaB = (b.box[2] - b.box[0]) * (b.box[3] - b.box[1]);
      return areaB - areaA;
    });

    sortedDets.forEach((det) => {
      const [bx1, by1, bx2, by2] = det.box;
      // Video is mirrored via CSS scaleX(-1), so mirror X coordinates ONLY (keeps text readable!)
      const x1 = offsetX + (srcW - bx2) * scale;
      const x2 = offsetX + (srcW - bx1) * scale;
      const y1 = offsetY + by1 * scale;
      const y2 = offsetY + by2 * scale;
      const bw = Math.max(2, x2 - x1);
      const bh = Math.max(2, y2 - y1);

      const color = det.zone_hex || "#525252";
      ctx.strokeStyle = color;
      ctx.lineWidth = det.is_alert ? 3 : 2;
      ctx.strokeRect(x1, y1, bw, bh);

      // Corner bracket ticks
      const corner = Math.max(8, Math.min(18, Math.min(bw, bh) * 0.22));
      ctx.lineWidth = det.is_alert ? 4 : 3;
      ctx.beginPath();
      ctx.moveTo(x1, y1 + corner); ctx.lineTo(x1, y1); ctx.lineTo(x1 + corner, y1);
      ctx.moveTo(x2 - corner, y1); ctx.lineTo(x2, y1); ctx.lineTo(x2, y1 + corner);
      ctx.moveTo(x1, y2 - corner); ctx.lineTo(x1, y2); ctx.lineTo(x1 + corner, y2);
      ctx.moveTo(x2 - corner, y2); ctx.lineTo(x2, y2); ctx.lineTo(x2, y2 - corner);
      ctx.stroke();

      const labelText = `${det.label} ${Number(det.confidence).toFixed(2)} | ${det.status_text}`;
      const padX = 7;
      const padY = 4;
      const textW = ctx.measureText(labelText).width;
      const badgeW = textW + padX * 2;
      const badgeH = 22;

      const tagX = Math.max(offsetX, Math.min(x1, offsetX + drawW - badgeW));
      let tagY;
      if (det.class === "face" && y2 + badgeH + 2 <= offsetY + drawH) {
        tagY = y2 + 2;
      } else {
        tagY = y1 - badgeH - 2;
        if (tagY < offsetY) tagY = Math.min(y1 + 2, offsetY + drawH - badgeH);
      }

      ctx.fillStyle = det.is_alert ? color : "#0f0f0f";
      ctx.fillRect(tagX, tagY, badgeW, badgeH);
      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.strokeRect(tagX, tagY, badgeW, badgeH);

      ctx.fillStyle = "#ffffff";
      ctx.fillText(labelText, tagX + padX, tagY + padY + 1);
    });
  }

  function renderCameraResults(data) {
    const detections = Array.isArray(data.detections) ? data.detections : [];
    const summary = data.summary || {};
    const meta = data.meta || {};

    drawCameraOverlay(detections, data.frame_width, data.frame_height);
    camLatencyText.textContent = meta.latency_ms ? `Latency: ${meta.latency_ms} ms` : "Latency: —";

    const pendingLabels = Array.isArray(data.pending_labels) ? data.pending_labels : [];
    if (camPendingChip) {
      if (pendingLabels.length > 0) {
        camPendingChip.textContent = `Detecting: ${pendingLabels.join(", ")}...`;
        camPendingChip.classList.remove("hidden");
      } else {
        camPendingChip.classList.add("hidden");
      }
    }

    camSummaryCount.textContent = String(summary.confirmed_count ?? 0);
    camSummaryPending.textContent =
      data.pending_unconfirmed > 0
        ? `${data.pending_unconfirmed} confirming...`
        : "Live confirmed";

    if (summary.nearest_distance_m !== null && summary.nearest_distance_m !== undefined) {
      camSummaryNearest.textContent = `approx. ${Number(summary.nearest_distance_m).toFixed(2)} m`;
      camSummaryNearestNote.textContent = "10-frame smoothed reliable estimate";
    } else {
      camSummaryNearest.textContent = "—";
      camSummaryNearestNote.textContent = "No reliable distance visible";
    }

    const alertCount = Number(summary.alert_count || 0);
    const limitM = Number(summary.alert_limit_m || camAlertInput.value || 0.5);
    camSummaryAlerts.textContent = String(alertCount);
    if (alertCount > 0) {
      camSummaryAlerts.classList.add("is-alert");
      const firstAlert = detections.find((d) => d.is_alert);
      camAlertBanner.classList.remove("hidden");
      camAlertBanner.classList.add("is-live");
      camAlertTitle.textContent = firstAlert
        ? `ALERT: ${firstAlert.label} at approx. ${Number(firstAlert.distance_m).toFixed(2)} m`
        : `ALERT: ${alertCount} object(s) within ${limitM.toFixed(2)} m`;
      camAlertDesc.textContent = `Confirmed reliable detection within your <= ${limitM.toFixed(2)} m camera alert limit.`;
      const nowMs = Date.now();
      if (nowMs - lastCamBeepMs > 1800) {
        lastCamBeepMs = nowMs;
        playAlertBeep();
      }
    } else {
      camSummaryAlerts.classList.remove("is-alert");
      camAlertBanner.classList.remove("is-live");
      camAlertBanner.classList.add("hidden");
    }

    camTableBody.innerHTML = "";
    if (detections.length === 0) {
      camEmptyState.textContent =
        data.pending_unconfirmed > 0
          ? `Confirming: ${pendingLabels.join(", ") || "object"}...`
          : "No confirmed Face, Person, or Phone detected.";
      camEmptyState.classList.remove("hidden");
      return;
    }

    camEmptyState.classList.add("hidden");
    const frag = document.createDocumentFragment();
    detections.forEach((det) => {
      const tr = document.createElement("tr");
      const distBadge = det.reliable
        ? `<span class="zone-badge zone-badge-${escapeHtml(det.zone === "very_close" ? "very_close" : det.zone)}"><span class="zone-dot zone-dot-${escapeHtml(det.zone === "very_close" ? "very_close" : det.zone)}" aria-hidden="true"></span>${escapeHtml(det.status_text)}</span>`
        : `<span class="zone-badge zone-badge-unreliable"><span class="zone-dot zone-dot-unreliable" aria-hidden="true"></span>${escapeHtml(det.status_text)}</span>`;
      tr.innerHTML = `
        <td><strong>${escapeHtml(det.label)}</strong></td>
        <td class="mono tabular">#${escapeHtml(det.track_id)}</td>
        <td class="mono tabular">${(Number(det.confidence) * 100).toFixed(0)}%</td>
        <td class="mono tabular">${Number(det.box_width_px).toFixed(0)} px</td>
        <td>${distBadge}</td>
        <td class="mono tabular">${escapeHtml(det.streak)}</td>
      `;
      frag.appendChild(tr);
    });
    camTableBody.appendChild(frag);
  }

  function captureJpegBlob(maxWidth = 640) {
    return new Promise((resolve) => {
      const vw = camVideo.videoWidth;
      const vh = camVideo.videoHeight;
      if (!vw || !vh) {
        resolve(null);
        return;
      }
      const scale = Math.min(1, maxWidth / vw);
      captureCanvas.width = Math.max(2, Math.round(vw * scale));
      captureCanvas.height = Math.max(2, Math.round(vh * scale));
      const ctx = captureCanvas.getContext("2d");
      if (!ctx) {
        resolve(null);
        return;
      }
      ctx.drawImage(camVideo, 0, 0, captureCanvas.width, captureCanvas.height);
      captureCanvas.toBlob((blob) => resolve(blob), "image/jpeg", 0.8);
    });
  }

  async function runCameraTick() {
    if (!camRunning || camInFlight) return;
    if (camVideo.readyState < 2 || !camVideo.videoWidth) {
      camLoopTimer = setTimeout(runCameraTick, 120);
      return;
    }

    camInFlight = true;
    try {
      const blob = await captureJpegBlob(640);
      if (!blob || !camRunning) return;

      const focalVal = Math.max(50, Math.min(10000, Number(camFocalInput.value) || DEFAULT_FOCAL_PX));
      const alertVal = Math.max(0.1, Math.min(5.0, Number(camAlertInput.value) || 0.5));

      const fd = new FormData();
      fd.append("frame", blob, "frame.jpg");
      fd.append("session_id", camSessionId);
      fd.append("focal_length_px", String(focalVal));
      fd.append("alert_limit_m", String(alertVal));

      const resp = await fetch("/api/camera/frame", { method: "POST", body: fd });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || `Camera frame request failed (${resp.status})`);
      }
      const data = await resp.json();
      if (camRunning) {
        clearCamError();
        renderCameraResults(data);
      }
    } catch (err) {
      if (camRunning) showCamError(err.message || "Error analyzing live camera frame.");
    } finally {
      camInFlight = false;
      if (camRunning) {
        camLoopTimer = setTimeout(runCameraTick, CAMERA_FRAME_INTERVAL_MS);
      }
    }
  }

  async function startCamera() {
    clearCamError();
    camCalibStatus.classList.add("hidden");
    ensureAudioContext();

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showCamError("Camera access is not supported by this browser (or requires localhost / HTTPS).");
      return;
    }

    camStartBtn.disabled = true;
    camStatusText.textContent = "Requesting permission...";

    try {
      camStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user", width: { ideal: 640 }, height: { ideal: 480 } },
        audio: false,
      });
      camVideo.srcObject = camStream;
      await camVideo.play();

      camSessionId = makeSessionId();
      camRunning = true;
      lastCamBeepMs = 0;

      camPlaceholder.classList.add("hidden");
      camStatusDot.classList.add("live");
      camStatusText.textContent = "Live (frames not saved)";
      camStartBtn.disabled = true;
      camStopBtn.disabled = false;
      camCalibrateBtn.disabled = false;

      runCameraTick();
    } catch (err) {
      camStartBtn.disabled = false;
      camStatusDot.classList.remove("live");
      camStatusText.textContent = "Camera stopped";
      const msg =
        err && err.name === "NotAllowedError"
          ? "Camera permission was denied. Allow camera access in your browser settings and try again."
          : err && err.name === "NotFoundError"
          ? "No camera device found on this machine."
          : `Could not open camera: ${(err && err.message) || "unknown error"}`;
      showCamError(msg);
    }
  }

  function stopCamera() {
    const oldSession = camSessionId;
    camRunning = false;
    camSessionId = null;

    if (camLoopTimer !== null) {
      clearTimeout(camLoopTimer);
      camLoopTimer = null;
    }

    if (camStream) {
      camStream.getTracks().forEach((track) => track.stop());
      camStream = null;
    }

    camVideo.pause();
    camVideo.srcObject = null;
    clearOverlay();

    camPlaceholder.classList.remove("hidden");
    camStatusDot.classList.remove("live");
    camStatusText.textContent = "Off";
    if (camPendingChip) camPendingChip.classList.add("hidden");
    camLatencyText.textContent = "Latency: —";
    camStartBtn.disabled = false;
    camStopBtn.disabled = true;
    camCalibrateBtn.disabled = true;
    camAlertBanner.classList.add("hidden");
    camAlertBanner.classList.remove("is-live");

    camSummaryCount.textContent = "0";
    camSummaryNearest.textContent = "—";
    camSummaryAlerts.textContent = "0";
    camSummaryAlerts.classList.remove("is-alert");
    camTableBody.innerHTML = "";
    camEmptyState.textContent = "Camera stopped. No frames were saved.";
    camEmptyState.classList.remove("hidden");

    if (oldSession) {
      fetch(`/api/camera/session/${encodeURIComponent(oldSession)}`, { method: "DELETE" }).catch(() => {});
    }
  }

  async function calibrateCamera() {
    if (!camRunning) return;
    clearCamError();
    camCalibrateBtn.disabled = true;
    camCalibrateBtn.textContent = "Calibrating...";

    try {
      const blob = await captureJpegBlob(640);
      if (!blob) throw new Error("Camera frame not ready yet. Wait a moment and try again.");

      const fd = new FormData();
      fd.append("frame", blob, "calibrate.jpg");

      const resp = await fetch("/api/camera/calibrate", { method: "POST", body: fd });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.detail || `Calibration failed (${resp.status})`);
      }

      const newFocal = Number(data.focal_length_px);
      camFocalInput.value = String(newFocal.toFixed(1));
      if (focalLengthInput) focalLengthInput.value = String(Math.round(newFocal));
      camCalibFormula.textContent = data.formula || `${newFocal.toFixed(1)} px`;
      showCalibStatus(
        `Calibrated focal length: ${newFocal.toFixed(1)} px (face width ${data.face_width_px} px at 0.5 m, conf ${(data.confidence * 100).toFixed(0)}%).`,
        false
      );
    } catch (err) {
      showCalibStatus(err.message || "Calibration failed.", true);
    } finally {
      camCalibrateBtn.disabled = !camRunning;
      camCalibrateBtn.textContent = "Calibrate (0.5 m)";
    }
  }

  camStartBtn.addEventListener("click", startCamera);
  camStopBtn.addEventListener("click", stopCamera);
  camCalibrateBtn.addEventListener("click", calibrateCamera);
  window.addEventListener("beforeunload", stopCamera);
  window.addEventListener("resize", () => {
    if (!camRunning) clearOverlay();
  });
})();

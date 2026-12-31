/* AeroSense — Universal AI Analysis Center (Image Analysis + Video Analysis) */
(function () {
  const tabImage = document.getElementById("tabImage");
  const tabVideo = document.getElementById("tabVideo");
  const imagePanel = document.getElementById("imagePanel");
  const videoPanel = document.getElementById("videoPanel");
  if (!tabImage || !tabVideo || !imagePanel || !videoPanel) return;

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  let beepEnabled = window.AeroSenseSettings?.beep_enabled !== false;

  function playBeep(force = false, urgent = false) {
    if (!force && !beepEnabled) return;
    if (window.AeroSensePlayBeep) {
      window.AeroSensePlayBeep(force, urgent);
    }
  }

  function fmtDist(meters, opts) {
    return window.AeroSenseFormatDist ? window.AeroSenseFormatDist(meters, opts) : `approx. ${Number(meters).toFixed(2)} m`;
  }

  function getDefaultFocal() {
    return Number(window.AeroSenseSettings?.focal_length_px) || 800;
  }

  function renderDistanceViz(container, items) {
    if (!container) return;
    container.innerHTML = "";
    if (!items || items.length === 0) {
      container.innerHTML = '<div class="empty-state">No reliable distance estimates to plot.</div>';
      return;
    }
    const { veryCloseMaxM, mediumMaxM } = window.AeroSenseZoneLimits
      ? window.AeroSenseZoneLimits()
      : { veryCloseMaxM: 5, mediumMaxM: 15 };
    const frag = document.createDocumentFragment();
    items.forEach((item) => {
      const dist = item.distance_m;
      const row = document.createElement("div");
      row.className = "dv-item";
      let pct = 0;
      let valText = item.reliability_note || "Distance not reliable";
      let color = "#94a3b8";

      if (dist !== null && dist !== undefined) {
        // Piecewise scale aligned to saved zone limits: 0-vc -> 0-20%, vc-med -> 20-60%, med+ -> 60-100%
        if (dist <= veryCloseMaxM) pct = (dist / Math.max(0.5, veryCloseMaxM)) * 20;
        else if (dist <= mediumMaxM) pct = 20 + ((dist - veryCloseMaxM) / Math.max(0.5, mediumMaxM - veryCloseMaxM)) * 40;
        else pct = Math.min(98, 60 + ((dist - mediumMaxM) / 10) * 40);
        color = item.zone_hex || "#10b981";
        valText = fmtDist(dist);
      }

      const markerHtml =
        dist !== null && dist !== undefined
          ? `<span class="dv-marker" style="left:${pct.toFixed(1)}%; background:${color}; color:${color};"></span>`
          : "";

      row.innerHTML = `
        <div class="dv-name">${escapeHtml(item.label)} <small>${escapeHtml(item.id)}</small></div>
        <div class="dv-track">${markerHtml}</div>
        <div class="dv-val" style="color:${color};">${escapeHtml(valText)}</div>
      `;
      frag.appendChild(row);
    });
    container.appendChild(frag);
  }

  function switchTab(tab) {
    const isVideo = tab === "video";
    tabImage.classList.toggle("active", !isVideo);
    tabImage.setAttribute("aria-selected", String(!isVideo));
    tabVideo.classList.toggle("active", isVideo);
    tabVideo.setAttribute("aria-selected", String(isVideo));
    imagePanel.classList.toggle("hidden", isVideo);
    videoPanel.classList.toggle("hidden", !isVideo);
  }

  tabImage.addEventListener("click", () => switchTab("image"));
  tabVideo.addEventListener("click", () => switchTab("video"));

  /* ======================================================================
   * A. IMAGE ANALYSIS
   * ====================================================================== */
  const imgForm = document.getElementById("imageForm");
  const imgDropzone = document.getElementById("imgDropzone");
  const imgFileInput = document.getElementById("imgFileInput");
  const imgSelectedBadge = document.getElementById("imgSelectedBadge");
  const imgSelectedName = document.getElementById("imgSelectedName");
  const imgFocalInput = document.getElementById("imgFocalLength");
  const imgAnalyzeBtn = document.getElementById("imgAnalyzeBtn");
  const imgErrorBox = document.getElementById("imgErrorBox");
  const imgLoadingPanel = document.getElementById("imgLoadingPanel");
  const imgResultsSection = document.getElementById("imgResultsSection");

  let selectedImgFile = null;

  function showImgError(msg) {
    imgErrorBox.textContent = msg;
    imgErrorBox.classList.remove("hidden");
  }

  function clearImgError() {
    imgErrorBox.textContent = "";
    imgErrorBox.classList.add("hidden");
  }

  function setSelectedImg(file) {
    clearImgError();
    if (!file) {
      selectedImgFile = null;
      imgSelectedBadge.classList.add("hidden");
      return;
    }
    const ok = /\.(jpe?g|png|webp)$/i.test(file.name);
    if (!ok) {
      selectedImgFile = null;
      imgFileInput.value = "";
      imgSelectedBadge.classList.add("hidden");
      showImgError("Unsupported format. Upload JPG, JPEG, PNG, or WEBP.");
      return;
    }
    selectedImgFile = file;
    imgSelectedName.textContent = file.name;
    imgSelectedBadge.classList.remove("hidden");
  }

  imgFileInput.addEventListener("change", () => {
    window.AeroSenseUnlockAudio?.();
    setSelectedImg(imgFileInput.files?.[0] || null);
  });
  ["dragenter", "dragover"].forEach((e) =>
    imgDropzone.addEventListener(e, (ev) => { ev.preventDefault(); imgDropzone.classList.add("dragover"); })
  );
  ["dragleave", "drop"].forEach((e) =>
    imgDropzone.addEventListener(e, (ev) => { ev.preventDefault(); imgDropzone.classList.remove("dragover"); })
  );
  imgDropzone.addEventListener("drop", (ev) => {
    const f = ev.dataTransfer?.files?.[0];
    if (f) setSelectedImg(f);
  });

  const imgAlertBanner = document.getElementById("imgAlertBanner");
  const imgAlertTitle = document.getElementById("imgAlertTitle");
  const imgAlertDesc = document.getElementById("imgAlertDesc");
  const imgBeepToggleBtn = document.getElementById("imgBeepToggleBtn");
  const imgTestBeepBtn = document.getElementById("imgTestBeepBtn");

  function syncBeepButtons() {
    if (imgBeepToggleBtn) {
      imgBeepToggleBtn.textContent = beepEnabled ? "Beep: On" : "Beep: Off";
      imgBeepToggleBtn.setAttribute("aria-pressed", String(beepEnabled));
    }
    const vb = document.getElementById("vidBeepToggleBtn");
    if (vb) {
      vb.textContent = beepEnabled ? "Beep: On" : "Beep: Off";
      vb.setAttribute("aria-pressed", String(beepEnabled));
    }
  }
  imgBeepToggleBtn?.addEventListener("click", () => {
    window.AeroSenseUnlockAudio?.();
    beepEnabled = !beepEnabled;
    syncBeepButtons();
  });
  imgTestBeepBtn?.addEventListener("click", () => playBeep(true, true));

  function renderImageResult(data, triggerSound = true) {
    const s = data.summary || {};
    const m = data.metadata || {};
    const dets = Array.isArray(data.detections) ? data.detections : [];

    document.getElementById("imgSumTotal").textContent = String(s.total_objects ?? 0);
    const clsEntries = Object.entries(data.class_counts || {});
    document.getElementById("imgSumClasses").textContent =
      clsEntries.length ? clsEntries.map(([k, v]) => `${v} ${k}`).join(" · ") : "No objects";

    document.getElementById("imgSumNearest").textContent =
      s.nearest_distance_m !== null && s.nearest_distance_m !== undefined
        ? fmtDist(s.nearest_distance_m)
        : "—";
    document.getElementById("imgSumNearestZone").textContent = s.nearest_zone_label || "No reliable depth";
    document.getElementById("imgSumMedFar").textContent = `${s.medium_count ?? 0} / ${s.far_count ?? 0}`;
    const alertsEl = document.getElementById("imgSumAlerts");
    alertsEl.textContent = String(s.alerts_count ?? 0);
    alertsEl.classList.toggle("is-alert", Number(s.alerts_count || 0) > 0);

    document.getElementById("imgSummaryText").textContent = s.summary_text || "";
    document.getElementById("imgOrigDims").textContent = `${m.width}×${m.height}`;
    document.getElementById("imgProcTime").textContent = `${m.processing_ms} ms`;
    document.getElementById("imgOrigPreview").src = data.urls.original_url;
    document.getElementById("imgAnnPreview").src = data.urls.annotated_url;
    document.getElementById("imgDownloadBtn").href = data.urls.download_url;
    document.getElementById("imgSourceTag").textContent =
      data.source_label === "demonstration_sample" ? "Input: Generated demonstration sample" : "Input: User upload";

    renderDistanceViz(
      document.getElementById("imgDistViz"),
      dets.map((d) => ({
        id: d.id,
        label: d.label,
        distance_m: d.distance_m,
        zone_hex: d.zone_hex,
        reliability_note: d.reliability_note,
      }))
    );

    const tbody = document.getElementById("imgTableBody");
    const empty = document.getElementById("imgEmptyState");
    tbody.innerHTML = "";
    if (dets.length === 0) {
      empty.classList.remove("hidden");
    } else {
      empty.classList.add("hidden");
      dets.forEach((d) => {
        const tr = document.createElement("tr");
        const distStr = d.distance_m !== null && d.distance_m !== undefined
          ? fmtDist(d.distance_m)
          : (d.reliability_note || "Distance not reliable");
        tr.innerHTML = `
          <td class="mono tabular">${escapeHtml(d.id)}</td>
          <td><strong>${escapeHtml(d.label)}</strong></td>
          <td class="mono tabular">${(Number(d.confidence) * 100).toFixed(0)}%</td>
          <td class="mono tabular">${Number(d.box_width_px).toFixed(0)} px</td>
          <td class="mono tabular">${escapeHtml(distStr)}</td>
          <td><span class="zone-badge zone-badge-${escapeHtml(d.zone)}"><span class="zone-dot zone-dot-${escapeHtml(d.zone)}"></span>${escapeHtml(d.zone_label)}</span></td>
        `;
        tbody.appendChild(tr);
      });
    }

    const alertsCnt = Number(s.alerts_count || 0);
    if (imgAlertBanner) {
      if (alertsCnt > 0) {
        const nearestDet = dets.find((d) => d.is_alert) || dets.find((d) => d.distance_m !== null && d.distance_m !== undefined);
        const detLabel = nearestDet ? `${nearestDet.label}` : "Object";
        const detDist = nearestDet && nearestDet.distance_m !== null && nearestDet.distance_m !== undefined
          ? fmtDist(nearestDet.distance_m)
          : "Very Close range";
        imgAlertBanner.classList.remove("hidden");
        imgAlertBanner.classList.add("is-live");
        imgAlertTitle.textContent = `PROXIMITY ALARM: ${detLabel} at ${detDist} (${alertsCnt} alert${alertsCnt > 1 ? "s" : ""})`;
        imgAlertDesc.textContent = "Object detected inside your Very Close proximity zone threshold.";
        syncBeepButtons();
        if (triggerSound) {
          playBeep(false, true);
          window.AeroSenseShowAlarmToast?.(
            `ALARM: ${detLabel} Very Close!`,
            `${detDist} — ${alertsCnt} proximity alert(s) detected in image.`
          );
        }
      } else {
        imgAlertBanner.classList.remove("is-live");
        imgAlertBanner.classList.add("hidden");
      }
    }

    imgResultsSection.classList.remove("hidden");
    if (data.job_id) {
      try {
        history.replaceState(null, "", `/analysis?tab=image&run=${encodeURIComponent(data.job_id)}`);
      } catch (_) {}
    }
    imgResultsSection.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function runImageRequest(url, formData) {
    clearImgError();
    imgAnalyzeBtn.disabled = true;
    imgLoadingPanel.classList.remove("hidden");
    imgResultsSection.classList.add("hidden");
    try {
      const resp = await fetch(url, { method: "POST", body: formData });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `Image analysis failed (${resp.status})`);
      renderImageResult(data);
    } catch (err) {
      showImgError(err.message || "Image analysis failed.");
    } finally {
      imgAnalyzeBtn.disabled = false;
      imgLoadingPanel.classList.add("hidden");
    }
  }

  imgForm.addEventListener("submit", (e) => {
    e.preventDefault();
    window.AeroSenseUnlockAudio?.();
    if (!selectedImgFile) {
      showImgError("Select a JPG, JPEG, PNG, or WEBP image first.");
      return;
    }
    const fd = new FormData();
    fd.append("file", selectedImgFile);
    fd.append("focal_length_px", String(Number(imgFocalInput.value) || 800));
    runImageRequest("/api/analyze/image", fd);
  });

  document.querySelectorAll("[data-sample-img]").forEach((btn) => {
    btn.addEventListener("click", () => {
      window.AeroSenseUnlockAudio?.();
      const fd = new FormData();
      fd.append("focal_length_px", String(Number(imgFocalInput.value) || 800));
      runImageRequest(`/api/samples/${encodeURIComponent(btn.dataset.sampleImg)}/analyze-image`, fd);
    });
  });

  /* ======================================================================
   * B. VIDEO ANALYSIS
   * ====================================================================== */
  const vidForm = document.getElementById("videoForm");
  const vidDropzone = document.getElementById("vidDropzone");
  const vidFileInput = document.getElementById("vidFileInput");
  const vidSelectedBadge = document.getElementById("vidSelectedBadge");
  const vidSelectedName = document.getElementById("vidSelectedName");
  const vidFocalInput = document.getElementById("vidFocalLength");
  const vidAnalyzeBtn = document.getElementById("vidAnalyzeBtn");
  const vidErrorBox = document.getElementById("vidErrorBox");
  const vidLocalPreviewWrap = document.getElementById("vidLocalPreviewWrap");
  const vidLocalPreview = document.getElementById("vidLocalPreview");
  const vidPreviewPlayBtn = document.getElementById("vidPreviewPlayBtn");
  const vidPreviewPauseBtn = document.getElementById("vidPreviewPauseBtn");

  const vidProgressPanel = document.getElementById("vidProgressPanel");
  const vidJobIdLabel = document.getElementById("vidJobIdLabel");
  const vidProgressStage = document.getElementById("vidProgressStage");
  const vidProgressPct = document.getElementById("vidProgressPct");
  const vidProgressFill = document.getElementById("vidProgressFill");
  const vidProgressDetail = document.getElementById("vidProgressDetail");

  const vidResultsSection = document.getElementById("vidResultsSection");
  const vidAlertBanner = document.getElementById("vidAlertBanner");
  const vidAlertTitle = document.getElementById("vidAlertTitle");
  const vidAlertDesc = document.getElementById("vidAlertDesc");
  const vidBeepToggleBtn = document.getElementById("vidBeepToggleBtn");
  const vidTestBeepBtn = document.getElementById("vidTestBeepBtn");
  const vidOrigOut = document.getElementById("vidOrigOut");
  const vidProcOut = document.getElementById("vidProcOut");
  const vidSyncPlayBtn = document.getElementById("vidSyncPlayBtn");

  let selectedVidFile = null;
  let vidPollTimer = null;
  let vidTracks = [];
  let vidFilter = "all";
  let vidAlertIntervals = [];
  let vidLastAlertIdx = -1;
  let vidTotalAlerts = 0;
  let vidLiveAlertCountSeen = 0;
  let vidLastLiveAlarmMs = 0;
  const vidLiveProcessingAlert = document.getElementById("vidLiveProcessingAlert");
  const vidLiveAlertTitle = document.getElementById("vidLiveAlertTitle");
  const vidLiveAlertDesc = document.getElementById("vidLiveAlertDesc");

  syncBeepButtons();
  vidBeepToggleBtn.addEventListener("click", () => {
    window.AeroSenseUnlockAudio?.();
    beepEnabled = !beepEnabled;
    syncBeepButtons();
  });
  vidTestBeepBtn.addEventListener("click", () => playBeep(true, true));

  vidPreviewPlayBtn.addEventListener("click", () => vidLocalPreview.play().catch(() => {}));
  vidPreviewPauseBtn.addEventListener("click", () => vidLocalPreview.pause());

  vidSyncPlayBtn.addEventListener("click", () => {
    if (vidProcOut.paused) {
      vidOrigOut.currentTime = vidProcOut.currentTime;
      vidOrigOut.play().catch(() => {});
      vidProcOut.play().catch(() => {});
    } else {
      vidOrigOut.pause();
      vidProcOut.pause();
    }
  });

  function showVidError(msg) {
    vidErrorBox.textContent = msg;
    vidErrorBox.classList.remove("hidden");
  }
  function clearVidError() {
    vidErrorBox.textContent = "";
    vidErrorBox.classList.add("hidden");
  }

  function setSelectedVid(file) {
    clearVidError();
    if (!file) {
      selectedVidFile = null;
      vidSelectedBadge.classList.add("hidden");
      vidLocalPreviewWrap.classList.add("hidden");
      return;
    }
    if (!/\.(mp4|avi|mov|mkv)$/i.test(file.name)) {
      selectedVidFile = null;
      vidFileInput.value = "";
      vidSelectedBadge.classList.add("hidden");
      showVidError("Unsupported format. Upload MP4, AVI, MOV, or MKV.");
      return;
    }
    selectedVidFile = file;
    vidSelectedName.textContent = file.name;
    vidSelectedBadge.classList.remove("hidden");
    try {
      vidLocalPreview.src = URL.createObjectURL(file);
      vidLocalPreviewWrap.classList.remove("hidden");
    } catch (_) {}
  }

  vidFileInput.addEventListener("change", () => {
    window.AeroSenseUnlockAudio?.();
    setSelectedVid(vidFileInput.files?.[0] || null);
  });
  ["dragenter", "dragover"].forEach((e) =>
    vidDropzone.addEventListener(e, (ev) => { ev.preventDefault(); vidDropzone.classList.add("dragover"); })
  );
  ["dragleave", "drop"].forEach((e) =>
    vidDropzone.addEventListener(e, (ev) => { ev.preventDefault(); vidDropzone.classList.remove("dragover"); })
  );
  vidDropzone.addEventListener("drop", (ev) => {
    const f = ev.dataTransfer?.files?.[0];
    if (f) setSelectedVid(f);
  });

  function renderVidTable() {
    const tbody = document.getElementById("vidTableBody");
    const empty = document.getElementById("vidEmptyState");
    const rows = vidTracks.filter((r) => vidFilter === "all" || r.zone === vidFilter);
    tbody.innerHTML = "";
    if (rows.length === 0) {
      empty.classList.remove("hidden");
      return;
    }
    empty.classList.add("hidden");
    rows.forEach((r) => {
      const tr = document.createElement("tr");
      tr.className = "clickable-row";
      const nearestStr = r.nearest_distance_m !== null && r.nearest_distance_m !== undefined
        ? fmtDist(r.nearest_distance_m)
        : "Distance not reliable";
      const avgStr = r.avg_distance_m !== null && r.avg_distance_m !== undefined
        ? fmtDist(r.avg_distance_m)
        : "—";
      tr.innerHTML = `
        <td class="mono tabular">#${escapeHtml(r.track_id)}</td>
        <td><strong>${escapeHtml(r.label)}</strong></td>
        <td class="mono tabular">${escapeHtml(nearestStr)}</td>
        <td class="mono tabular">${escapeHtml(avgStr)}</td>
        <td><span class="zone-badge zone-badge-${escapeHtml(r.zone)}"><span class="zone-dot zone-dot-${escapeHtml(r.zone)}"></span>${escapeHtml(r.zone_label)}</span></td>
        <td class="mono tabular">${escapeHtml(r.frames_seen)}</td>
        <td class="mono tabular">${(Number(r.peak_confidence) * 100).toFixed(0)}%</td>
      `;
      tr.addEventListener("click", () => {
        const t = Math.max(0, Number(r.nearest_timestamp_s || 0));
        vidOrigOut.currentTime = t;
        vidProcOut.currentTime = t;
        vidProcOut.scrollIntoView({ behavior: "smooth", block: "center" });
      });
      tbody.appendChild(tr);
    });
  }

  document.querySelectorAll("[data-vid-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      vidFilter = btn.dataset.vidFilter || "all";
      document.querySelectorAll("[data-vid-filter]").forEach((b) => b.classList.toggle("active", b === btn));
      renderVidTable();
    });
  });

  function renderVidCompleted(job) {
    const res = job.result;
    const s = res.summary || {};
    const m = res.metadata || {};
    const dl = res.downloads || {};

    vidTracks = Array.isArray(res.tracks) ? res.tracks : [];
    vidAlertIntervals = Array.isArray(res.alert_intervals) ? res.alert_intervals : [];
    vidTotalAlerts = Number(s.alerts_count || 0);
    vidLastAlertIdx = -1;

    document.getElementById("vidSumTracked").textContent = String(s.objects_tracked ?? 0);
    document.getElementById("vidSumTotalDet").textContent = `${s.total_detections ?? 0} confirmed frame detections`;
    const alertsEl = document.getElementById("vidSumAlerts");
    alertsEl.textContent = String(vidTotalAlerts);
    alertsEl.classList.toggle("is-alert", vidTotalAlerts > 0);
    document.getElementById("vidSumMedFar").textContent = `${s.medium_count ?? 0} / ${s.far_count ?? 0}`;
    document.getElementById("vidSumFps").textContent = m.processing_fps ? `${m.processing_fps}` : "—";
    const clsEntries = Object.entries(res.class_counts || {});
    document.getElementById("vidSumClasses").textContent =
      clsEntries.length ? clsEntries.map(([k, v]) => `${k}:${v}`).join(" · ") : "No tracks";

    vidOrigOut.src = dl.input_video_url || `/api/jobs/${job.job_id}/input`;
    vidProcOut.src = dl.video_url || `/api/jobs/${job.job_id}/video`;
    document.getElementById("vidDownloadMp4Btn").href = `${dl.video_url}?download=1`;
    document.getElementById("vidDownloadCsvBtn").href = dl.csv_url;

    document.getElementById("vidMetaBar").innerHTML = [
      `Frames: ${m.frames_processed}`,
      `Source: ${m.width}×${m.height} @ ${m.fps} fps`,
      `Processing: ${m.processing_time_s}s (${m.processing_fps} FPS)`,
      `Encoder: ${m.encoder}`,
      `Model: ${m.model} + ByteTrack`,
    ]
      .map((t) => `<span>${escapeHtml(t)}</span>`)
      .join("");

    renderDistanceViz(
      document.getElementById("vidDistViz"),
      vidTracks.map((t) => ({
        id: `#${t.track_id}`,
        label: t.label,
        distance_m: t.nearest_distance_m,
        zone_hex: t.zone_hex,
        reliability_note: t.reliability_note,
      }))
    );

    vidFilter = "all";
    document.querySelectorAll("[data-vid-filter]").forEach((b) => b.classList.toggle("active", b.dataset.vidFilter === "all"));
    renderVidTable();

    if (vidTotalAlerts > 0) {
      vidAlertBanner.classList.remove("hidden");
      vidAlertBanner.classList.add("is-live");
      const nearestTrack = vidTracks.find((t) => t.is_alert) || vidTracks[0];
      const tLbl = nearestTrack ? `${nearestTrack.label} #${nearestTrack.track_id}` : "Object";
      const tDist = nearestTrack && nearestTrack.nearest_distance_m != null
        ? fmtDist(nearestTrack.nearest_distance_m)
        : "Very Close range";
      vidAlertTitle.textContent = `PROXIMITY ALARM: ${tLbl} at ${tDist} (${vidTotalAlerts} tracked alert${vidTotalAlerts > 1 ? "s" : ""})`;
      const vcMax = window.AeroSenseZoneLimits ? window.AeroSenseZoneLimits().veryCloseMaxM : 5;
      vidAlertDesc.textContent = `Play video to hear alarm during Very Close (0–${fmtDist(vcMax, { prefix: "", decimals: 1 })}) intervals.`;
      playBeep(false, true);
      window.AeroSenseShowAlarmToast?.(
        `VIDEO ALARM: ${tLbl} Very Close!`,
        `${tDist} — ${vidTotalAlerts} proximity alert(s) detected in video.`
      );
    } else {
      vidAlertBanner.classList.remove("is-live");
      vidAlertBanner.classList.add("hidden");
    }

    vidResultsSection.classList.remove("hidden");
    vidResultsSection.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  vidProcOut.addEventListener("timeupdate", () => {
    if (!vidAlertIntervals.length) return;
    const t = vidProcOut.currentTime;
    const idx = vidAlertIntervals.findIndex((iv) => t >= iv.start_s && t <= iv.end_s + 0.12);
    if (idx >= 0) {
      const iv = vidAlertIntervals[idx];
      vidAlertBanner.classList.remove("hidden");
      vidAlertBanner.classList.add("is-live");
      vidAlertTitle.textContent = `ACTIVE ALERT — ${fmtDist(iv.min_distance_m)}`;
      vidAlertDesc.textContent = `Track ID(s): ${iv.track_ids.map((x) => `#${x}`).join(", ")} at ${t.toFixed(2)}s`;
      if (idx !== vidLastAlertIdx && !vidProcOut.paused) {
        vidLastAlertIdx = idx;
        playBeep();
      }
    } else {
      vidLastAlertIdx = -1;
      vidAlertBanner.classList.remove("is-live");
    }
  });

  async function pollVideoJob(jobId) {
    try {
      const resp = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`, { cache: "no-store" });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || "Job status error");

      const pct = Math.max(0, Math.min(100, Number(data.progress || 0)));
      vidJobIdLabel.textContent = `JOB ${jobId}`;
      vidProgressStage.textContent = data.stage || "Processing";
      vidProgressPct.textContent = `${Math.round(pct)}%`;
      vidProgressFill.style.width = `${pct}%`;
      vidProgressDetail.textContent = `${data.message || ""} · ${data.elapsed_s}s elapsed`;

      if (data.status === "completed") {
        vidAnalyzeBtn.disabled = false;
        vidAnalyzeBtn.textContent = "Start Video Analysis";
        vidLiveProcessingAlert?.classList.add("hidden");
        try {
          history.replaceState(null, "", `/analysis?tab=video&run=${encodeURIComponent(jobId)}`);
        } catch (_) {}
        renderVidCompleted(data);
        return;
      }
      // INSTANT real-time alarm WHILE video is still processing (zero waiting for finish or Settings!)
      const liveCount = Number(data.live_alerts_count || 0);
      if (liveCount > vidLiveAlertCountSeen) {
        vidLiveAlertCountSeen = liveCount;
        const lbl = data.live_alert_label || "Object";
        const distTxt = data.live_nearest_m != null ? fmtDist(data.live_nearest_m) : "Very Close range";
        if (vidLiveProcessingAlert) {
          vidLiveProcessingAlert.classList.remove("hidden");
          vidLiveAlertTitle.textContent = `LIVE ALARM: ${lbl} at ${distTxt}`;
          vidLiveAlertDesc.textContent = `Closest object detected in ${liveCount} frame(s) so far — alarm triggered automatically.`;
        }
        if (Date.now() - vidLastLiveAlarmMs > 2400) {
          vidLastLiveAlarmMs = Date.now();
          if (beepEnabled) playBeep(true, true);
          window.AeroSenseShowAlarmToast?.(
            `LIVE ALARM: ${lbl} Very Close!`,
            `Detected at ${distTxt} while processing video.`
          );
        }
      }
      if (data.status === "failed") {
        vidAnalyzeBtn.disabled = false;
        vidAnalyzeBtn.textContent = "Start Video Analysis";
        vidProgressPanel.classList.add("hidden");
        vidLiveProcessingAlert?.classList.add("hidden");
        showVidError(data.error || "Video processing failed.");
        return;
      }
      vidPollTimer = setTimeout(() => pollVideoJob(jobId), 450);
    } catch (err) {
      vidAnalyzeBtn.disabled = false;
      vidAnalyzeBtn.textContent = "Start Video Analysis";
      showVidError(err.message || "Connection lost.");
    }
  }

  async function startVideoJob(url, formData) {
    clearVidError();
    if (vidPollTimer) clearTimeout(vidPollTimer);
    window.AeroSenseUnlockAudio?.();
    vidLiveAlertCountSeen = 0;
    vidLastLiveAlarmMs = 0;
    vidLiveProcessingAlert?.classList.add("hidden");
    vidAnalyzeBtn.disabled = true;
    vidAnalyzeBtn.textContent = "Starting...";
    vidResultsSection.classList.add("hidden");
    vidProgressPanel.classList.remove("hidden");
    try {
      const resp = await fetch(url, { method: "POST", body: formData });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || "Upload failed.");
      vidAnalyzeBtn.textContent = "Processing...";
      pollVideoJob(data.job_id);
    } catch (err) {
      vidAnalyzeBtn.disabled = false;
      vidAnalyzeBtn.textContent = "Start Video Analysis";
      vidProgressPanel.classList.add("hidden");
      showVidError(err.message || "Could not start video job.");
    }
  }

  vidForm.addEventListener("submit", (e) => {
    e.preventDefault();
    window.AeroSenseUnlockAudio?.();
    if (!selectedVidFile) {
      showVidError("Select an MP4, AVI, MOV, or MKV video first.");
      return;
    }
    const fd = new FormData();
    fd.append("file", selectedVidFile);
    fd.append("focal_length_px", String(Number(vidFocalInput.value) || 800));
    startVideoJob("/api/process", fd);
  });

  document.querySelectorAll("[data-sample-vid]").forEach((btn) => {
    btn.addEventListener("click", () => {
      window.AeroSenseUnlockAudio?.();
      const fd = new FormData();
      fd.append("focal_length_px", String(Number(vidFocalInput.value) || 800));
      startVideoJob(`/api/samples/${encodeURIComponent(btn.dataset.sampleVid)}/process-video`, fd);
    });
  });

  // Handle deep-links from Sample Gallery AND refresh persistence (?run=<id>)
  const params = new URLSearchParams(window.location.search);
  const qTab = params.get("tab");
  const qSample = params.get("sample");
  const qRun = params.get("run");
  if (qTab === "video") switchTab("video");
  else switchTab("image");

  if (qRun) {
    fetch(`/api/runs/${encodeURIComponent(qRun)}`, { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((saved) => {
        if (!saved || !saved.result) return;
        if (saved.run_type === "video") {
          switchTab("video");
          vidProgressPanel.classList.add("hidden");
          renderVidCompleted({ job_id: saved.job_id, filename: saved.filename, result: saved.result });
        } else {
          switchTab("image");
          renderImageResult(saved.result, false);
        }
      })
      .catch(() => {});
  } else if (qSample) {
    const fd = new FormData();
    fd.append("focal_length_px", String(getDefaultFocal()));
    if (qTab === "video") {
      startVideoJob(`/api/samples/${encodeURIComponent(qSample)}/process-video`, fd);
    } else {
      runImageRequest(`/api/samples/${encodeURIComponent(qSample)}/analyze-image`, fd);
    }
  }
})();

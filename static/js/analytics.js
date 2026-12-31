/* AeroSense — Upload-Only Analytics Console (Trajectory Heatmap, 180° Distance Radar, Timeline, Dwell & Alerts)
 * Never loads demonstration samples. Every plot renders strictly real telemetry from uploaded runs. */
(function () {
  const boot = window.AeroSenseAnalyticsBoot || {};
  const runs = Array.isArray(boot.runs) ? boot.runs : [];
  const allAlerts = Array.isArray(boot.alerts) ? boot.alerts : [];
  const runSelect = document.getElementById("analyticsRunSelect");
  const mediaVideo = document.getElementById("analyticsVideo");
  const mediaImage = document.getElementById("analyticsImage");
  const mediaEmpty = document.getElementById("analyticsMediaEmpty");
  const mediaBadge = document.getElementById("analyticsMediaBadge");
  const hudNearest = document.getElementById("analyticsHudNearest");
  const hudTime = document.getElementById("analyticsHudTime");
  const dlMediaBtn = document.getElementById("analyticsDlMedia");
  const dlCsvBtn = document.getElementById("analyticsDlCsv");

  const heatmapCanvas = document.getElementById("heatmapCanvas");
  const heatmapEmpty = document.getElementById("heatmapEmpty");
  const radarCanvas = document.getElementById("radarCanvas");
  const radarStatusEl = document.getElementById("radarStatusText");
  const radarAngleEl = document.getElementById("radarAngleText");
  const radarDistEl = document.getElementById("radarDistText");
  const radarSearchInput = document.getElementById("radarSearchInput");
  const radarClassFilter = document.getElementById("radarClassFilter");
  const radarTargetPills = document.getElementById("radarTargetPills");
  const radarMatchesStrip = document.getElementById("radarMatchesStrip");

  const isLight = () => document.documentElement.getAttribute("data-theme") === "light";
  const cssVar = (name, fb) =>
    getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fb;
  const fmtDist = (m, opts) =>
    window.AeroSenseFormatDist ? window.AeroSenseFormatDist(m, opts) : (m != null ? `approx. ${Number(m).toFixed(2)} m` : "—");
  const zoneLimits = () =>
    window.AeroSenseZoneLimits ? window.AeroSenseZoneLimits() : { veryCloseMaxM: 5.0, mediumMaxM: 15.0 };

  const ZONE_HEX = {
    very_close: "#ef4444",
    medium: "#f59e0b",
    far: "#10b981",
    unreliable: "#64748b",
  };

  let charts = [];
  let activeTelemetry = null;
  let radarSweepAngle = 30;
  let radarDir = 1;
  let radarAnimId = null;
  let currentRadarTime = 0;
  let radarFilterQuery = "all";
  let radarLockedTrackId = null;
  let lastPlottedBlips = [];

  function matchesRadarFilter(item) {
    const q = (radarFilterQuery || "all").trim().toLowerCase();
    if (!q || q === "all") return true;
    const lbl = String(item.label || "").toLowerCase();
    const tid = String(item.track_id || "").toLowerCase();
    return lbl.includes(q) || tid === q || `#${tid}` === q;
  }

  function populateRadarObjectFilters(tel) {
    if (!radarClassFilter && !radarTargetPills) return;
    const seen = new Map();
    const frames = (tel && Array.isArray(tel.radar_frames)) ? tel.radar_frames : [];
    frames.forEach((fr) => {
      (fr.items || []).forEach((it) => {
        const lbl = String(it.label || "").trim();
        if (lbl) seen.set(lbl.toLowerCase(), { label: lbl, count: (seen.get(lbl.toLowerCase())?.count || 0) + 1 });
      });
    });

    const entries = [...seen.entries()].sort((a, b) => a[1].label.localeCompare(b[1].label));
    if (radarClassFilter) {
      radarClassFilter.innerHTML = '<option value="all">All Objects</option>';
      entries.forEach(([key, info]) => {
        const opt = document.createElement("option");
        opt.value = key;
        opt.textContent = info.label;
        radarClassFilter.appendChild(opt);
      });
      radarClassFilter.value = "all";
    }
    if (radarTargetPills) {
      if (!entries.length) {
        radarTargetPills.innerHTML = "";
        radarTargetPills.classList.add("hidden");
      } else {
        radarTargetPills.classList.remove("hidden");
        const pills = [`<button type="button" class="radar-pill active" data-radar-obj="all">All</button>`];
        entries.forEach(([key, info]) => {
          pills.push(`<button type="button" class="radar-pill" data-radar-obj="${key}">${info.label}</button>`);
        });
        radarTargetPills.innerHTML = pills.join("");
        radarTargetPills.querySelectorAll("[data-radar-obj]").forEach((btn) => {
          btn.addEventListener("click", () => {
            setRadarFilter(btn.dataset.radarObj || "all", true);
          });
        });
      }
    }
    radarFilterQuery = "all";
    radarLockedTrackId = null;
    if (radarSearchInput) radarSearchInput.value = "";
  }

  function setRadarFilter(query, syncDropdown = false) {
    radarFilterQuery = (query || "all").trim().toLowerCase() || "all";
    radarLockedTrackId = null;
    if (syncDropdown && radarClassFilter) {
      const hasOpt = [...radarClassFilter.options].some((o) => o.value === radarFilterQuery);
      radarClassFilter.value = hasOpt ? radarFilterQuery : "all";
    }
    if (syncDropdown && radarSearchInput) {
      radarSearchInput.value = radarFilterQuery === "all" ? "" : radarFilterQuery;
    }
    if (radarTargetPills) {
      radarTargetPills.querySelectorAll("[data-radar-obj]").forEach((btn) => {
        btn.classList.toggle("active", (btn.dataset.radarObj || "all") === radarFilterQuery);
      });
    }
  }

  radarClassFilter?.addEventListener("change", () => setRadarFilter(radarClassFilter.value, true));
  radarSearchInput?.addEventListener("input", () => {
    const val = radarSearchInput.value.trim().toLowerCase();
    setRadarFilter(val || "all", false);
  });

  radarCanvas?.addEventListener("click", (ev) => {
    if (!lastPlottedBlips.length) return;
    const rect = radarCanvas.getBoundingClientRect();
    const mx = (ev.clientX - rect.left) * (radarCanvas.width / Math.max(1, rect.width));
    const my = (ev.clientY - rect.top) * (radarCanvas.height / Math.max(1, rect.height));
    let closest = null;
    let bestD = 22;
    lastPlottedBlips.forEach((b) => {
      const dist = Math.hypot(b.x - mx, b.y - my);
      if (dist < bestD) { bestD = dist; closest = b; }
    });
    if (closest) {
      radarLockedTrackId = String(closest.item.track_id);
      setRadarFilter(String(closest.item.label || "").toLowerCase(), true);
      radarLockedTrackId = String(closest.item.track_id);
    }
  });

  function destroyCharts() {
    charts.forEach((c) => { try { c.destroy(); } catch (_) {} });
    charts = [];
  }

  function toggleEmpty(canvasId, emptyId, isEmpty) {
    document.getElementById(canvasId)?.classList.toggle("hidden", isEmpty);
    document.getElementById(emptyId)?.classList.toggle("hidden", !isEmpty);
  }

  /* ---------------- Trajectory Heatmap (real bounding-box centers) ---------------- */
  function drawHeatmap(points) {
    if (!heatmapCanvas) return;
    const ctx = heatmapCanvas.getContext("2d");
    const rect = heatmapCanvas.getBoundingClientRect();
    const w = Math.max(240, Math.round(rect.width || 360));
    const h = Math.max(150, Math.round(rect.height || 180));
    heatmapCanvas.width = w;
    heatmapCanvas.height = h;
    ctx.clearRect(0, 0, w, h);

    // Subtle dark tactical grid
    ctx.fillStyle = isLight() ? "#f1f5f9" : "#0a1020";
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = isLight() ? "rgba(15,23,42,0.08)" : "rgba(148,163,220,0.10)";
    ctx.lineWidth = 1;
    for (let x = 0; x <= w; x += Math.round(w / 8)) {
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
    }
    for (let y = 0; y <= h; y += Math.round(h / 5)) {
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
    }

    if (!points || points.length === 0) {
      heatmapEmpty?.classList.remove("hidden");
      return;
    }
    heatmapEmpty?.classList.add("hidden");

    // Accumulate alpha heat on offscreen buffer
    const off = document.createElement("canvas");
    off.width = w;
    off.height = h;
    const octx = off.getContext("2d");
    const radius = Math.max(20, Math.min(36, Math.round(w / 11)));
    octx.globalCompositeOperation = "lighter";

    const intensity = points.length <= 25
      ? 0.62
      : Math.max(0.08, Math.min(0.45, 3.2 / Math.sqrt(points.length)));
    points.forEach(([nx, ny]) => {
      const px = nx * w;
      const py = ny * h;
      const g = octx.createRadialGradient(px, py, 0, px, py, radius);
      g.addColorStop(0, `rgba(255, 255, 255, ${intensity})`);
      g.addColorStop(0.45, `rgba(255, 255, 255, ${intensity * 0.45})`);
      g.addColorStop(1, "rgba(255, 255, 255, 0)");
      octx.fillStyle = g;
      octx.fillRect(px - radius, py - radius, radius * 2, radius * 2);
    });

    // Colorize density map (blue -> cyan -> yellow -> red)
    const img = octx.getImageData(0, 0, w, h);
    const data = img.data;
    for (let i = 0; i < data.length; i += 4) {
      const v = data[i + 3]; // alpha accumulates true density (0..255)
      if (v < 8) { data[i + 3] = 0; continue; }
      const t = Math.min(1, v / 245);
      let r = 0, g = 0, b = 0;
      if (t < 0.35) {
        const k = t / 0.35;
        r = 0; g = Math.round(140 * k + 60); b = Math.round(255);
      } else if (t < 0.65) {
        const k = (t - 0.35) / 0.3;
        r = Math.round(255 * k); g = Math.round(200 + 55 * k); b = Math.round(255 * (1 - k));
      } else {
        const k = (t - 0.65) / 0.35;
        r = 255; g = Math.round(255 * (1 - k)); b = 0;
      }
      data[i] = r;
      data[i + 1] = g;
      data[i + 2] = b;
      data[i + 3] = Math.round(Math.min(235, 35 + t * 200));
    }
    octx.putImageData(img, 0, 0);
    ctx.drawImage(off, 0, 0);
  }

  /* ---------------- 180° Polar Distance Radar (Reference 2 inspired) ---------------- */
  function getActiveRadarItems(tSec) {
    if (!activeTelemetry || !Array.isArray(activeTelemetry.radar_frames) || !activeTelemetry.radar_frames.length) {
      return [];
    }
    const frames = activeTelemetry.radar_frames;
    let best = frames[0];
    let bestDiff = Math.abs(frames[0].t - tSec);
    for (let i = 1; i < frames.length; i++) {
      const d = Math.abs(frames[i].t - tSec);
      if (d < bestDiff) { bestDiff = d; best = frames[i]; }
    }
    return best.items || [];
  }

  function drawRadar() {
    if (!radarCanvas) return;
    const ctx = radarCanvas.getContext("2d");
    const rect = radarCanvas.getBoundingClientRect();
    const w = Math.max(280, Math.round(rect.width || 460));
    const h = Math.max(210, Math.round(rect.height || 260));
    if (radarCanvas.width !== w || radarCanvas.height !== h) {
      radarCanvas.width = w;
      radarCanvas.height = h;
    }

    const cx = w / 2;
    const cy = h - 22;
    const maxR = Math.min(w * 0.45, h - 42);
    const { veryCloseMaxM, mediumMaxM } = zoneLimits();
    const maxDistM = Math.max(20, mediumMaxM + 10);

    // Background
    ctx.fillStyle = isLight() ? "#0f172a" : "#070d16";
    ctx.fillRect(0, 0, w, h);

    // Concentric range arcs
    const rings = [
      { m: veryCloseMaxM, color: "rgba(239, 68, 68, 0.55)" },
      { m: mediumMaxM, color: "rgba(245, 158, 11, 0.48)" },
      { m: maxDistM, color: "rgba(16, 185, 129, 0.45)" },
    ];
    const distToR = (m) => {
      if (m <= veryCloseMaxM) return (m / Math.max(0.5, veryCloseMaxM)) * (maxR * 0.32);
      if (m <= mediumMaxM) return maxR * 0.32 + ((m - veryCloseMaxM) / Math.max(0.5, mediumMaxM - veryCloseMaxM)) * (maxR * 0.36);
      return Math.min(maxR, maxR * 0.68 + ((m - mediumMaxM) / Math.max(1, maxDistM - mediumMaxM)) * (maxR * 0.32));
    };

    ctx.font = '600 10px "JetBrains Mono", monospace';
    rings.forEach((ring) => {
      const r = distToR(ring.m);
      ctx.beginPath();
      ctx.arc(cx, cy, r, Math.PI, 0, false);
      ctx.strokeStyle = ring.color;
      ctx.lineWidth = 1.25;
      ctx.stroke();

      ctx.fillStyle = "rgba(148, 255, 180, 0.78)";
      const label = window.AeroSenseUnitLabel && window.AeroSenseUnitLabel() === "ft"
        ? `${(ring.m * 3.28084).toFixed(0)} ft`
        : `${ring.m.toFixed(0)} m`;
      ctx.fillText(label, cx + r - 28, cy - 5);
    });

    // Angle radial spokes (30° to 150°)
    ctx.strokeStyle = "rgba(34, 197, 94, 0.25)";
    ctx.lineWidth = 1;
    [30, 60, 90, 120, 150].forEach((deg) => {
      const rad = (deg * Math.PI) / 180;
      const tx = cx + Math.cos(rad) * maxR;
      const ty = cy - Math.sin(rad) * maxR;
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(tx, ty);
      ctx.stroke();

      const lx = cx + Math.cos(rad) * (maxR + 14) - 10;
      const ly = cy - Math.sin(rad) * (maxR + 14) + 4;
      ctx.fillStyle = "#4ade80";
      ctx.fillText(`${deg}°`, lx, ly);
    });

    // Sweeping beam wedge
    const sweepRad = (radarSweepAngle * Math.PI) / 180;
    const beamSpread = 0.22;
    const grad = ctx.createRadialGradient(cx, cy, 4, cx, cy, maxR);
    grad.addColorStop(0, "rgba(34, 197, 94, 0.36)");
    grad.addColorStop(1, "rgba(34, 197, 94, 0.03)");
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.arc(cx, cy, maxR, -sweepRad - beamSpread, -sweepRad, false);
    ctx.closePath();
    ctx.fillStyle = grad;
    ctx.fill();

    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(cx + Math.cos(sweepRad) * maxR, cy - Math.sin(sweepRad) * maxR);
    ctx.strokeStyle = "rgba(74, 222, 128, 0.85)";
    ctx.lineWidth = 2;
    ctx.stroke();

    // Real detected objects plotted by horizontal angle & approx. distance (supports object-name lock filter!)
    const allItems = getActiveRadarItems(currentRadarTime);
    const isFiltering = radarFilterQuery && radarFilterQuery !== "all";
    const matchedItems = allItems.filter(matchesRadarFilter);
    const plotted = [];
    let focusItem = null;

    allItems.forEach((it) => {
      const isMatch = matchesRadarFilter(it);
      const isLocked = radarLockedTrackId && String(it.track_id) === radarLockedTrackId;
      const angRad = (Number(it.angle_deg) * Math.PI) / 180;
      const d = it.distance_m != null ? Number(it.distance_m) : maxDistM * 0.92;
      const r = distToR(d);
      const bx = cx + Math.cos(angRad) * r;
      const by = cy - Math.sin(angRad) * r;
      const col = ZONE_HEX[it.zone] || "#64748b";
      plotted.push({ x: bx, y: by, item: it });

      if (isMatch) {
        if (isLocked) {
          focusItem = it;
        } else if (!focusItem && it.distance_m != null) {
          focusItem = it;
        } else if (
          focusItem &&
          !(radarLockedTrackId && String(focusItem.track_id) === radarLockedTrackId) &&
          it.distance_m != null &&
          (focusItem.distance_m == null || Number(it.distance_m) < Number(focusItem.distance_m))
        ) {
          focusItem = it;
        }
      }

      // Dim non-matching blips cleanly when filtering by object name
      ctx.save();
      ctx.globalAlpha = isFiltering && !isMatch ? 0.16 : 1.0;

      // Line echo
      ctx.beginPath();
      ctx.moveTo(bx, by);
      ctx.lineTo(cx + Math.cos(angRad) * maxR, cy - Math.sin(angRad) * maxR);
      ctx.strokeStyle = isMatch && isFiltering ? col : (it.zone === "very_close" ? "rgba(239,68,68,0.45)" : "rgba(245,158,11,0.2)");
      ctx.lineWidth = isMatch && isFiltering ? 2.6 : 2;
      ctx.stroke();

      // Target-lock crosshair ring when filtering or locked
      if ((isFiltering && isMatch) || isLocked) {
        ctx.beginPath();
        ctx.arc(bx, by, isLocked ? 14 : 11, 0, Math.PI * 2);
        ctx.strokeStyle = isLocked ? "#4ade80" : col;
        ctx.lineWidth = 1.6;
        ctx.stroke();
      }

      // Blip dot
      ctx.beginPath();
      ctx.arc(bx, by, isLocked ? 7.5 : (it.is_alert ? 6.5 : 5), 0, Math.PI * 2);
      ctx.fillStyle = col;
      ctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 1.2;
      ctx.stroke();

      // Inline distance label right beside matched blips when filtered/locked!
      if ((isFiltering && isMatch) || isLocked) {
        const tag = it.distance_m != null
          ? `${it.label} ${fmtDist(it.distance_m, { prefix: "", decimals: 1 })}`
          : `${it.label} (N/A)`;
        ctx.font = '700 10px "JetBrains Mono", monospace';
        const tw = ctx.measureText(tag).width + 8;
        const tx = Math.min(w - tw - 4, Math.max(4, bx + 10));
        const ty = Math.max(14, by - 8);
        ctx.fillStyle = "rgba(5, 10, 20, 0.88)";
        ctx.fillRect(tx, ty - 11, tw, 15);
        ctx.strokeStyle = col;
        ctx.lineWidth = 1;
        ctx.strokeRect(tx, ty - 11, tw, 15);
        ctx.fillStyle = "#ffffff";
        ctx.fillText(tag, tx + 4, ty);
      }
      ctx.restore();
    });
    lastPlottedBlips = plotted;

    if (isFiltering && matchedItems.length === 0) {
      radarStatusEl.textContent = `"${radarFilterQuery}" not found`;
      radarStatusEl.style.color = "#f87171";
      radarAngleEl.textContent = "Angle: —";
      radarDistEl.textContent = "Distance: —";
    } else if (focusItem) {
      const cntTxt = isFiltering ? ` (${matchedItems.length} found)` : "";
      radarStatusEl.textContent = focusItem.is_alert
        ? `ALERT: ${focusItem.label}${cntTxt}`
        : `Object: ${focusItem.label}${cntTxt}`;
      radarStatusEl.style.color = focusItem.is_alert ? "#f87171" : "#4ade80";
      radarAngleEl.textContent = `Angle: ${Math.round(focusItem.angle_deg)}°`;
      radarDistEl.textContent = focusItem.distance_m != null
        ? `Distance: ${fmtDist(focusItem.distance_m, { prefix: "approx. ", decimals: 1 })}`
        : "Distance: N/A (edge/partial)";
    } else if (allItems.length > 0) {
      radarStatusEl.textContent = `${allItems.length} detected (edge/unreliable depth)`;
      radarStatusEl.style.color = "#cbd5e1";
      radarAngleEl.textContent = `Angle: ${Math.round(allItems[0].angle_deg)}°`;
      radarDistEl.textContent = "Distance: N/A";
    } else {
      radarStatusEl.textContent = runs.length ? "Object: Clear" : "No data yet";
      radarStatusEl.style.color = "#4ade80";
      radarAngleEl.textContent = "Angle: —";
      radarDistEl.textContent = "Distance: —";
    }

    // Show clickable list of exact matching objects & distances when filtered
    if (radarMatchesStrip) {
      if (isFiltering && matchedItems.length > 0) {
        const sorted = [...matchedItems].sort((a, b) => (a.distance_m ?? 9999) - (b.distance_m ?? 9999));
        radarMatchesStrip.classList.remove("hidden");
        const keySig = sorted.map((s) => `${s.track_id}:${s.distance_m}:${radarLockedTrackId}`).join("|");
        if (radarMatchesStrip.dataset.sig !== keySig) {
          radarMatchesStrip.dataset.sig = keySig;
          radarMatchesStrip.innerHTML = sorted
            .map((it) => {
              const active = radarLockedTrackId && String(it.track_id) === radarLockedTrackId;
              const dTxt = it.distance_m != null ? fmtDist(it.distance_m, { prefix: "approx. ", decimals: 1 }) : "N/A";
              return `<button type="button" class="radar-match-chip ${active ? "active" : ""}" data-lock-tid="${it.track_id}">
                <strong>${it.label} #${String(it.track_id).replace(/^#/, "")}</strong> &middot; ${dTxt} &middot; ${Math.round(it.angle_deg)}&deg;
              </button>`;
            })
            .join("");
          radarMatchesStrip.querySelectorAll("[data-lock-tid]").forEach((btn) => {
            btn.addEventListener("click", () => {
              radarLockedTrackId = btn.dataset.lockTid || null;
            });
          });
        }
      } else {
        radarMatchesStrip.classList.add("hidden");
        radarMatchesStrip.dataset.sig = "";
      }
    }

    // Advance smooth sweep
    radarSweepAngle += radarDir * 1.15;
    if (radarSweepAngle >= 150) { radarSweepAngle = 150; radarDir = -1; }
    if (radarSweepAngle <= 30) { radarSweepAngle = 30; radarDir = 1; }
    radarAnimId = requestAnimationFrame(drawRadar);
  }

  /* ---------------- Render Charts for Selected Run + Alert Distribution ---------------- */
  function renderCharts(tel) {
    destroyCharts();
    if (typeof Chart === "undefined") return;

    const gridColor = isLight() ? "rgba(15,23,42,0.08)" : "rgba(148,163,220,0.12)";
    const tickColor = isLight() ? "#475569" : "#7f8db5";
    const legendColor = isLight() ? "#334155" : "#b8c2e0";
    const cPrimary = cssVar("--primary", "#8b5cf6");
    const cAnalog = cssVar("--primary-analog", "#c084fc");
    const cComp = cssVar("--primary-comp", "#22d3ee");
    const cComp2 = cssVar("--primary-comp-2", "#3b82f6");
    const cSoft = cssVar("--primary-soft", "rgba(139,92,246,0.2)");

    // 1) Speed / Distance Timeline (nearest distance + active objects over video time)
    const tl = (tel && tel.timeline) || [];
    toggleEmpty("timelineChart", "timelineEmpty", tl.length === 0);
    if (tl.length > 0) {
      const unitFactor = window.AeroSenseUnitLabel && window.AeroSenseUnitLabel() === "ft" ? 3.28084 : 1.0;
      const unitLbl = window.AeroSenseUnitLabel ? window.AeroSenseUnitLabel() : "m";
      charts.push(new Chart(document.getElementById("timelineChart").getContext("2d"), {
        type: "line",
        data: {
          labels: tl.map((p) => `${p.t}s`),
          datasets: [
            {
              label: `Nearest (${unitLbl})`,
              data: tl.map((p) => (p.nearest_m != null ? Number((p.nearest_m * unitFactor).toFixed(2)) : null)),
              borderColor: cPrimary,
              backgroundColor: cSoft,
              fill: true,
              spanGaps: true,
              tension: 0.35,
              borderWidth: 2,
              pointRadius: 1.5,
              yAxisID: "y",
            },
            {
              label: "Active Objects",
              data: tl.map((p) => p.active_count),
              borderColor: cComp,
              borderDash: [4, 4],
              fill: false,
              tension: 0.35,
              borderWidth: 1.8,
              pointRadius: 0,
              yAxisID: "y1",
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { labels: { color: legendColor, boxWidth: 10, font: { size: 10 } } } },
          scales: {
            x: { ticks: { color: tickColor, maxTicksLimit: 7 }, grid: { color: gridColor } },
            y: { beginAtZero: true, ticks: { color: tickColor }, grid: { color: gridColor } },
            y1: { beginAtZero: true, position: "right", ticks: { color: tickColor, precision: 0 }, grid: { display: false } },
          },
        },
      }));
    }

    // 2) Object Types Donut
    const cc = (tel && tel.run && tel.run.class_counts) || {};
    const cEntries = Object.entries(cc).filter(([, v]) => Number(v) > 0);
    toggleEmpty("typesDonutChart", "typesDonutEmpty", cEntries.length === 0);
    if (cEntries.length > 0) {
      const pal = [cPrimary, cComp, cAnalog, cComp2, "#10b981", "#f59e0b", "#ef4444", "#94a3b8"];
      charts.push(new Chart(document.getElementById("typesDonutChart").getContext("2d"), {
        type: "doughnut",
        data: {
          labels: cEntries.map(([k]) => k.charAt(0).toUpperCase() + k.slice(1)),
          datasets: [{
            data: cEntries.map(([, v]) => v),
            backgroundColor: pal.slice(0, cEntries.length),
            borderWidth: 0,
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          cutout: "62%",
          plugins: { legend: { position: "right", labels: { color: legendColor, boxWidth: 10, padding: 8, font: { size: 11 } } } },
        },
      }));
    }

    // 3) Dwell / Behavior Insights Bar Chart (real frames_seen per Track ID)
    const dwell = (tel && tel.dwell) || [];
    toggleEmpty("dwellBarChart", "dwellEmpty", dwell.length === 0);
    if (dwell.length > 0) {
      charts.push(new Chart(document.getElementById("dwellBarChart").getContext("2d"), {
        type: "bar",
        data: {
          labels: dwell.map((d) => d.id.length > 14 ? d.id.slice(0, 14) : d.id),
          datasets: [{
            label: "Confirmed Frames Seen",
            data: dwell.map((d) => d.frames_seen),
            backgroundColor: dwell.map((d) => (d.zone === "very_close" ? "#ef4444" : cPrimary)),
            borderRadius: 5,
            maxBarThickness: 28,
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: {
            x: { ticks: { color: tickColor, font: { size: 10 } }, grid: { display: false } },
            y: { beginAtZero: true, ticks: { color: tickColor, precision: 0 }, grid: { color: gridColor } },
          },
        },
      }));
    }

    // 4) Alert Severity Donut (across uploaded runs only)
    const zTotals = boot.zone_totals || { very_close: 0, medium: 0, far: 0, unreliable: 0 };
    const zVals = [zTotals.very_close, zTotals.medium, zTotals.far, zTotals.unreliable];
    const hasZ = zVals.some((v) => v > 0);
    toggleEmpty("severityDonutChart", "severityDonutEmpty", !hasZ);
    if (hasZ) {
      charts.push(new Chart(document.getElementById("severityDonutChart").getContext("2d"), {
        type: "doughnut",
        data: {
          labels: ["Very Close", "Medium", "Far", "Unreliable"],
          datasets: [{
            data: zVals,
            backgroundColor: ["#ef4444", "#f59e0b", "#10b981", "#64748b"],
            borderWidth: 0,
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          cutout: "60%",
          plugins: { legend: { position: "right", labels: { color: legendColor, boxWidth: 10, padding: 8, font: { size: 11 } } } },
        },
      }));
    }

    // 5) Alerts Over Time (uploaded runs only)
    const byDay = {};
    allAlerts.forEach((a) => {
      const d = a.created_date || "Unknown";
      byDay[d] = (byDay[d] || 0) + 1;
    });
    const days = Object.keys(byDay).sort();
    toggleEmpty("alertsTimeChart", "alertsTimeEmpty", days.length === 0);
    if (days.length > 0) {
      charts.push(new Chart(document.getElementById("alertsTimeChart").getContext("2d"), {
        type: "line",
        data: {
          labels: days.map((d) => d.slice(5)),
          datasets: [{
            label: "Alerts",
            data: days.map((d) => byDay[d]),
            borderColor: "#ef4444",
            backgroundColor: "rgba(239, 68, 68, 0.16)",
            fill: true,
            tension: 0.35,
            borderWidth: 2,
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: {
            x: { ticks: { color: tickColor }, grid: { display: false } },
            y: { beginAtZero: true, ticks: { color: tickColor, precision: 0 }, grid: { color: gridColor } },
          },
        },
      }));
    }
  }

  function updateZoneActivityBars(zc) {
    const total = Math.max(1, zc.very_close + zc.medium + zc.far + zc.unreliable);
    const hasAny = zc.very_close + zc.medium + zc.far + zc.unreliable > 0;
    [
      ["vc", zc.very_close],
      ["med", zc.medium],
      ["far", zc.far],
      ["unrel", zc.unreliable],
    ].forEach(([key, cnt]) => {
      const pct = hasAny ? Math.round((cnt / total) * 100) : 0;
      const bar = document.getElementById(`zaBar_${key}`);
      const txt = document.getElementById(`zaVal_${key}`);
      if (bar) bar.style.width = `${pct}%`;
      if (txt) txt.textContent = `${cnt} (${pct}%)`;
    });
  }

  async function loadRun(runId) {
    if (!runId) {
      renderCharts(null);
      drawHeatmap([]);
      return;
    }
    try {
      const resp = await fetch(`/api/analytics/run/${encodeURIComponent(runId)}`, { cache: "no-store" });
      if (!resp.ok) return;
      const data = await resp.json();
      activeTelemetry = data;
      currentRadarTime = 0;

      const r = data.run || {};
      const g = data.counts_group || { people: 0, vehicles: 0, two_wheelers: 0, other: 0 };

      document.getElementById("cntPeople").textContent = String(g.people);
      document.getElementById("cntVehicles").textContent = String(g.vehicles);
      document.getElementById("cntTwoWheel").textContent = String(g.two_wheelers);
      document.getElementById("cntOther").textContent = String(g.other);

      document.getElementById("statTotalObj").textContent = String(r.objects_count ?? 0);
      document.getElementById("statAlerts").textContent = String(r.alerts_count ?? 0);
      document.getElementById("statFrames").textContent = String(r.frames_processed ?? 0);
      document.getElementById("statNearest").textContent = r.nearest_distance_m != null ? fmtDist(r.nearest_distance_m, { prefix: "~", decimals: 1 }) : "—";

      hudNearest.textContent = r.nearest_distance_m != null ? fmtDist(r.nearest_distance_m) : "Depth N/A";
      hudTime.textContent = r.run_type === "video" ? "0.0s" : "Image";
      mediaBadge.textContent = `${(r.run_type || "").toUpperCase()} · ${r.filename || ""}`;

      if (r.run_type === "video" && r.output_media_url) {
        mediaImage.classList.add("hidden");
        mediaEmpty.classList.add("hidden");
        mediaVideo.src = r.output_media_url;
        mediaVideo.classList.remove("hidden");
        dlMediaBtn.href = `${r.output_media_url}?download=1`;
        dlMediaBtn.classList.remove("hidden");
      } else if (r.output_media_url) {
        mediaVideo.pause();
        mediaVideo.classList.add("hidden");
        mediaEmpty.classList.add("hidden");
        mediaImage.src = r.output_media_url;
        mediaImage.classList.remove("hidden");
        dlMediaBtn.href = `${r.output_media_url}?download=1`;
        dlMediaBtn.classList.remove("hidden");
      }

      if (r.csv_url) {
        dlCsvBtn.href = r.csv_url;
        dlCsvBtn.classList.remove("hidden");
      } else {
        dlCsvBtn.classList.add("hidden");
      }

      updateZoneActivityBars(data.zone_counts || { very_close: 0, medium: 0, far: 0, unreliable: 0 });
      populateRadarObjectFilters(data);
      drawHeatmap(data.heatmap_points || []);
      renderCharts(data);
    } catch (_) {}
  }

  mediaVideo?.addEventListener("timeupdate", () => {
    currentRadarTime = mediaVideo.currentTime || 0;
    hudTime.textContent = `${currentRadarTime.toFixed(1)}s`;
    const items = getActiveRadarItems(currentRadarTime);
    const validD = items.filter((i) => i.distance_m != null).map((i) => Number(i.distance_m));
    if (validD.length > 0) {
      hudNearest.textContent = fmtDist(Math.min(...validD));
    }
  });

  runSelect?.addEventListener("change", () => loadRun(runSelect.value));
  document.querySelectorAll("[data-select-run]").forEach((row) => {
    row.addEventListener("click", () => {
      const id = row.dataset.selectRun;
      if (runSelect) runSelect.value = id;
      loadRun(id);
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
  });

  // Format pre-rendered distances with user's m/ft unit
  if (window.AeroSenseFormatDist) {
    document.querySelectorAll("[data-dist-m]").forEach((el) => {
      el.textContent = window.AeroSenseFormatDist(el.dataset.distM);
    });
  }

  // React to live theme / primary color changes
  const redraw = () => {
    drawHeatmap(activeTelemetry ? activeTelemetry.heatmap_points : []);
    renderCharts(activeTelemetry);
  };
  document.addEventListener("aerosense:theme", redraw);
  document.addEventListener("aerosense:primary", redraw);
  window.addEventListener("resize", () => drawHeatmap(activeTelemetry ? activeTelemetry.heatmap_points : []));

  // Start radar animation & load latest uploaded run (never samples!)
  if (radarAnimId) cancelAnimationFrame(radarAnimId);
  drawRadar();
  if (runs.length > 0) {
    loadRun(runs[0].id);
  } else {
    drawHeatmap([]);
    renderCharts(null);
  }
})();

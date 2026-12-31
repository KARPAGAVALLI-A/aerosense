/* AeroSense — Floating Local AI Assistant (English & Tanglish + Web Speech API, zero paid APIs) */
(function () {
  const fab = document.getElementById("aiFab");
  const drawer = document.getElementById("aiDrawer");
  const closeBtn = document.getElementById("aiCloseBtn");
  const form = document.getElementById("aiForm");
  const input = document.getElementById("aiInput");
  const micBtn = document.getElementById("aiMicBtn");
  const messages = document.getElementById("aiMessages");
  if (!fab || !drawer || !form || !input || !messages) return;

  function addMsg(text, who = "bot") {
    const div = document.createElement("div");
    div.className = `ai-msg ${who}`;
    div.textContent = text;
    messages.appendChild(div);
    messages.scrollTop = messages.scrollHeight;
  }

  function openDrawer() {
    drawer.classList.remove("hidden");
    setTimeout(() => input.focus(), 60);
  }
  function closeDrawer() {
    drawer.classList.add("hidden");
  }

  fab.addEventListener("click", () => {
    if (drawer.classList.contains("hidden")) openDrawer();
    else closeDrawer();
  });
  closeBtn?.addEventListener("click", closeDrawer);

  function go(url, reply) {
    addMsg(reply, "bot");
    setTimeout(() => { window.location.href = url; }, 320);
  }

  async function handleCommand(raw) {
    const text = (raw || "").trim();
    if (!text) return;
    addMsg(text, "user");
    const q = text.toLowerCase();

    // Theme switching (English + Tanglish)
    if ((/\b(dark|karuppu|iruttu|night)\b/.test(q) && /\b(mode|theme|podu|maathu|switch|enable|on|set|turn)\b/.test(q)) || q === "dark" || q === "dark mode") {
      window.AeroSenseTheme?.set("dark");
      addMsg("Dark theme enabled and saved.", "bot");
      return;
    }
    if ((/\b(light|vellai|velicham|day|bright)\b/.test(q) && /\b(mode|theme|podu|maathu|switch|enable|on|set|turn)\b/.test(q)) || q === "light" || q === "light mode") {
      window.AeroSenseTheme?.set("light");
      addMsg("Light theme enabled and saved.", "bot");
      return;
    }
    if (/\b(toggle theme|change theme|theme maathu)\b/.test(q)) {
      const t = window.AeroSenseTheme?.toggle() || "dark";
      addMsg(`Switched to ${t} theme.`, "bot");
      return;
    }

    // Demo mode
    if (/\b(demo mode|presentation mode)\b/.test(q)) {
      window.AeroSenseDemoMode?.toggle();
      addMsg("Toggled Presentation Demo Mode.", "bot");
      return;
    }

    // Exports
    if (/\b(pdf|download pdf|export pdf)\b/.test(q)) {
      addMsg("Downloading PDF analytics report...", "bot");
      window.location.href = "/api/reports/export.pdf";
      return;
    }
    if (/\b(csv|download csv|export csv)\b/.test(q)) {
      addMsg("Downloading CSV analytics report...", "bot");
      window.location.href = "/api/reports/export.csv";
      return;
    }

    // Today's alerts (real SQLite lookup!)
    if (/\b(today|inniku|indru|alert|alerts|warning|echari)\b/.test(q) && !/\b(open alert|alert page)\b/.test(q)) {
      try {
        const resp = await fetch("/api/alerts/today");
        const data = await resp.json();
        const cnt = Number(data.today_alerts_count || 0);
        if (cnt === 0) {
          addMsg("No proximity alerts recorded today yet. Opening Proximity Alerts...", "bot");
        } else {
          addMsg(`Found ${cnt} alert(s) today (total stored: ${data.total_alerts}). Opening Proximity Alerts...`, "bot");
        }
        setTimeout(() => { window.location.href = "/alerts"; }, 600);
      } catch (_) {
        go("/alerts", "Opening Proximity Alerts...");
      }
      return;
    }

    // Navigation intents (English + Tanglish)
    if (/\b(video|vid|mp4|clip|upload video|video open)\b/.test(q)) return go("/analysis?tab=video", "Opening Video Analysis...");
    if (/\b(image|photo|pic|padam|jpg|png|upload image)\b/.test(q)) return go("/analysis?tab=image", "Opening Image Analysis...");
    if (/\b(camera|webcam|live|stream|cam|monitor|camera on)\b/.test(q)) return go("/live", "Opening Live Camera Monitoring...");
    if (/\b(calibrat|focal|0\.5)\b/.test(q)) return go("/calibration", "Opening Camera Calibration...");
    if (/\b(track|bytetrack|id)\b/.test(q)) return go("/tracking", "Opening Object Tracking...");
    if (/\b(distance|range|thooram|meter)\b/.test(q)) return go("/distance", "Opening Distance Estimation...");
    if (/\b(detect|yolo|class|object|phone|face)\b/.test(q)) return go("/detection", "Opening Object Detection...");
    if (/\b(report|analytic|heatmap|radar|history|chart|download|export)\b/.test(q)) return go("/reports", "Opening Analytics & Reports...");
    if (/\b(alert|warning|danger|close)\b/.test(q)) return go("/alerts", "Opening Proximity Alerts...");
    if (/\b(setting|model|dataset|config|pref)\b/.test(q)) return go("/settings", "Opening Dataset, Models & Settings...");
    if (/\b(dashboard|overview|stats|summary)\b/.test(q)) return go("/dashboard", "Opening Dashboard...");
    if (/\b(gallery|sample|demonstration|demo)\b/.test(q)) return go("/gallery", "Opening Demonstrations Gallery...");
    if (/\b(tech|architecture|formula|roadmap|how it works)\b/.test(q)) return go("/technology", "Opening Technology...");
    if (/\b(analysis|analy[sz]e|center)\b/.test(q)) return go("/analysis", "Opening AI Analysis Center...");
    if (/\b(home|main|start|mudal)\b/.test(q)) return go("/", "Opening Home...");

    addMsg(
      'Try: "open video analysis", "open camera", "show today\'s alerts", "dark mode podu", "open calibration", or "export pdf".',
      "bot"
    );
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const val = input.value;
    input.value = "";
    handleCommand(val);
  });

  drawer.querySelectorAll("[data-ai-cmd]").forEach((btn) => {
    btn.addEventListener("click", () => handleCommand(btn.dataset.aiCmd));
  });

  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (micBtn) {
    if (!SpeechRec) {
      micBtn.title = "Voice input not supported in this browser";
      micBtn.addEventListener("click", () => {
        addMsg("Voice input (Web Speech API) is not supported in this browser. Try Chrome or Edge.", "bot");
      });
    } else {
      const recognition = new SpeechRec();
      recognition.lang = "en-IN";
      recognition.interimResults = false;
      recognition.maxAlternatives = 1;
      let listening = false;
      recognition.onstart = () => { listening = true; micBtn.classList.add("listening"); };
      recognition.onend = () => { listening = false; micBtn.classList.remove("listening"); };
      recognition.onerror = (ev) => {
        listening = false;
        micBtn.classList.remove("listening");
        addMsg(`Mic error: ${ev.error || "unavailable"}.`, "bot");
      };
      recognition.onresult = (ev) => {
        const transcript = ev.results?.[0]?.[0]?.transcript || "";
        if (transcript) handleCommand(transcript);
      };
      micBtn.addEventListener("click", () => {
        if (listening) recognition.stop();
        else recognition.start();
      });
    }
  }
})();

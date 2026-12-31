/* AeroSense — Sidebar collapse, mobile drawer, theme persistence, Demo Mode & scroll animations */
(function () {
  const html = document.documentElement;
  const sidebar = document.getElementById("appSidebar");
  const backdrop = document.getElementById("sidebarBackdrop");
  const collapseBtn = document.getElementById("sidebarCollapseBtn");
  const mobileMenuBtn = document.getElementById("mobileMenuBtn");
  const mbnMoreBtn = document.getElementById("mbnMoreBtn");

  // Restore sidebar collapse state
  const SB_KEY = "aerosense_sidebar";
  if (collapseBtn) {
    collapseBtn.addEventListener("click", () => {
      const collapsed = html.getAttribute("data-sidebar") === "collapsed";
      if (collapsed) {
        html.removeAttribute("data-sidebar");
        try { localStorage.setItem(SB_KEY, "expanded"); } catch (_) {}
      } else {
        html.setAttribute("data-sidebar", "collapsed");
        try { localStorage.setItem(SB_KEY, "collapsed"); } catch (_) {}
      }
    });
  }

  function openMobileDrawer() {
    sidebar?.classList.add("open");
    backdrop?.classList.add("open");
  }
  function closeMobileDrawer() {
    sidebar?.classList.remove("open");
    backdrop?.classList.remove("open");
  }
  mobileMenuBtn?.addEventListener("click", openMobileDrawer);
  mbnMoreBtn?.addEventListener("click", openMobileDrawer);
  backdrop?.addEventListener("click", closeMobileDrawer);
  sidebar?.querySelectorAll("a").forEach((a) => a.addEventListener("click", closeMobileDrawer));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeMobileDrawer();
  });

  // Dynamic HSL Color System + Theme + Global Settings Helpers
  const THEME_KEY = "aerosense_theme";
  const PRIMARY_KEY = "aerosense_primary";
  const HEX_RE = /^#[0-9a-fA-F]{6}$/;

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  function hexToRgb(hex) {
    return {
      r: parseInt(hex.slice(1, 3), 16) / 255,
      g: parseInt(hex.slice(3, 5), 16) / 255,
      b: parseInt(hex.slice(5, 7), 16) / 255,
    };
  }

  function hexToHsl(hex) {
    const { r, g, b } = hexToRgb(hex);
    const max = Math.max(r, g, b);
    const min = Math.min(r, g, b);
    let h = 0;
    let s = 0;
    const l = (max + min) / 2;
    if (max !== min) {
      const d = max - min;
      s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
      if (max === r) h = ((g - b) / d + (g < b ? 6 : 0)) / 6;
      else if (max === g) h = ((b - r) / d + 2) / 6;
      else h = ((r - g) / d + 4) / 6;
    }
    return { h: Math.round(h * 360), s: Math.round(s * 100), l: Math.round(l * 100), r, g, b };
  }

  function hslStr(h, s, l) {
    return `hsl(${((h % 360) + 360) % 360}, ${clamp(s, 18, 96)}%, ${clamp(l, 12, 92)}%)`;
  }
  function hslaStr(h, s, l, a) {
    return `hsla(${((h % 360) + 360) % 360}, ${clamp(s, 18, 96)}%, ${clamp(l, 12, 92)}%, ${a})`;
  }
  function relativeLuminance(r, g, b) {
    const lin = (c) => (c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4));
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  }

  function applyPrimaryPalette(hex, themeOverride) {
    const clean = HEX_RE.test(hex || "") ? hex.toLowerCase() : "#8b5cf6";
    const theme = themeOverride || (html.getAttribute("data-theme") === "light" ? "light" : "dark");
    const isLight = theme === "light";
    const { h, s, l, r, g, b } = hexToHsl(clean);
    const S = clamp(Math.max(s, 38), 38, 92);
    const lum = relativeLuminance(r, g, b);
    const root = html.style;

    root.setProperty("--primary", clean);
    root.setProperty("--primary-light", hslStr(h, S + 6, clamp(l + 16, 50, 78)));
    root.setProperty("--primary-dark", hslStr(h, S + 4, clamp(l - 15, 16, 44)));
    root.setProperty("--primary-analog", hslStr(h + 22, clamp(S + 4, 42, 92), clamp(l + 6, 36, 62)));
    root.setProperty("--primary-analog-2", hslStr(h - 22, clamp(S + 2, 42, 90), clamp(l + 10, 38, 66)));
    root.setProperty("--primary-comp", hslStr(h - 26, clamp(S + 4, 44, 88), clamp(l - 4, 28, 52)));
    root.setProperty("--primary-comp-2", hslStr(h + 18, clamp(S + 6, 44, 90), clamp(l - 10, 24, 46)));
    root.setProperty("--primary-soft", hslaStr(h, S, 54, isLight ? 0.13 : 0.18));
    root.setProperty("--primary-comp-soft", hslaStr(h - 22, S, 52, isLight ? 0.13 : 0.18));
    root.setProperty("--primary-border", hslaStr(h, S, 54, isLight ? 0.42 : 0.46));
    root.setProperty("--primary-glow", hslaStr(h, S, 52, 0.36));
    root.setProperty(
      "--primary-text",
      isLight ? hslStr(h, clamp(S + 8, 45, 92), clamp(l - 12, 20, 38)) : hslStr(h, clamp(S + 10, 48, 96), clamp(l + 20, 62, 84))
    );
    root.setProperty(
      "--primary-comp-text",
      isLight ? hslStr(h - 22, clamp(S + 8, 45, 90), clamp(l - 12, 20, 36)) : hslStr(h - 22, clamp(S + 8, 48, 94), clamp(l + 20, 62, 84))
    );
    root.setProperty("--primary-contrast", lum > 0.56 ? "#0f172a" : "#ffffff");
    root.setProperty("--primary-comp-contrast", lum > 0.64 ? "#0f172a" : "#ffffff");
    root.setProperty(
      "--sidebar-active-bg",
      `linear-gradient(90deg, ${hslaStr(h, S, 52, isLight ? 0.18 : 0.30)} 0%, ${hslaStr(h, S, 52, 0.03)} 100%)`
    );
    root.setProperty("--primary-h", String(h));
    return clean;
  }

  function persistSettingPatch(patch) {
    return fetch("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d && d.settings) window.AeroSenseSettings = d.settings;
        return d;
      })
      .catch(() => null);
  }

  window.AeroSenseSettings = window.AeroSenseSettings || {};

  window.AeroSenseTheme = {
    get() {
      return html.getAttribute("data-theme") === "light" ? "light" : "dark";
    },
    getPrimary() {
      try {
        const stored = localStorage.getItem(PRIMARY_KEY);
        if (HEX_RE.test(stored || "")) return stored.toLowerCase();
      } catch (_) {}
      const cfg = window.AeroSenseSettings?.primary_color;
      return HEX_RE.test(cfg || "") ? cfg.toLowerCase() : "#8b5cf6";
    },
    set(theme, syncServer = true) {
      const t = theme === "light" ? "light" : "dark";
      html.setAttribute("data-theme", t);
      try { localStorage.setItem(THEME_KEY, t); } catch (_) {}
      window.AeroSenseSettings.theme = t;
      applyPrimaryPalette(this.getPrimary(), t);
      if (syncServer) persistSettingPatch({ theme: t });
      document.dispatchEvent(new CustomEvent("aerosense:theme", { detail: t }));
      return t;
    },
    setPrimary(hex, syncServer = false) {
      const clean = applyPrimaryPalette(hex, this.get());
      try { localStorage.setItem(PRIMARY_KEY, clean); } catch (_) {}
      window.AeroSenseSettings.primary_color = clean;
      if (syncServer) persistSettingPatch({ primary_color: clean });
      document.dispatchEvent(new CustomEvent("aerosense:primary", { detail: clean }));
      return clean;
    },
    applyPalette: applyPrimaryPalette,
    toggle() {
      return this.set(this.get() === "dark" ? "light" : "dark");
    },
  };

  window.AeroSenseUpdateSettings = function (next) {
    if (!next || typeof next !== "object") return;
    window.AeroSenseSettings = Object.assign({}, window.AeroSenseSettings, next);
    if (next.theme) {
      html.setAttribute("data-theme", next.theme === "light" ? "light" : "dark");
      try { localStorage.setItem(THEME_KEY, next.theme); } catch (_) {}
    }
    if (next.primary_color && HEX_RE.test(next.primary_color)) {
      applyPrimaryPalette(next.primary_color, window.AeroSenseTheme.get());
      try { localStorage.setItem(PRIMARY_KEY, next.primary_color.toLowerCase()); } catch (_) {}
    }
    document.dispatchEvent(new CustomEvent("aerosense:theme", { detail: window.AeroSenseTheme.get() }));
    document.dispatchEvent(new CustomEvent("aerosense:primary", { detail: window.AeroSenseTheme.getPrimary() }));
    document.dispatchEvent(new CustomEvent("aerosense:settings", { detail: window.AeroSenseSettings }));
  };

  // Global distance formatting (meters <-> feet)
  window.AeroSenseUnitLabel = function () {
    return window.AeroSenseSettings?.distance_unit === "ft" ? "ft" : "m";
  };
  window.AeroSenseFormatDist = function (meters, opts) {
    if (meters === null || meters === undefined || Number.isNaN(Number(meters))) return "—";
    const o = opts || {};
    const dec = typeof o.decimals === "number" ? o.decimals : 2;
    const prefix = o.prefix !== undefined ? o.prefix : "approx. ";
    const unit = window.AeroSenseUnitLabel();
    const val = unit === "ft" ? Number(meters) * 3.28084 : Number(meters);
    return `${prefix}${val.toFixed(dec)} ${unit}`;
  };
  window.AeroSenseZoneLimits = function () {
    const vc = Number(window.AeroSenseSettings?.zone_very_close_m) || 5.0;
    const md = Number(window.AeroSenseSettings?.zone_medium_m) || 15.0;
    return { veryCloseMaxM: vc, mediumMaxM: md };
  };

  // Global Audio Unlock + Alert Beep + Floating Alarm Toast Popup
  let _globalAudioCtx = null;

  window.AeroSenseUnlockAudio = function () {
    try {
      if (!_globalAudioCtx) {
        const Ctx = window.AudioContext || window.webkitAudioContext;
        if (Ctx) _globalAudioCtx = new Ctx();
      }
      if (_globalAudioCtx && _globalAudioCtx.state === "suspended") {
        _globalAudioCtx.resume().catch(() => {});
      }
    } catch (_) {}
  };

  window.AeroSensePlayBeep = function (force = false, urgent = false) {
    const s = window.AeroSenseSettings || {};
    const enabled = s.beep_enabled !== undefined ? !!s.beep_enabled : true;
    const volPct = Math.max(0, Math.min(100, Number(s.beep_volume ?? 60)));
    if (!force && !enabled) return false;
    if (!force && volPct <= 0) return false;
    const gainPeak = Math.max(0.05, ((volPct || 60) / 100) * 0.34);
    try {
      window.AeroSenseUnlockAudio();
      if (!_globalAudioCtx) return false;
      const now = _globalAudioCtx.currentTime;
      const pattern = urgent
        ? [
            { t: 0.0, f: 960, d: 0.14 },
            { t: 0.18, f: 1280, d: 0.14 },
            { t: 0.38, f: 960, d: 0.14 },
            { t: 0.56, f: 1280, d: 0.22 },
          ]
        : [
            { t: 0.0, f: 880, d: 0.13 },
            { t: 0.17, f: 1175, d: 0.18 },
          ];
      pattern.forEach(({ t, f, d }) => {
        const osc = _globalAudioCtx.createOscillator();
        const gain = _globalAudioCtx.createGain();
        osc.type = urgent ? "triangle" : "sine";
        osc.frequency.setValueAtTime(f, now + t);
        gain.gain.setValueAtTime(0.0001, now + t);
        gain.gain.exponentialRampToValueAtTime(gainPeak, now + t + 0.015);
        gain.gain.exponentialRampToValueAtTime(0.0001, now + t + d);
        osc.connect(gain);
        gain.connect(_globalAudioCtx.destination);
        osc.start(now + t);
        osc.stop(now + t + d + 0.03);
      });
      return true;
    } catch (_) {
      return false;
    }
  };

  let _toastTimer = null;
  window.AeroSenseShowAlarmToast = function (title, detail) {
    let toast = document.getElementById("aeroAlarmToast");
    if (!toast) {
      toast = document.createElement("div");
      toast.id = "aeroAlarmToast";
      toast.className = "alarm-toast";
      toast.setAttribute("role", "alert");
      toast.innerHTML = `
        <span class="alarm-toast-dot" aria-hidden="true"></span>
        <div class="alarm-toast-body">
          <strong id="aeroAlarmToastTitle"></strong>
          <span id="aeroAlarmToastDetail"></span>
        </div>
        <button type="button" class="btn btn-secondary btn-sm" id="aeroAlarmToastTest" style="padding:4px 9px;font-size:0.7rem;">Replay</button>
        <button type="button" class="alarm-toast-close" id="aeroAlarmToastClose" aria-label="Dismiss alarm">&times;</button>
      `;
      document.body.appendChild(toast);
      toast.querySelector("#aeroAlarmToastClose").addEventListener("click", () => toast.classList.remove("show"));
      toast.querySelector("#aeroAlarmToastTest").addEventListener("click", () => window.AeroSensePlayBeep(true, true));
    }
    toast.querySelector("#aeroAlarmToastTitle").textContent = title || "PROXIMITY ALARM";
    toast.querySelector("#aeroAlarmToastDetail").textContent = detail || "Very Close object detected.";
    toast.classList.add("show");
    if (_toastTimer) clearTimeout(_toastTimer);
    _toastTimer = setTimeout(() => toast.classList.remove("show"), 9000);
  };

  // Unlock browser audio on first pointer interaction automatically
  document.addEventListener("pointerdown", () => window.AeroSenseUnlockAudio(), { once: true });

  // Ensure initial palette matches latest theme + primary color
  applyPrimaryPalette(window.AeroSenseTheme.getPrimary(), window.AeroSenseTheme.get());

  // Presentation Demo Mode (persisted across pages)
  const demoBtn = document.getElementById("demoModeToggle");
  const DEMO_KEY = "aerosense_demo_mode";

  function applyDemoMode(enabled) {
    document.body.classList.toggle("demo-mode", enabled);
    if (demoBtn) {
      demoBtn.classList.toggle("active", enabled);
      demoBtn.setAttribute("aria-pressed", String(enabled));
    }
  }

  let demoEnabled = false;
  try { demoEnabled = localStorage.getItem(DEMO_KEY) === "1"; } catch (_) {}
  applyDemoMode(demoEnabled);

  window.AeroSenseDemoMode = {
    set(enabled) {
      demoEnabled = !!enabled;
      try { localStorage.setItem(DEMO_KEY, demoEnabled ? "1" : "0"); } catch (_) {}
      applyDemoMode(demoEnabled);
    },
    toggle() {
      this.set(!demoEnabled);
    },
  };

  demoBtn?.addEventListener("click", () => window.AeroSenseDemoMode.toggle());

  // Scroll reveal animations
  const reveals = document.querySelectorAll(".reveal");
  if (reveals.length && "IntersectionObserver" in window) {
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("in-view");
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.1 }
    );
    reveals.forEach((el) => observer.observe(el));
  } else {
    reveals.forEach((el) => el.classList.add("in-view"));
  }

  // Animated factual configuration counters
  document.querySelectorAll("[data-count-to]").forEach((el) => {
    const target = Number(el.dataset.countTo || 0);
    if (!Number.isFinite(target) || target <= 0) return;
    let current = 0;
    const step = Math.max(1, Math.ceil(target / 18));
    const timer = setInterval(() => {
      current += step;
      if (current >= target) {
        current = target;
        clearInterval(timer);
      }
      el.textContent = String(current);
    }, 45);
  });
})();

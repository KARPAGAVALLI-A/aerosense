/* AeroSense — Technology page interactive formula check (pure math, no fake results) */
(function () {
  const clsSelect = document.getElementById("calcClass");
  const focalInput = document.getElementById("calcFocal");
  const boxWidthInput = document.getElementById("calcBoxWidth");
  const resultEl = document.getElementById("calcResult");
  const zoneBadge = document.getElementById("calcZoneBadge");
  if (!clsSelect || !focalInput || !boxWidthInput || !resultEl || !zoneBadge) return;

  function update() {
    const realWidthM = Math.max(0.01, Number(clsSelect.value) || 0.5);
    const focalPx = Math.max(1, Number(focalInput.value) || Number(window.AeroSenseSettings?.focal_length_px) || 800);
    const boxWidthPx = Math.max(1, Number(boxWidthInput.value) || 1);

    const distanceM = (focalPx * realWidthM) / boxWidthPx;
    resultEl.textContent = window.AeroSenseFormatDist
      ? window.AeroSenseFormatDist(distanceM, { decimals: 1, prefix: "~" })
      : `~${distanceM.toFixed(1)} m`;

    const { veryCloseMaxM, mediumMaxM } = window.AeroSenseZoneLimits
      ? window.AeroSenseZoneLimits()
      : { veryCloseMaxM: 5.0, mediumMaxM: 15.0 };

    zoneBadge.className = "zone-badge";
    if (distanceM <= veryCloseMaxM) {
      zoneBadge.classList.add("zone-badge-very_close");
      zoneBadge.textContent = "Very Close";
    } else if (distanceM <= mediumMaxM) {
      zoneBadge.classList.add("zone-badge-medium");
      zoneBadge.textContent = "Medium";
    } else {
      zoneBadge.classList.add("zone-badge-far");
      zoneBadge.textContent = "Far";
    }
  }

  clsSelect.addEventListener("change", update);
  focalInput.addEventListener("input", update);
  boxWidthInput.addEventListener("input", update);
  update();
})();

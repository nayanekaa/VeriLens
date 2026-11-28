const dropZone = document.getElementById("dropZone");
const fileInput = document.getElementById("fileInput");
const browseBtn = document.getElementById("browseBtn");
const loadingBar = document.getElementById("loadingBar");
const resultsArea = document.getElementById("resultsArea");
const modelStatus = document.getElementById("modelStatus");

let latestReport = null;

browseBtn.addEventListener("click", (e) => {
  e.stopPropagation();
  fileInput.click();
});
dropZone.addEventListener("click", () => fileInput.click());

dropZone.addEventListener("dragover", (e) => {
  e.preventDefault();
  dropZone.classList.add("dragover");
});
dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
dropZone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropZone.classList.remove("dragover");
  if (e.dataTransfer.files.length) handleFile(e.dataTransfer.files[0]);
});

fileInput.addEventListener("change", () => {
  if (fileInput.files.length) handleFile(fileInput.files[0]);
});

async function handleFile(file) {
  loadingBar.classList.remove("hidden");
  resultsArea.classList.add("hidden");

  const formData = new FormData();
  formData.append("file", file);

  try {
    const res = await fetch("/api/analyze", { method: "POST", body: formData });
    if (!res.ok) throw new Error("Analysis failed");
    const data = await res.json();
    renderResults(data);
  } catch (err) {
    alert("Error analyzing image: " + err.message);
  } finally {
    loadingBar.classList.add("hidden");
  }
}

function renderResults(data) {
  const { report, modality_weights, visuals } = data;
  latestReport = report;

  modelStatus.textContent = report.model_status;

  const banner = document.getElementById("verdictBanner");
  banner.className = "verdict-banner " + (report.verdict === "MANIPULATED" ? "manipulated" : "authentic");
  document.getElementById("verdictText").textContent = `${report.verdict} (${report.risk_tier})`;
  document.getElementById("verdictSummary").textContent = report.summary;
  document.getElementById("confidenceVal").textContent = `${report.confidence_pct}%`;
  document.getElementById("areaVal").textContent = `${report.tampered_area_pct}%`;

  document.getElementById("imgOriginal").src = visuals.original;
  document.getElementById("imgSrm").src = visuals.srm_noise;
  document.getElementById("imgFft").src = visuals.fft_spectrum;
  document.getElementById("imgOverlay").src = visuals.forgery_overlay;

  const barsEl = document.getElementById("modalityBars");
  barsEl.innerHTML = "";
  Object.entries(modality_weights).forEach(([name, weight]) => {
    const pct = (weight * 100).toFixed(1);
    barsEl.innerHTML += `
      <div class="bar-row">
        <div class="bar-label"><span>${name}</span><span>${pct}%</span></div>
        <div class="bar-track"><div class="bar-fill" style="width: ${pct}%"></div></div>
      </div>
    `;
  });

  const findingsEl = document.getElementById("findingsList");
  findingsEl.innerHTML = report.findings.map((f) => `<li>${f}</li>`).join("");

  const m = report.metadata;
  document.getElementById("metaGrid").innerHTML = `
    <div class="meta-item"><span>EXIF Present</span><strong>${m.has_exif ? "Yes" : "No"}</strong></div>
    <div class="meta-item"><span>Camera</span><strong>${m.camera_model}</strong></div>
    <div class="meta-item"><span>Software Tag</span><strong>${m.software_tag}</strong></div>
    <div class="meta-item"><span>ELA Mean</span><strong>${m.ela_mean}</strong></div>
    <div class="meta-item"><span>ELA Std</span><strong>${m.ela_std}</strong></div>
    <div class="meta-item"><span>ELA Max</span><strong>${m.ela_max}</strong></div>
  `;

  resultsArea.classList.remove("hidden");
}

document.getElementById("downloadReportBtn").addEventListener("click", () => {
  if (!latestReport) return;
  const blob = new Blob([JSON.stringify(latestReport, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "verilens_forensic_report.json";
  a.click();
  URL.revokeObjectURL(url);
});

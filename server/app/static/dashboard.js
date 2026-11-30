// Dashboard polling. Kept in its own file so the Content-Security-Policy can
// block every inline <script> (a defence against cross-site scripting).
// All text from the server is shown with textContent, never innerHTML, so a
// message containing HTML is displayed as text instead of being run.
const img = document.getElementById("currentImage");
const noImage = document.getElementById("noImage");
const statusEl = document.getElementById("status");
const descEl = document.getElementById("description");
const csrfToken = document.querySelector('meta[name="csrf-token"]').content;
let shownVersion = 0;

function statusClass(status) {
  if (status.startsWith("LLM error")) return "bad";
  if (status === "Done" || status.startsWith("Image received")) return "ok";
  if (status.endsWith("...")) return "busy";
  return "";
}

function setText(id, text, className) {
  const el = document.getElementById(id);
  el.textContent = text;
  if (className !== undefined) el.className = className;
}

function showLive(state) {
  setText("device", state.device, state.device === "online" ? "ok" : "bad");
  const r = state.readings || {};
  setText("distance", r.distance_mm != null && r.distance_mm < 8190 ? r.distance_mm + " mm" : "nothing in range");
  setText("temperature", r.temperature_c != null ? r.temperature_c.toFixed(1) + " °C" : "-");
  setText("humidity", r.humidity_pct != null ? r.humidity_pct.toFixed(0) + " %" : "-");
  if (state.alert) {
    let text = state.alert.level;
    if (state.alert.time_to_collision_s != null) text += " (" + state.alert.time_to_collision_s.toFixed(1) + " s to impact)";
    setText("alert", text, "level " + state.alert.level);
  }
}

async function refresh() {
  try {
    const res = await fetch("/api/state", { cache: "no-store" });
    if (res.status === 401) { window.location = "/login"; return; }
    const state = await res.json();
    statusEl.textContent = state.status;
    statusEl.className = statusClass(state.status);
    descEl.value = state.description;
    showLive(state);
    if (state.image_version && state.image_version !== shownVersion) {
      shownVersion = state.image_version;
      img.src = "/api/image?v=" + shownVersion;
      img.style.display = "block";
      noImage.style.display = "none";
    }
  } catch (err) {
    statusEl.textContent = "Can't reach the server";
    statusEl.className = "bad";
  }
}

// Simple line chart of the last minute of distance readings.
async function drawChart() {
  const res = await fetch("/api/readings?kind=distance_mm&limit=120", { cache: "no-store" });
  if (!res.ok) return;
  const points = (await res.json()).filter(p => p.value < 8190);
  const canvas = document.getElementById("distanceChart");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (points.length < 2) return;
  const maxMm = 2000;
  ctx.strokeStyle = "#6ea8fe";
  ctx.lineWidth = 2;
  ctx.beginPath();
  points.forEach((p, i) => {
    const x = (i / (points.length - 1)) * canvas.width;
    const y = canvas.height - (Math.min(p.value, maxMm) / maxMm) * canvas.height;
    i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
  });
  ctx.stroke();
}

async function sendCommand(path, body) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
    body: body ? JSON.stringify(body) : null,
  });
  const result = document.getElementById("commandResult");
  if (res.ok) result.textContent = "Sent to the glasses.";
  else if (res.status === 503) result.textContent = "The glasses are not connected right now.";
  else result.textContent = "Could not send (error " + res.status + ").";
}

document.getElementById("sayForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = document.getElementById("sayText");
  await sendCommand("/api/commands/say", { text: input.value });
  input.value = "";
});
document.getElementById("captureBtn").addEventListener("click", () => sendCommand("/api/commands/capture"));

refresh();
drawChart();
setInterval(refresh, 1000);
setInterval(drawChart, 2000);

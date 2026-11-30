// Dashboard polling. Kept in its own file so the Content-Security-Policy can
// block every inline <script> (a defence against cross-site scripting).
const img = document.getElementById("currentImage");
const noImage = document.getElementById("noImage");
const statusEl = document.getElementById("status");
const descEl = document.getElementById("description");
let shownVersion = 0;

function statusClass(status) {
  if (status.startsWith("LLM error")) return "bad";
  if (status === "Done" || status.startsWith("Image received")) return "ok";
  if (status.endsWith("...")) return "busy";
  return "";
}

async function refresh() {
  try {
    const res = await fetch("/api/state", { cache: "no-store" });
    if (res.status === 401) { window.location = "/login"; return; }
    const state = await res.json();
    statusEl.textContent = state.status;
    statusEl.className = statusClass(state.status);
    descEl.value = state.description;
    if (state.image_version !== shownVersion) {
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
refresh();
setInterval(refresh, 1000);

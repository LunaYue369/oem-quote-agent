const SNAPSHOT = window.QUOTE_SNAPSHOT || null;

async function api(method, path, body) {
  const options = { method, headers: {} };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  if (!response.ok) {
    let detail = "";
    try { detail = (await response.json()).detail; } catch (e) { /* not JSON */ }
    throw new Error(`Request failed (${response.status})${detail ? ": " + detail : ""}`);
  }
  return { status: response.status, data: await response.json() };
}

function esc(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

const STATUS_NAMES = {
  new: ["New", "t-na"],
  wait_product: ["Asking product", "t-ai"],
  wait_gap_reply: ["Asking requirements", "t-ai"],
  wait_quote_feedback: ["Estimate issued", "t-real"],
  accepted: ["Accepted", "t-real"],
  ended: ["Closed", "t-na"],
};
function projectState(p) {
  if (p.agent_running) return { text: "Running", tag: "t-est" };
  if (p.needs_retry) return { text: "Needs retry", tag: "t-man" };
  const [text, tag] = STATUS_NAMES[p.status] || [p.status, "t-na"];
  return { text, tag };
}

function shortTime(iso) {
  const d = new Date(iso);
  const pad = (n) => String(n).padStart(2, "0");
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  const today = new Date();
  if (d.toDateString() === today.toDateString()) return hm;
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${hm}`;
}

function showError(text) {
  const box = document.getElementById("error");
  box.textContent = text || "";
  box.classList.toggle("hidden", !text);
}

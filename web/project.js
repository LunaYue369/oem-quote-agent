const PID = location.pathname.split("/").pop();
let page = null;
let sending = false;

const PART_NAMES = { customer: "Customer", user: "You" };

function render(p) {
  page = p;
  document.title = `${p.title} · Acme Devices Quote`;
  document.getElementById("title").textContent = p.title;
  document.getElementById("rename").classList.toggle("hidden", Boolean(SNAPSHOT));
  const s = projectState(p);
  const state = document.getElementById("state");
  state.textContent = s.text;
  state.className = `tag ${s.tag}`;
  const todo = document.getElementById("todo-count");
  const n = todoCount(p);
  todo.textContent = L("todoCount", { n });
  todo.classList.toggle("hidden", n === 0);

  renderMessages(p.messages);
  renderComposer(p);
  if (typeof renderSide === "function") renderSide(p);
}

function renderMessages(messages, pending) {
  const box = document.getElementById("messages");
  if (!messages.length && !pending) {
    box.innerHTML = `<div class="empty">Paste the customer's inquiry into “Customer request” below. After you send it, the AI starts asking for requirements and builds the quote.</div>`;
    return;
  }
  const groups = [];
  for (const m of messages.map((x, i) => ({ ...x, seq: i + 1 }))) {
    const last = groups[groups.length - 1];
    if (m.speaker !== "ai" && last && last.mine && !last.pending) last.items.push(m);
    else groups.push({ mine: m.speaker !== "ai", pending: false, items: [m] });
  }
  if (pending && pending.length) {
    groups.push({ mine: true, pending: true, items: pending.map(([speaker, text]) => ({ speaker, text })) });
  }
  box.innerHTML = groups.map((g) => {
    if (!g.mine) {
      const m = g.items[0];
      return `<div class="msg ai" data-seq="${m.seq}">
        <div class="who">AI${m.handoff ? ' <span class="tag t-man">Needs an engineer</span>' : ""}</div>
        <div class="bubble"><div class="text">${esc(m.text)}</div></div>
      </div>`;
    }
    const parts = g.items.map((m) => `<div class="part">
        <div class="part-name">${PART_NAMES[m.speaker]}</div>
        <div class="text">${esc(m.text)}</div>
      </div>`).join("");
    return `<div class="msg mine${g.pending ? " pending" : ""}"><div class="who">You</div><div class="bubble">${parts}</div></div>`;
  }).join("");
  box.scrollTop = box.scrollHeight;
}

function renderComposer(p) {
  if (SNAPSHOT) {
    for (const id of ["composer", "retry-box", "closed-box"]) document.getElementById(id).classList.add("hidden");
    return;
  }
  const closed = p.status === "accepted" || p.status === "ended";
  document.getElementById("retry-box").classList.toggle("hidden", !p.needs_retry);
  if (p.needs_retry) {
    const r = p.run_reply || {};
    document.getElementById("retry-text").textContent = [r.customer, r.user].filter(Boolean).join(" / ");
    document.getElementById("retry-many").classList.toggle("hidden", (p.retry_count || 0) < 3);
  }
  const closedBox = document.getElementById("closed-box");
  closedBox.classList.toggle("hidden", !closed);
  closedBox.textContent = p.status === "accepted" ? "The customer accepted the quote. This project takes no further messages." : "This project is closed and takes no further messages.";

  document.getElementById("composer").classList.toggle("hidden", closed || p.needs_retry);
  document.getElementById("send").disabled = sending || p.agent_running;
  document.getElementById("say-customer").placeholder = p.example || "The customer's inquiry, or your summary of it";
  showProgress(p.agent_running && !sending ? "The AI is working on the previous message…" : null);
}

function showProgress(text) {
  const box = document.getElementById("progress");
  box.textContent = text || "";
  box.classList.toggle("hidden", !text);
}

async function load() {
  if (SNAPSHOT) {
    render(SNAPSHOT[sideLang]);
    return;
  }
  try {
    render((await api("GET", `/api/projects/${PID}?lang=${sideLang}`)).data);
  } catch (err) {
    showError(err.message);
  }
}

async function pollWhileRunning() {
  if (SNAPSHOT) return;
  if (!sending && page && page.agent_running) {
    await load();
  }
  setTimeout(pollWhileRunning, 3000);
}

async function stream(path, body) {
  sending = true;
  showError("");
  document.getElementById("send").disabled = true;
  showProgress("Sent. Waiting for the AI to start…");
  try {
    const options = { method: "POST", headers: {} };
    if (body) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    const response = await fetch(path, options);
    if (!response.ok) {
      let detail = "";
      try { detail = (await response.json()).detail; } catch (e) { /* not JSON */ }
      throw new Error(BLOCKED[detail] || `Send failed (${response.status})${detail ? ": " + detail : ""}`);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let finished = false;
    while (!finished) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let cut;
      while ((cut = buffer.indexOf("\n\n")) >= 0) {
        const block = buffer.slice(0, cut);
        buffer = buffer.slice(cut + 2);
        const name = (block.match(/^event: (.*)$/m) || [])[1];
        const data = JSON.parse((block.match(/^data: (.*)$/m) || [, "{}"])[1]);
        if (name === "progress") showProgress(data.text);
        if (name === "done") {
          sending = false;
          showProgress(null);
          if (sideLang === "zh") render(data); else await load();
          finished = true;
        }
        if (name === "stopped" || name === "failed") { finished = true; }
      }
    }
    if (sending) {
      sending = false;
      showProgress(null);
      await load();
    }
    return true;
  } catch (err) {
    sending = false;
    showProgress(null);
    showError(err.message);
    await load();
    return false;
  }
}

const BLOCKED = {
  "empty message": "Both fields are empty. Write something first.",
  "agent running": "The AI is still working on the previous message. Wait until it finishes.",
  "retry required": "The previous message was not fully processed. Click “Retry” first.",
  "project closed": "This project is closed and takes no further messages.",
};

async function send(event) {
  if (event) event.preventDefault();
  if (sending) return;
  const customer = document.getElementById("say-customer").value.trim();
  const user = document.getElementById("say-user").value.trim();
  if (!customer && !user) {
    showError(BLOCKED["empty message"]);
    return;
  }
  const pending = [];
  if (customer) pending.push(["customer", customer]);
  if (user) pending.push(["user", user]);
  renderMessages(page ? page.messages : [], pending);
  const ok = await stream(`/api/projects/${PID}/messages`, { customer, user });
  if (ok) {
    document.getElementById("say-customer").value = "";
    document.getElementById("say-user").value = "";
  }
}

function toggleRename() {
  const input = document.getElementById("title-input");
  const editing = !input.classList.contains("hidden");
  if (editing) {
    saveTitle();
    return;
  }
  input.value = page ? page.title : "";
  input.classList.remove("hidden");
  document.getElementById("title").classList.add("hidden");
  document.getElementById("rename").textContent = "Save";
  input.focus();
}

function endRename() {
  document.getElementById("title-input").classList.add("hidden");
  document.getElementById("title").classList.remove("hidden");
  document.getElementById("rename").textContent = "Rename";
}

async function saveTitle() {
  const title = document.getElementById("title-input").value.trim();
  if (!title || (page && title === page.title)) {
    endRename();
    return;
  }
  try {
    await api("PATCH", `/api/projects/${PID}`, { title });
    page.title = title;
    document.getElementById("title").textContent = title;
    document.title = `${title} · Acme Devices Quote`;
  } catch (err) {
    showError(err.message);
  }
  endRename();
}

document.getElementById("composer").addEventListener("submit", send);
for (const id of ["say-customer", "say-user"]) {
  document.getElementById(id).addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send();
  });
}
document.getElementById("retry").addEventListener("click", () => stream(`/api/projects/${PID}/retry`));
document.getElementById("rename").addEventListener("click", toggleRename);
document.getElementById("title-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter") saveTitle();
  if (e.key === "Escape") endRename();
});

load().then(() => setTimeout(pollWhileRunning, 3000));

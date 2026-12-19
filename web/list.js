let orgs = [];

async function loadProjects() {
  const rows = document.getElementById("rows");
  try {
    const { data } = await api("GET", "/api/projects");
    if (!data.length) {
      rows.innerHTML = `<tr><td colspan="4" class="empty">No projects yet. Click “New project” at the top right to start.</td></tr>`;
      return;
    }
    rows.innerHTML = data.map((p) => {
      const s = projectState(p);
      return `<tr class="row" data-id="${esc(p.id)}">
        <td><a href="/projects/${esc(p.id)}">${esc(p.title)}</a></td>
        <td class="wide muted">${esc(p.org ? p.org.name : "Individual")}</td>
        <td><span class="tag ${s.tag}">${esc(s.text)}</span></td>
        <td class="wide muted small">${esc(shortTime(p.updated_at))}</td>
      </tr>`;
    }).join("");
  } catch (err) {
    rows.innerHTML = `<tr><td colspan="4" class="empty">Could not load projects</td></tr>`;
    showError(err.message);
  }
}

async function loadOrgs() {
  try {
    orgs = (await api("GET", "/api/organizations")).data;
    document.getElementById("orgs").innerHTML = orgs.map((o) => `<option value="${esc(o.name)}">`).join("");
  } catch (err) {
    showError(err.message);
  }
}

async function createProject(event) {
  event.preventDefault();
  showError("");
  const title = document.getElementById("title").value.trim();
  const orgName = document.getElementById("org").value.trim();
  const button = event.submitter;
  button.disabled = true;
  try {
    let orgId;
    if (orgName) {
      const known = orgs.find((o) => o.name.toLowerCase() === orgName.toLowerCase());
      orgId = known ? known.id : (await api("POST", "/api/organizations", { name: orgName })).data.id;
    }
    const { data } = await api("POST", "/api/projects", { title, org_id: orgId });
    location.href = `/projects/${data.id}`;
  } catch (err) {
    showError(err.message);
    button.disabled = false;
  }
}

document.getElementById("toggle-new").addEventListener("click", () => {
  const form = document.getElementById("new-form");
  form.classList.toggle("hidden");
  if (!form.classList.contains("hidden")) document.getElementById("title").focus();
});
document.getElementById("new-form").addEventListener("submit", createProject);
document.getElementById("rows").addEventListener("click", (event) => {
  const row = event.target.closest("tr.row");
  if (row && !event.target.closest("a")) location.href = `/projects/${row.dataset.id}`;
});

loadProjects();
loadOrgs();

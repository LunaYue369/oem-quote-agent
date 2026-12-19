const DRAFT_LANGUAGES = [
  ["en", "English"], ["zh", "中文"], ["zh-Hant", "繁體中文"], ["ja", "日本語"], ["ko", "한국어"], ["es", "Español"],
  ["fr", "Français"], ["de", "Deutsch"], ["it", "Italiano"], ["pt", "Português"], ["ru", "Русский"], ["vi", "Tiếng Việt"],
  ["th", "ไทย"], ["ar", "العربية"],
];
const LANGUAGE_NAME = Object.fromEntries(DRAFT_LANGUAGES);

const draftForm = { language: "en", instructions: "" };
const draftEdits = {};
let draftSaveNote = "";
const draftSeeds = {};
let drafting = false;
let draftError = "";

Object.assign(LABELS.zh, {
  drafts: "回复草稿", draftsSub: "写给客户的邮件，不附报价单，你看过、改过再发",
  draftNote: "写信要求",
  draftNotePlaceholder: "可以不写。例：写短一点；语气正式一点；先别问目标单价；提一下我们下周有展会",
  draftNoteHint: "这里只写对这封回信的要求。客户的询盘和回信请贴到中间对话框的「Customer request」里，助手读过以后才会写进回信。",
  draftLanguage: "语言", draftWrite: "写草稿", draftRewrite: "重写",
  draftWriting: "正在写，十几秒到半分钟…", draftFailed: "这次没写出来，可以再点一次",
  draftEmail: "邮件", draftNone: "还没用 {lang} 写过，点「写草稿」",
  draftSeedHint: "还没用 {lang} 写过。可以空着直接点「写草稿」；也可以先在下面写几句：能直接发给客户的话会原样用，要点和想法（例：先感谢他们来展位）会照着写成完整的话。",
  draftMeta: "按第 {n} 版报价 · {time} 写", draftMetaBefore: "出报价前 · {time} 写", draftAsked: "写信要求：{v}",
  draftSubject: "标题", draftBody: "正文", copy: "复制", copied: "已复制",
  draftEditHint: "标题和正文可以直接在框里改，改完点一下框外面就自动保存。",
  draftEdited: "你在 {time} 改过", draftSaved: "已保存你的修改", draftSaveFailed: "没存上：{v}",
  draftSaveEmpty: "标题和正文不能是空的，没有保存",
  noteStale: "你改过这封回信。下面的说明是按你改之前的内容写的，可能跟现在的回信对不上。",
  noteLost: "上一稿里你写给客户的这 {n} 句，这次重写没有原样留住，发之前看一下要不要补回去：",
  noteDirectives: "你写在上一稿正文里的这 {n} 句，被当成了给助手的修改指示：已经照着改了，这几句本身没有留在回信里。如果其中有你想发给客户的话，要自己补回去：",
  noteTitle: "说明", noteSub: "这是对左边这封回信的说明，帮你快速核对回信里写了什么。只给你看，不会发给客户。",
  noteAnswered: "客户问过的这 {n} 个问题，回信里已经回答了：",
  noteConfirm: "客户问过的这 {n} 个问题，回信里没有直接回答，写的是我们跟工程师确认后再回复：",
  noteConfirmSales: "你交代转工程师的这 {n} 件事，回信里写的是我们跟工程师确认后再回复：",
  noteAsks: "回信里向客户问了这 {n} 项信息，客户答了报价才能更准：",
  noteOptional: "这 {n} 项回信里也问了，但告诉了客户方便再答，不答也不影响报价：",
  noteComponents: "回信里写了一段说明：客户指定的器件要我们的工程师评估确认；列出的现有产品只是最接近的参考，不代表已经确认可以替代。发之前看一下这一段说得对不对。",
  noteScope: "回信里写明了这份报价是按这 {n} 项记下的内容算的，客户看了能告诉我们哪里理解得不对：",
  noteCustomerUnknown: "这 {n} 项还缺，但客户自己已经说了没有或不知道。回信里没有照原样再问，写的是这次先按什么算（有默认值的才写）、请客户定下来后告诉我们；你觉得还是该直接问，可以写在写信要求里：",
  notePrices: "回信里的价钱是这样写的：",
  notePriced: "方案 {v} 列出了估算价格，并说明以工程师确认后的正式报价为准",
  noteManual: "方案 {v} 没有列价格，写的是工程师确认后另行报价",
  noteNoPrices: "这封回信里没有列任何价钱",
  noteLeftOut: "你自己问助手的这 {n} 句没有写进回信，因为那是你和助手之间的话，不是客户问的：",
  noteSuggestions: "把回信发给客户之前，你可以考虑下面几点：",
  noteQuote: "依据的原话：{v}", noteInstruction: "想照做的话，可以在写信要求里写：{v}", noteUse: "加到写信要求",
});
Object.assign(LABELS.en, {
  drafts: "Reply draft", draftsSub: "Email to the customer, no quote sheet attached. Review and edit before sending.",
  draftNote: "Instructions",
  draftNotePlaceholder: "Optional. e.g. keep it short; more formal; don't ask about target price yet",
  draftNoteHint: "Only instructions for this reply go here. Paste the customer's inquiry or emails into “Customer request” in the chat in the middle; the assistant must read them before they can go into the reply.",
  draftLanguage: "Language", draftWrite: "Write draft", draftRewrite: "Rewrite",
  draftWriting: "Writing, 10–30 seconds…", draftFailed: "Couldn't write it this time, please try again",
  draftEmail: "Email", draftNone: "No draft in {lang} yet. Click “Write draft”.",
  draftSeedHint: "No draft in {lang} yet. Leave the boxes empty and click “Write draft”, or write a few lines first: sentences ready for the customer are used as they are, and notes or ideas are turned into full sentences.",
  draftMeta: "Quote version {n} · written {time}", draftMetaBefore: "Before the quote · written {time}", draftAsked: "Instructions: {v}",
  draftSubject: "Subject", draftBody: "Body", copy: "Copy", copied: "Copied",
  draftEditHint: "You can edit the subject and body right in the boxes. Click outside a box and your changes are saved.",
  draftEdited: "you edited it at {time}", draftSaved: "Your changes are saved", draftSaveFailed: "Not saved: {v}",
  draftSaveEmpty: "Subject and body cannot be empty. Nothing was saved.",
  noteStale: "You edited this reply. The notes below describe it as it was before your edits and may no longer match.",
  noteLost: "These {n} sentence(s) you wrote for the customer in the previous draft were not kept word for word in this rewrite. Check whether to add them back:",
  noteDirectives: "These {n} sentence(s) you typed into the previous draft were treated as instructions to the assistant: they were followed and are not in the reply. If any was meant for the customer, add it back yourself:",
  noteTitle: "Notes",
  noteSub: "These notes describe the reply on the left so you can check what it says. They are for you only and are not sent to the customer.",
  noteAnswered: "The reply already answers these {n} question(s) from the customer:",
  noteConfirm: "The reply does not answer these {n} question(s) directly; it says we will confirm with our engineers and get back:",
  noteConfirmSales: "These {n} item(s) you asked to pass to our engineers: the reply says we will confirm with our engineers and get back:",
  noteAsks: "The reply asks the customer for these {n} item(s), which make the quote more accurate:",
  noteOptional: "The reply also asks for these {n} item(s), but tells the customer they are optional:",
  noteComponents: "The reply includes a paragraph saying the customer's specified components still need our engineers' review, and that the listed existing products are only the closest references, not confirmed substitutes. Please check that paragraph before sending.",
  noteScope: "The reply states the quote is based on these {n} item(s) as recorded, so the customer can correct us:",
  noteCustomerUnknown: "These {n} item(s) are still missing, but the customer already said they have none or don't know. The reply does not ask again; it says what we assumed for now (where there is a default) and asks them to tell us once decided:",
  notePrices: "How the reply handles prices:",
  notePriced: "Option {v}: estimated prices are listed, subject to the engineers' formal quote",
  noteManual: "Option {v}: no price listed; it says a quote will follow after engineer review",
  noteNoPrices: "This reply does not list any prices",
  noteLeftOut: "These {n} question(s) you asked the assistant are not in the reply, because they were between you and the assistant:",
  noteSuggestions: "Before sending the reply, you may want to consider:",
  noteQuote: "Based on: {v}", noteInstruction: "To act on it, you could add this to the instructions: {v}", noteUse: "Add to instructions",
});

function latestDraft(p) {
  return (p.drafts || []).filter((d) => d.language === draftForm.language).pop();
}

function draftCard(p) {
  if (!p.messages.length) return "";
  if (SNAPSHOT) {
    const last = (p.drafts || []).slice(-1)[0];
    return last ? `<section class="card side-card" id="drafts-card">
      ${cardHead(L("drafts"), L("draftsSub"))}
      <div class="draft-pair">
        <div class="draft-section"><h3>${L("draftEmail")}</h3>${emailView(last, false)}</div>
        ${noteView(last, false)}
      </div>
    </section>` : "";
  }
  const shown = latestDraft(p);
  const options = DRAFT_LANGUAGES.map(([code, name]) =>
    `<option value="${code}"${code === draftForm.language ? " selected" : ""}>${name}</option>`).join("");
  return `<section class="card side-card" id="drafts-card">
    ${cardHead(L("drafts"), L("draftsSub"))}
    <div class="draft-section">
      <label class="field-title" for="draft-instructions">${L("draftNote")}</label>
      <textarea id="draft-instructions" class="input" rows="4" placeholder="${esc(L("draftNotePlaceholder"))}">${esc(draftForm.instructions)}</textarea>
      <div class="muted small draft-note-hint">${L("draftNoteHint")}</div>
      <div class="draft-actions">
        <label class="field-title" for="draft-language">${L("draftLanguage")}</label>
        <select id="draft-language" class="input">${options}</select>
        <button id="draft-write" class="btn primary"${drafting ? " disabled" : ""}>${L(shown ? "draftRewrite" : "draftWrite")}</button>
      </div>
      ${drafting ? `<div class="draft-status">${L("draftWriting")}</div>` : ""}
      ${draftError ? `<div class="error draft-error">${esc(draftError)}</div>` : ""}
    </div>
    <div class="draft-pair">
      <div class="draft-section">
        <h3>${L("draftEmail")}</h3>
        ${shown ? emailView(shown, true) : seedView()}
      </div>
      ${shown ? noteView(shown, true) : ""}
    </div>
  </section>`;
}

function emailView(d, canEdit) {
  const time = shortTime(d.created_at);
  const meta = [d.quote_version === null ? L("draftMetaBefore", { time }) : L("draftMeta", { n: d.quote_version, time })];
  if (d.instructions) meta.push(L("draftAsked", { v: d.instructions }));
  if (d.edited_at) meta.push(L("draftEdited", { time: shortTime(d.edited_at) }));
  const box = (field, rows) => (canEdit
    ? `<textarea class="input draft-edit" rows="${rows}" data-edit="${field}" data-id="${esc(d.id)}">${esc(draftText(d, field))}</textarea>`
    : `<div class="draft-text">${esc(d[field])}</div>`);
  return `<div class="muted small">${esc(meta.join(" · "))}</div>
    ${canEdit ? `<div class="muted small">${L("draftEditHint")}</div>` : ""}
    <div class="draft-block">
      <div class="draft-label"><span>${L("draftSubject")}</span><button class="link-btn small" data-copy="subject" data-id="${esc(d.id)}">${L("copy")}</button></div>
      ${box("subject", 2)}
    </div>
    <div class="draft-block">
      <div class="draft-label"><span>${L("draftBody")}</span><button class="link-btn small" data-copy="body" data-id="${esc(d.id)}">${L("copy")}</button></div>
      ${box("body", 12)}
    </div>
    ${canEdit ? `<div id="draft-save-note" class="muted small">${esc(draftSaveNote)}</div>` : ""}`;
}

function seedView() {
  const seed = draftSeeds[draftForm.language] || {};
  const box = (field, rows) =>
    `<textarea class="input draft-edit" rows="${rows}" data-seed="${field}">${esc(seed[field] || "")}</textarea>`;
  return `<div class="muted small">${L("draftSeedHint", { lang: esc(LANGUAGE_NAME[draftForm.language]) })}</div>
    <div class="draft-block"><div class="draft-label"><span>${L("draftSubject")}</span></div>${box("subject", 1)}</div>
    <div class="draft-block"><div class="draft-label"><span>${L("draftBody")}</span></div>${box("body", 6)}</div>`;
}

function draftText(d, field) {
  const edits = draftEdits[d.id];
  return edits && edits[field] !== undefined ? edits[field] : d[field];
}

function fitDraftBoxes() {
  document.querySelectorAll("#drafts textarea.draft-edit").forEach((box) => {
    box.style.height = "auto";
    box.style.height = `${box.scrollHeight + 2}px`;
  });
}

async function saveDraftEdit(id) {
  const d = (page.drafts || []).find((x) => x.id === id);
  const edits = draftEdits[id];
  if (!d || !edits) return;
  const next = { subject: draftText(d, "subject"), body: draftText(d, "body") };
  if (next.subject === d.subject && next.body === d.body) {
    delete draftEdits[id];
    return;
  }
  const say = (text) => {
    draftSaveNote = text;
    const line = document.getElementById("draft-save-note");
    if (line) line.textContent = text;
  };
  try {
    const { data } = await api("PUT", `/api/projects/${PID}/drafts/${id}`, next);
    Object.assign(d, { subject: data.subject, body: data.body, edited_at: data.edited_at });
    if (draftEdits[id] && draftText(d, "subject") === next.subject && draftText(d, "body") === next.body) delete draftEdits[id];
    say(L("draftSaved"));
  } catch (err) {
    say(err.message.includes("422") ? L("draftSaveEmpty") : L("draftSaveFailed", { v: err.message }));
  }
}

function noteView(d, canUse) {
  const note = d.note;
  if (!note) return "";
  const group = (label, items) => (items.length
    ? `<div class="note-group"><div class="note-label">${esc(label)}</div><ul>${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>`
    : "");
  const lost = note.lost_edits || [];
  const directives = note.taken_as_instructions || [];
  const customerUnknown = note.customer_unknown || [];
  const scope = note.scope || [];
  const confirmSales = note.confirm_sales || [];
  const components = note.components ? `<div class="note-group"><div class="note-label">${esc(L("noteComponents"))}</div></div>` : "";
  const prices = [];
  if (note.prices === null) prices.push(L("noteNoPrices"));
  else {
    if (note.prices.priced.length) prices.push(L("notePriced", { v: note.prices.priced.join("、") }));
    if (note.prices.manual.length) prices.push(L("noteManual", { v: note.prices.manual.join("、") }));
  }
  const tips = note.suggestions.map((s, i) => `<li>${esc(s.advice)}
      ${s.quote ? `<div class="muted small">${esc(L("noteQuote", { v: s.quote }))}</div>` : ""}
      <div class="muted small">${esc(L("noteInstruction", { v: s.instruction }))}
        ${canUse ? `<button class="link-btn small" data-use-tip="${i}" data-id="${esc(d.id)}">${L("noteUse")}</button>` : ""}</div>
    </li>`).join("");
  return `<div class="draft-section draft-note">
    <h3>${L("noteTitle")}</h3>
    <div class="muted small">${L("noteSub")}</div>
    ${d.edited_at ? `<div class="note-stale small">${L("noteStale")}</div>` : ""}
    ${group(L("noteLost", { n: lost.length }), lost)}
    ${group(L("noteDirectives", { n: directives.length }), directives)}
    ${group(L("noteAnswered", { n: note.answered.length }), note.answered)}
    ${group(L("noteConfirm", { n: note.confirm.length }), note.confirm)}
    ${group(L("noteConfirmSales", { n: confirmSales.length }), confirmSales)}
    ${group(L("noteAsks", { n: note.asks.length }), note.asks)}
    ${group(L("noteOptional", { n: note.optional_asks.length }), note.optional_asks)}
    ${components}
    ${group(L("noteScope", { n: scope.length }), scope)}
    ${group(L("noteCustomerUnknown", { n: customerUnknown.length }), customerUnknown)}
    ${group(L("notePrices"), prices)}
    ${group(L("noteLeftOut", { n: note.left_out.length }), note.left_out)}
    ${tips ? `<div class="note-group"><div class="note-label">${L("noteSuggestions")}</div><ul>${tips}</ul></div>` : ""}
  </div>`;
}

function useTip(button) {
  const d = (page.drafts || []).find((x) => x.id === button.dataset.id);
  if (!d || !d.note) return;
  const line = d.note.suggestions[Number(button.dataset.useTip)].instruction;
  if (!draftForm.instructions.includes(line)) {
    draftForm.instructions = [draftForm.instructions.trim(), line].filter(Boolean).join(String.fromCharCode(10));
  }
  renderSide(page);
}

async function writeDraft() {
  if (drafting) return;
  drafting = true;
  draftError = "";
  renderSide(page);
  try {
    const seed = latestDraft(page) ? {} : draftSeeds[draftForm.language] || {};
    const body = { ...draftForm, seed_subject: seed.subject || "", seed_body: seed.body || "" };
    const { data } = await api("POST", `/api/projects/${PID}/drafts`, body);
    page.drafts = [...(page.drafts || []), data];
    delete draftSeeds[draftForm.language];
  } catch (err) {
    draftError = err.message.includes("502") ? L("draftFailed") : err.message;
  }
  drafting = false;
  renderSide(page);
}

async function copyDraft(button) {
  const d = (page.drafts || []).find((x) => x.id === button.dataset.id);
  if (!d) return;
  try {
    await navigator.clipboard.writeText(draftText(d, button.dataset.copy));
    button.textContent = L("copied");
    setTimeout(() => { button.textContent = L("copy"); }, 1500);
  } catch (e) {
    const block = button.closest(".draft-block");
    const box = block.querySelector("textarea.draft-edit");
    if (box) box.select();
    else window.getSelection().selectAllChildren(block.querySelector(".draft-text"));
  }
}

const sideBox = document.getElementById("drafts");
sideBox.addEventListener("input", (event) => {
  if (event.target.id === "draft-instructions") draftForm.instructions = event.target.value;
  if (event.target.dataset.seed) {
    draftSeeds[draftForm.language] = { ...draftSeeds[draftForm.language], [event.target.dataset.seed]: event.target.value };
    fitDraftBoxes();
  }
  const field = event.target.dataset.edit;
  if (field) {
    const id = event.target.dataset.id;
    draftEdits[id] = { ...draftEdits[id], [field]: event.target.value };
    fitDraftBoxes();
  }
});
sideBox.addEventListener("focusout", (event) => {
  if (event.target.dataset && event.target.dataset.edit) saveDraftEdit(event.target.dataset.id);
});
sideBox.addEventListener("change", (event) => {
  if (event.target.id !== "draft-language") return;
  draftForm.language = event.target.value;
  draftError = "";
  renderSide(page);
});
sideBox.addEventListener("click", (event) => {
  if (event.target.id === "draft-write") writeDraft();
  const tip = event.target.closest("[data-use-tip]");
  if (tip) useTip(tip);
  const copy = event.target.closest("[data-copy]");
  if (copy) {
    event.preventDefault();
    copyDraft(copy);
  }
});

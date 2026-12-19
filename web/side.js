const LANG_KEY = "quote-side-lang";
let sideLang = "en";
try {
  if (localStorage.getItem(LANG_KEY) === "zh") sideLang = "zh";
} catch (e) { /* fall back to English */ }

const LABELS = {
  zh: {
    todo: "待处理", todoSub: "{n} 项，点一项能跳到对话里那一句", todoCount: "待处理 {n} 项",
    tagQuestion: "问题", tagPrice: "改价钱", tagEngineer: "你交代的", tagManual: "需人工报价",
    askCustomer: "找工程师问清楚，再回复客户", askUser: "找工程师问清楚",
    engineerUser: "按你交代的找工程师确认，再回复客户",
    priceCustomer: "找工程师确认能不能接受客户的价钱", priceUser: "找工程师确认能不能这样改价",
    manualOption: "找工程师给方案 {key} 出价",
    customerWords: "客户原话：", yourWords: "你的原话：", reason: "原因：",
    requirement: "需求", noProduct: "还不知道客户要做什么产品",
    defaulted: "默认", fromModel: "按 {model} 规格", unconfirmed: "待确认", missing: "还缺：", asking: "正在问", optional: "可不答：",
    quote: "报价", version: "第 {n} 版", option: "方案 {key}", noModel: "没有对应的公版",
    bundle: "组合总价（客户几样一起买，每组挑一个）", bundleGroup: "第 {n} 组", bundleOr: " 或 ", bundlePlus: " + ",
    bundleQty: "每款按同样的台数算；客户每款要的台数不一样的话，在对话里告诉我每款几台",
    units: "{n} 台", estimate: "估算", priceList: "按价目表", referencePrice: "参考单价 {v}",
    unitPrice: "单价 {v}", oneTime: "一次性费用 {v}", perUnit: "每台加 {v}",
    details: "展开明细", breakdown: "费用明细（{n} 台）", assumedList: "按默认值算的：", assumedMark: "（假设）",
    open: "还没定的：", sep: "、", semi: "；", colon: "：",
    specCheck: "跟客户要求的核对", specMissing: "规格里没写，待工程师确认", specSays: "这款的规格：",
    specUnconfirmed: "按推断填的，待供应商确认",
    specMismatch: "型号没对上，待工程师确认",
    unitRow: "单价", unitBasis: "价目表价 {list}，加上下面每台加的钱",
    includesEstimate: "含估算", toConfirm: "待确认",
    listPrices: "价目表价", refPrices: "参考单价（价目表里最接近的这一款的价，只当参考，不是这个方案的报价）",
    fromTier: "{tier} 档", priceSource: "出处：Northwind 价目表（{date}）",
    borrowBetween: "价目表没有这个台数的档，按已经达到的 {reached} 档算",
    borrowAbove: "超过价目表最大一档，按 {reached} 档算，量更大的价要另外确认",
    borrowMissing: "{reached} 档在价目表里是空的，退回 {priced} 档的价",
    borrowNoPrice: "价目表里这一款在这个台数以下都没有价",
    borrowBeyondSample: "样品价不是批量价，这个台数的实际价格要另外确认",
  },
  en: {
    todo: "To do", todoSub: "{n} items · click one to jump to it in the chat", todoCount: "{n} to do",
    tagQuestion: "Question", tagPrice: "Price change", tagEngineer: "Your note", tagManual: "Engineer quote",
    engineerUser: "Check with an engineer as you noted, then reply to the customer",
    askCustomer: "Ask an engineer, then reply to the customer", askUser: "Ask an engineer",
    priceCustomer: "Ask an engineer whether the customer's price works", priceUser: "Ask an engineer whether this price change works",
    manualOption: "Get an engineer to price option {key}",
    customerWords: "Customer's words: ", yourWords: "Your words: ", reason: "Reason: ",
    requirement: "Requirements", noProduct: "Product not known yet",
    defaulted: "Default", fromModel: "From {model} spec", unconfirmed: "To confirm", missing: "Still missing: ", asking: "Asking now", optional: "Optional: ",
    quote: "Quote", version: "Version {n}", option: "Option {key}", noModel: "No matching standard model",
    bundle: "Combined total (bought together, one from each group)", bundleGroup: "Group {n}", bundleOr: " or ", bundlePlus: " + ",
    bundleQty: "Each item is quoted at the same quantity; if the customer needs different quantities, tell me in the chat",
    units: "{n} units", estimate: "Estimate", priceList: "Price list", referencePrice: "Reference unit price {v}",
    unitPrice: "Unit price {v}", oneTime: "One-time fees {v}", perUnit: "+{v} per unit",
    details: "Details", breakdown: "Fee breakdown ({n} units)", assumedList: "Assumed: ", assumedMark: " (assumed)",
    open: "Not decided: ", sep: ", ", semi: "; ", colon: ": ",
    specCheck: "Checked against the customer's requirements", specMissing: "Not in the spec, pending engineer review", specSays: "This model's spec: ",
    specUnconfirmed: "Filled in by inference, pending supplier confirmation",
    specMismatch: "Part number not matched, pending engineer review",
    unitRow: "Unit price", unitBasis: "List price {list}, plus the per-unit additions below",
    includesEstimate: "Incl. est.", toConfirm: "To confirm",
    listPrices: "List price", refPrices: "Reference unit price (list price of the closest standard model, for reference only, not the quote for this option)",
    fromTier: "{tier} tier", priceSource: "Source: Northwind price list ({date})",
    borrowBetween: "The price list has no tier for this quantity; priced at the {reached} tier already reached",
    borrowAbove: "Above the largest tier on the price list; priced at the {reached} tier, larger volumes need a confirmed price",
    borrowMissing: "The {reached} tier is blank on the price list; fell back to the {priced} tier price",
    borrowNoPrice: "The price list has no price for this model at or below this quantity",
    borrowBeyondSample: "Sample pricing is not a volume price; the price for this quantity needs confirming",
  },
};
function L(key, fill) {
  return LABELS[sideLang][key].replace(/\{(\w+)\}/g, (_, k) => (fill || {})[k]);
}

function setSideLang(lang) {
  sideLang = lang;
  try { localStorage.setItem(LANG_KEY, lang); } catch (e) { /* switch anyway if it cannot be stored */ }
  load();
}

function renderSide(p) {
  const cards = [todoCard(p), requirementCard(p), quoteCard(p)].join("");
  const toggle = `<div class="lang-switch">
    <button data-lang="en" class="${sideLang === "en" ? "on" : ""}">EN</button><button data-lang="zh" class="${sideLang === "zh" ? "on" : ""}">中</button>
  </div>`;
  document.getElementById("side").innerHTML = cards ? toggle + cards : "";
  document.getElementById("drafts").innerHTML = draftCard(p);
  fitDraftBoxes();
}

function cardHead(title, sub) {
  return `<h2>${esc(title)}</h2>${sub ? `<div class="card-sub">${esc(sub)}</div>` : ""}`;
}

function money(range) {
  if (!range) return "";
  const one = (v) => "$" + Number(v).toLocaleString("en-US", { maximumFractionDigits: 2 });
  if (typeof range === "string") return one(range);
  return range.low === range.high ? one(range.low) : `${one(range.low)} – ${one(range.high)}`;
}

function units(n) {
  return L("units", { n: Number(n).toLocaleString("en-US") });
}

const TODO_ACTIONS = {
  question: { customer: "askCustomer", user: "askUser" },
  price_change: { customer: "priceCustomer", user: "priceUser" },
  engineer_request: { user: "engineerUser" },
};
const TODO_TAGS = { question: "tagQuestion", price_change: "tagPrice", engineer_request: "tagEngineer" };
function todoCount(p) {
  const questions = (p.questions || []).filter((q) => q.handoff).length;
  const manual = ((p.quote && p.quote.options) || []).filter((o) => o.manual_reason).length;
  return questions + manual;
}

function todoCard(p) {
  const items = [];
  for (const q of p.questions || []) {
    if (!q.handoff) continue;
    const tag = L(TODO_TAGS[q.kind]);
    const source = L(q.asked_by === "customer" ? "customerWords" : "yourWords");
    items.push(`<li class="todo-item" data-seq="${q.seq}">
      <div><span class="tag t-man">${tag}</span> ${L(TODO_ACTIONS[q.kind][q.asked_by])}</div>
      <div class="quote-line"><span class="muted">${source}</span>${esc(q.text)}</div></li>`);
  }
  for (const o of (p.quote && p.quote.options) || []) {
    if (!o.manual_reason) continue;
    items.push(`<li>
      <div><span class="tag t-man">${L("tagManual")}</span> ${L("manualOption", { key: esc(o.key) })}</div>
      <div class="quote-line"><span class="muted">${L("reason")}</span>${esc(o.manual_reason)}</div></li>`);
  }
  if (!items.length) return "";
  return `<section class="card side-card">
    ${cardHead(L("todo"), L("todoSub", { n: items.length }))}
    <ul class="todo">${items.join("")}</ul>
  </section>`;
}

function requirementCard(p) {
  const r = p.requirement;
  if (!r.product) {
    return p.messages.length ? `<section class="card side-card">${cardHead(L("requirement"), L("noProduct"))}</section>` : "";
  }
  const isKnown = (f) => f.status === "answered" || f.status === "defaulted";
  const known = r.fields.filter(isKnown);
  const missing = r.fields.filter((f) => !isKnown(f));
  const unconfirmed = (f) => (f.unconfirmed ? ` <span class="tag t-est">${L("unconfirmed")}</span>` : "");
  const fromModel = (f) => (f.from_model
    ? ` <span class="tag t-na">${esc(L("fromModel", { model: f.from_model.model }))}</span>` : "");
  const knownRows = known.map((f) => `<li><span class="muted">${esc(f.name)}${L("colon")}</span>${esc(f.value_name)}${
    f.status === "defaulted" ? ` <span class="tag t-na">${L("defaulted")}</span>` : ""}${fromModel(f)}${unconfirmed(f)}</li>`);
  const must = missing.filter((f) => f.criticality !== "optional");
  const optional = missing.filter((f) => f.criticality === "optional");
  const asking = (f) => (f.status === "asking" ? ` <span class="tag t-ai">${L("asking")}</span>` : "");
  return `<section class="card side-card">
    ${cardHead(L("requirement"), r.product.name)}
    ${knownRows.length ? `<ul class="req">${knownRows.join("")}</ul>` : ""}
    ${must.length ? `<div class="small"><span class="muted">${L("missing")}</span>${must.map((f) => esc(f.name) + asking(f) + unconfirmed(f)).join(L("sep"))}</div>` : ""}
    ${optional.length ? `<div class="small muted">${L("optional")}${optional.map((f) => esc(f.name)).join(L("sep"))}</div>` : ""}
  </section>`;
}

function quoteCard(p) {
  const q = p.quote;
  if (!q) return "";
  const version = p.quote_meta ? L("version", { n: p.quote_meta.version }) : "";
  const options = q.options.map((o) => {
    const name = L("option", { key: esc(o.key) });
    const group = o.slot != null ? ` <span class="tag t-real">${L("bundleGroup", { n: o.slot + 1 })}</span>` : "";
    const title = (o.model ? `${name} · ${esc(o.model)}` : name) + group;
    const sub = o.model ? esc(o.model_name || "") : L("noModel");
    return `<div class="option">
      <h3>${title}</h3>
      ${sub ? `<div class="muted small">${sub}</div>` : ""}
      <div class="why">${esc(o.why)}</div>
      ${specGaps(o)}
      ${o.scenarios.map(scenarioLine).join("")}
      ${optionDetails(o)}
    </div>`;
  }).join("");
  return `<section class="card side-card">
    ${cardHead(L("quote"), [q.archetype.name, version].filter(Boolean).join(" · "))}
    ${bundleBox(q)}
    ${options}
  </section>`;
}

function bundleBox(q) {
  if (!q.bundle) return "";
  const groups = q.bundle.groups.map((g) => g.map((k) => L("option", { key: esc(k) })).join(L("bundleOr"))).join(L("bundlePlus"));
  const same = q.bundle.same_quantity;
  const rows = q.bundle.scenarios.map((s) => `<div class="scenario"><span class="qty">${
    (same ? s.quantities.slice(0, 1) : s.quantities).map(units).join(L("bundlePlus"))}</span> ${
    s.total ? `<span class="total">${money(s.total)}</span>` : `<span class="tag t-man">${L("tagManual")}</span>`}</div>`).join("");
  return `<div class="option"><h3>${L("bundle")}</h3><div class="why">${groups}</div>${rows}
    ${same ? `<div class="muted small">${L("bundleQty")}</div>` : ""}</div>`;
}

function unmatched(c) {
  return Boolean(c.quote && c.unmatched_parts && c.unmatched_parts.length);
}

function specGaps(o) {
  const checks = o.spec_checks || [];
  const missing = checks.filter((c) => !c.quote);
  const unconfirmed = checks.filter((c) => c.quote && c.unconfirmed);
  const mismatch = checks.filter(unmatched);
  const rows = [];
  if (missing.length) {
    const items = missing.map((c) => `${esc(c.name)}（${esc(c.value_name)}）`).join(L("semi"));
    rows.push(`<div class="small"><span class="tag t-est">${L("specMissing")}</span> ${items}</div>`);
  }
  if (unconfirmed.length) {
    const items = unconfirmed.map((c) => `${esc(c.name)}（${esc(c.value_name)}）→ ${esc(c.quote)}`).join(L("semi"));
    rows.push(`<div class="small"><span class="tag t-est">${L("specUnconfirmed")}</span> ${items}</div>`);
  }
  if (mismatch.length) {
    const items = mismatch.map((c) => `${esc(c.name)}（${esc(c.unmatched_parts.join(L("sep")))}）→ ${esc(c.quote)}`).join(L("semi"));
    rows.push(`<div class="small"><span class="tag t-est">${L("specMismatch")}</span> ${items}</div>`);
  }
  return rows.join("");
}

function tierInfo(s) {
  const t = s.manual ? s.reference_tier : s.tier;
  return t && t.flags ? t : null;
}

function borrowText(t) {
  const fill = { reached: esc(t.reached_label), priced: esc(t.priced_label || "") };
  return t.flags.map((f) => {
    if (f === "between_tiers") return L("borrowBetween", fill);
    if (f === "above_max_tier") return L("borrowAbove", fill);
    if (f === "beyond_sample_range") return L("borrowBeyondSample");
    return t.priced_label ? L("borrowMissing", fill) : L("borrowNoPrice");
  }).join(L("semi"));
}

function needsConfirm(t) {
  return t.flags.includes("above_max_tier") || t.flags.includes("tier_price_missing") || t.flags.includes("beyond_sample_range");
}

function borrowLine(s) {
  const t = tierInfo(s);
  if (!t || !t.flags.length) return "";
  const tag = needsConfirm(t) ? `<span class="tag t-est">${L("toConfirm")}</span> ` : "";
  return `<div class="small">${tag}<span class="muted">${borrowText(t)}</span></div>`;
}

function hasEstimate(s) {
  return s.range_estimated || s.lines.some((ln) => ln.status === "priced" && ln.estimated);
}

function scenarioLine(s) {
  if (s.manual) {
    const ref = s.reference_unit_price ? L("referencePrice", { v: money(s.reference_unit_price) }) : "";
    return `<div class="scenario"><span class="qty">${units(s.quantity)}</span> <span class="tag t-man">${L("tagManual")}</span>
      ${ref ? `<div class="muted small">${ref}</div>` : ""}${borrowLine(s)}</div>`;
  }
  const tag = hasEstimate(s) ? ` <span class="tag t-est">${L("estimate")}</span>` : ` <span class="tag t-real">${L("priceList")}</span>`;
  const parts = [L("unitPrice", { v: money(s.unit_price) })];
  if (s.one_time) parts.push(L("oneTime", { v: money(s.one_time) }));
  return `<div class="scenario"><span class="qty">${units(s.quantity)}</span> <span class="total">${money(s.total)}</span>${tag}
    <div class="muted small">${parts.join(" · ")}</div>${borrowLine(s)}</div>`;
}

function listPriceBlock(o) {
  const rows = [];
  let source = null;
  for (const s of o.scenarios) {
    const t = tierInfo(s);
    const price = s.manual ? s.reference_unit_price : s.list_unit_price;
    if (!t || !price) continue;
    source = t;
    const tag = needsConfirm(t) ? `<span class="tag t-est">${L("toConfirm")}</span>` : `<span class="tag t-real">${L("priceList")}</span>`;
    const tier = L("fromTier", { tier: esc(t.priced_label) });
    rows.push(`<tr><td>${units(s.quantity)}（${tier}）</td><td class="num">${money(price)}</td><td>${tag}</td></tr>`);
    if (t.flags.length) rows.push(`<tr class="basis"><td colspan="3" class="muted small">${borrowText(t)}</td></tr>`);
  }
  if (!rows.length) return "";
  const title = o.manual_reason ? L("refPrices") : L("listPrices");
  return `<div class="small muted">${title}</div><table class="lines">${rows.join("")}</table>
    <div class="small muted" title="${esc(source.source_file)}">${L("priceSource", { date: esc(source.source_date) })}</div>`;
}

function optionDetails(o) {
  const blocks = [];
  const checks = (o.spec_checks || []).map((c) => `<tr><td>${esc(c.name)}${L("colon")}${esc(c.value_name)}</td><td>${
    c.quote
      ? (c.unconfirmed ? `<span class="tag t-est">${L("specUnconfirmed")}</span>` : "") +
        (unmatched(c) ? `<span class="tag t-est">${L("specMismatch")}</span>` : "")
      : `<span class="tag t-est">${L("specMissing")}</span>`}</td></tr>${
    c.quote ? `<tr class="basis"><td colspan="2" class="muted small">${L("specSays")}${esc(c.quote)}</td></tr>` : ""}`);
  if (checks.length) {
    blocks.push(`<div class="small muted">${L("specCheck")}</div><table class="lines">${checks.join("")}</table>`);
  }
  const listPrices = listPriceBlock(o);
  if (listPrices) blocks.push(listPrices);
  const first = o.scenarios[0];
  if (first) {
    const rows = first.lines.filter((ln) => ln.status !== "not_applicable").map((ln) => {
      const amount = [ln.one_time ? money(ln.one_time) : "", ln.unit_price_add ? L("perUnit", { v: "$" + ln.unit_price_add }) : ""]
        .filter(Boolean).join(L("sep"));
      const tag = ln.status === "needs_manual" ? `<span class="tag t-man">${esc(ln.status_name)}</span>`
        : ln.status === "needs_input" ? `<span class="tag t-est">${esc(ln.status_name)}</span>`
        : ln.status === "reference" ? [`<span class="tag t-est">${esc(ln.status_name)}</span>`,
          ln.estimated ? `<span class="tag t-est">${L("estimate")}</span>` : ""].filter(Boolean).join(" ")
        : [ln.partial ? `<span class="tag t-est">${esc(ln.status_name)}</span>` : "",
          ln.estimated ? `<span class="tag t-est">${L("estimate")}</span>` : ""].filter(Boolean).join(" ");
      const basis = ln.basis ? `<tr class="basis"><td colspan="3" class="muted small">${esc(ln.basis)}</td></tr>` : "";
      return `<tr><td>${esc(ln.name)}</td><td class="num">${amount}</td><td>${tag}</td></tr>${basis}`;
    });
    if (!first.manual) {
      const added = first.lines.filter((ln) => ln.status === "priced" && ln.unit_price_add);
      if (added.length) {
        const tag = added.some((ln) => ln.estimated) ? `<span class="tag t-est">${L("includesEstimate")}</span>` : "";
        const basis = first.list_unit_price ? L("unitBasis", { list: money(first.list_unit_price) }) : "";
        rows.unshift(`<tr><td>${L("unitRow")}</td><td class="num">${money(first.unit_price)}</td><td>${tag}</td></tr>${
          basis ? `<tr class="basis"><td colspan="3" class="muted small">${basis}</td></tr>` : ""}`);
      }
    }
    if (rows.length) {
      blocks.push(`<div class="small muted">${L("breakdown", { n: Number(first.quantity).toLocaleString("en-US") })}</div>
        <table class="lines">${rows.join("")}</table>`);
    }
  }
  const assumed = [
    ...o.assumed.map((f) => `${esc(f.name)}${L("colon")}${esc(f.value_name)}${L("assumedMark")}`),
    ...o.defaulted.map((f) => `${esc(f.name)}${L("colon")}${esc(f.value_name)}`),
  ];
  if (assumed.length) blocks.push(`<div class="small"><span class="muted">${L("assumedList")}</span>${assumed.join(L("semi"))}</div>`);
  const open = [...o.unresolved.map((u) => u.name), ...o.open_splits.map((sp) => sp.name)];
  if (open.length) blocks.push(`<div class="small"><span class="muted">${L("open")}</span>${open.map(esc).join(L("sep"))}</div>`);
  if (!blocks.length) return "";
  return `<details class="details"><summary>${L("details")}</summary>${blocks.join("")}</details>`;
}

document.getElementById("side").addEventListener("click", (event) => {
  const lang = event.target.closest(".lang-switch button");
  if (lang) {
    if (lang.dataset.lang !== sideLang) setSideLang(lang.dataset.lang);
    return;
  }
  const item = event.target.closest(".todo-item");
  if (!item) return;
  const target = document.querySelector(`.msg[data-seq="${item.dataset.seq}"]`);
  if (!target) return;
  target.scrollIntoView({ behavior: "smooth", block: "center" });
  target.classList.add("flash");
  setTimeout(() => target.classList.remove("flash"), 1500);
});

"""Hard-coded texts in Chinese and English: fallbacks used when the model output is rejected,
connectors, progress hints.
"""

import os

from i18n import lookup

# Language the agent uses when it talks to the salesperson: "en" or "zh".
SALES_LANGUAGE = os.environ.get("SALES_LANGUAGE", "en")

TEXTS = {
    "ask_fields": {
        "zh": "还缺这几项才能报价，你知道的直接告诉我，不知道的需要问客户：",
        "en": "These are still needed for a quote. Tell me what you know; ask the customer for the rest:",
    },
    "ask_fields_item": {
        "zh": "{field}：{options}",
        "en": "{field}: {options}",
    },
    "if_unanswered": {
        "zh": "（没回答先按「{value}」算）",
        "en": " (if not answered, we will assume: {value})",
    },
    "if_unanswered_target_markets": {
        "zh": "（没回答认证费先按「{value}」估一个参考价，不计入总价）",
        "en": " (if not answered, certification is estimated for {value} as a reference only, not included in the total)",
    },
    "bundle_note": {
        "zh": "客户要几样一起买：{groups}，组合总价见报价卡片。每款先按同样的台数算；客户每款要的台数如果不一样，请告诉我每款各要几台，不回答就按每款一样算。",
        "en": "The customer is buying these together: {groups}; see the quote card for the combined total. Each item is quoted at the same quantity; if the customer needs different quantities per item, tell me how many of each, otherwise we keep them the same.",
    },
    "bundle_note_quantities": {
        "zh": "客户要几样一起买：{groups}，按客户分开说的台数算（{quantities}），组合总价见报价卡片。",
        "en": "The customer is buying these together: {groups}, at the quantities given for each ({quantities}); see the quote card for the combined total.",
    },
    "bundle_option": {"zh": "方案 {key}（{model}）", "en": "Option {key} ({model})"},
    "moq_note": {
        "zh": "提醒：客户自己说起订量是 {moq} 台，这次按客户要的 {quantities}报价，低于这个起订量。这个台数能不能做，回客户前请跟工厂确认。",
        "en": "Note: the customer said the minimum order is {moq} units, but this quote is for {quantities}, below that minimum. Please confirm with the factory whether this quantity is possible before replying.",
    },
    "bundle_or": {"zh": "或", "en": " or "},
    "bundle_pick": {"zh": "{options}挑一个", "en": "one of {options}"},
    "bundle_plus": {"zh": "，加上", "en": ", plus "},
    "tier_notes": {"zh": "（{parts}）", "en": " ({parts})"},
    "tier_parts_sep": {"zh": "；", "en": "; "},
    "tier_models_list": {"zh": "{models} 价目表上有价的台数：{tiers}", "en": "list prices for {models} exist at: {tiers}"},
    "tier_qty": {"zh": "{qty} 台", "en": "{qty} units"},
    "tier_sample_qty": {"zh": "样品 {low}–{high} 台", "en": "samples {low}–{high}"},
    "ask_product": {
        "zh": "客户想做的是什么产品？我们现有 {names}；都不像的话按通用硬件记。",
        "en": "What product does the customer want to make? Our current lines are {names}; anything else is recorded as general hardware.",
    },
    "goodbye": {
        "zh": "好的，这个询价先停在这里，已有的需求都记下了。",
        "en": "OK, this inquiry stops here. Everything the customer has said so far is recorded.",
    },
    "handoff": {
        "zh": "需要你找工程师确认：{question}",
        "en": "Please check with an engineer: {question}",
    },
    "quote_unchanged": {
        "zh": "按客户说的改动重算了，结果跟上一版一样，在线报价算不出这个改动，上一版报价不变。",
        "en": "I re-ran the quote with the customer's change, but the result is the same as the previous version; "
              "the online quote can't calculate this change, so the previous quote stands.",
    },
    "price_change": {
        "zh": "在线报价改不了价钱，报价都是按价目表算的，这句先记下了。",
        "en": "The online quote can't change prices; every quote is calculated from the price list. I've noted this.",
    },
    "engineer_request": {
        "zh": "记下了，已放进待处理；写回信时会跟客户说这件事跟工程师确认后再回复。",
        "en": "Noted and added to the to-do list; the reply to the customer will say we'll confirm this with our engineers and get back.",
    },
    "which_option": {
        "zh": "客户接受的是哪个方案？{options}，也可以几个都要。",
        "en": "Which option did the customer accept? {options}. It can be more than one.",
    },
    "accept": {
        "zh": "已记下客户接受的方案：{options}。这是即时估价，正式报价需要你找工程师出。",
        "en": "Recorded the option the customer accepted: {options}. This is an instant estimate; please get the formal quotation from an engineer.",
    },
    "progress_reading": {
        "zh": "正在看你发的内容…",
        "en": "Reading your message…",
    },
    "progress_options": {
        "zh": "正在挑选合适的方案…",
        "en": "Finding suitable options…",
    },
    "progress_quote": {
        "zh": "正在整理报价…",
        "en": "Preparing your quote…",
    },
    "progress_writing": {
        "zh": "正在写回复…",
        "en": "Writing a reply…",
    },
    "notice_no_product": {
        "zh": "还没确定客户要做什么产品，先按通用硬件记需求；之后说清是什么产品，会按那一类重新问。",
        "en": "The product isn't clear yet, so the requirements are recorded as general hardware for now; "
              "once the product is clear, I'll ask again based on that category.",
    },
    "notice_not_listed": {
        "zh": "客户要的产品不在我们现有产品线里，先按通用硬件记需求；报价需要你找工程师评估。",
        "en": "The customer's product isn't in our current lines, so the requirements are recorded as general hardware; "
              "please have an engineer evaluate it for the quote.",
    },
    "notice_named": {
        "zh": "客户提到的 {model} 是价目表上的现成产品：原样购买或贴牌按价目表报，要改动的需要你找工程师评估。",
        "en": "The {model} the customer mentioned is an off-the-shelf product on our price list: buying it as is or white-labeling it "
              "is quoted from the price list; for changes, please have an engineer evaluate it.",
    },
    "notice_unused": {
        "zh": "客户提到的 {models} 不是「{category}」这一类的公版，报价会从这一类现有的公版里挑。",
        "en": "The {models} the customer mentioned isn't a standard model in the {category} category, so the quote uses this category's existing standard models.",
    },
    "notice_versions_same": {
        "zh": "客户说的 {stem} 有 {count} 个版本：{models}，各数量档的价格一样。请跟客户确认要哪一个。",
        "en": "The {stem} the customer mentioned comes in {count} versions: {models}, priced the same at every quantity tier. "
              "Please confirm with the customer which one they want.",
    },
    "notice_versions_differ": {
        "zh": "客户说的 {stem} 有 {count} 个版本，价格不一样：{prices}（数量越多越接近低的那一头）。请跟客户确认要哪一个。",
        "en": "The {stem} the customer mentioned comes in {count} versions with different prices: {prices} "
              "(larger quantities are closer to the low end). Please confirm with the customer which one they want.",
    },
    "notice_route_new_design": {
        "zh": "没有说是在哪一款公版的基础上改，先按全新开发记。如果是基于我们某一款公版重新设计，请告诉我型号。",
        "en": "No standard model was named as the base, so this is recorded as a new design for now. "
              "If it is a redesign of one of our standard models, please tell me which model.",
    },
    "notice_version_price": {"zh": "{model} 每台 {low} 到 {high}", "en": "{model} {low} to {high} per unit"},
    "quote_head": {"zh": "报价：", "en": "Quote: "},
    "quote_option": {"zh": "{key} 方案 {model}", "en": "Option {key} {model}"},
    "quote_option_no_model": {"zh": "{key} 方案（没有对应的公版）", "en": "Option {key} (no matching standard model)"},
    "quote_price": {"zh": "{quantity} 台 {low} 到 {high}", "en": "{quantity} units {low} to {high}"},
    "quote_manual": {"zh": "{quantity} 台需人工报价", "en": "{quantity} units: quoted by our engineer"},
    "value_units": {"zh": "{n} 台", "en": "{n} units"},
    "value_units_range": {"zh": "{low} ~ {high} 台", "en": "{low} ~ {high} units"},
    "value_weeks": {"zh": "{n} 周", "en": "{n} weeks"},
    "value_no_samples": {"zh": "不做样品", "en": "No samples"},
    "status_priced": {"zh": "已算", "en": "Included"},
    "status_partial": {"zh": "只算了一部分，其余待确认", "en": "Partly included; the rest to be confirmed"},
    "status_not_applicable": {"zh": "不适用", "en": "Not applicable"},
    "status_needs_input": {"zh": "还缺信息", "en": "Needs more information"},
    "status_needs_manual": {"zh": "待工程师确认", "en": "Pending engineer review"},
    "status_reference": {"zh": "参考价，不计入总价", "en": "Reference only, not included in the total"},
    "tier_between_tiers": {
        "zh": "台数在两档之间，按已经达到的那一档报",
        "en": "The quantity falls between two price tiers, so it is quoted at the tier already reached",
    },
    "tier_above_max_tier": {
        "zh": "超过价目表最大一档，按最大一档报，量更大可另议",
        "en": "The quantity exceeds our largest price tier, so it is quoted at that tier; larger volumes can be discussed",
    },
    "tier_beyond_sample_range": {
        "zh": "超过样品档、没到第一个量产档，价目表没有这个台数的价，先按样品价报，实际价格要另外确认",
        "en": "This quantity is above our sample range but below our first volume tier, so sample pricing is shown; the price for this quantity is to be confirmed",
    },
    "tier_tier_price_missing": {
        "zh": "价目表这一档没有价，按数量更少、有价的那一档报",
        "en": "This tier has no list price, so it is quoted at the nearest smaller tier that has one",
    },
    "example_prefix": {"zh": "例：", "en": "e.g. "},
    "why_record": {
        "zh": "按客户描述的产品记下需求，交给工程师评估",
        "en": "Requirements recorded from the customer's description and passed to an engineer for evaluation",
    },
    "why_record_as_is": {
        "zh": "按客户描述的产品记下需求，交给工程师评估；客户要原样购买的话，要问清是价目表上的哪一款",
        "en": "Requirements recorded from the customer's description and passed to an engineer for evaluation; "
              "if the customer wants to buy a product as is, ask which model on our price list",
    },
    "why_as_is": {
        "zh": "按价目表上的 {model} 原样购买报价",
        "en": "Quoted from our price list: {model}, bought as is",
    },
    "why_white_label": {
        "zh": "按价目表上的 {model} 公版贴牌报价",
        "en": "Quoted from our price list: {model}, white-labeled with the customer's branding",
    },
    "why_assume_white_label": {
        "zh": "按价目表上的 {model} 公版贴牌报价；客户如果只要原样购买、不贴牌，改成原样购买",
        "en": "Quoted from our price list: {model}, white-labeled with the customer's branding; "
              "if the customer only wants to buy it as is without branding, switch to as-is",
    },
    "why_modify": {
        "zh": "在价目表上的 {model} 基础上改动，附上它的价目表单价，仅供参考",
        "en": "Changes based on the {model} from our price list; its list unit price is attached for reference only",
    },
    "why_fallback": {
        "zh": "按{group}里的 {model}{picks}拟的参考方案",
        "en": "Reference option based on the {model} from {group}{picks}",
    },
    "why_supplement_unconfirmed": {
        "zh": "{label}：{value}（推断的，还没跟供应商确认），客户要的是 {asked}，两边对不对得上需要确认。",
        "en": "{label}: {value} (inferred, not yet confirmed with the supplier). The customer asked for {asked}; whether the two match needs to be confirmed.",
    },
    "why_supplement_confirmed": {
        "zh": "{label}：{value}，客户要的是 {asked}，两边对不对得上需要确认。",
        "en": "{label}: {value}. The customer asked for {asked}; whether the two match needs to be confirmed.",
    },
    "option_reference_only": {
        "zh": "参考 {model}（只是最接近的现有产品，不是方案本身）",
        "en": "Reference: {model} (only the closest existing product, not the proposal itself)",
    },
}

PROGRESS = {
    "pick_archetype": "progress_reading",
    "extract_answers": "progress_reading",
    "classify_quote_feedback": "progress_reading",
    "generate_options": "progress_options",
    "price_quote": "progress_quote",
    "present_quote": "progress_quote",
    "write_ai_message": "progress_writing",
    "answer_before_quote": "progress_writing",
    "answer_after_quote": "progress_writing",
    "confirm_accept": "progress_writing",
}

OPTION_GAP = {"zh": "；", "en": "; "}
PART_GAP = {"zh": "，", "en": ", "}

JOINERS = {"zh": "、", "en": ", "}
SPLIT_JOINER = " / "
OPTION_LABELS = {"zh": "{key}（{model}）", "en": "{key} ({model})"}


def text(name: str, language: str | None, **fill) -> str:
    """Fetch a fixed text in the given language and fill in its placeholders."""
    return lookup.pick(TEXTS[name], language).format(**fill)


def join(names: list[str], language: str | None) -> str:
    """Join names with the list separator of the language."""
    return lookup.pick(JOINERS, language).join(names)


def gap(kind: str, language: str | None) -> str:
    """Separator between two text segments in the given language."""
    return lookup.pick({"option": OPTION_GAP, "part": PART_GAP}[kind], language)


def option_label(key: str, model: str, language: str | None) -> str:
    """Render an option as 'key (model)'."""
    return lookup.pick(OPTION_LABELS, language).format(key=key, model=model)


def progress(node: str, language: str | None) -> str | None:
    """Progress hint shown on the page while a node runs."""
    name = PROGRESS.get(node)
    return text(name, language) if name else None

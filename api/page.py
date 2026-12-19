"""Turn graph state into the project page payload. Shared by the read endpoint and the
streaming endpoints, which push the same payload when a run finishes.
"""

from quote_graph import customer_sheet, fixed_text
from quote_graph.requirement_view import requirement_view
from quote_graph.state import SPEAKER_PREFIXES


def _message(line: str) -> dict:
    """Convert one state message line into a chat item (prefix removed, speaker tagged)."""
    for speaker, prefix in SPEAKER_PREFIXES.items():
        if line.startswith(prefix):
            return {"speaker": speaker, "text": line.removeprefix(prefix)}
    raise ValueError(f"a line in messages is from neither the customer, the user nor the AI: {line[:40]!r}")


def _matched(lines: list[str], records: list[dict]) -> dict[int, dict]:
    """Pick the message rows that line up with the conversation in state, ordered by seq."""
    out = {}
    for r in records:
        if r["seq"] <= len(lines) and lines[r["seq"] - 1] == SPEAKER_PREFIXES[r["speaker"]] + r["text"]:
            out[r["seq"]] = r
    return out


def _quote_meta(matched: dict[int, dict]) -> dict | None:
    """Version and knowledge version of the quote currently on the page."""
    quotes = [r for _, r in sorted(matched.items()) if r["kind"] == "quote"]
    if not quotes:
        return None
    return {"version": quotes[-1]["quote_version"], "knowledge_version": quotes[-1]["knowledge_version"]}


def quote_version(state: dict, records: list[dict]) -> int | None:
    """Version number of the quote shown on the page; reply drafts are written against it."""
    meta = _quote_meta(_matched(state["messages"], records))
    return None if meta is None else meta["version"]


def _pick(d: dict, keys: tuple[str, ...]) -> dict:
    """Keep only the given keys of a dict."""
    return {k: d[k] for k in keys}


FIELD_KEYS = ("key", "name", "value", "value_name")
LINE_KEYS = ("key", "name", "status", "partial", "status_name", "one_time", "unit_price_add", "unit_name", "estimated")
SCENARIO_KEYS = ("quantity", "manual", "unit_price", "one_time", "total", "estimate_class", "range_estimated", "reference_unit_price")
OPTION_KEYS = ("key", "model", "model_name", "why", "manual_reason")
GAP_KEYS = ("key", "name", "criticality", "state")


def _scenario(s: dict) -> dict:
    """One quantity scenario with only the customer-facing keys."""
    return {
        **_pick(s, SCENARIO_KEYS),
        "tier": {"note_names": s["tier"]["note_names"]} if s["tier"] else None,
        "lines": [_pick(ln, LINE_KEYS) for ln in s["lines"]],
    }


def customer_quote(view: dict) -> dict:
    """Reduce the quote view in state to the customer-facing version."""
    options = [
        {
            **_pick(o, OPTION_KEYS),
            "assumed": [_pick(f, FIELD_KEYS) for f in o["assumed"]],
            "defaulted": [_pick(f, FIELD_KEYS) for f in o["defaulted"]],
            "unresolved": [_pick(u, ("key", "name")) for u in o["unresolved"]],
            "open_splits": [
                {**_pick(sp, ("key", "name")), "values": [_pick(f, FIELD_KEYS) for f in sp["values"]]} for sp in o["open_splits"]
            ],
            "scenarios": [_scenario(s) for s in o["scenarios"]],
        }
        for o in view["options"]
    ]
    return {
        "archetype": _pick(view["archetype"], ("key", "name")),
        "can_quote": view["can_quote"],
        "options": options,
        "gaps": [_pick(g, GAP_KEYS) for g in view["gaps"]],
    }


TERMS_LANGUAGES = ("zh", "en")


def _quote_in(state: dict, terms: str) -> dict | None:
    """The quote for the quote card, in the requested terminology; None before the first quote."""
    if state["quote_view"] is None or terms == fixed_text.SALES_LANGUAGE:
        return state["quote_view"]
    return customer_sheet.sheet_view(state, terms)


def project_page(
    project_id: str, project: dict, state: dict | None, records: list[dict], drafts: list[dict], terms: str
) -> dict:
    """Assemble the full project page payload."""
    if state is None:
        return {
            "id": project_id,
            **project,
            "messages": [],
            "example": None,
            "requirement": {"product": None, "fields": []},
            "questions": [],
            "quote": None,
            "quote_meta": None,
            "drafts": drafts,
        }
    ai_message = state["ai_message"]
    example = ai_message.get("example") if ai_message else None

    lines = state["messages"]
    matched = _matched(lines, records)

    return {
        "id": project_id,
        **project,
        "messages": [
            {**_message(line), "handoff": matched[i]["handoff"] if i in matched else False}
            for i, line in enumerate(lines, start=1)
        ],
        "example": example,
        "requirement": requirement_view(state, terms),
        "questions": state["asked_questions"],
        "quote": _quote_in(state, terms),
        "quote_meta": _quote_meta(matched),
        "drafts": drafts,
    }

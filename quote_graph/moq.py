"""Detect a minimum order quantity stated by the customer and warn the salesperson when the
quoted quantity is below it.
"""

import json
import re

from quote_graph import llm
from quote_graph.prompt_parts import SPEAKERS_NOTE
from quote_graph.state import SAID_PREFIXES

KEYWORDS = re.compile(r"minimum|\bmoq\b|min\.?\s*order|起订|最低订|最少订|最小订|最低起|最少要订", re.I)

PROMPT = """You are reading a conversation sent by a salesperson at a company that builds AI hardware on an ODM/OEM basis.
Find the minimum order quantity (MOQ) the customer themselves stated, in units.
""" + SPEAKERS_NOTE + """

Rules:
1. Only an MOQ number explicitly stated in a "Customer: " or "Sales: " line counts
   (e.g. 'we understand the standard minimum for logo and custom packaging is 1,000 units' -> 1000).
   How many units the customer wants to order is not an MOQ ('first order 100 units' does not count).
2. If no MOQ is stated, or one is mentioned without a number, moq is null and evidence is an empty string.
3. If several are stated, use the one about branding or customisation; if none is, use the last one.
4. evidence is the short verbatim span stating the number: one continuous span of a "Customer: " or "Sales: " line
   that includes the number."""

SCHEMA = {
    "name": "read_moq",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["moq", "evidence"],
        "properties": {"moq": {"type": ["integer", "null"]}, "evidence": {"type": "string"}},
    },
}


def _said(messages: list[str]) -> list[str]:
    """Lines sent by the salesperson with prefixes removed; AI lines are ignored."""
    prefixes = tuple(SAID_PREFIXES.values())
    return [m.removeprefix(p) for m in messages for p in prefixes if m.startswith(p)]


def _squash(text: str) -> str:
    """Lowercase and strip whitespace, for matching quoted text."""
    return re.sub(r"\s+", "", text).lower()


def _problems(payload: dict, said: list[str]) -> list[str]:
    """Validate the model reply."""
    moq = payload["moq"]
    if moq is None:
        return []
    evidence = payload["evidence"].strip()
    for prefix in SAID_PREFIXES.values():
        evidence = evidence.removeprefix(prefix).strip()
    if moq <= 0:
        return [f"moq must be greater than 0, got {moq}"]
    if not evidence or not any(_squash(evidence) in _squash(s) for s in said):
        return [f"evidence '{evidence}' is not in what the customer or sales said"]
    if str(moq) not in re.findall(r"\d+", evidence.replace(",", "")):
        return [f"moq {moq} must appear in evidence '{evidence}'"]
    return []


def read_moq(client, messages: list[str], config: llm.LLMConfig) -> int | None:
    """The MOQ the customer stated, or None (not stated, call failed, or failed validation)."""
    said = _said(messages)
    if not any(KEYWORDS.search(s) for s in said):
        return None
    prompt = [{"role": "system", "content": PROMPT}, {"role": "user", "content": "Conversation:\n" + "\n".join(messages)}]
    try:
        payload = llm.call_json(client, prompt, SCHEMA, config)
        problems = _problems(payload, said)
        if problems:
            retry = [
                *prompt,
                {"role": "assistant", "content": json.dumps(payload, ensure_ascii=False)},
                {"role": "user", "content": "The reply above has these problems. Answer again in full:\n" + "\n".join(f"- {p}" for p in problems)},
            ]
            payload = llm.call_json(client, retry, SCHEMA, config)
            problems = _problems(payload, said)
    except llm.LLMCallFailed as err:
        problems = [str(err)]
    if problems:
        print("[moq] treating as no MOQ stated: " + "; ".join(problems))
        return None
    return payload["moq"]


def below_moq(view: dict, moq: int | None) -> list[int]:
    """Quoted quantities that fall below the stated MOQ."""
    if moq is None:
        return []
    return sorted({s["quantity"] for o in view["options"] for s in o["scenarios"] if s["quantity"] < moq})

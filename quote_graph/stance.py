"""For each model number mentioned, decide whether it is wanted, excluded or merely mentioned,
and whether several models are bought together as a bundle.
"""

import json
import re
from dataclasses import dataclass

from quote_graph import knowledge, llm, named
from quote_graph.prompt_parts import SALES_FIRST, SPEAKERS_NOTE
from quote_graph.state import SAID_PREFIXES, USER_PREFIX

WANT = "want"
EXCLUDE = "exclude"
MENTION = "mention"
STANCES = (WANT, EXCLUDE, MENTION)

SYSTEM_PROMPT = """You are reading a conversation sent by a salesperson at a company that builds AI hardware on an ODM/OEM basis.
The conversation names several models from our price list. For each model decide: wanted, excluded, or merely mentioned.
""" + SPEAKERS_NOTE + """

The three stances:
want      they want to use it, quote it or compare it (e.g. 'go with pt30', 'quote pt20 too', 'pt30 or pt20, which is better')
exclude   they do not want it (e.g. 'don't push PT30', 'anything except PT30', 'forget PT30')
mention   they only ask about it or use it as a reference (e.g. 'does PT30 have eSIM', 'how much more than PT30')

Rules:
1. Answer for every model; none may be skipped.
2. When statements about one model change over time, the final decision counts (first 'go with pt30', later
   'drop pt30, use pt20' -> pt30 is exclude, pt20 is want). A later question is not a change of mind.
3. """ + SALES_FIRST + """
4. Only "Customer: " and "Sales: " lines count; "AI: " lines do not (a model in an AI quote does not mean sales wants it).
5. evidence is the short verbatim span supporting the stance. It must be one continuous span of a "Customer: " or "Sales: "
   line and must mention the model.
6. Models may be written differently from the list: case, spaces, hyphens and the leading NW- may all differ
   ('pt30' is NW-PT30)."""


def build_schema(models: list[str]) -> dict:
    """JSON schema: one stance per mentioned model."""
    one = {
        "type": "object",
        "additionalProperties": False,
        "required": ["stance", "evidence"],
        "properties": {"stance": {"type": "string", "enum": list(STANCES)}, "evidence": {"type": "string"}},
    }
    return {
        "name": "read_stances",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": list(models),
            "properties": {m: one for m in models},
        },
    }


def build_messages(messages: list[str], models: list[str]) -> list[dict]:
    """Build the system and user messages."""
    names = {p["model"]: p["name"] for p in knowledge.catalog()["products"]}
    lines = ["Models named:", *[f"- {m} ({names[m]})" for m in models], "", "Conversation:", *messages]
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "\n".join(lines)}]


def _squash(text: str) -> str:
    """Lowercase and strip whitespace, for matching quoted evidence."""
    return re.sub(r"\s+", "", text).lower()


def _problems(payload: dict, messages: list[str], models: list[str]) -> list[str]:
    """Validate each stance against the conversation."""
    prefixes = tuple(SAID_PREFIXES.values())
    said = [_squash(m.removeprefix(p)) for m in messages for p in prefixes if m.startswith(p)]

    problems = []
    for m in models:
        if m not in payload:
            problems.append(f"{m} is missing")
            continue
        evidence = payload[m]["evidence"].strip()
        for prefix in SAID_PREFIXES.values():
            evidence = evidence.removeprefix(prefix).strip()
        if not evidence:
            problems.append(f"evidence for {m} is empty")
        elif not any(_squash(evidence) in s for s in said):
            problems.append(f"evidence for {m} '{evidence}' is not in what the customer or sales said")
        elif not named.named_models([USER_PREFIX + evidence], [m]):
            problems.append(f"evidence for {m} '{evidence}' does not mention {m}")
    return problems


def read_stances(client, messages: list[str], models: list[str], config: llm.LLMConfig) -> dict[str, str]:
    """Stance per mentioned model. Never raises: everything counts as a mention on failure."""
    if not models:
        return {}

    prompt = build_messages(messages, models)
    schema = build_schema(models)
    try:
        payload = llm.call_json(client, prompt, schema, config)
        problems = _problems(payload, messages, models)

        if problems:
            retry = [
                *prompt,
                {"role": "assistant", "content": json.dumps(payload, ensure_ascii=False)},
                {"role": "user", "content": "The reply above has these problems. Answer again in full:\n" + "\n".join(f"- {p}" for p in problems)},
            ]
            payload = llm.call_json(client, retry, schema, config)
            problems = _problems(payload, messages, models)
    except llm.LLMCallFailed as err:
        problems = [str(err)]

    if problems:
        print("[stance] treating all as mention: " + "; ".join(problems))
        return {m: MENTION for m in models}
    return {m: payload[m]["stance"] for m in models}


BUNDLE_PROMPT = """You are reading a conversation sent by a salesperson at a company that builds AI hardware on an ODM/OEM basis.
The customer wants several models from our price list. Decide whether they are alternatives (the customer will pick one)
or are bought together.
""" + SPEAKERS_NOTE + """

Group the models:
- Models in the same group are alternatives; the customer picks one (e.g. 'AT03 or AT05', 'quote both so we can compare').
- Different groups are bought together, one model from each (e.g. 'an AT03 or AT05 tracker plus a KW01 watch'
  -> AT03 and AT05 in one group, KW01 in another).
- Models that are only compared go into one group. When unsure, use one group.

Quantity per group: if the customer states a quantity for the group, put it in quantity and copy the short span that states
it (including the number) into quantity_evidence. Otherwise (e.g. only 'first order 100 units') quantity is null and
quantity_evidence is an empty string. A later correction wins.

Rules:
1. Every model goes into exactly one group.
2. Only "Customer: " and "Sales: " lines count; "AI: " lines do not.
3. evidence is the short verbatim span supporting the grouping, one continuous span of a "Customer: " or "Sales: " line.
   With two or more groups it must mention models from different groups: choose the sentence that names the models, not a
   later one that only says 'trackers' or 'watches'.
4. Models may be written differently from the list: case, spaces, hyphens and the leading NW- may all differ
   ('at03' is NW-AT03)."""


@dataclass
class Bundle:
    """Groups of a bundle purchase and the quantity of each group."""
    groups: list[list[str]]
    quantities: list[int | None]


def build_bundle_schema(models: list[str]) -> dict:
    """JSON schema for bundle groups."""
    group = {
        "type": "object",
        "additionalProperties": False,
        "required": ["models", "quantity", "quantity_evidence"],
        "properties": {
            "models": {"type": "array", "items": {"type": "string", "enum": list(models)}},
            "quantity": {"type": ["integer", "null"]},
            "quantity_evidence": {"type": "string"},
        },
    }
    return {
        "name": "read_bundle",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["groups", "evidence"],
            "properties": {"groups": {"type": "array", "items": group}, "evidence": {"type": "string"}},
        },
    }


def _strip_said(text: str) -> str:
    """Remove speaker prefixes the model copied along with a quote."""
    text = text.strip()
    for prefix in SAID_PREFIXES.values():
        text = text.removeprefix(prefix).strip()
    return text


def _bundle_problems(payload: dict, messages: list[str], models: list[str]) -> list[str]:
    """Validate bundle groups and quantities."""
    groups = [list(dict.fromkeys(g["models"])) for g in payload["groups"] if g["models"]]
    problems = [f"{m} must be in exactly one group, found in {sum(m in g for g in groups)}" for m in models
                if sum(m in g for g in groups) != 1]
    prefixes = tuple(SAID_PREFIXES.values())
    said = [_squash(m.removeprefix(p)) for m in messages for p in prefixes if m.startswith(p)]
    lines = [_strip_said(line) for line in payload["evidence"].split("\n") if _strip_said(line)]
    evidence = " ".join(lines)
    if not lines:
        problems.append("evidence is empty")
    elif not all(any(_squash(line) in s for s in said) for line in lines):
        problems.append(f"evidence '{evidence}' is not in what the customer or sales said")
    elif len(groups) >= 2:
        found = named.named_models([USER_PREFIX + evidence], models)
        if sum(any(m in g for m in found) for g in groups) < 2:
            problems.append(f"with two or more groups, evidence '{evidence}' must mention models from different groups")
    for n, g in enumerate([g for g in payload["groups"] if g["models"]], 1):
        qty = g["quantity"]
        if qty is None:
            continue
        quote = _strip_said(g["quantity_evidence"])
        if qty <= 0:
            problems.append(f"quantity of group {n} must be greater than 0, got {qty}")
        elif not quote or not any(_squash(quote) in s for s in said):
            problems.append(f"quantity_evidence of group {n} '{quote}' is not in what the customer or sales said")
        elif str(qty) not in re.findall(r"\d+", quote.replace(",", "")):
            problems.append(f"quantity {qty} of group {n} must appear in quantity_evidence '{quote}'")
    return problems


def read_bundle(client, messages: list[str], models: list[str], config: llm.LLMConfig) -> Bundle | None:
    """Whether the models form a bundle and how. Never raises."""
    if len(models) < 2:
        return None
    names = {p["model"]: p["name"] for p in knowledge.catalog()["products"]}
    prompt = [{"role": "system", "content": BUNDLE_PROMPT},
              {"role": "user", "content": "\n".join(["Models the customer wants:", *[f"- {m} ({names[m]})" for m in models], "", "Conversation:", *messages])}]
    schema = build_bundle_schema(models)
    try:
        payload = llm.call_json(client, prompt, schema, config)
        problems = _bundle_problems(payload, messages, models)
        if problems:
            retry = [
                *prompt,
                {"role": "assistant", "content": json.dumps(payload, ensure_ascii=False)},
                {"role": "user", "content": "The reply above has these problems. Answer again in full:\n" + "\n".join(f"- {p}" for p in problems)},
            ]
            payload = llm.call_json(client, retry, schema, config)
            problems = _bundle_problems(payload, messages, models)
    except llm.LLMCallFailed as err:
        problems = [str(err)]
    if problems:
        print("[stance] treating as not a bundle: " + "; ".join(problems))
        return None
    groups = sorted(([[m for m in models if m in g["models"]], g["quantity"]] for g in payload["groups"] if g["models"]),
                    key=lambda x: models.index(x[0][0]))
    if len(groups) < 2:
        return None
    return Bundle([g for g, _ in groups], [q for _, q in groups])

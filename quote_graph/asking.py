"""Decide whether a span the model copied out as a question really reads like a question."""

import re

ASKING = re.compile(
    r"[?？]|吗|呢|多久|多少|多长|多大|几|什么|啥|怎么|怎样|如何|为什么|为何|哪(?!怕)|能不能|能否|是不是|是否|有没有|可不可以|可否|"
    r"要不要|会不会|行不行|好不好|对不对|你觉得|请问|请告知|请提供|请给|请说明|告诉我们|想知道|想了解|想问|问一下|问问|"
    r"\b(what|how|why|when|where|which|who|whether|is there|are there|any idea|wonder|wondering|curious|would like to know|"
    r"please (let|advise|provide|share|confirm|send|tell|give|list|specify|clarify|explain|indicate|include)|let (us|me) know)\b",
    re.IGNORECASE,
)
ASKING_START = re.compile(r"^\s*(is|are|can|could|do|does|did|will|would|should|have|has|may)\b", re.IGNORECASE)


def sounds_like_question(text: str, turn_text: str) -> bool:
    """True if the span has a question mark, interrogative wording or a request for information."""
    if ASKING.search(text) or ASKING_START.search(text):
        return True
    at = turn_text.lower().find(text.lower())
    after = turn_text[at + len(text):].lstrip()[:1] if at >= 0 else ""
    return after in ("?", "？")


def drop_statements(questions: list[dict], turn_text: str) -> list[dict]:
    """Drop customer-side spans that do not read like questions; keep everything the salesperson asked."""
    return [q for q in questions if q["asked_by"] == "user" or sounds_like_question(q["text"], turn_text)]

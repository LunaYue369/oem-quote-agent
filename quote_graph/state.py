"""State of the quote graph: the data every node reads and writes, one state per project."""

import operator
from typing import Annotated, Literal, TypedDict, get_args

from intake.answers import Answer
from intake.gaps import Gaps
from pricing.quote import OptionSpec, Quote
from quote_graph.pick import Intent

FeedbackKind = Literal["clarify", "revise", "accept", "end"]
FEEDBACK_KINDS = get_args(FeedbackKind)

CUSTOMER_PREFIX = "Customer: "
USER_PREFIX = "Sales: "
AI_PREFIX = "AI: "
SAID_PREFIXES = {"customer": CUSTOMER_PREFIX, "user": USER_PREFIX}
SPEAKER_PREFIXES = {**SAID_PREFIXES, "ai": AI_PREFIX}


class ResumeInput(TypedDict):
    """One input from the salesperson: what the customer said and what the salesperson adds."""
    customer: str
    user: str


def said_rows(said: ResumeInput) -> list[dict]:
    """Split an input into the rows to store."""
    rows = [{"speaker": s, "text": said[s].strip()} for s in SAID_PREFIXES if said[s].strip()]
    if not rows:
        raise ValueError(f"both fields are empty: {said!r}")
    return rows


def said_messages(messages: list[str]) -> list[str]:
    """Lines sent by the salesperson, AI lines excluded."""
    return [m for m in messages if m.startswith(tuple(SAID_PREFIXES.values()))]


def plain_said(text: str) -> str:
    """Remove speaker prefixes and join the lines."""
    lines = []
    for line in text.split("\n"):
        for p in SAID_PREFIXES.values():
            line = line.removeprefix(p)
        lines.append(line.strip())
    return " ".join(line for line in lines if line)


def said_lines(said: ResumeInput) -> list[str]:
    """Render an input as prefixed conversation lines."""
    return [f"{SAID_PREFIXES[r['speaker']]}{r['text']}" for r in said_rows(said)]


Asker = Literal["customer", "user"]

QuestionKind = Literal["question", "price_change", "engineer_request"]


class AskedQuestion(TypedDict):
    """A question found in the latest input, waiting for an answer."""
    text: str
    asked_by: Asker


class AnsweredQuestion(TypedDict):
    """A question together with its answer."""
    text: str
    asked_by: Asker
    kind: QuestionKind
    answer: str
    handoff: bool


class LoggedQuestion(AnsweredQuestion):
    """An answered question plus the position of its answer in the conversation."""
    seq: int


def turn_columns(turn_text: str) -> list[tuple[str, str]]:
    """Split a turn back into its two fields."""
    columns: list[list] = []
    for line in turn_text.split("\n"):
        speaker = next((k for k, p in SAID_PREFIXES.items() if line.startswith(p)), None)
        if speaker is not None:
            columns.append([speaker, line[len(SAID_PREFIXES[speaker]):]])
        elif columns:
            columns[-1][1] += "\n" + line
    return [(speaker, text.strip()) for speaker, text in columns]


def _squash(text: str) -> str:
    """Lowercase and strip whitespace, for locating quoted text."""
    return "".join(text.split()).lower()


def locate_questions(texts: list[str], turn_text: str) -> list[AskedQuestion]:
    """Find which field each copied question came from; drop any that cannot be located."""
    columns = [(speaker, _squash(text)) for speaker, text in turn_columns(turn_text)]
    found: list[AskedQuestion] = []
    seen: set[str] = set()
    for text in texts:
        text = text.strip()
        for p in SAID_PREFIXES.values():
            text = text.removeprefix(p).strip()
        key = _squash(text)
        if not key or key in seen:
            continue
        asked_by = next((speaker for speaker, col in columns if key in col), None)
        if asked_by is not None:
            seen.add(key)
            found.append({"text": text, "asked_by": asked_by})
    return found


def whole_columns(turn_text: str) -> list[AskedQuestion]:
    """Treat each field of a turn as one question."""
    return [{"text": text, "asked_by": speaker} for speaker, text in turn_columns(turn_text) if text]


class AskGapsQuestion(TypedDict):
    """Pending output: a round of questions about required fields."""
    kind: Literal["gap_ask"]
    keys: list[str]
    text: str
    example: str | None


class AskProductQuestion(TypedDict):
    """Pending output: asking what product the customer wants."""
    kind: Literal["product_ask"]
    text: str
    example: str | None


class GoodbyeQuestion(TypedDict):
    """Pending output: closing message."""
    kind: Literal["goodbye"]
    text: str


class QuoteFeedback(TypedDict):
    """Classification result of a post-quote message."""
    kind: FeedbackKind
    text: str
    questions: list[AskedQuestion]
    price_changes: list[AskedQuestion]
    engineer_requests: list[AskedQuestion]
    requirement_changes: list[str]
    option_changes: list[str]
    options: list[str]
    failed: bool


class QuoteOutput(TypedDict):
    """Pending output: a priced quote."""
    kind: Literal["quote"]
    quote: Quote
    text: str


class AnswerOutput(TypedDict):
    """Pending output: answers to questions."""
    kind: Literal["answer"]
    text: str
    handoff: bool
    asks_which: bool
    questions: list[AnsweredQuestion]


class AcceptOutput(TypedDict):
    """Pending output: acceptance confirmation."""
    kind: Literal["accept"]
    options: list[str]
    text: str


class QuoteState(TypedDict):
    """State of the quote graph (thread id = project id)."""
    messages: Annotated[list[str], operator.add]
    turn_text: str
    resume_input: ResumeInput
    archetype_draft: str | None
    intent: Intent
    archetype_key: str | None
    archetype_is_fallback: bool
    archetype_changed: bool
    pending_notice: str | None
    answers: dict[str, Answer]
    gaps: Gaps | None
    pending_questions: list[AskedQuestion]
    pending_price_changes: list[AskedQuestion]
    pending_engineer_requests: list[AskedQuestion]
    asked_questions: Annotated[list[LoggedQuestion], operator.add]
    gap_asks_done: int
    product_asks_done: int
    stopped_asking: bool
    skip_said_by: str | None
    skipped_fields: list[str]
    gap_ask_counts: dict[str, int]
    ai_message: AskGapsQuestion | AskProductQuestion | GoodbyeQuestion | None
    quoted_archetype_key: str | None
    quoted_answers: dict[str, Answer] | None
    specs: list[OptionSpec]
    specs_fallback: bool
    quote: Quote | None
    quote_view: dict | None
    quote_feedback: QuoteFeedback | None
    revisions_done: int
    pending_output: QuoteOutput | AnswerOutput | AcceptOutput | None
    asked_which_option: bool


def initial_state(first: ResumeInput) -> QuoteState:
    """Initial state for a new project's first message."""
    lines = said_lines(first)
    return {
        "messages": lines,
        "turn_text": "\n".join(lines),
        "resume_input": first,
        "archetype_draft": None,
        "intent": "continue",
        "archetype_key": None,
        "archetype_is_fallback": False,
        "archetype_changed": False,
        "pending_notice": None,
        "answers": {},
        "gaps": None,
        "pending_questions": [],
        "pending_price_changes": [],
        "pending_engineer_requests": [],
        "asked_questions": [],
        "gap_asks_done": 0,
        "product_asks_done": 0,
        "stopped_asking": False,
        "skip_said_by": None,
        "skipped_fields": [],
        "gap_ask_counts": {},
        "ai_message": None,
        "quoted_archetype_key": None,
        "quoted_answers": None,
        "specs": [],
        "specs_fallback": False,
        "quote": None,
        "quote_view": None,
        "quote_feedback": None,
        "revisions_done": 0,
        "pending_output": None,
        "asked_which_option": False,
    }

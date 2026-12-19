from quote_graph import analyze, feedback, options, phrase, pick, reply_draft
from quote_graph.prompt_parts import SALES_FIRST, SPEAKERS_NOTE


def test_speakers_note_in_prompts():
    for prompt in (pick.SYSTEM_PROMPT, analyze.SYSTEM_PROMPT, feedback.SYSTEM_PROMPT, options.SYSTEM_PROMPT,
                   phrase.SALES_ROLE, reply_draft.DRAFT_PROMPT):
        assert SPEAKERS_NOTE in prompt


def test_sales_first_in_prompts():
    for prompt in (pick.SYSTEM_PROMPT, analyze.SYSTEM_PROMPT, feedback.SYSTEM_PROMPT):
        assert SALES_FIRST in prompt

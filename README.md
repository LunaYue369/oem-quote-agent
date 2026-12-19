# OEM/ODM Quoting Agent

[Case study](https://lunayue369.github.io/projects/oem-quote-agent.html) · [Portfolio](https://lunayue369.github.io)

**A conversational quoting agent for OEM/ODM hardware sales.** It clarifies a customer's requirements over several turns, proposes options, prices them with rule-based logic, handles revisions and follow-up questions, and drafts the reply email. Built on LangGraph with human-in-the-loop checkpoints, FastAPI and PostgreSQL.

> Portfolio version of a system I built and ran in production. The code and the test suite are the real ones. Everything in `knowledge/` is invented sample data in a different product domain (GPS trackers and indoor air-quality monitors): the supplier, the models, the specs, the prices, the pricing parameters and the reference case are all fictional. See [Sample data](#sample-data).

## Why this exists

Quoting custom hardware is slow for a reason that has nothing to do with arithmetic.

A quote depends on a dozen facts: off-the-shelf or custom, quantity, target markets, who handles certification, who owns the firmware, the timeline. A customer's first email usually states three of them. The salesperson cannot price the rest, so the inquiry goes to an engineer, the engineer sends questions back, and the customer waits.

The obvious shortcut, handing the email to an LLM and asking for a price, fails in a worse way: the model invents prices, rounds numbers and quietly fills in requirements the customer never stated. In B2B sales a wrong number in writing is a commitment.

This project splits the work along that line. The model does what it is good at, reading unstructured inquiries and writing clear replies. Everything that has to be right, which questions are still open, what each option costs, what may be promised, is decided by code and by rules the sales team can read.

## What it does

- **Reads the inquiry and works out the product type.** Free text in English or Chinese, pasted by the salesperson, plus the salesperson's own notes in a separate field. When the two disagree, the salesperson's instruction wins.
- **Asks only for what is missing.** Each product type has a list of required fields ranked by how much they move the price. The agent asks for the blocking ones, remembers the answers, and re-asks more specifically when an answer was unclear.
- **Understands references to catalogue models.** "Quote PT20 too", "anything but PT30" and "does PT30 have Wi-Fi" are three different stances, and several models can be alternatives or a bundle bought together.
- **Proposes up to three options.** Each option is a base model plus the assumptions made for the customer, with spec lines quoted as evidence that the model fits.
- **Prices every option with rules.** Tiered list prices, branding setup, tooling by development route, certification by market, rush surcharges, and a margin-floor check. Missing inputs widen the quoted range. A rule without a parameter yields "needs a manual quote", never a guess.
- **Handles what happens after the quote.** Feedback is classified as a question, a revision, an acceptance or a goodbye. Questions are answered from the quote's own numbers. Revisions re-enter the flow and produce a new quote version. Requests for discounts, lead-time promises, MOQ or payment terms are routed to an engineer instead of being answered.
- **Drafts the reply email** in the customer's language (14 supported). Prices are inserted by code. When the salesperson edits the draft and asks for a rewrite, their sentences are kept word for word.
- **Keeps a to-do list** of everything that still needs a human: questions for engineers, manual quotes, unconfirmed specs.

## How it works

```mermaid
flowchart TD
    A[Sales pastes customer message] --> B[Pick product type - LLM]
    B --> C{Type known?}
    C -- no --> D[Ask what they want to build] --> W1((wait)) --> B
    C -- yes --> E[Extract answers - LLM, evidence checked]
    E --> F[Compute gaps - code]
    F --> G{Enough to quote?}
    G -- no --> H[Ask missing fields] --> W2((wait)) --> B
    G -- yes --> I[Draft options - LLM picks from allowed set]
    I --> J[Price options - code]
    J --> K[Present quote] --> W3((wait for feedback))
    W3 --> L[Classify feedback - LLM]
    L -- question --> M[Answer, quote unchanged] --> W3
    L -- change --> B
    L -- accept --> N[Confirm and close]
```

The flow is a LangGraph state graph with 28 nodes and 10 routers. It pauses at three interrupt points, where the salesperson comes back with the customer's reply, and resumes from a Postgres checkpoint. A conversation survives restarts, and a crashed run can be retried from the node that failed.

| Job | Done by | How it is kept honest |
|---|---|---|
| Understand the message, pick the product type | LLM | Must quote evidence that literally appears in the message, otherwise the answer is dropped |
| Decide what is still missing and what to ask | Code | Deterministic, from the product type's required fields |
| Phrase questions and answers | LLM | Code checks keys, language and that no number was invented; one retry, then fixed wording |
| Propose options | LLM | May only choose from a space that code prepared; every choice is validated |
| Unit price, fees, ranges, totals | Code | Looked up from the price list and computed from pricing rules |
| Reply email | LLM writes prose, code inserts prices | Digits and names in the draft must come from the quote or the conversation |

## Design decisions

- **Evidence or nothing.** Extracted answers, classified feedback and model stances must cite text that is really in the conversation. Unsupported output is rejected.
- **Constrained choice instead of free generation.** For options, code enumerates the legal space (models, assumable fields, constraints) and the JSON schema only allows values from it.
- **Fail soft.** Every model step has a validator, one retry with the problems listed, and a deterministic fallback. A bad model reply degrades the wording, not the correctness.
- **Numbers carry their source.** Every parameter in the knowledge files records where it came from (price list, intake form, a past case, or an explicit estimate), and a test verifies each quoted source exists verbatim.
- **Commitments stay with people.** The agent explains how a price was computed but never grants a discount or promises a date.
- **Reproducible quotes.** Each quote version is stored with the requirements it was priced from and the knowledge version.
- **One run at a time.** A renewable lock per project prevents two graph runs from overlapping.

## Sample data

The engine is data-driven: product types, questionnaires, price lists and pricing rules all live in `knowledge/` as YAML, and none of the code knows what a tracker is. To show that, and because real quotation data does not belong in a public repository, this version ships with a small invented catalogue:

- **Two product types plus a fallback**: GPS trackers and finder tags, indoor air-quality monitors, and a generic hardware type for anything else.
- **One fictional supplier, "Northwind"**, with 27 models across three price lists, each with six quantity tiers. Six models belong to no product type on purpose, to exercise that path.
- **Placeholder pricing parameters**: certification per market, branding, tooling by development route, rush surcharge, assumed unit cost, margin floor, exchange rate.
- **A fictional reference case, "Project Heron"**, and three blank intake forms in `knowledge/sources/`, which the `basis` entries in the YAML quote from.

The numbers are plausible, not real. The price lists name source documents (for example `tracker-price-list-2026-10-15.md`) that are labels only and are not in the repository.

## Repository layout

```
quote_graph/   the graph: state, nodes, routers, prompts, output validation
intake/        requirement model: answers, gaps, defaults, change detection
pricing/       price-list lookup, pricing rules, ranges, quote assembly
knowledge/     YAML: product archetypes, price lists, pricing rules, sources
persistence/   Postgres tables, run lock, single write entry point for nodes
api/           FastAPI endpoints, Server-Sent Events for live progress
web/           three-column page: conversation, requirements, quote
tests/         1,220 tests
```

About 9,300 lines of application code and 11,400 lines of tests.

## Tests

```bash
pip install -r requirements.txt -r requirements-dev.txt
pytest
```

All 1,220 tests run offline in under a minute. Model calls are replaced by scripted fake clients, and a fixture blocks any real OpenAI or database connection.

## Running it

Needs Python 3.10+, a Postgres database and an OpenAI key. Copy `.env.example` to `.env`, apply `persistence/migrations/` in order plus `persistence/langgraph_checkpoint_tables.sql`, then:

```bash
uvicorn api.app:app --reload
```

The agent talks to the salesperson in English by default. Set `SALES_LANGUAGE=zh` in the environment for Chinese. The requirements and quote panels have their own EN / 中 switch, and the reply email can be drafted in any of the 14 supported languages regardless of either setting.

## Notes on language

The production system served a Chinese-speaking sales team. For this public version the prompts, validation messages, knowledge files and the chat page are in English. The English prompts and the sample knowledge have not been tuned against a live model, so expect to adjust them before real use. Display names stay bilingual, the sales-facing wording tables are bilingual, and the sample conversations in the tests are a mix of Chinese and English, as they were in real use.

## Tech stack

- **Agent orchestration**: LangGraph (state graph, conditional routing, human-in-the-loop interrupts, Postgres checkpointing, resume from the failed node)
- **LLM**: OpenAI API with structured outputs (JSON Schema), output validation with retry and deterministic fallback
- **Backend**: Python, FastAPI, Pydantic, Server-Sent Events for live progress
- **Data**: PostgreSQL (psycopg 3), SQL migrations, YAML-driven knowledge base
- **Frontend**: JavaScript, HTML, CSS
- **Testing**: pytest, 1,220 offline tests with mocked LLM responses

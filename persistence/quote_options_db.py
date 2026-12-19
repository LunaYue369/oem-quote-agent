"""quote_options table: one row per option of a quote version."""

import psycopg
from psycopg.types.json import Jsonb

from persistence.jsonable import to_jsonable
from pricing.quote import Quote


def insert_options(cur: psycopg.Cursor, quote_id: str, quote: Quote) -> int:
    """Insert every option of a quote, numbered in order."""
    for position, option in enumerate(quote.options, start=1):
        cur.execute(
            """
            insert into quote_options (quote_id, key, position, model, why, manual_reason, assumed, defaulted, unresolved,
                                       open_splits, scenarios)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                quote_id,
                option.key,
                position,
                option.model,
                option.why,
                option.manual_reason,
                Jsonb(to_jsonable(option.assumed)),
                Jsonb(to_jsonable(option.defaulted)),
                Jsonb(to_jsonable(option.unresolved)),
                Jsonb(to_jsonable(option.open_splits)),
                Jsonb(to_jsonable(option.scenarios)),
            ),
        )
    return len(quote.options)

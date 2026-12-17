"""Guardrails: the agent may only READ the database.

Two layers of protection:
  1. check_read_only() rejects anything that is not a single SELECT/WITH query.
  2. The database itself is opened in read-only mode (see agent.open_read_only),
     so even a query that slipped past the check could not change data.
"""

import re

FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX)\b",
    re.IGNORECASE,
)


class UnsafeQueryError(ValueError):
    pass


def check_read_only(sql: str) -> str:
    """Return the cleaned query, or raise UnsafeQueryError."""
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        raise UnsafeQueryError("The query is empty.")
    if ";" in cleaned:
        raise UnsafeQueryError("Only one SQL statement is allowed.")
    if not re.match(r"^(SELECT|WITH)\b", cleaned, re.IGNORECASE):
        raise UnsafeQueryError("Only SELECT queries are allowed.")
    # Ignore words inside quoted strings, e.g. WHERE status = 'cancelled' is fine.
    without_strings = re.sub(r"'[^']*'", "''", cleaned)
    match = FORBIDDEN.search(without_strings)
    if match:
        raise UnsafeQueryError(f"'{match.group(1).upper()}' is not allowed in a read-only query.")
    return cleaned

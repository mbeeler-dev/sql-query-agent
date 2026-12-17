"""Step 2 of the loop: inspect the database schema.

The agent never guesses table or column names. It reads them straight from the
database and hands this description to the language model.
"""

import sqlite3

# Text columns with only a few distinct values (like order status) are worth
# showing to the model, so it knows 'completed' is a valid value, for example.
MAX_DISTINCT_TO_SHOW = 8


def describe_schema(conn: sqlite3.Connection) -> str:
    lines = []
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]

    for table in tables:
        row_count = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        lines.append(f"TABLE {table} ({row_count} rows)")

        for _, col, col_type, notnull, _, pk in conn.execute(f'PRAGMA table_info("{table}")'):
            note = []
            if pk:
                note.append("primary key")
            if notnull and not pk:
                note.append("not null")
            values = _small_value_set(conn, table, col, col_type)
            if values:
                note.append("values: " + ", ".join(repr(v) for v in values))
            lines.append(f"  - {col} {col_type}" + (f"  [{'; '.join(note)}]" if note else ""))

        for fk in conn.execute(f'PRAGMA foreign_key_list("{table}")'):
            # fk = (id, seq, ref_table, from_col, to_col, ...)
            lines.append(f"  * {table}.{fk[3]} -> {fk[2]}.{fk[4]}")
        lines.append("")

    return "\n".join(lines).strip()


def _small_value_set(conn, table, col, col_type):
    if "TEXT" not in col_type.upper():
        return None
    distinct = conn.execute(f'SELECT COUNT(DISTINCT "{col}") FROM "{table}"').fetchone()[0]
    if 0 < distinct <= MAX_DISTINCT_TO_SHOW:
        return [r[0] for r in conn.execute(f'SELECT DISTINCT "{col}" FROM "{table}" ORDER BY 1')]
    return None

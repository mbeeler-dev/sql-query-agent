"""Interactive SQL Query Generator: an agent that helps a non-technical user
query a database, asking clarifying questions before writing SQL.

The agentic loop:
  1. Understand Request  - take the user's question in plain English
  2. Inspect Schema      - read the real tables and columns from the database
  3. Check for Ambiguity - decide whether the request is specific enough
  4. Clarify (if needed) - ask the user a question, wait, and re-evaluate
                           (human-in-the-loop; repeats until clear)
  5. Generate SQL        - write the query, check it is read-only, run it,
                           and fix it if the database reports an error

Run it:
  python -m sql_agent.agent                 # uses Claude (needs ANTHROPIC_API_KEY)
  python -m sql_agent.agent --db other.db   # point it at a different SQLite file
"""

from __future__ import annotations

import argparse
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .llm import LLM
from .safety import UnsafeQueryError, check_read_only
from .schema import describe_schema

MAX_CLARIFYING_QUESTIONS = 3   # stop asking after this many and state assumptions instead
MAX_SQL_ATTEMPTS = 3           # generate -> run -> fix on error
MAX_ROWS_SHOWN = 20

AMBIGUITY_SYSTEM = """You help non-technical business users query a SQLite database.
Your job right now is ONLY to decide whether the request is specific enough to write
one correct SQL query against the schema provided.

A request is AMBIGUOUS when a reasonable analyst could write two different queries
that give different answers. Common examples:
- "top" / "best" / "biggest" without a measure (revenue? number of orders? quantity?)
- relative dates ("last month": previous calendar month, or the last 30 days?)
- whether refunded or cancelled orders should count
- a term that matches more than one column or table

Do NOT ask about things the schema already settles, and do not ask about
formatting. If something is unclear but has an obvious standard meaning,
treat it as clear.

Respond with JSON only, in one of these two forms:
{"status": "clarify", "question": "<one short question for the user>",
 "options": ["<option A>", "<option B>"]}
{"status": "ready", "interpretation": "<one sentence restating exactly what will be queried>"}"""

SQL_SYSTEM = """You write a single SQLite SELECT query that answers a business user's request.
Rules:
- Use ONLY tables and columns that appear in the schema.
- Read-only: a single SELECT (or WITH ... SELECT). No other statements.
- Revenue = SUM(order_items.quantity * order_items.unit_price) unless told otherwise.
- Use SQLite date functions (date('now', ...), strftime) for date logic.
- Give result columns readable aliases, and round money to 2 decimals.
Respond with JSON only:
{"sql": "<the query>", "explanation": "<one plain-English sentence describing what it does>"}"""


@dataclass
class Conversation:
    """Everything the user has said, including answers to clarifying questions."""
    request: str
    clarifications: list[tuple[str, str]] = field(default_factory=list)  # (question, answer)

    def as_text(self) -> str:
        text = f'User request: "{self.request}"'
        for question, answer in self.clarifications:
            text += f'\nAgent asked: "{question}"\nUser answered: "{answer}"'
        return text


@dataclass
class Result:
    sql: str
    explanation: str
    interpretation: str
    columns: list[str]
    rows: list[tuple]


def open_read_only(db_path: str | Path) -> sqlite3.Connection:
    """Open SQLite in read-only mode, a second safety net behind check_read_only."""
    return sqlite3.connect(f"file:{Path(db_path).resolve()}?mode=ro", uri=True)


class SQLQueryAgent:
    def __init__(self, llm: LLM, db_path: str | Path, ask_user=input, say=print, today: date | None = None):
        self.llm = llm
        self.db_path = db_path
        self.ask_user = ask_user   # how the agent asks a question (input() in the terminal)
        self.say = say             # how the agent talks to the user (print() in the terminal)
        self.today = today or date.today()

    # ---- Step 2: inspect schema -------------------------------------------------
    def inspect_schema(self) -> str:
        with open_read_only(self.db_path) as conn:
            return describe_schema(conn)

    # ---- Step 3: check for ambiguity -------------------------------------------
    def check_ambiguity(self, schema: str, convo: Conversation, force_ready: bool = False) -> dict:
        prompt = (f"Today's date: {self.today.isoformat()}\n\nDatabase schema:\n{schema}\n\n"
                  f"{convo.as_text()}")
        if force_ready:
            prompt += ("\n\nYou have asked enough questions. Do not ask another. Choose the most "
                       "reasonable interpretation and return status 'ready'.")
        return self.llm.complete_json(AMBIGUITY_SYSTEM, prompt)

    # ---- Step 5: generate, validate and run SQL ----------------------------------
    def generate_and_run(self, schema: str, convo: Conversation, interpretation: str) -> Result:
        error_note = ""
        for attempt in range(1, MAX_SQL_ATTEMPTS + 1):
            prompt = (f"Today's date: {self.today.isoformat()}\n\nDatabase schema:\n{schema}\n\n"
                      f"{convo.as_text()}\n\nAgreed interpretation: {interpretation}{error_note}")
            answer = self.llm.complete_json(SQL_SYSTEM, prompt)
            sql = answer.get("sql", "")
            try:
                sql = check_read_only(sql)
                with open_read_only(self.db_path) as conn:
                    cursor = conn.execute(sql)
                    columns = [d[0] for d in cursor.description]
                    rows = cursor.fetchall()
                return Result(sql, answer.get("explanation", ""), interpretation, columns, rows)
            except (UnsafeQueryError, sqlite3.Error) as err:
                # Self-correction: show the model its query and the error, then try again.
                self.say(f"  (attempt {attempt} failed: {err}; retrying)")
                error_note = (f"\n\nYour previous query was:\n{sql}\nIt failed with this error: {err}\n"
                              "Return a corrected query.")
        raise RuntimeError("Could not produce a working query after several attempts.")

    # ---- The full loop ------------------------------------------------------------
    def run(self, request: str) -> Result:
        convo = Conversation(request)                       # 1. understand request
        schema = self.inspect_schema()                      # 2. inspect schema

        questions_asked = 0
        while True:
            force = questions_asked >= MAX_CLARIFYING_QUESTIONS
            decision = self.check_ambiguity(schema, convo, force_ready=force)   # 3. check ambiguity
            if decision.get("status") == "clarify" and not force:
                question = decision["question"]                                  # 4. clarify
                options = decision.get("options") or []
                if options:
                    question += "  (" + " / ".join(options) + ")"
                answer = self.ask_user(f"Agent: {question}\nYou: ")
                convo.clarifications.append((question, answer))
                questions_asked += 1
                continue                                                         # re-evaluate
            interpretation = decision.get("interpretation", request)
            break

        self.say(f"\nUnderstood: {interpretation}")
        return self.generate_and_run(schema, convo, interpretation)            # 5. generate SQL


def format_table(columns: list[str], rows: list[tuple], limit: int = MAX_ROWS_SHOWN) -> str:
    if not rows:
        return "(no rows)"
    shown = [tuple("" if v is None else str(v) for v in row) for row in rows[:limit]]
    widths = [max(len(c), *(len(r[i]) for r in shown)) for i, c in enumerate(columns)]
    line = " | ".join(c.ljust(w) for c, w in zip(columns, widths))
    out = [line, "-+-".join("-" * w for w in widths)]
    out += [" | ".join(v.ljust(w) for v, w in zip(r, widths)) for r in shown]
    if len(rows) > limit:
        out.append(f"... {len(rows) - limit} more rows")
    return "\n".join(out)


def main():
    from .db_setup import DEFAULT_DB, build_database
    from .llm import ClaudeLLM

    parser = argparse.ArgumentParser(description="Ask a database questions in plain English.")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="Path to a SQLite database")
    args = parser.parse_args()

    if not Path(args.db).exists():
        build_database(args.db)
        print(f"Created sample database at {args.db}")

    try:
        llm = ClaudeLLM()
    except RuntimeError as err:
        print(err)
        print("Tip: run 'python -m sql_agent.demo' for the offline demo.")
        return
    agent = SQLQueryAgent(llm, args.db)
    print("Ask a question about the data (or type 'quit').")
    while True:
        request = input("\nYou: ").strip()
        if request.lower() in {"quit", "exit", "q"}:
            break
        if not request:
            continue
        try:
            result = agent.run(request)
        except Exception as err:  # keep the session alive on any failure
            print(f"Sorry, something went wrong: {err}")
            continue
        print(f"\nSQL:\n{result.sql}\n\n{result.explanation}\n")
        print(format_table(result.columns, result.rows))


if __name__ == "__main__":
    main()

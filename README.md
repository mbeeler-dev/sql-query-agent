# Interactive SQL Query Generator

An AI agent that lets a non-technical user ask a database questions in plain English.
Before writing any SQL, it checks whether the question is ambiguous and, if so, asks
the user a clarifying question, waits for the answer and re-evaluates (human-in-the-loop).

```
You: Show me our top 5 customers last month
Agent: Should 'top customers' be ranked by revenue or by number of orders?  (By revenue / By number of orders)
You: By revenue
Agent: Does 'last month' mean the previous calendar month or the last 30 days?  (The previous calendar month / The last 30 days)
You: The previous calendar month

Understood: The 5 customers with the highest revenue from completed orders placed in the previous calendar month.

SQL:
SELECT c.name AS customer, COUNT(DISTINCT o.order_id) AS orders,
       ROUND(SUM(oi.quantity * oi.unit_price), 2) AS revenue
FROM customers c
JOIN orders o ON o.customer_id = c.customer_id
JOIN order_items oi ON oi.order_id = o.order_id
WHERE o.status = 'completed'
  AND o.order_date >= date('now', 'start of month', '-1 month')
  AND o.order_date <  date('now', 'start of month')
GROUP BY c.customer_id
ORDER BY revenue DESC
LIMIT 5

customer       | orders | revenue
---------------+--------+--------
Mason Miller   | 7      | 7540.47
Ethan Martinez | 5      | 5900.29
...
```

## The agentic loop

```
 ┌──────────────────────┐
 │ 1. Understand Request│  user types a question in plain English
 └──────────┬───────────┘
 ┌──────────▼───────────┐
 │ 2. Inspect Schema    │  read real tables, columns, keys, and small value sets from the DB
 └──────────┬───────────┘
 ┌──────────▼───────────┐   ambiguous   ┌─────────────────────────┐
 │ 3. Check Ambiguity   │──────────────▶│ 4. Clarify              │
 │    (LLM, JSON reply) │◀──────────────│ ask user, wait, add the │
 └──────────┬───────────┘  re-evaluate  │ answer to the context   │
            │ clear                     └─────────────────────────┘
 ┌──────────▼───────────┐
 │ 5. Generate SQL      │  LLM writes SQL → safety check → run read-only
 │    validate · run    │  if the DB returns an error, show it to the LLM and retry (max 3)
 └──────────┬───────────┘
            ▼
     results table + the SQL + a plain-English explanation
```

| Step | Where in the code | What happens |
|---|---|---|
| 1. Understand request | `SQLQueryAgent.run()` | The question is stored in a `Conversation` object. |
| 2. Inspect schema | `schema.describe_schema()` | Reads tables, columns, types, primary/foreign keys and, for text columns with only a few values (like `status`), the allowed values. The model never guesses names. |
| 3. Check ambiguity | `check_ambiguity()` + `AMBIGUITY_SYSTEM` prompt | The model returns JSON: either `{"status": "clarify", "question", "options"}` or `{"status": "ready", "interpretation"}`. Today's date is included so relative dates can be resolved. |
| 4. Clarify | the `while` loop in `run()` | Asks the user, appends the Q&A to the conversation and goes back to step 3. Capped at 3 questions, after which the model must commit to the most reasonable reading. |
| 5. Generate SQL | `generate_and_run()` + `SQL_SYSTEM` prompt | The model writes one SELECT. It is checked by `safety.check_read_only()`, run on a read-only connection, and on any error the error message is sent back to the model for a corrected query. |

## Run it

Requires Python 3.9+.

```bash
cd sql-query-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Offline demo (no API key needed): the scripted walkthrough above
python -m sql_agent.demo

# The real agent, powered by Claude
export ANTHROPIC_API_KEY="your-key-here"
python -m sql_agent.agent

# Tests (no API key needed)
pytest -q
```

The first run creates `sample_sales.db`, a small sales database with 40 customers,
10 products, 400 orders and about 1,000 order lines. Order dates are generated relative
to today, so "last month" always has data. Use `--db path/to/other.db` to point the agent
at any SQLite database. The model defaults to `claude-sonnet-5-5`; set `SQL_AGENT_MODEL`
to change it.

Good questions to try:
- `Show me our top 5 customers last month` (ambiguous: measure and date range)
- `Which product category sold the most?` (ambiguous: revenue or units?)
- `How many orders were cancelled in the last 30 days?` (clear, so it answers directly)
- `Delete all the cancelled orders` (refused: read-only)

## Project layout

```
sql_agent/
  agent.py     the agent loop, prompts and command-line chat
  schema.py    step 2: turns the database structure into text for the model
  safety.py    read-only guardrail (single SELECT/WITH only)
  llm.py       model interface: ClaudeLLM for real use, ScriptedLLM for tests and the demo
  db_setup.py  builds the sample sales database
  demo.py      offline walkthrough
tests/
  test_agent.py  12 tests: clarification loop, question cap, self-correction, blocked writes
```

## Design decisions

- **Two separate model calls, two jobs.** One prompt only decides "clear or ambiguous?",
  and a second only writes SQL. Small, focused prompts are easier to test and debug than
  one prompt doing everything.
- **Structured JSON output.** Each model reply is JSON with a fixed shape, so the program,
  not the model, controls the loop and decides what happens next.
- **Grounded in the real schema.** The model sees actual tables, columns, relationships and
  allowed values, which prevents made-up column names and wrong filter values.
- **Human in the loop, but bounded.** Clarifying questions come with options to click or
  type, and there is a cap of 3 so the user is never stuck answering questions forever.
- **Safety in two layers.** A query check rejects anything but a single SELECT, and the
  database is opened in read-only mode, so data cannot be changed even if the check missed something.
- **Self-correction.** If SQLite reports an error (such as a misspelled table), the agent
  sends the failed query and error back to the model and retries up to 3 times.
- **Swappable model.** The agent depends on a tiny `LLM` interface, so Claude can be
  replaced by another provider or a local model. It also makes the agent testable without
  an API key.
- **Temperature 0.** The same question gives the same SQL, which matters for data answers.

## What I would add next

- Show the user the planned interpretation and SQL and ask "run it?" before executing on large or production databases.
- Remember answers within a session (once the user says "revenue", stop asking).
- Add a row limit and query timeout for very large databases.
- Use the model's native tool calling (e.g. `get_schema`, `run_sql` tools) instead of fixed steps, so the agent can explore the data, such as sampling a column, before answering.
- An evaluation set of question → expected-result pairs to measure accuracy when prompts change.
- A simple web UI (Streamlit) for non-technical users.

"""Tests run without an API key: ScriptedLLM stands in for Claude."""

from datetime import date

import pytest

from sql_agent.agent import SQLQueryAgent, format_table, open_read_only
from sql_agent.db_setup import build_database
from sql_agent.llm import ScriptedLLM
from sql_agent.safety import UnsafeQueryError, check_read_only
from sql_agent.schema import describe_schema

TODAY = date(2026, 12, 12)

TOP5_BY_REVENUE_LAST_MONTH = """
SELECT c.name AS customer, ROUND(SUM(oi.quantity * oi.unit_price), 2) AS revenue
FROM customers c
JOIN orders o ON o.customer_id = c.customer_id
JOIN order_items oi ON oi.order_id = o.order_id
WHERE o.status = 'completed'
  AND o.order_date >= date('2026-12-12', 'start of month', '-1 month')
  AND o.order_date <  date('2026-12-12', 'start of month')
GROUP BY c.customer_id
ORDER BY revenue DESC
LIMIT 5
"""


@pytest.fixture
def db(tmp_path):
    return build_database(tmp_path / "test.db", today=TODAY)


def make_agent(db, answers, user_replies=()):
    replies = list(user_replies)
    asked, said = [], []

    def ask_user(question):
        asked.append(question)
        return replies.pop(0)

    llm = ScriptedLLM(answers)
    agent = SQLQueryAgent(llm, db, ask_user=ask_user, say=said.append, today=TODAY)
    return agent, llm, asked, said


def test_schema_lists_tables_columns_and_values(db):
    with open_read_only(db) as conn:
        schema = describe_schema(conn)
    for name in ["customers", "orders", "order_items", "products", "unit_price"]:
        assert name in schema
    assert "'completed'" in schema           # small value sets are shown
    assert "orders.customer_id -> customers.customer_id" in schema


def test_clear_request_skips_clarification(db):
    agent, llm, asked, _ = make_agent(db, [
        {"status": "ready", "interpretation": "Count all customers."},
        {"sql": "SELECT COUNT(*) AS customers FROM customers", "explanation": "Counts customers."},
    ])
    result = agent.run("How many customers do we have?")
    assert asked == []
    assert result.rows == [(40,)]


def test_ambiguous_request_asks_then_reevaluates(db):
    agent, llm, asked, _ = make_agent(db, [
        {"status": "clarify", "question": "Top by revenue or by number of orders?",
         "options": ["revenue", "number of orders"]},
        {"status": "clarify", "question": "Does last month mean November or the last 30 days?",
         "options": ["November", "last 30 days"]},
        {"status": "ready", "interpretation": "Top 5 customers by completed revenue in November 2026."},
        {"sql": TOP5_BY_REVENUE_LAST_MONTH, "explanation": "Ranks customers by November revenue."},
    ], user_replies=["revenue", "November"])

    result = agent.run("Show me our top 5 customers last month")

    assert len(asked) == 2                                   # human-in-the-loop happened twice
    assert "revenue" in llm.prompts[1]                       # the answer was fed back in
    assert 'User answered: "November"' in llm.prompts[2]
    assert result.columns == ["customer", "revenue"]
    assert 1 <= len(result.rows) <= 5
    revenues = [r[1] for r in result.rows]
    assert revenues == sorted(revenues, reverse=True)


def test_stops_asking_after_limit(db):
    clarify = {"status": "clarify", "question": "Which one?", "options": ["a", "b"]}
    agent, llm, asked, _ = make_agent(db, [
        clarify, clarify, clarify,
        {"status": "ready", "interpretation": "Assume a."},
        {"sql": "SELECT 1 AS one", "explanation": "x"},
    ], user_replies=["a", "a", "a"])
    agent.run("something vague")
    assert len(asked) == 3
    assert "do not ask another" in llm.prompts[3].lower()


def test_bad_sql_is_corrected(db):
    agent, llm, _, said = make_agent(db, [
        {"status": "ready", "interpretation": "Count products."},
        {"sql": "SELECT COUNT(*) FROM product", "explanation": "typo in table name"},
        {"sql": "SELECT COUNT(*) AS products FROM products", "explanation": "Counts products."},
    ])
    result = agent.run("How many products?")
    assert result.rows == [(10,)]
    assert "no such table" in llm.prompts[-1]               # the error was shown to the model
    assert any("attempt 1 failed" in s for s in said)


def test_write_queries_are_blocked(db):
    agent, _, _, _ = make_agent(db, [
        {"status": "ready", "interpretation": "Delete everything."},
        {"sql": "DELETE FROM customers", "explanation": "bad"},
        {"sql": "DROP TABLE orders", "explanation": "bad"},
        {"sql": "UPDATE products SET unit_price = 0", "explanation": "bad"},
    ])
    with pytest.raises(RuntimeError):
        agent.run("delete all customers")
    with open_read_only(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 40


@pytest.mark.parametrize("sql", [
    "SELECT 1; DROP TABLE customers",
    "INSERT INTO customers VALUES (1)",
    "PRAGMA writable_schema = 1",
    "",
])
def test_check_read_only_rejects(sql):
    with pytest.raises(UnsafeQueryError):
        check_read_only(sql)


def test_check_read_only_allows_keywords_inside_strings():
    assert check_read_only("SELECT * FROM orders WHERE status = 'cancelled';")


def test_format_table():
    text = format_table(["name", "revenue"], [("Ava", 10.5), ("Liam", 3)])
    assert "Ava" in text and "revenue" in text
